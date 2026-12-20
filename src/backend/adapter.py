# -*- coding: utf-8 -*-
"""Внутренний шов «адаптер базы» (AGREEMENTS_ARCHIVE.md, раунд 19).

После слияния движков в GUI (один exe, без CLI) оба движка — обычные
модули, а этот файл задаёт их общий интерфейс:

- AdapterError      — понятная пользователю ошибка (сообщение уже на нужном
                      языке; GUI показывает его как есть);
- ExportOptions     — параметры одного экспорта (формат + матрица опций GUI
                      + язык подписей файла);
- adapter_for(mode) — фабрика адаптеров: "autoclaw" | "zcode";
- ChatAdapter       — протокол: пять методов, которых ждёт job_runner
                      (раунд 2.05b, фаза E);
- BaseAdapter       — общая часть обоих адаптеров (там же).
- pick_session      — выбор строки сессии по запросу (id, начало id
                      или название); им пользуются _pick_chat движков
                      (раунд 2.06b, фаза F);

Интерфейс адаптера (ChatAdapter, обе реализации):
    open(db_path)                      -> соединение (проверка «та ли база»)
    list_chats(con, index_db)          -> [{id, title, created_at, updated_at,
                                           created_local, updated_local, requests,
                                           directory? (ZCode)}]
    export_chat(con, chat_id, out_dir, options, index_db) -> {"path": str, "requests": int}
    export_single_file(con, out_dir, options, chat_ids, include_subagents,
                       index_db)       -> {"path": str, "sessions": int,
                                           "requests": int}
    close(con)                          -> закрыть соединение (ZCode — убрать
                                           временную копию, если создавалась)

Что делает база, а что движок (BaseAdapter наследуют оба адаптера):
    метод            база                                  движок
    open             путь базы и ошибки «путь не           _connect: соединение и
                     указан» / «файл не найден»             проверка «та ли база»
    close            закрыть соединение, убрать            —
                     временные копии
    list_chats       —                                     целиком движок
    export_chat      язык подписей, подпапка проекта,      _pick_chat, build_filename,
                     путь файла, результат                 _export_one
    export_single_   язык подписей, выборка чатов,         _pack_source, _export_pack
     file            ошибка «нет диалогов»

Разношёрстности движков — явные поля ExportOptions: all_files (только
AutoClaw) и context_view (только ZCode); чужое поле движок игнорирует.
Разношёрстности форматов — bom (не для json/html: невозможен); copy_files
(«Копировать файлы чата») с 2.31b (WT24) — общая для всех форматов: оба
движка копируют вложения пользователя в папку «<имя файла чата>.files»
(у пака — одна папка «<имя пака>.files»). В окне у каждого формата,
с 2.30b (WT26) и
у html, своя колонка матрицы опций — объект собирается из чекбоксов
своего формата (gui/options_matrix.py, _options_for).

Имена файлов (AC-/ZC-, суффиксы « (1)»), BOM-политика и содержимое рендеров
не меняются — см. таблицы LABELS и рендеры самих движков. Шов сознательно
узкий: если формат баз сменит AutoClaw/ZCode, правится только адаптер (или
добавляется новый) — это задел под возможные плагины (решение владельца:
плагины не закладываются, но шов обязан существовать).

Остановка экспорта (2.30b, WT28 — кнопка «Прервать экспорт», три ступени):
событие остановки job_runner кладёт адаптеру в поле _stop_event; движок
проверяет его функцией check_stop (перед записью файла — одиночного чата и
пака; после каждого чата при сборке пака) и, если флаг поднят, бросает
ExportStopped — внутреннее исключение остановки. Сигнатуры пяти методов
протокола при этом не меняются: событие — поле экземпляра, а вниз в модульные
функции движков его передаёт сам адаптер (keyword-only параметр stop).
Принудительная остановка (ступень 2) и удаление недописанного файла —
job_runner; место записи ему сообщает filekit.write_export (крючок write_hook).
"""
from __future__ import annotations

import shutil
import sqlite3
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Protocol, runtime_checkable

import filekit  # раунд 2.05b, фаза E: имя папки проекта в пути файла


class AdapterError(Exception):
    """Ошибка адаптера с готовым человекочитаемым сообщением."""

    def __init__(self, message: str) -> None:
        """Взять готовый текст сообщения (уже на языке пользователя) и передать его исключению."""
        super().__init__(message)
        self.message = message


class ExportStopped(BaseException):
    """Остановка экспорта (2.30b, WT28 — кнопка «Прервать экспорт»).

    Внутреннее исключение остановки: его бросает движок, увидев событие
    остановки (ступень 1 — check_stop), и тот же класс job_runner внедряет
    в рабочий поток принудительно (ступень 2 — зациклившийся код).

    Зачем наследник BaseException: остановка обязана пройти мимо
    «except Exception» — в движках (чтение чата не должно принять её за
    сбой чата) и в серии job_runner._series, где такая ветка значит
    «чат в ошибки, серия продолжается». Ловит её только job_runner и
    завершает серию как отменённую. Для пользователя текста нет: статус
    остановки собирает окно (status_batch_stopped)."""


def check_stop(stop: "threading.Event | None") -> None:
    """Ступень 1 остановки экспорта: событие поднято — бросить ExportStopped
    (2.30b, WT28).

    Зачем: кооперативная отмена проверялась только между элементами серии,
    и один элемент (большой чат, пак «всё в один файл») нельзя было
    прервать — при новом баге зацикливания экспорт не кончался бы вовсе.
    Теперь движок проверяет событие там, где файл ещё не начат: перед
    записью (одиночный чат и пак) и после каждого чата при сборке пака.
    Недописанных файлов нет — проверка всегда стоит до записи.

    Алгоритм: stop — событие остановки (threading.Event; None — адаптер
    позвали вне job_runner, остановки нет); событие установлено — бросить
    ExportStopped, иначе — вернуться."""
    if stop is not None and stop.is_set():
        raise ExportStopped()


# 2.38rc (доделка 18.12.2026, слово владельца): прогресс пака «в один файл».
# Модульный hook по образцу filekit.copy_series: job_runner ставит его на
# время элемента «__single__», сборка пака зовёт report_pack после каждого
# чата; вне runner hook нет (None) — вызов ничего не делает.
pack_hook: "Callable[[int, int], None] | None" = None


def report_pack(done: int, total: int) -> None:
    """Сообщить прогресс пака «в один файл» (2.38rc): done — сколько чатов
    уже собрано в пак, total — сколько всего. Зовёт сборка пака обоих
    движков после каждого чата; hook (pack_hook) ставит job_runner — событие
    «pack» уходит в очередь окна, и строка состояния показывает
    «Экспорт: k из N (done из total)…». Вне job_runner hook нет — тишина."""
    if pack_hook is not None:
        pack_hook(done, total)


def schema_warnings(con: sqlite3.Connection,
                    expected: dict[str, list[str]]) -> list[tuple]:
    """«Тихие места» паспорта данных (S1, 2.22b): сверка реальной схемы
    соединения с привычными таблицами и колонками — одним обходом.

    expected — {таблица: [колонки]}; пустой список — проверить только
    таблицу. Возвращает кортежи («table», имя) — нет таблицы, и
    («column», таблица, имя) — нет колонки; колонки проверяются только
    у существующей таблицы. Ничего не чинить и не подстраивать —
    только не молчать (решение владельца в задании S1)."""
    out: list[tuple] = []
    have = {row[0].lower() for row in con.execute(
        "select name from sqlite_master where type = 'table'")}
    for table, columns in expected.items():
        if table.lower() not in have:
            out.append(("table", table))
            continue
        cols = {row[1].lower() for row in con.execute(
            f"pragma table_info({table})")}
        for column in columns:
            if column.lower() not in cols:
                out.append(("column", table, column))
    return out


@dataclass
class ExportOptions:
    """Параметры одного экспорта (колонка матрицы формата в GUI).

    2.30b (WT26): у html своя колонка матрицы — поля собираются из
    чекбоксов своего формата (gui/options_matrix.py, _options_for), а не
    из колонки Markdown, как в 2.24b–2.29b."""

    fmt: str = "md"            # md | txt | json | html (2.24b: WT4 этап 2)
    copy_files: bool = False   # 2.31b (WT24, ряд 2.30b WT26): «Копировать
    # файлы чата» — вложения пользователя в папку «<имя файла чата>.files»
    # рядом с файлом экспорта; оба движка, все форматы; по умолчанию
    # выключен — дефолтный вывод не меняется
    tools: bool = False        # вызовы инструментов (md/txt/json)
    narration: bool = False    # промежуточные реплики
    tool_limit: int = 1000     # обрезка результата инструмента, символов
    all_files: bool = False    # служебные файлы (только AutoClaw; ZCode игнорирует)
    bom: bool = True           # BOM в md/txt (в json невозможен — всегда False)
    lang: str = "1"            # язык подписей в экспортируемом файле — НОМЕР
    # языкового файла («1»/«2»/«3»; WT20, 2.27b; незнакомый номер — 1)
    context_view: bool = False  # р43: «как видит модель» — срез после
    # последнего уплотнения + сводка + model-only (только ZCode; AutoClaw
    # игнорирует)
    app_version: str = ""       # р60 (я1): версия экспортёра для футера


@runtime_checkable
class ChatAdapter(Protocol):
    """Формальный протокол адаптера: пять методов, которых ждёт job_runner.

    Держит интерфейс: адаптер движка наследует BaseAdapter (а через него —
    этот протокол), а тест структуры сверяет сигнатуры всех пяти методов с
    протоколом (tests/test_structure.py, check_adapter_protocol). Состав
    словарей — в докстринге модуля."""

    def open(self, db_path: str | None, *,
             lang: str = "1") -> sqlite3.Connection:
        """Открыть базу: «путь не указан», «файл не найден», «не та база» —
        AdapterError (на языке lang — bug15, до экспорта тоже; язык — номер,
        WT20)."""
        ...

    def close(self, con: sqlite3.Connection) -> None:
        """Закрыть соединение; у ZCode — убрать временную копию, если читали из неё."""
        ...

    def list_chats(self, con: sqlite3.Connection,
                   index_db: str | None = None, *,
                   lang: str = "1") -> list[dict]:
        """Список чатов базы — строки для таблицы GUI (lang — язык
        интерфейса для сообщений движка — номер, WT20; bug15)."""
        ...

    def export_chat(self, con: sqlite3.Connection, chat_id: str,
                    out_dir: str | Path, options: ExportOptions,
                    index_db: str | None = None) -> dict:
        """Экспорт одного чата в папку (подпапка проекта): {"path", "requests"}."""
        ...

    def export_single_file(self, con: sqlite3.Connection,
                           out_dir: str | Path, options: ExportOptions,
                           chat_ids: list[str] | None = None,
                           include_subagents: bool = False,
                           index_db: str | None = None) -> dict:
        """Экспорт нескольких чатов (или всех) в один файл: {"path", "sessions", "requests"}."""
        ...


class BaseAdapter(ChatAdapter):
    """Общая часть адаптеров движков (раунд 2.05b, фаза E).

    База ведёт то, что у обоих движков одинаково; движок — то, что зависит
    от схемы его базы (кто что делает — таблица в докстринге модуля).
    Движок наследует этот класс и даёт своё:

    - list_chats и хуки: _connect, _pick_chat, _export_one,
      _pack_source, _export_pack;
    - _id_key — имя ключа id сессии в строках load_sessions;
    - две функции своего модуля как staticmethod: t (надписи) и
      build_filename (имя файла чата).

    Ошибки база составляет из надписей движка: t(key, *, lang, **kw) —
    функция перевода модуля движка (язык приходит параметром от
    опций и открытой базы — п.1.4 плана; AutoClaw 2.16b, ZCode 2.17b),
    поэтому общий код зовёт надписи как self.t, передавая lang."""

    _id_key: str  # "session_id" (AutoClaw) или "id" (ZCode) — задаёт движок
    # 2.30b (WT28): событие остановки — его кладёт job_runner на время
    # задания (кнопка «Прервать экспорт», отмена); адаптер передаёт событие
    # вниз в модульные функции движка (параметр stop), те зовут check_stop.
    # Атрибут класса: None — адаптер позвали без job_runner, остановки нет
    _stop_event: "threading.Event | None" = None

    def __init__(self) -> None:
        """Создать адаптер с пустым списком временных копий.

        _tmp_dirs — папки, заведённые для чтения заблокированной базы (их
        добавляет _connect движка ZCode); close() их убирает.
        warnings — предупреждения «тихих мест» (S1, 2.22b): кортежи
        («table», имя) / («column», таблица, имя) / («kind», значение) /
        («index»,); наполняют _connect (сверка схемы), индекс и чтение
        данных; показываются в строке состояния списка и в шапках
        экспорта этого открытия базы."""
        self._tmp_dirs: list[Path] = []
        self.warnings: list[tuple] = []

    def open(self, db_path: str | None, *,
             lang: str = "1") -> sqlite3.Connection:
        """Открыть базу: проверить путь, подключение поручить движку.

        Алгоритм:
        1) путь пуст (None или «») — AdapterError «не найдена база»;
        2) файла нет — AdapterError «файл базы не найден» с путём;
        3) иначе — _connect движка: соединение и его собственная проверка
           «та ли база» (AdapterError; у ZCode при блокировке — чтение
           временной копии).
        Путь приводится к Path, «~» раскрывается; тексты ошибок — на языке
        lang — НОМЕР языкового файла (WT20; bug15: до первого экспорта язык
        интерфейса, «1» — как раньше; на экспорте язык подписей совпадает
        с ним)."""
        db = Path(str(db_path)).expanduser() if db_path else None
        if db is None:
            raise AdapterError(self.t("err_no_db", lang=lang))
        if not db.is_file():
            raise AdapterError(self.t("err_db_missing", p=db, lang=lang))
        return self._connect(db, lang=lang)

    def close(self, con: sqlite3.Connection) -> None:
        """Закрыть соединение и убрать временные копии, сделанные при открытии.

        Алгоритм: закрыть соединение; удалить каждую папку из _tmp_dirs
        (ошибка удаления не прерывает закрытие — как было в коде движка
        ZCode) и очистить список."""
        con.close()
        for tmp in self._tmp_dirs:
            shutil.rmtree(tmp, ignore_errors=True)
        self._tmp_dirs.clear()

    def export_chat(self, con: sqlite3.Connection, chat_id: str,
                    out_dir: str | Path, options: ExportOptions,
                    index_db: str | None = None) -> dict:
        """Экспорт одного чата: выбрать чат, собрать путь, отдать результат.

        Алгоритм:
        1) язык подписей этого вызова — options.lang: он уходит вниз
           параметром (п.1.4 плана; 2.16b/2.17b);
        2) _pick_chat движка — строка сессии, имя проекта («» — вне
           проекта) и шапка чата; диалога нет или подходит несколько —
           AdapterError (там же);
        3) имя файла — build_filename движка; файл лежит в подпапке
           проекта (имя папки — filekit.safe_filename), вне проекта — прямо
           в папке экспорта. Пустое имя проекта НЕ превращать в папку:
           safe_filename("") даёт заглушку «chat» (баг 1.29b/1.30b — папка
           «chat» у одиночных чатов; раунды 25/29);
        4) _export_one движка рендерит и записывает файл (filekit.
           write_export: BOM по формату и флажку, суффикс « (1)» при
           занятом имени); 2.30b (WT28): адаптер передаёт вниз событие
           остановки (stop=self._stop_event) — перед записью движок
           проверяет его (check_stop): флаг поднят — ExportStopped, файл
           не начат;
        5) результат — полный путь файла и число ходов.
        Различия движков — в докстрингах их _pick_chat."""
        session, raw_sub, header = self._pick_chat(con, chat_id, index_db,
                                                   lang=options.lang)
        sub = filekit.safe_filename(raw_sub) if raw_sub else ""
        name = self.build_filename(session, options.fmt)
        out_path = Path(out_dir) / (Path(sub) / name if sub else name)
        path, count = self._export_one(con, session, out_path, options, header)
        return {"path": str(path.resolve()), "requests": count}

    def export_single_file(self, con: sqlite3.Connection,
                           out_dir: str | Path, options: ExportOptions,
                           chat_ids: list[str] | None = None,
                           include_subagents: bool = False,
                           index_db: str | None = None) -> dict:
        """Несколько чатов (или все) в один файл: выбрать чаты, собрать пак.

        Алгоритм:
        1) язык подписей этого вызова — options.lang (уходит вниз
           параметром; п.1.4 плана);
        2) _pack_source движка — сессии пака и контекст сборки (у AutoClaw
           имена проектов, у ZCode индекс): скрытые чаты входят только
           с include_subagents (по умолчанию исключены, как в таблице GUI;
           раунды 37/48/49);
        3) chat_ids задан — оставить только перечисленные, в порядке
           списка (раунд 20 — чекбокс «Экспорт в один файл»); неизвестные
           id пропускаются;
        4) не осталось ни одного — AdapterError «в базе нет ни одного
           диалога»;
        5) _export_pack движка собирает и записывает файл; 2.30b (WT28):
           адаптер передаёт вниз событие остановки (stop=self._stop_event)
           — при сборке пака движок проверяет его после каждого чата и
           перед записью (check_stop): флаг поднят — ExportStopped, пак
           не начат записью.
        Различия движков — в докстрингах их хуков."""
        sessions, context = self._pack_source(con, index_db, include_subagents)
        if chat_ids is not None:
            by_id = {s[self._id_key]: s for s in sessions}
            sessions = [by_id[cid] for cid in chat_ids if cid in by_id]
        if not sessions:
            raise AdapterError(self.t("err_no_sessions", lang=options.lang))
        return self._export_pack(con, sessions, Path(out_dir), options,
                                 chat_ids is not None, context)

    # ------------------------------------------------------- что даёт движок

    def _connect(self, db: Path, *, lang: str = "1") -> sqlite3.Connection:
        """Соединение с существующим файлом базы и проверка «та ли база»
        (AdapterError с надписью движка на языке lang — номере, bug15) — у
        каждого движка своя."""
        raise NotImplementedError

    def _pick_chat(self, con: sqlite3.Connection, chat_id: str,
                   index_db: str | None) -> tuple:
        """Найти чат по запросу: (строка сессии, имя проекта или «», шапка
        чата). Диалога нет или подходит несколько — AdapterError."""
        raise NotImplementedError

    def _export_one(self, con: sqlite3.Connection, session: sqlite3.Row,
                    out_path: Path, options: ExportOptions,
                    header: dict) -> tuple:
        """Отрендерить и записать один файл чата: (фактический путь, число
        ходов). 2.30b (WT28): движок передаёт в модульную функцию событие
        остановки self._stop_event — проверка перед записью (check_stop)."""
        raise NotImplementedError

    def _pack_source(self, con: sqlite3.Connection, index_db: str | None,
                     include_hidden: bool) -> tuple:
        """Сессии, из которых собирается пак, и контекст сборки: (список
        сессий, контекст). include_hidden — брать и скрытые чаты."""
        raise NotImplementedError

    def _export_pack(self, con: sqlite3.Connection, sessions: list,
                     out_dir: Path, options: ExportOptions, selected: bool,
                     context: dict) -> dict:
        """Собрать и записать пак: {"path", "sessions", "requests"}.
        selected — в паке выбранные чаты (не все): так подписывается
        заголовок файла. 2.30b (WT28): сборка пака проверяет событие
        остановки self._stop_event после каждого чата и перед записью
        (check_stop) — большой пак можно прервать, файла при этом нет."""
        raise NotImplementedError


def pick_session(sessions: list[sqlite3.Row], needle: str | None,
                 t: Callable[..., str], id_key: str,
                 fold_id: bool, *, lang: str) -> sqlite3.Row:
    """Найти строку сессии по запросу: id, начало id или часть названия —
    общий шаг движков в _pick_chat (раунд 2.06b, фаза F).

    Алгоритм — шаги сверху вниз, первый непустой результат выигрывает:
    1) сессий нет вообще — AdapterError «нет диалогов»;
    2) запрос пуст — первая сессия (список отсортирован по обновлению);
    3) id строго равен запросу, приведённому к нижнему регистру и без
       крайних пробелов, — первая такая. Как сравнивать id, решает движок
       (fold_id): False — как записан в базе (AutoClaw), True — без учёта
       регистра (ZCode);
    4) id, НАЧИНАЮЩИЕСЯ с запроса (без регистра): ровно одна — она
       (сокращённый id);
    5) название без регистра содержит запрос: ровно одна — она; несколько —
       AdapterError со списком подходящих (id и название каждого);
    6) ничего не подошло — AdapterError «диалог не найден».
    t — функция надписей движка; тексты ошибок — на языке lang (п.1.4-в);
    id_key — имя колонки id в строках load_sessions движка.

    Различие движков — только два параметра:
        движок     id_key       fold_id   точное совпадение id
        AutoClaw   session_id   False     с учётом регистра символов
        ZCode      id           True      без учёта регистра
    Доказательство неизменности — golden_206b.json (check_labels_common)."""
    if not sessions:
        raise AdapterError(t("err_no_sessions", lang=lang))
    if not needle:
        return sessions[0]
    needle_l = needle.strip().lower()
    if fold_id:
        exact = [s for s in sessions if s[id_key].lower() == needle_l]
    else:
        exact = [s for s in sessions if s[id_key] == needle_l]
    if exact:
        return exact[0]
    by_id = [s for s in sessions if s[id_key].lower().startswith(needle_l)]
    if len(by_id) == 1:
        return by_id[0]
    by_title = [s for s in sessions if needle_l in (s["title"] or "").lower()]
    if len(by_title) == 1:
        return by_title[0]
    if len(by_title) > 1:
        lines = "\n".join(f"  {s[id_key]}  {s['title']}" for s in by_title)
        raise AdapterError(t("err_ambiguous", lang=lang, lines=lines))
    raise AdapterError(t("err_not_found", lang=lang, needle=needle))


def adapter_for(mode: str) -> ChatAdapter:
    """Адаптер по имени режима GUI. Ленивый импорт — движки живут рядом."""
    if mode == "zcode":
        from zcode_export import ZCodeAdapter

        return ZCodeAdapter()
    from autoclaw_export import AutoClawAdapter

    return AutoClawAdapter()

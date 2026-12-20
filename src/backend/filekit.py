# -*- coding: utf-8 -*-
"""Файлы экспорта: имена, освобождение занятого имени и запись (раунд
2.03b, фаза B).

Сюда вынесено то, что дословно повторялось в движках AutoClaw и ZCode.
Исключение — write_export: она была только в движке ZCode, а движок
AutoClaw делал те же шаги строками в export_one; теперь обе зовут её.

Различия движков здесь только две, и обе — параметры build_filename:
префикс имени (AC- / ZC-) и поле даты, причём дата у движков разного
типа (строка ISO у AutoClaw, миллисекунды у ZCode) — поэтому функций
даты две. От языка и надписей ничего здесь не зависит.

Значения на фиксированных входах записаны в
frontend/tests/golden_203b.json и проверяются tests/test_structure.py.

Подпись экспортёра (строка «Z.ai Chats Exporter by …», её место в шапке
и в конце чата) — не здесь, а в headerkit.py.
"""
from __future__ import annotations

import re
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Callable

import os
import textfmt

# Дата не определена: значения нет, оно пустое или не разобралось
NO_DATE = "0000-00-00"

# Символы, запрещённые в имени файла Windows
FORBIDDEN_CHARS_RE = re.compile(r'[\\/:*?"<>|]')
# Любые пробельные символы подряд (в том числе табуляция)
SPACES_RE = re.compile(r"\s+")

# Зарезервированные имена устройств Windows (bug7): папка/файл с таким
# именем не создаётся — в любом регистре и даже с расширением (важен
# ствол до первой точки). Лечится «_» после ствола: CON -> CON_.
RESERVED_STEMS = {"CON", "PRN", "AUX", "NUL"} | {
    f"{base}{n}" for base in ("COM", "LPT") for n in range(1, 10)}


def _unreserve(name: str) -> str:
    """К зарезервированному стволу имени добавить «_» (bug7): CON -> CON_,
    con.txt -> con_.txt. Посторонние имена (CONSOLE, COM2X, MyCON)
    возвращаются как есть. Windows решает по стволу до первой точки,
    поэтому «_» встаёт после ствола, а не в конец имени."""
    if name.split(".", 1)[0].upper() in RESERVED_STEMS:
        head, dot, tail = name.partition(".")
        return head + "_" + dot + tail
    return name


# 2.32b (bug61): длинные пути Windows. Обычный путь не длиннее MAX_PATH
# (260 знаков вместе с завершающим нулём): файл с более длинным путём на
# диске есть, а обычные вызовы его не видят (WinError 3 «Системе не
# удаётся найти указанный путь» — находка 11.12.2026: вложение AutoClaw
# «Аудит обзора Kimi — …docx» с путём 273 знака). Путь с префиксом
# «двойной слеш, вопрос, слеш» Windows длинным лимитом не ограничивает.
# Префикс ставится, только когда без него может не сработать (длиннее
# LONG_PATH_SAFE), — короткие пути идут как прежде, байт-в-байт.
LONG_PATH_SAFE = 247
_LONG_PREFIX = "\\\\?\\"


def long_path(path) -> str:
    """Путь строкой для вызовов операционной системы: длиннее
    LONG_PATH_SAFE знаков — с префиксом длинного пути Windows (bug61,
    2.32b), иначе как есть. Уже с префиксом — как есть. Сетевые пути
    (два слеша в начале) и относительные не трогаются (префикс для них
    другой либо не нужен)."""
    text = str(path)
    if len(text) <= LONG_PATH_SAFE or text.startswith(
            ("\\\\", _LONG_PREFIX)):
        return text
    if len(text) >= 2 and text[1] == ":":          # только абсолютный «X:»
        return _LONG_PREFIX + text
    return text


def read_error(exc: BaseException) -> str:
    """Причина неудачи чтения файла из исключения Python (запас — когда
    системный признак file_reason недоступен: не Windows, вызов не
    удался), 2.32b, план Р6.1.18.: имя исключения и её код —
    «FileNotFoundError 2», «PermissionError 13». Текст str(exc) не
    берётся: у коротких путей он английский и повторяет путь файла."""
    code = getattr(exc, "winerror", None)
    if code is None:
        code = getattr(exc, "errno", None)
    kind = type(exc).__name__
    return f"{kind} {code}" if code is not None else kind


def _system_message(code: int) -> str:
    """Текст кода ошибки словами Windows на языке системы (FormatMessage),
    пробелы сведены, точка в конце убрана; текста нет — пустая строка."""
    try:
        import ctypes
        from ctypes import wintypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.FormatMessageW.argtypes = [
            wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD,
            wintypes.LPWSTR, wintypes.DWORD, wintypes.LPVOID]
        kernel32.FormatMessageW.restype = wintypes.DWORD
        buf = ctypes.create_unicode_buffer(600)
        n = kernel32.FormatMessageW(0x1000 | 0x200, None, code, 0, buf, 600,
                                    None)
        return " ".join(buf.value[:n].strip().split()).rstrip(".") if n else ""
    except Exception:                                # noqa: BLE001 — не Windows
        return ""


def file_reason(path) -> str:
    """Почему файл по пути path не читается — признак Windows на языке
    системы и с её кодом (2.32b, план Р6.1.18.: «Системе не удается найти
    указанный путь (Windows 3)», «Отказано в доступе (Windows 5)», «Не
    удается найти указанный файл (Windows 2)»; папка — «это папка, не
    файл»). Файл на коротком пути Python отдаёт английским текстом без
    кода Windows и одинаково для «нет доступа» и «это папка» — поэтому
    признак спрашивается у системы: GetFileAttributesW (есть ли путь и не
    папка ли), затем открытие на чтение (CreateFileW: занят, нет прав).
    Путь длиннее LONG_PATH_SAFE — с префиксом длинного пути (bug61), как
    его читает программа. Признак недоступен (не Windows, ошибка вызова)
    — пустая строка: печатается запас read_error."""
    try:
        import ctypes
        from ctypes import wintypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetFileAttributesW.argtypes = [wintypes.LPCWSTR]
        kernel32.GetFileAttributesW.restype = wintypes.DWORD
        kernel32.CreateFileW.argtypes = [
            wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
            wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        kernel32.CreateFileW.restype = wintypes.HANDLE
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        INVALID = 0xFFFFFFFF
        DIRECTORY = 0x10
        GENERIC_READ, SHARE_ALL = 0x80000000, 7
        OPEN_EXISTING, BACKUP_SEMANTICS = 3, 0x02000000
        attrs = kernel32.GetFileAttributesW(long_path(path))
        err = ctypes.get_last_error()
        if attrs == INVALID:
            text = _system_message(err)
            return f"{text} (Windows {err})" if text else f"Windows {err}"
        if attrs & DIRECTORY:
            return "это папка, не файл"
        handle = kernel32.CreateFileW(long_path(path), GENERIC_READ,
                                      SHARE_ALL, None, OPEN_EXISTING,
                                      BACKUP_SEMANTICS, None)
        if handle is None or handle == -1 or handle == INVALID:
            err = ctypes.get_last_error()
            text = _system_message(err)
            return f"{text} (Windows {err})" if text else f"Windows {err}"
        kernel32.CloseHandle(handle)
        return ""               # файл открывается: причина чтения не в нём
    except Exception:                                # noqa: BLE001
        return ""


# ------------------------------------------------------------- дата в имени


def file_date_iso(iso: str | None) -> str:
    """Дата в формате ГГГГ-ММ-ДД по местному времени — из строки ISO 8601
    (так хранит даты AutoClaw: created_at, updated_at).

    Алгоритм:
    1) пустое значение (None, пустая строка, 0) — заглушка 0000-00-00;
    2) разобрать строку ISO 8601 (конец «Z» заранее заменён на «+00:00»),
       привести к местному поясу: запись с поясом даёт дату этого пояса,
       запись без пояса считается уже местной; дата вне диапазона
       системной функции времени Windows (раньше 1970, позже 3000-го) —
       по UTC (to_local_or_utc, KNOWN_BUGS bug6, исправлено в 2.13b);
    3) неразборчивая дата (ValueError — буквы, 30 февраля, 25 часов) —
       заглушка;
    4) собрать год, месяц и день с нулями слева (год — четыре цифры).

    Не строка на входе по-прежнему даёт AttributeError выше (так было).
    """
    if not iso:
        return NO_DATE
    try:
        dt = textfmt.to_local_or_utc(
            datetime.fromisoformat(iso.replace("Z", "+00:00")))
    except ValueError:
        return NO_DATE
    return f"{dt.year:04d}-{dt.month:02d}-{dt.day:02d}"


def file_date_ms(ms: int) -> str:
    """Дата в формате ГГГГ-ММ-ДД по местному времени — из числа эпохи в
    миллисекундах (так хранит даты ZCode: time_created, time_updated).

    Алгоритм: превратить значение в момент времени (textfmt.ms_to_dt);
    не вышло или значение пустое — заглушка 0000-00-00; иначе — дата
    методом strftime («%Y-%m-%d»)."""
    dt = textfmt.ms_to_dt(ms)
    return dt.strftime("%Y-%m-%d") if dt else NO_DATE


# ------------------------------------------------------------- имена


def safe_filename(title: str, limit: int = 80) -> str:
    """Название чата или проекта как имя файла: запрещённые символы
    заменяются, длина ограничивается.

    Алгоритм:
    1) пустое значение (None) считать пустой строкой; каждый символ,
       запрещённый в имени файла Windows (обратный слэш, / : * ? < > | и
       двойная кавычка), заменить знаком подчёркивания;
    2) переводы строки и возвраты каретки — пробелами; любые пробельные
       символы подряд (в том числе табуляция) — одним пробелом;
    3) убрать пробелы по краям, затем точки и пробелы в конце (Windows не
       принимает имя, оканчивающееся точкой или пробелом);
    4) длиннее limit символов — обрезать до limit и снова убрать точки
       и пробелы в конце;
    5) пусто (было пустым или состояло из одних точек) — заглушка «chat».

    Зарезервированные имена устройств Windows (CON, NUL, PRN, AUX,
    COM1-9, LPT1-9) дополняются знаком «_» после ствола (CON -> CON_,
    con.txt -> con_.txt; KNOWN_BUGS bug7, исправлено в 2.13b — раньше
    подпапка проекта с таким именем не создавалась, а с NUL «создавалась»
    без ошибки, но на диске её не было). Посторонние имена, где
    зарезервированное слово лишь часть (CONSOLE, COM2X, MyCON), не
    трогаются.
    """
    name = FORBIDDEN_CHARS_RE.sub("_", title or "")
    name = name.replace("\r", " ").replace("\n", " ")
    name = SPACES_RE.sub(" ", name).strip().rstrip(". ")
    if len(name) > limit:
        name = name[:limit].rstrip(". ")
    name = _unreserve(name)   # bug7 (2.13b): CON -> CON_
    return name or "chat"


def build_filename(session: sqlite3.Row, fmt: str, used: set[str] | None = None, *,
                   prefix: str, date_key: str,
                   date_of: Callable[[str | int], str]) -> str:
    """Имя файла чата: «AC-2026-09-03 название чата.md» — без расширения
    пути. Расширение — формат экспорта (fmt).

    Алгоритм:
    1) основа = префикс движка + дата поля date_key (функцией date_of) +
       пробел + безопасное название (safe_filename). р36: между датой и
       названием пробел, а не тире (решение владельца);
    2) если передано множество занятых имён used и основа там уже есть —
       добавлять «-2», «-3», … до первого свободного имени;
    3) итоговое имя занести в used (если передано) и вернуть с точкой и
       форматом.

    Различия движков — параметрами, у каждого движка своя короткая
    обёртка: AutoClaw — prefix «AC-», поле created_at, дата из строки ISO
    (file_date_iso); ZCode — prefix «ZC-», поле time_created, дата из
    миллисекунд (file_date_ms)."""
    base = f"{prefix}{date_of(session[date_key])} {safe_filename(session['title'])}"
    name = base
    counter = 2
    while used is not None and name in used:
        name = f"{base}-{counter}"
        counter += 1
    if used is not None:
        used.add(name)
    return f"{name}.{fmt}"


def unique_path(path: Path) -> Path:
    """Путь, свободный на диске: к занятому имени добавляются суффиксы
    « (1)», « (2)», … (ER-5: не перезаписывать существующее).

    Алгоритм: если по пути ничего нет — вернуть его же; иначе брать
    «<имя без расширения> (N)<расширение>» с N от 1 и вверх до первого
    свободного. Занятым считается всё, что видит exists(), — в том числе
    папка с таким именем. Подводный камень: имя вида «.hidden» не имеет
    расширения, суффикс встаёт в конец — «.hidden (1)».
    (В движке AutoClaw stem/suffix/parent брались на каждом обороте —
    результат тот же; оставлен вариант движка ZCode.)"""
    if not path.exists():
        return path
    stem, suffix, parent = path.stem, path.suffix, path.parent
    counter = 1
    while True:
        candidate = parent / f"{stem} ({counter}){suffix}"
        if not candidate.exists():
            return candidate
        counter += 1


# ------------------------------------------------------------- запись


def use_bom(fmt: str, bom: bool) -> bool:
    """Нужен ли BOM в начале файла: по флагу опций, но не в json (ER-3,
    раунд 19: BOM ломает чтение JSON) и не в html (WT4 этап 2, 2.24b:
    BOM к HTML не относится — как к json). Сравнение с «json» точное —
    «JSON» считается другим форматом. От языка не зависит."""
    return bool(bom) and fmt not in ("json", "html")


# 2.30b (WT28): крючок места записи. Пока он None (все вызывающие вне
# job_runner: тесты, съём эталона), write_export работает как прежде.
# job_runner на время задания ставит сюда свой метод: write_export зовёт
# крючок с фактическим путём ДО открытия файла и с None — после записи.
# Так runner знает, какой файл рабочий поток пишет в момент
# принудительной остановки, и стирает недописанный (ступень 2). Если
# запись оборвалась исключением (в том числе принудительной остановкой),
# крючок с None не вызывается — пометка остаётся, это и есть сигнал
# «файл недописан».
write_hook: Callable[[Path | None], None] | None = None


def write_export(path: Path, body: str, fmt: str, bom: bool) -> Path:
    """Записать текст экспорта в файл и вернуть фактический путь.

    Алгоритм:
    1) освободить имя (unique_path — суффикс « (1)», если оно занято);
    2) создать папку вместе с родительскими;
    3) для MD, TXT и HTML привести текст к канону решения 2 (KNOWN_BUGS
       bug2/bug3, исправлено в 2.14b; html — 2.24b: концы строк и NUL как у
       MD): несколько CR перед LF дают один разрыв
       (\r\r\n -> \n — лишний CR отброшен), одиночный CR становится
       отдельной строкой (\r -> \n), NUL — видимым знаком «␀»;
       JSON не трогается: управляющие символы там записаны
       escape-последовательностями (допущение 1);
    4) для TXT — принудительный перенос строк не длиннее 120 литер
       (textfmt.wrap_txt; 2.30b, WT30, решение владельца). Здесь одна
       точка на все TXT-выходы программы: иной записи экспортных файлов
       в backend нет (write_text один — этот), футер уже присоединён,
       канон концов строк уже применён, поэтому миновать точку нельзя;
       MD, JSON и HTML пишутся байт-в-байт как прежде;
    5) записать текст в кодировке UTF-8 — с BOM в начале или без него,
       по use_bom. Файл открывается в текстовом режиме: на Windows
       переводы строки становятся CR LF — каждая строка оканчивается
       CR-LF (решение владельца о концах строк, FIXES_PLAN.md §2.2);
    6) 2.30b (WT28): место записи — модульный крючок write_hook (его
       ставит job_runner): вызов с фактическим путём до открытия файла и
       с None после записи; крючок None — шага нет, для остальных
       вызывающих ничего не меняется. Недописанного файла проверка
       остановки не оставляет: она в движках, до вызова write_export."""
    if fmt in ("md", "txt", "html"):
        body = re.sub(r"\r+\n", "\n", body)
        body = body.replace("\r", "\n")
        body = body.replace("\x00", "␀")
    if fmt == "txt":  # 2.30b (WT30): после футера, перед записью файла
        body = textfmt.wrap_txt(body)
    path = unique_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    hook = write_hook   # 2.30b (WT28): до открытия файла — «пишется этот путь»
    if hook is not None:
        hook(path)
    path.write_text(body, encoding="utf-8-sig" if use_bom(fmt, bom) else "utf-8")
    if hook is not None:   # записано целиком — пометка снята
        hook(None)
    return path


# ------------------------------------------------- копия файлов чата

# 2.31b (WT24): файл больше этого размера не копируется — «файл
# пропущен: он больше 10МБ» (решение владельца; в итог шапки не входит).
COPY_LIMIT = 10 * 1024 * 1024


class CopyNote:
    """Решение по одному вложению при копировании файлов чата (WT24).

    status — «ok» (копия записана), «missing» (файла на диске нет) или
    «large» (файл больше COPY_LIMIT). rel — путь копии относительно
    файла чата, с косыми чертами («имя.files/отчёт.txt»); у пака —
    «пак.files/подпапка чата/имя»; пусто, если копии нет. viewer — путь
    страницы-просмотрщика текстового файла рядом с копией (только для
    HTML-экспорта; без сценариев), пусто, если страницы нет. alias — имя
    файла копии для строки вложения, когда отображаемое имя вложения —
    заглушка (вставленная картинка без имени): копия названа иначе, и её
    имя печатается в скобках после отображаемого (решение владельца
    11.12.2026); пусто — у остальных вложений и без копии. Заполняет
    движок (у которого есть отображаемое имя), не copy_chat_files.

    С 2.32b: src — полный путь копии на диске без префикса длинного
    пути (пересчёт решений более поздних форматов серии — от нового
    места файла чата к src), пусто, если копии нет; text — истина,
    если файл текстовый (media text/*) и непустой — кандидат на
    страницу-просмотрщик."""

    __slots__ = ("status", "rel", "viewer", "alias", "src", "text")

    def __init__(self, status: str, rel: str = "", viewer: str = "",
                 alias: str = "", src: str = "", text: bool = False) -> None:
        self.status = status
        self.rel = rel
        self.viewer = viewer
        self.alias = alias
        self.src = src
        self.text = text


class CopyTable(dict):
    """Таблица решений copy_chat_files (WT24): {ключ вложения: CopyNote}.
    Обычный код работает с ней как со словарём. С 2.32b (bug63) несёт
    ещё папку копий folder (полный путь первого формата серии) и признак
    earlier — истина у пересчитанной таблицы более позднего формата
    (копии уже сделаны первым форматом). 2.33b (bug66, решение
    владельца): totals — итог первого копирования (copy_totals таблицы
    первого формата); печатается во всех форматах серии одними и теми
    же числами — «Файлы чата: скопировано N, недоступно M», в том числе
    при нуле копий (строки «скопировано ранее» больше нет)."""

    def __init__(self, *args, folder: "Path | None" = None,
                 earlier: bool = False,
                 totals: "tuple | None" = None) -> None:
        super().__init__(*args)
        self.folder = folder
        self.earlier = earlier
        self.totals = totals


def copy_totals(copies: dict) -> tuple:
    """Итог шапки «Файлы чата: скопировано N, недоступно M» (WT24,
    решение владельца): (N, M) — копии и недоступные по таблице решений
    copy_chat_files; пропущенные (больше COPY_LIMIT) в итог не входят.
    С 2.32b (bug63): скопировано — число разных копий (разных rel):
    решения нескольких вложений могут ссылаться на одну копию (то же
    содержимое). Повторы пути и вложения без пути считаются по одному
    разу — как в таблице решений."""
    copied = len({note.rel for note in copies.values()
                  if note.status == "ok"})
    missing = sum(1 for note in copies.values() if note.status == "missing")
    return copied, missing


# 2.32b (bug63): копии файлов чата делаются один раз за серию форматов
# (первым форматом с флажком «Копировать файлы чата»). Модульный объект
# по образцу write_hook: job_runner на время задания ставит сюда словарь
# {series_key: таблица решений первого формата} и снимает (None в
# finally и в _abandon); вне runner он None — каждый вызов
# copy_chat_files копирует как прежде.
copy_series: "dict[str, CopyTable] | None" = None


def _copy_same(candidate: Path, path: "Path | None",
               blob: "bytes | None") -> bool:
    """Содержимое существующего кандидата совпадает с источником?
    (2.32b, bug63: имя копии — по содержимому, то же содержимое не
    плодит новых копий.) Сравнение: источник-путь — сначала размер,
    затем байты (порциями по 64К); источник-байты — с байтами файла.
    Кандидат — папка или не читается: считается другим содержимым.
    Пути — через long_path (bug61)."""
    try:
        cand = Path(long_path(candidate))
        if blob is not None:
            return cand.read_bytes() == blob
        src = Path(long_path(path))
        if cand.stat().st_size != src.stat().st_size:
            return False
        with open(src, "rb") as fa, open(cand, "rb") as fb:
            while True:
                a = fa.read(1 << 16)
                b = fb.read(1 << 16)
                if a != b:
                    return False
                if not a:
                    return True
    except OSError:
        return False


def copy_chat_files(items: list, folder: Path, rel_prefix: str,
                    viewer_builder: "Callable[[str, str], str] | None" = None,
                    subfolder: str = "", warnings=None,
                    series_key: str = "") -> dict:
    """Скопировать вложения пользователя в папку «<имя файла чата>.files»
    (WT24, 2.31b) и вернуть таблицу решений по ключам вложений
    (с 2.32b — CopyTable).

    items — список четвёрок (ключ, имя, media, источник): ключ —
    значение path вложения (в таблице решений и в пометках строк), имя —
    имя файла в папке (уже с расширением; пустое или совпавшее с
    путём-заглушкой движок заменяет до вызова), media — тип носителя
    вложения (mime), источник — Path существующего файла либо bytes
    (вставленная картинка из data-URL). folder — папка копий
    (рядом с файлом чата); создаётся лениво, при первой копии, — пустая
    папка не создаётся (решение владельца). rel_prefix — приставка
    относительного пути: у одиночного чата и у пака md/txt/json —
    пустая (путь от файла чата/пака), у чата внутри папки HTML-пака —
    «..» (папка копий рядом с папкой пака). subfolder — подпапка чата
    внутри папки копий пака (имя файла чата без расширения); у
    одиночного чата пустая. viewer_builder — сборщик страницы-
    просмотрщика текстового файла (media text/*): получает (имя файла,
    текст), возвращает готовый HTML — пишется рядом с копией
    («<имя>.viewer.html»); None — страницы не пишутся (md/txt/json).
    warnings — список, куда добавляются кортежи («file», путь без
    префикса, причина) при неудаче чтения источника (2.32b, Р6.1.18. —
    предупреждение в шапке экспорта); None — не собираются.

    Правила (решения владельца, шаг 6 раунда 2.31b + шаг 7 раунда
    2.32b): файла нет или не читается — не копируется («missing»),
    причина — в warnings (file_reason, запас read_error); больше
    COPY_LIMIT — не копируется («large», в итог шапки не входит);
    имя занято — по содержимому (bug63): первый кандидат «имя», чьё
    содержимое то же, — используется (новая копия не пишется, решение
    ссылается на существующий файл), иначе первый свободный «имя (2)»,
    «имя (3)», … — суффикса « (1)» больше не бывает; содержимое
    копируется байт-в-байт (shutil.copy2 — с временами файла); все
    обращения к диску — через long_path (bug61). Повтор ключа (тот же
    файл приложен дважды) — одна копия, оба вложения ссылаются на неё.
    Серия (bug63, пункт «б»): copy_series задан и series_key непустой —
    копии этого ключа уже делались первым форматом, ничего не
    копируется, возвращается пересчитанная таблица (_copy_series_table)
    с earlier; иначе — скопировать и запомнить. Возвращает
    CopyTable({ключ: CopyNote})."""
    if copy_series is not None and series_key:
        base = copy_series.get(series_key)
        if base is not None:
            return _copy_series_table(base, folder, rel_prefix,
                                      viewer_builder)
    out = CopyTable(folder=folder)
    target = folder / subfolder if subfolder else folder
    made = False
    for key, name, media, source in items:
        if key in out:
            continue
        blob: bytes | None = None
        path: Path | None = None
        if isinstance(source, bytes):
            blob = source
            size = len(source)
        elif source is not None:
            path = source
            try:
                size = Path(long_path(path)).stat().st_size
            except OSError:
                # 2.33b (bug66, решение владельца): подробные строки о
                # непрочитанных файлах из шапки убраны — недоступность
                # видна в строке вложения («файл недоступен»)
                out[key] = CopyNote("missing")
                continue
        else:
            out[key] = CopyNote("missing")
            continue
        if size > COPY_LIMIT:
            out[key] = CopyNote("large")
            continue
        if not made:
            Path(long_path(target)).mkdir(parents=True, exist_ok=True)
            made = True
        # имя — по содержимому (bug63): первый кандидат с тем же
        # содержимым — используется без новой копии; иначе первый
        # свободный «имя (2)», « (3)», … (первый файл без номера)
        stem, suffix = Path(name).stem, Path(name).suffix
        candidate = target / name
        counter = 1
        reuse = False
        while candidate.exists():
            if _copy_same(candidate, path, blob):
                reuse = True
                break
            counter += 1
            candidate = target / f"{stem} ({counter}){suffix}"
        if not reuse:
            try:
                if blob is not None:
                    Path(long_path(candidate)).write_bytes(blob)
                else:
                    shutil.copy2(long_path(path), long_path(candidate))
            except OSError:
                # 2.33b (bug66): подробное предупреждение не добавляется
                out[key] = CopyNote("missing")
                continue
        # текстовый и непустой — кандидат на страницу-просмотрщика
        decoded = None
        if (media or "").lower().startswith("text/"):
            if blob is not None:
                decoded = _viewer_text(None, blob)
            else:
                try:
                    decoded = _viewer_text(candidate, None)
                except OSError:
                    decoded = None
        prefix = f"{rel_prefix}/" if rel_prefix else ""
        middle = f"{subfolder}/" if subfolder else ""
        rel = f"{prefix}{folder.name}/{middle}{candidate.name}"
        viewer = ""
        if viewer_builder is not None and decoded is not None:
            page = candidate.with_name(candidate.name + ".viewer.html")
            Path(long_path(page)).write_text(
                viewer_builder(candidate.name, decoded), encoding="utf-8")
            viewer = f"{prefix}{folder.name}/{middle}{page.name}"
        out[key] = CopyNote("ok", rel, viewer,
                            src=os.path.abspath(candidate),
                            text=decoded is not None)
    out.totals = copy_totals(out)
    if copy_series is not None and series_key:
        copy_series[series_key] = out
    return out


def _copy_series_table(base: "CopyTable", folder: Path, rel_prefix: str,
                       viewer_builder: "Callable[[str, str], str] | None",
                       ) -> "CopyTable":
    """Таблица решений для более позднего формата серии (2.32b, bug63,
    пункт «б»): копии уже сделаны первым форматом — ничего не
    копируется; решения «ok» пересчитываются: относительный путь от
    папки нового файла чата до src (rel_prefix сверху, косые черты);
    страница-просмотрщик: viewer_builder передан и решение text —
    страница рядом с копией, нет — дописывается из текста копии;
    viewer_builder не передан — в viewer ссылка на сам файл.
    «missing» и «large» переходят как есть; предупреждения не
    добавляются. folder — папка первого формата, earlier — истина;
    totals — итог первого копирования (2.33b, bug66: все форматы серии
    печатают одни и те же числа)."""
    out = CopyTable(folder=base.folder, earlier=True, totals=base.totals)
    fromdir = os.path.abspath(str(folder.parent))
    for key, note in base.items():
        if note.status != "ok":
            out[key] = CopyNote(note.status)
            continue
        candidate = Path(note.src)
        rel = os.path.relpath(str(candidate), fromdir).replace("\\", "/")
        if rel_prefix:
            rel = f"{rel_prefix}/{rel}"
        viewer = ""
        if viewer_builder is None:
            viewer = rel                       # ссылка на сам файл
        elif note.text:
            page = candidate.with_name(candidate.name + ".viewer.html")
            if not Path(long_path(page)).exists():
                try:
                    decoded = _viewer_text(candidate, None)
                except OSError:
                    decoded = None
                if decoded is not None:
                    Path(long_path(page)).write_text(
                        viewer_builder(candidate.name, decoded),
                        encoding="utf-8")
            if Path(long_path(page)).exists():
                viewer = f"{rel}.viewer.html"
        out[key] = CopyNote("ok", rel, viewer, src=note.src,
                            text=note.text)
    return out


def _viewer_text(path: "Path | None", blob: "bytes | None") -> "str | None":
    """Текст копии для страницы-просмотрщика: UTF-8 с заменой нечитаемых
    знаков; BOM убирается; NUL — видимым знаком, как в текстах экспорта.
    Пустой файл — не текст: страницы не будет (None). Чтение с диска —
    через long_path (bug61, 2.32b)."""
    if blob is None and path is not None:
        blob = Path(long_path(path)).read_bytes()
    text = (blob or b"").decode("utf-8", "replace")
    if text.startswith("﻿"):
        text = text[1:]
    text = text.replace("\x00", "␀")
    return text if text.strip() else None

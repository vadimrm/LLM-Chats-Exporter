# -*- coding: utf-8 -*-
"""Настройки GUI: ExportChat.cfg рядом с exe (портативно, раунды 12–13;
имя и BOM — раунд 19). При запуске из исходников — в корне репозитория.
%APPDATA% и реестр НЕ используются вообще (решение владельца, раунд 13):
нет конфига — создаётся с нуля на месте.

Файл — UTF-8 С BOM (решение владельца, раунд 19): Блокнот старых Windows
(8.1) без BOM не распознаёт UTF-8; читатель (utf-8-sig) терпит и файл
без BOM. Внутри — обычный JSON.

ВАЖНО: пути баз AutoClaw/ZCode здесь — пути МАСТЕР-ИСТОЧНИКОВ (р46):
программа читает их только при импорте локальной копии и работает
исключительно со своими копиями в подпапках AutoClawData/ZCodeData
(config.data_dir; имена фиксированы, в конфиг не записываются).
Версия 8 формата настроек (WT4 этап 2, 2.24b: в списке export_formats
может быть html; отдельной колонки опций у html нет — его опции всегда
опции колонки md, поэтому options остаются md/txt/json; v7 читается
с миграцией — только номер версии). Версия 9 (WT19, 2.25b: язык
хранится НОМЕРОМ языкового файла «1»/«2»/«3» вместо ru/en/zh —
миграция v8 → v9 переводит прежние значения). Версия 10 (2.30b, WT26:
у html СВОЯ колонка опций — в options четвёртая группа html, и в каждой
группе новый ключ copy_files — «Копировать файлы чата», первый ряд
матрицы, только html, по умолчанию выключен; v9 читается с миграцией:
нет группы html — копия группы md с выключенным bom, нет ключа
copy_files — добавляется выключенным; результат экспорта у пользователя
не меняется — html прежде читал колонку md). Версия 7 (р81: удалён ключ
no_files; v6 читается с миграцией — просто выкинуть no_files). Прежняя
история: раунд 19 —
начали с чистого листа; р36 — db_path → db_path_autoclaw; р44 —
last_mode: GUI открывается в режиме последней сессии; р46 —
db_path_zcode_index удалён (tasks-index выводится из пути мастера и
копируется при импорте), ключ last_mode при мусоре не сбрасывается —
решает App).
"""
from __future__ import annotations

import copy
import json
import os
import sys
from pathlib import Path

# Исходники: таблица опций лежит в backend/ рядом с frontend/ (п.1.1
# плана work_docs/work_plan.txt; backend не импортирует frontend). В
# замороженном exe модуль даёт PyInstaller — вставка пути безвредна
# (тот же приём, что в job_runner.py).
_BACKEND = str(Path(__file__).resolve().parents[1] / "backend")
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)

import options_table  # noqa: E402

# Столбцы матрицы опций окна и группы options настроек. 2.30b (WT26):
# у html СВОЯ колонка (решение владельца) — md, txt, json, html; прежде
# (WT4 этап 2, 2.24b – 2.29b) отдельной колонки у html не было, его опции
# всегда были опциями колонки Markdown на момент экспорта.
FORMATS = ("md", "txt", "json", "html")
# Форматы, которые можно отмечать в окне (WT4 этап 2, 2.24b: + html). С
# 2.30b (WT26) html — и в ряду форматов, и в матрице опций, поэтому список
# совпадает с FORMATS; имя оставлено: его импортируют окно и тесты.
EXPORT_FORMATS = FORMATS
# р81 (п.4): no_files («Скрыть блоки файлов») удалён — файловые блоки
# показываются всегда; cfg v10 (2.30b, WT26: группа html, ключ copy_files);
# v9 (WT19, 2.25b: язык номером файла lang.N; v8 читается с миграцией
# ru/en/zh → 1/2/3); v8 (2.24b: html в export_formats — только номером
# версии); v6 — выкинуть no_files (см. load).
# п.1.1 плана: ключи флагов матрицы — флаговые строки таблицы опций
# (ctx — р43: «Только актуальный контекст», ключ context_view в настройках)
OPTION_KEYS = tuple(row.cfg_key for row in options_table.OPTIONS
                    if row.kind == "flag")

# п.1.1 плана: умолчания настроек — из таблицы опций (порядок ключей —
# порядок флаговых строк; файл настроек остаётся байт-в-байт тем же)
_OPTION_FLAGS = tuple(row for row in options_table.OPTIONS
                      if row.kind == "flag")
_LIMIT_DEFAULT = next(row.default for row in options_table.OPTIONS
                      if row.kind == "limit")

# р83 (п.2, владелец): строки из конфигов/языковых файлов длиннее
# LONG_STRING_LIMIT литер обрезаются (хвост отбрасывается); имена файлов
# фиксируются здесь — App показывает жёлтую ноту «Слишком длинные строки
# в файле: …». Единый реестр для config/i18n/db_profiles.
LONG_STRING_LIMIT = 500
LONG_STRING_FILES: list[str] = []


def clip_long(value: object, filename: str) -> object:
    """Обрезает строку до LONG_STRING_LIMIT литер (раунд 83, п.2 владельца); не-строки проходят как есть.

    Алгоритм:
    1) не строка или укладывается в лимит — вернуть без изменений;
    2) иначе записать имя файла в общий реестр LONG_STRING_FILES (один раз,
       без дублей): по нему App покажет жёлтую ноту «Слишком длинные строки
       в файле»;
    3) вернуть начало строки до лимита, хвост отбрасывается.
    Это защита от случайного мусора в рукотворных файлах, не от
    злоумышленника: реестр — обычный список в памяти.
    """
    if not isinstance(value, str) or len(value) <= LONG_STRING_LIMIT:
        return value
    if filename not in LONG_STRING_FILES:
        LONG_STRING_FILES.append(filename)
    return value[:LONG_STRING_LIMIT]


def clip_tree(node: object, filename: str) -> object:
    """Рекурсивно обрезает все строки-ЗНАЧЕНИЯ в дереве из словарей и списков; ключи не трогает.

    Алгоритм: словарь — новый словарь с теми же ключами и обработанными
    значениями; список — новый список из обработанных элементов; всё
    остальное — clip_long (строки обрежутся, прочие типы пройдут как есть).
    """
    if isinstance(node, dict):
        return {k: clip_tree(v, filename) for k, v in node.items()}
    if isinstance(node, list):
        return [clip_tree(v, filename) for v in node]
    return clip_long(node, filename)

# BOM в JSON невозможен (гарантия адаптеров) — в GUI ячейка серая, значение False.
# То же в HTML (BOM к HTML не относится) и у copy_files вне html.
DEFAULTS: dict = {
    "_version": 11,                     # 2.36rc (bug80): ключ column_widths; 10 — 2.30b (WT26): четвёртая группа options — html
    "lang": "1",                        # номер языкового файла lang.N (WT19)
    "output_dir": "",                   # пусто → default_output_dir()
    "db_path_autoclaw": "",             # AutoClaw runtime.sqlite; пусто → авто-поиск
    "db_path_zcode": "",                # ZCode db.sqlite; пусто → авто-поиск
    "export_formats": ["md", "txt"],    # какие форматы производить (html — 2.24b)
    "options": {                        # поформатная матрица опций:
                                        # ключи и умолчания — из таблицы (п.1.1);
                                        # html (2.30b, WT26) — как md, кроме bom
        fmt: {row.cfg_key: (row.default if fmt in row.formats else False)
              for row in _OPTION_FLAGS}
        for fmt in FORMATS
    },
    "tool_limit": _LIMIT_DEFAULT,       # обрезка результата инструмента
    "window_geometry": "",              # "ШИРИНАxВЫСОТА+X+Y"
    "column_widths": {},                # 2.36rc (bug80): {столбец: пиксели} — пусто → ширины по умолчанию
    "single_file": False,               # чекбокс «Экспорт в один файл» (р20)
    "show_subagents": False,            # показывать чаты субагентов (р26)
    # р44 (v5): режим последней сессии — GUI открывается в нём
    "last_mode": "zcode",              # р76 (владелец): первый запуск
                                      # — режим ZCode; далее — последняя сессия
}


def config_dir() -> Path:
    """Папка переносимых файлов программы: настройки, языковые файлы, db_profiles.cfg, локальные копии баз.

    Алгоритм (по приоритету):
    1) задана переменная окружения EXPORTCHAT_CONFIG_DIR — взять её (так
       тесты уводят запись от настоящих данных);
    2) программа собрана (заморожена) — папка самого exe: портативность,
       ничего вне папки поставки (раунды 12-13);
    3) запуск из исходников — корень репозитория.
    Эту же папку использует db_profiles.cfg — оба файла рядом (решение
    владельца: конфиг путей должен лежать снаружи, в поставке).
    """
    override = os.environ.get("EXPORTCHAT_CONFIG_DIR")
    if override:
        return Path(override)
    # Раунды 12–13: портативно — в папке самого exe (поставка, «for tests»);
    # из исходников — в корне репозитория.
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def default_output_dir() -> Path:
    """Папка вывода по умолчанию (раунд 13): рядом с exe — портативно; из исходников — корень репозитория.

    Алгоритм: замороженная программа — папка exe; иначе — родительская
    папка папки frontend, то есть корень репозитория.
    """
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def config_path() -> Path:
    """Путь к файлу настроек: ExportChat.cfg в папке переносимых файлов (config_dir)."""
    return config_dir() / "ExportChat.cfg"


def validate(raw: object) -> bool:
    """Строгая проверка структуры ExportChat.cfg (раунд 63, я7): любое отклонение — повреждение.

    Почему строго (владелец): удалённый или переименованный ключ, чужой
    _version не должны «молча исправляться» — иначе правки пользователя
    пропадают без предупреждения.

    Алгоритм — вернуть False на первом же несоответствии:
    1) верхний уровень не словарь;
    2) _version не равна текущей (DEFAULTS);
    3) набор ключей верхнего уровня иной — лишний или пропущенный;
    4) строковые ключи не строки; tool_limit не целое (булево значение не
       годится: в Python это подтип int);
    5) export_formats не список или содержит незнакомый формат;
    6) single_file и show_subagents не булевы;
    7) options: не словарь; не по всем форматам; у формата не словарь; набор
    ключей иной (OPTION_KEYS); значение не булево;
    8) 2.36rc (bug80): column_widths — словарь «строка: целое» (булево
    значение не годится); имена столбцов и сами ширины проверяет окно
    (gui.colwidth.valid_saved: мусор в ширинах сбрасывает только их).
    Прошёл всё — True. Значение last_mode здесь не проверяется: мусор в нём
    разбирает App (раунд 46). 2.30b (WT26): форматы групп — FORMATS, группа
    html обязательна наравне с прочими, как и ключ copy_files в каждой
    группе; файл прежней версии до этой проверки переносит migrate_v6.
    """
    if not isinstance(raw, dict):
        return False
    if raw.get("_version") != DEFAULTS["_version"]:
        return False
    if set(raw.keys()) != set(DEFAULTS.keys()):
        return False
    for key in ("lang", "output_dir", "db_path_autoclaw",
                "db_path_zcode", "window_geometry", "last_mode"):
        if not isinstance(raw[key], str):
            return False
    if (not isinstance(raw["tool_limit"], int)
            or isinstance(raw["tool_limit"], bool)):
        return False
    if (not isinstance(raw["export_formats"], list)
            or not all(f in EXPORT_FORMATS for f in raw["export_formats"])):
        return False
    if not isinstance(raw["single_file"], bool):
        return False
    if not isinstance(raw["show_subagents"], bool):
        return False
    widths = raw["column_widths"]  # 2.36rc (bug80): словарь «строка: целое»
    if not isinstance(widths, dict) or not all(
            isinstance(key, str) and isinstance(value, int)
            and not isinstance(value, bool)
            for key, value in widths.items()):
        return False
    opts = raw["options"]
    if not isinstance(opts, dict) or set(opts.keys()) != set(FORMATS):
        return False
    for fmt in FORMATS:
        sub = opts[fmt]
        if not isinstance(sub, dict) or set(sub.keys()) != set(OPTION_KEYS):
            return False
        if not all(isinstance(sub[key], bool) for key in OPTION_KEYS):
            return False
    return True


def strip_json_comments(text: str) -> str:
    """JSON с комментариями как в VS Code: «// текст» до конца строки.

    Карточка «комментарии в конфигах» (3.2 задания C, 2.20b). Алгоритм —
    посимвольно: вне JSON-строк «//» срезает остаток строки (сам перевод
    строки остаётся); внутри строк «//» не действует — адреса
    «https://…» не страдают; экранированные кавычки (\\" и \\\\) внутри
    строк учитываются, границу строки они не рвут.

    Предостережение (НЕ чинится): ExportChat.cfg программа ПЕРЕЗАПИСЫВАЕТ
    при каждом сохранении настроек — комментарии в нём пропадут после
    первого же сохранения. Полезно для внешних языковых файлов
    (i18n.load_external) и файла путей баз db_profiles.load — программа
    их не перезаписывает."""
    out: list[str] = []
    i, n = 0, len(text)
    in_string = False
    while i < n:
        ch = text[i]
        if in_string:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if ch == '"':
                in_string = False
            i += 1
            continue
        if ch == '"':
            in_string = True
            out.append(ch)
            i += 1
            continue
        if ch == "/" and text.startswith("//", i):
            j = text.find("\n", i)
            if j == -1:
                break  # комментарий до самого конца файла
            i = j  # продолжаем с перевода строки
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def migrate_v6(raw: object) -> object:
    """Перенос настроек прежних версий — до актуальной (bug19, 2.21b;
    цепочка v6 → v7 → v8 → v9 → v10 → v11; v10 → v11 — 2.36rc, bug80: без
    ключа column_widths — пустые ширины столбцов): сырой словарь (как разобран из файла)
    версии 6 — словарь актуальной версии: убрать ключ no_files из каждого
    формата (v6 → v7, р81) и поднять номер версии (v7 → v8, WT4 этап 2:
    ничего сверх номера — на тот момент у html не было своей колонки
    опций); v8 → v9
    (WT19, 2.25b): язык номером языкового файла — ru → «1», en → «2»,
    zh → «3», прочее значение → «1»; v9 → v10 (2.30b, WT26): у html своя
    колонка опций — нет группы html → копия группы md с выключенным bom,
    нет ключа copy_files → добавляется выключенным (уже есть — не
    трогается: его значение решает validate); 2.26b (bug24): то же
    соответствие применяется и к файлу текущей версии, если в нём осталось
    краткое имя — так писала сборка 2.25b; прочие версии — без изменений
    (чужая структура останется повреждённой для validate).

    Вызывается ДО строгой проверки validate — и в load, и в окне
    (app.py проверяет файл строго до load): иначе файл старой версии
    признаётся повреждённым, хотя перенос написан."""
    if isinstance(raw, dict) and raw.get("_version") == 6:
        raw["_version"] = 7
        if isinstance(raw.get("options"), dict):
            for sub in raw["options"].values():
                if isinstance(sub, dict):
                    sub.pop("no_files", None)
    if isinstance(raw, dict) and raw.get("_version") == 7:
        # WT4 этап 2 (2.24b): перенос только номером версии; html
        # пользователь отметит в списке форматов сам (по умолчанию снят)
        raw["_version"] = 8
    if isinstance(raw, dict) and raw.get("_version") == 8:
        # WT19 (2.25b): язык — номером файла lang.N; незнакомое значение
        # → «1» (дальше его разберёт запасное правило i18n.refresh).
        # Версия — следующая в цепочке (9), а не актуальная: с 2.30b (WT26)
        # за этим шагом стоит перенос v9 → v10
        raw["_version"] = 9
        raw["lang"] = {"ru": "1", "en": "2", "zh": "3"}.get(
            raw.get("lang"), "1")
    if isinstance(raw, dict) and raw.get("_version") == 9:
        # 2.30b (WT26): у html появилась своя колонка опций. Нет группы
        # html — копия группы md с выключенным bom (BOM к HTML не
        # относится): html прежде экспортировался с опциями колонки md,
        # поэтому результат экспорта у пользователя не меняется. Нет ключа
        # copy_files («Копировать файлы чата»; обработка — WT24) — в любой
        # группе, включая новую, добавляется выключенным. Что уже есть —
        # не трогаем: значение проверит validate. Версия — следующая в
        # цепочке, буквами (10), как и в шагах выше: не DEFAULTS, иначе
        # будущий шаг v10 → v11 пропускали бы файлы всех прежних версий
        raw["_version"] = 10
        if isinstance(raw.get("options"), dict):
            options = raw["options"]
            if "html" not in options and isinstance(options.get("md"), dict):
                options["html"] = {**options["md"], "bom": False}
            for sub in options.values():
                if isinstance(sub, dict):
                    sub.setdefault("copy_files", False)
    if isinstance(raw, dict) and raw.get("_version") == 10:
        # 2.36rc (bug80): ширины столбцов списка запоминаются в настройках
        # — в файле этого нет. Нет ключа column_widths — пустой (старт по
        # ширинам по умолчанию); уже есть — не трогаем (значение проверит
        # validate и окно). Версия — следующая в цепочке (11), не DEFAULTS
        # (то же правило, что выше)
        raw["_version"] = 11
        raw.setdefault("column_widths", {})
    if isinstance(raw, dict) and raw.get("_version") == DEFAULTS["_version"] \
            and raw.get("lang") in ("ru", "en", "zh"):
        # 2.26b (bug24): файл текущей версии с кратким именем языка — так
        # писала сборка 2.25b (persist брал имя из поля языка); читаем его
        # как номер, чтобы выбранный язык не терялся при перезапуске
        raw["lang"] = {"ru": "1", "en": "2", "zh": "3"}[raw["lang"]]
    return raw


def load() -> dict:
    """Читает ExportChat.cfg; файл отсутствует или повреждён — значения по умолчанию.

    Алгоритм:
    1) взять глубокую копию DEFAULTS (внутри вложенные словари options);
    2) прочитать файл (UTF-8 с BOM или без), срезать комментарии
       «// …» (strip_json_comments, 3.2). Не читается или не JSON —
       вернуть умолчания: файла нет — первый запуск (раунд 13), %APPDATA% не
       используется;
    3) миграция прежних версий (общая migrate_v6 — её же зовёт
       окно до строгой проверки, bug19 2.21b): файл версии 6 — убрать
       no_files из каждого формата и поднять версию; файл версии 7 —
       поднять версию до 8 (2.24b: html в export_formats, опций-колонки
       у html нет); файл версии 8 — язык номером (WT19, до 9); файл
       версии 9 — до 10 (2.30b, WT26: группа html — копия группы md с
       выключенным bom, ключ copy_files — выключенный в каждой группе);
       файл версии 10 — до 11 (2.36rc, bug80: нет ключа column_widths —
       пустой); прочее не прощается;
    4) строгая проверка validate (раунд 63, я7): не прошёл — умолчания.
       Отличить «файла не было» от «файл повреждён» может App (по наличию
       файла): повреждённый переименовывается в .err с сообщением;
    5) переписать значения известных ключей из файла; строки при этом
       обрезаются до 500 литер (раунд 83, п.2), прочие берутся как есть;
    6) флаги и списки — только если в файле нужный тип: форматы — только
       знакомые, и лишь если набор не опустел; options — по форматам и только
       булевы значения известных ключей.
    Мусорный last_mode не сбрасывается — это решает App (раунд 46).
    Предостережение (3.2): сохранение настроек перезаписывает файл
    целиком — комментарии в ExportChat.cfg не выживают.
    """
    values = copy.deepcopy(DEFAULTS)
    try:
        raw = json.loads(strip_json_comments(
            config_path().read_text(encoding="utf-8-sig")))
    except (OSError, json.JSONDecodeError):
        return values
    # р81 (п.4); bug19 (2.21b): миграция v6 → v7 — общая migrate_v6, та же
    # вызывается в окне до строгой проверки. Прочее — по-прежнему строго
    # (чужие версии/ключи = повреждение).
    raw = migrate_v6(raw)
    if not validate(raw):  # р63 (я7)
        return values
    for key in ("lang", "output_dir", "db_path_autoclaw", "db_path_zcode",
                "tool_limit", "window_geometry", "last_mode"):
        if key in raw:
            # р83 (п.2): строки длиннее 500 литер — обрезка + нота
            values[key] = (clip_long(raw[key], config_path().name)
                           if isinstance(raw[key], str) else raw[key])
    # р46: мусорный last_mode НЕ сбрасывается здесь — решает App
    # (AutoClaw + сообщение об ошибке конфига)
    if "single_file" in raw:
        values["single_file"] = bool(raw["single_file"])
    if "show_subagents" in raw:
        values["show_subagents"] = bool(raw["show_subagents"])
    if isinstance(raw.get("export_formats"), list):
        formats = [f for f in raw["export_formats"] if f in EXPORT_FORMATS]
        if formats:
            values["export_formats"] = formats
    if isinstance(raw.get("options"), dict):
        for fmt in FORMATS:
            source = raw["options"].get(fmt)
            if isinstance(source, dict):
                for key in OPTION_KEYS:
                    if isinstance(source.get(key), bool):
                        values["options"][fmt][key] = source[key]
    values["column_widths"] = _clean_widths(raw.get("column_widths"))
    return values


def _clean_widths(widths: object) -> dict[str, int]:
    """Ширины столбцов из файла настроек — только пары «строка: целое»
    (2.36rc, bug80; булево значение не годится); не словарь — пусто."""
    if not isinstance(widths, dict):
        return {}
    return {key: value for key, value in widths.items()
            if isinstance(key, str) and isinstance(value, int)
            and not isinstance(value, bool)}


def save(values: dict) -> None:
    """Записывает настройки атомарно: только известные ключи, UTF-8 с BOM.

    Алгоритм:
    1) взять глубокую копию DEFAULTS — неизвестные ключи в файл не попадут,
       в файле всегда полная структура текущей версии;
    2) переписать в неё известные ключи из values; флаги привести к bool;
       форматы — только знакомые (EXPORT_FORMATS, с html — 2.24b); options — только булевы значения известных
       ключей (та же аккуратность, что в load); 2.30b (WT26): групп options
       четыре (md/txt/json/html) — недостающей группе остаются умолчания;
    3) записать JSON во временный файл ExportChat.tmp (с BOM: Блокнот 8.1 без
       него не распознаёт UTF-8);
    4) заменить настройки временным файлом одним движком (os.replace) — сбой
       посреди записи не оставит половину файла.
    """
    merged = copy.deepcopy(DEFAULTS)
    for key in ("lang", "output_dir", "db_path_autoclaw", "db_path_zcode",
                "tool_limit", "window_geometry", "last_mode"):
        if key in values:
            merged[key] = values[key]
    merged["single_file"] = bool(values.get("single_file", False))
    merged["show_subagents"] = bool(values.get("show_subagents", False))
    if isinstance(values.get("export_formats"), list):
        merged["export_formats"] = [f for f in values["export_formats"]
                                    if f in EXPORT_FORMATS]
    if isinstance(values.get("options"), dict):
        for fmt in FORMATS:
            source = values["options"].get(fmt, {})
            if isinstance(source, dict):
                for key in OPTION_KEYS:
                    if isinstance(source.get(key), bool):
                        merged["options"][fmt][key] = source[key]
    # 2.36rc (bug80): ширины столбцов — только «строка: целое», иначе файл
    # не пройдёт строгую проверку при следующем чтении
    merged["column_widths"] = _clean_widths(values.get("column_widths"))
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(merged, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8-sig")
    os.replace(tmp, path)

# ---- р46: локальные копии мастер-данных (работа только с копиями) ----

DATA_DIR_NAMES = {"autoclaw": "AutoClawData", "zcode": "ZCodeData"}
DATA_FILE = {"autoclaw": "runtime.sqlite", "zcode": "db.sqlite"}
INDEX_FILE = "tasks-index.sqlite"      # 2-я база ZCode (tasks-index)


def data_dir(mode: str) -> Path:
    """Папка локальных копий баз режима: в папке переносимых файлов, имя фиксировано (AutoClawData / ZCodeData).

    В ExportChat.cfg имя не записывается (раунд 46): программа работает
    только со своими копиями, а пути мастер-источников — в db_profiles.cfg.
    """
    return config_dir() / DATA_DIR_NAMES[mode]


def local_db_path(mode: str) -> Path:
    """Локальная копия главной базы режима (runtime.sqlite / db.sqlite) — в data_dir(mode)."""
    return data_dir(mode) / DATA_FILE[mode]


def local_index_path() -> Path:
    """Локальная копия 2-й базы ZCode (tasks-index.sqlite) — в папке режима zcode."""
    return data_dir("zcode") / INDEX_FILE

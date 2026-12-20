# -*- coding: utf-8 -*-
"""db_profiles.cfg — человеко-редактируемый файл путей баз (раунд 19).

Решение владельца: стандартные имена и ВСЕ варианты стандартных путей баз
AutoClaw/ZCode хранятся НЕ в коде и не в настройках exe, а в отдельном
файле db_profiles.cfg рядом с exe (в поставке он лежит сразу; заводская
копия для сборки — build/factory; при запуске из исходников программа
создаёт файл рядом с собой, в корне репозитория). Программа читает его при
старте и НИКОГДА не перезаписывает валидный файл:

- файла нет          → записать заводской и СООБЩИТЬ об этом;
- файл битый/невалидный → переименовать в «db_profiles.cfg.err», записать
  заводской и СООБЩИТЬ;
- файл валидный      → читать как есть (правки — вручную текстом;
  если AutoClaw/ZCode сменит место базы — правка файла, без пересборки exe).

Формат: JSON, UTF-8 С BOM (решение владельца — Блокнот 8.1 без BOM не
распознаёт UTF-8); расширение не .json, чтобы строгие JSON-инструменты не
отвергали BOM. Читатель (utf-8-sig) терпит и файл без BOM. Ключи "_about"
и "_substitutions" — подсказки человеку, программой игнорируются.

Версия формата 4 (карточка 8 копилки, 2.20b): справочные ключи версий
приложений — ДВА, в обеих секциях, оба обязательны (решение владельца):
validated_with_old — самая старая совместимая версия (не меняется) и
validated_with_last — последняя проверенная (обновляется только по
решению владельца). Файл прежнего формата (_version 3) считается
повреждённым — действующий механизм: .err + заводской + сообщение.

Подстановки в путях: %ПЕРЕМЕННЫЕ% окружения (напр.
%APPDATA%), ~ (домашняя папка — раскрывается через USERPROFILE ОС), *
(любое имя папки на этом месте).
"""
from __future__ import annotations

import copy
import glob
import json
import os
from pathlib import Path

import config

MODES = ("autoclaw", "zcode")

# Версии, на которых пути/форматы проверены (3.1 задания C, 28.11.2026 —
# проверка после обновления приложений, owner_docs/POST_UPDATE_CHECK.md).
# validated_with_old не меняется; validated_with_last — только по решению
# владельца.
VALIDATED_OLD = {"autoclaw": "AutoClaw 2.3.1.406", "zcode": "ZCode 3.17.2.9661"}
VALIDATED_LAST = {"autoclaw": "AutoClaw 2.8.3", "zcode": "ZCode 4.2.1"}

# Заводское содержимое файла (то же, что лежит в корне репозитория).
FACTORY_DOC: dict = {
    "_version": 4,
    "_about": (
        "Стандартные места баз чатов AutoClaw и ZCode. Программа читает этот "
        "файл при старте и никогда не перезаписывает валидный файл. Если "
        "приложение сменит место или имя базы — просто исправьте пути здесь "
        "текстовым редактором, пересборка exe не нужна. Формат: JSON "
        "(UTF-8 с BOM), кодировка при сохранении — UTF-8. Версии "
        "приложений, с которыми проверены пути: validated_with_old — самая "
        "старая совместимая, validated_with_last — последняя проверенная."
    ),
    "_substitutions": (
        "В путях работают подстановки: %ПЕРЕМЕННЫЕ% окружения (например "
        "%APPDATA%), ~ — домашняя папка пользователя, * — любое имя папки "
        "на этом месте. Порядок путей не важен: берётся самая свежая база. "
        "paths ведут ТОЛЬКО к главному файлу базы; остальные файлы "
        "комплекта (files) — ОТНОСИТЕЛЬНО папки главного (значение — "
        "относительная папка, имя файла = ключ)."
    ),
    "autoclaw": {
        "main_file": "runtime.sqlite",
        "paths": [
            "%APPDATA%/AutoClaw-oversea-official/accounts/*/runtime/runtime.sqlite",
            "%APPDATA%/AutoClaw-official/accounts/*/runtime/runtime.sqlite",
            "%APPDATA%/AutoClaw/accounts/*/runtime/runtime.sqlite",
        ],
        # полный комплект файлов базы (р67): 3 файла
        "files": {
            "runtime.sqlite": ".",
            "runtime.sqlite-wal": ".",
            "runtime.sqlite-shm": "."
        },
        # Справочно: диапазон версий приложений, на которых имена/пути
        # проверены (карточка 8, 2.20b): старейшая и последняя проверенная
        "validated_with_old": VALIDATED_OLD["autoclaw"],
        "validated_with_last": VALIDATED_LAST["autoclaw"],
    },
    "zcode": {
        "main_file": "db.sqlite",
        "paths": [
            "~/.zcode/cli/db/db.sqlite",
        ],
        # 2-я база ZCode — индекс (названия проектов; раунды 30/31):
        # полный комплект — 6 файлов (db + tasks-index с их -wal/-shm)
        "second_file": "tasks-index.sqlite",
        "files": {
            "db.sqlite": ".",
            "db.sqlite-wal": ".",
            "db.sqlite-shm": ".",
            "tasks-index.sqlite": "../../v2",
            "tasks-index.sqlite-wal": "../../v2",
            "tasks-index.sqlite-shm": "../../v2"
        },
        "validated_with_old": VALIDATED_OLD["zcode"],
        "validated_with_last": VALIDATED_LAST["zcode"],
    },
}

# Профили без подсказок-ключей (для тестов и внутренних сравнений).
DEFAULT_PROFILES: dict = {
    mode: copy.deepcopy(FACTORY_DOC[mode]) for mode in MODES
}


def profiles_path() -> Path:
    """Путь к db_profiles.cfg — в папке переносимых файлов (config.config_dir)."""
    return config.config_dir() / "db_profiles.cfg"


def write_factory(path: Path) -> None:
    """Записывает заводской файл путей баз: FACTORY_DOC как JSON, UTF-8 с BOM.

    Алгоритм: создать папку при необходимости; записать с отступом 2 и
    переводом строки в конце. BOM — решение владельца (Блокнот 8.1 без него
    не распознаёт UTF-8).
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(FACTORY_DOC, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8-sig")


def _profile_valid(mode: str, value: object) -> bool:
    """Проверка секции одного режима формата v4 (карточка 8, 2.20b).

    Алгоритм — True только при одновременном выполнении:
    1) значение — словарь, и main_file совпадает со стандартным локальным
       именем базы режима (адаптеры пишут копию именно под него);
    2) paths — непустой список непустых строк; все ведут только к главному
       файлу;
    3) files — непустой словарь «имя файла: относительная папка от
       главного», все ключи и значения — непустые строки; главный файл сам
       входит в комплект;
    4) validated_with_old и validated_with_last — ОБА строки (решение
       владельца 28.11: ключи обязательные; old — самая старая совместимая
       версия, last — последняя проверенная);
    5) для zcode обязателен second_file (2-я база): непустой и входящий в
       files.
    """
    ok = (
        isinstance(value, dict)
        and value.get("main_file") == config.DATA_FILE[mode]
        and isinstance(value.get("paths"), list)
        and bool(value["paths"])
        and all(isinstance(p, str) and p for p in value["paths"])
        and isinstance(value.get("files"), dict)
        and bool(value["files"])
        and all(isinstance(k, str) and k
                and isinstance(v, str) and v
                for k, v in value["files"].items())
        and value["main_file"] in value["files"]
        and isinstance(value.get("validated_with_old"), str)
        and isinstance(value.get("validated_with_last"), str)
    )
    if mode == "zcode" and ok:
        second = value.get("second_file")
        ok = (isinstance(second, str) and second
              and second in value["files"])
    return ok


def is_valid(raw: object) -> bool:
    """Валиден ли файл путей баз целиком: версия формата и обе секции.

    Алгоритм: это словарь; _version ровно 4 (карточка 8, 2.20b: прежний
    формат 3 считается повреждённым — заменяется заводским с сообщением);
    обе секции проходят _profile_valid. Любое несоответствие — файл
    битый: чинить по частям опаснее, чем заменить.
    """
    return (isinstance(raw, dict)
            and raw.get("_version") == 4
            and all(_profile_valid(m, raw.get(m)) for m in MODES))


def normalize(raw: object) -> dict:
    """Приводит профили к рабочему виду: валидные — как есть (копия), битые — заводские целиком.

    Алгоритм: если передан словарь и обе секции валидны — вернуть глубокую
    копию только двух секций (подсказки-ключи отбрасываются); иначе — копию
    заводских DEFAULT_PROFILES. _version здесь не проверяется: это формат
    файла, её проверяет load; тесты и вызовы передают профили без версии.
    """
    if (isinstance(raw, dict)
            and all(_profile_valid(m, raw.get(m)) for m in MODES)):
        return copy.deepcopy({m: raw[m] for m in MODES})
    return copy.deepcopy(DEFAULT_PROFILES)


def load() -> tuple[dict, str | None]:
    """Читает db_profiles.cfg — источник правды о местах баз. Возвращает (профили, ключ сообщения или None).

    Алгоритм:
    1) файла нет — записать заводской (write_factory) и вернуть заводские
       профили с ключом dbp_missing;
    2) прочитать и разобрать JSON; ошибка чтения или разбора — считать файл
       битым;
    3) is_valid не прошёл (в том числе чужая _version) — восстановление:
       переименовать файл в db_profiles.cfg.err (прежний .err заменяется),
       записать заводской, вернуть заводские профили с ключом dbp_corrupt;
    4) валиден — обрезать строки длиннее 500 литер (раунд 83, п.2: имя
       файла попадёт в общий реестр для жёлтой ноты) и вернуть normalize(...)
       без сообщения.
    Комментарии «// …» срезаются перед разбором (3.2 задания C:
    config.strip_json_comments). Сообщение показывает App (жёлтая строка
    статуса при старте). Валидный файл никогда не перезаписывается —
    только читается.
    """
    path = profiles_path()
    if not path.is_file():
        write_factory(path)
        return copy.deepcopy(DEFAULT_PROFILES), "dbp_missing"
    try:
        raw = json.loads(config.strip_json_comments(
            path.read_text(encoding="utf-8-sig")))
    except (json.JSONDecodeError, UnicodeDecodeError):
        raw = None  # битый файл → ветка восстановления ниже
    # р67: версия формата проверяется при чтении ФАЙЛА (владелец);
    # старый файл без _version/с другой — битый → .err + заводской
    if not is_valid(raw):
        err = Path(str(path) + ".err")
        if err.exists():
            os.replace(path, err)  # прежний .err затирается новым битым
        else:
            path.rename(err)
        write_factory(path)
        return copy.deepcopy(DEFAULT_PROFILES), "dbp_corrupt"
    # р83 (п.2): строки-значения длиннее 500 литер — обрезка + нота
    return normalize(config.clip_tree(raw, path.name)), None


def _expand(pattern: str) -> str:
    """Разворачивает подстановки в шаблоне пути: %ПЕРЕМЕННЫЕ% окружения, затем ~ (домашняя папка)."""
    text = os.path.expandvars(pattern)
    return os.path.expanduser(text)


def find_db(mode: str, profiles: dict | None = None) -> Path | None:
    """Находит главную базу режима по профилям — самую свежую по времени изменения; None — не нашли.

    Алгоритм:
    1) неизвестный режим — None;
    2) для каждого шаблона paths развести подстановки; если в результате
       остались символы шаблона (* ? [) — раскрыть списком и оставить только
       существующие файлы; иначе — добавить, если файл существует;
    3) кандидатов нет — None; иначе — кандидат с самым поздним mtime.
    Подводный камень: нет %APPDATA% — expandvars оставит шаблон как есть, и
    ничего не найдётся; это корректное «не нашли», а не ошибка.
    В v3 paths ведут только к главному файлу; 2-я база ZCode ищется
    относительно найденного мастера — companion_path.
    """
    if mode not in MODES:
        return None
    candidates: list[str] = []
    for pattern in normalize(profiles)[mode].get("paths") or []:
        expanded = _expand(pattern)
        if any(ch in expanded for ch in "*?["):
            candidates += [p for p in glob.glob(expanded) if os.path.isfile(p)]
        elif os.path.isfile(expanded):
            candidates.append(expanded)
    if not candidates:
        return None
    return Path(max(candidates, key=os.path.getmtime))


def _section(mode: str, profiles: dict | None) -> dict:
    """Секция режима из профилей (после normalize) или пустой словарь — единая точка доступа к секции."""
    return normalize(profiles).get(mode) or {}


def main_file_of(mode: str, profiles: dict | None = None) -> str:
    """Имя главного файла базы режима (раунд 67): так проверяют файл, выбранный в диалоге или вписанный в поле.

    Алгоритм: взять main_file из секции; если пусто — стандартное имя
    config.DATA_FILE.
    """
    return (_section(mode, profiles).get("main_file")
            or config.DATA_FILE[mode])


def second_file_of(mode: str, profiles: dict | None = None) -> str | None:
    """Имя 2-й базы режима (для zcode — tasks-index.sqlite) или None, если её нет."""
    return _section(mode, profiles).get("second_file") or None


def files_of(mode: str, profiles: dict | None = None) -> dict[str, str]:
    """Полный комплект файлов базы режима (раунд 67): {имя файла: относительная папка от главного}.

    Алгоритм: словарь files из секции после normalize, как копия (пустой,
    если секции нет). Источник списка для бэкапов и поиска сопутствующих
    файлов.
    """
    return dict(_section(mode, profiles).get("files") or {})


def companion_path(mode: str, master: Path, name: str,
                   profiles: dict | None = None) -> Path:
    """Абсолютный путь сопутствующего файла комплекта (раунд 67).

    Алгоритм: взять для имени относительную папку из files (записи нет —
    «.», то есть рядом с мастером) и подклеить её к папке главного файла.
    Путь всегда один — конфиг однозначен, перебора вариантов нет.
    """
    relative = files_of(mode, profiles).get(name) or "."
    return master.parent / relative / name

# -*- coding: utf-8 -*-
"""Структурные тесты (раунд 2.01b): инварианты рефакторинга.

Поведение интерфейса проверяют остальные сьюты; здесь — то, что ломается
тихо, без ошибки, и что нужно именно рефакторингу:

1. заголовок app.py: версия в докстринге не отстала от APP_VERSION; первая
   строка README.txt поставки («exe for test») — заголовок окна с версией
   (правило владельца 30.11.2026, проверка с 03.12.2026);
2. эталоны переездов: форматирующие функции движков и общий модуль
   textfmt дают те же значения, что код 2.00, — на золотом наборе входов
   (файл golden_textfmt.json, снят с движков до переезда); переезды
   следующих раундов — по золотым файлам раундов (PACKS, с 2.03b);
3. ловушки чистки реэкспортов (REFACTOR_PLAN.md, §3.0): старый адрес
   замолчал; ни в одном .py проекта нет обращения по нему (статически, по
   синтаксическому дереву, с учётом псевдонимов импорта); каждый модуль
   продукта импортируется; сам детектор проверен на заведомо плохом и
   заведомо правильном коде;
4. адаптеры (с 2.05b, фаза E): общий код BaseAdapter не изменил ошибки
   адаптеров — золотой набор golden_205b.json снят с кода 2.04b до
   перевода; оба адаптера отвечают протоколу ChatAdapter (пять методов
   с теми же сигнатурами).
5. надписи движков (с 2.06b, фаза F): таблицы LABELS, t, pick_session и
   clip дают то же, что код 2.05b (golden_206b.json снят до общего
   источника надписей); на всех языках одни и те же ключи, и каждый ключ,
   который код просит у t, есть в таблице.

Заголовок app.py и поиск старых адресов разбираются как синтаксические
деревья — модули не импортируются. Для остальных проверок модули
импортируются: окно при этом не создаётся (класс App не строится), а
каталог конфигурации указывается во временную папку, чтобы импорт ничего
не создал в проекте.

Запуск: python frontend\\tests\\test_structure.py
"""
from __future__ import annotations

import ast
import gc
import importlib
import inspect
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# доправка 2.38rc: сьют не зависит от каталога провайдеров ZCode и личных
# правил машины (оба пути — на несуществующие файлы) — пределы модели у
# ходов из учебной базы даёт только карта моделей; каталог с правилами
# проверяют юниты на своих учебных файлах (test_ctx_window_238rc,
# test_model_limits_238rc)
os.environ["ZCODE_BUILTIN_PROVIDER_CONFIG_FILE"] = str(
    ROOT / "frontend" / "tests" / "_tmp" / "no_catalog.json")
os.environ["ZCODE_PERSONAL_PROVIDER_CONFIG_FILE"] = str(
    ROOT / "frontend" / "tests" / "_tmp" / "no_rules.json")
APP_PY = ROOT / "frontend" / "app.py"
GOLDEN = ROOT / "frontend" / "tests" / "golden_textfmt.json"

COPYRIGHT = "Copyright © 2026 by Vadim Madgazin"   # строка владельца, без правок
VERSION_RE = re.compile(r"^\d+\.\d+(?:\s?(?:RC|rc|b))?$")  # 2.35rc: суффикс строчными

# Как соответствует функция общего модуля функциям движков:
#   имя в textfmt -> (принимает ли язык последним аргументом,
#                    {движок: имя функции в движке})
TEXTFMT = {
    "plural": (False, {"autoclaw": "plural", "zcode": "_plural"}),
    "fmt_num": (True, {"autoclaw": "fmt_num", "zcode": "fmt_num"}),
    "n_tokens": (True, {"autoclaw": "n_tokens", "zcode": "n_tokens"}),
    "fmt_duration": (True, {"autoclaw": "fmt_duration", "zcode": "fmt_duration"}),
    "fmt_window": (True, {"autoclaw": "fmt_window"}),
    "fmt_compact_k": (True, {"autoclaw": "fmt_compact_k"}),
    "fmt_pct": (False, {"autoclaw": "fmt_pct"}),
    "underline": (False, {"autoclaw": "underline", "zcode": "underline"}),
    "md_to_text": (False, {"autoclaw": "md_to_text", "zcode": "md_to_text"}),
}

PASS_COUNT = 0
FAIL_COUNT = 0
FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    """Зачёт одной проверки: PASS/FAIL в счётчики и вывод
    (detail — пояснение при провале)."""
    global PASS_COUNT, FAIL_COUNT
    if cond:
        PASS_COUNT += 1
        print(f"  PASS  {name}")
    else:
        FAIL_COUNT += 1
        FAILURES.append(f"{name}: {detail}")
        print(f"  FAIL  {name}" + (f" — {detail}" if detail else ""))


def string_constants(tree: ast.AST) -> dict[str, str]:
    """Строковые константы модуля: «ИМЯ = "текст"» на верхнем уровне.

    Алгоритм: обойти операторы верхнего уровня; взять присваивания с одним
    именем-целью и строковым значением. Аннотированные присваивания
    (имя: str = "...") учитываются тоже."""
    values = {}
    for node in tree.body:
        targets = []
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets = [node.target]
        for target in targets:
            if isinstance(target, ast.Name) and isinstance(node.value, ast.Constant):
                if isinstance(node.value.value, str):
                    values[target.id] = node.value.value
    return values


def check_module_docstring() -> None:
    """Докстринг app.py начинается с имени программы с версией и копирайта.

    Алгоритм: разобрать app.py; взять докстринг модуля и константы BRAND и
    APP_VERSION. Первая строка докстринга обязана начинаться с заголовка
    окна «<BRAND> ver. <APP_VERSION>» (в README тот же заголовок) — так
    версия в описании не может молча отстать от настоящей. С 2.37 (слово
    владельца 17.12.2026) после заголовка стоит пояснение через « - »:
    «… ver. 2.37 - AutoClaw and ZCode chat export». Третья
    строка (после пустой) — копирайт владельца, без изменений. Сам номер
    APP_VERSION — вида «2.00», «2.01b» или «1.78 RC»."""
    source = APP_PY.read_text(encoding="utf-8-sig")
    tree = ast.parse(source)
    constants = string_constants(tree)
    version = constants.get("APP_VERSION", "")
    # фаза G (2.08b): BRAND переехал в gui/common.py (адрес при переезде)
    common = ast.parse((ROOT / "frontend" / "gui" / "common.py")
                       .read_text(encoding="utf-8-sig"))
    brand = string_constants(common).get("BRAND", "")
    doc = ast.get_docstring(tree, clean=False) or ""
    lines = doc.splitlines()
    expected_title = f"{brand} ver. {version}"

    check("APP_VERSION — номер вида N.NN / N.NNb / N.NN RC / N.NNrc "
          "(2.35rc — суффикс строчными, как «b»)",
          bool(VERSION_RE.match(version)), repr(version))
    check("докстринг app.py: первая строка начинается с BRAND ver. APP_VERSION "
          "(2.37 — после него пояснение через « - »)",
          bool(lines) and (lines[0] == expected_title
                           or lines[0].startswith(expected_title + " - ")),
          f"есть {(lines[0] if lines else '(нет докстринга)')!r}; "
          f"надо {expected_title!r}")
    check("докстринг app.py: копирайт владельца третьей строкой",
          len(lines) > 2 and lines[1] == "" and lines[2] == COPYRIGHT,
          repr(lines[2]) if len(lines) > 2 else "строк меньше трёх")


def check_readme_version() -> None:
    """Первая строка README.txt поставки — заголовок окна с номером версии.

    Правило владельца (30.11.2026): в «exe for test» README.txt обновляется
    вместе с exe — в первой строке текущая версия. Проверка (решение
    владельца 03.12.2026): первая строка обязана НАЧИНАТЬСЯ с заголовка
    окна «<BRAND> ver. <APP_VERSION>» — после него может стоять пояснение
    (сегодня « — проверка на другом компьютере»). До этой проверки версия
    в README отставала много раундов: её никто не сверял. Файла нет —
    ошибка: поставка неполная."""
    common = ast.parse((ROOT / "frontend" / "gui" / "common.py")
                       .read_text(encoding="utf-8-sig"))
    brand = string_constants(common).get("BRAND", "")
    version = string_constants(ast.parse(
        APP_PY.read_text(encoding="utf-8-sig"))).get("APP_VERSION", "")
    readme = ROOT / "exe for test" / "README.txt"
    first = ""
    if readme.is_file():
        lines = readme.read_text(encoding="utf-8-sig").splitlines()
        first = lines[0] if lines else ""
    expected = f"{brand} ver. {version}"
    check("README.txt поставки: первая строка = заголовок окна с версией",
          bool(first) and first.startswith(expected),
          f"есть {first!r}; надо с «{expected}»")


def call_recorded(func, args: list) -> dict:
    """Вызов с записью результата: либо значение, либо тип исключения.

    Исключение — тоже часть поведения (например, ZeroDivisionError у
    fmt_pct при нулевом знаменателе), поэтому оно не глушится, а
    записывается его типом."""
    try:
        return {"value": func(*args)}
    except Exception as exc:
        return {"error": type(exc).__name__}


def check_textfmt_golden() -> None:
    """Форматтеры после переезда дают те же значения, что код 2.00.

    Алгоритм: прочитать золотой файл — в нём входы (cases) и результаты
    оригинальных движков (expected[движок][функция][язык]), снятые до
    перевода на textfmt.
    1) для каждого движка: для каждой функции из эталона прогнать все
       входы и сравнить с эталоном (язык движку не выставляется:
       глобального LANG у движков нет с 2.17b, а оставшиеся в движках
       функции — plural/_plural, fmt_pct — от языка не зависят). Имена,
       уехавшие из движка по реестру MOVED, пропускаются — их проверяет
       шаг 2, а молчание старого адреса — проверка адресов;
    2) для каждой функции общего модуля textfmt: прогнать те же входы
       (язык передаётся аргументом там, где функция его принимает) и
       сравнить с эталоном движков, где такая функция была.
    Одна проверка на функцию; в сообщении о провале — первое расхождение."""
    data = json.loads(GOLDEN.read_text(encoding="utf-8"))
    cases = data["cases"]
    expected = data["expected"]
    sys.path.insert(0, str(ROOT / "backend"))
    import autoclaw_export
    import textfmt
    import zcode_export

    engines = {"autoclaw": autoclaw_export, "zcode": zcode_export}
    engine_modules = {"autoclaw": "autoclaw_export", "zcode": "zcode_export"}
    moved_away = {(old_module, old_name) for old_module, old_name, _, _ in MOVED}
    for key, module in engines.items():
        # оба движка модульного LANG не имеют (п.1.4: AutoClaw — 2.16b,
        # ZCode — 2.17b): оставшиеся в движках функции (plural/_plural,
        # fmt_pct) от языка не зависят — их значения одинаковы для всех
        # языков таблицы
        for name, per_lang in expected[key].items():
            func = getattr(module, name, None)
            if func is None and (engine_modules[key], name) in moved_away:
                # имя уехало из движка намеренно (реестр MOVED): его значения
                # проверяет общий модуль, молчание старого адреса — отдельная
                # проверка «старый молчит, новый на месте»
                continue
            bad = []
            total = 0
            if func is None:
                bad.append(("функция исчезла из движка",))
            else:
                for lang, results in per_lang.items():
                    for args, want in zip(cases[name], results):
                        total += 1
                        got = call_recorded(func, args)
                        if got != want:
                            bad.append((lang, args, want, got))
            check(f"{key}.{name}: значения как в 2.00 ({total} вызовов)",
                  not bad, f"{len(bad)} расхождений; первое: {bad[0]!r}" if bad else "")

    for name, (has_lang, where) in TEXTFMT.items():
        func = getattr(textfmt, name, None)
        bad = []
        total = 0
        if func is None:
            bad.append(("функции нет в textfmt",))
        else:
            for key, engine_name in where.items():
                for lang, results in expected[key][engine_name].items():
                    for args, want in zip(cases[engine_name], results):
                        call_args = args + [lang] if has_lang else args
                        total += 1
                        got = call_recorded(func, call_args)
                        if got != want:
                            bad.append((key, lang, call_args, want, got))
        check(f"textfmt.{name}: значения как в 2.00 ({total} вызовов)",
              not bad, f"{len(bad)} расхождений; первое: {bad[0]!r}" if bad else "")


# --------------------------------------------------------- золото переездов (фаза B и далее)

class Of:
    """Ссылка на функцию общего модуля по записи «модуль.имя» — для
    параметров золотого вызова (см. PACKS); вызов передаётся функции."""

    def __init__(self, name: str) -> None:
        """Запомнить запись «модуль.имя» (функция резолвится при
        вызове — адрес живой на момент прогона)."""
        self.name = name

    def __call__(self, *args):
        """Импортировать модуль и позвать функцию с аргументами."""
        module_name, _, func_name = self.name.partition(".")
        return getattr(importlib.import_module(module_name),
                       func_name)(*args)


# Золотые наборы раундов после фазы A: файл -> {«модуль.имя»:
# (вид входа, {движок: имя функции в движке до переезда})}. Снимок
# снимается с оригиналов до перевода движков и больше не переснимается;
# входы и результаты лежат в самом файле, здесь — только как их понимать.
# Имя None — в движке такой функции не было (exporter_info объединяет
# четыре одинаковых словаря-литерала): сверяется только общий модуль.
# Движок может быть указан один — функция была только в нём. Третий
# элемент записи (необязательный) — {движок: параметры общего модуля}:
# то, что в движке зашито внутри тела, в общем модуле передаётся
# аргументами (у build_filename — префикс, поле даты и способ её
# разбора). Of(«модуль.имя») — ссылка на функцию общего модуля в таких
# параметрах.
PACKS = {
    "golden_203b.json": {
        "filekit.file_date_iso": ("args", {"autoclaw": "file_date"}),
        "filekit.file_date_ms": ("args", {"zcode": "file_date"}),
        "filekit.safe_filename": ("args", {"autoclaw": "safe_filename",
                                            "zcode": "safe_filename"}),
        "filekit.build_filename": ("row", {"autoclaw": "build_filename",
                                            "zcode": "build_filename"},
                                   {"autoclaw": {"prefix": "AC-",
                                                 "date_key": "created_at",
                                                 "date_of": Of("filekit.file_date_iso")},
                                    "zcode": {"prefix": "ZC-",
                                              "date_key": "time_created",
                                              "date_of": Of("filekit.file_date_ms")}}),
        "filekit.unique_path": ("fs", {"autoclaw": "unique_path",
                                        "zcode": "unique_path"}),
        "filekit.use_bom": ("args", {"autoclaw": "use_bom",
                                      "zcode": "use_bom"}),
        "filekit.write_export": ("fsw", {"zcode": "write_export"}),
        "headerkit.EXPORTER_URL": ("const", {"autoclaw": "EXPORTER_URL",
                                              "zcode": "EXPORTER_URL"}),
        "headerkit.exporter_line": ("args", {"autoclaw": "exporter_line",
                                              "zcode": "exporter_line"}),
        "headerkit.exporter_header": ("args", {"autoclaw": "exporter_header",
                                                "zcode": "exporter_header"}),
        "headerkit.exporter_footer": ("args", {"autoclaw": "exporter_footer",
                                                "zcode": "exporter_footer"}),
        "headerkit.exporter_info": ("args", {"autoclaw": None, "zcode": None}),
        "textfmt.ms_to_dt": ("dt", {"zcode": "ms_to_dt"}),
    },
}


def calls(n: int) -> str:
    """«5 вызовов», «13 вызовов», «21 вызов», «22 вызова» — число вызовов
    в названии проверки."""
    if n % 10 == 1 and n % 100 != 11:
        return f"{n} вызов"
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return f"{n} вызова"
    return f"{n} вызовов"


def make_fixture(folder: Path, spec: dict) -> None:
    """Распорка на диске для золотого случая: папки («dirs») и файлы
    («files») с именами из spec создаются в чистой временной папке."""
    for name in spec.get("dirs", []):
        (folder / name).mkdir(parents=True, exist_ok=True)
    for name in spec.get("files", []):
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x", encoding="utf-8")


def golden_call(kind: str, target, case, extra: dict | None = None) -> dict:
    """Один вызов по золотому случаю; результат — в сравнимом виде:
    значение (или значения) либо тип исключения (исключение — тоже часть
    поведения, поэтому не глушится). Этой же функцией снимается эталон —
    снимок и проверка понимают входы одинаково.

    extra — именованные аргументы общего модуля (то, что в движке
    зашито внутри функции, — см. PACKS); при снятии эталона с движков
    их нет.

    Вид входа kind говорит, как подготовить аргументы и что записать:
    - const — вызова нет, target само значение (константа модуля);
    - args — аргументы из файла как есть, записывается возврат;
    - dt — как args, но возврат — момент времени или None; записывается
      строкой ISO, чтобы его можно было хранить в JSON;
    - row — build_filename: в файле [поля строки, формат, занятые имена
      или null]; поля превращаются в настоящую строку sqlite3.Row (как в
      движках), занятые имена — в множество; записываются имя файла и
      множество после вызова (функция его пополняет);
    - fs — unique_path: в файле распорка (имя, файлы, папки); всё
      создаётся во временной папке, вызов получает полный путь;
      записывается одно имя результата — путь машины в эталон не попадает;
    - fsw — write_export: как fs, плюс текст, формат и флаг BOM;
      записываются имя, наличие BOM и текст файла (концы строки
      приведены к одному виду: в текстовом режиме Windows пишет CR LF)."""
    options = extra or {}
    try:
        if kind == "const":
            return {"value": target}
        if kind == "args":
            return {"value": target(*case, **options)}
        if kind == "dt":
            value = target(*case, **options)
            return {"value": None if value is None else value.isoformat()}
        if kind == "row":
            fields, fmt, used_list = case
            con = sqlite3.connect(":memory:")
            con.row_factory = sqlite3.Row
            columns = ", ".join('? as "' + name + '"' for name in fields)
            session = con.execute(f"select {columns}",
                                  list(fields.values())).fetchone()
            con.close()
            used = set(used_list) if used_list is not None else None
            value = target(session, fmt, used, **options)
            return {"value": value,
                    "used": sorted(used) if used is not None else None}
        if kind in ("fs", "fsw"):
            folder = Path(tempfile.mkdtemp(prefix="z5_golden_"))
            try:
                make_fixture(folder, case)
                path = folder / case["name"]
                if kind == "fs":
                    result = target(path, **options)
                    return {"value": result.relative_to(folder).as_posix()}
                result = target(path, case["body"], case["fmt"], case["bom"],
                                **options)
                raw = result.read_bytes()
                has_bom = raw.startswith(b"\xef\xbb\xbf")
                text = (raw[3:] if has_bom else raw).decode("utf-8")
                return {"value": result.relative_to(folder).as_posix(),
                        "bom": has_bom, "text": text.replace("\r\n", "\n")}
            finally:
                shutil.rmtree(folder, ignore_errors=True)
    except Exception as exc:
        return {"error": type(exc).__name__}
    return {"error": "UnknownKind"}


def check_move_golden() -> None:
    """Функции, переведённые на общие модули после фазы A, дают те же
    значения, что оригиналы движков (снимки — на коде до перевода).

    Алгоритм: для каждого золотого файла из PACKS прочитать входы (cases)
    и результаты оригиналов (expected[движок][метка]).
    1) движки: где у записи есть имя функции — взять функцию движка по
       этому имени (обёртка или временный реэкспорт) и прогнать все входы.
       Имени нет и оно в реестре MOVED — пропустить: значения проверяет
       общий модуль, молчание — проверка «старый адрес замолчал». Имени
       нет, а в реестре его нет — провал: функция потерялась;
    2) общие модули: «модуль.имя» из ключа записи, те же входы, сравнение
       с результатами каждого движка, где такая функция была (метка — имя
       в движке, а для функций без оригинала — сам ключ).
    Одна проверка на функцию и сторону; в сообщении о провале — первое
    расхождение."""
    if str(ROOT / "backend") not in sys.path:
        sys.path.insert(0, str(ROOT / "backend"))
    import autoclaw_export
    import zcode_export

    engines = {"autoclaw": autoclaw_export, "zcode": zcode_export}
    engine_modules = {"autoclaw": "autoclaw_export", "zcode": "zcode_export"}
    moved_away = {(old_module, old_name) for old_module, old_name, _, _ in MOVED}
    for filename, pack in PACKS.items():
        data = json.loads((ROOT / "frontend" / "tests" / filename)
                          .read_text(encoding="utf-8"))
        cases, expected = data["cases"], data["expected"]
        code_version = data.get("code_version", "?")
        for key, entry in pack.items():
            kind, where = entry[0], entry[1]
            extra = entry[2] if len(entry) > 2 else {}
            for engine_key, engine_name in where.items():
                if engine_name is None:
                    continue
                module = engines[engine_key]
                present = hasattr(module, engine_name)
                if not present and (engine_modules[engine_key],
                                    engine_name) in moved_away:
                    continue
                bad, total = [], 0
                if not present:
                    bad.append(("функция исчезла из движка",))
                else:
                    for case, want in zip(cases[key],
                                          expected[engine_key][engine_name]):
                        total += 1
                        got = golden_call(kind, getattr(module, engine_name),
                                          case)
                        if got != want:
                            bad.append((case, want, got))
                check(f"{engine_key}.{engine_name}: значения как в "
                      f"{code_version} ({calls(total)})", not bad,
                      f"{len(bad)} расхождений; первое: {bad[0]!r}"
                      if bad else "")
            module_name, func_name = key.split(".", 1)
            func = getattr(importlib.import_module(module_name), func_name,
                           None)
            bad, total = [], 0
            if func is None:
                bad.append(("функции нет в " + module_name,))
            else:
                for engine_key in where:
                    label = where[engine_key] or key
                    for case, want in zip(cases[key],
                                          expected[engine_key][label]):
                        total += 1
                        got = golden_call(kind, func, case,
                                          extra.get(engine_key))
                        if got != want:
                            bad.append((engine_key, case, want, got))
            check(f"{key}: значения как в {code_version} ({calls(total)})",
                  not bad,
                  f"{len(bad)} расхождений; первое: {bad[0]!r}" if bad else "")


# ------------------------------------------------------ адаптеры (фаза E, 2.05b)

# Золотой набор адаптеров: случаи — cases[движок][вид вызова], результаты
# expected[движок][вид вызова][язык]. Снят с кода 2.04b, до перевода
# адаптеров на BaseAdapter; переснимать нельзя.
ADAPTER_GOLDEN = "golden_205b.json"
ADAPTER_CLASSES = {"autoclaw": "AutoClawAdapter", "zcode": "ZCodeAdapter"}
PROTOCOL_METHODS = ("open", "close", "list_chats", "export_chat",
                    "export_single_file")


def adapter_fixture(folder: Path, engine: str, spec) -> object:
    """База-распорка для золотого случая адаптера — путь файла во временной
    папке (None и пустая строка возвращаются как есть: пути нет).

    Алгоритм: вид и имя разделены двоеточием («text:not-a-db.sqlite»).
    missing — файл не создаётся (путь есть, файла нет); text — файл с
    текстом, не база; foreign — настоящая база sqlite с чужой таблицей;
    empty и two — минимальная база своего движка: одна таблица сессий
    (пустая либо с двумя сессиями, у обеих в названии есть слово «common»)
    с теми колонками, которые читают load_sessions и pick_session."""
    if spec is None or spec == "":
        return spec
    kind, name = spec.split(":", 1)
    path = folder / name
    if kind == "missing":
        return path
    if kind == "text":
        path.write_text("это не база", encoding="utf-8")
        return path
    if kind not in ("foreign", "empty", "two"):
        raise ValueError(f"неизвестный вид распорки: {spec}")
    con = sqlite3.connect(path)
    try:
        if kind == "foreign":
            con.execute("create table other(x)")
        elif engine == "autoclaw":
            con.execute("create table work_sessions(session_id text, "
                        "title text, created_at text, updated_at text)")
            if kind == "two":
                con.executemany(
                    "insert into work_sessions values (?, ?, ?, ?)",
                    [("a111", "Common title one", "2026-01-01T00:00:00Z",
                      "2026-01-02T00:00:00Z"),
                     ("b222", "common TITLE two", "2026-01-01T00:00:00Z",
                      "2026-01-01T12:00:00Z")])
        else:
            con.execute("create table session(id text, title text, "
                        "directory text, time_created integer, "
                        "time_updated integer, task_type text, "
                        "parent_id text)")
            if kind == "two":
                con.executemany(
                    "insert into session values (?, ?, ?, ?, ?, ?, ?)",
                    [("za1", "Common title one", "", 1000, 2000, None, None),
                     ("zb2", "common TITLE two", "", 1000, 1000, None, None)])
        con.commit()
    finally:
        con.close()
    return path


def adapter_call(module, adapter, case: dict) -> dict:
    """Один вызов адаптера по золотому случаю; результат — в сравнимом виде.
    Этой же функцией снимается эталон.

    Алгоритм:
    1) язык случая уходит в вызов сам (open — параметром lang, экспорт —
       в опциях ExportOptions.lang; п.1.4, 2.16b/2.17b);
    2) завести свою временную папку (распорки случаев не мешают друг
       другу) и убрать её в конце;
    3) собрать базу-распорку и вызвать open — либо только его (вид open),
       либо с открытым соединением export_chat / export_single_file (папка
       выхода — в той же временной папке, формат md, язык — из случая);
       соединение закрыть;
    4) исключение — тоже поведение: записываются его тип и текст; путь
       временной папки в тексте заменяется на «<TMP>», чтобы эталон не
       зависел от машины; блок except завершается без return — иначе
       исключение (и открытое движком соединение с копией) живёт, пока
       идёт finally;
    5) после except убрать свою папку и — за движком ZCode — временные
       папки «zcode-export-*», которые connect_ro оставляет при ошибке
       открытия копии (KNOWN_BUGS.md)."""
    if str(ROOT / "backend") not in sys.path:
        sys.path.insert(0, str(ROOT / "backend"))
    from adapter import ExportOptions

    lang = case["lang"]
    folder = Path(tempfile.mkdtemp(prefix="z5_golden_"))
    temp = Path(tempfile.gettempdir())
    leaks = set(temp.glob("zcode-export-*"))
    try:
        db = adapter_fixture(folder, case["engine"], case["db"])
        record = None
        if case["call"] == "open":
            # bug15 (п.1.4-ж): язык открытия — параметр; сообщения ошибок
            # на языке случая (прежде язык задавался модулем движка)
            adapter.close(adapter.open(db, lang=lang))
            record = {"value": "открыта"}
        else:
            con = adapter.open(db)
            try:
                options = ExportOptions(fmt="md", lang=lang)
                if case["call"] == "export_chat":
                    value = adapter.export_chat(con, case["chat_id"],
                                                folder / "out", options)
                else:
                    value = adapter.export_single_file(con, folder / "out",
                                                       options)
            finally:
                adapter.close(con)
            record = {"value": value}
    except Exception as exc:
        record = {"error": type(exc).__name__,
                  "message": str(exc).replace(str(folder), "<TMP>")}
    gc.collect()  # соединение, брошенное движком на ошибке, умирает только так
    shutil.rmtree(folder, ignore_errors=True)
    for path in set(temp.glob("zcode-export-*")) - leaks:
        shutil.rmtree(path, ignore_errors=True)
    return record


def check_adapter_golden() -> None:
    """Адаптеры после перевода на BaseAdapter дают те же результаты и
    ошибки, что код 2.04b (снимок — до перевода).

    Алгоритм: прочитать golden_205b.json. Для каждого движка: создать его
    адаптер; для каждого вида вызова и языка прогнать все случаи
    (adapter_call — каждый в своей временной папке) и сравнить с эталоном
    по одному.
    Одна проверка на движок, вид вызова и язык; в сообщении о провале —
    первое расхождение. Здесь ошибки и их тексты на трёх языках (открытие
    чужого файла, диалог не найден или подходит несколько, пустой пак):
    этих путей нет ни в смоуков, ни в сверке с эталоном 2.00 — успешные
    экспорты байтово проверяют они."""
    if str(ROOT / "backend") not in sys.path:
        sys.path.insert(0, str(ROOT / "backend"))
    import autoclaw_export
    import zcode_export

    data = json.loads((ROOT / "frontend" / "tests" / ADAPTER_GOLDEN)
                      .read_text(encoding="utf-8"))
    code_version = data.get("code_version", "?")
    engines = {"autoclaw": autoclaw_export, "zcode": zcode_export}
    for engine_key, module in engines.items():
        adapter = getattr(module, ADAPTER_CLASSES[engine_key])()
        for call, per_lang in data["expected"][engine_key].items():
            cases = data["cases"][engine_key][call]
            for lang, want in per_lang.items():
                bad = []
                for case, expected in zip(cases, want):
                    got = adapter_call(module, adapter,
                                       dict(case, lang=lang,
                                            engine=engine_key))
                    if got != expected:
                        bad.append((case, expected, got))
                check(f"{engine_key}.Adapter.{call}: как в {code_version} "
                      f"({lang}, {calls(len(want))})", not bad,
                      f"{len(bad)} расхождений; первое: {bad[0]!r}"
                      if bad else "")


def check_base_selection() -> None:
    """Выборка чатов пака в BaseAdapter — на двойнике движка (база не нужна).

    Алгоритм: двойник наследует BaseAdapter и отвечает на хуки заготовками:
    _pack_source отдаёт видимые (или все) сессии и свой контекст,
    _export_pack запоминает, что ему передали. Проверяется:
    1) без chat_ids — все видимые сессии в порядке базы, контекст и папка
       (Path) переданы, selected=False, путь 2-й базы дошёл до источника;
    2) chat_ids — только перечисленные, в порядке списка, неизвестные
       пропущены, selected=True; include_subagents доходит до источника —
       тогда скрытый чат доступен;
    3) после выбора не осталось ни одного — AdapterError с надписью
       движка err_no_sessions, _export_pack не вызван;
    4) язык подписей — в опциях, которые доходят до сборщика пака
       (п.1.4: общего языка у движков нет, 2.16b/2.17b)."""
    if str(ROOT / "backend") not in sys.path:
        sys.path.insert(0, str(ROOT / "backend"))
    import adapter as adapter_module

    seen = {}

    class FakeEngine(adapter_module.BaseAdapter):
        """Двойник движка: сессии — заготовленные словари, база не нужна."""

        t = staticmethod(lambda key, **kw: f"[{key}]")

        def __init__(self, sessions):
            super().__init__()
            self.all = sessions

        def _pack_source(self, con, index_db, include_hidden):
            """Заготовка источника: видимые (или все) сессии и контекст;
            путь 2-й базы — в seen для проверки."""
            seen["source"] = (index_db, include_hidden)
            return [s for s in self.all
                    if include_hidden or not s["hidden"]], "CONTEXT"

        def _export_pack(self, con, sessions, out_dir, options, selected,
                         context):
            """Заготовка сборщика пака: запомнить все аргументы в seen
            (что и в каком порядке дошло от BaseAdapter)."""
            seen["pack"] = (sessions, out_dir, options, selected, context)
            return {"path": "pack", "sessions": len(sessions), "requests": 0}

    rows = [{"id": "a", "hidden": False}, {"id": "h", "hidden": True},
            {"id": "b", "hidden": False}]
    engine = FakeEngine(rows)
    engine._id_key = "id"
    options = adapter_module.ExportOptions(fmt="txt", lang="2")
    result = engine.export_single_file(None, "C:/out", options, None, False,
                                       "C:/index.sqlite")
    pack = seen.get("pack")
    check("выборка пака: без chat_ids — все видимые, в порядке базы",
          pack is not None and [s["id"] for s in pack[0]] == ["a", "b"]
          and result["sessions"] == 2,
          repr(pack and [s["id"] for s in pack[0]]))
    check("выборка пака: папка — Path, selected=False, контекст источника",
          pack is not None and pack[1] == Path("C:/out")
          and pack[2] is options and pack[3] is False
          and pack[4] == "CONTEXT",
          repr(pack[1:5]) if pack else "пак не вызван")
    check("выборка пака: путь 2-й базы дошёл до источника, скрытые выключены",
          seen.get("source") == ("C:/index.sqlite", False),
          repr(seen.get("source")))
    check("выборка пака: язык подписей — в опциях сборщика (lang)",
          pack is not None and pack[2].lang == "2",
          repr(pack[2].lang if pack else None))
    engine.export_single_file(None, "C:/out", options, ["b", "zzz", "a"])
    pack = seen.get("pack")
    check("выборка пака: chat_ids — в порядке списка, неизвестные пропущены",
          pack is not None and [s["id"] for s in pack[0]] == ["b", "a"]
          and pack[3] is True,
          repr(pack and ([s["id"] for s in pack[0]], pack[3])))
    engine.export_single_file(None, "C:/out", options, ["h"], True)
    check("выборка пака: include_subagents — скрытый чат доступен",
          seen.get("source", (None,))[1] is True
          and [s["id"] for s in seen.get("pack", ([],))[0]] == ["h"],
          repr(seen.get("source")))
    seen.pop("pack", None)
    try:
        engine.export_single_file(None, "C:/out", options, ["zzz"])
        message = "ошибки не было"
    except adapter_module.AdapterError as exc:
        message = exc.message
    check("выборка пака: ничего не выбрано — AdapterError движка, пак не строился",
          message == "[err_no_sessions]" and "pack" not in seen,
          f"{message!r}; пак строился: {'pack' in seen}")


def plain_signature(func) -> list:
    """Сигнатура метода в сравнимом виде: без self и без возвращаемого
    типа — только параметры (род, имя, умолчание)."""
    parameters = list(inspect.signature(func).parameters.values())
    return [(str(param.kind), param.name,
             None if param.default is inspect.Parameter.empty
             else repr(param.default))
            for param in parameters[1:]]


def check_adapter_protocol() -> None:
    """Оба адаптера движков отвечают протоколу ChatAdapter.

    Алгоритм:
    1) класс каждого адаптера — наследник BaseAdapter (общий код не
       обходят) и экземпляр проходит проверку на ChatAdapter;
    2) у всех пяти методов протокола сигнатура та же, что в протоколе
       (имена, порядок, умолчания) — job_runner зовёт их по этим именам;
    3) фабрика adapter_for для обоих режимов возвращает экземпляр,
       отвечающий протоколу.
    Безопасно и для режима без окна: адаптеры создаются, баз не открывают."""
    if str(ROOT / "backend") not in sys.path:
        sys.path.insert(0, str(ROOT / "backend"))
    import adapter as adapter_module
    import autoclaw_export
    import zcode_export

    protocol = getattr(adapter_module, "ChatAdapter", None)
    check("ChatAdapter: протокол на месте (backend/adapter.py)",
          protocol is not None)
    if protocol is None:
        return
    engines = {"autoclaw": autoclaw_export, "zcode": zcode_export}
    for engine_key, module in engines.items():
        cls = getattr(module, ADAPTER_CLASSES[engine_key])
        instance = cls()
        check(f"{engine_key}: адаптер — наследник BaseAdapter и отвечает "
              "протоколу ChatAdapter",
              issubclass(cls, adapter_module.BaseAdapter)
              and isinstance(instance, protocol))
        for name in PROTOCOL_METHODS:
            got = plain_signature(getattr(cls, name))
            want = plain_signature(getattr(protocol, name))
            check(f"{engine_key}.{name}: сигнатура как в протоколе",
                  got == want, f"есть {got!r}; надо {want!r}")
    for mode in ("autoclaw", "zcode"):
        instance = adapter_module.adapter_for(mode)
        check(f"adapter_for({mode!r}): экземпляр отвечает протоколу",
              isinstance(instance, protocol), type(instance).__name__)


# --------------------------------------------------- надписи движков (фаза F, 2.06b)

# Золотой набор надписей: таблицы LABELS, t, pick_session и clip. Снят с кода
# 2.05b — до общего источника надписей (backend/labels.py); переснят по
# решению владельца (WT20, 2.27b): язык — номер файла lang.N. cases и
# expected разложены по виду вызова и движку; у t язык — в самом случае,
# pick и clip идут на трёх языках (эталон — словарь по языкам).
LABELS_GOLDEN = "golden_206b.json"
LABELS_CALLS = ("table", "t", "pick", "clip")
LABELS_NAMES = {"t": "t", "pick": "pick_session", "clip": "clip"}
LABEL_LANGS = ("1", "2", "3")
# как движок выбирает чат: (ключ id в строках сессий, точное совпадение id
# без учёта регистра) — параметры общей функции adapter.pick_session
PICK_PARAMS = {"autoclaw": ("session_id", False), "zcode": ("id", True)}
# известные неполные ключи (KNOWN_BUGS.md, bug12): надпись есть не на всех
# языках. Ловушки ниже не считают их новым дефектом — но не дадут списку
# незаметно вырасти.
# Известные неполные надписи (движок, ключ): пусто — «Тип» (chat_type)
# AutoClaw дописан на en/zh (KNOWN_BUGS bug12, исправлено в 2.14b).
# Ловушка остаётся: новый неполный ключ — красная строка здесь.
LABELS_KNOWN_MISSING = set()
# модули, чьи надписи нужны обоим движкам; остальные файлы backend/ —
# таблица своего движка
LABELS_COMMON_FILES = ("headerkit.py", "adapter.py", "labels.py",
                       "textfmt.py", "filekit.py")


def label_rows(engine_key: str, rows: list) -> list[sqlite3.Row]:
    """Строки сессий для золотого случая: [[id, название], …] превращаются
    в настоящие строки sqlite3.Row с колонкой id движка (ключ — из
    PICK_PARAMS) и названием — как те, что отдаёт load_sessions."""
    id_key = PICK_PARAMS[engine_key][0]
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    try:
        con.execute(f'create table s ("{id_key}" text, "title" text)')
        con.executemany("insert into s values (?, ?)", rows)
        return con.execute(f'select "{id_key}", title from s').fetchall()
    finally:
        con.close()


def labels_call(module, call: str, case, target=None) -> dict:
    """Один вызов по золотому случаю; результат — в сравнимом виде: значение
    либо тип и текст исключения (исключение — тоже поведение). Снимок и
    проверка пользуются этой функцией — входы понимаются одинаково.
    Язык подписей — case["lang"], передаётся параметром (п.1.4: у обоих
    движков t берёт lang — 2.16b/2.17b).
    - table: case — язык; таблица LABELS движка списком пар «ключ, текст»
      (порядок ключей — часть результата);
    - t: case — lang, key и необязательные kwargs (подстановки в текст);
    - pick: case — rows ([[id, название], …]), needle, engine; результат —
      [id, название] найденной строки либо ошибка;
    - clip: case — text, limit.
    target — функция общего модуля вместо функции движка (после
    переезда); без неё — функция самого модуля."""
    try:
        if call == "table":
            return {"value": [list(pair) for pair in module.LABELS[case].items()]}
        if call == "t":
            return {"value": module.t(case["key"], lang=case["lang"],
                                      **(case.get("kwargs") or {}))}
        if call == "pick":
            id_key = PICK_PARAMS[case["engine"]][0]
            pick = target or module.pick_session
            found = pick(label_rows(case["engine"], case["rows"]),
                         case["needle"], lang=case["lang"])
            return {"value": [found[id_key], found["title"]]}
        if call == "clip":
            cut = target or module.clip
            return {"value": cut(case["text"], case["limit"])}
    except Exception as exc:
        return {"error": type(exc).__name__, "message": str(exc)}
    return {"error": "UnknownCall"}


def check_labels_golden() -> None:
    """Надписи движков — как в коде 2.05b: таблицы LABELS (порядок ключей
    тоже), t, pick_session, clip.

    Алгоритм: прочитать golden_206b.json. Для каждого движка и вида вызова
    прогнать случаи (labels_call) и сравнить с эталоном по одному.
    Одна проверка на движок, вид вызова и язык; в сообщении о провале —
    первое расхождение. t идёт по всем ключам движка на каждом языке, и по
    тем, которых в таблице этого языка нет: так закреплён запасной путь t
    (надпись берётся из русской таблицы — KNOWN_BUGS.md, bug12). Имя,
    уехавшее из движка в общий модуль, проверяется там
    (check_labels_common), а здесь молчит — если оно в реестре MOVED."""
    if str(ROOT / "backend") not in sys.path:
        sys.path.insert(0, str(ROOT / "backend"))
    import autoclaw_export
    import zcode_export

    data = json.loads((ROOT / "frontend" / "tests" / LABELS_GOLDEN)
                      .read_text(encoding="utf-8"))
    code_version = data.get("code_version", "?")
    engines = {"autoclaw": autoclaw_export, "zcode": zcode_export}
    engine_modules = {"autoclaw": "autoclaw_export", "zcode": "zcode_export"}
    moved_away = {(old_module, old_name) for old_module, old_name, _, _ in MOVED}
    for call in LABELS_CALLS:
        for engine_key, module in engines.items():
            if engine_key not in data["cases"][call]:
                continue
            name = LABELS_NAMES.get(call, "LABELS")
            if call in LABELS_NAMES and not hasattr(module, LABELS_NAMES[call]):
                check(f"{engine_key}.{name}: имя на месте или в MOVED",
                      (engine_modules[engine_key], LABELS_NAMES[call]) in moved_away,
                      "функция исчезла из движка, а в реестре MOVED её нет")
                continue
            got_by_lang: dict[str, list] = {}
            for case, want in zip(data["cases"][call][engine_key],
                                  data["expected"][call][engine_key]):
                if call == "table":
                    got_by_lang.setdefault(case, []).append(
                        (labels_call(module, call, case), want))
                elif call == "t":
                    got_by_lang.setdefault(case["lang"], []).append(
                        (labels_call(module, call, case), want))
                else:  # pick, clip: случай на каждом языке
                    for lang, want_lang in want.items():
                        got = labels_call(module, call,
                                          dict(case, lang=lang, engine=engine_key))
                        got_by_lang.setdefault(lang, []).append((got, want_lang))
            for lang, pairs in got_by_lang.items():
                bad = [(got, wanted) for got, wanted in pairs if got != wanted]
                check(f"{engine_key}.{name}: как в {code_version} "
                      f"({lang}, {calls(len(pairs))})", not bad,
                      f"{len(bad)} расхождений; первое: {bad[0]!r}" if bad else "")


def check_labels_common() -> None:
    """Общий источник надписей (backend/labels.py, фаза F) даёт таблицы и
    надписи движков — как в golden_206b.json, — и в его данных нет
    мёртвых и теневых ключей.

    Алгоритм:
    1) for_engine(движок): таблица каждого языка — список пар «ключ, текст»
       с порядком — сравнивается с эталоном движка;
    2) text(таблица движка, язык, ключ, …) — на случаях t из эталона;
    3) данные: ключ из OWN лежит в ORDER своего движка (иначе он никогда не
       попадёт в таблицу); ключ из COMMON нужен хоть одному движку; общего
       ключа нет в OWN (иначе правка общего текста молча не дошла бы до
       одного движка); в ORDER нет повторов.
    Одна проверка на движок, язык и вид; в сообщении о провале — первое
    расхождение."""
    if str(ROOT / "backend") not in sys.path:
        sys.path.insert(0, str(ROOT / "backend"))
    import autoclaw_export
    import zcode_export
    labels = importlib.import_module("labels")

    data = json.loads((ROOT / "frontend" / "tests" / LABELS_GOLDEN)
                      .read_text(encoding="utf-8"))
    code_version = data.get("code_version", "?")
    engines = {"autoclaw": autoclaw_export, "zcode": zcode_export}
    for engine_key, module in engines.items():
        table = labels.for_engine(engine_key)
        for lang, record in zip(data["cases"]["table"][engine_key],
                                data["expected"]["table"][engine_key]):
            want = record["value"]  # запись эталона: {"value": [[ключ, текст], …]}
            got = [[key, value] for key, value in table[lang].items()]
            detail = ""
            if got != want:
                detail = (f"в таблице {len(got)} ключей, в эталоне {len(want)}"
                          if len(got) != len(want) else
                          "первое расхождение: "
                          f"{next((g, w) for g, w in zip(got, want) if g != w)!r}")
            check(f"labels.for_engine: таблица {engine_key} как в {code_version} "
                  f"({lang})", got == want, detail)
        got_by_lang: dict[str, list] = {}
        for case, want in zip(data["cases"]["t"][engine_key],
                              data["expected"]["t"][engine_key]):
            try:
                # WT20 (2.27b): особые случаи в эталоне несут прежний
                # короткий ключ — как его отдаёт обёртка t, переводим
                # в ключ файла (если это он и есть)
                fkey = module._FILE_KEY.get(case["key"], case["key"])
                got = {"value": labels.text(module.LABELS, case["lang"], fkey,
                                            **(case.get("kwargs") or {}))}
            except Exception as exc:
                got = {"error": type(exc).__name__, "message": str(exc)}
            got_by_lang.setdefault(case["lang"], []).append((got, want))
        for lang, pairs in got_by_lang.items():
            bad = [(got, wanted) for got, wanted in pairs if got != wanted]
            check(f"labels.text: надписи {engine_key} как в {code_version} "
                  f"({lang}, {calls(len(pairs))})", not bad,
                  f"{len(bad)} расхождений; первое: {bad[0]!r}" if bad else "")

    # обрезка: общая textfmt.clip — на случаях clip движка ZCode (у AutoClaw
    # была та же функция под именем _clip; её случаев в эталоне нет — путь
    # AutoClaw байтово проверяют matrix и сверка с эталоном 2.00)
    import textfmt
    module = engines["zcode"]
    got_by_lang = {}
    for case, per_lang in zip(data["cases"]["clip"]["zcode"],
                              data["expected"]["clip"]["zcode"]):
        for lang, want in per_lang.items():
            got = labels_call(module, "clip", dict(case, lang=lang),
                              (lambda text, limit, l=lang: textfmt.clip(text, limit, l)))
            got_by_lang.setdefault(lang, []).append((got, want))
    for lang, pairs in got_by_lang.items():
        bad = [(got, wanted) for got, wanted in pairs if got != wanted]
        check(f"textfmt.clip: обрезка как в {code_version} ({lang}, "
              f"{calls(len(pairs))})", not bad,
              f"{len(bad)} расхождений; первое: {bad[0]!r}" if bad else "")
    check("textfmt.chars_size: число литер, надпись на трёх языках "
          "(№13 исправлено в 2.14b)",
          [textfmt.chars_size("abc", lang) for lang in LABEL_LANGS]
          == ["3 симв.", "3 chars", "3 个字符"])

    # выбор чата: общая функция с параметрами движка — на случаях pick_session
    import adapter
    for engine_key, module in engines.items():
        id_key, fold_id = PICK_PARAMS[engine_key]
        target = (lambda rows, needle, lang="1", m=module, k=id_key,
                  f=fold_id: adapter.pick_session(rows, needle, m.t, k, f,
                                                  lang=lang))
        got_by_lang = {}
        for case, per_lang in zip(data["cases"]["pick"][engine_key],
                                  data["expected"]["pick"][engine_key]):
            for lang, want in per_lang.items():
                got = labels_call(module, "pick",
                                  dict(case, lang=lang, engine=engine_key), target)
                got_by_lang.setdefault(lang, []).append((got, want))
        for lang, pairs in got_by_lang.items():
            bad = [(got, wanted) for got, wanted in pairs if got != wanted]
            check(f"adapter.pick_session: выбор чата {engine_key} как в "
                  f"{code_version} ({lang}, {calls(len(pairs))})", not bad,
                  f"{len(bad)} расхождений; первое: {bad[0]!r}" if bad else "")

    dead = sorted(f"{engine}.{key}" for engine in labels.OWN
                  for key in labels.OWN[engine] if key not in labels.ORDER[engine])
    unused = sorted(key for key in labels.COMMON
                    if not any(key in labels.ORDER[engine] for engine in labels.ORDER))
    shadowed = sorted(f"{engine}.{key}" for engine in labels.OWN
                      for key in labels.OWN[engine] if key in labels.COMMON)
    repeated = sorted(engine for engine in labels.ORDER
                      if len(set(labels.ORDER[engine])) != len(labels.ORDER[engine]))
    check("labels: в данных нет мёртвых и теневых ключей",
          not (dead or unused or shadowed or repeated),
          f"вне ORDER: {dead}; общие, никому не нужные: {unused}; "
          f"общие в OWN: {shadowed}; повторы в ORDER: {repeated}")


def asked_labels(tree: ast.AST) -> set[str]:
    """Ключи надписей, которые код просит у t: t("…"), self.t("…"),
    модуль.t("…") — где первый аргумент строка. Вызовы с ключом в
    переменной синтаксическому дереву не видны — они вне проверки."""
    keys = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
        first = node.args[0] if node.args else None
        if name == "t" and isinstance(first, ast.Constant) \
                and isinstance(first.value, str):
            keys.add(first.value)
    return keys


def check_label_keys() -> None:
    """Ловушка на неполные надписи (раунд 2.06b, фаза F): две проверки.

    1) в таблице движка на всех языках одни и те же ключи — русский запасной,
       поэтому он эталон. Нарушений должно быть ровно столько, сколько в
       LABELS_KNOWN_MISSING: новый дефект даёт красную строку, а исчезновение
       старого — подсказку убрать его из списка;
    2) каждый ключ, который код просит у t, есть в таблице движка на всех
       языках: надписи общих модулей (LABELS_COMMON_FILES) нужны обоим
       движкам, остальные — таблице своего движка. Без этой проверки опечатка
       в ключе молча выводит само имя ключа вместо надписи."""
    if str(ROOT / "backend") not in sys.path:
        sys.path.insert(0, str(ROOT / "backend"))
    import autoclaw_export
    import zcode_export

    engines = {"autoclaw": autoclaw_export, "zcode": zcode_export}
    own_files = {"autoclaw": ("autoclaw_export.py",),
                 "zcode": ("zcode_export.py",)}
    known = LABELS_KNOWN_MISSING
    all_langs = set(LABEL_LANGS)

    unequal = set()
    for engine_key, module in engines.items():
        for key in sorted(set().union(*(set(module.LABELS[lang])
                                        for lang in LABEL_LANGS))):
            if any(key not in module.LABELS[lang] for lang in LABEL_LANGS):
                unequal.add((engine_key, key))
    extra = sorted(unequal - known)
    gone = sorted(known - unequal)
    check("надписи: на всех языках одни и те же ключи "
          "(список известных пуст — №12 исправлено в 2.14b)", not extra,
          "новые неполные: " + "; ".join(f"{e}.{k}" for e, k in extra)
          + ("; больше не неполные — убрать из LABELS_KNOWN_MISSING: "
             + "; ".join(f"{e}.{k}" for e, k in gone) if gone else ""))

    asked = {engine_key: set() for engine_key in engines}
    for path in sorted((ROOT / "backend").glob("*.py")):
        keys = asked_labels(ast.parse(path.read_text(encoding="utf-8-sig")))
        if not keys:
            continue
        for engine_key in engines:
            if path.name in LABELS_COMMON_FILES or path.name in own_files[engine_key]:
                asked[engine_key] |= keys
    # WT20 (2.27b): код просит у t прежние (короткие) ключи; в таблицах
    # и lang.N — ключи файла (labels.file_key: exp_…/exp_ac_…/warn_…)
    import labels as labels_module
    absent = []
    for engine_key, module in engines.items():
        for key in sorted(asked[engine_key]):
            if (engine_key, key) in known:
                continue
            fkey = labels_module.file_key(engine_key, key)
            missing = [lang for lang in LABEL_LANGS if fkey not in module.LABELS[lang]]
            if missing:
                absent.append(f"{engine_key}.{key} → {fkey} (нет в {missing})")
    check("надписи: каждый ключ, который код просит у t, есть на всех языках "
          "(список известных пуст — №12 исправлено в 2.14b)", not absent,
          "; ".join(absent))


# --------------------------------------------------------- золото рендеров (фаза D)

RENDER_GOLDEN = "golden_207b.json"

# Колонки строки сессии у движков — золотой случай даёт только их значения.
RENDER_SESSION_COLS = {
    "autoclaw": ("session_id", "title", "deleted_at", "archived_at",
                 "created_at", "updated_at"),
    "zcode": ("id", "title", "directory", "time_created", "time_updated"),
}

# Имя вызова -> имя функции движка. Имена при переезде (фаза D) не
# меняются, поэтому подмена адреса (как target в labels_call) не нужна.
RENDER_FUNCS = {"md": "render_markdown", "txt": "render_text",
                "json": "render_json", "payload": "session_payload"}


def render_session_row(engine: str, spec: dict) -> sqlite3.Row:
    """Строка сессии по спецификации золотого случая: значения полей
    движка (RENDER_SESSION_COLS) кладутся в sqlite3.Row в памяти —
    рендеры читают сессию только по колонкам."""
    cols = RENDER_SESSION_COLS[engine]
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.execute("create table s ({})".format(", ".join(cols)))
    con.execute("insert into s values ({})".format(", ".join("?" * len(cols))),
                [spec.get(name) for name in cols])
    row = con.execute("select * from s").fetchone()
    con.close()
    return row


def turns_from_case(engine: str, turns_data: list) -> list:
    """Случаи золота хранят ходы словарями (снято с кода 2.06b); с
    п.1.3 плана движки принимают записи backend/turns.py (AutoClaw —
    2.16b, ZCode — 2.17b) — словари собираются в объекты. Вложение с
    ключами, отличными от набора записи (синтетические случаи дословного
    прохода в JSON), остаётся словарём — иначе байты JSON изменились бы."""
    import turns

    if engine == "autoclaw":
        out = []
        for d in turns_data:
            out.append(turns.Turn(
                request=d.get("request", ""),
                citations=list(d.get("citations", [])),
                request_at=d.get("request_at"),
                attachments=[
                    a if set(a) != {"name", "path", "media", "size"}
                    else turns.Attachment(name=a["name"], path=a["path"],
                                          media=a["media"], size=a["size"])
                    for a in d.get("attachments", [])
                ],
                answers=[turns.Answer(text=a.get("text", ""),
                                      at=a.get("at"),
                                      citations=list(a.get("citations", [])))
                         for a in d.get("answers", [])],
                tools=[turns.ToolCall(name=t.get("name", ""),
                                      input=t.get("input"),
                                      output=t.get("output"))
                       for t in d.get("tools", [])],
                narration=list(d.get("narration", [])),
                call_ids=list(d.get("call_ids", [])),
                created=[turns.CreatedFile(
                    id=f.get("id"), call_id=f.get("call_id", ""),
                    tool=f.get("tool", ""), name=f.get("name", ""),
                    path=f.get("path", ""), media=f.get("media", ""),
                    size=f.get("size", 0), at=f.get("at"),
                    delivered=f.get("delivered", False))
                    for f in d.get("created", [])],
                model=d.get("model"),
                # доправка 2.38rc: пределы модели хода (окно, максимум вывода)
                model_limits=tuple(d["model_limits"]) if d.get("model_limits") else None,
            ))
        return out
    out = []
    for d in turns_data:
        out.append(turns.ZcTurn(
            request=d.get("request", ""),
            request_at=d.get("request_at"),
            attachments=[
                a if set(a) != {"name", "path", "media", "size"}
                else turns.ZcAttachment(name=a["name"], path=a["path"],
                                        media=a["media"], size=a["size"])
                for a in d.get("attachments", [])
            ],
            answers=[turns.ZcAnswer(text=a.get("text", ""),
                                    at=a.get("at"))
                     for a in d.get("answers", [])],
            tools=[turns.ZcToolCall(name=t.get("name", ""),
                                    status=t.get("status", "?"),
                                    input=t.get("input"),
                                    output=t.get("output"))
                   for t in d.get("tools", [])],
            narration=list(d.get("narration", [])),
            _seq=d.get("_seq"),
            system=bool(d.get("system")),
            context_copy=bool(d.get("context_copy")),
            fork_note=d.get("fork_note"),
            model=d.get("model"),
            work_secs=d.get("work_secs"),
            summary_history=bool(d.get("summary_history")),
            compaction_before=bool(d.get("compaction_before")),
            compaction_tokens=d.get("compaction_tokens"),
            # S1 (2.23b): отменённый ход (WT5) — поле в конце записи
            reverted=bool(d.get("reverted")),
            # доправка 2.38rc: пределы модели ответа (окно, максимум вывода)
            model_limits=tuple(d["model_limits"]) if d.get("model_limits") else None,
        ))
    return out


def render_call(module, call: str, case: dict) -> dict:
    """Один вызов рендера по золотому случаю; результат — в сравнимом
    виде: текст (md, txt, json) либо словарь payload; исключение — тоже
    поведение. Снимок и проверка понимают входы одинаково.

    Случай: engine («autoclaw»/«zcode»), lang — язык подписей (в опциях
    ExportOptions.lang — п.1.4-д, как в labels_call), session — значения
    полей строки сессии, turns — ходы как их даёт build_turns, opts —
    именованные параметры рендера (with_tools, with_narration,
    tool_limit; all_files — только AutoClaw; header, stats, app_version).
    С 2.15b (п.1.2 плана) параметры рендера собираются в один объект
    ExportOptions; 4000 в умолчании tool_limit — умолчание съёмки золота
    (код 2.06b), не ExportOptions (1000): замена изменила бы байты
    результатов.

    Часы backend замораживаются для всех вызовов (freeze_clock из
    reference_exports): время экспорта стоит и в шапке md/txt
    («Экспорт:»), и в exported_at json — без заморозки текст нельзя
    снять в эталон. Payload в эталоне закрепляет
    и JSON-контракты session_payload — они остаются у движков
    (AGREEMENTS.md, раунд 2.07b)."""
    engine = case["engine"]
    # копия ходов: рендер не должен менять вход, но и не обязан его беречь;
    # ходы — записи turns (п.1.3: AutoClaw — 2.16b, ZCode — 2.17b)
    turns = turns_from_case(engine, json.loads(json.dumps(case["turns"])))
    opts = case.get("opts", {})
    try:
        import reference_exports
        reference_exports.freeze_clock()
        from adapter import ExportOptions
        options = ExportOptions(
            tools=opts.get("with_tools", False),
            narration=opts.get("with_narration", False),
            tool_limit=opts.get("tool_limit", 4000),
            all_files=opts.get("all_files", False),
            app_version=opts.get("app_version", ""),
            # язык — в опциях (п.1.4-д): рендеры берут его отсюда
            lang=case["lang"],
        )
        kw = dict(header=opts.get("header"), stats=opts.get("stats"))
        func = getattr(module, RENDER_FUNCS[call])
        session = render_session_row(engine, case["session"])
        return {"value": func(session, turns, options=options, **kw)}
    except Exception as exc:
        return {"error": type(exc).__name__, "message": str(exc)}


def _render_diff(got: dict, want: dict) -> str:
    """Короткое описание расхождения золотого вызова: для длинных строк —
    позиция общего начала и куски вокруг первого различия."""
    if got.keys() != want.keys():
        return f"ключи результата расходятся: {sorted(got)} против {sorted(want)}"
    for key in got:
        a, b = got[key], want[key]
        if a == b:
            continue
        if isinstance(a, str) and isinstance(b, str):
            pos = 0
            while pos < min(len(a), len(b)) and a[pos] == b[pos]:
                pos += 1
            return (f"первое различие на позиции {pos}: "
                    f"получено {a[pos:pos + 60]!r}, в эталоне {b[pos:pos + 60]!r}")
        return (f"получено {a!r}, в эталоне {b!r}")[:300]
    return "значения совпадают (не должно быть)"


def check_render_golden() -> None:
    """Золотой набор рендеров (фаза D): тексты md/txt/json и payload
    движков на фиксированных входах — против golden_207b.json, снятого
    с кода 2.06b до переезда в renderkit. Функции паков в набор не
    входят: они покрыты матрицей (байтово, 16 комбинаций), смоуками и
    сверкой с эталоном."""
    if str(ROOT / "backend") not in sys.path:
        sys.path.insert(0, str(ROOT / "backend"))
    import autoclaw_export
    import zcode_export

    engines = {"autoclaw": autoclaw_export, "zcode": zcode_export}
    data = json.loads((ROOT / "frontend" / "tests" / RENDER_GOLDEN)
                      .read_text(encoding="utf-8"))
    for call in sorted(data["cases"]):
        for engine_key, module in engines.items():
            for index, case in enumerate(data["cases"][call][engine_key]):
                want = data["expected"][call][engine_key][index]
                got = render_call(module, call, case)
                if got == want:
                    check(f"рендер {engine_key}.{call} #{index}", True)
                else:
                    check(f"рендер {engine_key}.{call} #{index}", False,
                          _render_diff(got, want))


# --------------------------------------------------------- поверхность App (фаза G)

# Базлайн имён класса App (код 2.07b, до разбора app.py на миксины):
# публичные и подчёркнутые методы, видимые на классе. После переезда
# методов в gui/-миксины набор имён на App (dir() по MRO) обязан остаться
# супермножеством базлайна — job_runner, gui_selftest и обработчики зовут
# их по именам.
APP_BASELINE = frozenset((
    "_any_text_menu", "_apply_filter", "_apply_language", "_apply_model_view",
    "_apply_resize", "_autofill_db_var", "_batch_job", "_begin_busy",
    "_browse_db", "_browse_output", "_build", "_build_dialog",
    "_chat_count", "_chat_list_text", "_chat_output_dir",
    "_clear_all_visible", "_copy_status", "_copy_tail", "_db_source_path",
    "_dialog", "_end_busy", "_ensure_local", "_entry_copy_cut",
    "_entry_menu", "_error_title", "_finish_batch", "_fit_columns",
    "_group_and_sort", "_handle_event", "_index_db_path", "_list_job",
    "_long_strings_note", "_make_resize_handles", "_master_db_path",
    "_normalize_limit", "_on_close", "_on_heading_click",
    "_on_hidden_toggle", "_on_item_done", "_on_lang_change",
    "_on_list_ready", "_on_mode_change", "_on_tree_click", "_open_folder",
    "_options_for", "_options_map", "_persist", "_poll", "_refresh_db",
    "_reset_configs", "_resize_drag", "_resize_press", "_resize_release",
    "_resolve_master", "_resolve_output_dir", "_restore_geometry",
    "_restore_state", "_select_all_visible", "_set_all_files_visible",
    "_set_checked", "_set_ctx_visible", "_set_status",
    "_show_error_window", "_single_job", "_start_import",
    "_startup_data_check", "_startup_note", "_stash_state",
    "_to_clipboard", "_tool_limit_int", "_tree_headings_text",
    "_tree_row_text", "_update_headings", "_update_limit_state",
    "_widget_text", "export_selected", "refresh_list",
))


def check_app_surface() -> None:
    """Фаза G: на классе App видны все имена кода 2.07b.

    Алгоритм: импортировать app (окно не строится), собрать имена класса
    через dir() — они видны и с миксинов по MRO; сравнить с базлайном
    APP_BASELINE (код 2.07b, до фазы G). Пропавший метод — провал с
    перечнем."""
    if str(ROOT / "frontend") not in sys.path:
        sys.path.insert(0, str(ROOT / "frontend"))
    import app
    names = {name for name in dir(app.App) if not name.startswith("__")}
    missing = sorted(APP_BASELINE - names)
    check("имена класса App не убывали (фаза G)", not missing,
          "пропали: " + ", ".join(missing[:8])
          + ("…" if len(missing) > 8 else ""))


# --------------------------------------------------------------- реестр переездов

# Старый адрес → новый адрес: (старый модуль, имя в нём, новый модуль, имя в
# нём). Заполняется в раунде, где сделан переезд и чистка. После чистки
# старый адрес обязан молчать навсегда. Языкозависимые обёртки движков
# (fmt_num и подобные) уехали в textfmt в п.1.4 плана (AutoClaw — 2.16b,
# ZCode — 2.17b) и внесены в реестр: их значения проверяет общий модуль
# (check_textfmt_golden, раздел TEXTFMT).
MOVED = [
    ("job_runner", "import_master", "db_import", "import_master"),
    ("job_runner", "_rotate_backup", "db_import", "_rotate_backup"),
    ("job_runner", "_rotate_one", "db_import", "_rotate_one"),
    ("job_runner", "_profile_names", "db_import", "_profile_names"),
    ("job_runner", "_copy_index_tmp", "db_import", "_copy_index_tmp"),
    ("job_runner", "BACKUP_KEEP", "db_import", "BACKUP_KEEP"),
    ("job_runner", "CHAT_TABLES", "db_import", "CHAT_TABLES"),
    ("job_runner", "MODE_LABELS_IMPORT", "db_import", "MODE_LABELS_IMPORT"),
    ("autoclaw_export", "md_to_text", "textfmt", "md_to_text"),
    ("autoclaw_export", "underline", "textfmt", "underline"),
    ("autoclaw_export", "fmt_num", "textfmt", "fmt_num"),
    ("autoclaw_export", "n_tokens", "textfmt", "n_tokens"),
    ("autoclaw_export", "fmt_duration", "textfmt", "fmt_duration"),
    ("autoclaw_export", "fmt_window", "textfmt", "fmt_window"),
    ("autoclaw_export", "fmt_compact_k", "textfmt", "fmt_compact_k"),
    ("zcode_export", "md_to_text", "textfmt", "md_to_text"),
    ("zcode_export", "underline", "textfmt", "underline"),
    # раунд 2.03b, фаза B: имена, молчавшие сразу, внесены в шаге
    # переезда; exporter_header и exporter_footer — при чистке 2.04b
    ("autoclaw_export", "file_date", "filekit", "file_date_iso"),
    ("autoclaw_export", "safe_filename", "filekit", "safe_filename"),
    ("autoclaw_export", "unique_path", "filekit", "unique_path"),
    ("autoclaw_export", "use_bom", "filekit", "use_bom"),
    ("autoclaw_export", "exporter_line", "headerkit", "exporter_line"),
    ("autoclaw_export", "EXPORTER_URL", "headerkit", "EXPORTER_URL"),
    ("zcode_export", "file_date", "filekit", "file_date_ms"),
    ("zcode_export", "safe_filename", "filekit", "safe_filename"),
    ("zcode_export", "unique_path", "filekit", "unique_path"),
    ("zcode_export", "use_bom", "filekit", "use_bom"),
    ("zcode_export", "write_export", "filekit", "write_export"),
    ("zcode_export", "exporter_line", "headerkit", "exporter_line"),
    ("zcode_export", "EXPORTER_URL", "headerkit", "EXPORTER_URL"),
    ("autoclaw_export", "exporter_footer", "headerkit", "exporter_footer"),
    ("autoclaw_export", "exporter_header", "headerkit", "exporter_header"),
    ("zcode_export", "exporter_footer", "headerkit", "exporter_footer"),
    ("zcode_export", "exporter_header", "headerkit", "exporter_header"),
    ("autoclaw_export", "pick_session", "adapter", "pick_session"),
    ("zcode_export", "pick_session", "adapter", "pick_session"),
    ("autoclaw_export", "_clip", "textfmt", "clip"),
    ("autoclaw_export", "human_size", "textfmt", "chars_size"),
    ("zcode_export", "clip", "textfmt", "clip"),
    # п.1.4 (2.17b): языкозависимые обёртки ZCode — textfmt напрямую
    ("zcode_export", "fmt_num", "textfmt", "fmt_num"),
    ("zcode_export", "n_tokens", "textfmt", "n_tokens"),
    ("zcode_export", "fmt_duration", "textfmt", "fmt_duration"),
    # п.1.5 (2.18b): зоны класса App — миксины gui/ (новый адрес — точечный
    # путь «Миксин.метод», проверка разрешает его по частям)
    ("app", "_make_resize_handles", "gui.resize", "ResizeMixin._make_resize_handles"),
    ("app", "_resize_press", "gui.resize", "ResizeMixin._resize_press"),
    ("app", "_resize_drag", "gui.resize", "ResizeMixin._resize_drag"),
    ("app", "_apply_resize", "gui.resize", "ResizeMixin._apply_resize"),
    ("app", "_resize_release", "gui.resize", "ResizeMixin._resize_release"),
    ("app", "_restore_geometry", "gui.resize", "ResizeMixin._restore_geometry"),
    ("app", "_stash_state", "gui.persist", "PersistMixin._stash_state"),
    ("app", "_restore_state", "gui.persist", "PersistMixin._restore_state"),
    ("app", "_persist", "gui.persist", "PersistMixin._persist"),
    ("app", "_on_close", "gui.persist", "PersistMixin._on_close"),
    ("app", "_apply_language", "gui.modes", "ModesMixin._apply_language"),
    ("app", "_on_lang_change", "gui.modes", "ModesMixin._on_lang_change"),
    ("app", "_on_hidden_toggle", "gui.modes", "ModesMixin._on_hidden_toggle"),
    ("app", "_on_mode_change", "gui.modes", "ModesMixin._on_mode_change"),
    ("app", "_list_job", "gui.jobs", "JobsMixin._list_job"),
    ("app", "refresh_list", "gui.jobs", "JobsMixin.refresh_list"),
    ("app", "_refresh_db", "gui.jobs", "JobsMixin._refresh_db"),
    ("app", "export_selected", "gui.jobs", "JobsMixin.export_selected"),
    ("app", "_batch_job", "gui.jobs", "JobsMixin._batch_job"),
    ("app", "_single_job", "gui.jobs", "JobsMixin._single_job"),
    ("app", "_finish_batch", "gui.jobs", "JobsMixin._finish_batch"),
    ("app", "_begin_busy", "gui.jobs", "JobsMixin._begin_busy"),
    ("app", "_end_busy", "gui.jobs", "JobsMixin._end_busy"),
    ("app", "_poll", "gui.jobs", "JobsMixin._poll"),
    ("app", "_handle_event", "gui.jobs", "JobsMixin._handle_event"),
    ("app", "_on_item_done", "gui.jobs", "JobsMixin._on_item_done"),
    ("app", "_error_title", "gui.jobs", "JobsMixin._error_title"),
    ("app", "_on_list_ready", "gui.jobs", "JobsMixin._on_list_ready"),
    ("app", "_copy_tail", "gui.jobs", "JobsMixin._copy_tail"),
    ("app", "_chat_count", "gui.jobs", "JobsMixin._chat_count"),
    ("app", "_resolve_output_dir", "gui.paths", "PathsMixin._resolve_output_dir"),
    ("app", "_chat_output_dir", "gui.paths", "PathsMixin._chat_output_dir"),
    ("app", "_index_db_path", "gui.paths", "PathsMixin._index_db_path"),
]


def all_python_files() -> list[Path]:
    """Все .py проекта: backend/ и frontend/ целиком, вместе с тестами.
    Пропущены только папки кэша и временных файлов."""
    files = []
    for folder in ("backend", "frontend"):
        for path in sorted((ROOT / folder).rglob("*.py")):
            parts = path.relative_to(ROOT).parts
            if "__pycache__" in parts or "_tmp" in parts:
                continue
            files.append(path)
    return files


def product_python_files() -> list[Path]:
    """Только модули продукта: как all_python_files, но без frontend/tests/."""
    return [path for path in all_python_files()
            if not (path.relative_to(ROOT).parts[0] == "frontend"
                    and "tests" in path.relative_to(ROOT).parts)]


def import_aliases(tree: ast.AST) -> dict[str, tuple]:
    """Какому модулю (и имени в нём) соответствует каждое локальное имя файла.

    Алгоритм: обойти всё дерево. «import X» и «import X as Y» дают имя
    модуля: ("module", X). «from A import B» и «from A import B as C» дают
    ("name", A, B). Область действия сознательно не учитывается: для поиска
    старых адресов важна осторожность, а не точность областей — нужно
    совпадение сразу двух имён (псевдонима и старого имени), поэтому
    лишних срабатываний это практически не даёт."""
    aliases = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                aliases[alias.asname or alias.name] = ("module", alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            for alias in node.names:
                aliases[alias.asname or alias.name] = ("name", node.module,
                                                       alias.name)
    return aliases


def old_address_uses(tree: ast.AST, moved: list[tuple]) -> list[str]:
    """Обращения по старым адресам в синтаксическом дереве файла.

    Алгоритм: составить таблицу псевдонимов импорта; для каждой пары
    реестра искать два вида обращений:
    1) атрибут «псевдоним.имя», где псевдоним указывает на старый модуль
       (и обращение без псевдонима: job_runner.import_master);
    2) импорт уехавшего имени из старого модуля — «from job_runner import
       _rotate_backup», с любым псевдонимом.
    Возвращает описания с номерами строк. Динамические обращения
    (importlib) не видит — их ловит проверка «старый адрес замолчал»."""
    aliases = import_aliases(tree)
    old_pairs = {(old_module, old_name) for old_module, old_name, _, _ in moved}
    uses = []
    for node in ast.walk(tree):
        if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)):
            target = aliases.get(node.value.id)
            if target and target[0] == "module" and (target[1], node.attr) in old_pairs:
                uses.append(f"{node.lineno}: {node.value.id}.{node.attr}")
        elif isinstance(node, ast.ImportFrom) and node.module:
            for alias in node.names:
                if (node.module, alias.name) in old_pairs:
                    uses.append(f"{node.lineno}: from {node.module} import {alias.name}")
    return uses


def check_detector() -> None:
    """Сам детектор старых адресов: видит заведомо плохое, молчит на
    правильном.

    Алгоритм: прогнать детектор по пяти заведомо плохим фрагментам (все
    виды обращений из реестра) и по пяти правильным (новые адреса,
    оставшиеся имена старых модулей). Каждый плохой фрагмент обязан дать
    хотя бы одно срабатывание, каждый правильный — ни одного."""
    bad = [
        'import job_runner as jr\njr.import_master("zcode", p)\n',
        "from job_runner import _rotate_backup\n",
        "from autoclaw_export import md_to_text as m\n",
        'import zcode_export as ze\nprint(ze.underline("x"))\n',
        "import job_runner\njob_runner.import_master(a, b)\n",
    ]
    good = [
        'import db_import as di\ndi.import_master("zcode", p)\n',
        "from db_import import _rotate_backup\n",
        "import textfmt\ntextfmt.md_to_text(s)\n",
        "import job_runner as jr\njr.JobRunner()\n",
        # fmt_pct осталась в движке (от языка не зависит); уехавшие обёртки
        # (fmt_num и др.) — в bad-списке реестра MOVED
        "from autoclaw_export import fmt_pct\n",
    ]
    missed = [src for src in bad if not old_address_uses(ast.parse(src), MOVED)]
    false_alarm = [src for src in good if old_address_uses(ast.parse(src), MOVED)]
    check("детектор старых адресов: видит все заведомо плохие обращения",
          not missed, f"пропущено: {missed}")
    check("детектор старых адресов: молчит на правильных обращениях",
          not false_alarm, f"ложные срабатывания: {false_alarm}")


def check_old_addresses_gone() -> None:
    """Старые адреса замолчали, новые на месте — на живых модулях.

    Алгоритм: для каждой записи реестра импортировать старый и новый
    модули. У старого имени не должно быть (иначе пропущенное обращение
    продолжит молча работать), у нового — должно быть. Новый адрес —
    точечный путь от модуля («Миксин.метод», п.1.5, 2.18b) — разрешается
    по частям через getattr."""
    for folder in ("backend", "frontend"):
        if str(ROOT / folder) not in sys.path:
            sys.path.insert(0, str(ROOT / folder))
    for old_module, old_name, new_module, new_name in MOVED:
        gone = not hasattr(importlib.import_module(old_module), old_name)
        target = importlib.import_module(new_module)
        present = True
        for part in new_name.split("."):
            if not hasattr(target, part):
                present = False
                break
            target = getattr(target, part)
        detail = []
        if not gone:
            detail.append("старый адрес всё ещё отдаёт имя")
        if not present:
            detail.append("нового адреса нет")
        check(f"{old_module}.{old_name} → {new_module}.{new_name}: "
              "старый молчит, новый на месте", gone and present, "; ".join(detail))


def check_no_old_addresses() -> None:
    """Ни в одном .py проекта нет обращения по старому адресу.

    Алгоритм: прочитать и разобрать каждый файл (включая тесты), прогнать
    детектор старых адресов, собрать все срабатывания. Ловит и те
    обращения, до которых тесты не доходят. Номера строк — в сообщении."""
    uses = []
    for path in all_python_files():
        source = path.read_text(encoding="utf-8-sig")
        uses += [f"{path.relative_to(ROOT).as_posix()}:{use}"
                 for use in old_address_uses(ast.parse(source), MOVED)]
    check("ни в одном .py нет обращения по старому адресу", not uses,
          f"{len(uses)}: " + "; ".join(uses[:5]))


def check_modules_import() -> None:
    """Каждый модуль продукта импортируется без ошибок.

    Алгоритм: обойти модули продукта (backend/ и frontend/ без папки
    тестов), составить имя по пути от их папки и импортировать. Ловит
    ошибки времени импорта — например, имя, пропавшее после переезда, в
    модуле, который ни один тест не импортирует первым."""
    for path in product_python_files():
        relative = path.relative_to(ROOT)
        name = ".".join(relative.with_suffix("").parts[1:])
        try:
            importlib.import_module(name)
        except Exception as exc:  # любая ошибка импорта — провал с текстом
            check(f"модуль {relative.as_posix()} импортируется", False,
                  f"{type(exc).__name__}: {exc}")
        else:
            check(f"модуль {relative.as_posix()} импортируется", True)


RENDER_OPTIONS_FUNCS = {
    "autoclaw_export": ("render_text", "render_markdown", "render_json",
                        "session_payload", "export_one"),
    "zcode_export": ("render_text", "render_markdown", "render_json",
                     "session_payload", "export_one"),
    "renderkit": ("txt_turns", "md_turns"),
}


def check_render_signatures() -> None:
    """Опции рендера передаются одним объектом и только по ключевому
    слову (work_docs/work_plan.txt, п.1.2-а/б).

    Алгоритм: для каждой функции из RENDER_OPTIONS_FUNCS (оба движка и
    каркас renderkit) взять сигнатуру; параметр «options» обязан быть и
    обязан стоять после «*» (KEYWORD_ONLY) — так нельзя переставить
    аргументы местами, а забытый параметр даёт ошибку сразу.
    Автоклэв: app_version входит в options — отдельного параметра быть
    не должно."""
    if str(ROOT / "backend") not in sys.path:
        sys.path.insert(0, str(ROOT / "backend"))
    import autoclaw_export
    import zcode_export
    import renderkit

    modules = {"autoclaw_export": autoclaw_export,
               "zcode_export": zcode_export,
               "renderkit": renderkit}
    bad: list[str] = []
    for module_name, names in RENDER_OPTIONS_FUNCS.items():
        for name in names:
            sig = inspect.signature(getattr(modules[module_name], name))
            params = sig.parameters
            if "options" not in params:
                bad.append(f"{module_name}.{name}: параметра options нет")
            elif params["options"].kind is not inspect.Parameter.KEYWORD_ONLY:
                bad.append(f"{module_name}.{name}: options не keyword-only")
    check("рендеры: options — один объект, только по ключевому слову",
          not bad, "; ".join(bad[:5]))


def check_options_table() -> None:
    """Таблица опций (backend/options_table.py, п.1.1 плана
    work_docs/work_plan.txt) согласована со всеми потребителями:
    ExportOptions, надписи окна, настройки, матрица.

    Алгоритм — по каждой строке таблицы, затем обратно:
    1) у ExportOptions есть поле с именем строки и тем же умолчанием;
    2) заголовок строки (если задан) есть в BUILTIN на всех трёх номерах;
    3) настройки знают ключ строки: флаг — в config.OPTION_KEYS, лимит —
       ключ верхнего уровня; умолчание матрицы настроек равно умолчанию
       строки для форматов её графы «формат» (вне графы — False);
    4) матрица окна: MATRIX_ROWS в app.py — флаговые строки с заголовком
       в порядке таблицы;
    5) обратно: каждое поле ExportOptions, кроме fmt, lang и app_version,
       есть в таблице; OPTION_KEYS — ровно ключи флаговых строк по
       порядку таблицы."""
    if str(ROOT / "backend") not in sys.path:
        sys.path.insert(0, str(ROOT / "backend"))
    if str(ROOT / "frontend") not in sys.path:
        sys.path.insert(0, str(ROOT / "frontend"))
    from dataclasses import fields

    import options_table
    import config
    import i18n
    import app as app_module
    from adapter import ExportOptions

    bad: list[str] = []
    field_defaults = {f.name: f.default for f in fields(ExportOptions)}
    for row in options_table.OPTIONS:
        if row.key not in field_defaults:
            bad.append(f"{row.key}: поля ExportOptions нет")
        elif field_defaults[row.key] != row.default:
            bad.append(f"{row.key}: умолчание ExportOptions "
                       f"{field_defaults[row.key]!r} != таблицы {row.default!r}")
        if row.title is not None:
            for slot in i18n.LANG_SLOTS:
                if row.title not in i18n.BUILTIN[slot]:
                    bad.append(f"{row.key}: заголовка {row.title} нет "
                               f"в BUILTIN[{slot!r}]")
        if row.kind == "flag":
            if row.cfg_key not in config.OPTION_KEYS:
                bad.append(f"{row.key}: ключа настроек {row.cfg_key} нет "
                           "в OPTION_KEYS")
            for fmt in config.FORMATS:
                want = row.default if fmt in row.formats else False
                got = config.DEFAULTS["options"][fmt].get(row.cfg_key)
                if got != want:
                    bad.append(f"{row.key}: умолчание настроек {fmt} "
                               f"{got!r} != таблицы {want!r}")
        else:
            if config.DEFAULTS.get(row.cfg_key) != row.default:
                bad.append(f"{row.key}: DEFAULTS[{row.cfg_key}] "
                           f"{config.DEFAULTS.get(row.cfg_key)!r} "
                           f"!= таблицы {row.default!r}")
    check("таблица опций → ExportOptions, i18n, config: согласована",
          not bad, "; ".join(bad[:5]))

    derived = tuple((r.cfg_key, r.title) for r in options_table.OPTIONS
                    if r.title)
    check("MATRIX_ROWS — флаговые строки таблицы с заголовком, по порядку",
          app_module.MATRIX_ROWS == derived,
          f"{app_module.MATRIX_ROWS!r} != {derived!r}")

    table_keys = {r.key for r in options_table.OPTIONS}
    extra = sorted(set(field_defaults) - {"fmt", "lang", "app_version"}
                   - table_keys)
    check("ExportOptions → таблица: все поля кроме fmt/lang/app_version",
          not extra, f"в таблице нет: {extra}")

    cfg_flags = tuple(r.cfg_key for r in options_table.OPTIONS
                      if r.kind == "flag")
    check("OPTION_KEYS — ключи флаговых строк таблицы по порядку",
          config.OPTION_KEYS == cfg_flags,
          f"{config.OPTION_KEYS!r} != {cfg_flags!r}")


# Поля записей хода (backend/turns.py, п.1.3 плана; AutoClaw — 2.16b,
# ZCode — 2.17b) — порядок полей = сегодняшний порядок ключей словарей
# (часть байтового результата JSON: вложения идут в payload дословно).
# Задаётся списком здесь — проверка ловит и пропуск, и перестановку.
TURN_CLASSES = {
    "Turn": ("request", "citations", "request_at", "attachments",
             "answers", "tools", "narration", "call_ids", "created",
             "model",
             # 2.31b (bug50): развёрнутые вложения свёрнутого промпта
             "unfolded",
             # доправка 2.38rc: пределы модели хода (окно, максимум вывода)
             "model_limits"),
    "Answer": ("text", "at", "citations"),
    "ToolCall": ("name", "input", "output"),
    "Attachment": ("name", "path", "media", "size"),
    "CreatedFile": ("id", "call_id", "tool", "name", "path", "media",
                    "size", "at", "delivered"),
    "ZcTurn": ("request", "request_at", "attachments", "answers", "tools",
               "narration", "_seq", "system", "context_copy", "fork_note",
               "model", "work_secs", "summary_history", "compaction_before",
               "compaction_tokens", "reverted",
               # 2.30b (WT31): развёрнутые вложения свёрнутого промпта
               "unfolded",
               # 2.33b (пункт Е): созданные моделью файлы хода
               "created",
               # доправка 2.38rc: пределы модели ответа (окно, максимум вывода)
               "model_limits"),
    "ZcAnswer": ("text", "at"),
    "ZcToolCall": ("name", "status", "input", "output"),
    "ZcAttachment": ("name", "path", "media", "size",
                     # 2.30b (WT31): копия текста из базы (в json не идёт)
                     "preview", "preview_truncated"),
    # 2.30b (WT31): запись развёртывания — по вложению-кандидату
    "ZcUnfolded": ("name", "source", "partial"),
    # 2.31b (bug50): запись развёртывания AutoClaw — форма ZcUnfolded
    "AcUnfolded": ("name", "source", "partial"),
}


AC_LANG_FUNCS = ("t", "file_kind", "format_size", "messages_line",
                 "files_line", "token_header_lines", "render_tool",
                 "_tool_body", "text_file_row", "md_file_row",
                 "load_artifacts", "_txt_attach_block", "_txt_tools_block",
                 "_txt_narration_block", "_work_note", "_txt_files_block",
                 "_md_attach_block", "_md_tools_block", "_md_files_block")

# Функции ZCode, чей результат зависит от языка (инвентаризация 2.17b):
# t, fmt_size, model_label, token_header_lines; загрузчик build_turns
# (ставит модель-подпись model_label); render_tool_md и делегаты каркаса.
ZC_LANG_FUNCS = ("t", "fmt_size", "model_label", "token_header_lines",
                 "build_turns", "render_tool_md", "_txt_attach_block",
                 "_txt_tools_block", "_txt_narration_block", "_txt_work_note",
                 "_txt_created_block", "_md_attach_block", "_md_tools_block")

ENG_LANG_MODULES = (
    ("autoclaw", "autoclaw_export", AC_LANG_FUNCS, "AutoClawAdapter"),
    ("zcode", "zcode_export", ZC_LANG_FUNCS, "ZCodeAdapter"),
)


def check_lang_params() -> None:
    """Язык обоих движков — явный параметр, скрытого состояния нет
    (п.1.4 плана work_docs/work_plan.txt; AutoClaw — 2.16b, ZCode — 2.17b).

    Алгоритм: ни в одном модуле движка нет переменной LANG; у всех функций
    из AC_LANG_FUNCS/ZC_LANG_FUNCS параметр «lang» — keyword-only (в конце
    сигнатуры); у t обоих движков он без умолчания (забытый язык — ошибка
    сразу); метода _set_lang нет ни в BaseAdapter, ни в адаптерах движков
    (общий хук удалён вместе с последним LANG — 2.17b)."""
    if str(ROOT / "backend") not in sys.path:
        sys.path.insert(0, str(ROOT / "backend"))
    import inspect

    from adapter import BaseAdapter

    bad: list[str] = []
    for engine_key, module_name, funcs, adapter_name in ENG_LANG_MODULES:
        module = importlib.import_module(module_name)
        if getattr(module, "LANG", None) is not None:
            bad.append(f"{engine_key}: в модуле есть LANG")
        for name in funcs:
            params = inspect.signature(getattr(module, name)).parameters
            if "lang" not in params:
                bad.append(f"{engine_key}.{name}: параметра lang нет")
            elif params["lang"].kind is not inspect.Parameter.KEYWORD_ONLY:
                bad.append(f"{engine_key}.{name}: lang не keyword-only")
        t_params = inspect.signature(module.t).parameters
        if t_params["lang"].default is not inspect.Parameter.empty:
            bad.append(f"{engine_key}.t: lang с умолчанием "
                       "(забытый язык не поймать)")
        if "_set_lang" in vars(getattr(module, adapter_name)):
            bad.append(f"{engine_key}: у адаптера свой _set_lang")
    if "_set_lang" in vars(BaseAdapter):
        bad.append("BaseAdapter: нейтральный _set_lang остался")
    check("движки: язык — параметр, LANG/_set_lang убраны",
          not bad, "; ".join(bad[:5]))


def check_lang_numbers() -> None:
    """WT20 (2.27b, проверка 7.6в): язык в коде — ТОЛЬКО номер файла
    lang.N: ни вызова lang_code (убран вместе с именами), ни сравнения с
    именем «ru»/«en»/«zh». Имя как ДАННЫЕ разрешено: ключи COMMON/OWN,
    встроенные имена (SLOT_SHORT, lang_name), карта HTML_LANG.

    Алгоритм: по всем .py frontend/ и backend/ (кроме tests) — строка с
    «lang_code» или со сравнением ==/!= рядом с «ru»/«en»/«zh» — нарушение."""
    bad: list[str] = []
    pattern = re.compile(r"""(==|!=)\s*(['"])(?:ru|en|zh)\2""")
    for base in (ROOT / "backend", ROOT / "frontend"):
        for path in sorted(base.rglob("*.py")):
            if "tests" in path.parts:
                continue
            try:
                text = path.read_text(encoding="utf-8-sig")
            except OSError:
                continue
            for i, line in enumerate(text.split("\n"), 1):
                if "lang_code" in line:
                    bad.append(f"{path.name}:{i}: lang_code")
                if pattern.search(line):
                    bad.append(f"{path.name}:{i}: сравнение с именем языка")
    check("WT20: в коде нет lang_code и сравнений с «ru»/«en»/«zh» "
          "(язык — номер файла)", not bad, "; ".join(bad[:8]))


def check_turns_classes() -> None:
    """Записи хода обоих движков (backend/turns.py, п.1.3 плана
    work_docs/work_plan.txt; AutoClaw — 2.16b, ZCode — 2.17b) повторяют
    сегодняшние словари.

    Алгоритм: у каждого класса из TURN_CLASSES — поля dataclass по
    порядку равны списку (имена = сегодняшние ключи; порядок важен для
    JSON); у полей-списков умолчание — свежий список (field), у прочих —
    как у .get из прежнего кода (None или явное); slots нет (поля ходов
    меняются по ходу экспорта — assign_artifacts у AutoClaw, границы
    уплотнения у ZCode)."""
    if str(ROOT / "backend") not in sys.path:
        sys.path.insert(0, str(ROOT / "backend"))
    from dataclasses import fields

    import turns

    bad: list[str] = []
    for class_name, expected in TURN_CLASSES.items():
        cls = getattr(turns, class_name, None)
        if cls is None:
            bad.append(f"{class_name}: класса нет")
            continue
        names = tuple(f.name for f in fields(cls))
        if names != expected:
            bad.append(f"{class_name}: поля {names} != {expected}")
        if getattr(cls, "__slots__", None):
            bad.append(f"{class_name}: slots не допускаются")
    check("turns: поля записей движков = ключи словарей, по порядку",
          not bad, "; ".join(bad[:4]))


def check_langfmt_only() -> None:
    """WT20 этап 2 (2.28b, проверка 7.4): сравнений и выборок НОМЕРА
    языка в backend нет НИГДЕ — оформление читается из текстов языка
    (backend/langfmt.py берёт ключи fmt_* через labels.rows). До шага 3
    модуль langfmt был в списке исключений (ветвления по номеру жили
    в нём временно).

    Алгоритм: по всем .py backend/ (без tests) — нарушение, если строка
    содержит слово lang рядом с литералом «1»/«2»/«3» (сравнение,
    выборка .get, набор в скобках) или имя HTML_LANG. Умолчания сигнатур
    (lang: str = "1") — не сравнения, не нарушение."""
    bad: list[str] = []
    quoted = re.compile(r"['\"][123]['\"]")
    signature_default = re.compile(r"\blang\s*:\s*str\s*=")
    for path in sorted((ROOT / "backend").rglob("*.py")):
        if "tests" in path.parts:
            continue
        try:
            text = path.read_text(encoding="utf-8-sig")
        except OSError:
            continue
        for i, line in enumerate(text.split("\n"), 1):
            if "HTML_LANG" in line:
                bad.append(f"{path.name}:{i}: HTML_LANG")
                continue
            if signature_default.search(line):
                continue
            if re.search(r"\blang\b", line) and quoted.search(line):
                bad.append(f"{path.name}:{i}: {line.strip()[:60]}")
    check("WT20 этап 2: сравнений номера языка в backend нет ни одного "
          "(оформление — из файла)", not bad, "; ".join(bad[:4]))


def main() -> int:
    """Точка входа: подготовить чистый каталог конфигурации, прогнать
    проверки, убрать за собой."""
    print("Структурные тесты")
    config_dir = tempfile.mkdtemp(prefix="z5_structure_")
    os.environ["EXPORTCHAT_CONFIG_DIR"] = config_dir
    try:
        check_module_docstring()
        check_readme_version()
        check_textfmt_golden()
        check_move_golden()
        check_adapter_golden()
        check_adapter_protocol()
        check_base_selection()
        check_labels_golden()
        check_labels_common()
        check_label_keys()
        check_render_signatures()
        check_render_golden()
        check_app_surface()
        check_detector()
        check_old_addresses_gone()
        check_no_old_addresses()
        check_modules_import()
        check_options_table()
        check_turns_classes()
        check_lang_params()
        check_lang_numbers()
        check_langfmt_only()
    finally:
        os.environ.pop("EXPORTCHAT_CONFIG_DIR", None)
        shutil.rmtree(config_dir, ignore_errors=True)
    print("-" * 60)
    print(f"Итого: PASS={PASS_COUNT}, FAIL={FAIL_COUNT}")
    for line in FAILURES:
        print(f"  провал: {line}")
    return 1 if FAIL_COUNT else 0


if __name__ == "__main__":
    sys.exit(main())

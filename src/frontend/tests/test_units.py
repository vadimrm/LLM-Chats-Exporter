# -*- coding: utf-8 -*-
"""Модульные тесты: ExportChat.cfg + db_profiles.cfg, i18n, job_runner.

Запуск из корня репозитория:  python frontend\\tests\\test_units.py
Конфиг-тесты пишут только во временную папку (EXPORTCHAT_CONFIG_DIR).
Базы (если найдены) читаются только на чтение.
"""
from __future__ import annotations

import copy
import glob
import json
import os
import sqlite3
import re
import shutil
import sys
import tempfile
import threading
import time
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
sys.path.insert(0, str(ROOT / "frontend"))
sys.path.insert(0, str(ROOT / "backend"))

import config  # noqa: E402
import db_profiles  # noqa: E402
import i18n  # noqa: E402
import db_import as di  # noqa: E402
import job_runner as jr  # noqa: E402
import adapter  # noqa: E402  2.30b (WT28): остановка экспорта (check_stop)
import filekit  # noqa: E402  2.30b (WT28): крючок места записи
from adapter import ExportOptions, adapter_for  # noqa: E402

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


def drain_until(runner: jr.JobRunner, predicate, timeout: float = 60.0):
    """Собирать события, пока predicate(event) не сработает; вернуть всё.

    Возврат — только когда предикат совпал И рабочий поток освободился:
    событие кладётся в очередь чуть раньше сброса busy, и поспешный
    следующий submit был бы молча проигнорирован (гонка, ловилась редко).
    """
    events: list[tuple] = []
    matched = False
    deadline = time.time() + timeout
    while time.time() < deadline:
        for event in runner.drain():
            events.append(event)
            if predicate(event):
                matched = True
        if matched and not runner.busy():
            return events
        time.sleep(0.02)
    return events


def find_ac_db() -> Path | None:
    """Свежая живая база AutoClaw (runtime.sqlite с последним mtime
    из accounts/*) — или None, если не нашлась."""
    appdata = os.environ.get("APPDATA", "")
    cands = glob.glob(os.path.join(
        appdata, "AutoClaw*", "accounts", "*", "runtime", "runtime.sqlite"))
    return Path(max(cands, key=os.path.getmtime)) if cands else None


def test_config(tmp_base: Path, real_appdata: str | None) -> None:
    print("config (ExportChat.cfg)")
    # путь по умолчанию (запуск из исходников) — корень репозитория
    os.environ.pop("EXPORTCHAT_CONFIG_DIR", None)
    check("ExportChat.cfg из исходников — в корне репо",
          config.config_path() == ROOT / "ExportChat.cfg",
          str(config.config_path()))

    cfg_dir = tmp_base / "cfg"
    os.environ["EXPORTCHAT_CONFIG_DIR"] = str(cfg_dir)
    shutil.rmtree(cfg_dir, ignore_errors=True)
    empty_appdata = tmp_base / "empty_appdata"
    empty_appdata.mkdir(parents=True, exist_ok=True)
    os.environ["APPDATA"] = str(empty_appdata)

    values = config.load()
    check("load без файла → дефолты", values == copy.deepcopy(config.DEFAULTS))
    check("дефолт форматов MD+TXT", values["export_formats"] == ["md", "txt"])
    check("дефолт BOM: md/txt вкл, json выкл",
          values["options"]["md"]["bom"] and values["options"]["txt"]["bom"]
          and not values["options"]["json"]["bom"])
    # 2.30b (WT26): у html своя группа (четвёртая); умолчания — как у md,
    # кроме bom (BOM к HTML не относится); copy_files («Копировать файлы
    # чата») выключен во всех группах — обработка WT24
    check("2.30b (WT26): в настройках четыре группы — md, txt, json, html",
          list(values["options"]) == ["md", "txt", "json", "html"]
          and config.FORMATS == ("md", "txt", "json", "html")
          and config.EXPORT_FORMATS == config.FORMATS,
          str(list(values["options"])))
    check("2.30b (WT26): умолчания html = умолчаниям md, кроме bom (выкл)",
          values["options"]["html"]
          == {**values["options"]["md"], "bom": False}
          and values["options"]["html"]["bom"] is False,
          str(values["options"]["html"]))
    check("2.30b (WT26): copy_files по умолчанию выключен во всех группах, "
          "ключ — первый (первый ряд матрицы)",
          all(values["options"][fmt]["copy_files"] is False
              for fmt in config.FORMATS)
          and config.OPTION_KEYS[0] == "copy_files", str(config.OPTION_KEYS))
    check("в настройках НЕТ секции db_profiles (отдельный файл, раунд 19)",
          "db_profiles" not in values and "db_profiles" not in config.DEFAULTS)

    values["options"]["md"]["tools"] = True
    values["options"]["txt"]["bom"] = False
    values["export_formats"] = ["json"]
    values["tool_limit"] = 500
    values["single_file"] = True
    values["db_path_autoclaw"] = "C:\\a\\runtime.sqlite"
    values["db_path_zcode"] = "C:\\z\\db.sqlite"
    values["чужой_ключ"] = 1
    config.save(values)
    check("save создал файл", config.config_path().is_file())
    check("ExportChat.cfg записан с BOM",
          config.config_path().read_bytes()[:3] == b"\xef\xbb\xbf")

    again = config.load()
    check("roundtrip матрицы", again["options"]["md"]["tools"] is True
          and again["options"]["txt"]["bom"] is False)
    # 2.30b (WT26): группа html — своя, пишется и читается отдельно от md
    values["options"]["html"]["narration"] = True
    config.save(values)
    html26 = config.load()
    check("2.30b (WT26): roundtrip своей группы html (независимо от md)",
          html26["options"]["html"]["narration"] is True
          and html26["options"]["md"]["narration"] is False
          and html26["options"]["html"]["tools"] is False,
          str(html26["options"]["html"]))
    check("roundtrip форматов", again["export_formats"] == ["json"])
    check("roundtrip db_path_autoclaw (переименован из db_path, р36)",
          again["db_path_autoclaw"] == "C:\\a\\runtime.sqlite")
    check("roundtrip db_path_zcode",
          again["db_path_zcode"] == "C:\\z\\db.sqlite")
    check("roundtrip single_file (чекбокс, р20)",
          again["single_file"] is True)
    check("json BOM всегда False", again["options"]["json"]["bom"] is False)
    check("неизвестный ключ не сохранён", "чужой_ключ" not in again)
    check("версия конфига 11 (2.36rc, bug80: ключ column_widths; 10 — 2.30b, "
          "WT26: группа html и ключ copy_files; 9 — WT19, 2.25b: язык "
          "номером файла)",
          again["_version"] == 11
          and again["_version"] == config.DEFAULTS["_version"])
    check("дефолт форматов без html (по умолчанию снят, 2.24b)",
          "html" not in again["export_formats"]
          and set(config.DEFAULTS["options"]) == set(config.FORMATS))
    values["last_mode"] = "zcode"
    config.save(values)
    check("roundtrip last_mode (р44)", config.load()["last_mode"] == "zcode")
    values["last_mode"] = "мусор"
    config.save(values)
    check("р46: мусорный last_mode хранится как есть — решает App",
          config.load()["last_mode"] == "мусор", "")
    check("р46: data_dir/local_db_path рядом с конфигом",
          config.data_dir("zcode").name == "ZCodeData"
          and config.data_dir("autoclaw").name == "AutoClawData"
          and config.local_db_path("zcode").parent
          == config.data_dir("zcode")
          and config.local_db_path("zcode").name == "db.sqlite"
          and config.local_db_path("autoclaw").name == "runtime.sqlite"
          and config.local_index_path().name == "tasks-index.sqlite",
          str(config.local_db_path("zcode")))

    # р63 (я7): старый формат v1 — ПОВРЕЖДЁННЫЙ (строгая валидация):
    # прежде известные ключи молча читались; владелец потребовал считать
    # любую чужую структуру повреждением → дефолты, .err делает App
    v1 = {"_version": 1, "lang": "en", "tool_limit": 4000,
          "format": "json", "tools": True, "no_bom": True}
    config.config_path().write_text(json.dumps(v1), encoding="utf-8-sig")
    old = config.load()
    check("р63 (я7): старый v1 — повреждён → дефолты",
          old == copy.deepcopy(config.DEFAULTS), str(old))
    check("р63 (я7): validate(v1) = False", config.validate(v1) is False)

    # р81 (п.4) + 2.24b: миграция v6 → v7 → v8 — v6 валиден, no_files
    # просто выбрасывается, версия доходит до актуальной; прочие
    # настройки сохраняются; v5 — по-прежнему повреждён
    v6 = copy.deepcopy(config.DEFAULTS)
    v6["_version"] = 6
    v6["lang"] = "en"
    for fmt in config.FORMATS:
        v6["options"][fmt]["no_files"] = fmt == "md"
    config.config_path().write_text(json.dumps(v6), encoding="utf-8-sig")
    migrated = config.load()
    check("миграция v6 (с no_files) — до актуальной версии, не портится",
          migrated["_version"] == config.DEFAULTS["_version"]
          and migrated["lang"] == "2"
          and all("no_files" not in migrated["options"][f]
                  for f in config.FORMATS), str(migrated["options"]["md"]))
    # 2.24b: файл прежней АКТУАЛЬНОЙ версии (v7) — миграция номером,
    # без сброса; html в списке форматов принимается валидатором
    v7 = copy.deepcopy(config.DEFAULTS)
    v7["_version"] = 7
    v7["lang"] = "zh"
    v7["tool_limit"] = 4321
    v7["export_formats"] = ["md", "html"]
    config.config_path().write_text(json.dumps(v7), encoding="utf-8-sig")
    migrated7 = config.load()
    check("миграция v7 → v10 — файл прежней версии без предупреждений и сброса",
          migrated7["_version"] == config.DEFAULTS["_version"]
          and migrated7["lang"] == "3" and migrated7["tool_limit"] == 4321
          and migrated7["export_formats"] == ["md", "html"]
          and set(migrated7["options"]) == set(config.FORMATS),
          str(migrated7))
    check("html в списке форматов валиден (2.24b)",
          config.validate(config.migrate_v6(v7)) is True)
    # WT19 (2.25b): файл прежней актуальной версии (v8) — язык
    # ru/en/zh переносится в 1/2/3, прочее значение → «1»
    v8 = copy.deepcopy(config.DEFAULTS)
    v8["_version"] = 8
    v8["lang"] = "en"
    config.config_path().write_text(json.dumps(v8), encoding="utf-8-sig")
    migrated8 = config.load()
    check("миграция v8 → v10 — язык номером (en → 2)",
          migrated8["_version"] == config.DEFAULTS["_version"]
          and migrated8["lang"] == "2", str(migrated8["lang"]))
    v8["lang"] = "мусор"
    config.config_path().write_text(json.dumps(v8), encoding="utf-8-sig")
    check("миграция v8 → v10 — незнакомый язык → «1»",
          config.load()["lang"] == "1")
    v5 = copy.deepcopy(v6)
    v5["_version"] = 5
    config.config_path().write_text(json.dumps(v5), encoding="utf-8-sig")
    check("р81: v5 — повреждён → дефолты",
          config.load() == copy.deepcopy(config.DEFAULTS))

    # bug19 (2.21b): окно проверяет файл строго ДО load — перенос v6 → v7
    # должен применяться и там (общая migrate_v6), иначе файл v6 окно
    # переименовывает в .err, хотя load умеет его читать. Последовательность
    # окна: json.loads → migrate_v6 → validate.
    v6 = copy.deepcopy(config.DEFAULTS)
    v6["_version"] = 6
    v6["lang"] = "en"
    v6["tool_limit"] = 1234
    v6["output_dir"] = "X:\\out"
    v6["options"]["md"]["tools"] = True
    for fmt in config.FORMATS:
        v6["options"][fmt]["no_files"] = fmt == "md"
    config.config_path().write_text(json.dumps(v6), encoding="utf-8-sig")
    raw_cfg = json.loads(config.strip_json_comments(
        config.config_path().read_text(encoding="utf-8-sig")))
    window_damaged = not config.validate(config.migrate_v6(raw_cfg))
    migrated = config.load()
    check("№19: v6 в строгой проверке окна — не повреждён",
          window_damaged is False, f"damaged={window_damaged}")
    check("№19: v6 читается без .err, без сброса (непустые настройки)",
          config.config_path().is_file()
          and not Path(str(config.config_path()) + ".err").exists()
          and migrated["lang"] == "2" and migrated["tool_limit"] == 1234
          and migrated["output_dir"] == "X:\\out"
          and migrated["options"]["md"]["tools"] is True
          and all("no_files" not in migrated["options"][f]
                  for f in config.FORMATS),
          str(migrated))
    # 2.30b (WT26): «чужая» версия — следующая за актуальной (прежде 10)
    for bad_version in (5, 12):
        broken = copy.deepcopy(config.DEFAULTS)
        broken["_version"] = bad_version
        config.config_path().write_text(json.dumps(broken),
                                        encoding="utf-8-sig")
        raw_bad = json.loads(config.strip_json_comments(
            config.config_path().read_text(encoding="utf-8-sig")))
        check(f"№19: v{bad_version} — по-прежнему повреждён "
              f"(migrate_v6 чужую версию не правит)",
              config.validate(config.migrate_v6(raw_bad)) is False
              and config.load() == copy.deepcopy(config.DEFAULTS))

    # --- 2.30b (WT26): перенос v9 → v10 — у html своя колонка опций ------
    # Файлы выше собраны из НЫНЕШНИХ умолчаний (в них уже есть группа html
    # и copy_files) — они проверяют, что перенос такое не трогает. Здесь —
    # учебные файлы НАСТОЯЩЕГО прежнего вида, как писали старые сборки:
    # три группы (md/txt/json), без ключа copy_files. Ожидание владельца:
    # нет группы html — копия md с выключенным bom (результат экспорта не
    # меняется: html прежде читал колонку md), нет copy_files — выключен.
    def old_cfg(version: int, mutate=None) -> dict:
        """Учебный файл прежнего вида: без группы html и без copy_files;
        mutate(doc) — правки значений."""
        doc = copy.deepcopy(config.DEFAULTS)
        doc["_version"] = version
        doc["options"].pop("html")
        for sub in doc["options"].values():
            sub.pop("copy_files", None)
        if mutate is not None:
            mutate(doc)
        return doc

    def flavour(doc: dict) -> None:
        """Различимые значения в трёх прежних группах (не умолчения)."""
        doc["options"]["md"].update(tools=True, ctx=True, narration=False)
        doc["options"]["txt"].update(bom=False, narration=True)
        doc["export_formats"] = ["md", "html"]
        doc["tool_limit"] = 777

    def window_check(raw: object) -> bool:
        """Строгая проверка окна (app.py): json.loads → migrate_v6 → validate."""
        return config.validate(config.migrate_v6(raw))

    md9 = old_cfg(9, flavour)["options"]["md"]
    want_html = {**md9, "bom": False, "copy_files": False}
    v9 = old_cfg(9, flavour)
    check("WT26: учебный файл v9 — прежнего вида (без html, без copy_files) "
          "и строго уже не валиден",
          "html" not in v9["options"]
          and all("copy_files" not in sub for sub in v9["options"].values())
          and config.validate(v9) is False, str(list(v9["options"])))
    config.config_path().write_text(json.dumps(v9), encoding="utf-8-sig")
    got = config.load()
    check("WT26: перенос v9 → v10 → v11 — версия поднята, столбец HTML равен "
          "столбцу MD (bom выключен)",
          got["_version"] == 11 and got["_version"] == config.DEFAULTS["_version"]
          and got["options"]["html"] == want_html
          and got["options"]["html"]["tools"] is True
          and got["options"]["html"]["ctx"] is True
          and got["options"]["html"]["bom"] is False, str(got["options"]["html"]))
    check("WT26: перенос v9 → v10 — прочие настройки не тронуты",
          got["options"]["md"] == {**md9, "copy_files": False}
          and got["options"]["txt"] == {**v9["options"]["txt"], "copy_files": False}
          and got["options"]["json"] == {**v9["options"]["json"], "copy_files": False}
          and got["export_formats"] == ["md", "html"]
          and got["tool_limit"] == 777 and got["lang"] == "1",
          str(got["options"]["txt"]))
    check("WT26: после переноса copy_files выключен во всех четырёх группах",
          set(got["options"]) == {"md", "txt", "json", "html"}
          and all(got["options"][fmt]["copy_files"] is False
                  for fmt in config.FORMATS)
          and set(got["options"]["html"]) == set(config.OPTION_KEYS),
          str(sorted(got["options"])))
    check("WT26: файл v9 в строгой проверке окна — не повреждён",
          window_check(json.loads(config.strip_json_comments(
              config.config_path().read_text(encoding="utf-8-sig")))) is True)
    config.save(got)
    check("WT26: новый файл (v10) читается — четвёртая группа на месте",
          config.load() == got
          and json.loads(config.config_path().read_text(encoding="utf-8-sig"))
          == got
          and config.validate(config.load()) is True)

    # вся цепочка: учебные файлы v6/v7/v8 прежнего вида доходят до v10
    for ver, lang_was, lang_now in ((6, "en", "2"), (7, "zh", "3"),
                                    (8, "en", "2")):
        doc = old_cfg(ver, flavour)
        doc["lang"] = lang_was
        if ver == 6:
            for fmt, sub in doc["options"].items():
                sub["no_files"] = fmt == "md"
        config.config_path().write_text(json.dumps(doc), encoding="utf-8-sig")
        got = config.load()
        check(f"WT26: учебный файл v{ver} прежнего вида (без html, без "
              f"copy_files) → v10: html = md (bom выкл), язык {lang_now}",
              got["_version"] == config.DEFAULTS["_version"]
              and got["options"]["html"] == want_html
              and all("no_files" not in got["options"][fmt]
                      for fmt in config.FORMATS)
              and got["lang"] == lang_now and got["tool_limit"] == 777
              and got["export_formats"] == ["md", "html"],
              str(got["options"].get("html")))

    # v9 с выключенным bom в md → html тоже без bom
    def flavour_no_bom(doc: dict) -> None:
        """Как flavour, но в md выключен и bom."""
        flavour(doc)
        doc["options"]["md"].update(bom=False)

    v9_nb = old_cfg(9, flavour_no_bom)
    raw = config.migrate_v6(copy.deepcopy(v9_nb))
    check("WT26: v9 с bom выкл в md → html с bom выкл (копия md)",
          raw["options"]["html"] == {**v9_nb["options"]["md"], "copy_files": False}
          and config.validate(raw) is True, str(raw["options"].get("html")))

    # повреждённое — по-прежнему «повреждён»: перенос не «чинит»
    def damaged(name: str, doc: dict) -> None:
        """Перенос + обе проверки (окна и load) дают «повреждён»."""
        raw = config.migrate_v6(copy.deepcopy(doc))
        config.config_path().write_text(json.dumps(doc), encoding="utf-8-sig")
        check(name, window_check(copy.deepcopy(doc)) is False
              and config.validate(raw) is False
              and config.load() == copy.deepcopy(config.DEFAULTS))

    damaged("WT26: v10 прежнего вида (без группы html) — повреждён: "
            "перенос файлы текущей версии не трогает", old_cfg(10))
    damaged("WT26: v9, где вместо группы html мусор — повреждён (не «чинится»)",
            old_cfg(9, lambda d: d["options"].update(html=5)))
    damaged("WT26: v9 без группы md — повреждён (html не из чего создать)",
            old_cfg(9, lambda d: d["options"].pop("md")))
    damaged("WT26: v9 с copy_files не-булево — повреждён (уже есть — не "
            "трогается, решает validate)",
            old_cfg(9, lambda d: d["options"]["txt"].update(copy_files="да")))
    damaged("WT26: v9 без ключа в группе md — повреждён (копия html "
            "наследует неполную группу)",
            old_cfg(9, lambda d: d["options"]["md"].pop("narration")))

    # заводской ExportChat.factory.cfg (build/factory) — живой файл поставки:
    # копия в учебный каталог, оригинал не трогаем. 2.38: файл записан в текущем
    # виде (v11) — прежде с 2.13b лежал v7, и каждый первый запуск переносил его
    # цепочкой; прежний файл — литералом ниже (поставки 2.13b–2.37)
    factory = ROOT / "build" / "factory" / "ExportChat.factory.cfg"
    if factory.is_file():
        config.config_path().write_bytes(factory.read_bytes())
        got = config.load()
        check("2.38: заводской ExportChat.factory.cfg — текущей версии, читается "
              "без переноса: значения по умолчанию",
              json.loads(config.strip_json_comments(
                  factory.read_text(encoding="utf-8-sig")))["_version"]
              == config.DEFAULTS["_version"]
              and got == copy.deepcopy(config.DEFAULTS),
              str(got.get("_version")))
    else:
        print("      (build/factory/ExportChat.factory.cfg не найден — "
              "проверка заводского файла пропущена)")

    # прежний заводской файл (v7, «lang»: «ru») — как в поставках 2.13b–2.37:
    # читается переносом до v11
    factory_v7 = {
        "_version": 7, "lang": "ru", "output_dir": "", "db_path_autoclaw": "",
        "db_path_zcode": "", "export_formats": ["md", "txt"],
        "options": {fmt: {"tools": False, "narration": False, "all_files": False,
                         "bom": fmt != "json", "ctx": False}
                    for fmt in ("md", "txt", "json")},
        "tool_limit": 1000, "window_geometry": "", "single_file": False,
        "show_subagents": False, "last_mode": "zcode"}
    config.config_path().write_text(json.dumps(factory_v7), encoding="utf-8-sig")
    got = config.load()
    check("WT26: копия заводского ExportChat.factory.cfg прежних поставок (v7, "
          "«lang»: «ru») → v11: html = md (bom выкл), copy_files выкл, язык «1»",
          got["_version"] == 11 and got["lang"] == "1"
          and got["options"]["html"]
          == {**got["options"]["md"], "bom": False}
          and all(got["options"][fmt]["copy_files"] is False
                  for fmt in config.FORMATS), str(got["options"].get("html")))

    # р83 (п.2): строки конфигов длиннее 500 литер — обрезка + реестр
    config.LONG_STRING_FILES.clear()
    long_cfg = copy.deepcopy(config.DEFAULTS)
    long_cfg["output_dir"] = "Я" * 600
    long_cfg["db_path_zcode"] = "Z" * 501
    config.config_path().write_text(json.dumps(long_cfg),
                                    encoding="utf-8-sig")
    clipped_cfg = config.load()
    check("р83: cfg-строки обрезаны до 500 (короткая 501 — тоже)",
          len(clipped_cfg["output_dir"]) == 500
          and clipped_cfg["output_dir"] == "Я" * 500
          and len(clipped_cfg["db_path_zcode"]) == 500,
          (len(clipped_cfg["output_dir"]),
           len(clipped_cfg["db_path_zcode"])))
    check("р83: имя файла в реестре длинных строк",
          config.LONG_STRING_FILES == ["ExportChat.cfg"],
          str(config.LONG_STRING_FILES))
    check("р83: clip_long — не-строки и короткие проходят",
          config.clip_long(7, "x.cfg") == 7
          and config.clip_long("abc", "x.cfg") == "abc")

    # р83: внешний lang-файл — значения обрезаются (2.32b, bug59: файл
    # формата 3 — прежде две служебные строки сборок 2.25b–2.26b)
    import i18n as i18n_mod
    config.LONG_STRING_FILES.clear()
    (config.config_dir() / "lang.1").write_text(
        json.dumps({"_version": 3, "lang_name": "ru",
                    "btn_donate": "D" * 600}),
        encoding="utf-8-sig")
    i18n_mod.set_lang("1")
    check("р83: lang-значение обрезано до 500, файл в реестре",
          len(i18n_mod.tr("btn_donate")) == 500
          and config.LONG_STRING_FILES == ["lang.1"],
          (len(i18n_mod.tr("btn_donate")), str(config.LONG_STRING_FILES)))
    (config.config_dir() / "lang.1").unlink()
    i18n_mod.set_lang("1")

    # %APPDATA% НЕ читается никогда — даже если там лежит конфиг
    (empty_appdata / "ExportChat.cfg").write_text(
        json.dumps({"_version": 3, "lang": "en", "tool_limit": 777}),
        encoding="utf-8-sig")
    os.remove(config.config_path())
    check("конфиг из %APPDATA% не подхватывается (портативность, раунд 13)",
          config.load() == copy.deepcopy(config.DEFAULTS))
    shutil.rmtree(empty_appdata, ignore_errors=True)
    empty_appdata.mkdir(parents=True, exist_ok=True)
    check("папка вывода по умолчанию (исходники) — корень репо (раунд 13)",
          config.default_output_dir() == ROOT, str(config.default_output_dir()))

    config.config_path().write_text("{ это не json", encoding="utf-8")
    check("повреждённый файл → дефолты",
          config.load() == copy.deepcopy(config.DEFAULTS))

    # мутации загруженного словаря не портят ни DEFAULTS, ни следующий load
    values = config.load()
    values["lang"] = "en"
    values["options"]["md"]["bom"] = False
    fresh = config.load()
    check("DEFAULTS не мутируются: lang", fresh["lang"] == "1")
    check("DEFAULTS не мутируются: options",
          fresh["options"]["md"]["bom"] is True)
    check("DEFAULTS не мутируются на месте",
          config.DEFAULTS["lang"] == "1")

    if real_appdata is None:
        os.environ.pop("APPDATA", None)
    else:
        os.environ["APPDATA"] = real_appdata


def test_db_profiles(tmp_base: Path, real_appdata: str | None) -> None:
    print("db_profiles (db_profiles.cfg — источник правды)")
    check("normalize(None) → дефолты",
          db_profiles.normalize(None) == db_profiles.DEFAULT_PROFILES)
    check("normalize(мусор) → дефолты",
          db_profiles.normalize([1, 2]) == db_profiles.DEFAULT_PROFILES)

    # битые поля одного профиля → секция целиком из умолчаний (раунд 19)
    broken = copy.deepcopy(db_profiles.DEFAULT_PROFILES)
    broken["zcode"]["main_file"] = ""
    check("normalize: пустое main_file → дефолты",
          db_profiles.normalize(broken) == db_profiles.DEFAULT_PROFILES)
    broken = copy.deepcopy(db_profiles.DEFAULT_PROFILES)
    broken["autoclaw"]["paths"] = []
    check("normalize: paths=[] → дефолты",
          db_profiles.normalize(broken) == db_profiles.DEFAULT_PROFILES)
    broken = copy.deepcopy(db_profiles.DEFAULT_PROFILES)
    broken["autoclaw"].pop("validated_with_last", None)
    check("normalize: нет validated_with_last → дефолты (3.1: оба ключа "
          "обязательны)",
          db_profiles.normalize(broken) == db_profiles.DEFAULT_PROFILES)

    # --- р67: формат v3 — полный список файлов, пути относительно
    # главного, проверка _version ---
    zc3 = db_profiles.DEFAULT_PROFILES["zcode"]
    ac3 = db_profiles.DEFAULT_PROFILES["autoclaw"]
    check("р67: заводские комплекты — AC 3 файла, ZC 6",
          len(ac3["files"]) == 3 and len(zc3["files"]) == 6
          and set(ac3["files"]) == {"runtime.sqlite",
                                    "runtime.sqlite-wal",
                                    "runtime.sqlite-shm"}
          and set(zc3["files"]) == {
              "db.sqlite", "db.sqlite-wal", "db.sqlite-shm",
              "tasks-index.sqlite", "tasks-index.sqlite-wal",
              "tasks-index.sqlite-shm"},
          str(sorted(zc3["files"])))
    check("р67: _version = 3 в заводском; is_valid требует её",
          db_profiles.DEFAULT_PROFILES.get("_version") == 3
          and db_profiles.is_valid(db_profiles.DEFAULT_PROFILES))
    no_ver = copy.deepcopy(db_profiles.DEFAULT_PROFILES)
    no_ver.pop("_version")
    check("р67: без _version → битый (дефолты)",
          db_profiles.is_valid(no_ver) is False
          and db_profiles.normalize(no_ver) == db_profiles.DEFAULT_PROFILES)
    old_ver = copy.deepcopy(db_profiles.DEFAULT_PROFILES)
    old_ver["_version"] = 2
    check("р67: _version 2 → битый",
          db_profiles.is_valid(old_ver) is False)
    broken = copy.deepcopy(db_profiles.DEFAULT_PROFILES)
    del broken["zcode"]["files"]["db.sqlite-shm"]
    check("р67: неполный комплект (5 файлов) → дефолты",
          db_profiles.normalize(broken) == db_profiles.DEFAULT_PROFILES)
    broken = copy.deepcopy(db_profiles.DEFAULT_PROFILES)
    del broken["zcode"]["second_file"]
    check("р67: zcode без second_file → дефолты",
          db_profiles.normalize(broken) == db_profiles.DEFAULT_PROFILES)
    broken = copy.deepcopy(db_profiles.DEFAULT_PROFILES)
    broken["zcode"]["main_file"] = "other.sqlite"
    check("р67: main_file != стандартного локального имени → дефолты",
          db_profiles.normalize(broken) == db_profiles.DEFAULT_PROFILES)
    check("р67: main_file_of / second_file_of / files_of",
          db_profiles.main_file_of("zcode") == "db.sqlite"
          and db_profiles.main_file_of("autoclaw") == "runtime.sqlite"
          and db_profiles.second_file_of("zcode") == "tasks-index.sqlite"
          and db_profiles.second_file_of("autoclaw") is None
          and db_profiles.files_of("autoclaw")["runtime.sqlite-wal"] == ".")
    check("р67: companion_path — относительно главного (v2-раскладка)",
          db_profiles.companion_path(
              "zcode", Path("C:/u/.zcode/cli/db/db.sqlite"),
              "tasks-index.sqlite").as_posix()
          == "C:/u/.zcode/cli/db/../../v2/tasks-index.sqlite",
          db_profiles.companion_path(
              "zcode", Path("C:/u/.zcode/cli/db/db.sqlite"),
              "tasks-index.sqlite").as_posix())
    check("р67: companion_path wal — рядом с главным",
          db_profiles.companion_path(
              "autoclaw", Path("C:/x/runtime.sqlite"),
              "runtime.sqlite-wal") == Path("C:/x/runtime.sqlite-wal"))

    # %APPDATA% НЕ читается никогда — даже если там лежит конфиг
    (empty_appdata / "ExportChat.cfg").write_text(
        json.dumps({"_version": 3, "lang": "en", "tool_limit": 777}),
        encoding="utf-8-sig")
    os.remove(config.config_path())
    check("конфиг из %APPDATA% не подхватывается (портативность, раунд 13)",
          config.load() == copy.deepcopy(config.DEFAULTS))
    shutil.rmtree(empty_appdata, ignore_errors=True)
    empty_appdata.mkdir(parents=True, exist_ok=True)
    check("папка вывода по умолчанию (исходники) — корень репо (раунд 13)",
          config.default_output_dir() == ROOT, str(config.default_output_dir()))

    config.config_path().write_text("{ это не json", encoding="utf-8")
    check("повреждённый файл → дефолты",
          config.load() == copy.deepcopy(config.DEFAULTS))

    # мутации загруженного словаря не портят ни DEFAULTS, ни следующий load
    values = config.load()
    values["lang"] = "en"
    values["options"]["md"]["bom"] = False
    fresh = config.load()
    check("DEFAULTS не мутируются: lang", fresh["lang"] == "1")
    check("DEFAULTS не мутируются: options",
          fresh["options"]["md"]["bom"] is True)
    check("DEFAULTS не мутируются на месте",
          config.DEFAULTS["lang"] == "1")

    if real_appdata is None:
        os.environ.pop("APPDATA", None)
    else:
        os.environ["APPDATA"] = real_appdata


def test_db_profiles(tmp_base: Path, real_appdata: str | None) -> None:
    print("db_profiles (db_profiles.cfg — источник правды)")
    check("normalize(None) → дефолты",
          db_profiles.normalize(None) == db_profiles.DEFAULT_PROFILES)
    check("normalize(мусор) → дефолты",
          db_profiles.normalize([1, 2]) == db_profiles.DEFAULT_PROFILES)

    # битые поля одного профиля → секция целиком из умолчаний (раунд 19)
    broken = copy.deepcopy(db_profiles.DEFAULT_PROFILES)
    broken["autoclaw"]["paths"] = []
    check("normalize: paths=[] → дефолты",
          db_profiles.normalize(broken) == db_profiles.DEFAULT_PROFILES)
    broken = copy.deepcopy(db_profiles.DEFAULT_PROFILES)
    broken["autoclaw"].pop("validated_with_last", None)
    check("normalize: нет validated_with_last → дефолты (3.1: оба ключа "
          "обязательны)",
          db_profiles.normalize(broken) == db_profiles.DEFAULT_PROFILES)


    # --- жизненный цикл файла db_profiles.cfg (решение владельца р19) ---
    cfg_dir = tmp_base / "dbp"
    shutil.rmtree(cfg_dir, ignore_errors=True)
    os.environ["EXPORTCHAT_CONFIG_DIR"] = str(cfg_dir)

    # 1) файла нет → записать заводской + СООБЩИТЬ
    profiles, note = db_profiles.load()
    path = cfg_dir / "db_profiles.cfg"
    check("нет файла → заводской записан", path.is_file(), str(path))
    check("нет файла → сообщение dbp_missing", note == "dbp_missing", str(note))
    check("нет файла → профили по умолчанию",
          profiles == db_profiles.DEFAULT_PROFILES)
    check("заводской файл — UTF-8 с BOM",
          path.read_bytes()[:3] == b"\xef\xbb\xbf")
    doc = json.loads(path.read_text(encoding="utf-8-sig"))
    check("заводской файл — валидный JSON с подсказками человеку",
          db_profiles.is_valid(doc) and "_about" in doc and "_substitutions" in doc)

    # 2) валидный файл → читается как есть, программой не трогается
    before = path.read_bytes()
    custom = copy.deepcopy(db_profiles.DEFAULT_PROFILES)
    custom["autoclaw"]["paths"] = ["%APPDATA%/NewClaw/accounts/*/db.sqlite"]
    path.write_text(json.dumps(
        {"_version": 4, "_about": "мои пути", **custom},
        ensure_ascii=False, indent=2), encoding="utf-8-sig")
    profiles, note = db_profiles.load()
    check("валидный файл → без сообщения", note is None, str(note))
    check("валидный файл → СВОИ пути возвращены",
          profiles["autoclaw"]["paths"]
          == ["%APPDATA%/NewClaw/accounts/*/db.sqlite"])
    check("подсказки (_about) в данные не попадают", "_about" not in profiles)
    stamp = path.stat().st_mtime_ns
    db_profiles.load()
    check("повторный load не трогает валидный файл (mtime тот же)",
          path.stat().st_mtime_ns == stamp)

    # р83 (п.2): строки db_profiles.cfg длиннее 500 — обрезка + реестр
    config.LONG_STRING_FILES.clear()
    custom["zcode"]["validated_with_last"] = "V" * 600
    path.write_text(json.dumps(
        {"_version": 4, "_about": "мои пути", **custom},
        ensure_ascii=False, indent=2), encoding="utf-8-sig")
    profiles, note = db_profiles.load()
    last = profiles["zcode"].get("validated_with_last") or ""
    check("р83: dbp validated_with_last обрезан до 500, файл в реестре",
          len(last) == 500 and last == "V" * 500
          and config.LONG_STRING_FILES == ["db_profiles.cfg"],
          (len(last), str(config.LONG_STRING_FILES)))
    custom["zcode"]["validated_with_last"] = "ZCode 4.2.1"
    path.write_text(json.dumps(
        {"_version": 4, "_about": "мои пути", **custom},
        ensure_ascii=False, indent=2), encoding="utf-8-sig")

    # 3) битый файл → переименован в .err, записан заводской, СООБЩИТЬ
    path.write_text("{ это не json", encoding="utf-8")
    profiles, note = db_profiles.load()
    check("битый файл → сообщение dbp_corrupt", note == "dbp_corrupt", str(note))
    err = cfg_dir / "db_profiles.cfg.err"
    check("битый файл переименован в .err",
          err.is_file() and err.read_text(encoding="utf-8") == "{ это не json")
    check("битый файл → заводской записан заново",
          path.is_file() and db_profiles.is_valid(
              json.loads(path.read_text(encoding="utf-8-sig"))))

    # 4) валидный по JSON, но битый по смыслу → тоже .err + заводской;
    #    р67: и файл с НЕВЕРНОЙ версией формата — тоже
    bad = {"_version": 4, "autoclaw": {"main_file": ""},
           "zcode": "мусор"}
    path.write_text(json.dumps(bad), encoding="utf-8-sig")
    profiles, note = db_profiles.load()
    check("невалидная структура → dbp_corrupt", note == "dbp_corrupt", str(note))
    check("невалидная структура → заводской восстановлен",
          profiles == db_profiles.DEFAULT_PROFILES
          and db_profiles.is_valid(json.loads(path.read_text(encoding="utf-8-sig"))))
    path.write_text(json.dumps({"_version": 2, **custom},
                               ensure_ascii=False), encoding="utf-8-sig")
    profiles, note = db_profiles.load()
    check("р67: _version 2 в файле → dbp_corrupt + заводской",
          note == "dbp_corrupt"
          and profiles == db_profiles.DEFAULT_PROFILES)

    # 3.1 (2.20b): файл ПРЕЖНЕГО формата (_version 3, секции старого вида
    # с validated_with) — по решению владельца считается повреждённым:
    # .err + заводской (v4) + сообщение dbp_corrupt
    old_v3 = copy.deepcopy(db_profiles.DEFAULT_PROFILES)
    for mode in ("autoclaw", "zcode"):
        old_v3[mode].pop("validated_with_old", None)
        old_v3[mode].pop("validated_with_last", None)
        old_v3[mode]["validated_with"] = (
            "AutoClaw 2.3.1.406" if mode == "autoclaw"
            else "ZCode 3.17.2.9661")
    path.write_text(json.dumps({"_version": 3, **old_v3},
                               ensure_ascii=False, indent=2),
                    encoding="utf-8-sig")
    profiles, note = db_profiles.load()
    check("3.1: файл формата 3 → dbp_corrupt (нота понятна: файл заменён)",
          note == "dbp_corrupt", str(note))
    check("3.1: файл формата 3 → .err с прежним содержимым",
          err.is_file() and '"_version": 3' in
          err.read_text(encoding="utf-8-sig"))
    fresh = json.loads(path.read_text(encoding="utf-8-sig"))
    check("3.1: заводской записан формата 4 с двумя ключами версий",
          fresh["_version"] == 4
          and fresh["autoclaw"]["validated_with_old"] == "AutoClaw 2.3.1.406"
          and fresh["autoclaw"]["validated_with_last"] == "AutoClaw 2.8.3"
          and fresh["zcode"]["validated_with_old"] == "ZCode 3.17.2.9661"
          and fresh["zcode"]["validated_with_last"] == "ZCode 4.2.1",
          str(fresh.get("_version")))
    check("3.1: профили после восстановления — по умолчанию",
          profiles == db_profiles.DEFAULT_PROFILES)

    # 5) wildcard + свежесть по mtime во временной структуре
    fake_appdata = tmp_base / "fake_appdata"
    acc = fake_appdata / "AutoClaw-official" / "accounts" / "a1" / "runtime"
    acc2 = fake_appdata / "AutoClaw-official" / "accounts" / "a2" / "runtime"
    for d in (acc, acc2):
        d.mkdir(parents=True, exist_ok=True)
    (acc / "runtime.sqlite").write_bytes(b"old")
    time.sleep(0.02)
    (acc2 / "runtime.sqlite").write_bytes(b"new")
    os.environ["APPDATA"] = str(fake_appdata)
    try:
        found = db_profiles.find_db("autoclaw", profiles)
        check("find_db: wildcard находит свежую базу",
              found == acc2 / "runtime.sqlite", str(found))
        check("find_db: неизвестный режим → None",
              db_profiles.find_db("nope") is None)
        custom_fake = copy.deepcopy(db_profiles.DEFAULT_PROFILES)
        custom_fake["autoclaw"]["paths"] = ["%APPDATA%/Нету/нигде.sqlite"]
        check("find_db: своих путей нет → None",
              db_profiles.find_db("autoclaw", custom_fake) is None)
    finally:
        if real_appdata is None:
            os.environ.pop("APPDATA", None)
        else:
            os.environ["APPDATA"] = real_appdata

    # точный путь без wildcard: есть → возвращается; нет → None (раунд 19)
    exact_dir = tmp_base / "exact"
    exact_dir.mkdir(parents=True, exist_ok=True)
    (exact_dir / "runtime.sqlite").write_bytes(b"x")
    exact = copy.deepcopy(db_profiles.DEFAULT_PROFILES)
    exact["autoclaw"]["paths"] = [str(exact_dir / "runtime.sqlite")]
    check("find_db: точный путь без wildcard находит",
          db_profiles.find_db("autoclaw", exact) == exact_dir / "runtime.sqlite")
    exact["autoclaw"]["paths"] = [str(exact_dir / "нет-такого.sqlite")]
    check("find_db: точный путь отсутствует → None",
          db_profiles.find_db("autoclaw", exact) is None)

    zc = db_profiles.find_db("zcode", db_profiles.DEFAULT_PROFILES)
    if zc is not None:
        check("find_db zcode: реальная база найдена по ~",
              zc.name == "db.sqlite", str(zc))
    else:
        print("      (ZCode база не найдена — проверка пропущена)")

def _old_texts(path: str, names: tuple[str, ...]) -> dict:
    """Таблицы 2.26b из git (f52e1e8 — вер. 2.26b): константы-словари
    модуля (STRINGS, COMMON, OWN), снятые разбором дерева без импорта
    старого кода. Проверка 7.6б: тексты встроенного запаса дословно
    прежние."""
    import ast as _ast
    import subprocess as _sp
    raw = _sp.run(["git", "show", f"f52e1e8:{path}"],
                  capture_output=True, check=True).stdout
    out: dict = {}
    for node in _ast.parse(raw.decode("utf-8-sig")).body:
        target = None
        if (isinstance(node, _ast.Assign) and len(node.targets) == 1):
            target = node.targets[0]
        elif isinstance(node, _ast.AnnAssign):
            target = node.target
        if (isinstance(target, _ast.Name) and target.id in names
                and isinstance(node.value, _ast.Dict)):
            out[target.id] = _ast.literal_eval(node.value)
    return out


def test_i18n(tmp_base: Path) -> None:
    print("i18n")
    # 2.29b (проверка 2): новые ключи версии 3 — тексты утверждены
    # владельцем 04.12.2026 (Р5.1.39. плана); для окна — четыре ключа
    # bug27/bug28, для экспорта — флажок, строка форка (три части),
    # запасные названия чатов и «файл» у ZCode (bug29)
    NEW_WINDOW = {
        "job_all_in_one": {"1": "всё в один файл",
                           "2": "all in one file",
                           "3": "全部写入一个文件"},
        "err_unknown_job": {"1": "неизвестный тип задания: {kind}",
                            "2": "unknown job type: {kind}",
                            "3": "未知任务类型：{kind}"},
        "err_unknown_mode": {"1": "неизвестный режим: {mode}",
                             "2": "unknown mode: {mode}",
                             "3": "未知模式：{mode}"},
        "err_db_read": {"1": "не удалось прочитать файл как базу SQLite "
                             "({exc}): {master}",
                        "2": "failed to read the file as an SQLite "
                             "database ({exc}): {master}",
                        "3": "无法将文件读取为 SQLite 数据库（{exc}）：{master}"},
    }
    # 2.30b (WT26): надпись первого ряда матрицы опций (столбец HTML —
    # «Копировать файлы чата»); тексты утверждены владельцем (задание
    # шага 4), менять ни на букву нельзя. Ключ версии 3 — в файлах
    # 2.27b/2.28b его нет
    NEW_WINDOW_230B = {
        "row_copy_files": {"1": "Копировать файлы чата",
                           "2": "Copy chat files",
                           "3": "复制对话文件"},
    }
    # 2.30b (WT28): кнопка «Прервать экспорт» — надпись кнопки, статус
    # остановки и предупреждение «поток остановить не удалось» (ступень
    # 3); тексты утверждены владельцем 09.12.2026 (план, Р7.12.6. (1),
    # (2), (10)), менять ни на букву нельзя. Ключи версии 3 — в файлах
    # 2.27b/2.28b их нет
    NEW_WINDOW_230B_WT28 = {
        "btn_stop_export": {"1": "Прервать экспорт",
                            "2": "Stop export",
                            "3": "中止导出"},
        "status_batch_stopped": {
            "1": "Экспорт прерван: готово {ok} файл(ов) из {total}, "
                 "ошибок: {err}",
            "2": "Export stopped: {ok} file(s) of {total}, {err} failed",
            "3": "导出已中止：共 {total} 个文件，已完成 {ok} 个，{err} 个错误"},
        "status_stop_failed": {
            "1": "Экспорт прерван, но остановить сбойный поток не удалось — "
                 "перезапустите программу",
            "2": "Export stopped, but the stuck worker thread could not be "
                 "stopped — restart the program",
            "3": "导出已中止，但无法终止卡住的工作线程——请重启程序"},
    }
    NEW_EXPORT = {
        "exp_toc_new_tab": {"1": "Открывать ссылки в новой вкладке",
                            "2": "Open links in a new tab",
                            "3": "在新标签页中打开链接"},
        "exp_zc_fork_of": {"1": "Форк от «{chat}»",
                           "2": "Fork of “{chat}”",
                           "3": "分支自“{chat}”"},
        "exp_zc_fork_diverge_msg": {
            "1": ": точка расхождения — сообщение «{snippet}» ({when})",
            "2": ": divergence point — message “{snippet}” ({when})",
            "3": "：分叉点——消息“{snippet}”（{when}）"},
        "exp_zc_fork_diverge": {"1": ": точка расхождения ({when})",
                                "2": ": divergence point ({when})",
                                "3": "：分叉点（{when}）"},
        "exp_zc_fallback_title": {"1": "ZCode chat", "2": "ZCode chat",
                                  "3": "ZCode chat"},
        "exp_ac_fallback_title": {"1": "AutoClaw", "2": "AutoClaw",
                                  "3": "AutoClaw"},
        "exp_zc_file": {"1": "файл", "2": "file", "3": "文件"},
    }
    # 2.30b (WT31): примечания развёртывания свёрнутого промпта — тексты
    # утверждены владельцем 09.12.2026; {name} — имя вложения
    NEW_EXPORT_230B = {
        "exp_zc_unfolded": {"1": "Промпт развёрнут из вложения: \"{name}\"",
                            "2": "Prompt unfolded from attachment: \"{name}\"",
                            "3": "提示词由附件展开：“{name}”"},
        "exp_zc_unfolded_db": {
            "1": "Промпт развёрнут из вложения: \"{name}\" — файл не "
                 "найден, текст взят из базы",
            "2": "Prompt unfolded from attachment: \"{name}\" — file not "
                 "found, text taken from the database",
            "3": "提示词由附件展开：“{name}”——未找到文件，文本取自数据库"},
        "exp_zc_unfolded_part": {
            "1": "Промпт развёрнут из вложения: \"{name}\" — файл не "
                 "найден, текст неполный: в базе только начало",
            "2": "Prompt unfolded from attachment: \"{name}\" — file not "
                 "found, the text is incomplete: the database holds only "
                 "the beginning",
            "3": "提示词由附件展开：“{name}”——未找到文件，文本不完整：数据库中只有开头"},
        "exp_zc_unfold_fail": {
            "1": "Вложение не развёрнуто: \"{name}\" — файл не найден",
            "2": "Attachment not unfolded: \"{name}\" — file not found",
            "3": "附件未展开：“{name}”——未找到文件"},
    }
    # 2.31b (bug50): те же четыре примечания — для AutoClaw (exp_ac_);
    # тексты утверждены владельцем 09.12.2026 — дословно ZCode (WT31)
    NEW_EXPORT_231B = {
        "exp_ac_" + k[len("exp_zc_"):]: dict(v)
        for k, v in NEW_EXPORT_230B.items()
    }
    # 2.31b (WT24): копирование файлов чата — строка шапки и пометки
    # строки вложения; русский — слова владельца из плана шага 6 дословно
    NEW_EXPORT_231B_WT24 = {
        "exp_chat_files_line": {"1": "Файлы чата", "2": "Chat files",
                                "3": "对话文件"},
        "exp_file_missing": {"1": "файл недоступен", "2": "file unavailable",
                             "3": "文件不可用"},
        "exp_file_too_large": {
            "1": "файл пропущен: он больше 10МБ",
            "2": "file skipped: it is larger than 10 MB",
            "3": "文件已跳过：大于 10MB",
        },
    }
    # --- 7.6а (WT20; 2.28b: надписи плюс оформление; 2.29b: формат 3 —
    # 186 ключей; 2.30b, bug38: 187 — добавлен ключ окна
    # lang_file_duplicate; 2.30b, WT31: 191 — четыре примечания
    # развёртывания свёрнутого промпта; 2.30b, WT26: 192 — row_copy_files;
    # 2.30b, WT28: 195 — три надписи кнопки «Прервать экспорт»;
    # 2.31b, bug50: 199 — те же четыре примечания для AutoClaw;
    # 2.31b, WT24: 199 — было 195, добавлены exp_chat_files_line,
    # exp_file_missing, exp_file_too_large, fmt_chat_files_copied):
    # набор ключей встроенного запаса
    # одинаков у номеров 1, 2, 3 и равен ключам файла (со служебным
    # «_version») ---
    import labels
    keys = set(i18n.BUILTIN["1"])
    check("ключи запаса 1=2=3 (окно)",
          keys == set(i18n.BUILTIN["2"]) == set(i18n.BUILTIN["3"]),
          f"разница: {keys ^ set(i18n.BUILTIN['2'])} / "
          f"{keys ^ set(i18n.BUILTIN['3'])}")
    lkeys = set(labels.BUILTIN["1"])
    check("ключи запаса 1=2=3 (экспорт и оформление)",
          lkeys == set(labels.BUILTIN["2"]) == set(labels.BUILTIN["3"]),
          f"разница: {lkeys ^ set(labels.BUILTIN['2'])}")
    check("ключи файла (215; доделка 2.38rc: было 214 — +status_batch_pack — "
          "прогресс пака «в один файл»; доправка 2.38rc: было 211 — +fmt_model_ctx, "
          "fmt_model_out, fmt_model_limits — подпись пределов модели; "
          "2.34b: было 210 — +exp_zc_files_created; "
          "2.33b, bug66: было 211 — "
          "−exp_chat_files_earlier, −warn_file_unread; 2.33b, пункт Е: "
          "было 209 — +created_txt; 2.32b, Р6.1.25.: "
          "было 205 — +6 ключей "
          "окна: "
          "lang_file_newer и пять причин lang_file_r_*; 2.32b, Р6.1.18.: "
          "было 203 — "
          "+warn_file_unread; 2.31b, WT24: было 199 — +exp_chat_files_line, "
          "+exp_file_missing, +exp_file_too_large, "
          "+fmt_chat_files_copied; 2.30b, bug38: +lang_file_duplicate, "
          "WT31: +4 примечания развёртывания, WT26: +row_copy_files, "
          "WT28: +3 надписи «Прервать экспорт»; 2.31b, bug50: +4 те же "
          "примечания развёртывания для AutoClaw) = "
          "окно + экспорт + оформление + «_version»",
          set(i18n.required_file_keys("1"))
          == keys | lkeys | {"_version"}
          and len(i18n.required_file_keys("1")) == 215,
          f"окно {len(keys)}, экспорт {len(lkeys)}, всего "
          f"{len(i18n.required_file_keys('1'))}")
    check("словари непустые", len(keys) >= 40, f"ключей: {len(keys)}")
    check("ключи окна версии 3 — по пункту 5.1 (4 ключа, тексты "
          "утверждены владельцем 04.12.2026)",
          all(i18n.BUILTIN[num].get(k) == v[num]
              for k, v in NEW_WINDOW.items() for num in ("1", "2", "3")),
          "; ".join(f"{k}/{num}: {i18n.BUILTIN[num].get(k)!r}"
                    for k, v in NEW_WINDOW.items() for num in ("1", "2", "3")
                    if i18n.BUILTIN[num].get(k) != v[num])[:200])
    check("ключи окна версии 3 — 2.30b (WT26): row_copy_files, тексты "
          "утверждены владельцем (задание шага 4; 1=ru, 2=en, 3=zh)",
          all(i18n.BUILTIN[num].get(k) == v[num]
              for k, v in NEW_WINDOW_230B.items() for num in ("1", "2", "3")),
          "; ".join(f"{k}/{num}: {i18n.BUILTIN[num].get(k)!r}"
                    for k, v in NEW_WINDOW_230B.items() for num in ("1", "2", "3")
                    if i18n.BUILTIN[num].get(k) != v[num])[:200])
    check("ключи окна версии 3 — 2.30b (WT28): надпись «Прервать экспорт», "
          "статус остановки, предупреждение «поток не остановлен» — тексты "
          "утверждены владельцем 09.12.2026 (1=ru, 2=en, 3=zh)",
          all(i18n.BUILTIN[num].get(k) == v[num]
              for k, v in NEW_WINDOW_230B_WT28.items()
              for num in ("1", "2", "3")),
          "; ".join(f"{k}/{num}: {i18n.BUILTIN[num].get(k)!r}"
                    for k, v in NEW_WINDOW_230B_WT28.items()
                    for num in ("1", "2", "3")
                    if i18n.BUILTIN[num].get(k) != v[num])[:200])
    check("2.30b (WT28): статус остановки — подстановка готово/всего/ошибок",
          i18n.tr_for("1", "status_batch_stopped", ok=2, total=5, err=1)
          == "Экспорт прерван: готово 2 файл(ов) из 5, ошибок: 1"
          and i18n.tr_for("2", "status_batch_stopped", ok=2, total=5, err=1)
          == "Export stopped: 2 file(s) of 5, 1 failed"
          and i18n.tr_for("3", "status_batch_stopped", ok=2, total=5, err=1)
          == "导出已中止：共 5 个文件，已完成 2 个，1 个错误",
          i18n.tr_for("1", "status_batch_stopped", ok=2, total=5, err=1))
    check("ключи экспорта версии 3 — по пункту 5.1 (7 ключей)",
          all(labels.BUILTIN[num].get(k) == v[num]
              for k, v in NEW_EXPORT.items() for num in ("1", "2", "3")),
          "; ".join(f"{k}/{num}: {labels.BUILTIN[num].get(k)!r}"
                    for k, v in NEW_EXPORT.items() for num in ("1", "2", "3")
                    if labels.BUILTIN[num].get(k) != v[num])[:200])
    fmt_keys = {k for k in lkeys if k.startswith("fmt_")}
    check("оформление fmt_* в запасе (32 ключа; доправка 2.38rc: было 29 — "
          "+fmt_model_ctx, fmt_model_out, fmt_model_limits; 2.31b, WT24: было 28 — "
          "+fmt_chat_files_copied)",
          len(fmt_keys) == 32 and set(labels.FMT) == fmt_keys,
          f"{len(fmt_keys)}: {sorted(fmt_keys)[:5]}…")

    # --- 7.6б-2 (2.28b, проверка 7.3): оформление запаса — как вшито в
    # код 2.27b (значения сняты с ветвлений langfmt 2.27b дословно) ---
    fmt_expected = {
        "fmt_thousands": {"1": " ", "2": ",", "3": " "},
        "fmt_decimal": {"1": ",", "2": ".", "3": "."},
        "fmt_unit_k": {"1": "К", "2": "K", "3": "K"},
        "fmt_unit_m": {"1": "М", "2": "M", "3": "M"},
        "fmt_colon": {"1": ": ", "2": ": ", "3": "："},
        "fmt_duration_s": {"1": "{n} сек", "2": "{n} sec", "3": "{n}秒"},
        "fmt_duration_m": {"1": "{n} мин", "2": "{n} min", "3": "{n}分"},
        "fmt_duration_h": {"1": "{n} час", "2": "{n} hour", "3": "{n}小时"},
        "fmt_duration_sep": {"1": " ", "2": " ", "3": ""},
        "fmt_messages": {"1": "{req}, {ans}", "2": "{req}, {ans}",
                         "3": "{req} 个请求，{ans} 个回答"},
        "fmt_files_attached": {"1": "вложено {n}", "2": "{n} attached",
                               "3": "附件 {n}"},
        "fmt_files_ready": {"1": "готово к скачиванию {n}",
                            "2": "{n} ready to download", "3": "可下载 {n}"},
        "fmt_files_other": {"1": "прочих созданных {n}",
                            "2": "{n} other files", "3": "其他文件 {n}"},
        # 2.31b (WT24): итог копирования файлов чата (решение владельца:
        # «Файлы чата: скопировано N, недоступно M»)
        "fmt_chat_files_copied": {"1": "скопировано {n}, недоступно {m}",
                                  "2": "copied {n}, unavailable {m}",
                                  "3": "已复制 {n}，不可用 {m}"},
        "fmt_ctx_of_window": {"1": "{n} из {w} ({p})",
                              "2": "{n} of {w} ({p})",
                              "3": "{n} / {w}（{p}）"},
        "fmt_ctx_zc_plain": {"1": "{v}", "2": "{v}", "3": "{n} token"},
        "fmt_ctx_zc_window": {"1": "{v} ({p}%/{w})", "2": "{v} ({p}%/{w})",
                              "3": "{n} token（{p}%/{w}）"},
        "fmt_plural_rule": {"1": "one_few_many", "2": "one_other",
                            "3": "none"},
        "fmt_token_one": {"1": "токен", "2": "token", "3": "token"},
        "fmt_token_few": {"1": "токена", "2": "tokens", "3": ""},
        "fmt_token_many": {"1": "токенов", "2": "tokens", "3": ""},
        "fmt_requests_one": {"1": "запрос", "2": "request", "3": ""},
        "fmt_requests_few": {"1": "запроса", "2": "requests", "3": ""},
        "fmt_requests_many": {"1": "запросов", "2": "requests", "3": ""},
        "fmt_answers_one": {"1": "ответ", "2": "answer", "3": ""},
        "fmt_answers_few": {"1": "ответа", "2": "answers", "3": ""},
        "fmt_answers_many": {"1": "ответов", "2": "answers", "3": ""},
        "fmt_subagent": {"1": "Субагент", "2": "Subagent", "3": "子代理"},
        "fmt_html_lang": {"1": "ru", "2": "en", "3": "zh"},
        # доправка 2.38rc: подпись пределов модели у имени (три языка)
        "fmt_model_ctx": {"1": "контекст {w}", "2": "context {w}",
                          "3": "上下文 {w}"},
        "fmt_model_out": {"1": "лимит вывода {w}", "2": "output limit {w}",
                          "3": "输出上限 {w}"},
        "fmt_model_limits": {"1": "({a}, {b})", "2": "({a}, {b})",
                             "3": "（{a}，{b}）"},
    }
    fmt_actual = {key: {num: labels.BUILTIN[num][key] for num in ("1", "2", "3")}
                  for key in fmt_expected}
    check("оформление запаса = вшитому в код 2.27b (28 ключей) + три "
          "ключа подписи пределов модели (доправка 2.38rc) — 31 ключ",
          fmt_actual == fmt_expected,
          f"разница: {[k for k in fmt_expected if fmt_actual.get(k) != fmt_expected[k]][:3]}")

    # --- 7.6б (WT20): тексты запаса дословно прежние — таблицы 2.26b
    # из git (2.28b: ключи fmt_* сверяет проверка выше, здесь — надписи)
    old_i18n = _old_texts("frontend/i18n.py", ("STRINGS",))
    old_labels = _old_texts("backend/labels.py", ("COMMON", "OWN"))
    num_of = {"ru": "1", "en": "2", "zh": "3"}
    # 2.29b (bug36): в утверждённом тексте об ошибке файла — поле {num};
    # 2.32b (Р6.1.25., ответ владельца «все да» 12.12.2026): текст называет
    # файл и причину — поля {file} и {reason} (поле {num} больше не нужно:
    # имя файла содержит номер)
    LFE_R6125 = {
        "1": "Языковой файл {file} повреждён: {reason} — "
             "используются встроенные языки",
        "2": "Language file {file} is damaged: {reason} — built-in "
             "languages are used",
        "3": "语言文件 {file} 已损坏：{reason}——使用内置语言",
    }
    # 2.32b (Р6.1.25.): «файл новее программы» (без слова «битый») и
    # тексты причин — на трёх языках; {name} в причине «значение не
    # строка» — имя ключа
    NEW_FILE_MSGS_R6125 = {
        "lang_file_newer": {
            "1": "Языковой файл {file} новее программы — он не применяется",
            "2": "Language file {file} is newer than the program — "
                 "it is not used",
            "3": "语言文件 {file} 比程序新——不使用它",
        },
        "lang_file_r_read": {
            "1": "файл не прочитан", "2": "file cannot be read",
            "3": "文件无法读取"},
        "lang_file_r_json": {
            "1": "файл не JSON", "2": "file is not JSON",
            "3": "文件不是 JSON"},
        "lang_file_r_no_version": {
            "1": "нет версии", "2": "no version", "3": "没有版本号"},
        "lang_file_r_version": {
            "1": "версия не 3", "2": "version is not 3", "3": "版本不是 3"},
        "lang_file_r_value": {
            "1": "значение «{name}» не строка",
            "2": "value of \"{name}\" is not a string",
            "3": "“{name}”的值不是字符串"},
    }
    # 2.30b (bug38): в утверждённом тексте о двух файлах под одним номером
    # — поля {num}, {used}, {skipped}; менять ни на букву нельзя
    LFD_230B = {
        "1": "Языковых файлов с номером {num} два: читается {used}, "
             "{skipped} не читается",
        "2": "Two language files have number {num}: {used} is read, "
             "{skipped} is skipped",
        "3": "编号 {num} 有两个语言文件：读取 {used}，不读取 {skipped}",
    }
    # доделка 2.38rc (18.12.2026): чекбокс «Записать в один файл» — с большой
    # буквы (ru, en); новый ключ статуса пака status_batch_pack
    DODELKA_238RC = {
        "chk_single": {"1": "Записать в один файл",
                       "2": "Write to one file",
                       "3": "导出为一个文件"},
        "status_batch_pack": {
            "1": "Экспорт: {done} из {total} ({pdone} из {ptotal})…",
            "2": "Exporting: {done} of {total} ({pdone} of {ptotal})…",
            "3": "导出：{done}/{total}（{pdone}/{ptotal}）…"},
    }
    check("тексты окна 2.26b дословно + новые 2.29b по пункту 5.1 + "
           "доделка 2.38rc (надпись чекбокса, статус пака) + "
          "lang_file_duplicate 2.30b (bug38) + row_copy_files 2.30b (WT26) "
          "+ три надписи «Прервать экспорт» 2.30b (WT28) + сообщение о "
          "файле с именем и причиной 2.32b (Р6.1.25.) "
          "(1=ru, 2=en, 3=zh)",
          all(i18n.BUILTIN[num] == {**old_i18n["STRINGS"][name],
                                    "lang_name": name,
                                    "lang_file_error": LFE_R6125[num],
                                    "lang_file_duplicate": LFD_230B[num],
                                    **{k: v[num] for k, v in
                                       NEW_WINDOW.items()},
                                    **{k: v[num] for k, v in
                                       NEW_WINDOW_230B.items()},
                                    **{k: v[num] for k, v in
                                       NEW_WINDOW_230B_WT28.items()},
                                    **{k: v[num] for k, v in
                                       NEW_FILE_MSGS_R6125.items()},
                                    **{k: v[num] for k, v in
                                       DODELKA_238RC.items()},
                                    # 2.33b (bug66): warn_file_unread из
                                    # реестров удалена — в окне её нет
                                    }
              for name, num in num_of.items()), "")
    prefix = {"autoclaw": "exp_ac_", "zcode": "exp_zc_"}
    expected_labels = {"1": {}, "2": {}, "3": {}}
    for engine, own in old_labels["OWN"].items():
        for key, texts in own.items():
            fkey = key if key.startswith("warn_") else prefix[engine] + key
            for name, value in texts.items():
                expected_labels[num_of[name]][fkey] = value
    for key, texts in old_labels["COMMON"].items():
        fkey = key if key.startswith("warn_") else "exp_" + key
        for name, value in texts.items():
            expected_labels[num_of[name]][fkey] = value
    # 2.28b (решение владельца 03.12): слово после числа токенов в
    # китайском — «token» во всех строках; в 2.26b было «tokens»
    expected_labels["3"]["exp_zc_ctx_boundary_tokens"] = " (最多 {n} token)"
    # 2.29b: новые ключи экспорта — по пункту 5.1
    for _k, _v in NEW_EXPORT.items():
        for _num in ("1", "2", "3"):
            expected_labels[_num][_k] = _v[_num]
    # 2.30b (WT31): примечания развёртывания свёрнутого промпта
    for _k, _v in NEW_EXPORT_230B.items():
        for _num in ("1", "2", "3"):
            expected_labels[_num][_k] = _v[_num]
    # 2.31b (bug50): те же примечания для AutoClaw (exp_ac_)
    for _k, _v in NEW_EXPORT_231B.items():
        for _num in ("1", "2", "3"):
            expected_labels[_num][_k] = _v[_num]
    # 2.31b (WT24): копирование файлов чата — шапка и пометки
    for _k, _v in NEW_EXPORT_231B_WT24.items():
        for _num in ("1", "2", "3"):
            expected_labels[_num][_k] = _v[_num]
    got_labels = {num: {k: v for k, v in labels.BUILTIN[num].items()
                        if not k.startswith("fmt_")}
                  for num in ("1", "2", "3")}
    label_diff = {num: {k: [got_labels[num].get(k),
                            expected_labels[num].get(k)]
                        for k in sorted(set(got_labels[num])
                                        | set(expected_labels[num]))
                        if got_labels[num].get(k)
                        != expected_labels[num].get(k)}
                  for num in ("1", "2", "3")}
    # 2.33b (bug66): warn_file_unread и «скопировано ранее» удалены —
    # надписей больше нет
    # 2.33b (пункт Е): новый ключ созданных файлов ZCode
    # 2.34b: второе число строки «Файлы» ZCode
    for num in ("1", "2", "3"):
        expected_labels[num]["exp_zc_created_txt"] = \
            labels.BUILTIN[num]["exp_zc_created_txt"]
        expected_labels[num]["exp_zc_files_created"] = \
            labels.BUILTIN[num]["exp_zc_files_created"]
    check("тексты экспорта 2.26b дословно + новые 2.29b, 2.30b, 2.31b "
          "и 2.32b (ключи файла, без fmt_*; отклонение 2.28b — «token» "
          "в границе уплотнения)",
          got_labels == expected_labels,
          json.dumps(label_diff, ensure_ascii=False)[:400])

    # WT19: песочница с заводскими файлами — переключение слотов живое
    # (без файлов запасное правило всегда даёт слот 1)
    i18n_dir = tmp_base / "i18n"
    shutil.rmtree(i18n_dir, ignore_errors=True)
    i18n_dir.mkdir(parents=True, exist_ok=True)
    os.environ["EXPORTCHAT_CONFIG_DIR"] = str(i18n_dir)
    for slot in i18n.LANG_SLOTS:
        i18n.write_factory(slot, i18n_dir / f"lang.{slot}")

    i18n.set_lang("1")
    check("tr 1 (встроенный русский)",
          i18n.tr("refresh") == "Обновить SQL базу")
    i18n.set_lang("2")
    check("tr 2 (встроенный английский)",
          i18n.tr("refresh") == "Update SQL database")
    i18n.set_lang("3")
    check("tr 3 (встроенный китайский)",
          i18n.tr("refresh") == "更新SQL数据库")

    i18n.set_lang("2")
    check("title_explain en", i18n.tr("title_explain") == "AutoClaw and ZCode chat export")
    check("подстановка batch", i18n.tr("status_batch", done=2, total=5) == "Exporting: 2 of 5…")
    i18n.set_lang("1")
    check("row_bom одинаков", i18n.tr("row_bom") == "UTF-8 Byte Order Mark")
    check("dbp-сообщения есть на трёх языках (паритет — см. выше)",
          "db_profiles.cfg" in i18n.tr("dbp_missing")
          and "db_profiles.cfg.err" in i18n.tr("dbp_corrupt"))
    check("lang_file_error — тексты 2.32b (Р6.1.25., «все да» 12.12.2026: "
          "файл и причина; WT19 — прежде было поле num)",
          all(i18n.BUILTIN[num]["lang_file_error"] == LFE_R6125[num]
              and set(re.findall(r"\{(\w+)\}", LFE_R6125[num]))
              == {"file", "reason"}
              for num in ("1", "2", "3")),
          "; ".join(f"{num}: {i18n.BUILTIN[num]['lang_file_error']!r}"
                    for num in ("1", "2", "3")))
    check("lang_file_newer и причины lang_file_r_* — тексты 2.32b "
          "(Р6.1.25., п. «г»; поля: newer и причина — {file}, "
          "«значение не строка» — {name})",
          all(i18n.BUILTIN[num]["lang_file_newer"]
              == NEW_FILE_MSGS_R6125["lang_file_newer"][num]
              and set(re.findall(
                  r"\{(\w+)\}",
                  NEW_FILE_MSGS_R6125["lang_file_newer"][num])) == {"file"}
              and i18n.BUILTIN[num]["lang_file_r_value"]
              == NEW_FILE_MSGS_R6125["lang_file_r_value"][num]
              and set(re.findall(
                  r"\{(\w+)\}",
                  NEW_FILE_MSGS_R6125["lang_file_r_value"][num])) == {"name"}
              and all(
                  i18n.BUILTIN[num][k2] == v3[num]
                  and "{" not in v3[num]
                  for k2, v3 in NEW_FILE_MSGS_R6125.items()
                  if k2 not in ("lang_file_newer", "lang_file_r_value"))
              for num in ("1", "2", "3")),
          "; ".join(f"{num}: {i18n.BUILTIN[num]['lang_file_newer']!r}"
                    for num in ("1", "2", "3")))
    check("lang_file_duplicate — утверждённые тексты владельца (2.30b, "
          "bug38; поля num, used, skipped)",
          all(i18n.BUILTIN[num]["lang_file_duplicate"] == LFD_230B[num]
              and set(re.findall(r"\{(\w+)\}", LFD_230B[num]))
              == {"num", "used", "skipped"}
              for num in ("1", "2", "3")),
          "; ".join(f"{num}: {i18n.BUILTIN[num]['lang_file_duplicate']!r}"
                    for num in ("1", "2", "3")))
    i18n.set_lang("несуществующий")
    check("неизвестный номер → встроенный русский, номер 1",
          i18n.tr("refresh") == "Обновить SQL базу"
          and i18n.current_lang() == "1")
    i18n.set_lang("1")

    # --- WT20: заводской текст — новый формат с разделами --------------
    print("i18n: файлы lang.1–lang.3")
    _sections = ("// --- окно ---", "// --- файлы экспорта, общее ---",
                 "// --- файлы экспорта AutoClaw ---",
                 "// --- файлы экспорта ZCode ---")
    for num in i18n.LANG_SLOTS:
        text = i18n.factory_text(num)
        (i18n_dir / f"lang.{num}").write_text(text, encoding="utf-8-sig")
        state, name, data = i18n.read_slot(num)
        check(f"заводской lang.{num} — новый формат, разделы, имя "
              f"{i18n.SLOT_SHORT[num]}, все ключи запаса",
              state == "новый" and name == i18n.SLOT_SHORT[num]
              and data is not None
              and data == {**{k: v for k, v in i18n.BUILTIN[num].items()
                              if k != "lang_name"},
                           "lang_name": i18n.SLOT_SHORT[num],
                           **labels.BUILTIN[num]}
              and all(section in text for section in _sections),
              f"{state}/{name}")

    # --- WT19: чтение трёх видов — заводские, без третьего, битый первый
    for slot in i18n.LANG_SLOTS:
        i18n.write_factory(slot, i18n_dir / f"lang.{slot}")
    err = i18n.refresh("2")
    check("заводские файлы: три имени, текущий 2, без ошибки",
          err is False and i18n.current_lang() == "2"
          and i18n.lang_names() == ("ru", "en", "zh")
          and i18n.current_name() == "en"
          and i18n.tr("refresh") == "Update SQL database")
    (i18n_dir / "lang.3").unlink()
    err = i18n.refresh("3")
    check("без третьего (2.35rc, bug76): сохранённый номер 3 без файла — "
          "не ошибка, берётся первый целый файл (1), в поле два имени",
          err is False and i18n.current_lang() == "1"
          and i18n.lang_names() == ("ru", "en")
          and i18n.tr("refresh") == "Обновить SQL базу",
          f"{err}/{i18n.current_lang()}/{i18n.lang_names()}")
    (i18n_dir / "lang.1").write_text("не формат и не json", encoding="utf-8")
    err = i18n.refresh("2")
    check("7.5/bug25: битый первый — ошибка, в поле только целый файл "
          "(en), номер из настроек «2» — интерфейс английский",
          err is True and i18n.current_lang() == "2"
          and i18n.lang_names() == ("en",)
          and i18n.current_name() == "en"
          and i18n.num_of_name("en") == "2"
          and i18n.tr("refresh") == "Update SQL database",
          f"{err}/{i18n.lang_names()}")
    err = i18n.refresh("мусор")
    check("7.5/2.29b: битый первый, мусорный номер в настройках — "
          "первый целый файл (английский); «zh» в поле нет",
          err is True and i18n.current_lang() == "2"
          and i18n.current_name() == "en"
          and i18n.num_of_name("zh") == "1"
          and i18n.tr("refresh") == "Update SQL database",
          i18n.current_lang())
    # ручной выбор «ru» — встроенный русский номера 1 (файл 1 бит)
    i18n.set_lang("1")
    check("7.5/2.29b: выбор «ru» при битом файле 1 — встроенный русский",
          i18n.current_lang() == "1"
          and i18n.tr("refresh") == "Обновить SQL базу",
          i18n.tr("refresh"))

    # --- 7.1 (WT20): новый формат читается ------------------------------
    import autoclaw_export as ae
    import zcode_export as ze

    def new_doc(num: str, name: str) -> dict:
        """Полный новый файл: 210 ключей версии 3 (2.32b, Р6.1.25.:
        +6 ключей сообщений о языковом файле — lang_file_newer и пять
        причин lang_file_r_*; 2.30b: было 187 —
        bug38 добавил lang_file_duplicate, WT31 — четыре примечания
        развёртывания, WT26 — row_copy_files, WT28 — три надписи кнопки
        «Прервать экспорт»; «_version», «lang_name» и
        все тексты встроенного запаса номера под ключами файла — надписи
        и оформление)."""
        doc = {"_version": i18n.FILE_FORMAT, "lang_name": name}
        doc.update({k: v for k, v in i18n.BUILTIN[num].items()
                    if k != "lang_name"})
        doc.update(labels.BUILTIN[num])
        return doc

    (i18n_dir / "lang.2").write_text(i18n.factory_text("2"),
                                     encoding="utf-8-sig")
    state, name, data = i18n.read_slot("2")
    check("7.1: factory_text в lang.2 — состояние «новый», имя en, все 215 "
          "ключа (доправка 2.38rc: было 211 — +3 ключа fmt_model_*; "
          "2.34b: было 210 — +exp_zc_files_created; 2.33b, bug66: "
          "было 211 — −exp_chat_files_earlier, "
          "−warn_file_unread; 2.33b, пункт Е: было 209 — +created_txt; "
          "2.32b, Р6.1.25.: было 205 — +6 ключей сообщений о "
          "языковом файле; 2.32b, Р6.1.18.: +warn_file_unread; 2.30b: было 195; 2.31b, bug50: +4 те же примечания "
          "развёртывания для AutoClaw; 2.31b, WT24: +4 — строка «Файлы "
          "чата», две пометки, итог копирования; словарь — без "
          "«_version»: 214 строк)",
          state == "новый" and name == "en" and data is not None
          and len(data) == 214
          and set(data) == i18n.required_file_keys("2") - {"_version"},
          f"{state}/{name}/{len(data or {})}")
    (i18n_dir / "lang.2").write_text(
        json.dumps(new_doc("2", "fr"), ensure_ascii=False),
        encoding="utf-8-sig")
    state, name, _data = i18n.read_slot("2")
    check("7.1: «lang_name» fr — имя fr", state == "новый" and name == "fr",
          f"{state}/{name}")
    for slot in i18n.LANG_SLOTS:
        i18n.write_factory(slot, i18n_dir / f"lang.{slot}")
    (i18n_dir / "lang.2").write_text(
        "// французский поставит пользователь; здесь — английские тексты\n"
        + json.dumps(new_doc("2", "fr"), ensure_ascii=False, indent=1)
        + "\n", encoding="utf-8-sig")
    err = i18n.refresh("2")
    check("7.1: в поле «fr», экспорт номера 2 — английские надписи",
          err is False and i18n.current_name() == "fr"
          and i18n.lang_names() == ("ru", "fr", "zh")
          and ze.t("session", lang="2") == "Session"
          and ae.t("all_chats", lang="2") == "All AutoClaw chats",
          f"{i18n.lang_names()}/{ze.t('session', lang='2')}")

    # --- 7.2 (WT20; 2.28b: пустая строка — норма в любом ключе,
    # решение владельца 30.11.2026): новый файл битый, если… ------------
    # 2.30b (языковые файлы): «нет ключа — битый» больше нет — файл без
    # части текстовых ключей (надписей И оформления) целый, недостающие
    # надписи берёт встроенный английский (номер 2), каким бы ни был
    # номер файла (решение владельца 09.12.2026; правило постоянное,
    # и для релиза тоже); битое — только нечитаемое
    def broken_new(mutate) -> tuple:
        doc = new_doc("2", "en")
        mutate(doc)
        (i18n_dir / "lang.2").write_text(json.dumps(doc, ensure_ascii=False),
                                         encoding="utf-8-sig")
        return i18n.read_slot("2")

    check("7.2 (2.30b): нет одного ключа (надпись) — файл цел (было: "
          "битый), недостающая надпись — встроенный английский",
          broken_new(lambda d: d.pop("exp_session"))[0] == "новый")
    check("7.2 (2.30b): нет нового ключа версии 3 — файл цел (было: "
          "битый)",
          broken_new(lambda d: d.pop("exp_zc_fork_of", None))[0] == "новый")
    check("7.2 (2.30b): нет ключа оформления — файл цел (было: битый)",
          broken_new(lambda d: d.pop("fmt_token_one"))[0] == "новый")
    check("7.2 (2.30b): нет ключа окна — файл цел (было: битый)",
          broken_new(lambda d: d.pop("refresh"))[0] == "новый")
    check("7.2: значение — число — битый",
          broken_new(lambda d: d.update(col_tokens=5))[0] == "битый")
    check("7.2: значение оформления — число — битый",
          broken_new(lambda d: d.update(fmt_thousands=5))[0] == "битый")
    check("7.2: пустая строка в надписи — новый (решение г)",
          broken_new(lambda d: d.update(refresh=""))[0] == "новый")
    check("7.2: пустая строка в оформлении — новый (решение г)",
          broken_new(lambda d: d.update(fmt_token_one=""))[0] == "новый")
    check("7.2: «_version» 4 — «новее» (2.32b, Р6.1.25., п. «г»: было "
          "«битый» — файл от более новой программы, не поломка)",
          broken_new(lambda d: d.update(_version=4))[0] == "новее")
    # 2.32b (bug59, п. 3 владельца): нет «lang_name» — НЕ ошибка, имя —
    # номер файла (прежде: битый, «служебный ключ»)
    _st, _nm, _ = broken_new(lambda d: d.pop("lang_name"))
    check("2.32b (bug59): нет «lang_name» — целый, имя — номер файла «2»",
          _st == "новый" and _nm == "2", f"{_st}/{_nm}")
    _st, _nm, _ = broken_new(lambda d: d.update(lang_name="  "))
    check("2.32b (bug59): «lang_name» из пробелов — целый, имя — номер "
          "файла «2»", _st == "новый" and _nm == "2", f"{_st}/{_nm}")
    check("7.1 (2.29b): «_version» 2 — «старый»",
          broken_new(lambda d: d.update(_version=2))[0]
          == "битый")          # 2.32b (bug59): был «старый»

    # --- 7.2 / 7.1 (2.32b, bug59 — владелец 11.12.2026: языковые файлы
    # «с нуля»): файлы версий 1 и 2 (форматы 2.27b/2.28b) — БИТЫЕ.
    # Прежние проверки «читается как старый» (2.28b: версия 1 без fmt_*;
    # 2.29b: версия 2 с fmt_* из файла) заменены: владелец отменил
    # старые форматы — план Р6.2.30., п. 2 «если номер версии не равен 3
    # - тоже ошибка, файл битый» --
    for label, old_doc in (
            ("версия 1", {"_version": 1, "lang_name": "en",
                          "refresh": "Update SQL database",
                          "fmt_token_one": "Хочу-своё"}),
            ("версия 2", {"_version": 2, "lang_name": "en",
                          "refresh": "Тест-обновить",
                          "fmt_unit_k": "тыс"})):
        (i18n_dir / "lang.2").write_text(
            json.dumps(old_doc, ensure_ascii=False), encoding="utf-8-sig")
        state, name, data = i18n.read_slot("2")
        check(f"2.32b (bug59): файл {label} — «битый» (имени и словаря нет)",
              state == "битый" and name == "" and data is None,
              f"{state}/{name}/{data}")
        err = i18n.refresh("2")
        check(f"2.32b (bug59): файл {label} — старт на первом целом файле (1), "
              "сообщение о битом файле 2 (2.32b, Р6.1.25.: "
              "с именем файла и причиной)",
              err is True and i18n.current_lang() == "1"
              and i18n.current_name() == "ru"
              and i18n.tr("refresh") == "Обновить SQL базу"
              and i18n.broken_slots() == ("2",)
              and i18n.file_notes()
              == [i18n.BUILTIN["1"]["lang_file_error"].format(
                  num="2", file="lang.2",
                  reason=i18n.BUILTIN["1"]["lang_file_r_version"])],
              f"{i18n.current_lang()}/{i18n.current_name()}/"
              f"{i18n.tr('refresh')!r}/{i18n.file_notes()}")
    for slot in i18n.LANG_SLOTS:
        i18n.write_factory(slot, i18n_dir / f"lang.{slot}")

    # --- 7.3 (2.32b, bug59): прежние форматы сборок 2.25b–2.26b (две
    # служебные строки) и JSON без «_version» — БИТЫЕ. Прежние проверки
    # «читаются как есть» заменены (владелец: «начнём с нуля, без всяких
    # старых версий языковых файлов»; п. 1 его списка: «если номер
    # версии отсутствует - это ошибка, файл битый») ---------------------
    old_two = ("1" + chr(10) + "en" + chr(10)
               + json.dumps(
                   {k: v for k, v in i18n.BUILTIN["2"].items()
                    if k != "lang_name"},
                   ensure_ascii=False) + chr(10))
    (i18n_dir / "lang.2").write_text(old_two, encoding="utf-8-sig")
    state, name, data = i18n.read_slot("2")
    check("2.32b (bug59): две служебные строки — «битый»",
          state == "битый" and name == "" and data is None, f"{state}/{name}")
    err = i18n.refresh("1")
    check("2.32b (bug59): файл 2 битый — слоты независимы, файл 1 целый, "
          "надписи номера 2 — встроенные английские",
          err is True and i18n.broken_slots() == ("2",)
          and i18n.current_lang() == "1" and i18n.current_name() == "ru"
          and ze.t("session", lang="2") == "Session"
          and ze.t("exp_zc_all_chats", lang="2") == "All ZCode chats",
          f"{i18n.broken_slots()}/{i18n.current_lang()}")
    (i18n_dir / "lang.1").write_text(
        json.dumps({"refresh": "Тест-обновить"}, ensure_ascii=False),
        encoding="utf-8-sig")
    state, name, data = i18n.read_slot("1")
    check("2.32b (bug59): JSON без «_version» — «битый» (имя и словаря "
          "нет)",
          state == "битый" and name == "" and data is None, f"{state}/{name}")
    for slot in i18n.LANG_SLOTS:
        i18n.write_factory(slot, i18n_dir / f"lang.{slot}")

    # --- 2.32b (Р6.1.25., ответ владельца «все да» 12.12.2026): четыре
    # дополнения к правилу языкового файла -----------------------------
    print("i18n: Р6.1.25 — адрес в значении, дубль номера, файл и "
          "причина, файл новее программы")

    # (в) сообщение называет файл и причину — по пробе на каждую причину
    def notes_of(content: bytes) -> list[str]:
        (i18n_dir / "lang.2").write_bytes(content)
        i18n.refresh("2")
        return i18n.file_notes()

    lfe2 = i18n.BUILTIN["1"]["lang_file_error"]
    check("Р6.1.25 (в): не JSON — в сообщении файл lang.2 и причина",
          notes_of("{ это не json".encode("utf-8"))
          == [lfe2.format(num="2", file="lang.2",
                          reason=i18n.BUILTIN["1"]["lang_file_r_json"])],
          str(i18n.file_notes()))
    check("Р6.1.25 (в): не текст UTF-8 — файл не прочитан",
          notes_of(b"\xff\xfe\x00\xd8")
          == [lfe2.format(num="2", file="lang.2",
                          reason=i18n.BUILTIN["1"]["lang_file_r_read"])],
          str(i18n.file_notes()))
    check("Р6.1.25 (в): нет «_version» — нет версии",
          notes_of(json.dumps({"lang_name": "en"}).encode("utf-8"))
          == [lfe2.format(
              num="2", file="lang.2",
              reason=i18n.BUILTIN["1"]["lang_file_r_no_version"])],
          str(i18n.file_notes()))
    check("Р6.1.25 (в): «_version» 2 — версия не 3",
          notes_of(json.dumps({"_version": 2, "lang_name": "en"})
                   .encode("utf-8"))
          == [lfe2.format(num="2", file="lang.2",
                          reason=i18n.BUILTIN["1"]["lang_file_r_version"])],
          str(i18n.file_notes()))
    check("Р6.1.25 (в): значение не строка — в причине назван ключ",
          notes_of(json.dumps({"_version": 3, "custom_key": 5})
                   .encode("utf-8"))
          == [lfe2.format(num="2", file="lang.2",
                          reason=i18n.BUILTIN["1"]["lang_file_r_value"]
                          .format(name="custom_key"))],
          str(i18n.file_notes()))

    # (г) «_version» больше 3 — файл новее программы, не «битый»
    (i18n_dir / "lang.2").write_text(
        json.dumps({"_version": 4, "lang_name": "fr"}, ensure_ascii=False),
        encoding="utf-8-sig")
    state, name, data = i18n.read_slot("2")
    err = i18n.refresh("2")
    check("Р6.1.25 (г): «_version» 4 — состояние «новее», имени и "
          "словаря нет",
          state == "новее" and name == "" and data is None,
          f"{state}/{name}/{data}")
    check("Р6.1.25 (г): сообщение «файл новее программы» — без слова "
          "«битый», файл не применяется",
          err is True and i18n.broken_slots() == ()
          and i18n.newer_slots() == (("2", "lang.2"),)
          and i18n.current_name() == "ru"
          and i18n.file_notes()
          == [i18n.BUILTIN["1"]["lang_file_newer"].format(num="2",
                                                          file="lang.2")]
          and not any(w in i18n.file_notes()[0]
                      for w in ("битый", "damaged", "损坏")),
          f"{err}/{i18n.newer_slots()}/{i18n.file_notes()}")

    # (а) «//» внутри строки-значения не режет значение (адрес целиком),
    # настоящий комментарий снимается: снятие общее с конфигами —
    # config.strip_json_comments уже понимает кавычки (проверено и
    # конфигами — те проверки зелёные)
    (i18n_dir / "lang.2").write_text(
        "// --- комментарий-строка ---\n"
        + json.dumps({"_version": 3, "lang_name": "fr",
                      "home": "https://example.com/x"},
                     ensure_ascii=False)
        + " // комментарий после значения\n", encoding="utf-8-sig")
    state, name, data = i18n.read_slot("2")
    check("Р6.1.25 (а): «https://…» в значении читается целиком, "
          "строка-комментарий и комментарий после значения сняты",
          state == "новый" and name == "fr" and data is not None
          and data.get("home") == "https://example.com/x",
          f"{state}/{name}/{data}")

    # (б) два файла под одним номером — читается первый по имени, о
    # втором сообщение с его именем (bug38, как прежде)
    (i18n_dir / "lang.2").unlink()
    (i18n_dir / "lang_aaa.2").write_text(i18n.factory_text("2"),
                                         encoding="utf-8-sig")
    (i18n_dir / "lang_zzz.2").write_text(
        i18n.factory_text("2").replace('"lang_name": "en"',
                                       '"lang_name": "fr"'),
        encoding="utf-8-sig")
    err = i18n.refresh("2")
    check("Р6.1.25 (б): два файла номера 2 — читается lang_aaa.2, о "
          "lang_zzz.2 сообщение с именем; файл не «битый»",
          err is False and i18n.current_name() == "en"
          and i18n.broken_slots() == () and i18n.newer_slots() == ()
          and i18n.duplicate_skips() == (("2", "lang_aaa.2", "lang_zzz.2"),)
          and i18n.file_notes() == [
              i18n.BUILTIN["2"]["lang_file_duplicate"].format(
                  num="2", used="lang_aaa.2", skipped="lang_zzz.2")],
          f"{err}/{i18n.duplicate_skips()}/{i18n.file_notes()}")

    # песочница для дальнейших проверок — только заводские файлы
    for nm in ("lang_aaa.2", "lang_zzz.2"):
        (i18n_dir / nm).unlink()
    for slot in i18n.LANG_SLOTS:
        i18n.write_factory(slot, i18n_dir / f"lang.{slot}")

    # --- 7.5 (WT20; 2.29b — слоты независимы): битый lang.2 при целых
    # lang.1/lang.3 — старт на первом целом файле (2.35rc, bug76), номер
    # не меняется без ручного выбора ------------------------------------
    (i18n_dir / "lang.2").write_text("{ это не json", encoding="utf-8")
    err = i18n.refresh("2")
    settings_lang = getattr(i18n, "settings_lang", None)
    check("7.5/2.29b: битый lang.2 — слоты независимы; 2.35rc (bug76): "
          "старт на первом целом файле (1), в поле ru и zh",
          err is True and i18n.current_lang() == "1"
          and i18n.tr("refresh") == "Обновить SQL базу"
          and i18n.lang_names() == ("ru", "zh"),
          f"{i18n.current_lang()}/{i18n.lang_names()}/"
          f"{i18n.tr('refresh')!r}")
    # ручной выбор «ru» — встроенный русский номера 1, в настройках «1»
    i18n.set_lang("1")
    check("7.5/2.29b: выбор «ru» при битом 2 — встроенный русский",
          i18n.current_lang() == "1"
          and i18n.tr("refresh") == "Обновить SQL базу"
          and settings_lang is not None and settings_lang() == "1",
          i18n.current_lang())
    for slot in i18n.LANG_SLOTS:
        i18n.write_factory(slot, i18n_dir / f"lang.{slot}")

    # --- WT19: перенос настроек v8 → v9 (ru/en/zh → 1/2/3) -------------
    v8cfg = {k: v for k, v in config.DEFAULTS.items() if k != "options"}
    v8cfg.update({"_version": 8, "lang": "en",
                  "options": config.DEFAULTS["options"]})
    (i18n_dir / "ExportChat.cfg").write_text(json.dumps(v8cfg),
                                             encoding="utf-8-sig")
    loaded = config.load()
    check("перенос настроек: v8 (lang=en) → v10 (lang=2; 2.30b, WT26: "
          "прежде → v9)",
          loaded["_version"] == config.DEFAULTS["_version"]
          and loaded["lang"] == "2",
          f"{loaded['_version']}/{loaded['lang']}")
    (i18n_dir / "ExportChat.cfg").unlink()

    # --- 7.4 (WT20; 2.28b — цели переименования lang_ru.1 и прочие,
    # по правилу имён «lang*.N»; 2.32b, bug59 — прежний файл под старым
    # именем переносится, только если он ЦЕЛЫЙ (формат 3): файл без
    # «_version» битый и остаётся под прежним именем) -------------------
    i18n.write_factory("1", i18n_dir / "lang.1")
    i18n.write_factory("2", i18n_dir / "lang.2")
    (i18n_dir / "lang.3").unlink(missing_ok=True)
    old_body = ("// старый файл с шапкой" + chr(10)
                + json.dumps({"_version": 3, "lang_name": "zh",
                              "refresh": "覆盖刷新"}, ensure_ascii=False)
                + chr(10))
    (i18n_dir / "lang_zh.cfg").write_bytes(old_body.encode("utf-8-sig"))
    err = i18n.refresh("1")
    new_path = i18n_dir / "lang_zh.3"
    check("7.4: lang_zh.cfg (формат 3) переименован в lang_zh.3 (имя "
          "сохранено, расширение — номер), байты равны (комментарий на "
          "месте)",
          err is False and new_path.is_file()
          and not (i18n_dir / "lang_zh.cfg").is_file()
          and new_path.read_bytes() == old_body.encode("utf-8-sig")
          and i18n.lang_names() == ("ru", "en", "zh"))
    err = i18n.refresh("3")
    check("7.4: переименованный файл перекрывает по ключу (р23)",
          err is False and i18n.tr("refresh") == "覆盖刷新")
    before = new_path.read_bytes()
    i18n.refresh("1")
    check("7.4: второй refresh ничего не меняет",
          new_path.read_bytes() == before)
    keep = ("// мой файл" + chr(10)
            + json.dumps({"_version": 3, "lang_name": "ru",
                          "search": "Мой поиск"}, ensure_ascii=False)
            + chr(10))
    (i18n_dir / "lang_ru.cfg").write_bytes(keep.encode("utf-8-sig"))
    i18n.refresh("1")
    check("7.4: lang.1 есть, но lang_ru.cfg (формат 3) переименовывается "
          "— цель свободна (lang_ru.1; блокирует только имя цели)",
          not (i18n_dir / "lang_ru.cfg").is_file()
          and (i18n_dir / "lang_ru.1").read_bytes()
          == keep.encode("utf-8-sig"))
    (i18n_dir / "lang_ru.cfg").write_bytes(keep.encode("utf-8-sig"))
    i18n.refresh("1")
    check("7.4: lang_ru.1 уже есть — прежний lang_ru.cfg не тронут",
          (i18n_dir / "lang_ru.cfg").read_bytes() == keep.encode("utf-8-sig"))
    # 2.32b (bug59): прежний файл БЕЗ версии — битый: не переносится и
    # при свободной цели (прежняя проверка «lang_zh.cfg без версии
    # переименован» заменена)
    (i18n_dir / "lang_ru.cfg").unlink()
    no_ver = ("// файл без версии" + chr(10)
              + json.dumps({"search": "Мой поиск"}, ensure_ascii=False)
              + chr(10)).encode("utf-8-sig")
    (i18n_dir / "lang_zh.cfg").unlink(missing_ok=True)
    (i18n_dir / "lang_zh.3").unlink(missing_ok=True)
    (i18n_dir / "lang_zh.cfg").write_bytes(no_ver)
    i18n.refresh("1")
    check("2.32b (bug59): lang_zh.cfg без «_version» не переносится — "
          "битый, остаётся под прежним именем, файла слота нет",
          (i18n_dir / "lang_zh.cfg").read_bytes() == no_ver
          and not (i18n_dir / "lang_zh.3").exists()
          and i18n.read_slot("3")[0] == "нет"
          and i18n.broken_slots() == (),
          f"{(i18n_dir / 'lang_zh.cfg').exists()}/"
          f"{(i18n_dir / 'lang_zh.3').exists()}")
    (i18n_dir / "lang_zh.cfg").unlink()
    i18n.write_factory("3", i18n_dir / "lang.3")

    # --- 7.7 (2.28b): имена «lang*.N» — поиск по правилу, алфавит при
    # двух файлах на один номер, поле «Язык» с номером файла ---
    for p in sorted(i18n_dir.glob("lang*")):
        p.unlink()
    i18n.write_factory("1", i18n_dir / "lang_russian.1")
    i18n.write_factory("2", i18n_dir / "lang_english.2")
    i18n.write_factory("3", i18n_dir / "lang old chinesse.3")
    err = i18n.refresh("2")
    check("7.7: lang_russian.1, lang_english.2, «lang old chinesse.3» — "
          "три целых слота 1, 2, 3",
          err is False and i18n.current_lang() == "2"
          and i18n.current_name() == "en"
          and i18n.lang_names() == ("ru", "en", "zh"),
          f"{i18n.current_lang()}/{i18n.lang_names()}")
    i18n.write_factory("2", i18n_dir / "lang_english.1")
    i18n.refresh("2")
    check("7.7: два файла на номер 1 — читается первый по алфавиту "
          "(lang_english.1), второй не читается; одинаковые имена — "
          "с номером файла («en 1», «en 2»)",
          i18n.lang_names() == ("en 1", "en 2", "zh")
          and i18n.num_of_name("en 1") == "1"
          and i18n.num_of_name("en 2") == "2",
          str(i18n.lang_names()))
    old_body = ("// старый файл с комментарием" + chr(10) + json.dumps(
        {"_version": 3, "lang_name": "ru", "refresh": "覆盖刷新"},
        ensure_ascii=False) + chr(10))
    (i18n_dir / "lang_ru.cfg").write_bytes(old_body.encode("utf-8-sig"))
    err = i18n.refresh("1")
    check("7.7: lang_ru.cfg (формат 3) → lang_ru.1, байты равны "
          "(комментарий на месте)",
          err is False and (i18n_dir / "lang_ru.1").is_file()
          and not (i18n_dir / "lang_ru.cfg").is_file()
          and (i18n_dir / "lang_ru.1").read_bytes()
          == old_body.encode("utf-8-sig"))
    keep = ("// мой файл" + chr(10) + json.dumps(
        {"_version": 3, "lang_name": "ru", "search": "Мой поиск"},
        ensure_ascii=False) + chr(10))
    (i18n_dir / "lang_ru.cfg").write_bytes(keep.encode("utf-8-sig"))
    kept = (i18n_dir / "lang_ru.1").read_bytes()
    i18n.refresh("1")
    check("7.7: lang_ru.1 уже есть — прежний lang_ru.cfg не тронут",
          (i18n_dir / "lang_ru.cfg").read_bytes() == keep.encode("utf-8-sig")
          and (i18n_dir / "lang_ru.1").read_bytes() == kept)
    (i18n_dir / "lang_ru.cfg").unlink()

    # --- 2.32b (bug59): список владельца — план Р6.2.30., пп. 1–4 и п. 3
    # («lang_name» пустой или из пробелов — номер файла, не ошибка) -----
    for label, doc, want_name, want_state in (
            ("версии нет", {"lang_name": "fr", "refresh": "Tester"},
             "", "битый"),
            ("версия 4", {"_version": 4, "lang_name": "fr",
                          "refresh": "Tester"}, "", "новее"),
            ("версия — текст", {"_version": "3", "lang_name": "fr",
                                "refresh": "Tester"}, "", "битый"),
            ("версия true", {"_version": True, "lang_name": "fr",
                             "refresh": "Tester"}, "", "битый"),
            ("версия 3", {"_version": 3, "lang_name": "fr",
                          "refresh": "Tester"}, "fr", "новый"),
            ("имя пустое", {"_version": 3, "lang_name": "",
                            "refresh": "Tester"}, "2", "новый"),
            ("имя из пробелов", {"_version": 3, "lang_name": "   ",
                                 "refresh": "Tester"}, "2", "новый"),
            ("имени нет вовсе", {"_version": 3, "refresh": "Tester"},
             "2", "новый"),
            ("значение не строка", {"_version": 3, "lang_name": "fr",
                                    "refresh": 5}, "", "битый"),
            ("значение пустая строка", {"_version": 3, "lang_name": "fr",
                                        "refresh": ""}, "fr", "новый"),
            ("не JSON-объект", [1, 2, 3], "", "битый")):
        (i18n_dir / "lang.2").write_text(
            json.dumps(doc, ensure_ascii=False), encoding="utf-8-sig")
        state, name, data = i18n.read_slot("2")
        check(f"2.32b (bug59): список владельца — {label}: состояние "
              f"«{want_state}», имя «{want_name}»",
              state == want_state and name == want_name
              and (data is None) == (want_state in ("битый", "новее")),
              f"{state}/{name}/{data}")
    # имя — номер файла в поле «Язык»: файл 2 без «lang_name»
    (i18n_dir / "lang.2").write_text(
        json.dumps({"_version": 3, "refresh": "Tester"}, ensure_ascii=False),
        encoding="utf-8-sig")
    err = i18n.refresh("2")
    check("2.32b (bug59): файл 2 без «lang_name» — целый, без сообщения, "
          "в поле «Язык» номер файла «2»",
          err is False and i18n.current_lang() == "2"
          and i18n.current_name() == "2" and i18n.broken_slots() == ()
          and i18n.tr("refresh") == "Tester",
          f"{i18n.current_lang()}/{i18n.current_name()}/"
          f"{i18n.tr('refresh')!r}/{i18n.file_notes()}")
    for p in sorted(i18n_dir.glob("lang*")):
        p.unlink()
    for slot in i18n.LANG_SLOTS:
        i18n.write_factory(slot, i18n_dir / f"lang.{slot}")
    for p in sorted(i18n_dir.glob("lang*")):
        p.unlink()
    for slot in i18n.LANG_SLOTS:
        i18n.write_factory(slot, i18n_dir / f"lang.{slot}")

    # --- 7.5 этап 2 (2.28b): оформление из файла — «французский» язык ---
    # копия заводского номера 2 (английские тексты) с переводом двух
    # надписей шапки, разделителем тысяч «.», кодом языка fr и правилом
    # форм one_other; прямой экспорт обоих движков с номером 2 — шапка
    # по-французски, числа с «.», <html lang="fr">
    import langfmt
    import html_export
    import turns as turns_mod

    fr_doc = new_doc("2", "fr")
    fr_doc.update(exp_project="Projet", exp_chat="Conversation",
                  # надписи, которые видны в шапках учебных чатов:
                  # «Каталог» у ZCode и «Файлы» у AutoClaw (ключи свои
                  # у движков)
                  exp_zc_directory="Répertoire", exp_ac_files="Fichiers",
                  fmt_thousands=".", fmt_html_lang="fr",
                  fmt_plural_rule="one_other")
    (i18n_dir / "lang.2").write_text(json.dumps(fr_doc, ensure_ascii=False),
                                     encoding="utf-8-sig")
    state, name, _data = i18n.read_slot("2")
    check("7.5: французский файл — «новый», имя fr",
          state == "новый" and name == "fr", f"{state}/{name}")
    i18n.refresh("2")
    check("7.5: надписи шапки из файла (файл перекрывает запас)",
          ze.t("project", lang="2") == "Projet"
          and ae.t("chat", lang="2") == "Conversation")
    check("7.5: разделитель тысяч из файла — «1.234.567»",
          langfmt.fmt_num(1234567, "2") == "1.234.567")
    check("7.5: <html lang=\"fr\"> из файла",
          '<html lang="fr">' in html_export.convert("т", title="Ф",
                                                    lang="2"))

    def _zc_row() -> sqlite3.Row:
        con = sqlite3.connect(":memory:")
        con.row_factory = sqlite3.Row
        con.execute("create table s (id, title, directory, time_created,"
                    " time_updated)")
        con.execute("insert into s values (?,?,?,?,?)",
                    ("s", "заголовок", "C:/x", 1000, 2000))
        row = con.execute("select * from s").fetchone()
        con.close()
        return row

    def _ac_row() -> sqlite3.Row:
        con = sqlite3.connect(":memory:")
        con.row_factory = sqlite3.Row
        con.execute("create table s (session_id, title, deleted_at,"
                    " archived_at, created_at, updated_at)")
        con.execute("insert into s values (?,?,?,?,?,?)",
                    ("s", "заголовок", None, None, None, None))
        row = con.execute("select * from s").fetchone()
        con.close()
        return row

    md_fr_z = ze.render_markdown(
        _zc_row(), [turns_mod.ZcTurn(request="запрос", request_at=1000)],
        options=ExportOptions(fmt="md", lang="2"),
        stats={"context": 1234567, "total_spent": 32362})
    md_fr_a = ae.render_markdown(
        _ac_row(), [turns_mod.Turn(request="запрос",
                                   request_at="2026-01-01T10:00:00Z")],
        options=ExportOptions(fmt="md", lang="2"),
        stats={"context": 1234567, "window": 1048576,
               "total_spent": 32362})
    check("7.5: прямой экспорт md обоих движков — шапка по-французски",
          "Répertoire: C:/x" in md_fr_z
          and "Fichiers: 0 attached, 0 ready to download" in md_fr_a
          and ze.t("project", lang="2") == "Projet"
          and ae.t("chat", lang="2") == "Conversation",
          md_fr_z.splitlines()[0] if md_fr_z else "")
    check("7.5: числа в экспорте с разделителем из файла — «1.234.567»",
          "1.234.567" in md_fr_z and "1.234.567" in md_fr_a,
          "\n".join(line for line in md_fr_z.splitlines()
                    if "Контекст" in line or "Context" in line))
    check("7.5: правило one_other (номер 2) — 1 request, 2 requests",
          langfmt.messages_line(1, 2, "2") == "1 request, 2 answers"
          and langfmt.n_tokens(1, "2") == "1 token"
          and langfmt.n_tokens(3, "2") == "3 tokens")
    check("7.5: правило one_few_many (номер 1) — 1 запрос, 2 запроса, "
          "5 запросов",
          langfmt.messages_line(1, 2, "1") == "1 запрос, 2 ответа"
          and langfmt.messages_line(2, 5, "1") == "2 запроса, 5 ответов"
          and langfmt.messages_line(5, 1, "1") == "5 запросов, 1 ответ"
          and langfmt.n_tokens(32362, "1") == "32 362 токена")
    check("7.5: пустая форма слова печатается пустой (номер 3, правило "
          "none) — слово сообщений пустое, токен из файла",
          langfmt.messages_line(1, 1, "3") == "1 个请求，1 个回答"
          and langfmt.n_tokens(5, "3") == "5 token")
    for slot in i18n.LANG_SLOTS:
        i18n.write_factory(slot, i18n_dir / f"lang.{slot}")

    # --- 7.6 этап 2 (2.28b): непонятное правило форм («one_few_meny») —
    # файл не битый, всегда первая форма (решение владельца — мягкий
    # вариант) ---
    meny_doc = new_doc("1", "ru")
    meny_doc["fmt_plural_rule"] = "one_few_meny"
    (i18n_dir / "lang.1").write_text(json.dumps(meny_doc, ensure_ascii=False),
                                     encoding="utf-8-sig")
    state, name, _data = i18n.read_slot("1")
    check("7.6: непонятное правило — файл не битый",
          state == "новый" and name == "ru", f"{state}/{name}")
    i18n.refresh("1")
    check("7.6: непонятное правило — всегда первая форма",
          langfmt.messages_line(5, 2, "1") == "5 запрос, 2 ответ"
          and langfmt.n_tokens(32362, "1") == "32 362 токен")
    i18n.write_factory("1", i18n_dir / "lang.1")

    # --- 7.9 (2.28b, шаг 5): слово после числа токенов в китайском —
    # «token» во всех строках, где печатается число токенов (решение
    # владельца 03.12: как в единственной строке, где оно уже есть —
    # контекст ZCode; прямой экспорт обоих движков, номер 3). Строка
    # доли от окна AutoClaw («N / 1M（p%）») — отношение, не отдельное
    # число токенов: слова там нет и не добавляется ---
    i18n.refresh("3")
    md_tok_z = ze.render_markdown(
        _zc_row(), [turns_mod.ZcTurn(request="запрос", request_at=1000)],
        options=ExportOptions(fmt="md", lang="3"),
        stats={"context": 29473, "total_spent": 32362})
    md_tok_a = ae.render_markdown(
        _ac_row(), [turns_mod.Turn(request="запрос",
                                   request_at="2026-01-01T10:00:00Z")],
        options=ExportOptions(fmt="md", lang="3"),
        stats={"context": 29473, "window": 1048576, "total_spent": 32362})
    zc_ctx = [line for line in md_tok_z.splitlines() if "聊天上下文" in line]
    zc_spent = [line for line in md_tok_z.splitlines() if "总消耗" in line]
    ac_spent = [line for line in md_tok_a.splitlines() if "总消耗" in line]
    check("7.9: китайский — после числа токенов стоит «token» (контекст "
          "и расход, оба движка; граница уплотнения — тоже «token»)",
          len(zc_ctx) == 1 and "29 473 token" in zc_ctx[0]
          and len(zc_spent) == 1 and zc_spent[0].endswith("32 362 token")
          and len(ac_spent) == 1 and ac_spent[0].endswith("32 362 token")
          and ze.t("ctx_boundary_tokens", lang="3") == " (最多 {n} token)",
          f"{zc_ctx}/{zc_spent}/{ac_spent}/"
          f"{ze.t('ctx_boundary_tokens', lang='3')!r}")
    i18n.write_factory("3", i18n_dir / "lang.3")

    # --- 7.10 (2.28b, шаг 6 — bug26, малый способ): «чужой» язык ---
    # французский файл из 7.5, у которого переведены и exp_you («Vous»),
    # и exp_tools («Outils»); MD, TXT и HTML обоих движков несут
    # французские тексты; в HTML есть якоря ходов и оглавление (не
    # пустое), у пака HTML супер-оглавление со строками промптов и
    # ссылками на ходы; в html_export не остаётся вшитых слов-образцов
    src = (ROOT / "backend" / "html_export.py").read_text(encoding="utf-8-sig")
    check("7.10: в html_export нет вшитых слов языков-образцов",
          all(word not in src for word in
              ("Вы", "You", "你", "Инструменты", "Tools", "工具调用")),
          str([w for w in ("Вы", "You", "你", "Инструменты", "Tools",
                           "工具调用") if w in src]))
    fr_doc.update(exp_you="Vous", exp_tools="Outils")
    (i18n_dir / "lang.2").write_text(json.dumps(fr_doc, ensure_ascii=False),
                                     encoding="utf-8-sig")
    i18n.refresh("2")
    fr_turns_z = [turns_mod.ZcTurn(request="Запрос French",
                                   request_at=1000,
                                   tools=[turns_mod.ZcToolCall(
                                       name="read_file", status="ok",
                                       input={"path": "x"}, output="data")])]
    fr_turns_a = [turns_mod.Turn(request="Запрос French",
                                 request_at="2026-01-01T10:00:00Z")]
    md_fr2_z = ze.render_markdown(
        _zc_row(), fr_turns_z,
        options=ExportOptions(fmt="md", lang="2", tools=True))
    txt_fr2_z = ze.render_text(
        _zc_row(), fr_turns_z,
        options=ExportOptions(fmt="txt", lang="2", tools=True))
    md_fr2_a = ae.render_markdown(
        _ac_row(), fr_turns_a, options=ExportOptions(fmt="md", lang="2"))
    txt_fr2_a = ae.render_text(
        _ac_row(), fr_turns_a, options=ExportOptions(fmt="txt", lang="2"))
    check("7.10: MD и TXT обоих движков несут французские тексты",
          "### 1. Vous — " in md_fr2_z and "**Outils: 1**" in md_fr2_z
          and "### 1. Vous — " in md_fr2_a
          and "VOUS" in txt_fr2_z and "VOUS" in txt_fr2_a,
          "\n".join(line for line in md_fr2_z.splitlines()
                    if "Vous" in line or "Outils" in line)[:200])
    html_fr_z = html_export.convert(md_fr2_z, title="fr", lang="2")
    html_fr_a = html_export.convert(md_fr2_a, title="fr", lang="2")
    check("7.10: HTML чужого языка — якоря ходов и оглавление (не пустое)",
          'id="t1"' in html_fr_z and '<nav class="toc">' in html_fr_z
          and '<div class="toc-title">' in html_fr_z
          and 'href="#t1"' in html_fr_z
          and 'id="t1"' in html_fr_a and '<nav class="toc">' in html_fr_a,
          f"t1z={'id=\"t1\"' in html_fr_z} "
          f"toc={'<nav class=\"toc\">' in html_fr_z}")
    entries_fr = html_export.turn_entries(md_fr2_a, lang="2")
    pack_fr = html_export.convert_pack(
        "pack", pack_label="Tous les dialogues",
        chats=[("chat.html", "Titre", entries_fr)],
        lang="2", folder_name="packdir")
    check("7.10: пак HTML — супер-оглавление со строками промптов и "
          "ссылками на ходы",
          'href="packdir/chat.html#t1"' in pack_fr
          and "Запрос French" in pack_fr,
          pack_fr[:200])
    for slot in i18n.LANG_SLOTS:
        i18n.write_factory(slot, i18n_dir / f"lang.{slot}")

    # --- WT20 (2.27b): движкам идёт НОМЕР — имён ru/en/zh в логике нет;
    # в файле настроек — номер (файл версии 9 с кратким именем — так
    # писала сборка 2.25b — читается как номер) --------------------------
    (i18n_dir / "ExportChat.cfg").write_text(
        json.dumps(dict(v8cfg, _version=9)), encoding="utf-8-sig")
    loaded = config.load()
    check("файл v9 с lang=en (как писала сборка 2.25b) читается как номер 2",
          loaded["lang"] == "2", repr(loaded["lang"]))
    (i18n_dir / "ExportChat.cfg").unlink()

    # --- WT19: перекрытие по ключу и перечитывание (р23) ---------------
    (i18n_dir / "lang.1").write_text(
        json.dumps({"_version": 3, "lang_name": "ru",
                    "refresh": "Тест-обновить",
                    "лишний_ключ": "х"}, ensure_ascii=False),
        encoding="utf-8-sig")   # 2.32b (bug59): файл формата 3
    err = i18n.refresh("1")
    check("перекрытие по ключу; недостающие ключи файла — встроенный "
          "английский (2.30b, языковые файлы: язык файла неизвестен)",
          err is False and i18n.tr("refresh") == "Тест-обновить"
          and i18n.tr("search") == "Search chat:")
    (i18n_dir / "lang.1").write_text(
        json.dumps({"_version": 3, "lang_name": "ru",
                    "refresh": "Тест-обновить-2"}),
        encoding="utf-8-sig")
    i18n.refresh("2")
    i18n.refresh("1")
    check("переключение языка перечитывает файл (без перезапуска)",
          i18n.tr("refresh") == "Тест-обновить-2")
    (i18n_dir / "lang.1").write_text("{ это не json", encoding="utf-8")
    err = i18n.refresh("1")
    check("битый файл 1 → ошибка и встроенный английский (2.29b)",
          err is True and i18n.tr("refresh") == "Update SQL database"
          and i18n.current_lang() == "2"
          and i18n.broken_slots() == ("1",))
    os.environ.pop("EXPORTCHAT_CONFIG_DIR", None)
    i18n.refresh("1")


# ------------------------------------------- остановка экспорта (2.30b, WT28)

# Ожидания ступеней в проверках (секунды): настоящие — 2 и 2 (jr.STOP_GRACE,
# jr.FORCE_GRACE); здесь меньше, чтобы прогон не длился лишнего
_STOP_GRACE_TEST = (0.15, 0.15)
# Предохранитель «вечных» циклов подставного адаптера: не сработай
# принудительная остановка, цикл кончится сам и проверка станет красной,
# а не повесит прогон
_STOP_FUSE_SEC = 20.0
# Элемент «sleep»: системный вызов time.sleep длиннее суммы ожиданий
# ступеней — на ступени 3 поток ещё жив в нём
_STOP_SLEEP_SEC = 0.9
# Файл, запись которого подмена _half_write обрывает посередине
_HALF_WRITE_PATH: "Path | None" = None
_ORIG_WRITE_TEXT = Path.write_text


def _spin() -> None:
    """Вечный цикл обычного кода Python (как зацикливание вида bug46) с предохранителем _STOP_FUSE_SEC."""
    deadline = time.monotonic() + _STOP_FUSE_SEC
    out: list[str] = []
    while time.monotonic() < deadline:
        out.append("<p></p>\n")


def _half_write(self: Path, data: str, *args, **kwargs) -> int:
    """Подмена Path.write_text (на время одного сценария): для файла
    _HALF_WRITE_PATH записывает половину текста и остаётся в записи —
    вечный цикл с предохранителем; остальные файлы пишет как прежде.
    Так воспроизводится «рабочий поток писал файл в момент принудительного
    обрыва» — внутри настоящего filekit.write_export, под его крючком."""
    if self != _HALF_WRITE_PATH:
        return _ORIG_WRITE_TEXT(self, data, *args, **kwargs)
    with open(self, "w", encoding="utf-8") as handle:
        handle.write(data[:len(data) // 2])
    _spin()
    return len(data)


class _StopAdapter230B:
    """Подставной адаптер проверок остановки (2.30b, WT28): пять методов
    протокола, поведение элемента — план {chat_id: действие}: «ok» — файл
    chat_id.md через filekit.write_export; «fail» — AdapterError; «loop» —
    вечный цикл обычного кода; «sleep» — системный вызов time.sleep;
    «gate» — «системный вызов» по команде теста: поток ждёт события
    gates[chat_id] (так брошенный поток очнётся точно в нужный миг); «half» —
    настоящая запись filekit.write_export, оборванная посередине
    (подмена _half_write); «engine» — как движок: ждёт события остановки
    (до 2 с) и проверяет его перед записью (adapter.check_stop).
    started — начатые элементы; started_at — события «элемент начат»
    (по chat_id); hooks — действия в конце удачного элемента (тест
    вызывает так runner.stop() — «нажатие кнопки»); _stop_event — событие
    остановки, его кладёт job_runner."""

    def __init__(self, plan: dict) -> None:
        """Запомнить план и завести события начала на каждый chat_id плана
        (и отдельное событие-«пропуск» для действия «gate»)."""
        self.plan = plan
        self.started: list[str] = []
        self.started_at = {chat_id: threading.Event() for chat_id in plan}
        self.gates = {chat_id: threading.Event() for chat_id in plan}
        self.hooks: dict = {}
        self.warnings: list = []       # список чатов: предупреждений нет
        self._stop_event = None

    def open(self, db_path, *, lang: str = "1") -> object:
        """База не нужна: соединение — пустой объект."""
        return object()

    def close(self, con) -> None:
        """Закрывать нечего."""

    def list_chats(self, con, index_db=None, *, lang: str = "1") -> list:
        """Задание списка: подождать флага отмены (до 2 с) — так проверка
        (д) вызывает stop() посреди задания списка."""
        self._wait_stop(2.0)
        return []

    def export_chat(self, con, chat_id: str, out_dir, options,
                    index_db=None) -> dict:
        """Один элемент серии — по плану."""
        return self._item(chat_id, out_dir)

    def export_single_file(self, con, out_dir, options, chat_ids=None,
                           include_subagents: bool = False,
                           index_db=None) -> dict:
        """Пак — тот же элемент под именем «__single__»."""
        return self._item("__single__", out_dir)

    def _wait_stop(self, limit: float) -> None:
        """Ждать события остановки (до limit секунд) — имитация долгого
        элемента, который движок прервёт сам (ступень 1)."""
        deadline = time.monotonic() + limit
        while time.monotonic() < deadline:
            if self._stop_event is not None and self._stop_event.is_set():
                return
            time.sleep(0.005)

    def _item(self, chat_id: str, out_dir) -> dict:
        """Выполнить элемент chat_id по плану; результат — как у движка
        ({"path", "requests"})."""
        self.started.append(chat_id)
        self.started_at[chat_id].set()
        act = self.plan[chat_id]
        if act == "fail":
            raise jr.AdapterError(f"сбой {chat_id}")
        if act == "loop":
            _spin()
        if act == "sleep":
            try:
                time.sleep(_STOP_SLEEP_SEC)   # системный вызов: не обрывается
            except BaseException:             # позднее внедрённое исключение
                pass
        if act == "gate":
            try:
                # «системный вызов» по команде теста: поток стоит, пока тест
                # не поднимет событие chat_id (предохранитель — как у «loop»)
                self.gates[chat_id].wait(_STOP_FUSE_SEC)
            except BaseException:             # позднее внедрённое исключение
                pass
        path = Path(out_dir) / f"{chat_id}.md"
        if act == "engine":
            self._wait_stop(2.0)
            adapter.check_stop(self._stop_event)   # как движок: до записи
        if act == "half":
            global _HALF_WRITE_PATH
            _HALF_WRITE_PATH = path
        written = filekit.write_export(path, f"тело {chat_id}", "md", False)
        if chat_id in self.hooks:
            self.hooks[chat_id]()
        return {"path": str(written), "requests": 1}


def _job_runner_stop_checks_230b(base: Path) -> None:
    """2.30b (WT28): остановка экспорта по кнопке «Прервать экспорт» —
    три ступени в job_runner, проверки (а)–(д) задания.

    Алгоритм: runner с подставным адаптером (_StopAdapter230B) и малыми
    ожиданиями ступеней; сценарий = план адаптера + момент вызова stop()
    (после начала заданного элемента); у каждого сценария своя папка
    вывода (base/<имя>) — файлы соседних сценариев не мешают именами:
    1) (а) после второго элемента — ступень 1 между элементами; тот же
       пункт — ступень 1 внутри элемента: движок сам проверяет флаг
       перед записью (check_stop);
    2) (б) вечный цикл обычного кода — ступень 2, принудительный обрыв;
    3) (в) системный вызов time.sleep — ступень 3 «не вышло»: задание
       брошено, события потока отбрасываются, новое задание идёт;
    4) (г) крючок места записи filekit.write_export и удаление
       недописанного файла после обрыва;
    5) (д) задание, кончившееся до таймера, и задание списка — stop()
       ничего не ломает.
    Живая база не нужна."""
    grace = dict(stop_grace=_STOP_GRACE_TEST[0],
                 force_grace=_STOP_GRACE_TEST[1])

    def box(name: str) -> Path:
        """Своя папка вывода сценария (создаётся)."""
        folder = base / name
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def job_for(ids: list, sub: str, kind: str = "batch") -> dict:
        """Задание по списку chat_id в папку sub (single — один пак)."""
        if kind == "single":
            return {"kind": "single", "mode": "autoclaw", "db": "x",
                    "formats": ["md"], "out_dir": str(base / sub),
                    "chat_ids": ids, "options": {"md": {}}}
        return {"kind": "batch", "mode": "autoclaw", "db": "x",
                "items": [(chat_id, "md") for chat_id in ids],
                "out_dir": str(base / sub), "options": {"md": {}}}

    def run(plan: dict, ids: list, stop_after: str, sub: str,
            hooks: "dict | None" = None, kind: str = "batch",
            join: bool = True) -> tuple:
        """Сценарий: подать задание, дождаться элемента stop_after, нажать
        «Прервать экспорт» (runner.stop), собрать события до batch_done;
        вернуть (runner, адаптер, события, поток, папку, секунды от
        нажатия до освобождения runner). join — дождаться выхода рабочего
        потока (busy снимается в его finally, на пороге выхода; для
        сценария, где поток остаётся жив, — False)."""
        folder = box(sub)
        fake = _StopAdapter230B(plan)
        fake.hooks = hooks or {}
        runner = jr.JobRunner(lambda mode: fake, **grace)
        runner.submit(job_for(ids, sub, kind))
        assert runner.busy() and fake.started_at[stop_after].wait(5), stop_after
        thread = runner._thread
        t0 = time.perf_counter()
        runner.stop()
        events = drain_until(runner, lambda e: e[0] == "batch_done")
        elapsed = time.perf_counter() - t0
        if join:
            thread.join(3)
        return (runner, fake, events, thread, folder, elapsed)

    def finals(events: list) -> tuple:
        """(batch_done, имена всех событий)."""
        return next((e for e in events if e[0] == "batch_done"), None), [
            e[0] for e in events]

    def body(folder: Path, name: str) -> str:
        """Текст файла сценария (пишет _StopAdapter230B)."""
        return (folder / name).read_text(encoding="utf-8")

    print("2.30b (WT28): остановка экспорта")
    check("WT28: ExportStopped — наследник BaseException (проходит мимо "
          "«except Exception» движков и серии), но не Exception",
          issubclass(adapter.ExportStopped, BaseException)
          and not issubclass(adapter.ExportStopped, Exception))
    event = threading.Event()
    adapter.check_stop(None)      # адаптер вне job_runner — проверки нет
    adapter.check_stop(event)     # флаг не поднят
    try:
        event.set()
        adapter.check_stop(event)
        raised = ""
    except adapter.ExportStopped:
        raised = "ExportStopped"
    check("WT28: check_stop — флаг не поднят (или события нет): тихо; "
          "поднят — ExportStopped", raised == "ExportStopped", raised)
    import autoclaw_export
    import zcode_export
    check("WT28: базовый класс адаптера несёт событие остановки (None вне "
          "runner), у обоих движков",
          adapter.BaseAdapter._stop_event is None
          and autoclaw_export.AutoClawAdapter()._stop_event is None
          and zcode_export.ZCodeAdapter()._stop_event is None)
    check("WT28: ожидания ступеней по умолчанию — 2 с и 2 с (задание)",
          jr.STOP_GRACE == 2.0 and jr.FORCE_GRACE == 2.0
          and jr.JobRunner()._stop_grace == 2.0
          and jr.JobRunner()._force_grace == 2.0)

    # --- (а) кооперативная остановка после второго элемента --------------
    ids = ["c1", "c2", "c3", "c4"]
    box("a")
    fake = _StopAdapter230B({chat_id: "ok" for chat_id in ids})
    runner = jr.JobRunner(lambda mode: fake, **grace)
    fake.hooks = {"c2": runner.stop}      # «кнопка» — после второго элемента
    runner.submit(job_for(ids, "a"))
    events = drain_until(runner, lambda e: e[0] == "batch_done")
    done, names = finals(events)
    check("WT28 (а): остановка после второго элемента — batch_done с "
          "признаком отмены, готово 2, ошибок нет",
          done is not None and done[3] is True and done[1] == 2
          and done[2] == [], str(done))
    check("WT28 (а): следующие элементы не начинались (c3, c4)",
          fake.started == ["c1", "c2"], str(fake.started))
    check("WT28 (а): события — прогресс и готовые файлы двух элементов, "
          "без ошибок",
          names == ["progress", "item_done", "progress", "item_done",
                    "batch_done"], str(names))
    check("WT28 (а): ступени 2–3 не понадобились — runner свободен, "
          "поток закончился",
          not runner.busy() and runner._thread is None
          and not any(e[0] == "stop_failed" for e in events))

    # --- (а) ступень 1 внутри элемента: движок проверяет флаг перед записью
    box("a2")
    fake = _StopAdapter230B({"c1": "ok", "c2": "ok", "c3": "engine",
                             "c4": "ok"})
    runner = jr.JobRunner(lambda mode: fake, **grace)
    runner.submit(job_for(ids, "a2"))
    assert fake.started_at["c3"].wait(5)
    runner.stop()
    events = drain_until(runner, lambda e: e[0] == "batch_done")
    done, names = finals(events)
    check("WT28 (а): движок прервал элемент сам (check_stop перед записью) — "
          "batch_done с признаком отмены, готово 2, ошибок нет (остановка — "
          "не ошибка чата)",
          done is not None and done[3] is True and done[1] == 2
          and done[2] == [], str(done))
    check("WT28 (а): файл прерванного элемента не начат, c4 не начинался, "
          "первые два целы",
          fake.started == ["c1", "c2", "c3"]
          and not (base / "a2" / "c3.md").exists()
          and not (base / "a2" / "c4.md").exists()
          and sorted(p.name for p in (base / "a2").iterdir())
          == ["c1.md", "c2.md"], str(fake.started))
    check("WT28 (а): ExportStopped не попал в item_error",
          "item_error" not in names, str(names))
    check("WT28 (а): адаптер получил событие остановки — то же, что флаг "
          "отмены runner-а",
          fake._stop_event is runner._cancel)

    # --- (б) вечный цикл обычного кода: ступень 2, принудительный обрыв ---
    runner, fake, events, thread, folder, elapsed = run(
        {"c1": "ok", "c2": "ok", "c3": "loop", "c4": "ok"}, ids, "c3", "b")
    done, names = finals(events)
    check("WT28 (б): зацикленный элемент оборван — busy снят, серия "
          "закончена как отменённая (batch_done: готово 2, ошибок 0)",
          not runner.busy() and done is not None and done[3] is True
          and done[1] == 2 and done[2] == [], f"{done} busy={runner.busy()}")
    check(f"WT28 (б): обрыв за несколько секунд (от нажатия до освобождения "
          f"runner — {elapsed:.2f} с)",
          elapsed < 5.0, f"{elapsed:.2f} с")
    check("WT28 (б): поток оборван и умер, c4 не начинался",
          thread is not None and not thread.is_alive()
          and fake.started == ["c1", "c2", "c3"], str(fake.started))
    check("WT28 (б): записанные до обрыва файлы целы",
          body(folder, "c1.md") == "тело c1"
          and body(folder, "c2.md") == "тело c2")
    check("WT28 (б): ступень 3 не понадобилась — предупреждения нет",
          "stop_failed" not in names, str(names))
    check("WT28 (б): крючок места записи снят по окончании задания",
          filekit.write_hook is None, repr(filekit.write_hook))
    check("WT28 (б): после принудительного обрыва runner принимает новое "
          "задание",
          _next_job_ok(runner, base / "b_next"))

    # --- (в) системный вызов time.sleep: ступень 3 «не вышло» ------------
    runner, fake, events, thread, folder, elapsed = run(
        {"c1": "ok", "c2": "sleep", "c3": "ok"}, ["c1", "c2", "c3"], "c2", "v",
        join=False)
    done, names = finals(events)
    check("WT28 (в): поток в системном вызове — runner освободился, "
          "серия закрыта как отменённая (batch_done: готово 1)",
          not runner.busy() and done is not None and done[3] is True
          and done[1] == 1 and done[2] == [], f"{done} busy={runner.busy()}")
    check("WT28 (в): предупреждение ушло окну (stop_failed) после batch_done",
          names[-2:] == ["batch_done", "stop_failed"], str(names))
    check(f"WT28 (в): освобождение за несколько секунд ({elapsed:.2f} с; "
          "поток ещё жив в системном вызове)",
          elapsed < 5.0 and thread.is_alive(), f"{elapsed:.2f} с")
    job_id = runner._job_seq
    check("WT28 (в): задание помечено брошенным",
          job_id in runner._abandoned, str(runner._abandoned))
    # событие «от брошенного потока» (как item_done, который он мог бы
    # положить, отвязавшись) — в очередь; drain обязан его выбросить
    runner._queue.put((job_id, ("item_done", "c2", "md", {"path": ""})))
    check("WT28 (в): события брошенного потока игнорируются при drain",
          runner.drain() == [], "drain вернул событие брошенного задания")
    check("WT28 (в): финал runner-а прошёл один раз — повторного batch_done "
          "и stop_failed нет", runner.drain() == [])
    check("WT28 (в): после брошенного — очередь принимает новое задание; "
          "события старого не мешают",
          _next_job_ok(runner, base / "v_next"))
    old_cancel = fake._stop_event
    check("WT28 (в): событие отмены брошенного задания остаётся поднятым "
          "и после нового задания (отвязавшийся поток не продолжит серию)",
          old_cancel is not None and old_cancel.is_set()
          and old_cancel is not runner._cancel and not runner._cancel.is_set())
    thread.join(6)     # поток-демон: получит внедрённое исключение после
    # системного вызова и умрёт; концу теста не мешает
    check("WT28 (в): брошенный поток умер после системного вызова, "
          "поздних событий не выдал",
          not thread.is_alive() and runner.drain() == [])
    check("WT28 (в): отвязавшись, поток не пошёл по серии дальше: c3 не "
          "начинался; файл, записанный до остановки, цел",
          fake.started == ["c1", "c2"]
          and body(folder, "c1.md") == "тело c1", str(fake.started))

    # --- (в) гонка ступени 3: серия закрылась сама в тот миг, когда
    # наблюдатель решил бросить задание, — бросать нельзя (batch_done уже
    # уходит в очередь, предупреждение было бы ложным). Рабочий поток
    # задерживается сразу после _series_done, пока busy ещё стоит
    box("v_race")
    fake = _StopAdapter230B({"c1": "ok"})
    runner = jr.JobRunner(lambda mode: fake, **grace)
    gate, in_gate = threading.Event(), threading.Event()
    real_done = runner._series_done

    def done_then_wait(job_id: int, cancelled: bool) -> None:
        """Финал серии послан (как в настоящем _series_done) — и поток
        стоит на пороге finally."""
        real_done(job_id, cancelled)
        in_gate.set()
        gate.wait(5)

    runner._series_done = done_then_wait
    runner.submit(job_for(["c1"], "v_race"))
    assert in_gate.wait(5)
    check("WT28 (в): серия закрылась сама, busy ещё стоит, финал послан",
          runner.busy() and runner._final_sent is True)
    runner._abandon(runner._job_seq)
    check("WT28 (в): задание, серия которого только что закрылась сама, "
          "не бросается — предупреждения не будет",
          not runner._abandoned and runner.busy())
    gate.set()
    events = drain_until(runner, lambda e: e[0] == "batch_done")
    check("WT28 (в): серия завершена своим batch_done, без stop_failed",
          [e[0] for e in events] == ["progress", "item_done", "batch_done"]
          and not runner.busy(), str([e[0] for e in events]))

    # --- (в) брошенный поток очнулся ПОСЕРЕДИНЕ следующего задания:
    # счёт серии и признак «финал послан» — общие поля runner-а, их уже
    # заняло новое задание. Очнувшийся не должен ни закрыть чужую серию
    # (иначе окно не узнает о её конце), ни испортить её счёт. Момент
    # пробуждения — по команде теста (действие «gate»), не по времени
    box("v_wake")
    fake = _StopAdapter230B({"c1": "ok", "c2": "gate", "c3": "ok",
                             "b1": "gate", "b2": "ok"})
    runner = jr.JobRunner(lambda mode: fake, **grace)
    runner.submit(job_for(["c1", "c2", "c3"], "v_wake"))
    assert fake.started_at["c2"].wait(5), "c2"
    stuck = runner._thread
    runner.stop()                  # «Прервать экспорт»: поток в системном вызове
    drain_until(runner, lambda e: e[0] == "batch_done")
    assert not runner.busy() and runner._job_seq in runner._abandoned  # ступень 3
    runner.submit(job_for(["b1", "b2"], "v_wake"))     # новое задание — серия открыта
    assert fake.started_at["b1"].wait(5), "b1"
    fake.gates["c2"].set()         # брошенный поток очнулся — посреди чужой серии
    stuck.join(3)
    check("WT28 (в): очнувшийся брошенный поток вышел, не тронув занятость "
          "и крючок записи нового задания",
          not stuck.is_alive() and runner.busy()
          and filekit.write_hook == runner._note_write)
    check("WT28 (в): очнувшийся брошенный поток не закрыл серию нового "
          "задания и не испортил его счёт (готово 0 — элементы ещё не "
          "кончились)",
          not runner._final_sent and runner._ok == 0 and runner._errors == [],
          f"final_sent={runner._final_sent} ok={runner._ok} "
          f"errors={runner._errors}")
    fake.gates["b1"].set()         # новый экспорт идёт дальше
    events = drain_until(runner, lambda e: e[0] == "batch_done", timeout=5)
    done, names = finals(events)
    check("WT28 (в): новое задание закончилось своим batch_done: готово 2, "
          "без отмены — окно узнаёт о конце серии",
          done is not None and done[1] == 2 and done[2] == []
          and done[3] is False
          and names == ["progress", "item_done", "progress", "item_done",
                        "batch_done"] and not runner.busy(),
          f"{done} {names}")
    check("WT28 (в): очнувшийся брошенный поток не пошёл по своей серии "
          "дальше (c3 не начинался)",
          fake.started == ["c1", "c2", "b1", "b2"], str(fake.started))

    # --- (г) крючок места записи filekit.write_export -------------------
    folder = box("g")
    seen: list = []
    filekit.write_hook = seen.append       # свой крючок: запись вызовов
    try:
        target = filekit.write_export(folder / "hook.md", "текст крючка",
                                      "md", False)
    finally:
        filekit.write_hook = None
    check("WT28 (г): write_export зовёт крючок с фактическим путём до "
          "записи и с None после",
          seen == [target, None], str(seen))
    check("WT28 (г): файл записан целиком",
          body(folder, "hook.md") == "текст крючка")
    check("WT28 (г): без крючка (все вызывающие вне job_runner) write_export "
          "работает как прежде",
          filekit.write_export(folder / "nohook.md", "x", "md", False)
          == folder / "nohook.md" and filekit.write_hook is None)
    # недописанный файл: запись оборвана принудительно посередине
    Path.write_text = _half_write            # type: ignore[assignment]
    try:
        runner, fake, events, thread, folder, _elapsed = run(
            {"c1": "ok", "c2": "half", "c3": "ok"}, ["c1", "c2", "c3"],
            "c2", "g2")
    finally:
        Path.write_text = _ORIG_WRITE_TEXT   # type: ignore[assignment]
        _HALF_WRITE_PATH = None
    done, names = finals(events)
    check("WT28 (г): запись оборвана посреди файла — поток умер, busy снят, "
          "серия отменена (готово 1)",
          thread is not None and not thread.is_alive() and not runner.busy()
          and done is not None and done[3] is True and done[1] == 1,
          f"{done} busy={runner.busy()}")
    check("WT28 (г): недописанный (помеченный крючком) файл после обрыва "
          "удалён, пометка снята",
          not (folder / "c2.md").exists() and runner._writing is None,
          str(sorted(p.name for p in folder.iterdir())))
    check("WT28 (г): файл, записанный до обрыва, цел; ступень 3 не "
          "понадобилась",
          body(folder, "c1.md") == "тело c1" and "stop_failed" not in names,
          str(names))

    # --- (д) задание, кончившееся до таймера, кнопки не касается ----------
    box("d")
    fake = _StopAdapter230B({"c1": "ok", "c2": "ok"})
    runner = jr.JobRunner(lambda mode: fake, **grace)
    runner.submit(job_for(["c1", "c2"], "d"))
    events = drain_until(runner, lambda e: e[0] == "batch_done")
    done, _names = finals(events)
    check("WT28 (д): задание кончилось обычным batch_done (не отменено)",
          done is not None and done[3] is False and done[1] == 2
          and not runner.busy(), str(done))
    runner.stop()      # «таймер сработал» после окончания — либо нажатие
    check("WT28 (д): stop() после окончания задания — ничего не происходит: "
          "runner свободен, событий и наблюдателя нет",
          not runner.busy() and runner.drain() == []
          and runner._stop_requested is False and runner._thread is None)
    # задание списка: кнопки остановки нет — stop() равен cancel()
    fake = _StopAdapter230B({"c1": "ok"})
    runner = jr.JobRunner(lambda mode: fake, **grace)
    runner.submit({"kind": "list", "mode": "autoclaw", "db": "x"})
    time.sleep(0.05)
    check("WT28 (д): задание списка идёт, флаг «остановка запрошена» снят",
          runner.busy() and runner._stop_requested is False)
    runner.stop()
    events = drain_until(runner, lambda e: e[0] == "list")
    check("WT28 (д): stop() для задания списка — только флаг: список "
          "вернулся, как при cancel(), без batch_done и предупреждения",
          [e[0] for e in events] == ["list"] and not runner.busy()
          and not fake.started, str([e[0] for e in events]))


def _next_job_ok(runner: jr.JobRunner, folder: Path) -> bool:
    """2.30b (WT28): после остановки (в том числе брошенного задания —
    проверка (в)) runner принимает новое: серия выполняется целиком,
    события старого не попадают в выдачу."""
    folder.mkdir(parents=True, exist_ok=True)
    fake = _StopAdapter230B({"n1": "ok", "n2": "ok"})
    runner._factory = lambda mode: fake
    runner.submit({"kind": "batch", "mode": "autoclaw", "db": "x",
                   "items": [("n1", "md"), ("n2", "md")],
                   "out_dir": str(folder), "options": {"md": {}}})
    events = drain_until(runner, lambda e: e[0] == "batch_done")
    done = next((e for e in events if e[0] == "batch_done"), None)
    return (done is not None and done[3] is False and done[1] == 2
            and fake.started == ["n1", "n2"] and not runner.busy()
            and all(e[0] in ("progress", "item_done", "batch_done")
                    for e in events))


def test_job_runner(tmp_base: Path) -> None:
    print("job_runner")
    # --- раунд 26: Tasks ZCode — маркер в строке пути, машина не важна ---
    import zcode_export as ze
    check("р26: Tasks (.zcode/workspace в пути) — без проекта",
          ze.project_subdir({"directory":
              "C:" + chr(92) + "Users" + chr(92) + "КтоТо" + chr(92)
              + ".zcode" + chr(92) + "workspace" + chr(92) + "draft-abc"}) == "")
    check("р26: обычный проект не задет новым правилом",
          ze.project_subdir({"directory":
              "C:" + chr(92) + "proj" + chr(92) + "my_project"}) == "my_project")
    # --- раунды 29/31/39: project_for — имена проектов из tasks-index ---
    bs = chr(92)
    info = {"missing": False,
            "root_order": [(os.path.normcase("c:" + bs + "proj" + bs + "alpha"),
                            "Корневой проект")]}
    check("р39: прямая связь session_project сильнее корней",
          ze.project_for({"id": "sess_d", "directory":
                          "c:" + bs + "proj" + bs + "alpha"},
                         {**info, "session_project": {"sess_d": "Прямой"}})
          == "Прямой")
    check("р31: rename-safe — имена резолвятся по ДИРЕКТОРИИ (не по tasks): "
          "сессии переименованного проекта получают актуальное имя",
          ze.project_for({"id": "sess_x", "directory":
                          "c:" + bs + "proj" + bs + "alpha"},
                         info) == "Корневой проект")
    check("р29: проект по корню директории (project_roots), включая подпапки",
          ze.project_for({"id": "sess_y",
                          "directory": "c:" + bs + "proj" + bs + "alpha" + bs + "sub"},
                         info) == "Корневой проект")
    check("р29: unmapped при живом индексе → пусто (имя не выдумываем)",
          ze.project_for({"id": "sess_z", "directory": "c:" + bs + "nowhere"},
                         info) == "")
    check("р29: Task при живом индексе → пусто",
          ze.project_for({"id": "sess_t", "directory":
                          "c:" + bs + "users" + bs + "x" + bs + ".zcode" + bs
                          + "workspace" + bs + "draft-1"}, info) == "")
    check("р29: индекс отсутствует → лист директории (старое поведение)",
          ze.project_for({"id": "s5", "directory": "c:" + bs + "proj" + bs + "alpha"},
                         {"missing": True}) == "alpha")
    check("р29: индекс отсутствует, Task → пусто",
          ze.project_for({"id": "s6", "directory":
                          "c:" + bs + "users" + bs + "x" + bs + ".zcode" + bs
                          + "workspace" + bs + "draft-1"}, {"missing": True}) == "")
    # --- 2.30b (WT28): кнопка «Прервать экспорт» — три ступени остановки,
    # проверки (а)–(д): подставной адаптер, живая база не нужна ---
    _job_runner_stop_checks_230b(tmp_base / "stop230b")
    ac_db = find_ac_db()
    if ac_db is None:
        print("      (AutoClaw база не найдена — прогон на живой базе пропущен)")
        return

    check("adapter_for('autoclaw') — класс адаптера",
          type(adapter_for("autoclaw")).__name__ == "AutoClawAdapter")
    check("adapter_for('zcode') — класс адаптера",
          type(adapter_for("zcode")).__name__ == "ZCodeAdapter")
    opts = ExportOptions(fmt="md", lang="2")
    check("ExportOptions поля", opts.fmt == "md" and opts.lang == "2"
          and opts.tools is False and opts.bom is True)

    out_dir = tmp_base / "job_out"
    out_dir.mkdir(parents=True, exist_ok=True)
    runner = jr.JobRunner()

    # --- список ---
    runner.submit({"kind": "list", "mode": "autoclaw", "db": str(ac_db)})
    check("busy после submit", runner.busy())
    events = drain_until(runner, lambda e: e[0] == "list")
    rows = next((e[1] for e in events if e[0] == "list"), None)
    check("list: строки получены", isinstance(rows, list) and len(rows) > 0)
    check("runner свободен после list", not runner.busy())

    # --- серия 1 чат × 1 формат ---
    chat_id = rows[0]["id"]
    options_md = {"md": {"tools": False, "narration": False, "tool_limit": 1000,
                         "all_files": False, "bom": True,
                         "lang": "1"}}
    runner.submit({"kind": "batch", "mode": "autoclaw", "db": str(ac_db),
                   "items": [(chat_id, "md")], "out_dir": str(out_dir),
                   "options": options_md})
    events = drain_until(runner, lambda e: e[0] == "batch_done")
    done = next(e for e in events if e[0] == "batch_done")
    check("batch: ok=1, ошибок 0", done[1] == 1 and done[2] == [], str(done))
    item = next(e for e in events if e[0] == "item_done")
    check("batch: файл создан (AC-*.md)",
          Path(item[3]["path"]).is_file()
          and Path(item[3]["path"]).name.startswith("AC-"))
    if rows[0].get("project"):
        check("batch: файл в субпапке проекта (р25: workspace)",
              Path(item[3]["path"]).parent.name == rows[0]["project"],
              str(Path(item[3]["path"]).parent))
    progress = [e for e in events if e[0] == "progress"]
    check("batch: события прогресса были", len(progress) >= 1)

    # --- серия с ошибкой: неудачный элемент не роняет задание ---
    runner.submit({"kind": "batch", "mode": "autoclaw", "db": str(ac_db),
                   "items": [("zzz-нет-такого", "md"), (chat_id, "md")],
                   "out_dir": str(out_dir), "options": options_md})
    events = drain_until(runner, lambda e: e[0] == "batch_done")
    done = next(e for e in events if e[0] == "batch_done")
    check("batch: ошибка элемента учтена, серия дожила до конца",
          done[1] == 1 and len(done[2]) == 1
          and done[2][0][0] == "zzz-нет-такого", str(done))

    # --- single по ВЫБРАННЫМ чатам (раунд 20) ---
    runner.submit({"kind": "single", "mode": "autoclaw", "db": str(ac_db),
                   "formats": ["md"], "out_dir": str(out_dir),
                   "chat_ids": [chat_id], "options": options_md})
    events = drain_until(runner, lambda e: e[0] == "batch_done")
    done = next(e for e in events if e[0] == "batch_done")
    check("single/chat_ids: ok=1, ошибок 0", done[1] == 1 and done[2] == [],
          str(done))
    sitem = next(e for e in events if e[0] == "item_done")
    spath = Path(sitem[3]["path"])
    check("single/chat_ids: файл AC-ALL-*.md", spath.name.startswith("AC-ALL-"),
          spath.name)
    text = spath.read_text(encoding="utf-8-sig")
    # подсчёт якорем строки-метки: контент реальных чатов может содержать
    # те же фразы (это же наши чаты) — наивный count ненадёжен; метка может
    # иметь префикс проекта «проект\» (раунд 25)
    check("single/chat_ids: 1 диалог внутри + заголовок «Выбранные» (р20/25)",
          len(re.findall(r"^Новый диалог (?:[^\\\r\n]+\\)?AC-.*\.md$",
                         text, re.M)) == 1
          and "# Выбранные диалоги AutoClaw (1)" in text)

    # все chat_ids мимо → понятная ошибка в элементе, задание завершено
    # (ошибка приписывается элементу «__single__», не id чата)
    runner.submit({"kind": "single", "mode": "autoclaw", "db": str(ac_db),
                   "formats": ["md"], "out_dir": str(out_dir),
                   "chat_ids": ["zzz-нет-такого"], "options": options_md})
    events = drain_until(runner, lambda e: e[0] == "batch_done")
    done = next(e for e in events if e[0] == "batch_done")
    check("single/chat_ids: id не найден → ошибка элемента",
          done[1] == 0 and len(done[2]) == 1
          and done[2][0][0] == "__single__"
          and "нет ни одного диалога" in done[2][0][2], str(done))

    # --- открытие несуществующей базы ---
    runner.submit({"kind": "list", "mode": "autoclaw",
                   "db": str(tmp_base / "no-such-db.sqlite")})
    events = drain_until(runner, lambda e: e[0] == "list_error")
    err = next(e for e in events if e[0] == "list_error")
    check("list_error: понятное сообщение", "не найден" in err[1], err[1])

    check("runner свободен в конце", not runner.busy())

    # --- р65: безопасный импорт мастер-базы (tmp → проверка → бэкапы) ---
    # ВАЖНО: блок работает ТОЛЬКО во временном окружении конфигов —
    # иначе config.data_dir() укажет на реальные папки проекта
    print("р65: безопасный импорт (tmp/бэкапы/minimal)")
    from db_import import _rotate_backup  # noqa: E402
    imp = tmp_base / "imp65"
    imp.mkdir(exist_ok=True)
    os.environ["EXPORTCHAT_CONFIG_DIR"] = str(tmp_base)
    local_zc = config.local_db_path("zcode")

    def make_db(path: Path, table: str, marker: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        c = sqlite3.connect(path)
        try:
            c.execute(f"drop table if exists {table}")
            c.execute(f"create table {table} (x text)")
            c.execute(f"insert into {table} values ('{marker}')")
            c.commit()
        finally:
            c.close()

    def marker_of(path: Path, table: str) -> str:
        """Служебная метка из колонки x таблицы фикстуры — проверка
        записи в базу."""
        c = sqlite3.connect(path)
        try:
            return c.execute(f"select x from {table}").fetchone()[0]
        finally:
            c.close()

    # локальная копия уже есть (маркер LOCAL-1); мастер — мусор
    make_db(local_zc, "session", "LOCAL-1")
    bad_text = imp / "db.sqlite"
    bad_text.write_text("not a sqlite file at all", encoding="utf-8")
    try:
        di.import_master("zcode", bad_text)
        ok65 = False
    except jr.AdapterError:
        ok65 = True
    check("р65: мусор-мастер → AdapterError, локальная база ЦЕЛА",
          ok65 and marker_of(local_zc, "session") == "LOCAL-1",
          "локальная копия потеряна")
    check("р65: tmp после мусора удалён",
          not local_zc.with_suffix(".tmp").exists())

    # 2.29b (bug28, проверка 7.3): ошибки импорта — на языке задания
    # (lang — только по ключевому слову; TypeError — параметра ещё нет)
    try:
        di.import_master("zcode", bad_text, lang="2")
        ok28a = False
    except jr.AdapterError as exc:
        ok28a = str(exc).startswith("failed to read the file as an SQLite")
    except TypeError:
        ok28a = False
    try:
        di.import_master("zcode", bad_text, lang="3")
        ok28b = False
    except jr.AdapterError as exc:
        ok28b = str(exc).startswith("无法将文件读取为 SQLite 数据库")
    except TypeError:
        ok28b = False
    try:
        di.import_master("чужой", bad_text, lang="2")
        ok28c = False
    except ValueError as exc:
        ok28c = str(exc) == "unknown mode: чужой"
    except TypeError:
        ok28c = False
    check("2.29b: ошибки импорта на языке задания (en/zh) и "
          "«неизвестный режим» (en)",
          ok28a and ok28b and ok28c, f"{ok28a}/{ok28b}/{ok28c}")

    # мастер = tasks-index (валидный sqlite БЕЗ session) — случай владельца
    make_db(imp / "tasks-index.sqlite", "tasks", "IDX")
    try:
        di.import_master("zcode", imp / "tasks-index.sqlite")
        ok65b = False
    except jr.AdapterError as exc:
        ok65b = "нет таблиц диалогов" in str(exc)
    check("р65: tasks-index как мастер → ошибка, локальная ЦЕЛА",
          ok65b and marker_of(local_zc, "session") == "LOCAL-1")
    # 2.29b (bug28): пятая строка — ключами exp_*_err_db_invalid
    try:
        di.import_master("autoclaw", imp / "tasks-index.sqlite", lang="2")
        ok28d = False
    except jr.AdapterError as exc:
        ok28d = str(exc) == ("No conversation tables in the file — this is "
                             "not an AutoClaw database: "
                             f"{imp / 'tasks-index.sqlite'}")
    except TypeError:
        ok28d = False
    check("2.29b: «нет таблиц диалогов» AutoClaw на языке задания (en)",
          ok28d, "")

    # валидный мастер без индекса рядом → minimal=True; локальная → .bak1
    make_db(imp / "noidx" / "good.sqlite", "session", "GOOD-1")
    # р67: путь 2-й базы задаётся ОТНОСИТЕЛЬНО главного (files),
    # НЕ абсолютным index_paths (формат v2 упразднён)
    profiles_none = {"zcode": dict(
        db_profiles.DEFAULT_PROFILES["zcode"],
        files=dict(db_profiles.DEFAULT_PROFILES["zcode"]["files"],
                   **{"tasks-index.sqlite": "no-v2",
                      "tasks-index.sqlite-wal": "no-v2",
                      "tasks-index.sqlite-shm": "no-v2"}))}
    dst65, minimal = di.import_master(
        "zcode", imp / "noidx" / "good.sqlite", profiles_none)
    bak1 = dst65.with_name(dst65.name + ".bak1")
    check("р65: валидный импорт без индекса → minimal=True",
          minimal is True and dst65 == local_zc)
    check("р65: прежняя база стала .bak1 (содержимое живо)",
          bak1.is_file() and marker_of(bak1, "session") == "LOCAL-1"
          and marker_of(dst65, "session") == "GOOD-1")

    # повторные импорты: bak2, bak3, при 4-м bak1 исчезает (лимит 3)
    for i, marker in enumerate(("GOOD-2", "GOOD-3", "GOOD-4"), start=2):
        make_db(imp / "noidx" / f"good{i}.sqlite", "session", marker)
        di.import_master("zcode", imp / "noidx" / f"good{i}.sqlite",
                         profiles_none)
    names65 = sorted(p.name for p in config.data_dir("zcode").iterdir())
    check("р65: ротация — ровно 3 бэкапа (bak1 свежий, bak4 нет)",
          f"{config.DATA_FILE['zcode']}.bak1" in names65
          and f"{config.DATA_FILE['zcode']}.bak3" in names65
          and f"{config.DATA_FILE['zcode']}.bak4" not in names65
          and marker_of(dst65, "session") == "GOOD-4"
          and marker_of(dst65.with_name(dst65.name + ".bak1"), "session")
          == "GOOD-3",
          str(names65))

    # комплект «рядом» (db + tasks-index в одной папке) — rel "."
    # в files конфига (v3: путь однозначен, эвристик нет)
    idx_src = imp / "db" / "db.sqlite"
    idx_src.parent.mkdir(exist_ok=True)
    make_db(idx_src, "session", "GOOD-5")
    make_db(imp / "db" / "tasks-index.sqlite", "tasks", "IDX-NEW")
    profiles_beside = {"zcode": dict(
        db_profiles.DEFAULT_PROFILES["zcode"],
        files=dict(db_profiles.DEFAULT_PROFILES["zcode"]["files"],
                   **{"tasks-index.sqlite": ".",
                      "tasks-index.sqlite-wal": ".",
                      "tasks-index.sqlite-shm": "."}))}
    dst65b, minimal_b = di.import_master("zcode", idx_src,
                                         profiles_beside)
    check("р65: tasks-index рядом с мастером → minimal=False",
          minimal_b is False
          and marker_of(config.local_index_path(), "tasks") == "IDX-NEW")
    # первый импорт индекса бэкапа не создаёт (старого не было);
    # повторный — создаёт .bak1 с прежним содержимым
    idx_bak1 = config.local_index_path().with_name(
        config.local_index_path().name + ".bak1")
    check("р65: первый импорт индекса — без .bak1",
          not idx_bak1.exists())
    di.import_master("zcode", idx_src, profiles_beside)
    check("р65: повторный импорт — у индекса свой .bak1 (IDX-NEW)",
          idx_bak1.is_file()
          and marker_of(idx_bak1, "tasks") == "IDX-NEW")

    # р67: 2-я база по относительному пути из конфига: мастер в p6/db,
    # индекс — в p6/v2 (rel "../v2" от папки мастера)
    v2dir = imp / "p6" / "v2"
    v2dir.mkdir(parents=True, exist_ok=True)
    make_db(v2dir / "tasks-index.sqlite", "tasks", "IDX-V2")
    make_db(imp / "p6" / "db" / "good6.sqlite", "session", "GOOD-6")
    profiles65 = {"zcode": dict(
        db_profiles.DEFAULT_PROFILES["zcode"],
        files=dict(db_profiles.DEFAULT_PROFILES["zcode"]["files"],
                   **{"tasks-index.sqlite": "../v2",
                      "tasks-index.sqlite-wal": "../v2",
                      "tasks-index.sqlite-shm": "../v2"}))}
    dst65c, minimal_c = di.import_master(
        "zcode", imp / "p6" / "db" / "good6.sqlite", profiles65)
    check("р67: 2-я база по относительному пути конфига → найдена",
          minimal_c is False
          and marker_of(config.local_index_path(), "tasks") == "IDX-V2")

    # битый индекс (не sqlite) рядом → не блокирует: minimal=True
    make_db(imp / "p7" / "good7.sqlite", "session", "GOOD-7")
    bad_idx = imp / "v2bad"
    bad_idx.mkdir(exist_ok=True)
    (bad_idx / "tasks-index.sqlite").write_text("broken", encoding="utf-8")
    profiles_bad = {"zcode": dict(
        db_profiles.DEFAULT_PROFILES["zcode"],
        files=dict(db_profiles.DEFAULT_PROFILES["zcode"]["files"],
                   **{"tasks-index.sqlite": str(bad_idx),
                      "tasks-index.sqlite-wal": str(bad_idx),
                      "tasks-index.sqlite-shm": str(bad_idx)}))}
    dst65d, minimal_d = di.import_master(
        "zcode", imp / "p7" / "good7.sqlite", profiles_bad)
    check("р65: битый индекс → импорт прошёл, minimal=True",
          minimal_d is True and marker_of(dst65d, "session") == "GOOD-7")

    # _rotate_backup напрямую: файла нет — молча
    _rotate_backup(config.data_dir("zcode") / "no-such.sqlite")
    check("р65: _rotate_backup без файла — без ошибок", True)

    # --- р66: бэкапится ВСЁ семейство (-wal/-shm), не только база ---
    print("р66: бэкап семейства (-wal/-shm)")
    d66 = config.data_dir("zcode")
    for suffix in ("-wal", "-shm"):
        (d66 / (config.DATA_FILE["zcode"] + suffix)).write_bytes(
            b"side-" + suffix.encode())
    (d66 / (config.INDEX_FILE + "-wal")).write_bytes(b"idx-wal")
    make_db(imp / "p66" / "db.sqlite", "session", "S66")
    make_db(imp / "p66" / "tasks-index.sqlite", "tasks", "I66")
    dst66, minimal66 = di.import_master("zcode", imp / "p66" / "db.sqlite",
                                        profiles_beside)
    check("р66: db.sqlite-wal/-shm ушли в свои .bak1 (рабочих нет)",
          (d66 / (config.DATA_FILE["zcode"] + "-wal.bak1")).is_file()
          and (d66 / (config.DATA_FILE["zcode"] + "-shm.bak1")).is_file()
          and not (d66 / (config.DATA_FILE["zcode"] + "-wal")).exists()
          and not (d66 / (config.DATA_FILE["zcode"] + "-shm")).exists())
    check("р66: tasks-index-wal тоже в .bak1; рабочий wal удалён",
          (d66 / (config.INDEX_FILE + "-wal.bak1")).is_file()
          and not (d66 / (config.INDEX_FILE + "-wal")).exists())
    check("р66: новый импорт жив (маркеры)",
          marker_of(dst66, "session") == "S66"
          and marker_of(config.local_index_path(), "tasks") == "I66")
    os.environ.pop("EXPORTCHAT_CONFIG_DIR", None)


def test_connect_ro(tmp_base: Path) -> None:
    """Шаг 1.3 (2.12b, KNOWN_BUGS bug11): connect_ro без утечек.

    Чужая база sqlite (таблицы есть, session нет), текстовый файл и
    отсутствующий файл — AdapterError, и в %TEMP% не появляется ни одной
    папки «zcode-export-*» (до исправления каждая оставляла копию).
    Настоящая блокировка (begin exclusive в другом соединении) — база
    читается из временной копии, close() адаптера папку убирает."""
    print("connect_ro: чужой файл / не база / блокировка — без утечек (№11)")
    import zcode_export as ze
    temp = Path(tempfile.gettempdir())

    def leaked() -> set:
        """Текущие папки-копии zcode-export-* в %TEMP%."""
        return set(temp.glob("zcode-export-*"))

    before = leaked()

    def no_leak(name: str) -> None:
        """Проверка «новых папок нет»; появившиеся убирает (до исправления
        они остаются — проверка красная)."""
        fresh = leaked() - before
        check(name, not fresh, f"остались: {sorted(fresh)}")
        for path in fresh:
            shutil.rmtree(path, ignore_errors=True)

    adapter = adapter_for("zcode")

    # чужая база sqlite: таблицы есть, session нет — понятная ошибка, без копии
    foreign = tmp_base / "foreign.sqlite"
    fc = sqlite3.connect(foreign)
    fc.execute("create table other (x int)")
    fc.commit()
    fc.close()
    try:
        adapter.open(str(foreign))
        check("№11: чужая база — AdapterError", False, "ошибки не было")
    except Exception as exc:
        check("№11: чужая база — AdapterError",
              type(exc).__name__ == "AdapterError", repr(exc))
    no_leak("№11: чужая база — папок в %TEMP% не осталось")

    # не база sqlite (текст в файле .sqlite) — то же
    notdb = tmp_base / "not-a-db.sqlite"
    notdb.write_text("это точно не база", encoding="utf-8")
    try:
        adapter.open(str(notdb))
        check("№11: не база — AdapterError", False, "ошибки не было")
    except Exception as exc:
        check("№11: не база — AdapterError",
              type(exc).__name__ == "AdapterError", repr(exc))
    no_leak("№11: не база — папок в %TEMP% не осталось")

    # файла нет (напрямую connect_ro: open() проверяет путь раньше)
    try:
        ze.connect_ro(tmp_base / "no-such.sqlite")
        check("№11: файла нет — AdapterError", False, "ошибки не было")
    except Exception as exc:
        check("№11: файла нет — AdapterError",
              type(exc).__name__ == "AdapterError", repr(exc))
    no_leak("№11: файла нет — папок в %TEMP% не осталось")

    # настоящая блокировка: база занята другим соединением — читается из
    # копии, close() адаптера папку убирает
    locked_db = tmp_base / "locked.sqlite"
    make = sqlite3.connect(locked_db)
    make.execute("create table session (id text primary key, title text, "
                 "directory text, time_created int, time_updated int, "
                 "time_deleted int, time_archived int, task_type text, "
                 "parent_id text, version text)")
    make.execute("insert into session values ('s1','занят','C:/x',1,2,"
                 "null,null,null,null,null)")
    make.commit()
    holder = sqlite3.connect(locked_db)
    holder.execute("begin exclusive")
    tmp = None
    try:
        con = adapter.open(str(locked_db))
        check("№11: занятая база — открылась из копии",
              bool(adapter._tmp_dirs), str(adapter._tmp_dirs))
        tmp = adapter._tmp_dirs[0] if adapter._tmp_dirs else None
        adapter.close(con)
    finally:
        holder.rollback()
        holder.close()
        make.close()
    check("№11: close() убрал папку копии",
          tmp is None or not Path(tmp).is_dir(), str(tmp))
    no_leak("№11: после close() новых папок нет")


def test_connect_ac(tmp_base: Path) -> None:
    """Шаг 1.4 (2.12b, KNOWN_BUGS bug10): не-база AutoClaw — понятная ошибка.

    Файл, который не база sqlite, при открытии в режиме AutoClaw даёт
    AdapterError «не база AutoClaw» (текст err_db_invalid на текущем
    языке движка), а не системный DatabaseError «file is not a database».
    Чужая база sqlite без work_sessions — та же AdapterError (так и было)."""
    print("_connect AutoClaw: не база / чужая база — AdapterError (№10)")
    import autoclaw_export as ec
    adapter = adapter_for("autoclaw")

    notdb = tmp_base / "not-a-db-ac.sqlite"
    notdb.write_text("это точно не база AutoClaw", encoding="utf-8")
    try:
        adapter.open(str(notdb))
        check("№10: не база — AdapterError", False, "ошибки не было")
    except Exception as exc:
        check("№10: не база — AdapterError",
              type(exc).__name__ == "AdapterError"
              and str(exc) == ec.t("err_db_invalid", lang="1", p=notdb),
              f"{type(exc).__name__}: {exc}")

    foreign = tmp_base / "foreign-ac.sqlite"
    fc = sqlite3.connect(foreign)
    fc.execute("create table other (x int)")
    fc.commit()
    fc.close()
    try:
        adapter.open(str(foreign))
        check("№10: чужая база без work_sessions — AdapterError",
              False, "ошибки не было")
    except Exception as exc:
        check("№10: чужая база без work_sessions — AdapterError",
              type(exc).__name__ == "AdapterError", repr(exc))


def test_err_lang_before_export() -> None:
    """bug15 (п.1.4-ж плана work_docs/work_plan.txt): до всякого экспорта
    сообщение «не база» — на языке интерфейса.

    Прямой вызов адаптера без экспорта: open(чужой файл, lang=...) —
    AdapterError с текстом на ЗАПРОШЕННОМ языке (ru/en/zh), а не по
    русской таблице и не по языку прошлого экспорта. AutoClaw — 2.16b,
    ZCode — 2.17b (у ZCode файл существует, но не база: err_db_invalid —
    путь connect_ro; «файл не найден» у обоих уже покрыт err_db_missing)."""
    print("№15: «не база» до экспорта — на языке интерфейса")
    import autoclaw_export as ec
    import zcode_export as ze
    from adapter import AdapterError

    foreign = "build/ExportChat.ico"
    checks = (
        ("1", "это не база AutoClaw"),
        ("2", "not an AutoClaw database"),
        ("3", "这不是 AutoClaw 数据库"),
    )
    for lang, marker in checks:
        try:
            ec.AutoClawAdapter().open(foreign, lang=lang)
            message = "ошибки не было"
        except AdapterError as exc:
            message = exc.message
        except TypeError as exc:
            message = f"TypeError: {exc}"
        check(f"№15: AutoClaw open(lang={lang!r}) — сообщение на языке",
              marker in message, message)

    # ZCode (2.17b): существующий файл не база — err_db_invalid движка
    notdb = "backend/labels.py"
    checks_zc = (
        ("1", "это не база ZCode"),
        ("2", "not a ZCode database"),
        ("3", "这不是 ZCode 数据库"),
    )
    for lang, marker in checks_zc:
        try:
            ze.ZCodeAdapter().open(notdb, lang=lang)
            message = "ошибки не было"
        except AdapterError as exc:
            message = exc.message
        except TypeError as exc:
            message = f"TypeError: {exc}"
        check(f"№15: ZCode open(lang={lang!r}) — сообщение на языке",
              marker in message, message)


def test_tool_limit_default() -> None:
    """Шаг 1.5 (2.12b, KNOWN_BUGS bug9): умолчание лимита инструментов — одно.

    С 2.15b (п.1.2 плана) у функций движка параметра tool_limit нет
    вовсе — второй источник исчез; умолчание живёт в ExportOptions
    (1000), а согласованность таблицы опций, GUI и config.DEFAULTS
    стережёт test_structure.check_options_table. Здесь: умолчание
    ExportOptions — 1000 и у рендеров нет отдельного параметра."""
    print("умолчание tool_limit — только ExportOptions, 1000 (№9)")
    import inspect
    import autoclaw_export as ec
    from adapter import ExportOptions
    check("№9: ExportOptions.tool_limit — 1000",
          ExportOptions().tool_limit == 1000,
          str(ExportOptions().tool_limit))
    for name in ("render_text", "render_json", "session_payload"):
        check(f"№9: {name} — параметра tool_limit нет",
              "tool_limit" not in inspect.signature(
                  getattr(ec, name)).parameters, "")


def test_fence_marker() -> None:
    """Шаг 2.1 (2.13b, KNOWN_BUGS bug1): чужая метка блока кода в тексте.

    Текст с поддельной служебной меткой «NUL+FENCE+номер+NUL» больше не
    даёт IndexError и не подставляет чужой блок кода: слово настоящей
    метки подбирается таким, чтобы такой метки в тексте не было;
    поддельная остаётся в тексте как есть."""
    print("md_to_text: поддельная метка блока кода (№1)")
    import textfmt

    def call(text: str) -> dict:
        """Вызов с перехватом: исключение тоже результат (как в золоте)."""
        try:
            return {"value": textfmt.md_to_text(text)}
        except Exception as exc:  # noqa: BLE001 - тип исключения и есть исход
            return {"error": type(exc).__name__}

    got = call("до \x00FENCE0\x00 после")
    check("№1: метка без блоков кода — без ошибки, метка в тексте",
          "error" not in got and "\x00FENCE0\x00" in got.get("value", ""),
          str(got))
    got = call("текст ```py\nX = 1\n``` середина \x00FENCE0\x00 конец")
    check("№1: настоящий блок один, чужой номер не подменяет его",
          "error" not in got and got.get("value", "").count("X = 1") == 1
          and "\x00FENCE0\x00" in got.get("value", ""),
          str(got))
    got = call("a \x00FENCE99\x00 b")
    check("№1: чужой номер вне диапазона — без ошибки",
          "error" not in got and "\x00FENCE99\x00" in got.get("value", ""),
          str(got))


def test_dates_utc() -> None:
    """Шаг 2.2 (2.13b, KNOWN_BUGS bug6): даты вне диапазона Windows — по UTC.

    Даты раньше 1970 и в далёком будущем, которые системная функция времени
    Windows не берёт (OSError — раньше экспорт падал у AutoClaw, а у ZCode
    время становилось пустым), считаются по UTC (допущение 5) и выдаются
    в тех же форматах: дата в имени файла (file_date_iso/file_date_ms),
    местное время AutoClaw (local_time), момент ZCode (textfmt.ms_to_dt).
    Мусор и переполнение — прежние заглушки (NO_DATE, None)."""
    print("даты вне диапазона Windows — по UTC (№6)")
    import filekit
    import textfmt
    from datetime import datetime, timezone
    import autoclaw_export as ec

    for iso, ymd, hm in (("1900-01-01T12:00:00Z", "1900-01-01", "12:00"),
                         ("5000-06-15T08:00:00Z", "5000-06-15", "08:00")):
        check(f"№6: file_date_iso {ymd[:4]} — дата по UTC",
              filekit.file_date_iso(iso) == ymd, filekit.file_date_iso(iso))
        y, m, d = ymd.split("-")
        check(f"№6: local_time {ymd[:4]} — тот же формат по UTC",
              ec.local_time(iso) == f"{d}.{m}.{y} {hm}", ec.local_time(iso))
    ms1900 = int(datetime(1900, 1, 1, 12, 0,
                          tzinfo=timezone.utc).timestamp() * 1000)
    dt = textfmt.ms_to_dt(ms1900)
    check("№6: ms_to_dt 1900 — момент по UTC, не None",
          dt is not None and (dt.year, dt.month, dt.day) == (1900, 1, 1),
          str(dt))
    check("№6: file_date_ms 1900 — дата по UTC",
          filekit.file_date_ms(ms1900) == "1900-01-01",
          filekit.file_date_ms(ms1900))
    check("№6: мусор и переполнение — прежние заглушки",
          textfmt.ms_to_dt(1e20) is None and textfmt.ms_to_dt("abc") is None
          and filekit.file_date_iso("мусор") == filekit.NO_DATE)


def test_reserved_names(tmp_base: Path) -> None:
    """Шаг 2.3 (2.13b, KNOWN_BUGS bug7): зарезервированные имена Windows.

    safe_filename добавляет «_» к зарезервированному стволу имени
    (CON, PRN, AUX, NUL, COM1-9, LPT1-9) — в любом регистре и с
    расширением (CON -> CON_, con.txt -> con_.txt); посторонние имена не
    трогаются (CONSOLE, COM2X, MyCON). Папка с таким именем после этого
    создаётся по-настоящему (CON и NUL: раньше папка «создавалась» без
    ошибки, но на диске её не было)."""
    print("safe_filename: зарезервированные имена Windows (№7)")
    import filekit

    reserved = ("CON", "con", "Con", "NUL", "nul", "PRN", "prn", "AUX",
                "aux", "COM1", "com1", "Com5", "LPT1", "lpt1", "LPT9")
    bad = [x for x in reserved if not filekit.safe_filename(x).startswith(
        filekit.safe_filename(x).rstrip("_") + "_")
        or filekit.safe_filename(x) != x + "_"]
    check("№7: reserved в любом регистре — «_» на конце",
          not bad, str([(x, filekit.safe_filename(x)) for x in bad]))
    ext_bad = [(x, filekit.safe_filename(x)) for x in
               ("CON.txt", "nul.md", "aux.dat", "com1.log")
               if filekit.safe_filename(x) !=
               x.split(".", 1)[0] + "_." + x.split(".", 1)[1]]
    check("№7: reserved с расширением — «_» перед точкой",
          not ext_bad, str(ext_bad))
    check("№7: посторонние имена не трогаются",
          filekit.safe_filename("CONSOLE") == "CONSOLE"
          and filekit.safe_filename("COM2X") == "COM2X"
          and filekit.safe_filename("MyCON") == "MyCON"
          and filekit.safe_filename("con2") == "con2")
    for x in ("CON", "NUL", "con.md"):
        folder = tmp_base / filekit.safe_filename(x)
        folder.mkdir(parents=True, exist_ok=True)
        check(f"№7: папка {x!r} создаётся по-настоящему",
              folder.is_dir(), str(folder))


def test_labels_13() -> None:
    """Шаг 3.2 (2.14b, KNOWN_BUGS bug13): «симв.» и «файл» — надписи.

    Единица размера в приписке обрезки — надпись chars_size на трёх
    языках («{n} симв.» / «{n} chars» / «{n} 个字符») — в chars_size и
    clip; тип вложения без расширения у AutoClaw — надпись file
    («файл»/«file»/«文件») — в file_kind и запасном имени файла."""
    print("«симв.» и «файл» — надписи на трёх языках (№13)")
    import textfmt
    import autoclaw_export as ec
    check("№13: clip en — «chars» в приписке",
          "6 chars" in textfmt.clip("abcdef", 3, "2"),
          textfmt.clip("abcdef", 3, "2"))
    check("№13: clip zh — «个字符» в приписке",
          "7 个字符" in textfmt.clip("абвгдеж", 3, "3"),
          textfmt.clip("абвгдеж", 3, "3"))
    # с 2.16b (п.1.4) язык — параметр file_kind, модульного LANG нет
    check("№13: file_kind без расширения — en «file»",
          ec.file_kind("README", lang="2") == "file",
          ec.file_kind("README", lang="2"))
    check("№13: file_kind zh — «文件»",
          ec.file_kind("README", lang="3") == "文件",
          ec.file_kind("README", lang="3"))
    try:
        got = (textfmt.chars_size("abc", "2"),
               textfmt.chars_size("абвг", "3"),
               textfmt.chars_size("abc", "1"))
    except TypeError:
        got = None
    check("№13: chars_size на трёх языках",
          got == ("3 chars", "4 个字符", "3 симв."), str(got))


def test_write_export_normalize(tmp_base: Path) -> None:
    """Шаг 3.4 (2.14b, KNOWN_BUGS bug2/bug3): концы строк и NUL при записи.

    write_export для md/txt приводит текст к канону решения 2: лишние CR
    перед LF дают один разрыв (\r\r\n -> CR-LF), одиночный CR — отдельная
    строка, NUL — видимый знак «␀»; при записи текстовый режим ставит
    CR-LF. JSON не трогается: эти символы записаны
    escape-последовательностями (допущение 1)."""
    print("write_export: концы строк и NUL (№2/№3)")
    import filekit
    out = tmp_base / "w"
    p = filekit.write_export(out / "a.md", "a\r\r\nb\rc\x00d\n", "md", False)
    raw = p.read_bytes().decode("utf-8")
    check("№2/№3: md — канон концов строк, NUL видимым знаком",
          raw == "a\r\nb\r\nc␀d\r\n", repr(raw))
    p = filekit.write_export(out / "b.txt", "a\r\r\nb\rc\x00d\n", "txt", False)
    raw = p.read_bytes().decode("utf-8")
    check("№2/№3: txt — то же", raw == "a\r\nb\r\nc␀d\r\n", repr(raw))
    p = filekit.write_export(out / "c.json", "a\r\r\nb\rc\x00d\n", "json",
                             False)
    raw = p.read_bytes().decode("utf-8")
    check("№2/№3: json не тронут",
          raw == "a\r\r\nb\rc\x00d\n".replace("\n", "\r\n"), repr(raw))


def test_html_format_224(tmp_base: Path) -> None:
    """S1 (2.24b), WT4 этап 2: html как формат экспорта — юниты.

    2.30b (WT26): у html СВОЯ колонка опций — _options_for миксина матрицы
    читает чекбоксы столбца html (прежде — столбца MD); при значениях,
    равных столбцу MD, поля те же, что прежде. Серая клетка («неприменимо»,
    grey_cell: BOM в json и html; 2.31b, WT24: список отложенных клеток
    PENDING_CELLS пуст — «Копировать файлы чата» обрабатывается во всех
    форматах) даёт в полях False; имена файлов (расширение из
    fmt, «-2» при занятом); запись html — без BOM и с каноном концов строк
    как у md; use_bom для html всегда False; EXPORT_FORMATS = FORMATS
    (html — и в ряду форматов, и в матрице опций)."""
    print("формат html: опции, имена, запись")
    import filekit
    from gui.options_matrix import OptionsMatrixMixin, PENDING_CELLS, grey_cell

    class _Var:
        """Стуб чекбокса матрицы: только .get() (как tk.BooleanVar)."""

        def __init__(self, value: bool) -> None:
            self._v = bool(value)

        def get(self) -> bool:
            return self._v

    class _StrVar:
        """Стуб строковой переменной (mode_var, tool_limit_var)."""

        def __init__(self, value: str) -> None:
            self._v = value

        def get(self) -> str:
            return self._v

    class _Stub:
        """Стуб окна: то, что _options_for читает (без Tk).

        _options_for поздним импортом берёт app.APP_VERSION — тесту
        достаточно, что модуль app импортируется (его импортирует и
        gui_selftest). 2.30b (WT26): четыре столбца — md (md_flags),
        html (html_flags; None — те же значения, что у md) и txt/json
        (всё выключено)."""

        def __init__(self, md_flags: dict, html_flags: dict | None = None,
                     mode: str = "zcode") -> None:
            html = md_flags if html_flags is None else html_flags
            self.opt_vars = {
                "md": {k: _Var(v) for k, v in md_flags.items()},
                "txt": {k: _Var(False) for k in md_flags},
                "json": {k: _Var(False) for k in md_flags},
                "html": {k: _Var(html[k]) for k in md_flags}}
            self.mode_var = _StrVar(mode)
            self.tool_limit_var = _StrVar("777")

        def _tool_limit_int(self) -> int:
            return 777

    md_flags = {"copy_files": False, "tools": True, "narration": False,
                "all_files": False, "bom": True, "ctx": True}
    stub = _Stub(md_flags)
    got_md = OptionsMatrixMixin._options_for(stub, "md")
    got_html = OptionsMatrixMixin._options_for(stub, "html")
    check("опции html при значениях столбца, равных MD, = опциям md (кроме "
          "bom): tools, narration, all_files, ctx, лимит, язык, версия",
          got_html["tools"] is True and got_html["context_view"] is True
          and got_html["narration"] is False
          and got_html["all_files"] is False
          and got_html["tool_limit"] == got_md["tool_limit"] == 777
          and got_html["lang"] == got_md["lang"]
          and got_html["app_version"] == got_md["app_version"],
          str(got_html))
    check("bom для html всегда False (BOM к HTML не относится)",
          got_html["bom"] is False and got_md["bom"] is True,
          str(got_html))
    check("EXPORT_FORMATS = FORMATS (2.30b, WT26: html — и в ряду "
          "форматов, и в матрице опций; прежде FORMATS + html)",
          config.EXPORT_FORMATS == config.FORMATS
          and config.FORMATS == ("md", "txt", "json", "html"),
          str(config.EXPORT_FORMATS))

    # --- 2.30b (WT26): у html свой набор флажков -------------------------
    # значения столбцов MD и HTML разные: каждый формат получает свои
    html_flags = {"copy_files": True, "tools": False, "narration": True,
                  "all_files": True, "bom": True, "ctx": False}
    stub2 = _Stub(md_flags, html_flags, mode="autoclaw")
    got_md2 = OptionsMatrixMixin._options_for(stub2, "md")
    got_html2 = OptionsMatrixMixin._options_for(stub2, "html")
    check("2.30b (WT26): при разных значениях в столбцах MD и HTML "
          "_options_for(\"html\") возвращает значения столбца HTML "
          "(tools, narration, all_files, ctx)",
          got_html2["tools"] is False and got_html2["narration"] is True
          and got_html2["all_files"] is True and got_html2["context_view"] is False
          and got_html2["tool_limit"] == got_md2["tool_limit"] == 777,
          str(got_html2))
    check("2.30b (WT26): столбец MD при этом не затронут значениями HTML "
          "(режим AutoClaw: ctx в md не передаётся — как прежде)",
          got_md2["tools"] is True and got_md2["narration"] is False
          and got_md2["all_files"] is False and got_md2["bom"] is True
          and got_md2["context_view"] is False, str(got_md2))
    check("2.30b (WT26): серая клетка — в полях False и при включённой "
          "переменной: bom в html; copy_files вне html",
          got_html2["bom"] is False
          and got_md2["copy_files"] is False
          and OptionsMatrixMixin._options_for(stub2, "txt")["copy_files"] is False
          and OptionsMatrixMixin._options_for(stub2, "json")["copy_files"] is False,
          str(got_md2))
    check("2.31b (WT24): «Копировать файлы чата» — свой флажок в каждом "
          "столбце (было: клетка html серая, PENDING_CELLS): значение "
          "столбца проходит в поля ExportOptions каждого формата, "
          "PENDING_CELLS пуст",
          PENDING_CELLS == frozenset()
          and got_html2["copy_files"] is True
          and got_md2["copy_files"] is False
          and OptionsMatrixMixin._options_for(stub2, "txt")["copy_files"]
          is False
          and OptionsMatrixMixin._options_for(stub2, "json")["copy_files"]
          is False
          and OptionsMatrixMixin._options_for(
              _Stub(dict(md_flags, copy_files=True)), "md")["copy_files"]
          is True
          and ExportOptions().copy_files is False,
          str(got_html2))
    all_cells = [(key, fmt) for key in config.OPTION_KEYS for fmt in config.FORMATS]
    grey = {cell for cell in all_cells if grey_cell(*cell)}
    check("2.31b (WT24): серые клетки — ровно «неприменимые» по графу "
          "«формат»: BOM × JSON/HTML (было: + copy_files × все форматы — "
          "клетка убрана из PENDING_CELLS)",
          grey == {("bom", "json"), ("bom", "html")}
          and len(all_cells) == 24
          and not grey_cell("copy_files", "md")
          and not grey_cell("copy_files", "txt")
          and not grey_cell("copy_files", "json")
          and not grey_cell("copy_files", "html")
          and not grey_cell("tools", "html") and not grey_cell("ctx", "html")
          and not grey_cell("all_files", "md") and not grey_cell("bom", "md"),
          str(sorted(grey)))

    # имена файлов: расширение из fmt, «-2» при занятом имени (как у md)
    row = {"title": "Чат про <тест>", "time_created": 1793750400000}
    name = filekit.build_filename(row, "html", prefix="ZC-",
                                  date_key="time_created",
                                  date_of=filekit.file_date_ms)
    check("имя файла html — расширение из формата",
          name == "ZC-2026-11-04 Чат про _тест_.html", name)
    used = set()
    first = filekit.build_filename(row, "html", used, prefix="ZC-",
                                   date_key="time_created",
                                   date_of=filekit.file_date_ms)
    second = filekit.build_filename(row, "html", used, prefix="ZC-",
                                    date_key="time_created",
                                    date_of=filekit.file_date_ms)
    check("имя файла html — «-2» при занятом (общее множество пака)",
          first == name and second == "ZC-2026-11-04 Чат про _тест_-2.html",
          f"{first} / {second}")

    # запись html: без BOM, канон концов строк как у md (bug2/bug3)
    out = tmp_base / "w_html"
    p = filekit.write_export(out / "c.html", "a\r\r\nb\rc\x00d\n", "html",
                             True)
    raw = p.read_bytes()
    check("запись html — без BOM, канон концов строк и NUL как у md",
          raw[:3] != b"\xef\xbb\xbf"
          and raw.decode("utf-8") == "a\r\nb\r\nc␀d\r\n",
          repr(raw[:20]))
    check("use_bom: html никогда, json никогда, md/txt по флагу",
          filekit.use_bom("html", True) is False
          and filekit.use_bom("json", True) is False
          and filekit.use_bom("md", True) is True
          and filekit.use_bom("md", False) is False, "")


def test_context_tokens_17() -> None:
    """bug17: «Контекст чата» ZCode — вход + выход ПОСЛЕДНЕГО основного хода
    (query_source='main_turn'), как в индикаторе ZCode. Служебный запрос
    (например, генерация названия чата), даже самый свежий по времени,
    контекст не меняет. То же число — в графе «Ток» списка и в
    context_tokens JSON. Основных ходов нет — контекста нет вовсе
    (ошибка bug17: брался последний любой строки). «Всего израсходовано» —
    сумма по всем запросам, включая служебные, как прежде."""
    import zcode_export as ze
    real_catalog = ze.catalog_path     # учебная база без тарифа: окно как без каталога
    ze.catalog_path = lambda: None
    tmp = Path(tempfile.mkdtemp(prefix="z5_units_17_"))
    con = zcon = None  # bug42: закрыть до уборки (в finally)
    try:
        db = tmp / "ctx17.sqlite"
        con = sqlite3.connect(db)
        con.executescript("""
            create table session (id text primary key, title text,
                directory text, time_created int, time_updated int,
                time_deleted int, time_archived int, task_type text,
                parent_id text, version text);
            create table message (id text primary key, session_id text,
                sequence int, data text, time_created int);
            create table part (message_id text, sequence int, data text);
            create table session_purge (session_id text primary key,
                state text);
            create table model_usage (id text primary key, session_id text,
                input_tokens int, started_at int, assistant_message_id text,
                model_id text, variant text, agent text, duration_ms int,
                provider_total_tokens int, computed_total_tokens int,
                query_source text, output_tokens int);
        """)
        # sA: два основных хода, затем служебный запрос (название чата) —
        # самый свежий по времени (как в ошибке bug17: 308 вместо 432 611)
        con.executemany(
            "insert into model_usage values (?,?,?,?,?,?,?,?,?,?,?,?,?)", [
            ("mu1", "sA", 100, 10, None, "GLM-5.3", "max", "zcode-agent",
             2100, 1000, 1000, "main_turn", 30),
            ("mu2", "sA", 431464, 20, None, "GLM-5.3", "max", "zcode-agent",
             2100, 2000, 2000, "main_turn", 1147),
            ("mu3", "sA", 308, 30, None, "GLM-5.3", "max", "zcode-agent",
             2100, 3000, 3000, "session_title", 8),
            # sB: только служебный запрос — основных ходов нет вовсе
            ("mu4", "sB", 308, 40, None, "GLM-5.3", "max", "zcode-agent",
             2100, 4000, 4000, "session_title", 8),
        ])
        con.executemany("insert into session values (?,?,?,?,?,?,?,?,?,?)", [
            ("sA", "контекст", "C:/x", 1, 2, None, None, "interactive",
             None, "9.9.9"),
            ("sB", "без основных", "C:/x", 1, 3, None, None, "interactive",
             None, "9.9.9"),
        ])
        con.executemany("insert into message values (?,?,?,?,?)", [
            ("m1", "sA", 1, json.dumps({"role": "user"}), 1),
            ("a1", "sA", 2, json.dumps({"role": "assistant"}), 2),
            ("m2", "sB", 1, json.dumps({"role": "user"}), 1),
            ("a2", "sB", 2, json.dumps({"role": "assistant"}), 2),
        ])
        con.executemany("insert into part values (?,?,?)", [
            ("m1", 1, json.dumps({"type": "text", "text": "запрос"})),
            ("a1", 1, json.dumps({"type": "text", "text": "ответ"})),
            ("m2", 1, json.dumps({"type": "text", "text": "запрос-2"})),
            ("a2", 1, json.dumps({"type": "text", "text": "ответ-2"})),
        ])
        con.commit()
        # прямой вызов: контекст = вход + выход последнего основного хода
        usage = ze.usage_tokens(con)
        check("№17: usage_tokens — вход+выход последнего основного хода",
              usage.get("sA") == 431464 + 1147, str(usage))
        check("№17: usage_tokens — нет основного хода → сессии в словаре нет",
              "sB" not in usage, str(usage))
        st = ze.token_stats_zc(con, "sA").get("sA") or {}
        check("№17: token_stats_zc — контекст и модель основного хода",
              st.get("context") == 431464 + 1147
              and st.get("model") == "GLM-5.3", str(st))
        check("№17: total_spent — сумма по всем запросам (вкл. служебные)",
              st.get("total_spent") == 1000 + 2000 + 3000, str(st))
        lines = ze.token_header_lines(st, lang="1")
        check("№17: шапка «Контекст чата: 432 611 токенов (43.3%/1М)»",
              lines == ["Контекст чата: 432 611 токенов (43.3%/1М)",
                        "Всего израсходовано: 6 000 токенов"], str(lines))
        st_b = ze.token_stats_zc(con, "sB").get("sB") or {}
        check("№17: нет основного хода — контекст пуст, расход считается",
              st_b.get("context") is None and st_b.get("total_spent") == 4000,
              str(st_b))
        check("№17: шапка без контекста — только «Всего израсходовано»",
              ze.token_header_lines(st_b, lang="1") ==
              ["Всего израсходовано: 4 000 токенов"],
              str(ze.token_header_lines(st_b, lang="1")))
        # через адаптер: графа «Ток» списка и context_tokens в JSON
        ad = adapter_for("zcode")
        zcon = ad.open(db)
        rows = {r["id"]: r for r in ad.list_chats(zcon)}
        check("№17: графа «Ток» списка = контексту шапки",
              rows["sA"].get("tokens") == 432611
              and rows["sB"].get("tokens") is None,
              str((rows["sA"].get("tokens"), rows["sB"].get("tokens"))))
        res = ad.export_chat(zcon, "sA", tmp,
                             ExportOptions(fmt="json", lang="1"))
        payload = json.loads(
            Path(res["path"]).read_text(encoding="utf-8-sig"))
        check("№17: context_tokens в JSON — то же число",
              payload["session"].get("context_tokens") == 432611,
              str(payload["session"].get("context_tokens")))
        res_m = ad.export_chat(zcon, "sA", tmp,
                               ExportOptions(fmt="md", lang="1"))
        md = Path(res_m["path"]).read_text(encoding="utf-8-sig")
        check("№17: «Контекст чата» в md — вход+выход, доля по модели хода",
              "Контекст чата: 432 611 токенов (43.3%/1М)" in md, md[:300])
        res_b = ad.export_chat(zcon, "sB", tmp,
                               ExportOptions(fmt="md", lang="1"))
        md_b = Path(res_b["path"]).read_text(encoding="utf-8-sig")
        check("№17: нет основного хода — строки контекста в md нет",
              "Контекст чата" not in md_b, md_b[:300])
    finally:
        if zcon is not None:  # ad определён вместе с zcon
            ad.close(zcon)
        if con is not None:
            con.close()
        shutil.rmtree(tmp, ignore_errors=True)
        ze.catalog_path = real_catalog


def test_repeated_you_18() -> None:
    """bug18: в Markdown подряд идущие запросы пользователя («Вы») —
    крупный заголовок только при смене автора; повтор того же автора —
    мелкая строка с номером: **2. Вы — дата**. Ответ модели меняет
    автора — следующий «Вы» снова крупный. Правило единое для обеих
    систем; TXT и JSON не меняются (в txt крупные/мелкие не различаются).
    Правило ответов (md_answer: повтор той же модели — мелкой строкой)
    не меняется."""
    import turns as turns_mod
    import zcode_export as ze
    import autoclaw_export as ec

    def session_row(engine: str) -> sqlite3.Row:
        cols = {"autoclaw": ("session_id", "title", "deleted_at",
                             "archived_at", "created_at", "updated_at"),
                "zcode": ("id", "title", "directory", "time_created",
                          "time_updated")}[engine]
        con = sqlite3.connect(":memory:")
        con.row_factory = sqlite3.Row
        con.execute("create table s ({})".format(", ".join(cols)))
        con.execute("insert into s values ({})".format(", ".join("?" * len(cols))),
                    {"autoclaw": ["s", "заголовок", None, None, None, None],
                     "zcode": ["s", "заголовок", "C:/x", 1000, 2000]}[engine])
        row = con.execute("select * from s").fetchone()
        con.close()
        return row

    def md(engine: str, turns: list) -> str:
        mod = {"autoclaw": ec, "zcode": ze}[engine]
        return mod.render_markdown(session_row(engine), turns,
                                   options=ExportOptions(fmt="md", lang="1"))

    def heads(text: str) -> list[str]:
        return [line for line in text.splitlines()
                if line.startswith(("###", "**")) and (
                    "Вы" in line or "GLM" in line)]

    # два запроса подряд — второй мелким с номером
    two = [turns_mod.ZcTurn(request="первый", request_at=1000),
           turns_mod.ZcTurn(request="второй", request_at=2000)]
    md_z = md("zcode", two)
    check("№18: ZCode — первый «Вы» крупный, повтор мелким с номером",
          "### 1. Вы — " in md_z and "**2. Вы — " in md_z
          and "### 2. Вы" not in md_z, str(heads(md_z)))
    three = two + [turns_mod.ZcTurn(request="третий", request_at=3000)]
    md_z3 = md("zcode", three)
    check("№18: ZCode — третий подряд тоже мелким (**3. Вы)",
          "**3. Вы — " in md_z3 and "### 3. Вы" not in md_z3,
          str(heads(md_z3)))
    # ответ модели меняет автора — следующий «Вы» снова крупный
    with_answer = [turns_mod.ZcTurn(request="первый", request_at=1000,
                                    answers=[turns_mod.ZcAnswer(text="ответ",
                                                               at=1500)],
                                    model="GLM-5.3"),
                   turns_mod.ZcTurn(request="второй", request_at=2000)]
    md_za = md("zcode", with_answer)
    check("№18: ZCode — после ответа модели «Вы» снова крупный",
          "### GLM-5.3" in md_za and "### 2. Вы — " in md_za
          and "**2. Вы" not in md_za, str(heads(md_za)))
    # AutoClaw — то же правило
    two_ac = [turns_mod.Turn(request="первый",
                             request_at="2026-01-01T10:00:00Z"),
              turns_mod.Turn(request="второй",
                             request_at="2026-01-01T11:00:00Z")]
    md_a = md("autoclaw", two_ac)
    check("№18: AutoClaw — повтор «Вы» мелким с номером",
          "### 1. Вы — " in md_a and "**2. Вы — " in md_a
          and "### 2. Вы" not in md_a, str(heads(md_a)))
    # TXT и JSON не меняются: оба хода заголовками, в JSON заголовков нет
    mod = adapter_for("zcode")  # только чтобы взять render_text движка
    txt = ze.render_text(session_row("zcode"), two,
                         options=ExportOptions(fmt="txt", lang="1"))
    check("№18: txt не меняется — оба хода строками «[N] ВЫ»",
          "[1] ВЫ" in txt and "[2] ВЫ" in txt, txt[:200])
    payload = ze.session_payload(session_row("zcode"), two,
                                 options=ExportOptions(fmt="json", lang="1"))
    check("№18: json не меняется — заголовков в payload нет",
          all("###" not in json.dumps(t, ensure_ascii=False)
              for t in payload["turns"]), "")


def test_service_inserts_24() -> None:
    """Карточка «служебные вставки ZCode» (2.19b): ::code-comment{…},
    ::zcode-file-citation{…}, ::visualize{…} в тексте ответа. Флажок
    «Добавлять вызов инструментов» сброшен — вместо вставок краткие
    строки на языке экспорта: серия комментариев к коду — одной строкой
    «Комментарии к коду (N): файл:start–end; …», ссылка на файл —
    «Файл: путь», интерактивный блок — «Интерактивный блок: путь».
    Флажок поднят — дословно, как прежде. В TXT распознавание до
    превращения в текст: путь с «__init__» не портится. В блоках кода
    вставки не распознаются. JSON не трогается."""
    import textfmt
    if not hasattr(textfmt, "service_md"):
        check("2.4: функции вставок textfmt есть", False, "service_md нет")
        return
    check("2.4: функции вставок textfmt есть", True)

    cc1 = ('::code-comment{title="[P2] Х" body="текст" '
           'file="src/app/__init__.py" start=1180 end=1182 priority=2}')
    cc2 = ('::code-comment{title="[P1] Y" body="другой" '
           'file="src/other.py" start=5 end=5 priority=1}')
    cite = '::zcode-file-citation{path="docs/guide.md"}'
    vis = '::visualize{path="diag.flow"}'
    text = f"до вставок\n\n{cc1}\n{cc2}\n\nсередина\n\n{cite}\n\n{vis}\n\nпосле"

    # md, флажок сброшен: вставки заменены краткими строками, остальное
    # дословно
    out = textfmt.service_md(text, brief=True, lang="1")
    check("2.4: md — серия код-комментариев одной строкой",
          "\nКомментарии к коду (2): src/app/__init__.py:1180–1182; "
          "src/other.py:5\n" in out, out[:300])
    check("2.4: md — «Файл: путь» и «Интерактивный блок: путь»",
          "\nФайл: docs/guide.md\n" in out
          and "\nИнтерактивный блок: diag.flow\n" in out, out)
    check("2.4: md — остальной текст дословно",
          out.startswith("до вставок") and "середина" in out
          and out.endswith("после") and "::code-comment" not in out
          and "::zcode-file-citation" not in out and "::visualize" not in out,
          out[:200])
    # флажок поднят — дословно
    check("2.4: md с флажком — дословно, как прежде",
          textfmt.service_md(text, brief=False, lang="1") == text, "")
    # en
    out_en = textfmt.service_md(f"{cc1}\n{cite}\n{vis}", brief=True, lang="2")
    check("2.4: en — Code comments / File / Interactive block",
          "Code comments (1): src/app/__init__.py:1180–1182\n" in out_en
          and "\nFile: docs/guide.md" in out_en
          and "\nInteractive block: diag.flow" in out_en, out_en)
    # zh
    out_zh = textfmt.service_md(f"{cc2}\n{vis}", brief=True, lang="3")
    check("2.4: zh — надписи переведены",
          "代码注释（1）：" in out_zh and "交互式块：diag.flow" in out_zh, out_zh)
    # txt: распознавание до превращения в текст — путь с __init__ цел;
    # разметка остального текста снята
    md_body = ("параграф с **жирным**\n\n" + cc1
               + '\n\n```python\n::code-comment{title="в коде"}\n```\n')
    out_txt = textfmt.service_txt(md_body, brief=True, lang="1")
    check("2.4: txt — краткая строка с целым __init__.py:1180–1182",
          "Комментарии к коду (1): src/app/__init__.py:1180–1182" in out_txt,
          out_txt)
    check("2.4: txt — разметка снята, вставка в блоке кода дословна",
          "жирным" in out_txt and "**" not in out_txt
          and '::code-comment{title="в коде"}' in out_txt, out_txt)
    # без вставок — байт-в-байт прежний путь
    plain = "просто **текст**\n\nвторой абзац"
    check("2.4: txt без вставок — как md_to_text",
          textfmt.service_txt(plain, brief=True, lang="1")
          == textfmt.md_to_text(plain), "")
    # битая вставка (нет file / нет path) — проходит дословно
    broken = '::code-comment{title="без файла"}\n\n::zcode-file-citation{}'
    out_b = textfmt.service_md(broken, brief=True, lang="1")
    check("2.4: битая вставка — дословно",
          out_b == broken, out_b)
    # рендер: ответ со вставками, флажок сброшен/поднят (каркас общий)
    import turns as turns_mod
    import zcode_export as ze

    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.execute("create table s (id, title, directory, time_created, "
                "time_updated)")
    con.execute("insert into s values ('s','заголовок','C:/x',1000,2000)")
    row = con.execute("select * from s").fetchone()
    con.close()
    turns_ = [turns_mod.ZcTurn(request="запрос", request_at=1000,
                               answers=[turns_mod.ZcAnswer(
                                   text=f"ответ\n\n{cc1}", at=1500)])]
    md_off = ze.render_markdown(row, turns_,
                                options=ExportOptions(fmt="md", lang="1"))
    check("2.4: рендер md, флажок сброшен — краткая строка в ответе",
          "Комментарии к коду (1): src/app/__init__.py:1180–1182" in md_off
          and "::code-comment" not in md_off, md_off[-300:])
    md_on = ze.render_markdown(
        row, turns_, options=ExportOptions(fmt="md", lang="1", tools=True))
    check("2.4: рендер md, флажок поднят — вставка дословно",
          cc1 in md_on, md_on[-300:])


def test_model_windows_26() -> None:
    """Карточка 9 копилки (2.19b): glm-5.4 в карте окон MODEL_WINDOWS
    (ключ — model_id в нижнем регистре; в базе «GLM-5.4»). Окно — как у
    GLM-5.3 (документация BigModel называет только «1M», числа нет —
    1 000 000 оставлено, как прежде). Доля «%/1М» считается по модели
    последнего основного хода."""
    import zcode_export as ze
    check("2.6: MODEL_WINDOWS — glm-5.4 есть, окно как у glm-5.3",
          ze.MODEL_WINDOWS.get("glm-5.4")
          == ze.MODEL_WINDOWS.get("glm-5.3") == 1_000_000,
          str(ze.MODEL_WINDOWS))
    check("2.6: MODEL_WINDOWS — glm-5.3-flash на месте",
          ze.MODEL_WINDOWS.get("glm-5.3-flash") == 1_000_000,
          str(ze.MODEL_WINDOWS))
    lines = ze.token_header_lines({"context": 500_000, "model": "GLM-5.4"},
                                  lang="1")
    check("2.6: доля «%/1М» по модели GLM-5.4",
          lines == ["Контекст чата: 500 000 токенов (50.0%/1М)"],
          str(lines))


def test_json_comments_32() -> None:
    """Карточка «комментарии в конфигах» (3.2 задания C, 2.20b): .cfg —
    JSON с комментариями как в VS Code — «// текст» до конца строки,
    целой строкой или в конце строки; внутри кавычек не действует
    (адреса «https://…» не страдают); экранированные кавычки внутри
    строк учитываются. Одна общая функция config.strip_json_comments
    перед чтением JSON — config.load, i18n.load_external,
    db_profiles.load и строгая проверка файла в app. Заводские
    языковые файлы — с шапкой-инструкцией переводчику на языке файла.
    Предостережение (в докстринге): ExportChat.cfg программа
    перезаписывает при каждом сохранении — комментарии в нём пропадут."""
    if not hasattr(config, "strip_json_comments"):
        check("3.2: strip_json_comments есть", False, "функции нет")
        return
    check("3.2: strip_json_comments есть", True)
    strip = config.strip_json_comments
    check("3.2: комментарий целой строкой (перевод строки остаётся)",
          strip('// привет\n{"a": 1}\n') == '\n{"a": 1}\n',
          repr(strip('// привет\n{"a": 1}\n')))
    check("3.2: комментарий в конце строки",
          strip('{"a": 1} // хвост\n') == '{"a": 1} \n',
          repr(strip('{"a": 1} // хвост\n')))
    check("3.2: адрес с // внутри кавычек не тронут",
          strip('{"u": "https://vmgames.com"}') == '{"u": "https://vmgames.com"}',
          repr(strip('{"u": "https://vmgames.com"}')))
    check("3.2: экранированные кавычки внутри строки",
          strip('{"t": "он сказал \\"// стоп\\" и ушёл"} // коммент')
          == '{"t": "он сказал \\"// стоп\\" и ушёл"} ',
          repr(strip('{"t": "он сказал \\"// стоп\\" и ушёл"} // коммент')))
    check("3.2: комментарий в самом конце файла (без перевода строки)",
          strip('{"a": 1} // финал') == '{"a": 1} ',
          repr(strip('{"a": 1} // финал')))
    check("3.2: слэш не commentaire (не //)",
          strip('{"p": "a/b"}') == '{"p": "a/b"}',
          repr(strip('{"p": "a/b"}')))
    # интеграция: db_profiles.cfg с комментариями читается как валидный
    cfg_dir = Path(tempfile.mkdtemp(prefix="z5_units_32_"))
    try:
        os.environ["EXPORTCHAT_CONFIG_DIR"] = str(cfg_dir)
        path = cfg_dir / "db_profiles.cfg"
        profiles, note = db_profiles.load()
        doc = json.loads(path.read_text(encoding="utf-8-sig"))
        doc["_about"] = "мои пути с комментарием"
        path.write_text(
            "// мои пути: %APPDATA% может смениться\n"
            + json.dumps(doc, ensure_ascii=False, indent=2)
            + "\n// конец\n", encoding="utf-8-sig")
        profiles, note = db_profiles.load()
        check("3.2: db_profiles.cfg с комментариями — валиден",
              note is None and profiles["autoclaw"]["paths"]
              == db_profiles.DEFAULT_PROFILES["autoclaw"]["paths"],
              str(note))
        # языковой файл с комментариями — читается (2.32b, bug59: файл
        # формата 3; комментарии «// …» допустимы; прежде — две служебные
        # строки сборок 2.25b–2.26b, состояние «старый»)
        lang_path = cfg_dir / "lang.1"
        lang_path.write_text(
            '// мой перевод' + chr(10)
            + '{ "_version": 3, "lang_name": "ru", '
              '"search": "Мой поиск" } // перекрытие' + chr(10),
            encoding="utf-8-sig")
        state, name, data = i18n.read_slot("1")
        check("3.2: lang-файл с комментариями — читается, перекрытие",
              state == "новый" and name == "ru" and data is not None
              and data.get("search") == "Мой поиск",
              f"state={state} name={name} data={data}")
        lang_path.write_text(
            "1" + chr(10) + "ru" + chr(10) + "// мой перевод" + chr(10)
            + '{ "search": "Мой поиск" }' + chr(10), encoding="utf-8-sig")
        state, name, data = i18n.read_slot("1")
        check("2.32b (bug59): lang-файл двухстрочного формата с "
              "комментариями — битый (старых форматов больше нет)",
              state == "битый" and name == "" and data is None,
              f"state={state} name={name} data={data}")
    finally:
        os.environ.pop("EXPORTCHAT_CONFIG_DIR", None)
        shutil.rmtree(cfg_dir, ignore_errors=True)
    # WT20: заводской языковой файл — JSON нового формата (2.28b: версия 2)
    for num in i18n.LANG_SLOTS:
        text = i18n.factory_text(num)
        check(f"3.2/WT20: заводской lang.{num} — «_version»: "
              f"{i18n.FILE_FORMAT}, заводское имя «{i18n.SLOT_SHORT[num]}»",
              text.startswith("{")
              and f'"_version": {i18n.FILE_FORMAT}' in text
              and f'"lang_name": "{i18n.SLOT_SHORT[num]}"' in text,
              text[:60])


def test_quiet_places_s1(tmp_base: Path) -> None:
    """S1 (2.22b), «тихие места» паспорта данных — предупреждение вместо
    молчания. Шесть случаев на учебных базах: ZCode без таблицы
    model_usage; без колонки time_deleted; с незнакомым типом части;
    с незнакомым значением task_type; с непрочитываемым индексом;
    AutoClaw без work_runs. Для каждого: список несёт предупреждение
    (кортеж), экспорт md/txt/json на трёх языках содержит текст по
    ключу warn_* («⚠ …» в md/txt, поле warnings в json). Нормальная
    учебная база — предупреждений нет, файлы без «⚠» и «warnings».
    До правки — красные (S1)."""
    import zcode_export as ze
    import autoclaw_export as ae
    import textfmt  # 2.30b (WT30): длинное предупреждение в txt переносится
    from labels import dedupe_warnings, warning_text  # noqa: F401

    tmp = Path(tempfile.mkdtemp(prefix="z5_units_s1_"))
    try:
        # --- учебные базы -------------------------------------------------
        ZC_SCHEMA_FULL = """
            create table session (id text primary key, title text,
                directory text, time_created int, time_updated int,
                time_deleted int, time_archived int, task_type text,
                parent_id text, version text);
            create table message (id text primary key, session_id text,
                sequence int, data text, time_created int);
            create table part (message_id text, sequence int, data text);
            create table session_purge (session_id text primary key,
                state text);
            create table model_usage (id text primary key, session_id text,
                input_tokens int, started_at int, assistant_message_id text,
                model_id text, variant text, agent text, duration_ms int,
                provider_total_tokens int, computed_total_tokens int,
                query_source text, output_tokens int);
        """
        ZC_SCHEMA_NO_DEL = """
            create table session (id text primary key, title text,
                directory text, time_created int, time_updated int,
                task_type text, parent_id text, version text);
            create table message (id text primary key, session_id text,
                sequence int, data text, time_created int);
            create table part (message_id text, sequence int, data text);
            create table session_purge (session_id text primary key,
                state text);
            create table model_usage (id text primary key, session_id text,
                input_tokens int, started_at int, assistant_message_id text,
                model_id text, variant text, agent text, duration_ms int,
                provider_total_tokens int, computed_total_tokens int,
                query_source text, output_tokens int);
        """

        def make_zc(name: str, schema: str, *, weird_part: bool = False,
                    weird_type: bool = False) -> Path:
            db = tmp / name
            con = sqlite3.connect(db)
            con.executescript(schema)
            task_type = "future_kind" if weird_type else "interactive"
            session_cols = (9 if "time_deleted" in schema else 7)
            row = ["s1", "чат", "C:/x", 1, 2]
            if session_cols == 9:
                row += [None, None]
            row += [task_type, None, "9.9.9"]
            con.execute(
                f"insert into session values ({','.join('?' * len(row))})",
                row)
            con.executemany("insert into message values (?,?,?,?,?)", [
                ("m1", "s1", 1, json.dumps({"role": "user"}), 1),
                ("a1", "s1", 2, json.dumps({"role": "assistant"}), 2),
            ])
            parts = [
                ("m1", 1, json.dumps({"type": "text", "text": "запрос"})),
                ("a1", 1, json.dumps({"type": "text", "text": "ответ"})),
            ]
            if weird_part:
                parts.append(
                    ("a1", 2, json.dumps({"type": "future_thing", "x": 1})))
            con.executemany("insert into part values (?,?,?)", parts)
            if "model_usage" in schema:
                con.execute(
                    "insert into model_usage values "
                    "(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    ("mu1", "s1", 100, 10, "a1", "GLM-5.3", "max",
                     "zcode-agent", 2100, 1000, 1000, "main_turn", 30))
            con.commit()
            con.close()
            return db

        def make_index(path: Path) -> Path:
            con = sqlite3.connect(path)
            con.executescript("""
                create table projects (project_id text primary key,
                    name text, deleted int default 0);
                create table tasks (workspace_key text, task_id text,
                    project_id text, deleted int default 0,
                    archived int default 0, updated_at int);
                create table project_roots (project_id text,
                    root_path text, position int, is_primary int);
                create table automations (id text primary key, name text);
                create table automation_runs (id text primary key,
                    session_id text);
                create table off_peak_tasks (id text primary key,
                    session_id text);
            """)
            con.commit()
            con.close()
            return path

        idx = make_index(tmp / "idx_ok.sqlite")
        garbage = tmp / "idx_bad.sqlite"
        garbage.write_bytes(b"\x00not a sqlite database")

        def texts_of(key: str, engine_t, **fields) -> dict:
            return {lang: [engine_t(key, lang=lang, **fields)]
                    for lang in ("1", "2", "3")}

        def check_exports(ad, con, tag: str, texts: dict,
                          index: str | None = None) -> None:
            """Экспорт md/txt/json на трёх языках: «⚠ текст» на месте,
            в json — поле warnings с тем же текстом."""
            for fmt in ("md", "txt", "json"):
                for lang in ("1", "2", "3"):
                    res = ad.export_chat(con, "s1", tmp,
                                         ExportOptions(fmt=fmt, lang=lang),
                                         index)
                    body = Path(res["path"]).read_text(encoding="utf-8-sig")
                    for text in texts[lang]:
                        if fmt == "json":
                            payload = json.loads(body)
                            check(f"S1 {tag}: json/{lang} — warnings с текстом",
                                  text in (payload.get("warnings") or []),
                                  str(payload.get("warnings")))
                        else:
                            # 2.30b (WT30): в txt строка длиннее 120 литер
                            # переносится — длинное предупреждение ждём в
                            # перенесённом виде (в md строка цела, как было)
                            want = f"⚠ {text}"
                            if fmt == "txt":
                                want = textfmt.wrap_txt(want)
                            check(f"S1 {tag}: {fmt}/{lang} — «⚠ текст» в шапке",
                                  want in body, body[:200])

        # --- нормальная база: предупреждений нет, файлы без изменений ----
        db_ok = make_zc("ok.sqlite", ZC_SCHEMA_FULL)
        adz = adapter_for("zcode")
        conz = adz.open(db_ok)
        adz.list_chats(conz, index_db=str(idx))
        warns_ok = dedupe_warnings(getattr(adz, "warnings", []))
        check("S1: нормальная база — список без предупреждений",
              warns_ok == [], str(warns_ok))
        res = adz.export_chat(conz, "s1", tmp, ExportOptions(fmt="json",
                                                             lang="1"), idx)
        payload = json.loads(Path(res["path"]).read_text(encoding="utf-8-sig"))
        check("S1: нормальная база — в json нет warnings",
              "warnings" not in payload, str(payload.get("warnings")))
        res = adz.export_chat(conz, "s1", tmp, ExportOptions(fmt="md",
                                                             lang="1"), idx)
        md_ok = Path(res["path"]).read_text(encoding="utf-8-sig")
        check("S1: нормальная база — в md нет «⚠»", "⚠" not in md_ok,
              md_ok[:200])
        adz.close(conz)

        db_ac_ok = tmp / "ac_ok.sqlite"
        con = sqlite3.connect(db_ac_ok)
        con.executescript("""
            create table work_sessions (session_id text primary key,
                title text, created_at text, updated_at text,
                deleted_at text, workspace_id text, archived_at text);
            create table work_workspaces (workspace_id text primary key,
                display_name text, is_default int);
            create table neutral_session_entries (session_id text,
                session_seq int, entry_type text, payload text,
                committed_at text);
            create table governed_tool_artifacts (artifact_id text
                primary key, session_id text, tool_call_id text,
                tool_id text, display_name text, source_path text,
                media_type text, byte_length int, created_at text,
                artifact_presentation text);
            create table work_runs (session_id text, status text,
                created_at text, usage_json text);
        """)
        con.execute("insert into work_sessions values "
                    "('a1', 'чат AC', '2026-01-01T10:00:00Z', "
                    "'2026-01-01T10:01:00Z', NULL, NULL, NULL)")
        con.executemany("insert into neutral_session_entries values "
                        "(?,?,?,?,?)", [
            ("a1", 1, "request", json.dumps({"data": {
                "effectivePrompt": "запрос"}}), "2026-01-01T10:00:00Z"),
            ("a1", 2, "answer", json.dumps({"data": {
                "text": "ответ", "model": {"model": "zai_auto"}}}),
             "2026-01-01T10:00:01Z"),
        ])
        con.commit()
        con.close()
        adac = adapter_for("autoclaw")
        conac = adac.open(db_ac_ok)
        adac.list_chats(conac)
        warns_ac = dedupe_warnings(getattr(adac, "warnings", []))
        check("S1: нормальная база AutoClaw — без предупреждений",
              warns_ac == [], str(warns_ac))
        adac.close(conac)

        # --- случай 1: ZCode без таблицы model_usage ----------------------
        db = make_zc("no_mu.sqlite", ZC_SCHEMA_FULL.replace(
            "create table model_usage (id text primary key, session_id text,\n"
            "                input_tokens int, started_at int, assistant_message_id text,\n"
            "                model_id text, variant text, agent text, duration_ms int,\n"
            "                provider_total_tokens int, computed_total_tokens int,\n"
            "                query_source text, output_tokens int);", ""))
        adz = adapter_for("zcode")
        conz = adz.open(db)
        adz.list_chats(conz, index_db=str(idx))
        warns = dedupe_warnings(getattr(adz, "warnings", []))
        check("S1: без model_usage — список: предупреждение таблицы",
              ("table", "model_usage") in warns, str(warns))
        check_exports(adz, conz, "без model_usage",
                      texts_of("warn_no_table", ze.t, name="model_usage"),
                      str(idx))
        adz.close(conz)

        # --- случай 2: без колонки time_deleted ---------------------------
        db = make_zc("no_del.sqlite", ZC_SCHEMA_NO_DEL)
        adz = adapter_for("zcode")
        conz = adz.open(db)
        adz.list_chats(conz, index_db=str(idx))
        warns = dedupe_warnings(getattr(adz, "warnings", []))
        check("S1: без time_deleted — список: предупреждение колонки",
              ("column", "session", "time_deleted") in warns, str(warns))
        check_exports(adz, conz, "без time_deleted",
                      texts_of("warn_no_column", ze.t, table="session",
                               name="time_deleted"), str(idx))
        adz.close(conz)

        # --- случай 3: незнакомый тип части -------------------------------
        db = make_zc("weird_part.sqlite", ZC_SCHEMA_FULL, weird_part=True)
        adz = adapter_for("zcode")
        conz = adz.open(db)
        adz.list_chats(conz, index_db=str(idx))
        check_exports(adz, conz, "незнакомая часть",
                      texts_of("warn_unknown_kind", ze.t,
                               kind="future_thing"), str(idx))
        adz.close(conz)

        # --- случай 4: незнакомое значение task_type ----------------------
        db = make_zc("weird_type.sqlite", ZC_SCHEMA_FULL, weird_type=True)
        adz = adapter_for("zcode")
        conz = adz.open(db)
        adz.list_chats(conz, index_db=str(idx))
        warns = dedupe_warnings(getattr(adz, "warnings", []))
        check("S1: незнакомый task_type — список: предупреждение типа",
              ("kind", "future_kind") in warns, str(warns))
        check_exports(adz, conz, "незнакомый task_type",
                      texts_of("warn_unknown_kind", ze.t, kind="future_kind"),
                      str(idx))
        adz.close(conz)

        # --- случай 5: непрочитываемый индекс -----------------------------
        adz = adapter_for("zcode")
        conz = adz.open(db_ok)
        adz.list_chats(conz, index_db=str(garbage))
        warns = dedupe_warnings(getattr(adz, "warnings", []))
        check("S1: индекс не читается — список: предупреждение индекса",
              ("index",) in warns, str(warns))
        check_exports(adz, conz, "индекс не читается",
                      texts_of("warn_index_unreadable", ze.t), str(garbage))
        adz.close(conz)

        # --- случай 6: AutoClaw без work_runs -----------------------------
        db = tmp / "ac_no_runs.sqlite"
        con = sqlite3.connect(db)
        con.executescript("""
            create table work_sessions (session_id text primary key,
                title text, created_at text, updated_at text,
                deleted_at text, workspace_id text, archived_at text);
            create table work_workspaces (workspace_id text primary key,
                display_name text, is_default int);
            create table neutral_session_entries (session_id text,
                session_seq int, entry_type text, payload text,
                committed_at text);
            create table governed_tool_artifacts (artifact_id text
                primary key, session_id text, tool_call_id text,
                tool_id text, display_name text, source_path text,
                media_type text, byte_length int, created_at text,
                artifact_presentation text);
        """)
        con.execute("insert into work_sessions values "
                    "('a1', 'чат AC', '2026-01-01T10:00:00Z', "
                    "'2026-01-01T10:01:00Z', NULL, NULL, NULL)")
        con.executemany("insert into neutral_session_entries values "
                        "(?,?,?,?,?)", [
            ("a1", 1, "request", json.dumps({"data": {
                "effectivePrompt": "запрос"}}), "2026-01-01T10:00:00Z"),
            ("a1", 2, "answer", json.dumps({"data": {
                "text": "ответ", "model": {"model": "zai_auto"}}}),
             "2026-01-01T10:00:01Z"),
        ])
        con.commit()
        con.close()
        adac = adapter_for("autoclaw")
        conac = adac.open(db)
        adac.list_chats(conac)
        warns = dedupe_warnings(getattr(adac, "warnings", []))
        check("S1: AutoClaw без work_runs — список: предупреждение таблицы",
              ("table", "work_runs") in warns, str(warns))
        res = adac.export_chat(conac, "a1", tmp,
                               ExportOptions(fmt="md", lang="1"))
        md = Path(res["path"]).read_text(encoding="utf-8-sig")
        text_ru = ae.t("warn_no_table", lang="1", name="work_runs")
        check("S1: AutoClaw без work_runs — md: «⚠ текст»",
              f"⚠ {text_ru}" in md, md[:200])
        adac.close(conac)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_dead_turns_wt5() -> None:
    """S1 (2.23b), WT5: «мёртвые» ходы ZCode — пометка отменённых ходов.
    Шесть случаев на учебных базах (до правки — красные): (1) откат
    нового вида — target, keptMessageIDs, branchCutAfterMessageID;
    (2) откат старого вида — target и createdMessageID, без списка;
    (3) база без колонки revert и с пустым revert — ни пометок, ни
    признака (закрепляющие, зелёные и до правки); (4) незнакомый kind —
    предупреждение, пометок нет; (5) режим «Только актуальный контекст» —
    отменённых ходов нет; (6) пак «все чаты» — пометки у нужного чата,
    у остальных текст прежний. Для (1)-(2): md, txt, json на трёх языках
    — пометка на месте и по ключу; живые ходы с номерами 1, 2…; у
    отменённого index = null и "reverted": true последним ключом; для
    (1) ещё сравнение с экспортом той же базы без меток отката —
    отличаются только пометки, номера ходов и признак."""
    import zcode_export as ze
    from collections import Counter

    tmp = Path(tempfile.mkdtemp(prefix="z5_units_wt5_"))
    try:
        ZC_SCHEMA_REV = """
            create table session (id text primary key, title text,
                directory text, time_created int, time_updated int,
                time_deleted int, time_archived int, task_type text,
                parent_id text, version text, revert text);
            create table message (id text primary key, session_id text,
                sequence int, data text, time_created int);
            create table part (message_id text, sequence int, data text);
            create table session_purge (session_id text primary key,
                state text);
            create table model_usage (id text primary key, session_id text,
                input_tokens int, started_at int, assistant_message_id text,
                model_id text, variant text, agent text, duration_ms int);
        """
        ZC_SCHEMA_NOREV = ZC_SCHEMA_REV.replace(
            ", version text, revert text);", ", version text);")

        def put(con, sid, title, revert, msgs, with_revert=True):
            """Сессия и её журнал: msgs — (id, seq, data, [(seq, текст)]);
            база без колонки revert — вставка без значения."""
            if with_revert:
                con.execute(
                    "insert into session values (?,?,?,?,?,null,null,"
                    "'interactive',null,'9.9.9',?)",
                    (sid, title, "C:/x", 1, 999, revert))
            else:
                con.execute(
                    "insert into session values (?,?,?,?,?,null,null,"
                    "'interactive',null,'9.9.9')",
                    (sid, title, "C:/x", 1, 999))
            for mid, seq, data, parts in msgs:
                con.execute("insert into message values (?,?,?,?,?)",
                            (mid, sid, seq, json.dumps(data),
                             seq * 60000))  # минута на сообщение
                for pseq, ptext in parts:
                    con.execute("insert into part values (?,?,?)",
                                (mid, pseq, json.dumps(
                                    {"type": "text", "text": ptext})))

        MARK = {"1": "Ход отменён: сообщение было изменено, "
                      "модель этого текста не видит",
                "2": "Turn cancelled: the message was edited, the model "
                      "does not see this text",
                "3": "回合已取消：消息已被编辑，模型看不到这段文字"}

        # журнал нового вида: живой ход, отменённый ход (запрос+ответ+
        # служебное), новая ветка (после границы)
        MSGS_NEW = [
            ("m1", 1, {"role": "user"},
             [(1, "ВОПРОС-ПЕРВЫЙ")]),
            ("a1", 2, {"role": "assistant"}, [(1, "ОТВЕТ-ПЕРВЫЙ")]),
            ("m2", 3, {"role": "user"}, [(1, "ВОПРОС-ОТМЕНЁН")]),
            ("a2", 4, {"role": "assistant"}, [(1, "ОТВЕТ-ОТМЕНЁН")]),
            ("svc", 5, {"role": "user", "synthetic": True}, []),
            ("m3", 6, {"role": "user"}, [(1, "ВОПРОС-НОВЫЙ")]),
            ("a3", 7, {"role": "assistant"}, [(1, "ОТВЕТ-НОВЫЙ")]),
        ]
        REVERT_NEW = {"kind": "conversation_rewind",
                      "targetMessageID": "m2",
                      "keptMessageIDs": ["m1", "a1"],
                      "branchCutAfterMessageID": "svc"}
        # старый вид: без списка, живая ветка — от createdMessageID
        MSGS_OLD = [
            ("m1", 1, {"role": "user"}, [(1, "ВОПРОС-СТАРЫЙ")]),
            ("a1", 2, {"role": "assistant"}, [(1, "ОТВЕТ-СТАРЫЙ")]),
            ("m2", 3, {"role": "user"}, [(1, "ВОПРОС-ОТМЕНЁН-2")]),
            ("a2", 4, {"role": "assistant"}, [(1, "ОТВЕТ-ОТМЕНЁН-2")]),
            ("m5", 5, {"role": "user"}, [(1, "ВОПРОС-НОВЫЙ-2")]),
            ("a3", 6, {"role": "assistant"}, [(1, "ОТВЕТ-НОВЫЙ-2")]),
        ]
        REVERT_OLD = {"kind": "conversation_rewind",
                      "targetMessageID": "m2",
                      "createdMessageID": "m5"}

        def make_db(name, schema, sessions):
            db = tmp / name
            con = sqlite3.connect(db)
            con.executescript(schema)
            with_revert = "revert text" in schema
            for sid, title, revert, msgs in sessions:
                # id сообщений уникальны в базе: префикс по сессии
                # (в том числе в ссылках revert-меток)
                ids = {mid: f"{sid}_{mid}" for mid, _s, _d, _p in msgs}
                msgs2 = [(ids[mid], seq, data, parts)
                         for mid, seq, data, parts in msgs]
                rev2 = None
                if revert:
                    fixed = {}
                    for key, value in revert.items():
                        if isinstance(value, str):
                            fixed[key] = ids.get(value, value)
                        elif isinstance(value, list):
                            fixed[key] = [ids.get(x, x) for x in value]
                        else:
                            fixed[key] = value
                    rev2 = json.dumps(fixed)
                put(con, sid, title, rev2, msgs2, with_revert)
            con.commit()
            con.close()
            return db

        def export(ad, con, sid, fmt, lang, **kw):
            res = ad.export_chat(con, sid, tmp,
                                 ExportOptions(fmt=fmt, lang=lang, **kw))
            return Path(res["path"]).read_text(encoding="utf-8-sig")

        def line_diff(plain: str, marked: str) -> tuple[Counter, Counter]:
            a = Counter(plain.splitlines())
            b = Counter(marked.splitlines())
            return b - a, a - b

        def expand(counter: Counter) -> list:
            return [line for line, n in counter.items() for _ in range(n)]

        def turn_views(payload: dict) -> tuple:
            return [(t["index"], bool(t.get("reverted")),
                     t["request"]["text"]) for t in payload["turns"]]

        # --- случаи (1) и (2): пометки, номера, признак, три языка -------
        for tag, db_name, msgs, revert in (
                ("новый вид", "rev_new.sqlite", MSGS_NEW, REVERT_NEW),
                ("старый вид", "rev_old.sqlite", MSGS_OLD, REVERT_OLD)):
            db = make_db(db_name, ZC_SCHEMA_REV,
                         [("s1", "с откатом", revert, msgs)])
            # та же база без меток отката — для сравнения экспортов
            db_plain = make_db(db_name.replace(".sqlite", "_plain.sqlite"),
                               ZC_SCHEMA_REV,
                               [("s1", "с откатом", None, msgs)])
            ad = adapter_for("zcode")
            con = ad.open(db)
            turns = ze.build_turns(con, "s1", lang="1")
            check(f"WT5 {tag}: три хода, у среднего reverted",
                  len(turns) == 3
                  and getattr(turns[1], "reverted", None) is True
                  and getattr(turns[0], "reverted", None) is False
                  and getattr(turns[2], "reverted", None) is False,
                  str([(t.request, getattr(t, "reverted", "?"))
                       for t in turns]))
            md_ru = export(ad, con, "s1", "md", "1")
            check(f"WT5 {tag}: md ru — пометка-цитата по ключу",
                  f"> ⟪{MARK['1']}⟫" in md_ru, md_ru[:300])
            check(f"WT5 {tag}: md ru — ходы 1 и 2, отменённый без номера",
                  "### 1. Вы —" in md_ru and "### 2. Вы —" in md_ru
                  and "### 3." not in md_ru
                  and re.search(r"^### Вы — \d", md_ru, re.M) is not None,
                  "\n".join(md_ru.splitlines()[:16]))
            check(f"WT5 {tag}: md ru — тексты отменённого хода на месте",
                  "ВОПРОС-ОТМЕНЁН" in md_ru and "ОТВЕТ-ОТМЕНЁН" in md_ru,
                  "")
            txt_ru = export(ad, con, "s1", "txt", "1")
            check(f"WT5 {tag}: txt ru — пометка-строка по ключу",
                  f"⟪{MARK['1']}⟫" in txt_ru, txt_ru[:300])
            check(f"WT5 {tag}: txt ru — [1] и [2], отменённый без скобок",
                  "[1] ВЫ —" in txt_ru and "[2] ВЫ —" in txt_ru
                  and "[3]" not in txt_ru
                  and re.search(r"^ВЫ — \d", txt_ru, re.M) is not None,
                  "\n".join(txt_ru.splitlines()[:16]))
            payload = json.loads(export(ad, con, "s1", "json", "1"))
            check(f"WT5 {tag}: json ru — index 1/null/2, reverted у среднего",
                  turn_views(payload) == [(1, False, "ВОПРОС-ПЕРВЫЙ"),
                                          (None, True, "ВОПРОС-ОТМЕНЁН"),
                                          (2, False, "ВОПРОС-НОВЫЙ")]
                  if tag == "новый вид" else
                  turn_views(payload) == [(1, False, "ВОПРОС-СТАРЫЙ"),
                                          (None, True, "ВОПРОС-ОТМЕНЁН-2"),
                                          (2, False, "ВОПРОС-НОВЫЙ-2")],
                  str(turn_views(payload)))
            check(f"WT5 {tag}: json ru — reverted последним ключом записи",
                  list(payload["turns"][1].keys())[-1] == "reverted"
                  and all("reverted" not in t
                          for t in (payload["turns"][0],
                                    payload["turns"][2])),
                  str(list(payload["turns"][1].keys())))
            for lang in ("2", "3"):
                md_l = export(ad, con, "s1", "md", lang)
                check(f"WT5 {tag}: md {lang} — пометка по ключу",
                      f"> ⟪{MARK[lang]}⟫" in md_l, md_l[:200])
                pj = json.loads(export(ad, con, "s1", "json", lang))
                check(f"WT5 {tag}: json {lang} — reverted на месте",
                      turn_views(pj)[1][:2] == (None, True)
                      and turn_views(pj)[0][0] == 1
                      and turn_views(pj)[2][0] == 2,
                      str(turn_views(pj)))
            # сравнение с той же базой без меток отката:
            # отличаются только пометки, номера ходов и признак
            if tag == "новый вид":
                ad0 = adapter_for("zcode")
                con0 = ad0.open(db_plain)
                md_plain = export(ad0, con0, "s1", "md", "1")
                txt_plain = export(ad0, con0, "s1", "txt", "1")
                plus, minus = line_diff(md_plain, md_ru)
                md_plus = (r"^$", r"> ⟪Ход отменён: ", r"### Вы — \d",
                           r"### 2\. Вы — \d")
                md_minus = (r"### 2\. Вы — \d", r"### 3\. Вы — \d")
                check("WT5 новый вид: md-различие — только пометка и номера",
                      sum(plus.values()) == 4 and sum(minus.values()) == 2
                      and all(any(re.match(p, line) for p in md_plus)
                              for line in expand(plus))
                      and all(any(re.match(p, line) for p in md_minus)
                              for line in expand(minus)),
                      f"+{list(expand(plus))!r} -{list(expand(minus))!r}")
                plus, minus = line_diff(txt_plain, txt_ru)
                txt_plus = (r"⟪Ход отменён: ", r"ВЫ — \d",
                            r"\[2\] ВЫ — \d", r"-+$")
                txt_minus = (r"\[2\] ВЫ — \d", r"\[3\] ВЫ — \d", r"-+$")
                check("WT5 новый вид: txt-различие — пометка, номера, черты",
                      # подчёркивания «[2]…»/«[3]…» одной длины схлопываются
                      sum(plus.values()) == 4 and sum(minus.values()) == 3
                      and all(any(re.match(p, line) for p in txt_plus)
                              for line in expand(plus))
                      and all(any(re.match(p, line) for p in txt_minus)
                              for line in expand(minus)),
                      f"+{list(expand(plus))!r} -{list(expand(minus))!r}")
                pj = json.loads(export(ad0, con0, "s1", "json", "1"))
                check("WT5 новый вид: без меток — 1/2/3, признака нет",
                      turn_views(pj) == [(1, False, "ВОПРОС-ПЕРВЫЙ"),
                                         (2, False, "ВОПРОС-ОТМЕНЁН"),
                                         (3, False, "ВОПРОС-НОВЫЙ")]
                      and all("reverted" not in t for t in pj["turns"]),
                      str(turn_views(pj)))
                ad0.close(con0)
            ad.close(con)

        # --- случай (3): без колонки revert и с пустым revert ------------
        db = make_db("rev_none.sqlite", ZC_SCHEMA_NOREV,
                     [("s1", "старая база", None, MSGS_NEW)])
        ad = adapter_for("zcode")
        con = ad.open(db)
        check("WT5 без колонки revert: revert в строке — null",
              ze.load_sessions(con)[0]["revert"] is None, "")
        turns = ze.build_turns(con, "s1", lang="1")
        check("WT5 без колонки revert: все ходы живые",
              len(turns) == 3 and not any(getattr(t, "reverted", False) for t in turns), "")
        md_ru = export(ad, con, "s1", "md", "1")
        check("WT5 без колонки revert: md без пометки, номера 1/2/3",
              "Ход отменён" not in md_ru and "### 3. Вы —" in md_ru, "")
        pj = json.loads(export(ad, con, "s1", "json", "1"))
        check("WT5 без колонки revert: json 1/2/3, reverted нет",
              [t["index"] for t in pj["turns"]] == [1, 2, 3]
              and all("reverted" not in t for t in pj["turns"]), "")
        ad.close(con)
        db = make_db("rev_empty.sqlite", ZC_SCHEMA_REV,
                     [("s1", "пустой revert", "", MSGS_NEW),
                      ("s2", "null revert", None, MSGS_NEW)])
        ad = adapter_for("zcode")
        con = ad.open(db)
        for sid in ("s1", "s2"):
            turns = ze.build_turns(con, sid, lang="1")
            check(f"WT5 пустой revert ({sid}): все ходы живые",
                  len(turns) == 3 and not any(getattr(t, "reverted", False) for t in turns), "")
        md_ru = export(ad, con, "s1", "md", "1")
        check("WT5 пустой revert: md без пометки",
              "Ход отменён" not in md_ru, md_ru[:200])
        ad.close(con)

        # --- случай (4): незнакомый kind — предупреждение, пометок нет ---
        db = make_db("rev_kind.sqlite", ZC_SCHEMA_REV,
                     [("s1", "незнакомый kind",
                       {"kind": "future_rewind",
                      "targetMessageID": "m2",
                      "keptMessageIDs": ["m1"]}, MSGS_NEW)])
        ad = adapter_for("zcode")
        con = ad.open(db)
        seen: list = []
        turns = ze.build_turns(con, "s1", lang="1", warnings=seen)
        check("WT5 незнакомый kind: ходы живые, предупреждение kind",
              len(turns) == 3 and not any(getattr(t, "reverted", False) for t in turns)
              and seen == [("kind", "future_rewind")], str(seen))
        md_ru = export(ad, con, "s1", "md", "1")
        warn_ru = ze.t("warn_unknown_kind", lang="1", kind="future_rewind")
        check("WT5 незнакомый kind: md — «⚠ текст», пометки нет",
              f"⚠ {warn_ru}" in md_ru and "Ход отменён" not in md_ru,
              md_ru[:200])
        pj = json.loads(export(ad, con, "s1", "json", "1"))
        check("WT5 незнакомый kind: json — warnings, reverted нет",
              warn_ru in (pj.get("warnings") or [])
              and all("reverted" not in t for t in pj["turns"]), "")
        ad.close(con)

        # --- случай (5): ctx-режим — отменённых ходов нет ----------------
        db = make_db("rev_ctx.sqlite", ZC_SCHEMA_REV,
                     [("s1", "ctx", REVERT_NEW, MSGS_NEW)])
        ad = adapter_for("zcode")
        con = ad.open(db)
        turns = ze.build_turns(con, "s1", ctx_mode=True, lang="1")
        check("WT5 ctx: два живых хода без пометки",
              len(turns) == 2
              and [t.request for t in turns]
              == ["ВОПРОС-ПЕРВЫЙ", "ВОПРОС-НОВЫЙ"]
              and not any(getattr(t, "reverted", False) for t in turns),
              str([(t.request, getattr(t, "reverted", "?")) for t in turns]))
        txt_ctx = export(ad, con, "s1", "txt", "1", context_view=True)
        check("WT5 ctx: txt без пометки, номера 1/2",
              "Ход отменён" not in txt_ctx and "[1] ВЫ —" in txt_ctx
              and "[2] ВЫ —" in txt_ctx and "[3]" not in txt_ctx,
              txt_ctx[:300])
        pj = json.loads(export(ad, con, "s1", "json", "1",
                               context_view=True))
        check("WT5 ctx: json — два хода 1/2, reverted нет",
              [t["index"] for t in pj["turns"]] == [1, 2]
              and all("reverted" not in t for t in pj["turns"]), "")
        ad.close(con)

        # --- случай (6): пак «все чаты» — пометки только у своего чата ---
        db = make_db("rev_pack.sqlite", ZC_SCHEMA_REV,
                     [("s_norm", "обычный чат", None, MSGS_OLD),
                      ("s_rev", "чат с откатом", REVERT_NEW,
                       MSGS_NEW)])
        ad = adapter_for("zcode")
        con = ad.open(db)
        sessions = ze.load_sessions(con)
        out_md = ze.export_single_file(
            con, sessions, tmp, ExportOptions(fmt="md", lang="1"))
        pack_md = Path(out_md["path"]).read_text(encoding="utf-8-sig")
        check("WT5 пак md: пометка ровно одна — у чата с откатом",
              pack_md.count(f"> ⟪{MARK['1']}⟫") == 1
              and "ВОПРОС-ОТМЕНЁН" in pack_md
              and "ВОПРОС-ОТМЕНЁН-2" in pack_md,
              pack_md[:300])
        out_txt = ze.export_single_file(
            con, sessions, tmp, ExportOptions(fmt="txt", lang="1"))
        pack_txt = Path(out_txt["path"]).read_text(encoding="utf-8-sig")
        check("WT5 пак txt: пометка ровно одна",
              pack_txt.count(f"⟪{MARK['1']}⟫") == 1, "")
        out_json = ze.export_single_file(
            con, sessions, tmp, ExportOptions(fmt="json", lang="1"))
        pack = json.loads(Path(out_json["path"]).read_text(
            encoding="utf-8-sig"))
        by_title = {s["session"]["title"]: s for s in pack["sessions"]}
        check("WT5 пак json: reverted у чата с откатом, у прочего нет",
              [bool(t.get("reverted")) for t in
               by_title["чат с откатом"]["turns"]] == [False, True, False]
              and all("reverted" not in t
                      for t in by_title["обычный чат"]["turns"]),
              str({k: [t.get("index") for t in v["turns"]]
                   for k, v in by_title.items()}))
        check("WT5 пак json: номера у обычного чата 1/2/3, у с откатом 1/null/2",
              [t["index"] for t in by_title["обычный чат"]["turns"]]
              == [1, 2, 3]
              and [t["index"] for t in by_title["чат с откатом"]["turns"]]
              == [1, None, 2], "")
        ad.close(con)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_html_wt4() -> None:
    """S1 (2.24b), WT4 этап 2: конвертер — формат HTML
    (backend/html_export.py, 2.24b переименован из mdhtml.py; вид
    принят владельцем по образцам 29.11.2026, «тест 2»). Таблица
    случаев «вход -> ожидаемый фрагмент». Якоря — только у заголовков
    ходов и без повторов (до правки красный: id получал каждый h3 —
    у заголовка ответа модели был тот же якорь, ссылка вела не туда).
    Оглавление: после шапки, перед первым ходом; без своей нумерации
    («1. 1.» нет); у хода пользователя после даты — начало текста
    промпта, обрезка по словам до 240 знаков с «…»; у прочих ходов
    текста нет. Ссылки http/https — target="_blank" rel="noopener",
    mailto — как прежде, javascript:/data: погашены. title — имя
    файла без расширения. Формула «$$ … $$» — точным исходником без
    «$$», без курсива; mermaid — блоком кода. Стили печати не прячут
    оглавление и заголовки блоков. Надпись «Содержание» — общий
    каталог надписей (labels.COMMON, ключ toc_title), три языка.
    Детерминированность; чужие теги — текстом."""
    import html_export
    import labels

    def frag(md: str, **kw) -> str:
        kw.setdefault("title", "Чат")
        kw.setdefault("lang", "1")
        return html_export.convert(md, **kw)

    # --- якоря: только у заголовков ходов, уникальные ------------------
    out = frag("### 3. Вы — 01.02.2026 10:00\n\nвопрос\n\n"
               "### Вы — 01.02.2026 10:05\n\nпосле отменённого\n\n"
               "### GLM-5.3 Max — 01.02.2026 10:06\n\nответ")
    check("WT4: якорь только у заголовка хода (t1, t2, уникальные)",
          '<h3 id="t1">3. Вы — 01.02.2026 10:00</h3>' in out
          and '<h3 id="t2">Вы — 01.02.2026 10:05</h3>' in out
          and '<h3>GLM-5.3 Max — 01.02.2026 10:06</h3>' in out
          and out.count('id="t') == 2, out[:300])
    check("WT4: оглавление по заголовкам ходов, ответы не в нём",
          '<a href="#t1">3. Вы — 01.02.2026 10:00</a>' in out
          and '<a href="#t2">Вы — 01.02.2026 10:05</a>' in out
          and "GLM-5.3 Max</a>" not in out
          and "Содержание" in out,
          out[:400])

    # --- оглавление: после шапки, без своей нумерации -------------------
    md = ("# Чат\n\n---\n\nСессия: s\n\nЭкспорт: 01.02.2026\n\n"
          "Z.ai Chats Exporter by Vadim R.M. ver. 2.24b — "
          "[https://www.vmgames.com](https://www.vmgames.com)\n\n"
          "---\n\n### 1. Вы — 01.02.2026 10:00\n\nпромпт")
    out = frag(md)
    toc = re.search(r'<nav class="toc">.*?</nav>', out, re.S).group(0)
    second_hr = out.find("<hr>", out.find("<hr>") + 1)
    check("WT4: оглавление после шапки (второго «---»), перед первым ходом",
          out.count('<nav class="toc">') == 1
          and second_hr < out.find('<nav class="toc">') < out.find('<h3 id='),
          out[:600])
    check("WT4: в оглавлении нет своей нумерации «1. 1.»",
          "<ul>" in toc and "<ol>" not in toc and "1. 1." not in out
          and '<li><a href="#t1">1. Вы' in toc, toc[:300])
    check("WT4: title — имя файла без расширения",
          "<title>ZC-2026-11-10 чат</title>" in
          html_export.convert("т", title="ZC-2026-11-10 чат", lang="1"), "")

    # --- текст промпта в оглавлении -------------------------------------
    md = ("### ⟪Сводка уплотнённой истории⟫ — 01.02.2026 09:00\n\n"
          "текст сводки\n\n"
          "### 1. Вы — 01.02.2026 10:00\n\n"
          "Длинный текст: " + "слово " * 60 + "\n\n"
          "**Инструменты: 2**\n\n"
          "<details><summary>🔧 Bash — ok</summary>\nвнутри\n</details>\n\n"
          "> цитата\n\n```python\nкод ### 2. Вы\n```\n\n"
          "⟪вставка⟫ ✂ ⚠\n\n"
          "### ZCode — 01.02.2026 10:05\n\nответ без запроса")
    out = frag(md)
    ex = re.search(r'<span class="toc-text">(.*?)</span>', out,
                   re.S).group(1)
    check("WT4: текст промпта — первый обычный, без блоков и пометок",
          ex.startswith("Длинный текст:") and "цитата" not in ex
          and "внутри" not in ex and "код ###" not in ex
          and "⟪" not in ex and "✂" not in ex and "⚠" not in ex
          and "Инструменты" not in ex and "сводки" not in ex
          and "ответ без запроса" not in ex, ex[:120])
    check("WT4: текст промпта обрезан по словам, не длиннее 240 знаков",
          len(ex) <= 240 and ex.endswith("…")
          and ("Длинный текст: слово " + "слово " * 60).startswith(ex[:-1])
          and ex[-2] != " " and "…" in ex[-2:], ex[-60:])
    check("WT4: у сводки и ответа без запроса текста промпта нет",
          '<li><a href="#t1">⟪Сводка уплотнённой истории⟫ — '
          '01.02.2026 09:00</a></li>' in out
          and '<li><a href="#t3">ZCode — 01.02.2026 10:05</a></li>' in out
          and out.count('<span class="toc-text">') == 1, out[:700])
    md = ("### 1. You — 01.02.2026 10:00\n\nHello world prompt\n\n"
          "**Tools: 1**\n\n"
          "<details><summary>🔧 Read — ok</summary>\nx\n</details>\n\n"
          "next paragraph")
    out = frag(md, lang="2")
    check("WT4: строка «Инструменты: N» распознана на en (Tools: N)",
          '<span class="toc-text">Hello world prompt</span>' in out, out[:400])

    # --- жирная строка, список, цитата ---------------------------------
    # --- 7.6 (2.29b, bug34): пустые строки внутри промпта не разбивают
    # текст, серии пробелов схлопываются в один; структурная строка
    # обрывает текст; пустые строки в начале пропускаются (как сегодня)
    md34 = ("### 1. Вы — 01.02.2026 10:00\n\n"
            "строка один\n\n"
            "строка два\n\n"
            "### 2. Вы — 01.02.2026 10:05\n\n"
            "двойные  пробелы   здесь\n\n"
            "### 3. Вы — 01.02.2026 10:10\n\n"
            "первый абзац\n\n"
            "**Инструменты: 1**\n\n"
            "после вызовов\n\n"
            "### 4. Вы — 01.02.2026 10:15\n\n"
            "\n\nтекст после пустых в начале")
    exs34 = re.findall(r'<span class="toc-text">(.*?)</span>',
                       frag(md34), re.S)
    check("7.6 (bug34): «строка, пустая, строка» — обе строки через пробел",
          len(exs34) == 4 and exs34[0] == "строка один строка два",
          str(exs34[:1]))
    check("7.6 (bug34): серии пробелов схлопываются в один",
          len(exs34) == 4 and exs34[1] == "двойные пробелы здесь",
          str(exs34[1:2]))
    check("7.6 (bug34): структурная строка (строка вызовов) обрывает текст",
          len(exs34) == 4 and exs34[2] == "первый абзац",
          str(exs34[2:3]))
    check("7.6 (bug34): пустые строки в начале пропускаются",
          len(exs34) == 4 and exs34[3] == "текст после пустых в начале",
          str(exs34[3:4]))
    out = frag("**Вызов**")
    check("WT4: жирная строка — <p><strong>",
          "<p><strong>Вызов</strong></p>" in out, out[:200])
    out = frag("- пункт один\n- пункт два")
    check("WT4: список — <ul>/<li>",
          "<ul>\n<li>пункт один</li>\n<li>пункт два</li>\n</ul>" in out,
          out[:250])
    out = frag("> цитата и **жирное**\n> вторая строка")
    check("WT4: цитата — <blockquote> с переносами",
          "<blockquote>\nцитата и <strong>жирное</strong><br>\n"
          "вторая строка\n</blockquote>" in out, out[:250])
    # --- код, таблица, ссылка, вставка ---------------------------------
    out = frag("```python\nprint('<b>')\n```")
    check("WT4: код с языком — language-python, экранирование",
          "<pre><code class=\"language-python\">print('&lt;b&gt;')"
          "</code></pre>" in out, out[:250])
    out = frag("```mermaid\nflowchart TD\n A-->B\n```")
    check("WT4: схема mermaid — блоком кода, как прежде",
          '<pre><code class="language-mermaid">flowchart TD\n A--&gt;B'
          "</code></pre>" in out, out[:250])
    out = frag("```\nпросто код\n```")
    check("WT4: код без языка — <pre><code> без класса",
          "<pre><code>просто код</code></pre>" in out, out[:250])
    out = frag("| a | b |\n|---|---|\n| 1 | **2** |")
    check("WT4: таблица — th/td и инлайн внутри ячеек",
          "<th>a</th>" in out and "<td><strong>2</strong></td>" in out,
          out[:300])
    out = frag("[сайт](https://example.com/x) и [письмо](mailto:a@b.c)")
    check("WT4: http — в новой вкладке, mailto — как прежде",
          '<a href="https://example.com/x" target="_blank" '
          'rel="noopener">сайт</a>' in out
          and '<a href="mailto:a@b.c">письмо</a>' in out, out[:300])
    # --- голый адрес — ссылкой (bug65 «е», 2.32b) -----------------------
    out = frag("Сайт https://example.com/page. Далее текст")
    check("bug65: голый адрес в конце предложения — ссылка, точка снаружи",
          '<a href="https://example.com/page" target="_blank" '
          'rel="noopener">https://example.com/page</a>. Далее текст' in out,
          out[:300])
    out = frag("(см. https://example.com/a), ещё http://ya.ru")
    check("bug65: адрес в скобках и с запятой — скобка и запятая снаружи",
          '<a href="https://example.com/a" target="_blank" '
          'rel="noopener">https://example.com/a</a>),' in out
          and '<a href="http://ya.ru" target="_blank" '
          'rel="noopener">http://ya.ru</a>' in out, out[:400])
    out = frag("https://example.com/x?y=1&z=2 — адрес с амперсандом")
    check("bug65: «&» внутри адреса остаётся как есть",
          '<a href="https://example.com/x?y=1&amp;z=2" target="_blank" '
          'rel="noopener">https://example.com/x?y=1&amp;z=2</a> — адрес'
          in out, out[:300])
    out = frag('кавычки "https://example.com/q" и «https://example.com/w»')
    check("bug65: кавычка в конце адреса — снаружи ссылки",
          '<a href="https://example.com/q" target="_blank" '
          'rel="noopener">https://example.com/q</a>"' in out
          and '<a href="https://example.com/w" target="_blank" '
          'rel="noopener">https://example.com/w</a>»' in out, out[:400])
    out = frag("[кнопка](https://example.com/link) и `https://example.com/c`")
    check("bug65: готовая ссылка и код — целиком, без вложенных ссылок",
          out.count("<a ") == 1
          and '<a href="https://example.com/link" target="_blank" '
          'rel="noopener">кнопка</a>' in out
          and "<code>https://example.com/c</code>" in out, out[:400])
    out = frag("### 1. Вы — 01.02.2026 10:00\n\nвопрос про "
               "https://example.com/toc\n\nответ")
    toc_part = out.split('class="toc"', 1)[1].split("</nav>", 1)[0]
    check("bug65: оглавление — адрес в тексте промпта остаётся текстом",
          toc_part.count("<a ") == 1
          and "https://example.com/toc" in toc_part
          and 'href="https://' not in toc_part, toc_part[:300])
    got = html_export._autolink(
        "<pre><code>https://example.com/pre</code></pre>\n"
        '<a href="#t1">тут https://example.com/in</a>\n'
        "<p>голый https://example.com/ok</p>")
    check("bug65: помощник на готовом HTML — pre и ссылка целиком, "
          "обычный текст связан",
          got.count("<a ") == 2
          and "<pre><code>https://example.com/pre</code></pre>" in got
          and '<a href="#t1">тут https://example.com/in</a>' in got
          and '<a href="https://example.com/ok" target="_blank" '
          'rel="noopener">https://example.com/ok</a>' in got, got)
    out = frag("⟪Сводка уплотнённой истории⟫ и ✂ пометка форка")
    check("WT4: вставки «⟪…⟫» и «✂» — текстом",
          "⟪Сводка уплотнённой истории⟫" in out and "✂ пометка форка" in out,
          out[:200])
    # --- формула «$$ … $$» ----------------------------------------------
    out = frag("$$\\frac{1}{2}\\ _x_$$")
    math_frag = out.split('<div class="math">')[1].split("</div>")[0]
    check("WT4: формула — точный исходник без «$$», без курсива",
          '<div class="math">\\frac{1}{2}\\ _x_</div>' in out
          and "$$" not in math_frag and "<em>" not in math_frag
          and "<code>" not in math_frag, math_frag[:80])
    # --- свой блок инструментов ----------------------------------------
    tool_md = ("<details><summary>🔧 Bash — ok</summary>\n\n"
               '**Вызов**\n\n```json\n{"cmd": "ls <b>"}\n```\n\n'
               "**Результат**\n\n```text\nготово <script>\n```\n\n"
               "</details>\n")
    out = frag(tool_md)
    check("WT4: свой блок инструментов — остался details",
          '<details class="tool"><summary>🔧 Bash — ok</summary>' in out
          and "</details>" in out, out[:300])
    check("WT4: внутри своего блока код экранирован, script — текстом",
          '{"cmd": "ls &lt;b&gt;"}' in out
          and "готово &lt;script&gt;" in out
          and "<script>" not in out, out[:400])
    check("WT4: внутри блока инструментов якорей нет",
          "id=" not in out.split('<details class="tool">')[1]
          .split("</details>")[0], "")
    # --- чужие теги и javascript-ссылки --------------------------------
    out = frag("<script>alert(1)</script>\n\n"
               "<img src=x onerror=alert(1)>\n\n"
               '<iframe src="x"></iframe>')
    check("WT4: чужие теги — текстом (<script>, <img>, <iframe>)",
          "&lt;script&gt;alert(1)&lt;/script&gt;" in out
          and "&lt;img src=x onerror=alert(1)&gt;" in out
          and '&lt;iframe src="x"&gt;&lt;/iframe&gt;' in out
          and "<script>" not in out and "<img " not in out
          and "<iframe" not in out, out[:400])
    out = frag("[кнопка](javascript:alert(1)) и [данные](data:text/html,x)")
    check("WT4: ссылки javascript:/data: погашены — только текст",
          "кнопка" in out and "данные" in out
          and "javascript:" not in out and "data:" not in out
          and "<a href" not in out, out[:250])
    # --- пустой вход ----------------------------------------------------
    out = html_export.convert("", title="Пустой", lang="1")
    check("WT4: пустой вход — документ без падения, без оглавления",
          out.startswith("<!doctype html>") and "Содержание" not in out
          and "<title>Пустой</title>" in out, out[:200])
    check("WT4: каркас — charset, viewport, без скриптов",
          'charset="utf-8"' in out
          and 'name="viewport" content="width=device-width, '
          'initial-scale=1"' in out and "<script" not in out, out[:300])
    # --- стили печати: оглавление и заголовки блоков не прячутся --------
    css = re.search(r"<style>(.*?)</style>", out, re.S).group(1)
    print_css = css.split("@media print", 1)[1] if "@media print" in css else ""
    check("WT4: печать — оглавление и заголовки блоков не спрятаны",
          re.search(r"nav\.toc[^{]*\{[^}]*display:\s*none", css) is None
          and "details.tool:not([open])" in print_css
          and "break-after: avoid" in print_css
          and "nav.toc .toc-title" in print_css, css[-300:])
    check("WT4: ход открывается ниже края (scroll-margin), место после "
          "конца чата (padding-bottom), в печати его нет",
          "scroll-margin-top: 5.5em" in css and "padding-bottom: 70vh" in css
          and "padding: 0" in print_css, css[:400])
    # --- надпись «Содержание» на трёх языках (labels, toc_title) --------
    out_ru = html_export.convert("### 1. Вы — 01.02.2026 10:00\n\nт",
                                 title="Ч", lang="1")
    out_en = html_export.convert("### 1. You — 01.02.2026 10:00\n\nt",
                                 title="C", lang="2")
    out_zh = html_export.convert("### 1. 你 — 01.02.2026 10:00\n\nт",
                                 title="ч", lang="3")
    check("WT4: надпись оглавления — три языка из labels.COMMON",
          "Содержание" in out_ru and "Contents" in out_en
          and "目录" in out_zh
          and set(labels.COMMON["toc_title"]) == {"ru", "en", "zh"}, "")
    check("WT4: неверный язык — русский запасной",
          "Содержание" in html_export.convert("### 1. Вы — t\n\nт",
                                              title="Ч", lang="xx"), "")
    check("WT4: одинаковый вход — одинаковый файл",
          html_export.convert("т", title="Ч", lang="1")
          == html_export.convert("т", title="Ч", lang="1"), "")


def test_html_pack_links_225() -> None:
    """bug22 (2.25b): ссылки супероглавления пака HTML — с именем папки.

    convert_pack получает имя папки пака: каждая ссылка (и название
    чата, и строка хода) — «<имя папки>/<файл чата>.html[#tN]» и
    решается относительно самого супероглавления. Знаки «#» и «%» в
    имени файла чата кодируются (%23, %25) — «#» отрезал бы путь,
    «%» ломал бы процентное раскрытие; остальной путь экранируется как
    прежде (html.escape). Тексты ссылок, каркас и стили — без
    изменений; у чата без ходов — только название-ссылка (до правки
    красный: ссылки без имени папки)."""
    import html_export

    chats = [("ZC-2026-01-02 чат #1 50%.html", "Чат с решёткой",
              [("1. Вы — 01.02.2026 10:00", "промпт")]),
             ("ZC-2026-01-03 обычный.html", "Обычный чат",
              [("1. Вы — 01.03.2026 10:00", "вопрос"),
               ("2. GLM-5.3 — 01.03.2026 10:05", "")]),
             ("ZC-2026-01-04 пустой.html", "Пустой чат", [])]
    fold = "ZC-ALL-2026-01-02"
    doc = html_export.convert_pack(
        fold, pack_label="Все диалоги ZCode (3)",
        chats=chats, lang="1", folder_name=fold)
    # --- 7.7 (2.29b, WT25): флажок «Открывать ссылки в новой вкладке»
    # в самом верху супер-оглавления, выбран; у каждой ссылки на другой
    # файл — пара (обычная и с target="_blank" rel="noopener"), одну из
    # пары показывает таблица стилей по состоянию флажка (соседние
    # селекторы, без сценария); каркас чата (convert) флажок не трогает
    check("7.7 (WT25): флажок первым в body и выбран, подпись из файла",
          "<body>\n"
          '<input id="newtab" type="checkbox" checked>'
          '<label for="newtab">Открывать ссылки в новой вкладке</label>'
          "<h1>Все диалоги ZCode (3)</h1>" in doc, doc[:400])
    check("7.7 (WT25): у каждой ссылки на другой файл — пара с "
          'target="_blank" rel="noopener"',
          doc.count('<a class="smk"') == 6
          and doc.count('<a class="nlk"') == 6
          and doc.count('<a ') == 12
          and doc.count('target="_blank" rel="noopener">') == 6,
          f"smk={doc.count('<a class=')}")
    check("№22/2.29b: пара ссылок названия чата — «папка/файл.html»",
          '<a class="smk" href="ZC-ALL-2026-01-02/'
          'ZC-2026-01-03 обычный.html">Обычный чат</a>'
          '<a class="nlk" href="ZC-ALL-2026-01-02/'
          'ZC-2026-01-03 обычный.html" target="_blank" rel="noopener">'
          "Обычный чат</a>" in doc, doc[:500])
    check("№22/2.29b: пара ссылок хода — «папка/файл.html#tN»",
          '<a class="smk" href="ZC-ALL-2026-01-02/'
          'ZC-2026-01-03 обычный.html#t2">2. GLM-5.3 — 01.03.2026 10:05</a>'
          '<a class="nlk" href="ZC-ALL-2026-01-02/'
          'ZC-2026-01-03 обычный.html#t2" target="_blank" rel="noopener">'
          "2. GLM-5.3 — 01.03.2026 10:05</a>" in doc, doc[:600])
    check("№22: «#» и «%» в имени файла закодированы (%23, %25)",
          'href="ZC-ALL-2026-01-02/'
          'ZC-2026-01-02 чат %231 50%25.html">' in doc
          and 'href="ZC-ALL-2026-01-02/ZC-2026-01-02 чат #1 50%.html"'
          not in doc, doc[:600])
    check("№22/2.29b: якорь в обеих ссылках пары с закодированным путём; "
          "2.32b (bug58): обе ссылки РЯДОМ, до краткого текста",
          '<a class="smk" href="ZC-ALL-2026-01-02/'
          'ZC-2026-01-02 чат %231 50%25.html#t1">'
          "1. Вы — 01.02.2026 10:00</a>"
          '<a class="nlk" href="ZC-ALL-2026-01-02/'
          'ZC-2026-01-02 чат %231 50%25.html#t1" target="_blank" '
          'rel="noopener">1. Вы — 01.02.2026 10:00</a>'
          ' <span class="toc-text">промпт</span>' in doc, doc[:700])
    check("№22/2.29b: тексты ссылок без изменений, у пустого чата — "
          "название",
          ">Чат с решёткой</a>" in doc
          and '<a class="smk" href="ZC-ALL-2026-01-02/'
          'ZC-2026-01-04 пустой.html">Пустой чат</a>' in doc
          and doc.count("<nav class=\"toc\">") == 2, doc[:700])
    check("№22/2.29b: каркас прежний, в файле нет «<script», таблица "
          "стилей переключает пару по флажку (соседние селекторы); "
          "2.32b (bug58): правила по подписи флажка",
          doc.startswith("<!doctype html>")
          and "<h1>Все диалоги ZCode (3)</h1>" in doc
          and "<style>" in doc
          and "<script" not in doc
          and '#newtab:checked ~ * a.smk { display: none; }' in doc
          and '#newtab:not(:checked) ~ * a.nlk { display: none; }' in doc,
          doc[:200])
    # 2.32b (bug58, владелец 11.12.2026): прежде правила стояли наоборот —
    # выбранный флажок прятал ссылку новой вкладки (открывалась та же), а
    # при снятом вторая ссылка пары, стоявшая ПОСЛЕ краткого текста
    # промпта, вылезала в конец строки (заголовки ходов уезжали). Теперь:
    # выбран — видна nlk (target="_blank"), снят — видна smk; в строке
    # оглавления обе ссылки стоят рядом, до текста промпта.
    css58 = re.search(r"<style>(.*?)</style>", doc, re.S).group(1)
    check("bug58: выбран флажок — спрятана обычная ссылка, видна новая "
          "вкладка",
          "#newtab:checked ~ * a.smk { display: none; }" in css58
          and "#newtab:checked ~ * a.nlk { display: none; }" not in css58,
          css58[-120:])
    check("bug58: снят флажок — спрятана ссылка новой вкладки, видна "
          "обычная",
          "#newtab:not(:checked) ~ * a.nlk { display: none; }" in css58
          and "#newtab:not(:checked) ~ * a.smk { display: none; }"
          not in css58, css58[-120:])
    toc58 = doc[doc.find('<nav class="toc">'):doc.find("</nav>")]
    rows58 = re.findall(r"<li>(.*?)</li>", toc58, re.S)
    check("bug58: в строках оглавления обе ссылки рядом и до текста "
          "промпта — при снятом флажке заголовки не уезжают",
          bool(rows58) and all(
              r.find('class="nlk"') < r.find('class="toc-text"')
              for r in rows58 if 'class="toc-text"' in r)
          and any("</a>" in r and r.endswith("</span>") for r in rows58)
          and all("</a></a>" in r or 'class="toc-text"' not in r
                  or r.find("</a></a>") < r.find('class="toc-text"')
                  for r in rows58),
          str(rows58[:1]))
    check("7.7 (WT25): детерминизм — два вызова дают одинаковый файл",
          html_export.convert_pack(
              fold, pack_label="Все диалоги ZCode (3)",
              chats=chats, lang="1", folder_name=fold) == doc, "")
    # 7.7: файл чата (convert) — без флажка, ссылка на ход в оглавлении
    # одна (внутри файла — пара не нужна)
    chat_html = html_export.convert(
        "### 1. Вы — 01.02.2026 10:00\n\nпромпт\n\n"
        "[сайт](https://example.com/x)",
        title="Ч", lang="1")
    check("7.7 (WT25): в файле чата флажка нет, ход и внешний сайт — "
          "по одной ссылке",
          "newtab" not in chat_html
          and '<li><a href="#t1">' in chat_html
          and chat_html.count('<a href="#t1">') == 1
          and chat_html.count('href="https://example.com/x"') == 1,
          chat_html[200:600])
def test_texts_from_file_229b(tmp_base: Path) -> None:
    """2.29b (bug29, проверка 7.8): тексты, рождающиеся при чтении базы,
    — из языкового файла: строка форка (три части), «LLM», запасное
    название чата («ZCode chat»/«AutoClaw») и «файл» у ZCode. На
    «французском» файле (слот 2) — значения из файла; на встроенных
    языках — по пункту 5.1 (строка форка на русском — дословно прежняя
    русская, на английском и китайском — перевод; «file» у ZCode на
    русском — «файл»). Параметр lang у изменённых функций — только по
    ключевому слову. До правки — красные (форк всегда по-русски,
    «file» всегда «file», запасные названия и «LLM» вшиты)."""
    import inspect
    import labels
    import turns as turns_mod
    import autoclaw_export as ae
    import zcode_export as ze
    print("тексты из файла (bug29, 2.29b)")
    # параметр lang — только по ключевому слову; на старом коде его нет —
    # одна красная проверка и ранний выход (без TypeError)
    missing_lang = [name for name, fn in (
        ("ze.fork_map", ze.fork_map), ("ze.session_meta", ze.session_meta),
        ("ae.build_turns", ae.build_turns),
        ("ae.session_meta", ae.session_meta),
        ("ae.ac_model_label", ae.ac_model_label))
        if "lang" not in inspect.signature(fn).parameters]
    if missing_lang:
        check("7.8 (bug29): строка форка, «LLM», запасные названия и "
              "«файл» — из текстов языка",
              False, "нет параметра lang: " + ", ".join(missing_lang))
        return
    cfg_dir = tmp_base / "i18n_229b"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    os.environ["EXPORTCHAT_CONFIG_DIR"] = str(cfg_dir)
    try:
        for slot in i18n.LANG_SLOTS:
            i18n.write_factory(slot, cfg_dir / f"lang.{slot}")

        # --- фикстуры: форк с точкой расхождения и без; ход с файлом
        # без имени ----------------------------------------------------
        fk = sqlite3.connect(":memory:")
        fk.executescript(
            "create table message (id text, session_id text,"
            " sequence int, data text, time_created int);"
            "create table part (message_id text, sequence int, data text);")
        fk.executemany("insert into message values (?,?,?,?,?)", [
            ("m1", "f", 1, json.dumps(
                {"source": "fork", "metadata": {"forkContext": {
                    "parentSessionId": "p",
                    "targetMessageId": "bm"}}}), 1),
            ("m2", "g", 1, json.dumps(
                {"source": "fork", "metadata": {"forkContext": {
                    "parentSessionId": "p",
                    "targetMessageId": "bn"}}}), 1),
            ("bm", "p", 3, json.dumps({}), 1738800000000),
            ("bn", "p", 4, json.dumps({}), 1739800000000),
        ])
        fk.executemany("insert into part values (?,?,?)", [
            ("bm", 1, json.dumps({"type": "text",
                                  "text": "Точка расхождения"}))])
        fk_sessions = [
            {"id": "p", "title": "Родитель", "task_type": "",
             "parent_id": "", "time_created": 1},
            {"id": "f", "title": "Форк", "task_type": "fork",
             "parent_id": "p", "time_created": 2},
            {"id": "g", "title": "Форк-2", "task_type": "fork",
             "parent_id": "p", "time_created": 3},
        ]
        when_bm = ze.local_time(1738800000000)
        when_bn = ze.local_time(1739800000000)

        fdb = sqlite3.connect(":memory:")
        fdb.executescript(
            "create table message (id text primary key, session_id text,"
            " sequence int, data text, time_created int);"
            "create table part (message_id text, sequence int, data text);")
        fdb.executemany("insert into message values (?,?,?,?,?)", [
            ("u1", "s1", 1, json.dumps({"role": "user"}), 1)])
        fdb.executemany("insert into part values (?,?,?)", [
            ("u1", 1, json.dumps({"type": "text", "text": "вопрос"})),
            ("u1", 2, json.dumps({"type": "file"}))])

        # --- встроенные языки: по пункту 5.1 ---------------------------
        line_ru = ze.fork_map(fk, fk_sessions, lang="1")
        line_en = ze.fork_map(fk, fk_sessions, lang="2")
        line_zh = ze.fork_map(fk, fk_sessions, lang="3")
        check("7.8 (bug29): строка форка на русском — дословно прежняя",
              line_ru["f"]["line"] == "Форк от «Родитель»: точка "
              f"расхождения — сообщение «Точка расхождения» ({when_bm})"
              and line_ru["g"]["line"] == f"Форк от «Родитель»: точка "
              f"расхождения ({when_bn})",
              str(line_ru))
        check("7.8 (bug29): строка форка на английском и китайском — "
              "перевод из запаса номера",
              line_en["f"]["line"] == 'Fork of “Родитель”: divergence '
              f'point — message “Точка расхождения” ({when_bm})'
              and line_zh["f"]["line"] == "分支自“Родитель”：分叉点——消息"
              f"“Точка расхождения”（{when_bm}）",
              f"{line_en['f']['line']!r} / {line_zh['f']['line']!r}")
        check("7.8 (bug29): «LLM» — из запаса номера (все три — «LLM»)",
              ze.model_label("", "", "", lang="1") == "LLM"
              and ze.model_label("", "", "", lang="2") == "LLM"
              and ae.ac_model_label("", lang="2") == "LLM", "")
        check("7.8 (bug29): запасные названия чатов — из запаса номера",
              ze.session_meta({"id": "x", "title": "", "directory": "",
                               "time_created": 0, "time_updated": 0},
                              [], lang="1")["title"] == "ZCode chat"
              and ae.session_meta({"session_id": "x", "title": "",
                                   "deleted_at": None, "archived_at": None,
                                   "created_at": "", "updated_at": ""},
                                  [], lang="2")["title"] == "AutoClaw", "")
        turns_fb = ze.build_turns(fdb, "s1", lang="1")
        check("7.8 (bug29): «file» у ZCode на встроенных языках (русский "
              "— «файл», английский — «file»)",
              len(turns_fb) == 1
              and turns_fb[0].attachments[0].name == "файл"
              and ze.build_turns(fdb, "s1", lang="2")
              [0].attachments[0].name == "file",
              str(turns_fb[0].attachments))

        # --- «французский» файл слота 2: новые ключи переведены --------
        fr_doc = {"_version": i18n.FILE_FORMAT, "lang_name": "fr"}
        fr_doc.update({k: v for k, v in i18n.BUILTIN["2"].items()
                       if k != "lang_name"})
        fr_doc.update(labels.BUILTIN["2"])
        fr_doc.update({
            "exp_zc_fork_of": "Fourche de «{chat}»",
            "exp_zc_fork_diverge_msg": ": point de divergence — message "
                                       "«{snippet}» ({when})",
            "exp_zc_fork_diverge": ": point de divergence ({when})",
            "exp_zc_fallback_title": "Dialogue ZCode",
            "exp_ac_fallback_title": "Dialogue AutoClaw",
            "exp_zc_file": "fichier",
            "exp_llm_unknown": "MLL",
        })
        (cfg_dir / "lang.2").write_text(json.dumps(fr_doc,
                                                   ensure_ascii=False),
                                        encoding="utf-8-sig")
        i18n.refresh("2")
        check("7.8 (bug29): строка форка — из «французского» файла",
              ze.fork_map(fk, fk_sessions, lang="2")["f"]["line"]
              == "Fourche de «Родитель»: point de divergence — message "
              f"«Точка расхождения» ({when_bm})",
              ze.fork_map(fk, fk_sessions, lang="2")["f"]["line"])
        check("7.8 (bug29): «LLM» и запасные названия — из файла",
              ze.model_label("", "", "", lang="2") == "MLL"
              and ze.session_meta({"id": "x", "title": "", "directory": "",
                                   "time_created": 0, "time_updated": 0},
                                  [], lang="2")["title"] == "Dialogue ZCode"
              and ae.session_meta({"session_id": "x", "title": "",
                                   "deleted_at": None, "archived_at": None,
                                   "created_at": "", "updated_at": ""},
                                  [],
                                  lang="2")["title"] == "Dialogue AutoClaw",
              "")
        # JSON: ответ без имени модели — надпись файла (прежде вшитое
        # «LLM» в session_payload обоих движков)
        turn_no_model = turns_mod.ZcTurn(request="q", request_at=1000)
        turn_no_model.answers.append(turns_mod.Answer(text="a"))
        payload_fr = json.dumps(ze.session_payload(
            {"id": "x", "title": "T", "directory": "",
             "time_created": 0, "time_updated": 0},
            [turn_no_model], options=ExportOptions(fmt="json", lang="2")),
            ensure_ascii=False)
        ac_turn_no_model = turns_mod.Turn(request="q",
                                          request_at="2026-01-01T10:00:00Z")
        ac_turn_no_model.answers.append(turns_mod.Answer(text="a"))
        payload_fr_ac = json.dumps(ae.session_payload(
            {"session_id": "x", "title": "T", "directory": "",
             "deleted_at": None, "archived_at": None,
             "created_at": "", "updated_at": ""},
            [ac_turn_no_model], options=ExportOptions(fmt="json", lang="2")),
            ensure_ascii=False)
        check("7.8 (bug29): JSON — ответ без имени модели: надпись файла "
              "(ZCode и AutoClaw)",
            '"model": "MLL"' in payload_fr and "LLM" not in payload_fr
            and '"model": "MLL"' in payload_fr_ac
            and "LLM" not in payload_fr_ac,
            (payload_fr + payload_fr_ac)[:300])
        check("7.8 (bug29): «файл» у ZCode — из файла",
              ze.build_turns(fdb, "s1", lang="2")
              [0].attachments[0].name == "fichier", "")
        check("7.8 (bug29): параметр lang изменённых функций — только по "
              "ключевому слову",
              all(inspect.signature(fn).parameters["lang"].kind
                  is inspect.Parameter.KEYWORD_ONLY
                  for fn in (ze.fork_map, ze.session_meta, ze.build_turns,
                             ze.model_label, ae.build_turns, ae.session_meta,
                             ae.ac_model_label)), "")
        for slot in i18n.LANG_SLOTS:
            i18n.write_factory(slot, cfg_dir / f"lang.{slot}")
        i18n.refresh("1")
    finally:
        os.environ.pop("EXPORTCHAT_CONFIG_DIR", None)


def test_etalon_guard_230b(tmp_base: Path) -> None:
    """2.30b (bug35): `run --force` не стирает папку эталона — ни под именем
    ETALON_VERSION, ни по папке, где лежит архив _etalon.zip; обычные папки
    версий --force переписывает, как прежде. Папка экспортов подменена
    временной, съём наборов — заглушкой (настоящих экспортов нет)."""
    import argparse
    import reference_exports as re_mod

    saved = (re_mod.EXPORTS_DIR, re_mod.ETALON_VERSION,
             re_mod.generate_eyes, re_mod.load_snapshot_info)

    class _Stop(Exception):
        pass

    def _eyes(vdir: Path, version: str) -> int:
        raise _Stop()

    try:
        re_mod.EXPORTS_DIR = tmp_base / "exports"
        re_mod.ETALON_VERSION = "9.99b"
        re_mod.generate_eyes = _eyes
        re_mod.load_snapshot_info = lambda: {}
        etalon = re_mod.EXPORTS_DIR / "9.99b"
        etalon.mkdir(parents=True)
        archive = etalon / re_mod.ETALON_ZIP
        archive.write_bytes(b"etalon")
        (etalon / re_mod.MANIFEST_NAME).write_text("{}", encoding="utf-8")
        old = re_mod.EXPORTS_DIR / "9.98b"
        old.mkdir()
        (old / re_mod.ETALON_ZIP).write_bytes(b"old etalon")
        plain = re_mod.EXPORTS_DIR / "9.97b-verify"
        plain.mkdir()
        (plain / "report.txt").write_text("x", encoding="utf-8")

        def run(version: str, force: bool) -> str:
            args = argparse.Namespace(store=False, zip=False, tier="mini",
                                      jobs=1, force=force, version=version)
            try:
                re_mod.cmd_run(args)
            except SystemExit as exc:
                return f"exit: {exc}"
            except _Stop:
                return "stop after guard"
            return "ran"

        out = run("9.99b", True)
        check("bug35: --force под именем эталона — отказ с подсказкой",
              "--force не применяется к эталону 9.99b" in out, out)
        check("bug35: архив и манифест эталона целы",
              archive.read_bytes() == b"etalon"
              and (etalon / re_mod.MANIFEST_NAME).is_file())
        out = run("9.98b", True)
        check("bug35: --force по папке с архивом эталона — отказ",
              "лежит архив эталона" in out
              and (old / re_mod.ETALON_ZIP).read_bytes() == b"old etalon", out)
        out = run("9.99b", False)
        check("bug35: эталон без --force — как прежде: «Папка версии не пуста»",
              "Папка версии не пуста" in out and archive.is_file(), out)
        out = run("9.97b-verify", True)
        check("bug35: обычная папка версии --force переписывает (стирает)",
              out == "stop after guard" and plain.is_dir()
              and not (plain / "report.txt").exists(), out)
        check("bug35: etalon_refusal для новой версии — None",
              re_mod.etalon_refusal("9.96b", re_mod.EXPORTS_DIR / "9.96b") is None)
    finally:
        (re_mod.EXPORTS_DIR, re_mod.ETALON_VERSION,
         re_mod.generate_eyes, re_mod.load_snapshot_info) = saved


def test_html_stuck_lines_230b() -> None:
    """2.30b (bug46): конвертер HTML не зацикливается на строках, похожих
    на начало блока, но не взятых ни одной ветвью _render_lines. До
    правки такая строка останавливала набор абзаца, не сдвинув индекс:
    внешний цикл повторялся на ней без конца (экспорт чата AutoClaw
    «Сравнение двух системных» в HTML не заканчивался). Случаи: таблица
    без разделителя (7 строк на «|», как в реальном чате), «```» с
    текстом, «### » без текста, вид своего блока инструментов без
    закрывающей «</details>»; каждая строка на месте в выходе, до и
    после — обычный текст, с ним до пустой строки — один абзац.
    Настоящее начало блока абзац по-прежнему не переходит; обычная
    таблица с разделителем, заголовок, код, цитата, свой блок
    инструментов — как прежде. Обход одиночных строк и случайные наборы
    строк — движение вперёд при любом входе (и в оглавлении:
    turn_entries). Контрольное время: зависание через 60 секунд снимает
    процесс со стеком — иначе сьют стоял бы без конца и без итога."""
    import faulthandler
    import random

    import html_export

    def body(md: str) -> str:
        out = html_export.convert(md, title="Чат", lang="1")
        return out.split("<body>\n", 1)[1].rsplit("</body>", 1)[0]

    tool_open = "<details><summary>🔧 Bash — ok</summary>"
    faulthandler.dump_traceback_later(60, exit=True)
    try:
        # --- таблица без разделителя: 7 строк на «|», как в реальном чате
        pseudo = ["| Процессор          | AMD Ryzen 7 9700X, 8 ядер |",
                  "| Материнская плата  | Mini-ITX, чипсет B650 |",
                  "| Оперативная память | 64 ГБ DDR5-5600 |",
                  "| Накопитель         | SSD M.2 NVMe 1 ТБ |",
                  "| Кулер              | низкопрофильный, до 56 мм |",
                  "| Блок питания       | SFX, 600 Вт |",
                  "| Корпус             | SilverStone RVZ03 |"]
        got = body("текст до\n" + "\n".join(pseudo) + "\n\nтекст после\n")
        check("bug46: таблица без разделителя — абзац (текст до, 7 строк, "
              "текст после отдельным абзацем)",
              got == "<p>текст до<br>\n" + "<br>\n".join(pseudo)
              + "</p>\n<p>текст после</p>\n", got[:300])
        pos = [got.find(line) for line in pseudo]
        check("bug46: все 7 строк псевдотаблицы на месте, по порядку; "
              "таблицей не стала, пустых абзацев нет",
              all(p >= 0 for p in pos) and pos == sorted(pos)
              and "<table>" not in got and "<p></p>" not in got, str(pos))

        # --- «```» с текстом в той же строке
        got = body("до\n```python x = 1\nпосле\n")
        check("bug46: «```» с текстом — абзац с соседним текстом, не код",
              got == "<p>до<br>\n```python x = 1<br>\nпосле</p>\n"
              and "<pre>" not in got, got)

        # --- «### » без текста
        got = body("до\n### \nпосле\n")
        check("bug46: «### » без текста — абзац с соседним текстом, "
              "не заголовок",
              got == "<p>до<br>\n### <br>\nпосле</p>\n"
              and "<h3>" not in got, got)

        # --- вид своего блока инструментов без закрывающей — чужой текст
        got = body(f"до\n{tool_open}\nвнутри\n\nпосле\n")
        check("bug46: блок инструментов без «</details>» — текст абзацем",
              got == "<p>до<br>\n&lt;details&gt;&lt;summary&gt;🔧 Bash — "
              "ok&lt;/summary&gt;<br>\nвнутри</p>\n<p>после</p>\n"
              and "<details" not in got, got)

        # --- настоящие блоки — как прежде
        got = body("до\n| a | b |\n|---|---|\n| 1 | 2 |\n\nпосле\n")
        check("bug46: обычная таблица с разделителем — таблицей, как прежде",
              got == "<p>до</p>\n<table>\n<thead>\n<tr><th>a</th><th>b</th>"
              "</tr>\n</thead>\n<tbody>\n<tr><td>1</td><td>2</td></tr>\n"
              "</tbody>\n</table>\n<p>после</p>\n", got)
        got = body("текст\n| a | b |\n|---|---|\n| 1 | 2 |\n\nпосле\n")
        check("bug46: абзац не переходит настоящую таблицу (текст — свой "
              "абзац)", got.startswith("<p>текст</p>\n<table>\n"), got[:120])
        got = body("текст\n### Заголовок\n\n```python\nx = 1\n```\n\n> цитата\n\n"
                   f"до\n{tool_open}\nвнутри\n</details>\n\nпосле\n")
        check("bug46: заголовок, код, цитата, свой блок инструментов — "
              "как прежде",
              "<p>текст</p>\n<h3>Заголовок</h3>\n" in got
              and '<pre><code class="language-python">x = 1</code></pre>\n'
              in got
              and "<blockquote>\nцитата\n</blockquote>\n" in got
              and '<details class="tool"><summary>🔧 Bash — ok</summary>\n'
              "<p>внутри</p>\n</details>\n" in got
              and "<p>после</p>\n" in got, got)
        got = body("```\n| a |\n### \n```\n")
        check("bug46: те же строки внутри блока кода — код, как прежде",
              got == "<pre><code>| a |\n### </code></pre>\n"
              and "<p>" not in got, got)

        # --- как в реальном чате: ход пользователя, текст промпта и сразу
        # псевдотаблица (без пустой строки); оглавление строится
        real = ("### 1. Вы — 28.11.2026 16:15\n\nСравни две конфигурации\n"
                "Системный Блок 1.\n| Процессор | AMD |\n| Кулер | до 56 мм |\n"
                "\nСистемный Блок 2.\nКорпус mATX\n")
        out = html_export.convert(real, title="Чат", lang="1")
        check("bug46: чат с псевдотаблицей — файл собран, оглавление и "
              "якорь на месте",
              '<h3 id="t1">1. Вы — 28.11.2026 16:15</h3>\n' in out
              and 'href="#t1"' in out
              and ("<p>Сравни две конфигурации<br>\nСистемный Блок 1.<br>\n"
                   "| Процессор | AMD |<br>\n| Кулер | до 56 мм |</p>\n"
                   "<p>Системный Блок 2.<br>\nКорпус mATX</p>\n") in out,
              out[:400])
        check("bug46: текст промпта в оглавлении — до структурной строки, "
              "как прежде",
              html_export.turn_entries(real, lang="1")
              == [("1. Вы — 28.11.2026 16:15",
                   "Сравни две конфигурации Системный Блок 1.")],
              str(html_export.turn_entries(real, lang="1")))
        pack = html_export.convert_pack(
            "Пак", pack_label="Все диалоги (1)", lang="1", folder_name="",
            chats=[("AC-2026-11-28 Сравнение двух системных.html", "Чат",
                    html_export.turn_entries(real, lang="1"))])
        check("bug46: супероглавление пака с ходом чата — ссылка и текст "
              "промпта на месте",
              'href="AC-2026-11-28 Сравнение двух системных.html#t1"' in pack
              and "Сравни две конфигурации Системный Блок 1." in pack,
              pack[:300])

        # --- движение вперёд при любом входе: каждая «застрявшая» строка
        # отдельно — в начале, в конце, одна, между текстом, подряд две
        sweep = [("| a |", "| a |"), ("|", "|"), ("``` py x", "``` py x"),
                 ("### ", "### "), ("## ", "## "), ("# ", "# "),
                 ("#### ", "#### "), (tool_open, "&lt;details&gt;")]
        for line, frag in sweep:
            oks = []
            for md in (line, line + "\nпосле", "до\n" + line,
                       "до\n" + line + "\nпосле",
                       "до\n" + line + "\n" + line + "\nпосле"):
                got = body(md)
                oks.append(frag in got and "<p></p>" not in got
                           and ("до" not in md or "до" in got)
                           and ("после" not in md or "после" in got))
            check(f"bug46: строка {line!r} — в начале, в конце, одна, между "
                  "текстом, подряд две: файл собран, строка на месте",
                  all(oks), str(oks))
        pool = ["| a | b |", "|---|---|", "|", "```", "```python", "```x y",
                "### ", "### Заголовок", "## ", "# Титул", "#### ", "> ",
                "> цитата", "- пункт", "1. пункт", "---", "$$ x $$",
                tool_open, "</details>", "текст", "", "  отступ | a |",
                ">x", "``` ", "##### ", "####\t"]
        rnd = random.Random(2309)
        hung = False
        for _ in range(300):
            md = "\n".join(rnd.choice(pool)
                           for _ in range(rnd.randint(1, 14)))
            got = body(md)
            html_export.turn_entries(md, lang="1")
            hung = hung or "<p></p>" in got
        check("bug46: 300 случайных наборов из 25 видов строк — каждый файл "
              "собран (и оглавление), пустых абзацев нет", not hung)
    finally:
        faulthandler.cancel_dump_traceback_later()


def test_narration_service_230b() -> None:
    """2.30b (bug45): служебные вставки ZCode (::code-comment{…} и
    прочие) в «промежуточных репликах» — по тому же флажку «Добавлять
    вызов инструментов», что и ответ: сброшен — вместо вставки отдельной
    строкой краткая строка, поднят — дословно; пример внутри блока кода
    остаётся как был. Markdown (общий каркас, оба движка; цитаты «> » —
    после service_md) и TXT (делегат обоих движков — service_txt), HTML
    строится из Markdown. До правки реплики печатались прямо из
    turn.narration: «> ::code-comment{…}» и «::…» в файле при сброшенном
    флажке. Попутно: TXT движка ZCode с репликами собирается, надпись
    блока — на языке экспорта. JSON не трогается (вставка — данные).
    Без вставок — прежний вид."""
    import autoclaw_export as ae
    import html_export
    import turns as turns_mod
    import zcode_export as ze

    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.execute("create table s (id, title, directory, time_created, "
                "time_updated)")
    con.execute("insert into s values ('s','заголовок','C:/x',1000,2000)")
    con.execute("create table a (session_id, title, directory, deleted_at, "
                "archived_at, created_at, updated_at)")
    con.execute("insert into a values ('s','заголовок','C:/x',NULL,NULL,'','')")
    row_z = con.execute("select * from s").fetchone()
    row_a = con.execute("select * from a").fetchone()
    con.close()
    cc = ('::code-comment{title="[P2] Х" body="текст" file="src/app.py" '
          'start=1180 end=1182 priority=2}')
    in_code = '::code-comment{title="в коде" file="src/other.py" start=5}'
    piece = f"Смотрю файл.\n{cc}\n```\n{in_code}\n```\nГотово"
    brief = "Комментарии к коду (1): src/app.py:1180–1182"

    def turns_z(narration: list | None = None):
        return [turns_mod.ZcTurn(request="запрос", request_at=1000,
                                 narration=narration or [piece],
                                 answers=[turns_mod.ZcAnswer(text="ответ",
                                                             at=1500)])]

    def turns_a(narration: list | None = None):
        turn = turns_mod.Turn(request="запрос",
                              request_at="2026-01-01T10:00:00Z",
                              narration=narration or [piece])
        turn.answers.append(turns_mod.Answer(text="ответ",
                                             at="2026-01-01T10:00:05Z"))
        return [turn]

    engines = (("ZCode", ze, row_z, turns_z), ("AutoClaw", ae, row_a, turns_a))
    for name, eng, row, make in engines:
        for fmt, render in (("md", eng.render_markdown),
                            ("txt", eng.render_text)):
            off = render(row, make(), options=ExportOptions(
                fmt=fmt, lang="1", narration=True))
            on = render(row, make(), options=ExportOptions(
                fmt=fmt, lang="1", narration=True, tools=True))
            quote = "> " if fmt == "md" else ""
            check(f"bug45: {name}, {fmt} — флажок сброшен: вставка отдельной "
                  "строкой заменена краткой строкой, пример в блоке кода "
                  "как был",
                  f"{quote}{brief}\n" in off and cc not in off
                  and f"{quote}{in_code}\n" in off, off[-300:])
            check(f"bug45: {name}, {fmt} — флажок поднят: вставки дословно",
                  f"{quote}{cc}\n" in on and brief not in on, on[-300:])

    md_z = ze.render_markdown(row_z, turns_z(), options=ExportOptions(
        fmt="md", lang="1", narration=True))
    html = html_export.convert(md_z, title="Чат", lang="1")
    check("bug45: HTML (из Markdown) — флажок сброшен: в цитате краткая "
          "строка, вставки нет",
          brief in html and "[P2] Х" not in html
          and in_code in html, html[-400:])
    md_en = ze.render_markdown(row_z, turns_z(), options=ExportOptions(
        fmt="md", lang="2", narration=True))
    txt_en = ze.render_text(row_z, turns_z(), options=ExportOptions(
        fmt="txt", lang="2", narration=True))
    check("bug45: язык краткой строки — язык экспорта (en)",
          "> Code comments (1): src/app.py:1180–1182\n" in md_en
          and "Code comments (1): src/app.py:1180–1182" in txt_en,
          md_en[-200:])
    check("bug45: ZCode, TXT с репликами — файл собран, надпись блока на "
          "языке экспорта (en)",
          ze.t("reasoning", lang="2") + ":" in txt_en, txt_en[:200])

    # без вставок — прежний вид, флажок ничего не меняет
    plain = "строка 1\n**жирный**\n\nстрока 2"
    for name, eng, row, make, txt_view in (
            ("ZCode", ze, row_z, turns_z, "  › строка 1\nжирный\n\nстрока 2\n"),
            ("AutoClaw", ae, row_a, turns_a,
             "  › строка 1\n  › жирный\n  › \n  › строка 2\n")):
        md_off = eng.render_markdown(row, make([plain]), options=ExportOptions(
            fmt="md", lang="1", narration=True))
        md_on = eng.render_markdown(row, make([plain]), options=ExportOptions(
            fmt="md", lang="1", narration=True, tools=True))
        txt_off = eng.render_text(row, make([plain]), options=ExportOptions(
            fmt="txt", lang="1", narration=True))
        txt_on = eng.render_text(row, make([plain]), options=ExportOptions(
            fmt="txt", lang="1", narration=True, tools=True))
        check(f"bug45: {name} — реплика без вставок: цитаты «> » и txt как "
              "прежде, флажок файл не меняет",
              "> строка 1\n> **жирный**\n>\n> строка 2\n" in md_off
              and md_off == md_on and txt_view in txt_off
              and txt_off == txt_on, (md_off[-200:], txt_off[-200:]))

    # JSON — вставка данные: реплики дословно при любом флажке
    for tools in (False, True):
        payload_z = json.loads(json.dumps(ze.session_payload(
            row_z, turns_z(), options=ExportOptions(
                fmt="json", lang="1", narration=True, tools=tools)),
            ensure_ascii=False))
        payload_a = json.loads(json.dumps(ae.session_payload(
            row_a, turns_a(), options=ExportOptions(
                fmt="json", lang="1", narration=True, tools=tools)),
            ensure_ascii=False))
        check(f"bug45: JSON, флажок {'поднят' if tools else 'сброшен'} — "
              "реплики дословно (ZCode и AutoClaw)",
              payload_z["turns"][0]["narration"] == [piece]
              and payload_a["turns"][0]["narration"] == [piece],
              str(payload_z["turns"][0].get("narration"))[:200])


def test_lang_files_230b(tmp_base: Path) -> None:
    """2.30b: языковые файлы при старте — три бага (учебная папка через
    EXPORTCHAT_CONFIG_DIR, настоящие файлы не трогаются).

    bug38 — два файла под одним номером: читается первый по алфавиту (как
    прежде), о каждом прочем — сообщение (ключ lang_file_duplicate, поля
    num, used, skipped; тексты утверждены владельцем): duplicate_skips —
    по кортежу на каждый нечитаемый файл, file_notes — сообщения на
    текущем языке по порядку номеров; сам файл при этом не «битый».
    bug39 — перенос прежних имён читает файл тем же читателем, что и
    слот: lang_ru.cfg двухстрочного формата после старта читается как
    номер 1 без ошибки (прежде перенос проверял только JSON-объект, и
    файл оставался под прежним именем); читаются и прочие «старые»
    форматы; битый старый файл не переносится; байты не меняются.
    bug37 (часть i18n) — file_notes пересчитывается после set_lang:
    файл испортили при работающей программе — сообщение есть, на новом
    языке. Заводские файлы build/factory — равны заводским строкам
    (сьют release здесь не гоняется, а ключ новый)."""
    old_env = os.environ.get("EXPORTCHAT_CONFIG_DIR")
    box = tmp_base / "i18n_230b"
    shutil.rmtree(box, ignore_errors=True)
    box.mkdir(parents=True)
    os.environ["EXPORTCHAT_CONFIG_DIR"] = str(box)
    lfd = {num: i18n.BUILTIN[num]["lang_file_duplicate"] for num in
           i18n.LANG_SLOTS}
    try:
        # --- bug38: рядом с lang_english.2 лежит lang_francais.2 ----------
        i18n.write_factory("1", box / "lang_russian.1")
        i18n.write_factory("2", box / "lang_english.2")
        i18n.write_factory("3", box / "lang_chinese.3")
        fr_text = i18n.factory_text("2").replace(
            '"lang_name": "en"', '"lang_name": "fr"')
        (box / "lang_francais.2").write_text(fr_text, encoding="utf-8-sig")
        err = i18n.refresh("1")
        check("bug38: два файла номера 2 — читается lang_english.2, "
              "lang_francais.2 не читается (как прежде); файл не «битый»",
              err is False and i18n.broken_slots() == ()
              and i18n.lang_names() == ("ru", "en", "zh")
              and i18n.current_name() == "ru",
              f"{err}/{i18n.broken_slots()}/{i18n.lang_names()}")
        check("bug38: duplicate_skips — (номер, читаемый, нечитаемый)",
              i18n.duplicate_skips()
              == (("2", "lang_english.2", "lang_francais.2"),),
              str(i18n.duplicate_skips()))
        want_ru = lfd["1"].format(num="2", used="lang_english.2",
                                  skipped="lang_francais.2")
        check("bug38: file_notes называет оба файла (ru)",
              i18n.file_notes() == [want_ru], str(i18n.file_notes()))
        i18n.set_lang("2")
        check("bug38: сообщение на английском (текст владельца)",
              i18n.file_notes() == [lfd["2"].format(
                  num="2", used="lang_english.2",
                  skipped="lang_francais.2")], str(i18n.file_notes()))
        i18n.set_lang("3")
        check("bug38: сообщение на китайском (текст владельца)",
              i18n.file_notes() == [lfd["3"].format(
                  num="2", used="lang_english.2",
                  skipped="lang_francais.2")], str(i18n.file_notes()))
        i18n.set_lang("1")
        check("bug38: после возврата на «ru» — сообщение снова на русском",
              i18n.file_notes() == [want_ru], str(i18n.file_notes()))

        # ещё файл под номером 1 и битый первый по алфавиту под номером 3:
        # по одному сообщению на каждый нечитаемый файл, по порядку номеров
        (box / "lang_toscano.1").write_text(fr_text.replace(
            '"lang_name": "fr"', '"lang_name": "it"'), encoding="utf-8-sig")
        (box / "lang_a.3").write_text("битый файл", encoding="utf-8")
        err = i18n.refresh("1")
        check("bug38: ещё файл под номером 1 — читается первый по алфавиту "
              "(lang_russian.1), о втором запись; битый первый по алфавиту "
              "номера 3 — сам файл «битый», о втором запись",
              err is True and i18n.broken_slots() == ("3",)
              and i18n.current_lang() == "1"
              and i18n.duplicate_skips() == (
                  ("1", "lang_russian.1", "lang_toscano.1"),
                  ("2", "lang_english.2", "lang_francais.2"),
                  ("3", "lang_a.3", "lang_chinese.3")),
              f"{err}/{i18n.broken_slots()}/{i18n.duplicate_skips()}")
        notes = i18n.file_notes()
        check("bug38: file_notes — по порядку номеров: файл 1, файл 2, "
              "битый файл 3 и нечитаемый под его номером (2.32b, "
              "Р6.1.25.: в сообщении — файл и причина)",
              notes == [
                  lfd["1"].format(num="1", used="lang_russian.1",
                                  skipped="lang_toscano.1"),
                  want_ru,
                  i18n.BUILTIN["1"]["lang_file_error"].format(
                      num="3", file="lang_a.3",
                      reason=i18n.BUILTIN["1"]["lang_file_r_json"]),
                  lfd["1"].format(num="3", used="lang_a.3",
                                  skipped="lang_chinese.3")],
              str(notes))

        # --- bug37 (часть i18n): файл испортили при работающей программе --
        for p in sorted(box.glob("lang*")):
            p.unlink()
        for slot in i18n.LANG_SLOTS:
            i18n.write_factory(slot, box / f"lang.{slot}")
        i18n.refresh("1")
        check("bug37: целые файлы — сообщений нет",
              i18n.file_notes() == [] and i18n.duplicate_skips() == ()
              and i18n.broken_slots() == (), str(i18n.file_notes()))
        (box / "lang.2").write_text("битый файл", encoding="utf-8")
        check("bug37: set_lang перечитывает файлы — о битом файле 2 "
              "сообщение на русском (язык выбора; Р6.1.25.: файл и "
              "причина)",
              i18n.set_lang("1") is True
              and i18n.file_notes()
              == [i18n.BUILTIN["1"]["lang_file_error"].format(
                  num="2", file="lang.2",
                  reason=i18n.BUILTIN["1"]["lang_file_r_json"])],
              str(i18n.file_notes()))
        check("bug37: выбор номера с битым файлом («en») — встроенный "
              "английский, сообщение на нём",
              i18n.set_lang("2") is True and i18n.current_lang() == "2"
              and i18n.file_notes()
              == [i18n.BUILTIN["2"]["lang_file_error"].format(
                  num="2", file="lang.2",
                  reason=i18n.BUILTIN["2"]["lang_file_r_json"])],
              str(i18n.file_notes()))
        check("bug37: выбор «zh» — сообщение на китайском",
              i18n.set_lang("3")
              and i18n.file_notes()
              == [i18n.BUILTIN["3"]["lang_file_error"].format(
                  num="2", file="lang.2",
                  reason=i18n.BUILTIN["3"]["lang_file_r_json"])],
              str(i18n.file_notes()))

        # --- bug39: прежние имена — тем же читателем, что и слот ---------
        for p in sorted(box.glob("lang*")):
            p.unlink()
        # 2.32b (bug59, владелец: языковые файлы «с нуля»): прежний файл
        # старого формата (две служебные строки) больше НЕ переносится —
        # он битый и остаётся под прежним именем (прежняя проверка
        # «переносится и читается как старый» заменена: владелец отменил
        # старые форматы)
        two_lines = ("1\nru\n" + json.dumps(
            {**{k: v for k, v in i18n.BUILTIN["1"].items()
                if k != "lang_name"},
             "refresh": "Тест-двухстрочный"}, ensure_ascii=False) + "\n")
        raw_two = two_lines.encode("utf-8-sig")
        (box / "lang_ru.cfg").write_bytes(raw_two)
        err = i18n.refresh("1")
        check("2.32b (bug59): lang_ru.cfg старого двухстрочного формата "
              "НЕ переносится — файл слота 1 не появился, прежний на "
              "месте, сообщения о битом нет (слот 1 пуст)",
              err is False and (box / "lang_ru.cfg").read_bytes() == raw_two
              and not (box / "lang_ru.1").exists()
              and i18n.read_slot("1")[0] == "нет"
              and i18n.broken_slots() == () and i18n.file_notes() == [],
              f"{err}/{i18n.read_slot('1')[0]}/{i18n.broken_slots()}/"
              f"{i18n.current_lang()}")
        # файл «нового» формата под прежним именем — переносится и
        # читается как «новый»
        (box / "lang_ru.cfg").unlink()
        i18n.write_factory("1", box / "lang_ru.cfg")
        i18n.write_factory("2", box / "lang_en.cfg")
        i18n.write_factory("3", box / "lang_zh.cfg")
        i18n.refresh("1")
        check("bug39: lang_ru.cfg / lang_en.cfg / lang_zh.cfg «нового» "
              "формата — перенесены и читаются как номера 1, 2 и 3",
              not (box / "lang_ru.cfg").exists()
              and not (box / "lang_en.cfg").exists()
              and not (box / "lang_zh.cfg").exists()
              and i18n.read_slot("1")[0] == "новый"
              and i18n.read_slot("2")[0] == "новый"
              and i18n.read_slot("3")[0] == "новый"
              and i18n.broken_slots() == ()
              and i18n.lang_names() == ("ru", "en", "zh"),
              f"{i18n.read_slot('2')[0]}/{i18n.read_slot('3')[0]}/"
              f"{i18n.lang_names()}")
        keep = "1\nfr\n{ это не json\n".encode("utf-8-sig")
        (box / "lang_en.cfg").write_bytes(keep)
        i18n.refresh("1")
        check("bug39: битый старый файл не переносится, цель занята",
              (box / "lang_en.cfg").read_bytes() == keep
              and i18n.broken_slots() == (),
              (box / "lang_en.cfg").read_text(encoding="utf-8-sig"))
        (box / "lang_en.2").unlink()
        i18n.refresh("1")
        check("bug39: битый старый файл не переносится и при свободной "
              "цели — остаётся под прежним именем, файлом слота не стал",
              (box / "lang_en.cfg").read_bytes() == keep
              and not (box / "lang_en.2").exists()
              and i18n.broken_slots() == (),
              f"{(box / 'lang_en.cfg').exists()}/"
              f"{(box / 'lang_en.2').exists()}")
    finally:
        if old_env is None:
            os.environ.pop("EXPORTCHAT_CONFIG_DIR", None)
        else:
            os.environ["EXPORTCHAT_CONFIG_DIR"] = old_env

    # --- заводские файлы равны заводским строкам (как в test_release;
    # сьют release здесь не гоняется) — только чтение ---
    import labels
    factory = ROOT / "build" / "factory"
    for num in i18n.LANG_SLOTS:
        name = i18n.FACTORY_NAMES[num]
        raw = (factory / name).read_bytes()
        text = raw.decode("utf-8-sig")
        check(f"bug38: заводской {name} = заводским строкам i18n, с новым "
              "ключом; BOM и CRLF на месте",
              text.replace("\r\n", "\n") == i18n.factory_text(num)
              and raw[:3] == b"\xef\xbb\xbf"
              and "\r\n" in text
              and "\n" not in text.replace("\r\n", "")
              and '"lang_file_duplicate"' in text,
              f"{len(raw)} байт")
        # 2.30b (языковые файлы): «вшитые» запасы ОБОИХ хранилищ (окно —
        # i18n.BUILTIN, экспорт и оформление — labels.BUILTIN) равны
        # заводскому файлу текст в текст по каждому ключу — правило
        # владельца для релиза (наши три файла полные и совпадают с
        # запасом)
        doc = json.loads(re.sub(r"^\s*//.*$", "", text, flags=re.M))
        want = {"_version": i18n.FILE_FORMAT,
                "lang_name": i18n.SLOT_SHORT[num],
                **{k: v for k, v in i18n.BUILTIN[num].items()
                   if k != "lang_name"},
                **labels.BUILTIN[num]}
        check(f"2.30b: запас = заводскому {name} по каждому ключу "
              "(окно + экспорт, текст в текст)",
              doc == want,
              str([k for k in set(doc) | set(want)
                   if doc.get(k) != want.get(k)])[:200])


def test_lang_field_235rc(tmp_base: Path) -> None:
    """2.35rc (bug76 — замечание владельца 1 к 2.34b): в поле «Язык» —
    только языки с ЦЕЛЫМ файлом рядом с программой (встроенный текст без
    файла не предлагается); язык из настроек недоступен — берётся первый
    целый файл; целых файлов нет вовсе — три встроенных имени и
    встроенный английский, как прежде. Учебная папка через
    EXPORTCHAT_CONFIG_DIR, настоящие файлы не трогаются."""
    old_env = os.environ.get("EXPORTCHAT_CONFIG_DIR")
    box = tmp_base / "i18n_235rc"
    shutil.rmtree(box, ignore_errors=True)
    box.mkdir(parents=True)
    os.environ["EXPORTCHAT_CONFIG_DIR"] = str(box)
    names = ("lang_russian.1", "lang_english.2", "lang_chinese.3")
    try:
        # --- ноль файлов: как прежде — три встроенных имени --------------
        i18n.refresh("1")
        check("bug76: файлов нет — в поле три встроенных имени, старт на "
              "встроенном английском (номер 2)",
              i18n.lang_names() == ("ru", "en", "zh")
              and i18n.current_lang() == "2"
              and i18n.current_name() == "en"
              and i18n.tr("refresh") == "Update SQL database"
              and i18n.file_notes() == [],
              f"{i18n.lang_names()}/{i18n.current_lang()}/"
              f"{i18n.tr('refresh')!r}")

        # --- один файл (номер 2): в поле только он ------------------------
        i18n.write_factory("2", box / names[1])
        err = i18n.refresh("1")
        check("bug76: один файл lang_english.2 — в поле только «en» "
              "(встроенные ru и zh не предлагаются); сохранённый номер 1 "
              "недоступен → первый целый файл (2); номер в настройках "
              "не меняется",
              err is False and i18n.lang_names() == ("en",)
              and i18n.current_lang() == "2"
              and i18n.current_name() == "en"
              and i18n.tr("refresh") == "Update SQL database"
              and i18n.num_of_name("en") == "2"
              and i18n.num_of_name("ru") == "1"
              and i18n.settings_lang() == "1",
              f"{err}/{i18n.lang_names()}/{i18n.current_lang()}/"
              f"{i18n.settings_lang()}")

        # --- два файла (1, 2): сохранённый номер 3 исчез ------------------
        i18n.write_factory("1", box / names[0])
        err = i18n.refresh("3")
        check("bug76: два файла — в поле «ru», «en»; сохранённый номер 3 "
              "недоступен → первый целый файл (1); номер в настройках "
              "не меняется",
              err is False and i18n.lang_names() == ("ru", "en")
              and i18n.current_lang() == "1"
              and i18n.current_name() == "ru"
              and i18n.tr("refresh") == "Обновить SQL базу"
              and i18n.settings_lang() == "3",
              f"{err}/{i18n.lang_names()}/{i18n.current_lang()}/"
              f"{i18n.settings_lang()}")

        # файл добавили на диск без refresh — список «при открытии поля»
        # (scan_lang_names) видит его, состояние модуля не меняется
        i18n.write_factory("3", box / names[2])
        check("bug76: файл добавлен при работающей программе — "
              "scan_lang_names видит «zh» без refresh, список поля и "
              "язык не изменились",
              i18n.scan_lang_names() == ("ru", "en", "zh")
              and i18n.lang_names() == ("ru", "en")
              and i18n.num_of_name("zh") == "3"
              and i18n.current_lang() == "1",
              f"{i18n.scan_lang_names()}/{i18n.lang_names()}/"
              f"{i18n.num_of_name('zh')}")

        # --- три файла: сохранённый номер действует ------------------------
        i18n.write_factory("3", box / names[2])
        err = i18n.refresh("3")
        check("bug76: три файла — в поле ru, en, zh; сохранённый номер 3 "
              "действует",
              err is False and i18n.lang_names() == ("ru", "en", "zh")
              and i18n.current_lang() == "3"
              and i18n.current_name() == "zh",
              f"{err}/{i18n.lang_names()}/{i18n.current_lang()}")

        # --- файл сохранённого номера битый, два целых ----------------------
        (box / names[0]).write_text("битый файл", encoding="utf-8")
        err = i18n.refresh("1")
        check("bug76: файл сохранённого номера битый — берётся первый "
              "целый (2), в поле en и zh, сообщение о битом на английском",
              err is True and i18n.current_lang() == "2"
              and i18n.lang_names() == ("en", "zh")
              and i18n.broken_slots() == ("1",)
              and i18n.settings_lang() == "1"
              and i18n.file_notes()
              == [i18n.BUILTIN["2"]["lang_file_error"].format(
                  num="1", file=names[0],
                  reason=i18n.BUILTIN["2"]["lang_file_r_json"])],
              f"{err}/{i18n.lang_names()}/{i18n.current_lang()}/"
              f"{i18n.file_notes()}")

        # --- файл новее программы — номер не предлагается -------------------
        (box / names[0]).write_text(
            json.dumps({"_version": 99, "lang_name": "xx"}),
            encoding="utf-8")
        err = i18n.refresh("1")
        check("bug76: файл сохранённого номера новее программы — в поле en "
              "и zh, первый целый (2)",
              err is True and i18n.lang_names() == ("en", "zh")
              and i18n.current_lang() == "2"
              and i18n.newer_slots() == (("1", names[0]),),
              f"{err}/{i18n.lang_names()}/{i18n.newer_slots()}")

        # --- одинаковые имена — с номером файла, только у целых -------------
        (box / names[0]).unlink()
        same = i18n.factory_text("3").replace('"lang_name": "zh"',
                                              '"lang_name": "xx"')
        (box / names[2]).write_text(same, encoding="utf-8-sig")
        same2 = i18n.factory_text("2").replace('"lang_name": "en"',
                                               '"lang_name": "xx"')
        (box / names[1]).write_text(same2, encoding="utf-8-sig")
        i18n.refresh("2")
        check("bug76: одинаковые имена у целых файлов 2 и 3 (файла 1 нет) "
              "— «xx 2», «xx 3»; имени без файла в поле нет",
              i18n.lang_names() == ("xx 2", "xx 3")
              and i18n.current_name() == "xx 2"
              and i18n.num_of_name("xx 3") == "3"
              and i18n.num_of_name("ru") == "1",
              f"{i18n.lang_names()}/{i18n.current_name()}")
        i18n.set_lang("3")
        check("bug76: ручной выбор предложенного «xx 3» — номер 3, в "
              "настройках «3»",
              i18n.current_lang() == "3" and i18n.current_name() == "xx 3"
              and i18n.settings_lang() == "3",
              f"{i18n.current_lang()}/{i18n.settings_lang()}")
    finally:
        if old_env is None:
            os.environ.pop("EXPORTCHAT_CONFIG_DIR", None)
        else:
            os.environ["EXPORTCHAT_CONFIG_DIR"] = old_env


def test_colwidth_235rc() -> None:
    """2.35rc (bug77 — замечание владельца 2 к 2.34b): ширины столбцов при
    расширении списка — по числу невидимых литер (gui/colwidth: чистая
    арифметика, без Tk). Модель: литера ширины cw, видна, когда в столбце
    помещается больше max(10 % cw, 2 px) её ширины; поля ячейки 8 px."""
    from gui import colwidth as cw

    check("bug77: границы литер строки — cw·i + max(0,1·cw, 2)",
          cw.letter_bounds(28, 4) == [2, 9, 16, 23]
          and cw.letter_bounds(60, 2) == [3, 33]
          and cw.letter_bounds(28, 0) == [] and cw.letter_bounds(0, 3) == [],
          str(cw.letter_bounds(28, 4)))
    check("bug77: литера видна частично — считается невидимой (порог — "
          "10 % ширины литеры или 2 px, что больше)",
          cw.visible_count(cw.letter_bounds(7, 1), cw.CELL_PAD + 2) == 0
          and cw.visible_count(cw.letter_bounds(7, 1), cw.CELL_PAD + 3) == 1
          and cw.visible_count(cw.letter_bounds(60, 2), cw.CELL_PAD + 3) == 0
          and cw.visible_count(cw.letter_bounds(60, 2), cw.CELL_PAD + 4) == 1)
    order = ["p", "t", "d"]
    full = cw.make_plan({"p": [(100, 10)], "t": [(40, 4)], "d": [(20, 2)]})
    check("bug77: план — по столбцу границы литер по возрастанию",
          full == {"p": [10 * i + 2 for i in range(10)],
                   "t": [10 * i + 2 for i in range(4)],
                   "d": [10 * i + 2 for i in range(2)]}, str(full))
    # всё видно (p: 108 px, t: 58, d: 48) — расширение пропорционально
    all_visible = {"p": 108, "t": 58, "d": 48}
    got = cw.grow_widths(order, all_visible, cw.make_cells({"p": [(100, 10)], "t": [(40, 4)], "d": [(20, 2)]}), 30, 24)
    check("bug77: всё видно — добавленная ширина делится пропорционально "
          "текущим ширинам",
          got == {"p": 123, "t": 66, "d": 55}
          and sum(got.values()) == sum(all_visible.values()) + 30,
          str(got))
    # один столбец с обрезком: t (10 литер, видно 3), p и d видны целиком
    cells = {"p": [(100, 10)], "t": [(100, 10)], "d": [(20, 2)]}
    plan = cw.make_plan(cells)
    widths = {"p": 108, "t": 38, "d": 48}
    check("bug77: до расширения — у «t» 7 невидимых литер, у остальных 0",
          [len(plan[c]) - cw.visible_count(plan[c], widths[c])
           for c in order] == [0, 7, 0])
    got = cw.grow_widths(order, widths, cw.make_cells(cells), 21, 24)
    check("bug77: один столбец с обрезком — вся добавленная ширина ему "
          "(шаги до следующих литер: 3, 10, 10 px; остаток 8 — ему же)",
          got == {"p": 108, "t": 59, "d": 48}
          and cw.visible_count(plan["t"], got["t"]) == 5,
          str(got))
    check("bug77: обрезок короче шага — литера остаётся невидимой, "
          "остаток всё равно столбцу с обрезком",
          cw.grow_widths(order, widths, cw.make_cells(cells), 1, 24) == {"p": 108, "t": 39,
                                                        "d": 48}
          and cw.visible_count(plan["t"], 39) == 3)
    # несколько столбцов: p — 5 невидимых, t — 9, d — всё видно
    cells = {"p": [(100, 10)], "t": [(120, 12)], "d": [(20, 2)]}
    plan = cw.make_plan(cells)
    widths = {"p": 58, "t": 38, "d": 48}
    got = cw.grow_widths(order, widths, cw.make_cells(cells), 33, 24)
    check("bug77: несколько столбцов — сначала тот, где больше всего "
          "невидимых литер (t: четыре литеры, 33 px)",
          got == {"p": 58, "t": 71, "d": 48}
          and [len(plan[c]) - cw.visible_count(plan[c], got[c])
               for c in order] == [5, 5, 0],
          str(got))
    got = cw.grow_widths(order, widths, cw.make_cells(cells), 36, 24)
    check("bug77: при равенстве — первый по порядку (p: одна литера, 3 px)",
          got == {"p": 61, "t": 71, "d": 48}
          and [len(plan[c]) - cw.visible_count(plan[c], got[c])
               for c in order] == [4, 5, 0],
          str(got))
    got = cw.grow_widths(order, widths, cw.make_cells(cells), 46, 24)
    check("bug77: очередь выравнивает число невидимых литер (следующая — "
          "у t)",
          got == {"p": 61, "t": 81, "d": 48}
          and [len(plan[c]) - cw.visible_count(plan[c], got[c])
               for c in order] == [4, 4, 0],
          str(got))
    got = cw.grow_widths(order, widths, cw.make_cells(cells), 116, 24)
    check("bug77: 116 px — у p всё видно, у t осталась одна литера, d не "
          "тронут",
          got == {"p": 101, "t": 111, "d": 48}
          and [len(plan[c]) - cw.visible_count(plan[c], got[c])
               for c in order] == [0, 1, 0],
          str(got))
    check("bug77: 126 px — во всех столбцах все литеры видны",
          cw.grow_widths(order, widths, cw.make_cells(cells), 126, 24)
          == {"p": 101, "t": 121, "d": 48},
          str(cw.grow_widths(order, widths, cw.make_cells(cells), 126, 24)))
    check("bug77: всё видно — остаток 10 px пропорционально "
          "(101, 121, 48)",
          cw.grow_widths(order, widths, cw.make_cells(cells), 136, 24)
          == {"p": 105, "t": 125, "d": 50},
          str(cw.grow_widths(order, widths, cw.make_cells(cells), 136, 24)))
    # сжатие — пропорционально текущим ширинам, литеры не считаются
    check("bug77: сжатие — все столбцы на один коэффициент, разница — "
          "последнему",
          cw.scale_widths(order, {"p": 81, "t": 81, "d": 48}, 110, 24)
          == {"p": 42, "t": 42, "d": 26},
          str(cw.scale_widths(order, {"p": 81, "t": 81, "d": 48}, 110, 24)))
    # инварианты: столбцы не сжимаются, сумма ровно прежняя + extra
    order7 = list("abcdefg")
    plan7 = cw.make_plan({name: [(7 * n, n) for n in range(3, 30)]
                          for name in order7})
    base7 = {name: 30 for name in order7}
    bad7 = []
    for extra in range(0, 600, 7):
        new7 = cw.grow_widths(order7, base7, cw.make_cells({name: [(7 * n, n) for n in range(3, 30)]
                          for name in order7}), extra, 24)
        if (any(new7[c] < base7[c] for c in order7)
                or sum(new7.values()) != sum(base7.values()) + extra):
            bad7.append((extra, new7))
    check("bug77: инварианты на 86 расширениях (0…599 px): ни один столбец "
          "не сжался, сумма = прежняя + добавленная", not bad7, str(bad7[:1]))


def test_colwidth_236rc() -> None:
    """2.36rc (bug77 — число невидимых литер столбца по самой обрезанной
    строке; bug80 — тяга границы, сохранённые ширины, подгонка под окно).
    Чистая арифметика (gui/colwidth), без Tk. Модель та же, что в
    test_colwidth_235rc: литера видна, когда внутренняя ширина столбца
    больше i·cw + max(0,1·cw, 2); поля ячейки 8 px."""
    from gui import colwidth as cw

    # дата: 16 литер по 5 px; «Чат»: 50 литер по 6 px
    date = (80, 16)
    title = (300, 50)
    cells = {"chat": [title, title], "upd": [date] * 100}
    plan = cw.make_cells(cells)
    order = ["chat", "upd"]
    widths = {"chat": 40, "upd": 40}         # внутри 32 px
    check("bug77 (2.36rc): число невидимых литер — по самой обрезанной строке "
          "(«Чат» 45, дата 10; сумма по строкам была бы 90 против 1000)",
          cw.hidden_letters(plan["chat"], 40) == 45
          and cw.hidden_letters(plan["upd"], 40) == 10
          and [len(b) - cw.visible_count(b, 40)
               for b in cw.make_plan(cells).values()] == [90, 1000],
          str([cw.hidden_letters(plan[c], 40) for c in order]))
    check("bug77 (2.36rc): строк нет — невидимых литер 0",
          cw.hidden_letters([], 40) == 0
          and cw.hidden_letters([[]], 40) == 0)
    got = cw.grow_widths(order, widths, plan, 30, 24)
    check("bug77 (2.36rc): дата обрезана на 10 литер в каждой из 100 строк, "
          "«Чат» — на 45 в двух: +30 px получает только «Чат», «Обновлён» стоит",
          got == {"chat": 70, "upd": 40},
          str(got))
    # очередь: «Обновлён» получает ширину, только когда обрезок «Чата»
    # стал не больше его (10); инварианты — ни один не сжался, сумма точна
    bad = []
    for extra in range(0, 400, 13):
        new = cw.grow_widths(order, widths, plan, extra, 24)
        if (any(new[c] < widths[c] for c in order)
                or sum(new.values()) != sum(widths.values()) + extra
                or (new["upd"] != widths["upd"]
                    and cw.hidden_letters(plan["chat"], new["chat"])
                    > cw.hidden_letters(plan["upd"], widths["upd"]))):
            bad.append((extra, new))
    check("bug77 (2.36rc): 31 расширение (0…399 px) — сумма точна, никто не "
          "сжался; дата растёт лишь после того, как обрезок «Чата» не больше "
          "её (10)", not bad, str(bad[:1]))
    check("bug77 (2.36rc): +211 px — всё «Чату» (обрезок 45 → 9), дата "
          "не тронута",
          cw.grow_widths(order, widths, plan, 211, 24)
          == {"chat": 251, "upd": 40}
          and cw.hidden_letters(plan["chat"], 251) == 9,
          str(cw.grow_widths(order, widths, plan, 211, 24)))
    late = cw.grow_widths(order, widths, plan, 219, 24)
    check("bug77 (2.36rc): +219 px — дальше черед: дата +1 px (обрезок 10 → "
          "9), «Чат» +6 px (9 → 8), остаток — дате («Чат» 257, дата 42)",
          late == {"chat": 257, "upd": 42}, str(late))
    full = {"chat": 310, "upd": 90}
    check("bug77 (2.36rc): всё видно — добавка пропорционально ширинам",
          cw.grow_widths(order, full, plan, 40, 24) == {"chat": 341, "upd": 99},
          str(cw.grow_widths(order, full, plan, 40, 24)))

    # --- bug80: тяга границы --------------------------------------------
    names = ["a", "b", "c"]
    base = {"a": 100, "b": 100, "c": 100}
    mins = {"a": 24, "b": 24, "c": 24}
    check("bug80: граница правее «b» на +40 px — меняются только «b» и «c», "
          "сумма ширин прежняя (правый край на месте)",
          cw.drag_widths(names, base, 1, 40, mins)
          == {"a": 100, "b": 140, "c": 60}
          and base == {"a": 100, "b": 100, "c": 100})
    check("bug80: граница правее «a» на −200 px — «a» не уже минимума, "
          "остаток снимает «b», «c» не тронут",
          cw.drag_widths(names, base, 0, -200, mins)
          == {"a": 24, "b": 176, "c": 100}
          and cw.drag_widths(names, base, 0, -10, mins)
          == {"a": 90, "b": 110, "c": 100})
    check("bug80: граница правее «b» на +500 px — «c» не уже минимума, "
          "остальное получает «b»",
          cw.drag_widths(names, base, 1, 500, mins)
          == {"a": 100, "b": 176, "c": 24})
    check("bug80: правая граница последнего столбца — край окна, не тянется",
          cw.drag_widths(names, base, 2, 100, mins) == base
          and cw.drag_widths(names, base, 2, -100, mins) == base
          and cw.drag_widths(names, base, -1, 100, mins) == base)
    check("bug80: минимумы — свои у каждого столбца («☑» не уже 36)",
          cw.drag_widths(names, base, 0, -200, {"a": 36, "b": 24, "c": 24})
          == {"a": 36, "b": 164, "c": 100})

    # --- bug80: сохранённые ширины и подгонка под окно -------------------
    small = cw.make_cells({"chat": [(100, 10)], "upd": [(20, 2)]})
    check("bug80: окно уже сохранённых ширин — пропорциональное сжатие "
          "(как при тяге окна), сумма = ширине",
          cw.fit_widths(order, {"chat": 500, "upd": 100}, 300, plan, 24)
          == {"chat": 250, "upd": 50})
    check("bug80: окно шире сохранённых — добавка по невидимым литерам",
          cw.fit_widths(order, widths, 110, plan, 24) == {"chat": 70, "upd": 40})
    check("bug80: всё видно — добавка пропорционально ширинам",
          cw.fit_widths(order, {"chat": 108, "upd": 48}, 186, small, 24)
          == {"chat": 129, "upd": 57})
    check("bug80: округлительная разница — последнему столбцу, сумма точна",
          cw.fit_widths(["a", "b", "c"], {"a": 101, "b": 101, "c": 101}, 302,
                        {}, 24) == {"a": 101, "b": 101, "c": 100})
    check("bug80: сохранённые ширины целы — словарь ровно по столбцам, "
          "ширины не меньше минимума",
          cw.valid_saved({"title": 300, "check": 36}, ["check", "title"],
                         {"check": 36, "title": 24})
          == {"title": 300, "check": 36}
          and cw.valid_saved({"title": cw.MAX_WIDTH}, ["title"], {"title": 24})
          == {"title": cw.MAX_WIDTH})
    check("bug80: сохранённых нет, чужой набор столбцов или мусор — None "
          "(старт по ширинам по умолчанию)",
          all(cw.valid_saved(bad, ["check", "title"], {"check": 36, "title": 24})
              is None
              for bad in (None, [], "", {}, {"check": 36}, {"check": 36, "title": 300, "x": 5},
                          {"check": 35, "title": 300}, {"check": 36, "title": 23},
                          {"check": 36, "title": True}, {"check": 36, "title": 300.0},
                          {"check": 36, "title": cw.MAX_WIDTH + 1}, "title")))


def test_colwidth_238rc() -> None:
    """2.38rc (bug81 — тяга границы через несжимаемые столбцы). Чистая
    арифметика (gui/colwidth.drag_widths), без Tk: соседний столбец уже
    минимальной ширины — сжимается следующий за ним, до края таблицы;
    освобождённое получает столбец по ту сторону границы; сумма ширин
    и минимумы неизменны. Проверки bug80 (два сжимаемых соседа) — в
    test_colwidth_236rc, их ожидания новые правила не меняют."""
    from gui import colwidth as cw

    names = ["a", "b", "c"]
    mins = {"a": 24, "b": 24, "c": 24, "d": 24}
    # --- bug81 (2.38rc): тяга через несжимаемые столбцы -------------------
    chain = ["a", "b", "c", "d"]
    tight = {"a": 100, "b": 24, "c": 24, "d": 100}     # «b» и «c» на минимуме
    check("bug81 (2.38rc): граница «a|b» вправо на +10 — «b» и «c» на "
          "минимуме, сжимается следующий за ними «d»; «a» +10, «d» −10",
          cw.drag_widths(chain, tight, 0, 10, mins)
          == {"a": 110, "b": 24, "c": 24, "d": 90}
          and tight == {"a": 100, "b": 24, "c": 24, "d": 100})
    check("bug81 (2.38rc): та же граница на +90 — «d» отдаёт до минимума "
          "(76), граница встаёт: «a» 176, «d» 24, сумма прежняя",
          cw.drag_widths(chain, tight, 0, 90, mins)
          == {"a": 176, "b": 24, "c": 24, "d": 24}
          and sum(cw.drag_widths(chain, tight, 0, 90, mins).values())
          == sum(tight.values()))
    check("bug81 (2.38rc): та же граница далеко вправо (+5000) — сжимать "
          "некому, сдвиг только на найденное (76)",
          cw.drag_widths(chain, tight, 0, 5000, mins)
          == {"a": 176, "b": 24, "c": 24, "d": 24})
    check("bug81 (2.38rc): граница «c|d» влево на −200 — «c» и «b» на "
          "минимуме, сжимается «a» до 24; всё освобождённое (76) получает "
          "«d» — столбец справа от границы",
          cw.drag_widths(chain, tight, 2, -200, mins)
          == {"a": 24, "b": 24, "c": 24, "d": 176})
    check("bug81 (2.38rc): граница «c|d» влево на −30 — «c» и «b» на "
          "минимуме, «a» −30, «d» +30",
          cw.drag_widths(chain, tight, 2, -30, mins)
          == {"a": 70, "b": 24, "c": 24, "d": 130})
    loose = {"a": 100, "b": 50, "c": 100}
    check("bug81 (2.38rc): влево на −150 через «b» (может 26) и «a» (может "
          "76) — оба отдают по порядку до минимума, «c» получает 102",
          cw.drag_widths(names, loose, 1, -150, mins)
          == {"a": 24, "b": 24, "c": 202})
    check("bug81 (2.38rc): вправо на +150 через «b» (может 26) и «c» (может "
          "76) — «a» получает 102",
          cw.drag_widths(names, loose, 0, 150, mins)
          == {"a": 202, "b": 24, "c": 24})
    check("bug81 (2.38rc): цепочка из трёх несжимаемых подряд («☑» 36 и два "
          "по 24) — тянуть влево некому, ширины те же; «☑» шире минимума — "
          "сжимается до СВОЕГО минимума 36, остальное «d»",
          cw.drag_widths(["k", "b", "c", "d"], {"k": 36, "b": 24, "c": 24, "d": 100},
                         2, -50, {"k": 36, "b": 24, "c": 24, "d": 24})
          == {"k": 36, "b": 24, "c": 24, "d": 100}
          and cw.drag_widths(["k", "b", "c", "d"], {"k": 100, "b": 24, "c": 24, "d": 100},
                             2, -200, {"k": 36, "b": 24, "c": 24, "d": 24})
          == {"k": 36, "b": 24, "c": 24, "d": 164}
          and cw.drag_widths(["k", "b", "c", "d"], {"k": 36, "b": 36, "c": 36, "d": 100},
                             0, 100, {"k": 36, "b": 36, "c": 36, "d": 24})
          == {"k": 112, "b": 36, "c": 36, "d": 24})
    check("bug81 (2.38rc): всё на минимумах — граница любой тяги стоит; "
          "dx = 0 и край окна — ширины те же",
          cw.drag_widths(names, mins, 0, 100, mins) == mins
          and cw.drag_widths(names, mins, 1, -100, mins) == mins
          and cw.drag_widths(names, loose, 1, 0, mins) == loose
          and cw.drag_widths(names, loose, 2, 100, mins) == loose)
    bad81 = []
    for idx in range(len(names) - 1):
        for dx in range(-400, 401, 7):
            got81 = cw.drag_widths(names, loose, idx, dx, mins)
            left81 = names[:idx + 1]
            old81 = sum(loose[c] for c in left81)
            slack81 = sum(loose[c] - mins[c]
                          for c in (names[idx + 1:] if dx > 0 else left81))
            want81 = min(abs(dx), slack81)
            getter81 = names[idx if dx > 0 else idx + 1]
            untouched81 = left81[:-1] if dx > 0 else names[idx + 2:]
            if (any(got81[c] < mins[c] for c in names)
                    or sum(got81.values()) != sum(loose.values())
                    or sum(got81[c] for c in left81) - old81
                    != (want81 if dx > 0 else -want81)
                    or got81[getter81] - loose[getter81] != want81
                    or any(got81[c] != loose[c] for c in untouched81)):
                bad81.append((idx, dx, got81))
    check("bug81 (2.38rc): 230 тяг (2 границы × −400…400 px) — никто не уже "
          "минимума, сумма точна, граница сдвигается ровно на dx, пока есть "
          "что сжимать; растёт один столбец по ту сторону границы, прочие "
          "не тронуты",
          not bad81, str(bad81[:1]))


def test_ctx_window_238rc() -> None:
    """2.38rc (bug82 — настоящее окно контекста чата ZCode). Формула
    порога автосжатия и обратный ход (окно из порога части уплотнения),
    краткая запись окна, строка контекста с полем {w} (в том числе старый
    языковой файл с вшитым «1М»), порядок источников context_window на
    учебной базе: правило провайдера → уплотнения самого чата →
    уплотнения той же пары «провайдер, модель» (не меньше двух) → карта
    моделей; окно меньше контекста — отвергается. Числа — из копии
    настоящей базы (порог 447 000 у чата «idle hooks test»)."""
    import json
    import os
    import sqlite3
    import tempfile
    import labels
    import langfmt
    import zcode_export as ze

    check("bug82: порог автосжатия — как в ядре ZCode (500 000 и вывод "
          "128 000 → 447 000; 1М → 907 000; 200 000 и 30 000 → 166 000; "
          "вывод не задан → 955 000)",
          [ze.compaction_threshold(500_000, 128_000),
           ze.compaction_threshold(1_000_000, 128_000),
           ze.compaction_threshold(200_000, 30_000),
           ze.compaction_threshold(1_000_000)]
          == [447_000, 907_000, 166_000, 955_000])
    got = [ze.window_from_threshold(t) for t in
           (447_000, 457_000, 166_000, 907_000, 955_000, 228_500, 94_000,
            123_456, 487_000, 0, None, "447000", True)]
    check("bug82: порог → окно: 447 000 и 457 000 → 500 000, 166 000 → "
          "200 000, 907 000 и 955 000 → 1 000 000, 228 500 → 262 500, "
          "94 000 → 128 000; чужой порог, ноль и мусор — None",
          got == [500_000, 500_000, 200_000, 1_000_000, 1_000_000, 262_500,
                  128_000, None, None, None, None, None, None], str(got))
    check("bug82: порог → окно при известном максимуме вывода — точно: "
          "457 000 при 30 000 → 500 000, 447 000 при 30 000 → None",
          [ze.window_from_threshold(457_000, 30_000),
           ze.window_from_threshold(447_000, 128_000),
           ze.window_from_threshold(447_000, 30_000),
           ze.window_from_threshold(166_000, 128_000)]
          == [500_000, 500_000, None, 200_000])
    check("bug82: окно кратно, десятичные единицы: «500К», «1М», «200К», "
          "«263К», «1.5М»; английский — «500K»",
          [langfmt.fmt_window_dec(n, lang) for lang, n in
           (("1", 500_000), ("1", 1_000_000), ("1", 200_000), ("1", 262_500),
            ("1", 1_500_000), ("2", 500_000))]
          == ["500К", "1М", "200К", "263К", "1.5М", "500K"])
    st = {"context": 75_052, "total_spent": 82_803_851,
          "model": "GLM-5.3", "window": 500_000}
    check("bug82: строка контекста — доля от настоящего окна (500К → "
          "15.0 %) на трёх языках",
          ze.token_header_lines(st, lang="1")
          == ["Контекст чата: 75 052 токена (15.0%/500К)",
              "Всего израсходовано: 82 803 851 токен"]
          and ze.token_header_lines(st, lang="2")
          == ["Chat context: 75,052 tokens (15.0%/500K)",
              "Total spent: 82,803,851 tokens"]
          and ze.token_header_lines(st, lang="3")[0]
          == "聊天上下文：75 052 token（15.0%/500K）",
          str(ze.token_header_lines(st, lang="1")) + str(ze.token_header_lines(st, lang="2"))
          + str(ze.token_header_lines(st, lang="3")))
    check("bug82: окно 1М — та же строка с 1М (7.5 %); окна нет — без доли",
          ze.token_header_lines({**st, "window": 1_000_000}, lang="1")[0]
          == "Контекст чата: 75 052 токена (7.5%/1М)"
          and ze.token_header_lines({**st, "window": None}, lang="1")[0]
          == "Контекст чата: 75 052 токена"
          and ze.token_header_lines({**st, "window": 0}, lang="1")[0]
          == "Контекст чата: 75 052 токена")
    check("bug82: словарь без ключа window — окно по карте моделей, как "
          "прежде (2.8%/1М); модели нет в карте — без доли",
          ze.token_header_lines({"context": 28_019, "model": "GLM-5.3"},
                                lang="1")
          == ["Контекст чата: 28 019 токенов (2.8%/1М)"]
          and ze.token_header_lines({"context": 28_019, "model": "GLM-4"},
                                    lang="1") == ["Контекст чата: 28 019 токенов"])
    saved = labels._RUNTIME
    try:
        labels.set_runtime_tables(
            {num: {**labels.BUILTIN[num], "fmt_ctx_zc_window": "{v} ({p}%/1М)"}
             for num in ("1", "2", "3")})
        stale = ze.token_header_lines(st, lang="1")[0]
    finally:
        labels.set_runtime_tables(saved)
    check("bug82: старый языковой файл (в шаблоне вшито «1М») — окно всё "
          "равно настоящее",
          stale == "Контекст чата: 75 052 токена (15.0%/500К)", stale)

    def base() -> sqlite3.Connection:
        con = sqlite3.connect(":memory:")
        con.executescript(
            "create table part (id text, message_id text, session_id text, "
            "time_created int, time_updated int, data text, sequence int);"
            "create table model_usage (id text primary key, session_id text, "
            "query_source text, input_tokens int, output_tokens int, "
            "started_at int, provider_total_tokens int, computed_total_tokens int, "
            "model_id text, provider_id text);")
        return con

    def turn(con: sqlite3.Connection, sid: str, at: int, context: int,
             model: str, provider: str) -> None:
        con.execute("insert into model_usage values (?,?,?,?,?,?,?,?,?,?)",
                    (f"u{at}{sid}", sid, "main_turn", context, 0, at, context,
                     context, model, provider))

    def compact(con: sqlite3.Connection, sid: str, at: int,
                threshold: int) -> None:
        con.execute("insert into part values (?,?,?,?,?,?,?)",
                    (f"p{at}{sid}", f"m-{sid}", sid, at, at,
                     json.dumps({"type": "compaction",
                                 "compactBoundary": {"autoCompactThreshold": threshold}}), 0))

    real_catalog = ze.catalog_path
    ze.catalog_path = lambda: None     # учебная база: без каталога машины
    p1, p2 = "acct:idle", "acct:code"
    con = base()
    turn(con, "A", 100, 300_000, "GLM-5.3", p1)
    compact(con, "A", 200, 447_000)
    turn(con, "A", 300, 300_000, "GLM-5.3", p1)
    turn(con, "B", 100, 200_000, "GLM-5.3", p1)      # не сжимался
    compact(con, "C", 50, 447_000)
    turn(con, "C", 60, 100_000, "GLM-5.3", p1)
    turn(con, "D", 100, 600_000, "GLM-5.4", p2)      # другой тариф
    turn(con, "E", 100, 50_000, "GLM-5.3-Flash", p1)  # пара без уплотнений
    turn(con, "F", 100, 600_000, "GLM-5.3", p1)      # больше окна 500К

    def window_of(sid: str) -> int | None:
        return ze.token_stats_zc(con, sid)[sid].get("window")

    check("bug82: окно чата — свои уплотнения (A, C: 500 000), несжатый "
          "чат той же пары (B: 500 000 по двум уплотнениям), прочие пары — "
          "карта (D, E: 1 000 000), контекст больше окна пары (F: 600К "
          "против 500К — окно отвергнуто, взята карта 1 000 000)",
          [window_of(sid) for sid in "ABCDEF"]
          == [500_000, 500_000, 500_000, 1_000_000, 1_000_000, 1_000_000],
          str([window_of(sid) for sid in "ABCDEF"]))
    check("bug82: контекст 600К больше окна пары 500К — доля от карты (1М)",
          ze.token_header_lines(ze.token_stats_zc(con, "F")["F"], lang="1")[0]
          == "Контекст чата: 600 000 токенов (60.0%/1М)")
    con2 = base()
    turn(con2, "A", 100, 300_000, "GLM-5.3", "x")
    compact(con2, "A", 200, 447_000)
    turn(con2, "A", 300, 300_000, "GLM-5.3", "x")
    turn(con2, "B", 100, 200_000, "M-unknown", "x")
    check("bug82: у пары одно уплотнение — другой чат пары окна не "
          "получает (случайность), свой — получает",
          window_of("A") == 500_000
          and ze.token_stats_zc(con2, "B")["B"].get("window") is None
          and ze.token_stats_zc(con2, "A")["A"].get("window") == 500_000)
    real_rules = ze.provider_config_windows
    try:
        ze.provider_config_windows = lambda: {("acct:code", "GLM-5.4"): (700_000, None)}
        got_rule = window_of("D")
        ze.provider_config_windows = lambda: {("acct:code", "GLM-5.4"): (200_000, None)}
        got_bad = window_of("D")
    finally:
        ze.provider_config_windows = real_rules
    check("bug82: правило провайдера важнее уплотнений и карты; правило "
          "меньше контекста — отвергнуто (взята карта: 1 000 000)",
          got_rule == 700_000 and got_bad == 1_000_000, f"{got_rule} / {got_bad}")
    real_env = os.environ.get(ze.PROVIDER_CONFIG_ENV)
    try:
        with tempfile.TemporaryDirectory() as folder:
            cfg = Path(folder) / "provider_config.json"
            cfg.write_text(json.dumps({"config": {"modelConfigRules": {
                "providerModelRules": [
                    {"providerId": "acct:x", "modelId": "m1", "config": {
                        "properties": {"contextWindow": 200000},
                        "optionSpecs": {"maxOutputTokens": {"max": 30000, "min": 1000}}}},
                    {"providerId": "acct:x", "modelId": "m2", "config": {"enabled": True}}]}}}),
                encoding="utf-8")
            os.environ[ze.PROVIDER_CONFIG_ENV] = str(cfg)
            ze._PROVIDER_RULES.clear()
            parsed = ze.provider_config_windows()
            cfg.write_text("{not json", encoding="utf-8")
            ze._PROVIDER_RULES.clear()
            broken = ze.provider_config_windows()
            os.environ[ze.PROVIDER_CONFIG_ENV] = str(cfg.with_name("nope.json"))
            absent = ze.provider_config_windows()
    finally:
        if real_env is None:
            os.environ.pop(ze.PROVIDER_CONFIG_ENV, None)
        else:
            os.environ[ze.PROVIDER_CONFIG_ENV] = real_env
        ze._PROVIDER_RULES.clear()
    check("bug82: личные правила провайдера — окно и максимум вывода по "
          "паре; битый файл и нет файла — пусто",
          parsed == {("acct:x", "m1"): (200_000, 30_000)}
          and broken == {} and absent == {}, str(parsed))


    # --- каталог провайдеров ZCode: цепочка правил, как в ядре -----------
    real_env2 = os.environ.get(ze.CATALOG_ENV)
    try:
        with tempfile.TemporaryDirectory() as folder:
            cat = Path(folder) / "zcode-builtin.json"
            cat.write_text(json.dumps({"config": {
                "providerConfigRules": {"providerRules": [
                    {"providerId": "acct:zai", "templateId": "zai-api", "config": {"api": {
                        "type": "anthropic-messages",
                        "baseUrl": "https://zcode.z.ai/api/v1/zcode-plan/anthropic/"}}},
                    {"providerId": "acct:idle", "templateId": "zai-api", "config": {"api": {
                        "type": "anthropic-messages",
                        "baseUrl": "https://zcode.z.ai/api/v1/off-peak/anthropic"}}}]},
                "modelConfigRules": {
                    "modelRules": [
                        {"modelMatch": ".*", "config": {"properties": {"contextWindow": 1000000},
                                                        "optionSpecs": {"maxOutputTokens": {"max": 128000}}}},
                        {"modelMatch": ".*glm-5\\.3", "config": {"properties": {"contextWindow": 500000}}}],
                    "modelApiRules": [
                        {"modelMatch": ".*", "apiTypeMatch": "openai-chat-completions",
                         "config": {"properties": {"contextWindow": 400000}}}],
                    "providerSiteRules": [
                        {"modelMatch": "glm-5\\.3", "apiTypeMatch": "anthropic-messages",
                         "baseUrlMatch": "https://zcode\\.z\\.ai/api/v1/zcode-plan/anthropic/?",
                         "config": {"properties": {"contextWindow": 700000}}}],
                    "templateModelRules": [
                        {"templateId": "zai-api", "modelId": "GLM-5.3-Flash",
                         "config": {"properties": {"contextWindow": 300000}}}],
                    "builtinProviderModelRules": [
                        {"providerId": "acct:zai", "modelId": "GLM-5.3-Flash", "config": {"enabled": True}}]}}}),
                encoding="utf-8")
            own = Path(folder) / "own.json"
            own.write_text(json.dumps({"config": {"modelConfigRules": {"providerModelRules": [
                {"providerId": "acct:zai", "modelId": "glm-5.3-flash", "config": {
                    "properties": {"contextWindow": 200000},
                    "optionSpecs": {"maxOutputTokens": {"max": 30000}}}}],
                "manualProviderModelRules": []}}}), encoding="utf-8")
            os.environ[ze.CATALOG_ENV] = str(cat)
            os.environ[ze.PROVIDER_CONFIG_ENV] = str(own)
            ze._CATALOG.clear()
            ze._PROVIDER_RULES.clear()
            ze.catalog_path = lambda: cat
            got_catalog = [ze.catalog_window(*pair) for pair in (
                ("acct:idle", "GLM-5.3"), ("acct:zai", "GLM-5.3"),
                ("acct:zai", "GLM-5.3-Flash"), ("acct:idle", "GLM-5.3-Flash"),
                ("acct:zai", "glm-5.3-flash"), ("acct:none", "GLM-4"), ("acct:zai", "glm-5.4[1m]"))]
            check("bug82: каталог ZCode — окно цепочкой правил: позднее правило по имени "
                  "берёт верх (1М → 500К); адрес и тип API тарифа отсекают чужие "
                  "правила (idle-тариф — 500К, обычный — 700К); шаблон провайдера — "
                  "300К; личное правило — последнее слово (200К и вывод 30 000); "
                  "тарифа нет в каталоге — правила по имени (1М)",
                  got_catalog == [(500_000, 128_000), (700_000, 128_000), (300_000, 128_000),
                                  (300_000, 128_000), (200_000, 30_000), (1_000_000, 128_000),
                                  (1_000_000, 128_000)], str(got_catalog))
            check("bug82: окно чата при каталоге — свои уплотнения важнее каталога "
                  "(A: 500К), несжатый чат берёт окно из каталога (B: 500К, E: "
                  "300К по шаблону тарифа), контекст больше окна каталога — карта (F: 1М)",
                  [window_of(sid) for sid in "ABEF"] == [500_000, 500_000, 300_000, 1_000_000],
                  str([window_of(sid) for sid in "ABEF"]))
            cat.unlink()
            ze._CATALOG.clear()
            check("bug82: каталога нет (файл пропал) — окно как без каталога: карта "
                  "(E: 1М)",
                  window_of("E") == 1_000_000, str(window_of("E")))
    finally:
        if real_env2 is None:
            os.environ.pop(ze.CATALOG_ENV, None)
        else:
            os.environ[ze.CATALOG_ENV] = real_env2
        ze._CATALOG.clear()
        ze._PROVIDER_RULES.clear()
        ze.catalog_path = real_catalog


def test_dodelka_238rc() -> None:
    """2.38rc, доделка (слова владельца 18.12.2026, утро — TASK_238REL):
    1) лимит инструментов 0 — без ограничения (textfmt.clip: поле «Максимальная
    длина, литер»); 2) прогресс пака «в один файл» — adapter.report_pack зовёт
    hook job_runner-а, вне runner — ничего; строка статуса с чатами пака в
    скобках на трёх языках; 3) чекбокс «Записать в один файл» — с большой
    буквы (ru, en). Настоящий пак и лимит 0 в движке — смоуки T6/T11, Z11."""
    import adapter
    import textfmt

    long_text = "abc" * 100
    check("доделка: clip при лимите 0 — текст целиком, без пометки",
          textfmt.clip(long_text, 0, "1") == long_text,
          repr(textfmt.clip(long_text, 0, "1")[:60]))
    check("доделка: clip при отрицательном лимите — текст целиком",
          textfmt.clip(long_text, -5, "1") == long_text)
    clipped = textfmt.clip(long_text, 10, "1")
    check("доделка: clip при лимите 10 — обрезка с пометкой (как прежде)",
          clipped.startswith("abcabcabca\n") and "обрезано" in clipped,
          repr(clipped[:60]))
    check("доделка: clip при лимите 0 — None по-прежнему пустая строка",
          textfmt.clip(None, 0, "1") == "")

    calls = []
    saved = adapter.pack_hook
    try:
        adapter.pack_hook = None
        adapter.report_pack(3, 10)
        check("доделка: report_pack без hook (вне job_runner) — ничего не делает",
              calls == [])
        adapter.pack_hook = lambda done, total: calls.append((done, total))
        adapter.report_pack(1, 10)
        adapter.report_pack(10, 10)
        check("доделка: report_pack с hook — события «(сделано, всего)» по порядку",
              calls == [(1, 10), (10, 10)], str(calls))
    finally:
        adapter.pack_hook = saved

    row = dict(done=0, total=1, pdone=10, ptotal=120)
    check("доделка: строка статуса пака — три языка",
          i18n.tr_for("1", "status_batch_pack", **row) == "Экспорт: 0 из 1 (10 из 120)…"
          and i18n.tr_for("2", "status_batch_pack", **row)
          == "Exporting: 0 of 1 (10 of 120)…"
          and i18n.tr_for("3", "status_batch_pack", **row)
          == "导出：0/1（10/120）…",
          repr((i18n.tr_for("1", "status_batch_pack", **row),
                i18n.tr_for("2", "status_batch_pack", **row),
                i18n.tr_for("3", "status_batch_pack", **row))))
    check("доделка: надпись чекбокса — с большой буквы (ru, en)",
          i18n.tr_for("1", "chk_single") == "Записать в один файл"
          and i18n.tr_for("2", "chk_single") == "Write to one file"
          and i18n.tr_for("3", "chk_single") == "导出为一个文件",
          repr((i18n.tr_for("1", "chk_single"), i18n.tr_for("2", "chk_single"))))
    check("доделка: ключ status_batch_pack в трёх запасах и в заводском тексте",
          all("status_batch_pack" in i18n.BUILTIN[num] for num in ("1", "2", "3"))
          and all("status_batch_pack" in i18n.factory_text(num)
                  for num in ("1", "2", "3")))


def test_model_limits_238rc() -> None:
    """2.38rc, доправка — два параметра у имени модели в экспорте: окно
    контекста и лимит вывода, при каждой смене модели в чате (в том числе
    у субагентов). model_limits (каталог → личное правило → карта) и его
    кэш по паре; usage_models с тарифом (и база без колонки); ходы ZCode и
    AutoClaw несут пределы; подпись в md, txt и html (из md), строка
    «Модели:», json — числовые поля; один параметр, ни одного; три языка;
    старый языковой файл без новых ключей — встроенный английский. Каталог
    и личные правила — учебные файлы (сьют от каталога машины изолирован:
    границы пределов здесь — из этих файлов, не из настоящих)."""
    import json
    import os
    import shutil
    import sqlite3
    import tempfile
    import labels
    import langfmt
    import renderkit
    import autoclaw_export as ae
    import zcode_export as ze
    from turns import Turn, ZcTurn

    saved_env = {name: os.environ.get(name)
                 for name in (ze.CATALOG_ENV, ze.PROVIDER_CONFIG_ENV)}
    saved_tables = labels._RUNTIME
    # встроенный запас текстов: прежние юниты могли оставить таблицы окна
    labels.set_runtime_tables(None)
    real_cw = ze.catalog_window
    real_path = ze.catalog_path
    tmp = Path(tempfile.mkdtemp(prefix="z5_units_limits_"))
    zcon = None
    try:
        cat = tmp / "zcode-builtin.json"
        cat.write_text(json.dumps({"config": {
            "providerConfigRules": {"providerRules": [
                {"providerId": "acct:idle", "templateId": "zai-api", "config": {"api": {
                    "type": "anthropic-messages",
                    "baseUrl": "https://zcode.z.ai/api/v1/off-peak/anthropic"}}},
                {"providerId": "acct:code", "templateId": "zai-api", "config": {"api": {
                    "type": "anthropic-messages",
                    "baseUrl": "https://zcode.z.ai/api/v1/zcode-plan/anthropic"}}}]},
            "modelConfigRules": {
                "modelRules": [
                    {"modelMatch": ".*", "config": {"properties": {"contextWindow": 1000000},
                                                    "optionSpecs": {"maxOutputTokens": {"max": 128000}}}}],
                "providerSiteRules": [
                    {"modelMatch": "glm-5\\.3", "apiTypeMatch": "anthropic-messages",
                     "baseUrlMatch": "https://zcode\\.z\\.ai/api/v1/off-peak/anthropic/?",
                     "config": {"properties": {"contextWindow": 500000}}}]}}}),
            encoding="utf-8")
        own = tmp / "own.json"
        own.write_text(json.dumps({"config": {"modelConfigRules": {"providerModelRules": [
            {"providerId": "acct:x", "modelId": "glm-5.3-flash",
             "config": {"properties": {"contextWindow": 200000}}}]}}}),
            encoding="utf-8")
        os.environ[ze.CATALOG_ENV] = str(cat)
        os.environ[ze.PROVIDER_CONFIG_ENV] = str(own)
        ze._CATALOG.clear()
        ze._PROVIDER_RULES.clear()
        ze._LIMITS.clear()
        got = [ze.model_limits(*pair) for pair in (
            ("acct:idle", "GLM-5.3"), ("acct:idle", "GLM-5.3-Flash"),
            ("acct:x", "glm-5.3-flash"), ("", "unlisted"), (None, ""), (" ", None))]
        check("доправка 2.38rc: model_limits — каталог (idle-тариф GLM-5.3 → "
              "500К/128К; GLM-5.3-Flash → 1М/128К), личное правило поверх "
              "(glm-5.3-flash тарифа acct:x → 200К), неизвестная модель — "
              "общее правило (1М/128К), без модели — None",
              got == [(500_000, 128_000), (1_000_000, 128_000), (200_000, 128_000),
                      (1_000_000, 128_000), None, None], str(got))
        calls: list = []
        ze.catalog_window = lambda *a: (calls.append(a), real_cw(*a))[1]
        ze._LIMITS.clear()
        first = ze.model_limits("acct:idle", "GLM-5.3")
        second = ze.model_limits("acct:idle", "GLM-5.3")
        read_once = len(calls)
        later = cat.stat().st_mtime + 5
        os.utime(cat, (later, later))
        third = ze.model_limits("acct:idle", "GLM-5.3")
        read_twice = len(calls)
        ze.catalog_window = real_cw
        check("доправка 2.38rc: model_limits — кэш по паре (два вызова — "
              "одно чтение каталога), файл изменился — пересчитано",
              first == second == third == (500_000, 128_000)
              and read_once == 1 and read_twice == 2,
              f"{read_once}/{read_twice}: {first} {second} {third}")
        ze._LIMITS.clear()
        ze.catalog_path = lambda: None
        no_catalog = [ze.model_limits(*pair) for pair in (
            ("acct:x", "glm-5.3-flash"), ("", "GLM-5.3"), ("acct:x", "nope"))]
        ze.catalog_path = real_path
        ze._LIMITS.clear()
        check("доправка 2.38rc: без каталога — личное правило (200 000, "
              "без вывода), затем карта моделей (GLM-5.3 → 1М, без вывода); "
              "нет нигде — None",
              no_catalog == [(200_000, None), (1_000_000, None), None],
              str(no_catalog))

        # --- usage_models: тариф пятым элементом; база без колонки ---------
        old = sqlite3.connect(":memory:")
        old.executescript(
            "create table model_usage (id text primary key, session_id text, "
            "input_tokens int, started_at int, assistant_message_id text, "
            "model_id text, variant text, agent text, duration_ms int);"
            "insert into model_usage values ('u1','s1',10,1,'a1',"
            "'GLM-5.3','max','zcode-agent',700);")
        with_tariff = sqlite3.connect(":memory:")
        with_tariff.executescript(
            "create table model_usage (id text primary key, session_id text, "
            "input_tokens int, started_at int, assistant_message_id text, "
            "model_id text, variant text, agent text, duration_ms int, "
            "provider_id text);"
            "insert into model_usage values ('u1','s1',10,1,'a1',"
            "'GLM-5.3','max','zcode-agent',700,'acct:idle');")
        empty = sqlite3.connect(":memory:")
        check("доправка 2.38rc: usage_models — тариф пятым элементом "
              "(acct:idle); база без колонки provider_id — тариф None; без "
              "таблицы — {}",
              ze.usage_models(with_tariff)
              == {"a1": ("GLM-5.3", "max", "zcode-agent", 700, "acct:idle")}
              and ze.usage_models(old)
              == {"a1": ("GLM-5.3", "max", "zcode-agent", 700, None)}
              and ze.usage_models(empty) == {},
              str(ze.usage_models(with_tariff)) + str(ze.usage_models(old)))
        old.close()
        with_tariff.close()
        empty.close()

        # --- чат ZCode со сменой модели и чат субагента ------------------
        mini = tmp / "mini_limits.sqlite"
        mc = sqlite3.connect(mini)
        mc.executescript("""
        create table session (id text primary key, title text, directory text,
            time_created int, time_updated int, time_deleted int,
            time_archived int, task_type text, parent_id text,
            version text);
        create table message (id text primary key, session_id text,
            sequence int, data text, time_created int);
        create table part (message_id text, sequence int, data text);
        create table session_purge (session_id text primary key, state text);
        create table model_usage (id text primary key, session_id text,
            input_tokens int, started_at int, assistant_message_id text,
            model_id text, variant text, agent text, duration_ms int,
            provider_id text);
        """)
        mc.executemany("insert into session values (?,?,?,?,?,?,?,?,?,?)", [
            ("s1", "смена модели", "C:/x", 1, 9, None, None, "interactive", None, "9.9.9-rc"),
            ("s2", "субагент", "C:/x", 1, 9, None, None, "subagent", "s1", "9.9.9-rc")])
        mc.executemany("insert into message values (?,?,?,?,?)", [
            ("h1", "s1", 1, json.dumps({"role": "user"}), 1),
            ("a1", "s1", 2, json.dumps({"role": "assistant"}), 2),
            ("h2", "s1", 3, json.dumps({"role": "user"}), 3),
            ("a2", "s1", 4, json.dumps({"role": "assistant"}), 4),
            ("h3", "s2", 1, json.dumps({"role": "user"}), 1),
            ("a3", "s2", 2, json.dumps({"role": "assistant"}), 2)])
        mc.executemany("insert into part values (?,?,?)", [
            ("h1", 1, json.dumps({"type": "text", "text": "ВОПРОС-1"})),
            ("a1", 1, json.dumps({"type": "text", "text": "ОТВЕТ-1"})),
            ("h2", 1, json.dumps({"type": "text", "text": "ВОПРОС-2"})),
            ("a2", 1, json.dumps({"type": "text", "text": "ОТВЕТ-2"})),
            ("h3", 1, json.dumps({"type": "text", "text": "ВОПРОС-SUB"})),
            ("a3", 1, json.dumps({"type": "text", "text": "ОТВЕТ-SUB"}))])
        mc.executemany("insert into model_usage values (?,?,?,?,?,?,?,?,?,?)", [
            ("mu1", "s1", 5000, 20, "a1", "GLM-5.3", "max", "zcode-agent", 2130, "acct:idle"),
            ("mu2", "s1", 5000, 30, "a2", "GLM-5.3-Flash", "max", "zcode-agent", 2130, "acct:code"),
            ("mu3", "s2", 5000, 20, "a3", "GLM-5.3-Flash", "max", "zcode-Explore", 2130, "acct:code")])
        mc.commit()
        mc.close()
        zc = adapter_for("zcode")
        zcon = zc.open(mini)
        turns = ze.build_turns(zcon, "s1", lang="1")
        check("доправка 2.38rc: смена модели в чате — каждый ход несёт своё "
              "имя и свои пределы (GLM-5.3 idle-тарифа → 500К/128К; "
              "GLM-5.3-Flash → 1М/128К); имя хода — без пределов, как прежде",
              [(t.model, t.model_limits) for t in turns]
              == [("GLM-5.3 Max", (500_000, 128_000)),
                  ("GLM-5.3-Flash Max", (1_000_000, 128_000))],
              str([(t.model, getattr(t, "model_limits", "нет поля")) for t in turns]))

        def body_of(sid: str, fmt: str, lang: str) -> str:
            res = zc.export_chat(zcon, sid, tmp / f"out_{sid}_{fmt}_{lang}",
                                 ExportOptions(fmt=fmt, lang=lang))
            return Path(res["path"]).read_text(encoding="utf-8-sig")

        big = "GLM-5.3-Flash Max (контекст 1М, лимит вывода 128К)"
        small = "GLM-5.3 Max (контекст 500К, лимит вывода 128К)"
        md1, txt1 = body_of("s1", "md", "1"), body_of("s1", "txt", "1")
        md2, txt2 = body_of("s1", "md", "2"), body_of("s1", "txt", "2")
        md3, txt3 = body_of("s1", "md", "3"), body_of("s1", "txt", "3")
        check("доправка 2.38rc: подпись с пределами — у ответов в md и txt "
              "(### и начало строки) и в строке «Модели:» шапки; русский",
              f"Модели: {small}, {big}" in md1 and f"Модели: {small}, {big}" in txt1
              and f"### {small} — " in md1 and f"### {big} — " in md1
              and f"\n{small} — " in txt1 and f"\n{big} — " in txt1,
              md1[:600])
        check("доправка 2.38rc: та же подпись по-английски (context / output "
              "limit) и по-китайски (上下文 / 输出上限, полновесные скобки)",
              "Models: GLM-5.3 Max (context 500K, output limit 128K), "
              "GLM-5.3-Flash Max (context 1M, output limit 128K)" in md2
              and "### GLM-5.3 Max (context 500K, output limit 128K) — " in md2
              and "\nGLM-5.3-Flash Max (context 1M, output limit 128K) — " in txt2
              and "模型: GLM-5.3 Max （上下文 500K，输出上限 128K）, "
              "GLM-5.3-Flash Max （上下文 1M，输出上限 128K）" in md3
              and "### GLM-5.3 Max （上下文 500K，输出上限 128K） — " in md3
              and "\nGLM-5.3-Flash Max （上下文 1M，输出上限 128K） — " in txt3,
              "\n".join(line for doc in (md2, txt2, md3, txt3)
                        for line in doc.splitlines() if "GLM" in line)[:900])
        html1 = body_of("s1", "html", "1")
        check("доправка 2.38rc: html (из md) — обе подписи с пределами",
              small in html1 and big in html1, html1[:300])
        data = json.loads(body_of("s1", "json", "1"))
        check("доправка 2.38rc: json — context_window и max_output_tokens "
              "рядом с model, числами; models — имена без пределов",
              [(t["model"], t.get("context_window"), t.get("max_output_tokens"))
               for t in data["turns"]]
              == [("GLM-5.3 Max", 500_000, 128_000), ("GLM-5.3-Flash Max", 1_000_000, 128_000)]
              and data["session"]["models"] == ["GLM-5.3 Max", "GLM-5.3-Flash Max"]
              and list(data["turns"][0])[:5] == ["index", "request", "author", "model",
                                                 "context_window"],
              str([(t["model"], t.get("context_window"), t.get("max_output_tokens"))
                   for t in data["turns"]]))
        sub_md = body_of("s2", "md", "1")
        check("доправка 2.38rc: субагент — «GLM-5.3-Flash Max · Explore "
              "(контекст 1М, лимит вывода 128К)» — у ответа и в «Модели:»",
              "Модели: GLM-5.3-Flash Max · Explore (контекст 1М, лимит вывода 128К)" in sub_md
              and "### GLM-5.3-Flash Max · Explore (контекст 1М, лимит вывода 128К) — " in sub_md,
              sub_md[:600])
        zc.close(zcon)
        zcon = None

        # --- один параметр, ни одного; старый языковой файл ----------------
        def caption(turn, lang: str) -> str:
            return renderkit.model_source(turn, ze.t, lang)

        plain = ZcTurn(model="GLM-5.3 Max")
        one_or_none = [
            caption(ZcTurn(model="GLM-5.3 Max", model_limits=(1_000_000, None)), "1"),
            caption(ZcTurn(model="GLM-5.3 Max", model_limits=(None, 30_000)), "1"),
            caption(ZcTurn(model="GLM-5.3 Max", model_limits=(None, None)), "1"),
            caption(ZcTurn(model="GLM-5.3 Max", model_limits=None), "1"),
            caption(plain, "1"), caption(ZcTurn(model=None, model_limits=(500_000, 1)), "1"),
            caption(Turn(model="Auto", model_limits=(1_048_576, None)), "2")]
        check("доправка 2.38rc: известен один параметр — только он (контекст "
              "1М / лимит вывода 30К); ни одного — подпись без скобок, как "
              "прежде; без модели — надпись LLM",
              one_or_none
              == ["GLM-5.3 Max (контекст 1М)", "GLM-5.3 Max (лимит вывода 30К)",
                  "GLM-5.3 Max", "GLM-5.3 Max", "GLM-5.3 Max", "LLM",
                  "Auto (context 1M)"],
              str(one_or_none))
        check("доправка 2.38rc: limits_fields — только известные, числами; "
              "пределов нет и мусор (ноль, пусто, не число) — пусто",
              [renderkit.limits_fields(x) for x in (
                  (500_000, 128_000), (300_000, None), (None, 30_000), None,
                  (0, None), (), ("500000", "1"))]
              == [{"context_window": 500_000, "max_output_tokens": 128_000},
                  {"context_window": 300_000}, {"max_output_tokens": 30_000},
                  {}, {}, {}, {}], "")
        try:
            labels.set_runtime_tables(
                {num: {key: value for key, value in labels.BUILTIN[num].items()
                       if not key.startswith("fmt_model_")}
                 for num in ("1", "2", "3")})
            stale = [langfmt.model_limits_note(500_000, 128_000, lang)
                     for lang in ("1", "2", "3")]
        finally:
            labels.set_runtime_tables(saved_tables)
        check("доправка 2.38rc: старый языковой файл без ключей подписи — "
              "недостающие слова из встроенного английского на любом номере, "
              "буквы единиц — свои из файла (у номера 1 — «К»)",
              stale == ["(context 500К, output limit 128К)",
                        "(context 500K, output limit 128K)",
                        "(context 500K, output limit 128K)"], str(stale))

        # --- AutoClaw: окно контекста работы хода --------------------------
        ac = sqlite3.connect(":memory:")
        ac.executescript("""
        create table neutral_session_entries (session_id text, entry_id text,
            session_seq int, run_id text, entry_type text, payload text,
            committed_at text);
        create table work_runs (run_id text primary key, session_id text,
            status text, usage_json text);
        """)
        ac.executemany("insert into neutral_session_entries values (?,?,?,?,?,?,?)", [
            ("sa", "e1", 1, "r1", "request",
             json.dumps({"data": {"effectivePrompt": "ВОПРОС-A"}}), "2026-10-20T10:00:00Z"),
            ("sa", "e2", 2, "r1", "answer",
             json.dumps({"data": {"text": "ОТВЕТ-A", "model": {"model": "zai_glm-5.3-flash"}}}),
             "2026-10-20T10:01:00Z"),
            ("sa", "e3", 3, "r2", "request",
             json.dumps({"data": {"effectivePrompt": "ВОПРОС-B"}}), "2026-10-20T11:00:00Z"),
            ("sa", "e4", 4, "r2", "answer",
             json.dumps({"data": {"text": "ОТВЕТ-B", "model": {"model": "zai_glm-5.3-flash"}}}),
             "2026-10-20T11:01:00Z"),
            ("sa", "e5", 5, "r3", "request",
             json.dumps({"data": {"effectivePrompt": "ВОПРОС-C"}}), "2026-10-20T12:00:00Z"),
            ("sa", "e6", 6, "r3", "answer",
             json.dumps({"data": {"text": "ОТВЕТ-C", "model": {"model": "zai_auto"}}}),
             "2026-10-20T12:01:00Z")])
        ac.executemany("insert into work_runs values (?,?,?,?)", [
            ("r1", "sa", "completed", json.dumps({"windowTokens": 1048576})),
            ("r2", "sa", "failed", json.dumps({"windowTokens": 300000})),
            ("r3", "sa", "running", None)])
        ac.commit()
        ac.row_factory = sqlite3.Row
        ac_turns = ae.build_turns(ac, "sa", [], lang="1")
        no_runs = sqlite3.connect(":memory:")
        check("доправка 2.38rc: AutoClaw — окно контекста работы хода "
              "(run_windows): одна модель с окнами 1 048 576 и 300 000 — "
              "две подписи «(контекст 1М)» и «(контекст 300К)»; работы без "
              "окна — без скобок; таблицы нет — {}",
              ae.run_windows(ac, "sa") == {"r1": 1048576, "r2": 300000}
              and ae.run_windows(no_runs, "sa") == {}
              and [(t.model, t.model_limits, caption(t, "1"), caption(t, "3"))
                   for t in ac_turns]
              == [("GLM-5.3-Flash", (1048576, None), "GLM-5.3-Flash (контекст 1М)",
                   "GLM-5.3-Flash （上下文 1M）"),
                  ("GLM-5.3-Flash", (300000, None), "GLM-5.3-Flash (контекст 300К)",
                   "GLM-5.3-Flash （上下文 300K）"),
                  ("Auto", None, "Auto", "Auto")],
              str([(t.model, getattr(t, "model_limits", "нет поля")) for t in ac_turns]))
        ac.close()
        no_runs.close()
    finally:
        ze.catalog_window = real_cw
        ze.catalog_path = real_path
        ze._CATALOG.clear()
        ze._PROVIDER_RULES.clear()
        ze._LIMITS.clear()
        labels.set_runtime_tables(saved_tables)
        for name, value in saved_env.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        if zcon is not None:
            adapter_for("zcode").close(zcon)
        shutil.rmtree(tmp, ignore_errors=True)


def test_header_quotes_238rc() -> None:
    """2.38rc (bug83 — имя проекта и чата в шапке экспорта в прямых
    двойных кавычках, требование владельца 17.12.2026): headerkit.
    quoted_name и header_rows — общие для обоих движков и форматов md,
    txt (html строится из md; json не меняется — его золото рендеров в
    test_structure осталось зелёным без пересъёма)."""
    import headerkit

    check("bug83: quoted_name — прямые двойные кавычки, кавычка внутри "
          "удваивается, путь с пробелами цел",
          [headerkit.quoted_name("z14 hooks test C:\\x\\y"),
           headerkit.quoted_name('Про "то" и "это"'),
           headerkit.quoted_name(""), headerkit.quoted_name(None)]
          == ['"z14 hooks test C:\\x\\y"', '"Про ""то"" и ""это"""',
              '""', '""'],
          str(headerkit.quoted_name('Про "то"')))
    words = {"harness": "Харнесс-ядро", "project": "Проект", "chat": "Чат",
             "chat_type": "Тип", "none": "—", "session": "Сессия",
             "created": "Создана", "updated": "Обновлена", "models": "Модели"}

    def t(key: str, **_kw) -> str:
        return words[key]

    meta = {"harness": "ZCode 1.0", "project": "Проект", "title": "Чат",
            "chat_type": "auto", "id": "s1", "created_local": "01.01.2026 10:00",
            "updated_local": "01.01.2026 11:00", "models": ["M"]}
    rows = headerkit.header_rows(meta, t, [])
    check("bug83: шапка — Проект: \"Проект\", Чат: \"Чат\"; заголовок файла "
          "(title) вне header_rows — без кавычек",
          rows[:4] == ["Харнесс-ядро: ZCode 1.0\n", 'Проект: "Проект"\n',
                       'Чат: "Чат"\n', "Тип: auto\n"])
    check("bug83: пустой проект — «Проект: —» без кавычек; пустой тип чата — "
          "«Тип: —»; кавычка в имени чата удваивается",
          headerkit.header_rows({**meta, "project": ""}, t, [])[:4]
          == ["Харнесс-ядро: ZCode 1.0\n", "Проект: —\n", 'Чат: "Чат"\n', "Тип: auto\n"]
          and headerkit.header_rows({**meta, "chat_type": ""}, t, [])[3] == "Тип: —\n"
          and headerkit.header_rows({**meta, "title": 'Чат "один"'}, t, [])[2]
          == 'Чат: "Чат ""один"""\n')


def test_config_236rc(tmp_base: Path) -> None:
    """2.36rc (bug80): ширины столбцов списка — в ExportChat.cfg (ключ
    column_widths), версия файла 11: файл версии 10 переносится (ключ
    пустой), строгая проверка требует словарь «строка: целое», запись
    кладёт только такие пары. Учебная папка через EXPORTCHAT_CONFIG_DIR,
    настоящий файл не трогается."""
    old_env = os.environ.get("EXPORTCHAT_CONFIG_DIR")
    box = tmp_base / "cfg_236rc"
    shutil.rmtree(box, ignore_errors=True)
    box.mkdir(parents=True)
    os.environ["EXPORTCHAT_CONFIG_DIR"] = str(box)
    try:
        def v10(mutate=None) -> dict:
            """Учебный файл версии 10 — как писала сборка 2.35rc: без
            column_widths."""
            doc = copy.deepcopy(config.DEFAULTS)
            doc["_version"] = 10
            doc.pop("column_widths")
            doc["tool_limit"] = 777
            doc["window_geometry"] = "940x560+111+219"
            if mutate is not None:
                mutate(doc)
            return doc

        def write(doc: dict) -> None:
            config.config_path().write_text(json.dumps(doc, ensure_ascii=False),
                                            encoding="utf-8-sig")

        def window_ok(raw: object) -> bool:
            """Строгая проверка окна (app.py): json.loads → migrate_v6 → validate."""
            return config.validate(config.migrate_v6(raw))

        check("bug80: умолчания — версия 11, column_widths пуст",
              config.DEFAULTS["_version"] == 11
              and config.DEFAULTS["column_widths"] == {}
              and config.validate(config.DEFAULTS) is True)
        v10_doc = v10()
        check("bug80: файл v10 без column_widths окном принят и перенесён "
              "(версия 11, ключ пустой)",
              not config.validate(v10_doc) and window_ok(v10_doc)
              and window_ok(v10_doc) and config.migrate_v6(v10_doc)["_version"] == 11
              and config.migrate_v6(v10_doc)["column_widths"] == {})
        write(v10())
        got = config.load()
        check("bug80: файл v10 прочитан — настройки владельца целы "
              "(tool_limit, геометрия), column_widths пуст, версия 11",
              got["_version"] == 11 and got["column_widths"] == {}
              and got["tool_limit"] == 777
              and got["window_geometry"] == "940x560+111+219",
              f"{got['_version']} {got['column_widths']} {got['tool_limit']}")
        widths = {"check": 36, "title": 355, "updated": 109}
        write(v10(lambda doc: doc.update(column_widths=widths)))
        check("bug80: в файле v10 уже был column_widths — значение сохранено",
              config.load()["column_widths"] == widths)
        doc = copy.deepcopy(config.DEFAULTS)
        doc["column_widths"] = widths
        write(doc)
        check("bug80: файл v11 с ширинами — читается, ширины те же",
              config.load()["column_widths"] == widths)
        check("bug80: строгая проверка — column_widths не словарь, строка "
              "или булево значение: повреждение",
              all(not config.validate(config.migrate_v6(bad)) for bad in (
                  {**doc, "column_widths": ["title", 355]},
                  {**doc, "column_widths": {"title": "355"}},
                  {**doc, "column_widths": {"title": True}},
                  {k: v for k, v in doc.items() if k != "column_widths"})))
        again = config.load()
        again["column_widths"] = {"title": 300, "check": 36, "bool": True, 5: 7,
                                  "text": "x"}
        config.save(again)
        after = config.load()
        check("bug80: запись кладёт только «строка: целое»; файл перечитан "
              "без повреждения (версия 11)",
              after["_version"] == 11
              and after["column_widths"] == {"title": 300, "check": 36},
              str(after["column_widths"]))
        again["column_widths"] = ["мусор"]
        config.save(again)
        check("bug80: в записи не словарь — в файле пустой словарь, файл цел",
              config.load()["column_widths"] == {})
    finally:
        if old_env is None:
            os.environ.pop("EXPORTCHAT_CONFIG_DIR", None)
        else:
            os.environ["EXPORTCHAT_CONFIG_DIR"] = old_env


def test_lenient_keys_230b(tmp_base: Path) -> None:
    """2.30b (языковые файлы; решение владельца 09.12.2026 — правило
    постоянное, и для релиза тоже): файл без части текстовых ключей —
    ЦЕЛ, недостающая надпись всегда из встроенного английского (номер 2),
    каким бы ни был номер загруженного файла («мы не знаем какой язык
    содержится в каждом файле»).

    (а) файл слота 1 (русские тексты) без ключа окна lang_file_duplicate:
        старт без предупреждений, эта надпись — по-английски (строка
        встроенного номера 2), прочие — по-русски из файла;
    (б) то же для файла слота 3 (китайские тексты);
    (в) заводские файлы 2.29b целиком (frontend/tests/factory_229b —
        снимок из git, коммит 6f091e2: 186 ключей, без lang_file_duplicate
        и четырёх примечаний развёртывания WT31) с кодом 2.30b: старт без
        «битых», окно на языке файла, только новые надписи —
        по-английски (окно и экспорт);
    (г) экспорт: файл без части ключей exp_*/fmt_* — не битый, экспорт
        (Markdown и JSON) на языке файла, недостающие надписи —
        встроенный английский; образцы заголовков (_head_patterns)
        узнают ход и с недостающим exp_you; «чужой язык в файле» —
        как в 7.10 (test_i18n) остаётся зелёным;
    (д) действительно битые файлы (не JSON; нет «_version»; нет
        служебного «lang_name») — по-прежнему «битые», с сообщением
        (lang_file_error: имя файла и причина); «_version» 4 —
        «новее», отдельное сообщение lang_file_newer (2.32b, Р6.1.25.);
    (е) незнакомый номер языка — по-прежнему запасной номер 1 (окно и
        экспорт)."""
    import labels
    import langfmt
    import html_export
    import autoclaw_export as ae
    import zcode_export as ze
    import turns as turns_mod
    print("нестрогое правило ключей (2.30b, языковые файлы)")
    old_env = os.environ.get("EXPORTCHAT_CONFIG_DIR")
    box = tmp_base / "i18n_lenient_230b"
    shutil.rmtree(box, ignore_errors=True)
    box.mkdir(parents=True)
    os.environ["EXPORTCHAT_CONFIG_DIR"] = str(box)
    try:
        db_profiles.write_factory(box / "db_profiles.cfg")

        def doc_of(num: str, name: str) -> dict:
            """Полный документ номера: «_version», «lang_name», окно и
            экспорт встроенного запаса (как пишут заводские файлы)."""
            return {"_version": i18n.FILE_FORMAT, "lang_name": name,
                    **{k: v for k, v in i18n.BUILTIN[num].items()
                       if k != "lang_name"},
                    **labels.BUILTIN[num]}

        # --- (а) слот 1, русские тексты, нет lang_file_duplicate --------
        ru_doc = doc_of("1", "ru")
        del ru_doc["lang_file_duplicate"]
        (box / "lang_russian.1").write_text(
            json.dumps(ru_doc, ensure_ascii=False), encoding="utf-8-sig")
        err = i18n.refresh("1")
        check("(а) файл 1 без lang_file_duplicate — старт без "
              "предупреждений (файл цел, было: битый)",
              err is False and i18n.broken_slots() == ()
              and i18n.file_notes() == []
              and i18n.current_lang() == "1",
              f"{err}/{i18n.broken_slots()}/{i18n.file_notes()}")
        check("(а) lang_file_duplicate — английский (встроенный номер 2), "
              "прочие надписи — русские из файла",
              i18n.tr("lang_file_duplicate")
              == i18n.BUILTIN["2"]["lang_file_duplicate"]
              and i18n.tr("refresh") == "Обновить SQL базу"
              and i18n.tr("title_explain")
              == "экспорт диалогов AutoClaw и ZCode",
              f"{i18n.tr('lang_file_duplicate')!r} / {i18n.tr('refresh')!r}")

        # --- (б) слот 3, китайские тексты, нет lang_file_duplicate ------
        zh_doc = doc_of("3", "zh")
        del zh_doc["lang_file_duplicate"]
        (box / "lang_chinese.3").write_text(
            json.dumps(zh_doc, ensure_ascii=False), encoding="utf-8-sig")
        err = i18n.refresh("3")
        check("(б) файл 3 без lang_file_duplicate — старт без "
              "предупреждений, окно китайское из файла",
              err is False and i18n.broken_slots() == ()
              and i18n.file_notes() == []
              and i18n.current_lang() == "3"
              and i18n.tr("refresh") == "更新SQL数据库"
              and i18n.current_name() == "zh",
              f"{err}/{i18n.broken_slots()}/{i18n.tr('refresh')!r}")
        check("(б) lang_file_duplicate — английский (встроенный номер 2), "
              "для файла с любым номером",
              i18n.tr("lang_file_duplicate")
              == i18n.BUILTIN["2"]["lang_file_duplicate"],
              i18n.tr("lang_file_duplicate"))

        # --- (в) заводские файлы 2.29b целиком с кодом 2.30b ------------
        for p in sorted(box.glob("lang*")):
            p.unlink()
        src229 = ROOT / "frontend" / "tests" / "factory_229b"
        for num in i18n.LANG_SLOTS:
            shutil.copyfile(src229 / i18n.FACTORY_NAMES[num],
                            box / i18n.FACTORY_NAMES[num])
        err = i18n.refresh("1")
        check("(в) файлы 2.29b (186 ключей) с кодом 2.30b — старт без "
              "«битых», окно на языке файла (русский)",
              err is False and i18n.broken_slots() == ()
              and i18n.file_notes() == []
              and i18n.current_lang() == "1"
              and i18n.current_name() == "ru"
              and i18n.tr("refresh") == "Обновить SQL базу",
              f"{err}/{i18n.broken_slots()}/{i18n.file_notes()}")
        check("(в) новые надписи окна — английские, прочие — из файла "
              "(русские)",
              i18n.tr("lang_file_duplicate")
              == i18n.BUILTIN["2"]["lang_file_duplicate"]
              and i18n.tr("job_all_in_one") == "всё в один файл",
              f"{i18n.tr('lang_file_duplicate')!r}")
        check("(в) новые надписи экспорта — английские (встроенный номер "
              "2), старые — русские из файла",
              ze.t("unfolded", lang="1")
              == labels.BUILTIN["2"]["exp_zc_unfolded"]
              and ze.t("fork_of", lang="1") == "Форк от «{chat}»"
              and ae.t("session", lang="1") == "Сессия",
              f"{ze.t('unfolded', lang='1')!r} / {ze.t('fork_of', lang='1')!r}")

        # --- (г) экспорт: файл без части exp_*/fmt_* --------------------
        ru_doc = doc_of("1", "ru")
        for key in ("exp_session", "exp_chat", "exp_you", "exp_tools",
                    "exp_zc_fork_of", "exp_zc_fallback_title",
                    "fmt_thousands", "fmt_plural_rule"):
            del ru_doc[key]
        for p in sorted(box.glob("lang*")):
            p.unlink()
        (box / "lang_russian.1").write_text(
            json.dumps(ru_doc, ensure_ascii=False), encoding="utf-8-sig")
        i18n.refresh("1")
        check("(г) файл 1 без части exp_*/fmt_* — цел, экспорт идёт",
              i18n.read_slot("1")[0] == "новый"
              and i18n.broken_slots() == (),
              i18n.read_slot("1")[0])
        check("(г) недостающие надписи — встроенный английский, прочие — "
              "из файла (русские)",
              ze.t("session", lang="1") == "Session"
              and ze.t("fork_of", lang="1") == 'Fork of “{chat}”'
              and ae.t("chat", lang="1") == "Chat"
              and ze.t("project", lang="1") == "Проект"
              and langfmt.fmt_num(1234567, "1") == "1,234,567",
              f"{ze.t('session', lang='1')!r} / "
              f"{langfmt.fmt_num(1234567, '1')!r}")
        check("(г) оформление: недостающее правило — английское "
              "(one_other), формы слова — из файла (русские); разделитель "
              "тысячи — английский (ключ удалён)",
              langfmt.n_tokens(1, "1") == "1 токен"
              and langfmt.n_tokens(32362, "1") == "32,362 токенов",
              f"{langfmt.n_tokens(1, '1')!r} / "
              f"{langfmt.n_tokens(32362, '1')!r}")

        def _zc_row(title: str = "заголовок") -> sqlite3.Row:
            con = sqlite3.connect(":memory:")
            con.row_factory = sqlite3.Row
            con.execute("create table s (id, title, directory,"
                        " time_created, time_updated)")
            con.execute("insert into s values (?,?,?,?,?)",
                        ("s", title, "C:/x", 1000, 2000))
            row = con.execute("select * from s").fetchone()
            con.close()
            return row

        zc_turns = [turns_mod.ZcTurn(request="Запрос", request_at=1000)]
        md_ru = ze.render_markdown(
            _zc_row(), zc_turns,
            options=ExportOptions(fmt="md", lang="1"),
            stats={"context": 1234567, "total_spent": 32362})
        check("(г) Markdown на языке файла: недостающие надписи шапки — "
              "английские (Session), файловые — русские (Каталог); exp_you "
              "удалён — ход «You» (встроенный английский)",
              "Session: s" in md_ru and "Каталог: C:/x" in md_ru
              and "### 1. You — " in md_ru,
              "\n".join(md_ru.splitlines()[:6]))
        check("(г) образцы заголовков (_head_patterns) узнают ход и без "
              "exp_you в файле (слово встроенного английского)",
              len(html_export.turn_entries(md_ru, lang="1")) == 1,
              str(html_export.turn_entries(md_ru, lang="1")))
        check("(г) «чужое» слово в заголовке без слова файла — как "
              "прежде не узнаётся (7.10 зелёное: слово файла попадает "
              "в образцы)",
              html_export.turn_entries(
                  md_ru.replace("### 1. You —", "### 1. Vous —"),
                  lang="1") == [],
              str(html_export.turn_entries(
                  md_ru.replace("### 1. You —", "### 1. Vous —"),
                  lang="1")))
        payload_ru = json.dumps(ze.session_payload(
            _zc_row(title=""), zc_turns,
            options=ExportOptions(fmt="json", lang="1")),
            ensure_ascii=False)
        check("(г) JSON: чат без названия — запасное название встроенного "
              "английского (exp_zc_fallback_title удалён из файла)",
              '"title": "ZCode chat"' in payload_ru
              and labels.common("session", "1") == "Session",
              payload_ru[:160])
        # «чужой язык в файле»: слово файла попадает в образцы, как в 7.10
        fr_doc = dict(ru_doc)
        fr_doc.update(exp_you="Vous", exp_tools="Outils")
        (box / "lang_russian.1").write_text(
            json.dumps(fr_doc, ensure_ascii=False), encoding="utf-8-sig")
        i18n.refresh("1")
        md_fr = ze.render_markdown(
            _zc_row(), zc_turns,
            options=ExportOptions(fmt="md", lang="1"),
            stats={"context": 1234567, "total_spent": 32362})
        check("(г) «чужой язык в файле»: слово файла (Vous) — в образцах "
              "_head_patterns, ход узнаётся",
              "### 1. Vous — " in md_fr
              and len(html_export.turn_entries(md_fr, lang="1")) == 1,
              "\n".join(line for line in md_fr.splitlines()
                        if "Vous" in line)[:120])

        # --- (д) действительно битые файлы -------------------------------
        for p in sorted(box.glob("lang*")):
            p.unlink()
        (box / "lang_russian.1").write_text("не формат и не json",
                                            encoding="utf-8")
        bad_ver = doc_of("2", "en")
        bad_ver["_version"] = 4
        (box / "lang_english.2").write_text(
            json.dumps(bad_ver, ensure_ascii=False), encoding="utf-8-sig")
        # 2.32b (bug59, п. 3 владельца): файл без «lang_name» — прежде
        # третий битый случай; теперь целый, имя — номер файла «3»
        no_ver = doc_of("3", "zh")
        del no_ver["_version"]
        (box / "lang_chinese.3").write_text(
            json.dumps(no_ver, ensure_ascii=False), encoding="utf-8-sig")
        err = i18n.refresh("1")
        notes = i18n.file_notes()
        check("(д) не JSON и нет «_version» — «битые»; «_version» 4 — "
              "«новее» (2.32b, Р6.1.25., п. «г»), с сообщениями и "
              "именами файлов",
              err is True and i18n.broken_slots() == ("1", "3")
              and i18n.newer_slots() == (("2", "lang_english.2"),)
              and notes == [
                  i18n.tr("lang_file_error", num="1",
                          file="lang_russian.1",
                          reason=i18n.tr("lang_file_r_json")),
                  i18n.tr("lang_file_newer", num="2",
                          file="lang_english.2"),
                  i18n.tr("lang_file_error", num="3",
                          file="lang_chinese.3",
                          reason=i18n.tr("lang_file_r_no_version"))],
              f"{i18n.broken_slots()}/{notes}")
        no_name = doc_of("3", "zh")
        del no_name["lang_name"]
        (box / "lang_chinese.3").write_text(
            json.dumps(no_name, ensure_ascii=False), encoding="utf-8-sig")
        err = i18n.refresh("1")
        check("(д) 2.32b (bug59): файл 3 без «lang_name» — целый, имя «3», "
              "битые — только 1 (файл 2 «новее», Р6.1.25.)",
              err is True and i18n.broken_slots() == ("1",)
              and i18n.lang_names() == ("3",),   # 2.35rc: в поле только целый
              f"{i18n.broken_slots()}/{i18n.lang_names()}")
              

        # --- (е) незнакомый номер языка — запасной номер 1 ---------------
        for p in sorted(box.glob("lang*")):
            p.unlink()
        i18n.refresh("1")
        check("(е) незнакомый номер окна — встроенный русский (номер 1)",
              i18n.set_lang("несуществующий") is False
              and i18n.current_lang() == "1"
              and i18n.tr("refresh") == "Обновить SQL базу",
              f"{i18n.current_lang()}/{i18n.tr('refresh')!r}")
        check("(е) незнакомый номер экспорта — запасной номер 1 "
              "(встроенный русский)",
              ze.t("session", lang="9") == "Сессия"
              and ae.t("session", lang="") == "Сессия",
              f"{ze.t('session', lang='9')!r}/{ae.t('session', lang='')!r}")
        i18n.set_lang("1")
    finally:
        if old_env is None:
            os.environ.pop("EXPORTCHAT_CONFIG_DIR", None)
        else:
            os.environ["EXPORTCHAT_CONFIG_DIR"] = old_env
    i18n.refresh("1")


def test_html_prompt_bg_231b() -> None:
    """WT33 (2.31b): фон промптов человека в HTML — текст каждого хода
    человека (заголовки из turn_head) идёт в div class="prompt" со
    стилем var(--prompt-bg): чуть темнее фона страницы, в тёмной теме —
    чуть светлее; цвет текста и рамки не менялся. Блок открывается сразу
    за заголовком хода человека (якорь tN) и закрывается перед следующим
    заголовком h3 (ответ модели) или в конце документа; заголовок ответа
    без блока; вложенный h4 и самозакрытые блоки (код, вызовы) рамку не
    рвут; развёрнутый из вложения промпт и примечание под ним попадают
    внутрь (печатаются в тексте промпта до ответа). До правки — красные
    (блока нет)."""
    import html_export

    md = ("### 1. Вы — 01.02.2026 10:00\n\nвопрос человека\n\n"
          "### 2. GLM-5.3 — 01.02.2026 10:05\n\nответ модели\n")
    out = html_export.convert(md, title="Ч", lang="1")
    i_head = out.find('<h3 id="t1">')
    i_open = out.find('<div class="prompt">')
    i_text = out.find("<p>вопрос человека</p>")
    i_close = out.find("</div>", i_open)
    i_ans = out.find("GLM-5.3 — 01.02.2026 10:05")
    check("WT33: блок промпта открыт сразу после заголовка хода человека",
          0 <= i_head < i_open < i_text, out[i_head:i_head + 200])
    check("WT33: блок закрыт перед заголовком ответа модели",
          i_text < i_close < i_ans, out[max(i_close - 60, 0):i_close + 60])
    check("WT33: ответ модели без блока промпта",
          out.count('<div class="prompt">') == 1, "")
    md_end = "### 1. Вы — 01.02.2026 10:00\n\nпоследний ход — промпт\n"
    out_end = html_export.convert(md_end, title="Ч", lang="1")
    j = out_end.find("</div>", out_end.find("<p>последний ход — промпт"))
    check("WT33: чат кончился промптом — блок закрыт в конце документа",
          j != -1 and "<h3" not in out_end[j + 6:], out_end[-120:])
    md_h4 = ("### 1. Вы — 01.02.2026 10:00\n\nвопрос\n\n#### вложенный\n\n"
             "ещё текст\n\n### 2. GLM-5.3 — 01.02.2026 10:05\n\nответ\n")
    out_h4 = html_export.convert(md_h4, title="Ч", lang="1")
    i_open4 = out_h4.find('<div class="prompt">')
    i_close4 = out_h4.find("</div>", i_open4)
    check("WT33: h4 внутри промпта блок не рвёт",
          out_h4.count('<div class="prompt">') == 1
          and i_open4 < out_h4.find("<h4>") < i_close4
          and out_h4.find("<p>ещё текст</p>") < i_close4, "")
    css = re.search(r"<style>(.*?)</style>", out, re.S).group(1)
    check("WT33: фон промпта — переменная в светлой и тёмной теме и "
          "правило блока",
          "--prompt-bg: #eef1f4" in css and "--prompt-bg: #272a2d" in css
          and "div.prompt { background: var(--prompt-bg)" in css, css[:200])
    # 2.32b (bug56, владелец 11.12.2026): два промпта человека подряд —
    # в md второй печатается мелкой строкой «**N. Вы — время**» (bug18),
    # и в HTML оба сливались в один серый блок. Теперь у второго свой
    # блок, между ними полоска фона страницы; заголовок второго — внутри
    # своего блока; в оглавлении на нём кончается текст первого промпта.
    md56 = ("### 1. Вы — 01.02.2026 10:00\n\nпервый промпт\n\n"
            "**2. Вы — 01.02.2026 10:01**\n\nвторой промпт\n\n"
            "### GLM-5.3 — 01.02.2026 10:05\n\nответ модели\n")
    out56 = html_export.convert(md56, title="Ч", lang="1")
    o1 = out56.find('<div class="prompt">')
    c1 = out56.find("</div>", o1)
    o2 = out56.find('<div class="prompt">', c1)
    c2 = out56.find("</div>", o2)
    i_head2 = out56.find("<strong>2. Вы — 01.02.2026 10:01</strong>")
    i_ans = out56.find("<h3>GLM-5.3")
    check("bug56: у второго промпта подряд свой серый блок",
          out56.count('<div class="prompt">') == 2
          and 0 <= o1 < c1 < o2 < c2, out56[o1 - 20:o2 + 60])
    check("bug56: заголовок второго промпта — внутри его блока, до ответа",
          o2 < i_head2 < c2 < i_ans, "")
    check("bug56: между блоками полоска фона страницы — правило стилей",
          "div.prompt + div.prompt { margin-top:" in out56
          and "div.prompt + div.prompt > :first-child { margin-top: 0; }"
          in out56, "")
    toc56 = out56[out56.find('<nav class="toc">'):out56.find("</nav>")]
    check("bug56: в оглавлении текст первого промпта кончается на втором",
          "первый промпт" in toc56 and "2. Вы" not in toc56
          and "второй промпт" not in toc56, toc56[:300])
    # второй промпт — развёрнутая вставка с пустым запросом: тоже отдельно
    md56b = ("### 1. Вы — 01.02.2026 10:00\n\nпервый промпт\n\n"
             "**2. Вы — 01.02.2026 10:01**\n\n_[пустой запрос]_\n\n"
             "текст вставки\n\n### GLM-5.3 — 01.02.2026 10:05\n\nответ\n")
    out56b = html_export.convert(md56b, title="Ч", lang="1")
    check("bug56: второй промпт с пустым запросом — тоже отдельный блок",
          out56b.count('<div class="prompt">') == 2
          and out56b.find("текст вставки") > out56b.find(
              '<div class="prompt">', out56b.find("</div>")), "")
    # такая строка в ответе модели — обычный жирный абзац, блок не рвёт
    md56c = ("### 1. Вы — 01.02.2026 10:00\n\nпервый промпт\n\n"
             "### GLM-5.3 — 01.02.2026 10:05\n\n**1. Вы — 02.02.2026 11:00**\n\n"
             "ответ модели\n")
    out56c = html_export.convert(md56c, title="Ч", lang="1")
    i_ans_c = out56c.find("<h3>GLM-5.3")
    check("bug56: строка «**N. Вы — …**» в ответе модели блок не рвёт",
          out56c.count('<div class="prompt">') == 1
          and out56c.find("<strong>1. Вы — 02.02.2026 11:00</strong>")
          > i_ans_c
          and "</div>" not in out56c[i_ans_c:out56c.find("<hr>")], "")
    # тот же случай на английских надписях
    out56en = html_export.convert(
        md56.replace("Вы", "You"), title="Ч", lang="2")
    check("bug56: английский — тоже два блока",
          out56en.count('<div class="prompt">') == 2, "")


def test_unfolded_prompt_230b() -> None:
    """2.30b (WT31 + bug47): свёрнутый промпт ZCode — длинная вставка
    текста ушла во вложение-файл, промпт пуст. Ход с пустым промптом
    не теряется (bug47), вложение-вставка разворачивается: текст файла
    на диске, нет файла — превью из базы (обрезано — начало с признаком
    неполноты), нет ни того ни другого — примечание о неудаче.
    Случаи на учебной базе (временная папка, до правки — красные):
    (а) файл на диске есть — текст из файла; (б) файла нет, превью
    целое — текст из базы; (в) файла нет, превью обрезано — начало и
    «unfolded_partial» в json; (г) ни файла, ни превью — запрос пуст,
    примечание о неудаче; (д) промпт с текстом и текстовое вложение —
    обычное вложение, примечаний нет; (е) пустой промпт + картинка
    (bug47) — ход не потерян, блок «Вложено:» и шапка «Сообщений» на
    месте, оглавление HTML видит ход. Для каждого — md, txt, json
    (unfolded_from/unfolded_partial, вложения прежними четырьмя
    ключами); html из markdown — для (а) (примечание — абзацем);
    на трёх языках — (а); два свёрнутых промпта одного хода — тексты
    через пустую строку, примечания по одному, имена через запятую."""
    import html_export
    import turns as turns_mod
    import zcode_export as ze

    tmp = Path(tempfile.mkdtemp(prefix="z5_units_wt31_"))
    try:
        # файл-вставка настоящей формы: tmp/paste-attachments/<дата>/
        paste_dir = tmp / "paste-attachments" / "2026-12-08"
        paste_dir.mkdir(parents=True)
        real = paste_dir / "pasted-text-20261208-151603-fcbf6b5a.txt"
        FILE_TEXT = "ПРОМПТ-ИЗ-ФАЙЛА\nвторая строка"
        real.write_bytes(FILE_TEXT.encode("utf-8"))
        gone = tmp / "gone"  # пути, которых на диске нет
        db = tmp / "unfolded.sqlite"
        con = sqlite3.connect(db)
        con.executescript("""
        create table session (id text primary key, title text,
            directory text, time_created int, time_updated int,
            time_deleted int, time_archived int, task_type text,
            parent_id text, version text, revert text);
        create table message (id text primary key, session_id text,
            sequence int, data text, time_created int);
        create table part (message_id text, sequence int, data text);
        create table session_purge (session_id text primary key,
            state text);
        create table model_usage (id text primary key, session_id text,
            query_source text, input_tokens int, output_tokens int,
            started_at int, provider_total_tokens int,
            computed_total_tokens int, model_id text,
            assistant_message_id text, variant text, agent text,
            duration_ms int);
        """)

        def put(sid: str, msgs: list) -> None:
            """Сессия и её журнал: msgs — (id, seq, data, [(seq, часть)])."""
            con.execute("insert into session values (?,?,?,?,?,null,null,"
                        "'interactive',null,'9.9.9',null)",
                        (sid, "свиток " + sid, "C:/x", 1, 999))
            for mid, seq, data, parts in msgs:
                con.execute("insert into message values (?,?,?,?,?)",
                            (mid, sid, seq, json.dumps(data), seq * 60000))
                for pseq, part in parts:
                    con.execute("insert into part values (?,?,?)",
                                (mid, pseq, json.dumps(part)))

        def paste_part(name: str, path: str, preview: str | None = None,
                       truncated: bool = False,
                       mime: str = "text/plain") -> dict:
            """Часть «file» как в настоящей базе: mime, имя, путь и
            metadata с размером и превью (текст + признак обрезки)."""
            meta: dict = {"sizeBytes": 27147, "storageKind": "file",
                          "originalUrl": path}
            if preview is not None:
                meta["preview"] = {"text": preview, "truncated": truncated,
                                   "originalBytes": 300, "totalLines": 9,
                                   "startLine": 0}
            return {"type": "file", "mime": mime, "filename": name,
                    "url": path, "metadata": meta}

        put("sa", [  # (а) файл на диске есть — текст из файла
            ("sa_m1", 1, {"role": "user"},
             [(1, {"type": "text", "text": ""}),
              (2, paste_part("pasted-text-230b-a.txt", str(real)))]),
            ("sa_a1", 2, {"role": "assistant"},
             [(1, {"type": "text", "text": "ОТВЕТ-А"})]),
        ])
        put("sb", [  # (б) файла нет — превью базы целое
            ("sb_m1", 1, {"role": "user"},
             [(1, paste_part("pasted-text-230b-b.txt", str(gone / "b.txt"),
                             preview="ПРОМПТ-ИЗ-БАЗЫ"))]),
            ("sb_a1", 2, {"role": "assistant"},
             [(1, {"type": "text", "text": "ОТВЕТ-Б"})]),
        ])
        put("sc", [  # (в) файла нет — в базе только начало
            ("sc_m1", 1, {"role": "user"},
             [(1, paste_part("pasted-text-230b-c.txt", str(gone / "c.txt"),
                             preview="НАЧАЛО ПРОМПТА", truncated=True))]),
        ])
        put("sd", [  # (г) ни файла, ни превью — не развёрнуто
            ("sd_m1", 1, {"role": "user"},
             [(1, paste_part("pasted-text-230b-d.txt",
                             str(gone / "d.txt")))]),
        ])
        put("se", [  # (д) промпт с текстом + текстовый файл — обычное вложение
            ("se_m1", 1, {"role": "user"},
             [(1, {"type": "text", "text": "обычный промпт-230б"}),
              (2, paste_part("pasted-text-230b-e.txt", str(real)))]),
        ])
        put("sf", [  # (е) bug47: пустой промпт + картинка — ход не теряется
            ("sf_m1", 1, {"role": "user"},
             [(1, paste_part("shot-230b.png", str(gone / "f.png"),
                             mime="image/png"))]),
        ])
        put("sg", [  # два свёрнутых промпта одного хода — оба развёрнуты
            ("sg_m1", 1, {"role": "user"},
             [(1, paste_part("pasted-text-230b-g1.txt", str(real))),
              (2, paste_part("pasted-text-230b-g2.txt", str(gone / "g.txt"),
                             preview="ПРОМПТ-ИЗ-БАЗЫ"))]),
        ])
        put("si", [  # 2.32b (bug64): развёрнуто (файл) + неудачное — блок
                     # из одной строки неудачного
            ("si_m1", 1, {"role": "user"},
             [(1, paste_part("pasted-text-230b-i1.txt", str(real))),
              (2, paste_part("pasted-text-230b-i2.txt",
                             str(gone / "i.txt")))]),
        ])
        con.commit()

        ad = adapter_for("zcode")
        zc = ad.open(db)

        def export(sid: str, fmt: str, lang: str = "1") -> str:
            res = ad.export_chat(zc, sid, tmp / "out",
                                 ExportOptions(fmt=fmt, lang=lang))
            return Path(res["path"]).read_text(encoding="utf-8-sig")

        def payload(sid: str, lang: str = "1") -> dict:
            return json.loads(export(sid, "json", lang))

        # примечания (ru) — тексты владельца дословно
        NAME_A = "pasted-text-230b-a.txt"
        NOTE_A = f'Промпт развёрнут из вложения: "{NAME_A}"'
        NAME_B = "pasted-text-230b-b.txt"
        NOTE_B = (f'Промпт развёрнут из вложения: "{NAME_B}" — файл не '
                  'найден, текст взят из базы')
        NAME_C = "pasted-text-230b-c.txt"
        NOTE_C = (f'Промпт развёрнут из вложения: "{NAME_C}" — файл не '
                  'найден, текст неполный: в базе только начало')
        NAME_D = "pasted-text-230b-d.txt"
        NOTE_D = (f'Вложение не развёрнуто: "{NAME_D}" — файл не найден')

        def records(turn) -> list:
            return [(u.name, u.source, u.partial) for u in turn.unfolded]

        # --- случай (а): файл на диске ------------------------------------
        turns_a = ze.build_turns(zc, "sa", lang="1")
        check("WT31 (а): один ход, запрос — текст файла",
              len(turns_a) == 1 and turns_a[0].request == FILE_TEXT, "")
        check("WT31 (а): запись развёртывания (имя, file, полный)",
              len(turns_a[0].unfolded) == 1
              and isinstance(turns_a[0].unfolded[0],
                             turns_mod.ZcUnfolded)
              and records(turns_a[0]) == [(NAME_A, "file", False)]
              and [(a.name, a.media) for a in turns_a[0].attachments]
              == [(NAME_A, "text/plain")],
              str(records(turns_a[0])))
        md_a = export("sa", "md")
        check("WT31 (а): md ru — текст и примечание абзацем; 2.32b\n"
              "              (bug64): развёрнутое вложение в блоке не "
              "печатается — блока нет вовсе",
              f"{FILE_TEXT}\n\n{NOTE_A}\n" in md_a
              and f"_{NOTE_A}_" not in md_a
              and "Вложено" not in md_a
              and f'- "{NAME_A}"' not in md_a
              and "Сообщений: 1 / 1" in md_a, md_a[:400])
        txt_a = export("sa", "txt")
        check("WT31 (а): txt ru — примечание на следующей строке; "
              "блока вложений нет (2.32b, bug64)",
              f"{FILE_TEXT}\n{NOTE_A}\n" in txt_a
              and "Вложено" not in txt_a, txt_a[:400])
        pj = payload("sa")
        req = pj["turns"][0]["request"]
        check("WT31 (а): json — текст в request, unfolded_from, ключи",
              req["text"] == FILE_TEXT
              and req["unfolded_from"] == NAME_A
              and list(req) == ["text", "at", "at_local", "unfolded_from"]
              and list(pj["turns"][0]["attachments"][0])
              == ["name", "path", "media", "size"],
              str(req))
        html_a = export("sa", "html")
        check("WT31 (а): html — примечание обычным абзацем (2.32b, bug54:\n"
              "              без подчёркиваний в md и буквальных знаков в html)",
              f"<p>{NOTE_A}</p>" in html_a
              and f"<em>{NOTE_A}</em>" not in html_a
              and f"_{NOTE_A}_" not in html_a
              and f"*{NOTE_A}*" not in html_a, html_a[600:1200])
        for lang in ("2", "3"):
            note = ze.LABELS[lang]["exp_zc_unfolded"].format(name=NAME_A)
            check(f"WT31 (а): md {lang} — примечание по ключу",
                  f"\n{note}\n" in export("sa", "md", lang)
                  and f"_{note}_" not in export("sa", "md", lang), "")
            check(f"WT31 (а): json {lang} — unfolded_from на месте",
                  payload("sa", lang)["turns"][0]["request"]["unfolded_from"]
                  == NAME_A, "")

        # --- случай (б): превью целое -------------------------------------
        turns_b = ze.build_turns(zc, "sb", lang="1")
        check("WT31 (б): запрос — текст превью, источник preview",
              len(turns_b) == 1 and turns_b[0].request == "ПРОМПТ-ИЗ-БАЗЫ"
              and records(turns_b[0]) == [(NAME_B, "preview", False)],
              str(records(turns_b[0])))
        check("WT31 (б): md ru — примечание «текст взят из базы»; "
              "блока вложений нет (2.32b, bug64)",
              f"\n{NOTE_B}\n" in export("sb", "md")
              and "Вложено" not in export("sb", "md")
              and f"_{NOTE_B}_" not in export("sb", "md"), "")
        req = payload("sb")["turns"][0]["request"]
        check("WT31 (б): json — unfolded_from без признака неполноты",
              req["text"] == "ПРОМПТ-ИЗ-БАЗЫ"
              and req["unfolded_from"] == NAME_B
              and "unfolded_partial" not in req, str(req))

        # --- случай (в): превью обрезано -----------------------------------
        turns_c = ze.build_turns(zc, "sc", lang="1")
        check("WT31 (в): запрос — начало из базы, признак partial",
              len(turns_c) == 1 and turns_c[0].request == "НАЧАЛО ПРОМПТА"
              and records(turns_c[0]) == [(NAME_C, "preview", True)],
              str(records(turns_c[0])))
        check("WT31 (в): md ru — примечание «в базе только начало»; "
              "блока вложений нет (2.32b, bug64)",
              f"\n{NOTE_C}\n" in export("sc", "md")
              and "Вложено" not in export("sc", "md")
              and f"_{NOTE_C}_" not in export("sc", "md"), "")
        req = payload("sc")["turns"][0]["request"]
        check("WT31 (в): json — unfolded_partial: true последним ключом",
              req["unfolded_from"] == NAME_C
              and req["unfolded_partial"] is True
              and list(req) == ["text", "at", "at_local", "unfolded_from",
                                "unfolded_partial"], str(req))

        # --- 2.33b (bug66, решение владельца): подробных предупреждений о
        # непрочитанном файле в шапке больше нет — ни в одном формате и в
        # паке; примечания развёртывания остаются ---------------------------
        wb = []
        ze.build_turns(zc, "sb", lang="1", warnings=wb)
        check("WT31 2.33b (б): кортежей «file» в предупреждениях нет",
              wb == [], str(wb))
        check("WT31 2.33b (б): md/txt/html — строки «⚠ … не прочитан» нет, "
              "примечание о развёртывании на месте",
              all("не прочитан" not in export("sb", fmt)
                  for fmt in ("md", "txt", "html"))
              and NOTE_B in export("sb", "md"), "")
        pj_b = payload("sb")
        check("WT31 2.33b (б): json — поля warnings нет",
              pj_b.get("warnings") in (None, []), str(pj_b.get("warnings")))
        wc = []
        ze.build_turns(zc, "sc", lang="1", warnings=wc)
        check("WT31 2.33b (в): превью обрезано — предупреждений нет;\n"
              "              прежнее примечание «в базе только начало»",
              wc == [] and "не прочитан" not in export("sc", "md")
              and NOTE_C in export("sc", "md"), "")
        wa = []
        ze.build_turns(zc, "sa", lang="1", warnings=wa)
        check("WT31 2.32b (а): файл прочитан — предупреждений нет",
              wa == [], str(wa))

        # --- случай (г): ни файла, ни превью --------------------------------
        turns_d = ze.build_turns(zc, "sd", lang="1")
        check("WT31 (г): ход остался, запрос пуст, запись о неудаче",
              len(turns_d) == 1 and turns_d[0].request == ""
              and records(turns_d[0]) == [(NAME_D, "", False)]
              and len(turns_d[0].attachments) == 1, str(records(turns_d[0])))
        md_d = export("sd", "md")
        check("WT31 (г): md ru — [пустой запрос] и примечание о неудаче",
              f"_[пустой запрос]_\n\n{NOTE_D}\n" in md_d
              and f"_{NOTE_D}_" not in md_d
              and f'- "{NAME_D}" (text/plain,' in md_d, md_d[:400])
        txt_d = export("sd", "txt")
        check("WT31 (г): txt ru — примечание сразу за строкой запроса",
              f"[пустой запрос]\n{NOTE_D}\n" in txt_d, txt_d[:400])
        req = payload("sd")["turns"][0]["request"]
        check("WT31 (г): json — unfolded_from нет, вложение на месте",
              req["text"] == "" and "unfolded_from" not in req
              and "unfolded_partial" not in req
              and list(payload("sd")["turns"][0]["attachments"][0])
              == ["name", "path", "media", "size"], str(req))

        # --- случай (д): промпт с текстом — обычное вложение ---------------
        turns_e = ze.build_turns(zc, "se", lang="1")
        check("WT31 (д): запрос прежний, развёртывания нет",
              len(turns_e) == 1
              and turns_e[0].request == "обычный промпт-230б"
              and turns_e[0].unfolded == [], "")
        md_e = export("se", "md")
        check("WT31 (д): md ru — примечаний нет, вложение обычное",
              "развёрнут" not in md_e
              and "обычный промпт-230б" in md_e
              and f'- "pasted-text-230b-e.txt" (text/plain,' in md_e,
              md_e[:400])

        # --- случай (е): bug47 — пустой промпт + картинка ------------------
        turns_f = ze.build_turns(zc, "sf", lang="1")
        check("WT31 (е): ход с картинкой не потерян, развёртывания нет",
              len(turns_f) == 1 and turns_f[0].request == ""
              and turns_f[0].unfolded == []
              and turns_f[0].attachments[0].name == "shot-230b.png", "")
        md_f = export("sf", "md")
        entries = html_export.turn_entries(md_f, "1")
        check("WT31 (е): md ru — [пустой запрос], «Вложено», шапка",
              "_[пустой запрос]_" in md_f
              and '**📎 Вложено:**\n- "shot-230b.png" (image/png,' in md_f
              and "Сообщений: 1 / 0" in md_f, md_f[:400])
        check("WT31 (е): оглавление HTML видит ход с картинкой",
              len(entries) == 1 and "Вы" in entries[0][0], str(entries))

        # --- два свёрнутых промпта одного хода ------------------------------
        NAME_G1 = "pasted-text-230b-g1.txt"
        NAME_G2 = "pasted-text-230b-g2.txt"
        turns_g = ze.build_turns(zc, "sg", lang="1")
        check("WT31 два: тексты через пустую строку, две записи",
              len(turns_g) == 1
              and turns_g[0].request == f"{FILE_TEXT}\n\nПРОМПТ-ИЗ-БАЗЫ"
              and records(turns_g[0]) == [(NAME_G1, "file", False),
                                          (NAME_G2, "preview", False)],
              str(records(turns_g[0])))
        md_g = export("sg", "md")
        check("WT31 два: md ru — по примечанию на каждое вложение (2.32b, "
              "bug54: обычные абзацы, без подчёркиваний); 2.32b (bug64): "
              "обе развёрнуты — блока вложений нет",
              f'\nПромпт развёрнут из вложения: "{NAME_G1}"\n' in md_g
              and f'\nПромпт развёрнут из вложения: "{NAME_G2}" — файл не '
                  'найден, текст взят из базы\n' in md_g
              and "Вложено" not in md_g
              and '_Промпт развёрнут из вложения' not in md_g, md_g[:400])
        req = payload("sg")["turns"][0]["request"]
        check("WT31 два: json — имена через запятую с пробелом; вложения "
              "в json не меняются (2.32b, bug64)",
              req["unfolded_from"] == f"{NAME_G1}, {NAME_G2}"
              and len(payload("sg")["turns"][0]["attachments"]) == 2,
              str(req))

        # --- 2.32b (bug64 «г»): развёрнуто и неудачное — блок из одного ---
        NAME_I1 = "pasted-text-230b-i1.txt"
        NAME_I2 = "pasted-text-230b-i2.txt"
        turns_i = ze.build_turns(zc, "si", lang="1")
        check("WT31 2.32b (bug64): развёрнуто и неудачное — запрос из "
              "успешного, записи по одной",
              len(turns_i) == 1 and turns_i[0].request == FILE_TEXT
              and records(turns_i[0]) == [(NAME_I1, "file", False),
                                          (NAME_I2, "", False)],
              str(records(turns_i[0])))
        md_i = export("si", "md")
        check("WT31 2.32b (bug64): md — примечания обоих, блок из одной "
              "строки неудачного вложения",
              f'\nПромпт развёрнут из вложения: "{NAME_I1}"\n' in md_i
              and 'Вложение не развёрнуто' in md_i
              and md_i.count("**📎 Вложено:**") == 1
              and f'- "{NAME_I1}"' not in md_i
              and f'- "{NAME_I2}"' in md_i,
              [l for l in md_i.splitlines() if "230b-i" in l][:4])

        # --- (ж) настоящая запись (2.31b, bug50): части дословно из базы
        # чата «Untitled session - pasted-text» (учебная база — по образцу
        # настоящей записи, не по предположению): metadata с storageKind
        # inline, recoverability, originalBytes/totalLines/startLine,
        # блок source; файл на диске с переносами \r\n (27 147 байт),
        # превью базы — тот же текст с \n. Файл на диске старше превью —
        # текст из ФАЙЛА, переносы \r\n в json сохраняются.
        NAME_H = "pasted-text-20261208-151603-fcbf6b5a.txt"
        FILE_TEXT_H = ("ответ ИИ:\r\n\r\nДа, вполне реально — и, пожалуй, "
                       "проще, чем десктопное приложение. Но есть три "
                       "разных способа.\r\n\r\n"
                       "Вариант 1. Через DOM (просто, но хрупко)")
        PREVIEW_H = FILE_TEXT_H.replace("\r\n", "\n")
        NOTE_H = f'Промпт развёрнут из вложения: "{NAME_H}"'
        real_h = paste_dir / NAME_H
        real_h.write_bytes(FILE_TEXT_H.encode("utf-8"))

        def paste_part_real(path: str) -> dict:
            """Часть «file» настоящей записи: metadata целиком
            (storageKind inline, recoverability, originalUrl, preview) и
            блок source — как в базе ZCode 4.0.0 (факты шага 4, 2.31b)."""
            return {"type": "file", "mime": "text/plain", "filename": NAME_H,
                    "url": path,
                    "source": {"type": "file", "path": path,
                               "text": {"value": path, "start": 0,
                                        "end": 95}},
                    "metadata": {"originalUrl": path, "sizeBytes": 27147,
                                 "storageKind": "inline",
                                 "recoverability": "provider_ready",
                                 "preview": {"text": PREVIEW_H,
                                             "truncated": False,
                                             "originalBytes": 27147,
                                             "totalLines": 232,
                                             "startLine": 1}}}

        put("sh", [
            ("sh_m1", 1, {"role": "user"},
             [(1, {"type": "text", "text": "",
                   "time": {"start": 1796732187384, "end": 1796732187384}}),
              (2, paste_part_real(str(real_h)))]),
        ])
        con.commit()
        turns_h = ze.build_turns(zc, "sh", lang="1")
        check("bug50 (ж): запрос — текст файла с \\r\\n, не превью базы",
              len(turns_h) == 1 and turns_h[0].request == FILE_TEXT_H
              and records(turns_h[0]) == [(NAME_H, "file", False)],
              ascii(turns_h[0].request[:80]))
        md_h = export("sh", "md")
        check("bug50 (ж): md ru — текст и примечание, переносы как у записи; "
              "2.32b (bug64): блока вложений нет",
              f"{PREVIEW_H}\n\n{NOTE_H}\n" in md_h
              and "Вложено" not in md_h
              and f"_{NOTE_H}_" not in md_h
              and f'- "{NAME_H}"' not in md_h, md_h[:400])
        txt_h = export("sh", "txt")
        check("bug50 (ж): txt ru — примечание на следующей строке",
              f"{PREVIEW_H}\n{NOTE_H}\n" in txt_h, txt_h[:400])
        req = payload("sh")["turns"][0]["request"]
        check("bug50 (ж): json — \\r\\n сохранены, unfolded_from, превью\n"
              "              в json не идёт",
              req["text"] == FILE_TEXT_H
              and req["unfolded_from"] == NAME_H
              and "unfolded_partial" not in req
              and list(payload("sh")["turns"][0]["attachments"][0])
              == ["name", "path", "media", "size"], str(req)[:200])
        html_h = export("sh", "html")
        check("bug50 (ж): html — примечание обычным абзацем (bug54)",
              f"<p>{NOTE_H}</p>" in html_h
              and f"<em>{NOTE_H}</em>" not in html_h, html_h[600:1200])
        ad.close(zc)
    finally:
        con.close()
        shutil.rmtree(tmp, ignore_errors=True)


def test_unfolded_prompt_231b() -> None:
    """2.31b (bug50): свёрнутый промпт AutoClaw — длинная вставка текста
    ушла во вложение (запись attachment, маркер «Attached workspace
    files» в effectivePrompt), текст промпта пуст. Ход с пустым промптом
    не теряется (правило bug47 ZCode), вложение-вставка разворачивается
    (разворачивание по тем же правилам, что ZCode — Р3.WT31): текст
    файла на диске (workspacePath от корня воркспейса
    work_workspaces.root_path — факты шага 4 раунда 2.31b). В базе
    AutoClaw превью вложения НЕ хранится (поля preview нет у всех 23
    вложений живой базы), поэтому случаев «файла нет — превью
    целое/обрезано» у этого движка нет: файла нет — «в базе текста
    нет», примечание о неудаче. Случаи на учебной базе (временная
    папка, до правки — красные): (а) файл на диске есть — текст из
    файла, примечание, json unfolded_from; (б) файла нет — примечание
    о неудаче, запрос пуст, блок «Прикреплено» на месте; воркспейса
    нет вовсе (workspace_id NULL) — то же; (в) промпт с текстом и
    текстовый файл — обычное вложение, примечаний нет; (г) пустой
    промпт и не текстовый файл (odt) — ход не потерян (фильтр пустых
    ходов), «Прикреплено», развёртывания нет; (д) два текстовых
    вложения одного хода — тексты через пустую строку, примечания по
    одному, имена через запятую. Для каждого — md, txt, json
    (unfolded_from); html из markdown — для (а) (примечание — абзацем);
    на трёх языках — (а)."""
    import turns as turns_mod
    import autoclaw_export as ae

    tmp = Path(tempfile.mkdtemp(prefix="z5_units_bug50_"))
    try:
        # воркспейс настоящей формы: .zwork/attachments/<ревизия>/<имя>
        REV = "29339e5f-47d7"
        ws = tmp / "workspace"
        att_dir = ws / ".zwork" / "attachments" / REV
        att_dir.mkdir(parents=True)
        FILE_TEXT = ("# CG-AC-TRIAL — испытание измерителя контекста\n\n"
                     "Это работа по этому тексту. Вопросов не задавать.")
        real = att_dir / "pasted_text_20261207T195109184Z_a509ca21.txt"
        real.write_bytes(FILE_TEXT.encode("utf-8"))   # как в настоящей базе — \n
        real2 = att_dir / "pasted_text_20261207T195201000Z_b17d02f3.txt"
        real2.write_bytes("ВТОРОЙ ПРОМПТ-ИЗ-ФАЙЛА".encode("utf-8"))
        db = tmp / "unfolded_ac.sqlite"
        con = sqlite3.connect(db)
        con.executescript("""
            create table work_sessions (session_id text primary key,
                title text, created_at text, updated_at text,
                deleted_at text, workspace_id text, archived_at text);
            create table work_workspaces (workspace_id text primary key,
                display_name text, root_path text, is_default int);
            create table neutral_session_entries (session_id text,
                session_seq int, entry_type text, payload text,
                committed_at text);
            create table governed_tool_artifacts (artifact_id text
                primary key, session_id text, tool_call_id text,
                tool_id text, display_name text, source_path text,
                media_type text, byte_length int, created_at text,
                artifact_presentation text);
            create table work_runs (session_id text, status text,
                created_at text, usage_json text);
        """)
        con.execute("insert into work_workspaces values (?,?,?,1)",
                    ("ws-1", "默认项目", str(ws)))

        def staged(name: str, size: int, *, kind: str = "staged") -> dict:
            """Вложение записи attachment — как в настоящей базе (факты
            шага 4): kind, mediaType, byteLength, revision,
            contentDigest, workspacePath."""
            return {"attachment": {
                "kind": kind, "mediaType": "text/plain",
                "byteLength": size,
                "revision": REV,
                "contentDigest": "726509a2188decebbb613d303525ba52c74c",
                "name": name,
                "workspacePath": f".zwork/attachments/{REV}/{name}"}}

        def marker_line(name: str, size: int, *,
                        mime: str = "text/plain") -> str:
            return (f"- {name}: .zwork/attachments/{REV}/{name} "
                    f"({mime}, {size} bytes)")

        def request_entry(name: str, size: int, *,
                          text: str = "", mime: str = "text/plain") -> tuple:
            """Запись request настоящей формы: текст промпта (пустой у
            свёрнутого) и effectivePrompt с маркером-строкой вложения."""
            prompt = ""
            if text:
                prompt = text + "\n\n"
            prompt += ("Attached workspace files (use read when needed):\n"
                       + marker_line(name, size, mime=mime))
            return ("request", json.dumps(
                {"data": {"effectivePrompt": prompt, "text": text,
                          "model": {"model": "zai_glm-5.3-flash"},
                          "thinkingLevel": "low"}}))

        def put(sid: str, ws_id: str | None, entries: list) -> None:
            con.execute("insert into work_sessions values "
                        "(?,?,?,?,null,?,null)",
                        (sid, "свиток " + sid, "2026-12-07T19:51:20.923Z",
                         "2026-12-07T20:01:13.639Z", ws_id))
            seq = 0
            for kind, payload in entries:
                seq += 1
                con.execute("insert into neutral_session_entries values "
                            "(?,?,?,?,?)",
                            (sid, seq, kind, payload,
                             "2026-12-07T19:51:%02d.923Z" % seq))
        NAME_A = "pasted_text_20261207T195109184Z_a509ca21.txt"
        NOTE_A = f'Промпт развёрнут из вложения: "{NAME_A}"'
        NAME_B = "pasted_text_20261207T195312345Z_c44e33f2.txt"
        NOTE_B = f'Вложение не развёрнуто: "{NAME_B}" — файл не найден'
        NAME_E = "pasted_text_20261207T195201000Z_b17d02f3.txt"

        # (а) файл на диске есть — текст из файла; (б) файла нет —
        # примечание о неудаче; воркспейса нет — то же
        put("sa", "ws-1", [
            request_entry(NAME_A, 4164),
            ("attachment", json.dumps({"data": staged(NAME_A, 4164)})),
            ("answer", json.dumps({"data": {
                "finishReason": "stop", "text": "ОТВЕТ-А",
                "model": {"model": "zai_glm-5.3-flash"}}})),
        ])
        put("sb", "ws-1", [
            request_entry(NAME_B, 4096),
            ("attachment", json.dumps({"data": staged(NAME_B, 4096)})),
        ])
        put("sc", None, [
            request_entry(NAME_B, 4096),
            ("attachment", json.dumps({"data": staged(NAME_B, 4096)})),
        ])
        # (в) промпт с текстом и текстовый файл — обычное вложение
        put("sd", "ws-1", [
            request_entry(NAME_A, 4164, text="обычный промпт-231б"),
            ("attachment", json.dumps({"data": staged(NAME_A, 4164)})),
        ])
        # (г) пустой промпт и не текстовый файл — ход не теряется
        put("sf", "ws-1", [
            request_entry("препринт-231б.odt", 90000,
                          mime="application/octet-stream"),
            ("attachment", json.dumps({"data": {
                "attachment": {"kind": "staged", "mediaType":
                               "application/octet-stream",
                               "byteLength": 90000, "revision": REV,
                               "contentDigest": "0" * 16,
                               "name": "препринт-231б.odt",
                               "workspacePath":
                               f".zwork/attachments/{REV}/препринт-231б.odt"}}})),
        ])
        # (д) два текстовых вложения одного хода — оба развёрнуты
        put("sg", "ws-1", [
            ("request", json.dumps({"data": {
                "effectivePrompt":
                    "Attached workspace files (use read when needed):\n"
                    + marker_line(NAME_A, 4164) + "\n"
                    + marker_line(NAME_E, 22),
                    "text": "",
                    "model": {"model": "zai_glm-5.3-flash"}}})),
            ("attachment", json.dumps({"data": staged(NAME_A, 4164)})),
            ("attachment", json.dumps({"data": staged(NAME_E, 22)})),
        ])
        # (е, 2.32b bug61): файл-вставка на пути длиннее 260 знаков —
        # разворачивается (чтение через long_path)
        import filekit as _fk
        deep = ws
        k = 0
        while len(str(deep / "pasted_text_deep.txt")) <= 265:
            deep = deep / (f"глубина-{k:02d}-" + "ё" * 8)
            k += 1
        NAME_L = "pasted_text_deep.txt"
        deep_rel = str(deep.relative_to(ws) / NAME_L).replace("\\", "/")
        os.makedirs(_fk.long_path(deep), exist_ok=True)
        with open(_fk.long_path(deep / NAME_L), "wb") as fh:
            fh.write("ПРОМПТ-ИЗ-ДЛИННОГО-ПУТИ".encode("utf-8"))
        assert not (deep / NAME_L).exists()   # обычные вызовы не видят
        put("sh", "ws-1", [
            ("request", json.dumps({"data": {
                "effectivePrompt":
                    "Attached workspace files (use read when needed):\n"
                    + f"- {NAME_L}: {deep_rel} (text/plain, 25 bytes)",
                "text": "",
                "model": {"model": "zai_glm-5.3-flash"}}})),
            ("attachment", json.dumps({"data": {"attachment": {
                "kind": "staged", "mediaType": "text/plain",
                "byteLength": 25, "revision": REV,
                "contentDigest": "7" * 36,
                "name": NAME_L, "workspacePath": deep_rel}}})),
        ])
        con.commit()

        ad = adapter_for("autoclaw")
        zc = ad.open(db)

        def export(sid: str, fmt: str, lang: str = "1") -> str:
            res = ad.export_chat(zc, sid, tmp / "out",
                                 ExportOptions(fmt=fmt, lang=lang))
            return Path(res["path"]).read_text(encoding="utf-8-sig")

        def payload(sid: str, lang: str = "1") -> dict:
            return json.loads(export(sid, "json", lang))

        def records(turn) -> list:
            return [(u.name, u.source, u.partial) for u in turn.unfolded]

        # --- случай (а): файл на диске ------------------------------------
        turns_a = ae.build_turns(zc, "sa", [], lang="1")
        check("bug50 AC (а): один ход, запрос — текст файла",
              len(turns_a) == 1 and turns_a[0].request == FILE_TEXT, "")
        check("bug50 AC (а): запись развёртывания (имя, file, полный)",
              len(turns_a[0].unfolded) == 1
              and isinstance(turns_a[0].unfolded[0], turns_mod.AcUnfolded)
              and records(turns_a[0]) == [(NAME_A, "file", False)]
              and [(a.name, a.media) for a in turns_a[0].attachments]
              == [(NAME_A, "text/plain")],
              str(records(turns_a[0])))
        md_a = export("sa", "md")
        check("bug50 AC (а): md ru — текст, примечание абзацем; 2.32b\n"
              "              (bug64): развёрнутое в блоке не печатается — "
              "блока нет",
              f"{FILE_TEXT}\n\n{NOTE_A}\n" in md_a
              and f"_{NOTE_A}_" not in md_a
              and "Вложено" not in md_a
              and f'- "{NAME_A}"' not in md_a
              and "Сообщений: 1 запрос, 1 ответ" in md_a, md_a[:400])
        txt_a = export("sa", "txt")
        # в txt текст промпта — как текст (md_to_text): маркер заголовка
        # «# » снят, как у любого текста с Markdown в txt-экспорте
        TXT_TEXT = FILE_TEXT.replace("# CG-AC-TRIAL", "CG-AC-TRIAL", 1)
        check("bug50 AC (а): txt ru — примечание на следующей строке; "
              "блока вложений нет (2.32b, bug64)",
              f"{TXT_TEXT}\n{NOTE_A}\n" in txt_a
              and "Вложено" not in txt_a,
              txt_a[:400])
        req = payload("sa")["turns"][0]["request"]
        check("bug50 AC (а): json — текст в request, unfolded_from, ключи",
              req["text"] == FILE_TEXT
              and req["unfolded_from"] == NAME_A
              and list(req) == ["text", "at", "at_local", "citations",
                                "unfolded_from"]
              and list(payload("sa")["turns"][0]["attachments"][0])
              == ["name", "path", "media", "size"], str(req))
        html_a = export("sa", "html")
        check("bug50 AC (а): html — примечание обычным абзацем (2.32b,\n"
              "              bug54): у имени с подчёркиваниями (pasted_text_…txt,\n"
              "              как в настоящей записи) подчёркивания прежде выходили\n"
              "              буквами; курсива и буквальных звёздочек нет",
              f"<p>{NOTE_A}</p>" in html_a
              and f"<p>_{NOTE_A}_</p>" not in html_a
              and f"<em>{NOTE_A}</em>" not in html_a
              and f"*{NOTE_A}*" not in html_a, html_a[600:1200])
        for lang in ("2", "3"):
            note = ae.LABELS[lang]["exp_ac_unfolded"].format(name=NAME_A)
            check(f"bug50 AC (а): md {lang} — примечание по ключу",
                  f"\n{note}\n" in export("sa", "md", lang)
                  and f"_{note}_" not in export("sa", "md", lang), "")
            check(f"bug50 AC (а): json {lang} — unfolded_from на месте",
                  payload("sa", lang)["turns"][0]["request"]["unfolded_from"]
                  == NAME_A, "")

        # --- случай (б): файла нет, в базе текста нет ----------------------
        turns_b = ae.build_turns(zc, "sb", [], lang="1")
        check("bug50 AC (б): ход остался (правило bug47), запрос пуст,\n"
              "              запись о неудаче",
              len(turns_b) == 1 and turns_b[0].request == ""
              and records(turns_b[0]) == [(NAME_B, "", False)]
              and len(turns_b[0].attachments) == 1, str(records(turns_b[0])))
        md_b = export("sb", "md")
        check("bug50 AC (б): md ru — [пустой запрос] и примечание о неудаче",
              f"_[пустой запрос]_\n\n{NOTE_B}\n\n**📎 Вложено:**" in md_b
              and f"_{NOTE_B}_" not in md_b
              and f'- "{NAME_B}" — txt,' in md_b, md_b[:400])
        txt_b = export("sb", "txt")
        check("bug50 AC (б): txt ru — примечание сразу за строкой запроса",
              f"[пустой запрос]\n{NOTE_B}\n" in txt_b, txt_b[:400])
        req = payload("sb")["turns"][0]["request"]
        check("bug50 AC (б): json — unfolded_from нет, вложение на месте",
              req["text"] == "" and "unfolded_from" not in req
              and list(payload("sb")["turns"][0]["attachments"][0])
              == ["name", "path", "media", "size"], str(req))
        turns_c = ae.build_turns(zc, "sc", [], lang="1")
        check("bug50 AC (б2): воркспейса нет — та же неудача, вложение\n"
              "              на месте",
              len(turns_c) == 1 and turns_c[0].request == ""
              and records(turns_c[0]) == [(NAME_B, "", False)]
              and len(turns_c[0].attachments) == 1, str(records(turns_c[0])))

        # --- 2.33b (bug66, решение владельца): подробных предупреждений о
        # непрочитанном файле в шапке больше нет; примечание о неудаче
        # развёртывания остаётся
        wb = []
        ae.build_turns(zc, "sb", [], lang="1", warnings=wb)
        check("2.33b AC: кортежей «file» в предупреждениях нет (файла нет)",
              wb == [], str(wb))
        check("2.33b AC: md — строки «⚠ … не прочитан» нет; прежнее\n"
              "              примечание о неудаче на месте",
              "не прочитан" not in md_b and NOTE_B in md_b, "")
        check("2.33b AC: txt и html — строк о непрочитанном файле нет",
              "не прочитан" not in export("sb", "txt")
              and "не прочитан" not in export("sb", "html"), "")
        pj_b = payload("sb")
        check("2.33b AC: json — поля warnings нет",
              pj_b.get("warnings") in (None, []), str(pj_b.get("warnings")))
        wc = []
        ae.build_turns(zc, "sc", [], lang="1", warnings=wc)
        check("2.32b AC: воркспейса нет — предупреждения нет (путь не\n"
              "              собран, чтения не было)",
              wc == [], str(wc))
        wa = []
        ae.build_turns(zc, "sa", [], lang="1", warnings=wa)
        check("2.32b AC: файл прочитан — предупреждений нет",
              wa == [], str(wa))

        # --- 2.32b (bug61): файл на пути длиннее 260 знаков -----------------
        turns_l = ae.build_turns(zc, "sh", [], lang="1")
        check("2.32b AC: вставка на пути длиннее 260 разворачивается\n"
              "              (long_path)",
              len(turns_l) == 1
              and turns_l[0].request == "ПРОМПТ-ИЗ-ДЛИННОГО-ПУТИ"
              and records(turns_l[0]) == [(NAME_L, "file", False)],
              str(records(turns_l[0])))
        check("2.32b AC: md — текст из длинного пути, предупреждений нет, "
              "блока вложений нет (bug64)",
              "ПРОМПТ-ИЗ-ДЛИННОГО-ПУТИ" in export("sh", "md")
              and "не прочитан" not in export("sh", "md")
              and "Вложено" not in export("sh", "md"), "")

        # --- случай (в): промпт с текстом — обычное вложение ---------------
        turns_d = ae.build_turns(zc, "sd", [], lang="1")
        check("bug50 AC (в): запрос прежний, развёртывания нет",
              len(turns_d) == 1
              and turns_d[0].request == "обычный промпт-231б"
              and turns_d[0].unfolded == [], "")
        md_d = export("sd", "md")
        check("bug50 AC (в): md ru — примечаний нет, вложение обычное",
              "развёрнут" not in md_d
              and "обычный промпт-231б" in md_d
              and f'- "{NAME_A}" — txt,' in md_d, md_d[:400])

        # --- случай (г): пустой промпт и не текстовый файл -----------------
        turns_f = ae.build_turns(zc, "sf", [], lang="1")
        check("bug50 AC (г): ход с odt не потерян (правило bug47),\n"
              "              развёртывания нет",
              len(turns_f) == 1 and turns_f[0].request == ""
              and turns_f[0].unfolded == []
              and turns_f[0].attachments[0].name == "препринт-231б.odt", "")
        md_f = export("sf", "md")
        check("bug50 AC (г): md ru — [пустой запрос], «Вложено», шапка",
              "_[пустой запрос]_" in md_f
              and '**📎 Вложено:**\n- "препринт-231б.odt" — odt,' in md_f
              and "Сообщений: 1 запрос" in md_f, md_f[:400])

        # --- два свёрнутых промпта одного хода ------------------------------
        turns_g = ae.build_turns(zc, "sg", [], lang="1")
        check("bug50 AC два: тексты через пустую строку, две записи",
              len(turns_g) == 1
              and turns_g[0].request
              == f"{FILE_TEXT}\n\nВТОРОЙ ПРОМПТ-ИЗ-ФАЙЛА"
              and records(turns_g[0]) == [(NAME_A, "file", False),
                                          (NAME_E, "file", False)],
              str(records(turns_g[0])))
        md_g = export("sg", "md")
        check("bug50 AC два: md ru — по примечанию на каждое вложение "
              "(2.32b, bug54: обычные абзацы, без подчёркиваний)",
              f'\nПромпт развёрнут из вложения: "{NAME_A}"\n' in md_g
              and f'\nПромпт развёрнут из вложения: "{NAME_E}"\n' in md_g
              and '_Промпт развёрнут из вложения' not in md_g, md_g[:400])
        req = payload("sg")["turns"][0]["request"]
        check("bug50 AC два: json — имена через запятую с пробелом",
              req["unfolded_from"] == f"{NAME_A}, {NAME_E}", str(req))
        ad.close(zc)
    finally:
        con.close()
        # 2.32b (bug61): обычный rmtree внутрь длинной структуры не
        # заходит — свой обход с префиксом на каждом уровне
        import filekit as _fk

        def _rmtree_deep_231b(p: Path) -> None:
            try:
                entries = list(os.scandir(_fk.long_path(p)))
            except OSError:
                entries = []
            for e in entries:
                child = p / e.name
                if e.is_dir(follow_symlinks=False):
                    _rmtree_deep_231b(child)
                else:
                    os.remove(_fk.long_path(child))
            os.rmdir(_fk.long_path(p))

        _rmtree_deep_231b(tmp)
        assert not tmp.exists()


def test_txt_wrap_230b() -> None:
    """2.30b (WT30): строка TXT-файла экспорта — не длиннее 120 литер,
    дальше принудительный перенос (решение владельца, окончательное;
    правило в докстринге textfmt.wrap_txt, точка применения одна —
    filekit.write_export).

    Правило на голых строках (textfmt.wrap_txt): границы 119/120/121;
    разрыв по пробелу, ближайшему к 120-му знаку (пробел поглощается,
    склейка кусков через пробел восстанавливает строку); после каждого
    знака «. ; … ! ?» и тире «—» знак остаётся в конце куска, серия
    пробелов за ним уходит целиком; дефис — место разрыва только с
    пробелом сразу за ним (« - » в роли тире), внутри слова, даты и
    ключа — нет; длинное слово без пробелов — ровно 120 и остаток;
    строка 300 знаков — три куска; короткие, пустые и пробельные
    строки не меняются; табуляция — один знак и не место разрыва;
    строка списка «- …» и строка-реплика «— …» не рвутся сразу за
    значком (кусок без буквы или цифры места не даёт). Точка
    применения: подмена wrap_txt счётчиком — для fmt «md», «json»,
    «html» вызовов нет и длинная строка в файле цела, для «txt» вызов
    один и все строки не длиннее 120. Сквозная проверка на учебных
    базах обоих движков: TXT одиночного чата и пака — каждая строка не
    длиннее 120 (шапка с длинным названием, слово без пробелов,
    запрос с датой и ключом), а в MD и JSON того же чата длинная
    строка осталась — те форматы не трогаем."""
    import filekit
    import textfmt

    w = textfmt.wrap_txt

    # --- границы: 120 и короче не меняются, 121 — разрыв ---------------
    check("WT30: граница 119 — как есть",
          w("а" * 119) == "а" * 119, repr(w("а" * 119)))
    check("WT30: граница 120 — как есть",
          w("а" * 120) == "а" * 120, repr(w("а" * 120)))
    check("WT30: граница 121 — ровно 120 и остаток",
          w("а" * 121) == "а" * 120 + "\n" + "а", repr(w("а" * 121)))

    # --- пробел, ближайший к 120-му знаку; склейка восстанавливает -----
    line = "а" * 95 + " " + "б" * 60 + " " + "в" * 60
    check("WT30: разрыв по пробелу, ближайшему к 120-му знаку",
          w(line) == "а" * 95 + "\n" + "б" * 60 + "\n" + "в" * 60
          and " ".join(w(line).split("\n")) == line, repr(w(line)))

    # --- знак «. ; … ! ?» и тире «—» остаётся, пробелы поглощаются -----
    ok_signs = True
    for sign in ".;…!?—":
        piece = "начало" + sign + " " + "а" * 130
        ok_signs = ok_signs and w(piece) == (
            "начало" + sign + "\n" + "а" * 120 + "\n" + "а" * 10)
    check("WT30: знак из «. ; … ! ? —» в конце куска", ok_signs,
          repr(w("начало? " + "а" * 130)))
    check("WT30: серия пробелов за знаком уходит, кусок без хвоста",
          w("конец…" + "   " + "а" * 130)
          == "конец…" + "\n" + "а" * 120 + "\n" + "а" * 10,
          repr(w("конец…" + "   " + "а" * 130)))

    # --- дефис: тире « - » — место разрыва; внутри слова/даты/ключа нет
    check("WT30: дефис-тире « - » остаётся в конце куска",
          w("а" * 110 + " - " + "б" * 20) == "а" * 110 + " -\n" + "б" * 20,
          repr(w("а" * 110 + " - " + "б" * 20)))
    ok_hyph = (w("что-то " + "а" * 130)
               == "что-то\n" + "а" * 120 + "\n" + "а" * 10
               and w("до 2026-12-09 " + "а" * 130)
               == "до 2026-12-09\n" + "а" * 120 + "\n" + "а" * 10
               and w("ключ --force " + "а" * 130)
               == "ключ --force\n" + "а" * 120 + "\n" + "а" * 10)
    check("WT30: дефис внутри слова, даты и ключа — не место разрыва",
          ok_hyph, repr(w("до 2026-12-09 " + "а" * 130)))

    # --- длинное слово и строка без пробелов ----------------------------
    check("WT30: слово 200 знаков — ровно 120 и остаток",
          w("ж" * 200) == "ж" * 120 + "\n" + "ж" * 80,
          repr(w("ж" * 200))[:40])
    check("WT30: строка 300 знаков — три куска",
          w("слог" * 75)
          == "слог" * 30 + "\n" + "слог" * 30 + "\n" + "слог" * 15,
          repr(w("слог" * 75))[:40])

    # --- короткие, пустые и пробельные строки ---------------------------
    text = "короткая\n\n \n" + " " * 200 + "\nещё строка"
    check("WT30: короткие, пустые и пробельные строки не меняются",
          w(text) == text, repr(w(text)))

    # --- табуляция: один знак, не место разрыва -------------------------
    check("WT30: табуляция — один знак (разрыв на 120-м, не на табе)",
          w("а" * 118 + "\t" + "б" * 5)
          == "а" * 118 + "\t" + "б" + "\n" + "б" * 4,
          repr(w("а" * 118 + "\t" + "б" * 5)))
    check("WT30: табуляция не место разрыва — рвёт по пробелу дальше",
          w("а" * 100 + "\t" + "б" * 10 + " " + "в" * 30)
          == "а" * 100 + "\t" + "б" * 10 + "\n" + "в" * 30,
          repr(w("а" * 100 + "\t" + "б" * 10 + " " + "в" * 30)))

    # --- список и реплика: не рвутся сразу за значком -------------------
    lst = "- " + "слово " * 40
    lst_wrapped = w(lst).split("\n")
    check("WT30: строка списка не рвётся после маркера",
          lst_wrapped[0] == "- " + "слово " * 18 + "слово"
          and all(len(q) <= 120 for q in lst_wrapped)
          and " ".join(lst_wrapped) == lst, repr(lst_wrapped[:2]))
    check("WT30: реплика «— …» не оставляет одинокое тире",
          w("— " + "слово " * 30).split("\n")[0].startswith("— слово"),
          repr(w("— " + "слово " * 30)[:60]))

    tmp = Path(tempfile.mkdtemp(prefix="z5_units_wt30_"))
    try:
        # --- точка применения: перенос зовётся только для TXT -----------
        # подмена счётчиком: доказательство «по коду» — у write_export
        # вызов один, под веткой fmt == «txt»; md/json/html не зовут
        calls: list = []
        real_wrap = textfmt.wrap_txt

        def counting(body: str) -> str:
            """Считать вызовы переноса из write_export (см. докстринг)."""
            calls.append(body)
            return real_wrap(body)

        textfmt.wrap_txt = counting
        try:
            probe = "шапка\n" + "д" * 200 + "\nконец"
            for fmt in ("md", "json", "html"):
                calls.clear()
                out = filekit.write_export(tmp / f"probe230b.{fmt}",
                                           probe, fmt, False)
                body = Path(out).read_text(encoding="utf-8-sig")
                check(f"WT30: write_export {fmt} — перенос не зовётся",
                      calls == [] and "д" * 200 in body,
                      str((len(calls), "д" * 200 in body)))
            calls.clear()
            out = filekit.write_export(tmp / "probe230b.txt", probe,
                                       "txt", False)
            body = Path(out).read_text(encoding="utf-8-sig")
            check("WT30: write_export txt — вызов один, строки до 120",
                  len(calls) == 1
                  and all(len(q) <= 120 for q in body.split("\n")),
                  str((len(calls),
                       max(len(q) for q in body.split("\n")))))
        finally:
            textfmt.wrap_txt = real_wrap

        # --- сквозная проверка: учебные базы обоих движков ---------------
        LONG = "ж" * 200  # слово без пробелов: в TXT делится, в MD/JSON нет
        REQ = ("ЗАПРОС: пересчитай до 2026-12-09 ключ --force; "
               + "слово " * 40)
        REQ_A = ("ЗАПРОС-AC: до 2026-12-09 ключ --force; "
                 + "слово " * 40)
        TITLE = "Чат с длинным названием " + "х" * 130
        db = tmp / "zc230b.sqlite"
        con = sqlite3.connect(db)
        con.executescript("""
        create table session (id text primary key, title text,
            directory text, time_created int, time_updated int,
            time_deleted int, time_archived int, task_type text,
            parent_id text, version text, revert text);
        create table message (id text primary key, session_id text,
            sequence int, data text, time_created int);
        create table part (message_id text, sequence int, data text);
        create table session_purge (session_id text primary key,
            state text);
        create table model_usage (id text primary key, session_id text,
            query_source text, input_tokens int, output_tokens int,
            started_at int, provider_total_tokens int,
            computed_total_tokens int, model_id text,
            assistant_message_id text, variant text, agent text,
            duration_ms int);
        """)

        def put(sid: str, msgs: list) -> None:
            """Сессия и её журнал: msgs — (id, seq, data, [(seq, часть)])."""
            con.execute("insert into session values (?,?,?,?,?,null,null,"
                        "'interactive',null,'9.9.9',null)",
                        (sid, TITLE if sid == "sz1" else "короткий чат",
                         "C:/x", 1, 999))
            for mid, seq, data, parts in msgs:
                con.execute("insert into message values (?,?,?,?,?)",
                            (mid, sid, seq, json.dumps(data), seq * 60000))
                for pseq, part in parts:
                    con.execute("insert into part values (?,?,?)",
                                (mid, pseq, json.dumps(part)))

        put("sz1", [
            ("sz1_m1", 1, {"role": "user"},
             [(1, {"type": "text", "text": REQ})]),
            ("sz1_a1", 2, {"role": "assistant"},
             [(1, {"type": "text",
                   "text": "ОТВЕТ-ДЛИННЫЙ — " + LONG + "\nвторой абзац"})]),
        ])
        put("sz2", [
            ("sz2_m1", 1, {"role": "user"},
             [(1, {"type": "text", "text": "вопрос второго чата"})]),
            ("sz2_a1", 2, {"role": "assistant"},
             [(1, {"type": "text", "text": "ответ второго чата"})]),
        ])
        con.commit()

        def max_line(text_body: str) -> int:
            """Длина самой длинной строки текста (разделитель «\n»)."""
            return max(len(q) for q in text_body.split("\n"))

        adz = adapter_for("zcode")
        zc = adz.open(db)
        res = adz.export_chat(zc, "sz1", tmp / "zc_one",
                              ExportOptions(fmt="txt", lang="1"))
        txt = Path(res["path"]).read_text(encoding="utf-8-sig")
        check("WT30: ZCode одиночный txt — каждая строка до 120",
              max_line(txt) <= 120
              and "ж" * 120 + "\n" + "ж" * 80 in txt,
              str(max_line(txt)))
        check("WT30: ZCode txt — шапка и запрос с датой переносятся",
              'Чат: "Чат с длинным названием' in txt
              and "х" * 120 + "\n" + "х" * 10 in txt
              and "ЗАПРОС: пересчитай до 2026-12-09 ключ --force;" in txt,
              txt[:400])
        res = adz.export_single_file(zc, tmp / "zc_pack",
                                     ExportOptions(fmt="txt", lang="1"))
        pack = Path(res["path"]).read_text(encoding="utf-8-sig")
        check("WT30: ZCode пак txt — каждая строка до 120",
              max_line(pack) <= 120 and "Новый диалог" in pack,
              str(max_line(pack)))
        res = adz.export_chat(zc, "sz1", tmp / "zc_md",
                              ExportOptions(fmt="md", lang="1"))
        md = Path(res["path"]).read_text(encoding="utf-8-sig")
        check("WT30: ZCode md того же чата — длинная строка осталась",
              max_line(md) > 120 and LONG in md, str(max_line(md)))
        res = adz.export_chat(zc, "sz1", tmp / "zc_json",
                              ExportOptions(fmt="json", lang="1"))
        js = Path(res["path"]).read_text(encoding="utf-8-sig")
        check("WT30: ZCode json того же чата — длинный текст цел",
              LONG in js, "")
        adz.close(zc)
        con.close()

        dba = tmp / "ac230b.sqlite"
        cona_db = sqlite3.connect(dba)
        cona_db.executescript("""
            create table work_sessions (session_id text primary key,
                title text, created_at text, updated_at text,
                deleted_at text, workspace_id text, archived_at text);
            create table work_workspaces (workspace_id text primary key,
                display_name text, is_default int);
            create table neutral_session_entries (session_id text,
                session_seq int, entry_type text, payload text,
                committed_at text);
            create table governed_tool_artifacts (artifact_id text
                primary key, session_id text, tool_call_id text,
                tool_id text, display_name text, source_path text,
                media_type text, byte_length int, created_at text,
                artifact_presentation text);
            create table work_runs (session_id text, status text,
                created_at text, usage_json text);
        """)
        TITLE_A = "Диалог AutoClaw с длинным названием " + "у" * 120
        cona_db.execute("insert into work_sessions values "
                        "('sa1', ?, '2026-01-01T10:00:00Z', "
                        "'2026-01-01T10:01:00Z', NULL, NULL, NULL)",
                        (TITLE_A,))
        cona_db.execute("insert into work_sessions values "
                        "('sa2', 'второй диалог', '2026-01-02T10:00:00Z', "
                        "'2026-01-02T10:01:00Z', NULL, NULL, NULL)")
        cona_db.executemany("insert into neutral_session_entries values "
                            "(?,?,?,?,?)", [
            ("sa1", 1, "request", json.dumps(
                {"data": {"effectivePrompt": REQ_A}}),
             "2026-01-01T10:00:00Z"),
            ("sa1", 2, "answer", json.dumps(
                {"data": {"text": "ОТВЕТ-AC — " + LONG + "\nабзац",
                          "model": {"model": "zai_auto"}}}),
             "2026-01-01T10:00:01Z"),
            ("sa2", 1, "request", json.dumps(
                {"data": {"effectivePrompt": "второй вопрос"}}),
             "2026-01-02T10:00:00Z"),
            ("sa2", 2, "answer", json.dumps(
                {"data": {"text": "второй ответ"}}),
             "2026-01-02T10:00:01Z"),
        ])
        cona_db.commit()
        cona_db.close()
        ada = adapter_for("autoclaw")
        cona = ada.open(dba)
        res = ada.export_chat(cona, "sa1", tmp / "ac_one",
                              ExportOptions(fmt="txt", lang="1"))
        txt = Path(res["path"]).read_text(encoding="utf-8-sig")
        check("WT30: AutoClaw одиночный txt — каждая строка до 120",
              max_line(txt) <= 120
              and "ж" * 120 + "\n" + "ж" * 80 in txt,
              str(max_line(txt)))
        check("WT30: AutoClaw txt — шапка переносится, ключ цел",
              'Чат: "Диалог AutoClaw с длинным названием' in txt
              and "\n" + "у" * 120 + "\n" in txt
              and "--force;" in txt, txt[:400])
        res = ada.export_single_file(cona, tmp / "ac_pack",
                                     ExportOptions(fmt="txt", lang="1"))
        pack = Path(res["path"]).read_text(encoding="utf-8-sig")
        check("WT30: AutoClaw пак txt — каждая строка до 120",
              max_line(pack) <= 120 and "Новый диалог" in pack,
              str(max_line(pack)))
        res = ada.export_chat(cona, "sa1", tmp / "ac_md",
                              ExportOptions(fmt="md", lang="1"))
        md = Path(res["path"]).read_text(encoding="utf-8-sig")
        check("WT30: AutoClaw md того же чата — длинная строка осталась",
              max_line(md) > 120 and LONG in md, str(max_line(md)))
        res = ada.export_chat(cona, "sa1", tmp / "ac_json",
                              ExportOptions(fmt="json", lang="1"))
        js = Path(res["path"]).read_text(encoding="utf-8-sig")
        check("WT30: AutoClaw json того же чата — длинный текст цел",
              LONG in js, "")
        ada.close(cona)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_copy_chat_files_wt24(tmp_base: Path) -> None:
    """2.31b (WT24): механика копирования файлов чата — filekit
    (copy_chat_files, copy_totals, COPY_LIMIT, CopyNote) и страница-
    просмотрщик html_export.viewer_page.

    Правила владельца: файла нет — «missing»; больше 10 МБ — «large»
    (в итог не входит); граница — ровно COPY_LIMIT копируется, байт
    больше — нет; имя занято (в прогоне и на диске) — по содержимому
    (2.32b, bug63): то же содержимое — одна копия, другое — суффикс
    « (2)», « (3)» (суффикса « (1)» больше не бывает); повтор ключа —
    одна копия; пустая папка не создаётся
    (все вложения без файла); текстовый файл (media text/*) получает
    страницу-просмотрщик рядом с копией («<имя>.viewer.html», текст
    внутри, без сценариев), нетекстовый — нет; путь копии в решении —
    относительный, с косыми чертами, с приставкой rel_prefix и
    подпапкой subfolder (пак)."""
    print("WT24: копирование файлов чата — filekit/viewer_page")
    import filekit
    import html_export

    base = tmp_base / "wt24"
    base.mkdir()
    ok = base / "отчёт.txt"
    ok.write_text("тело отчёта", encoding="utf-8")
    ok2 = base / "другой.txt"
    ok2.write_text("другое тело", encoding="utf-8")
    pic = base / "pic.png"
    pic.write_bytes(b"\x89PNG\x72\x6E\x1A\x6E")
    big = base / "big.bin"
    with open(big, "wb") as fh:
        fh.write(b"\x00")
        fh.truncate(filekit.COPY_LIMIT + 1)
    exact = base / "exact.bin"
    with open(exact, "wb") as fh:
        fh.write(b"\x00")
        fh.truncate(filekit.COPY_LIMIT)

    def items() -> list:
        return [
            ("путь-ок", "отчёт.txt", "text/plain", ok),
            ("путь-нет", "нет.txt", "text/plain", None),
            ("путь-big", "big.bin", "application/octet-stream", big),
            ("путь-exact", "exact.bin", "application/octet-stream", exact),
            ("путь-дубль", "отчёт.txt", "text/plain", ok2),
            ("путь-картинка", "pic.png", "image/png", pic),
            # тот же файл приложен дважды — тот же ключ (путь): одна копия
            ("путь-ок", "отчёт.txt", "text/plain", ok),
        ]

    folder = base / "Чат.files"
    copies = filekit.copy_chat_files(items(), folder, "",
                                     subfolder="")
    check("WT24 filekit: решения по видам — ок, missing, large; граница "
          "10МБ: ровно COPY_LIMIT копируется, байт больше — нет",
          [copies[k].status for k in
           ("путь-ок", "путь-нет", "путь-big", "путь-exact")]
          == ["ok", "missing", "large", "ok"],
          str({k: c.status for k, c in copies.items()}))
    check("WT24 filekit: другое содержимое под занятым именем — « (2)» "
          "(суффикса « (1)» больше нет); лишних копий нет",
          (folder / "отчёт.txt").read_text(encoding="utf-8")
          == "тело отчёта"
          and (folder / "отчёт (2).txt").read_text(encoding="utf-8")
          == "другое тело"
          and len(list(folder.iterdir())) == 4
          and copies["путь-ок"].rel == f"{folder.name}/отчёт.txt",
          str(sorted(p.name for p in folder.iterdir())))
    check("WT24 filekit: путь копии — относительный, косые черты; "
          "картинка скопирована байт-в-байт",
          copies["путь-ок"].rel == f"{folder.name}/отчёт.txt"
          and (folder / "pic.png").read_bytes() == b"\x89PNG\x72\x6E\x1A\x6E",
          str((copies["путь-ок"].rel, copies["путь-картинка"].rel)))
    check("WT24 filekit: copy_totals — скопировано 4, недоступно 1, "
          "крупный в итог не входит",
          filekit.copy_totals(copies) == (4, 1),
          str(filekit.copy_totals(copies)))

    # то же содержимое под занятым именем (папка от прошлого прогона) —
    # одна копия, новая не пишется (2.32b, bug63)
    copies2 = filekit.copy_chat_files(
        [("путь-ок", "отчёт.txt", "text/plain", ok)], folder, "")
    check("WT24 filekit: то же содержимое под занятым именем — одна "
          "копия (новая не пишется), решение ссылается на существующую",
          copies2["путь-ок"].rel == f"{folder.name}/отчёт.txt"
          and len(list(folder.iterdir())) == 4,
          str(sorted(p.name for p in folder.iterdir())))

    # пустая папка не создаётся: все вложения без файла
    empty_folder = base / "Пусто.files"
    filekit.copy_chat_files([("путь-x", "x.txt", "text/plain", None)],
                            empty_folder, "")
    check("WT24 filekit: пустая папка не создаётся (решение владельца)",
          not empty_folder.exists(), str(empty_folder))

    # просмотрщик: только для text/*; в паковом раскладе — prefix/sub
    pack_folder = base / "Пак.files"
    copies3 = filekit.copy_chat_files(
        [("путь-ок", "отчёт.txt", "text/plain", ok),
         ("путь-картинка", "pic.png", "image/png", pic)],
        pack_folder, "..", viewer_builder=html_export.viewer_page,
        subfolder="ZC-… чат")
    viewer_rel = copies3["путь-ок"].viewer
    pic_rel = copies3["путь-картинка"].viewer
    page = (pack_folder / "ZC-… чат" / "отчёт.txt.viewer.html")
    check("WT24 filekit: страница-просмотрщик — рядом с копией, только "
          "у текстового файла; путь с приставкой «..» и подпапкой чата",
          viewer_rel == f"../{pack_folder.name}/ZC-… чат/"
                        "отчёт.txt.viewer.html"
          and page.is_file() and pic_rel == "",
          str((viewer_rel, pic_rel)))
    page_text = page.read_text(encoding="utf-8")
    check("WT24 filekit: страница-просмотрщик — текст внутри, чужая "
          "разметка экранируется, сценариев нет",
          "тело отчёта" in page_text
          and "<pre>" in page_text and "<script" not in page_text
          and html_export.viewer_page("x", "<b>&</b>").index("&lt;b&gt;")
          > 0,
          page_text[:150])


def test_copy_alias_231b(tmp_base: Path) -> None:
    """2.31b (WT24, решение владельца 11.12.2026): у вложения без своего
    имени (вставленная картинка ZCode — отображаемое имя заглушка: путь
    или адрес артефакта) копия названа из названия чата, и её имя
    печатается в строке вложения в скобках после отображаемого имени —
    md (внутри ссылки; html собирается из md) и txt; у вложения со своим
    именем скобок нет; json без изменений (имя копии — в copy_path);
    флажок выключен (copies None) — строка как прежде; копии нет —
    скобок нет, одна пометка; занятое имя — alias с суффиксом « (1)»."""
    print("2.31b: имя копии в скобках у вложения без имени (WT24)")
    import functools
    from urllib.parse import quote as _quote
    import zcode_export as ze

    base = tmp_base / "copy_alias"
    base.mkdir()
    pic = base / "pic.png"
    pic.write_bytes(b"\x89PNG\x72\x6E\x1A\x1E")
    named = base / "отчёт.txt"
    named.write_text("тело", encoding="utf-8")
    folder = base / "Мой чат.files"
    stub = "zcode-artifact://sess/x1"

    class _Turn:
        unfolded = None
        created = ()

        def __init__(self, attachments: list) -> None:
            self.attachments = attachments

    att_pic = {"name": str(pic), "path": str(pic), "media": "image/png",
               "size": 9}
    att_named = {"name": "отчёт.txt", "path": str(named),
                 "media": "text/plain", "size": 4}
    att_gone = {"name": stub, "path": stub, "media": "image/jpeg", "size": 5}
    turn = _Turn([att_pic, att_named, att_gone])

    real_blob = ze._artifact_blob
    ze._artifact_blob = lambda url: None      # артефакта нет — не в доме
    try:
        copies = ze.copy_attachments({"title": "Мой чат"}, [turn], folder)
    finally:
        ze._artifact_blob = real_blob

    check("2.31b WT24: своё имя у вложения — имя есть и не равно пути "
          "(заглушка — путь или адрес, пустое имя)",
          not ze._has_own_name(att_pic) and ze._has_own_name(att_named)
          and not ze._has_own_name(att_gone)
          and not ze._has_own_name({"name": "", "path": str(pic)}),
          "")
    check("2.31b WT24: решение копии — у вложения без имени alias = имя "
          "файла копии (из названия чата); у вложения со своим именем и "
          "без копии alias пуст",
          copies[str(pic)].status == "ok"
          and copies[str(pic)].alias == "Мой чат.png"
          and copies[str(named)].alias == ""
          and copies[stub].status == "missing" and copies[stub].alias == "",
          str({k: (c.status, c.rel, c.alias) for k, c in copies.items()}))

    t_ = functools.partial(ze.t, lang="1")
    md = "".join(ze._md_attach_block(turn, t_, lang="1", copies=copies))
    txt = "".join(ze._txt_attach_block(turn, t_, lang="1", copies=copies))
    href = _quote(copies[str(pic)].rel, safe="/")
    check("2.31b WT24: md — у вложения без имени в ссылке «заглушка "
          "(имя копии)»; у вложения со своим именем скобок нет",
          f'[{pic} (Мой чат.png)]({href})' in md
          and f'[{named.name}](' in md
          and f'[{named.name} (' not in md,
          md)
    check('2.31b WT24: txt — «  - "заглушка (имя копии)" (размер) — '
          '"путь"»; у вложения со своим именем как прежде',
          f'  - "{pic} (Мой чат.png)" (' in txt
          and f'  - "{named.name}" (' in txt
          and f'— "{folder.name}/Мой чат.png"' in txt,
          txt)
    check("2.31b WT24: копии нет — скобок нет, одна пометка «файл "
          "недоступен»",
          f'[{stub}](' not in md
          and f'"{stub}"' in txt
          and f'"{stub} (' not in txt
          and md.count("файл недоступен") == 1
          and txt.count("файл недоступен") == 1,
          md + txt)
    payload = ze._payload_attachment(att_pic, copies)
    check("2.31b WT24: json не изменился — имя копии только в copy_path "
          "(последним ключом), поля alias нет",
          list(payload) == ["name", "path", "media", "size", "copy_path"]
          and payload["copy_path"] == f"{folder.name}/Мой чат.png",
          str(payload))

    md_off = "".join(ze._md_attach_block(turn, t_, lang="1"))
    txt_off = "".join(ze._txt_attach_block(turn, t_, lang="1"))
    check("2.31b WT24: флажок выключен — строки вложений как прежде, "
          "скобок и пометок нет",
          f'"{pic}"' in txt_off and f'"{pic} (' not in txt_off
          and f'- "{pic}"' in md_off and "недоступен" not in md_off,
          md_off + txt_off)

    # имя занято тем же содержимым (копия от прошлого прогона на диске) —
    # одна копия, alias без суффикса (2.32b, bug63: имя по содержимому)
    copies2 = ze.copy_attachments({"title": "Мой чат"}, [turn], folder)
    txt2 = "".join(ze._txt_attach_block(turn, t_, lang="1", copies=copies2))
    check("2.31b WT24: то же содержимое под занятым именем — одна копия, "
          "в скобках имя без суффикса",
          copies2[str(pic)].alias == "Мой чат.png"
          and f'"{pic} (Мой чат.png)"' in txt2
          and len(list(folder.iterdir())) == 2,
          str((copies2[str(pic)].alias, txt2)))


def test_copy_chat_files_232b(tmp_base: Path) -> None:
    """2.32b (bug61, bug63, Р6.1.18.): копирование файлов чата —
    длинные пути (источник длиннее 260 знаков копируется; папка копий
    с длинным путём создаётся), имя копии по содержимому (то же — одна
    копия; другое — « (2)», затем « (3)»; то же для источника-байтов и
    для файла, созданного до вызова), предупреждения (warnings —
    кортеж для отсутствующего источника), серия (второй вызов с тем же
    series_key — пересчитанная таблица с earlier; в новой папке ничего
    не появилось; rel ведёт в первую папку, в том числе с rel_prefix
    «..»; страница-просмотрщик при пересчёте дописывается, без
    viewer_builder — ссылка на сам файл)."""
    print("2.32b: копирование файлов чата — длинные пути, содержимое, "
          "серия")
    import filekit
    import html_export

    base = tmp_base / "wt232b"
    base.mkdir()

    # длинные пути: источник глубже 260 знаков и папка копий длиннее 247
    deep = base
    k = 0
    while len(str(deep / "долгий.docx")) <= 265:
        deep = deep / (f"каталог_{k:02d}_" + "ё" * 8)
        k += 1
    deep_file = deep / "долгий.docx"
    os.makedirs(filekit.long_path(deep), exist_ok=True)
    with open(filekit.long_path(deep_file), "wb") as fh:
        fh.write(b"PDF long")
    long_copies = base / ("длинная-" + "ж" * (260 - len(str(base)))
                          + ".files")
    warns = []
    copies = filekit.copy_chat_files(
        [("долгий", "долгий.docx", "application/msword", deep_file)],
        long_copies, "", warnings=warns)
    check("2.32b: источник с путём длиннее 260 скопирован (обычные "
          "вызовы его не видят), папка копий с длинным путём создана, "
          "предупреждений нет",
          not deep_file.exists()
          and Path(filekit.long_path(long_copies)).is_dir()
          and copies["долгий"].status == "ok"
          and copies["долгий"].src.endswith("долгий.docx")
          and not warns,
          str((copies["долгий"].status, warns)))

    # имя по содержимому: то же — одна копия; другое — « (2)», « (3)»
    same = base / "same.txt"
    same.write_text("одно тело", encoding="utf-8")
    other = base / "other.txt"
    other.write_text("другое тело", encoding="utf-8")
    third = base / "third.txt"
    third.write_text("третье тело", encoding="utf-8")
    cfolder = base / "Чат.files"
    r1 = filekit.copy_chat_files([("a", "отчёт.txt", "text/plain", same)],
                                 cfolder, "")
    r2 = filekit.copy_chat_files([("b", "отчёт.txt", "text/plain", other)],
                                 cfolder, "")
    r3 = filekit.copy_chat_files([("c", "отчёт.txt", "text/plain", same)],
                                 cfolder, "")
    r4 = filekit.copy_chat_files([("d", "отчёт.txt", "text/plain", third)],
                                 cfolder, "")
    check("2.32b: имя по содержимому — то же под занятым именем одна "
          "копия, другое — « (2)», ещё другое — « (3)»; суффикса « (1)» "
          "нет",
          r1["a"].rel.endswith("/отчёт.txt")
          and r2["b"].rel.endswith("/отчёт (2).txt")
          and r3["c"].rel.endswith("/отчёт.txt")
          and r3["c"].src == r1["a"].src
          and r4["d"].rel.endswith("/отчёт (3).txt")
          and (cfolder / "отчёт.txt").read_text(encoding="utf-8")
          == "одно тело",
          str([r1["a"].rel, r2["b"].rel, r3["c"].rel, r4["d"].rel]))

    # то же для источника-байтов и для файла, созданного до вызова
    bfolder = base / "Байты.files"
    pre_folder = base / "Раньше.files"
    pre_folder.mkdir()
    (pre_folder / "старый.txt").write_text("прошлое тело",
                                           encoding="utf-8")
    b1 = filekit.copy_chat_files(
        [("e", "blob.txt", "text/plain", b"bytes-one"),
         ("f", "blob.txt", "text/plain", b"bytes-one"),
         ("g", "blob.txt", "text/plain", b"bytes-two")], bfolder, "")
    b2 = filekit.copy_chat_files(
        [("h", "старый.txt", "text/plain",
          pre_folder / "старый.txt")], pre_folder, "")
    b3 = filekit.copy_chat_files(
        [("i", "старый.txt", "text/plain", third)], pre_folder, "")
    check("2.32b: источник-байты — равные байты одна копия, другие — "
          "« (2)»; файл, созданный до вызова: то же содержимое — одна "
          "копия, другое — « (2)»",
          b1["e"].rel.endswith("/blob.txt")
          and b1["f"].rel.endswith("/blob.txt")
          and b1["e"].src == b1["f"].src
          and b1["g"].rel.endswith("/blob (2).txt")
          and b2["h"].rel.endswith("/старый.txt")
          and b3["i"].rel.endswith("/старый (2).txt"),
          str([b1["e"].rel, b1["f"].rel, b1["g"].rel, b2["h"].rel,
               b3["i"].rel]))

    # 2.33b (bug66, решение владельца): предупреждений о непрочитанном
    # файле больше нет — недоступный источник даёт «missing» и всё
    ghost = base / "нет-такого.txt"
    gw = []
    filekit.copy_chat_files([("x", "нет.txt", "text/plain", ghost)],
                            base / "Предупреждения.files", "",
                            warnings=gw)
    check("2.33b: отсутствующий источник — «missing», кортежей «file» в "
          "warnings нет (строки «⚠ …» из шапки убраны)",
          gw == [], str(gw))

    # серия: копии делает первый формат, остальные ссылаются в первую папку
    sbase = base / "серия"
    sbase.mkdir()
    src1 = sbase / "ф.txt"
    src1.write_text("тело-серия", encoding="utf-8")
    folder1 = sbase / "Первый.files"
    folder2 = sbase / "подпак" / "Второй.files"
    filekit.copy_series = {}
    try:
        # серия A: первый формат md (без страниц), второй html
        ra1 = filekit.copy_chat_files([("s", "ф.txt", "text/plain", src1)],
                                      folder1, "", series_key="zc:1")
        ra2 = filekit.copy_chat_files([("s", "ф.txt", "text/plain", src1)],
                                      folder2, "..",
                                      viewer_builder=html_export.viewer_page,
                                      series_key="zc:1")
        check("2.32b: серия — у пересчитанной таблицы earlier, папка "
              "второго формата не создана, rel с приставкой «..» ведёт "
              "в первую папку",
              not ra1.earlier and ra2.earlier
              and not folder2.exists()
              and ra2["s"].rel == f"../../{folder1.name}/ф.txt"
              and ra2.folder == folder1
              and ra2["s"].src == ra1["s"].src,
              str((ra1["s"].rel, ra2["s"].rel, ra2.earlier)))
        check("2.32b: серия — страница-просмотрщик дописана рядом с копией "
              "первого формата, viewer второго ведёт на неё",
              Path(filekit.long_path(
                  folder1 / "ф.txt.viewer.html")).is_file()
              and ra2["s"].viewer == f"../../{folder1.name}/ф.txt.viewer.html",
              str(ra2["s"].viewer))
        # серия B: первый формат html (страницы есть), второй без viewer —
        # ссылка на сам файл
        rb1 = filekit.copy_chat_files(
            [("s", "ф.txt", "text/plain", src1),
             ("gone", "нет.txt", "text/plain", None)],
            folder1, "",
            viewer_builder=html_export.viewer_page,
            series_key="zc:2")
        rb2 = filekit.copy_chat_files([("s", "ф.txt", "text/plain", src1)],
                                      folder2, "..", series_key="zc:2")
        check("2.32b: серия — без viewer_builder в решении ссылка на сам "
              "файл; «missing» переходит как есть, предупреждений нет",
              rb2.earlier
              and rb2["s"].viewer == f"../../{folder1.name}/ф.txt"
              and rb2["gone"].status == "missing"
              and rb2["gone"].rel == ""
              and rb2["gone"].src == "",
              str((rb2["s"].viewer, rb2["gone"].status)))
    finally:
        filekit.copy_series = None

    # уборка: shutil.rmtree внутрь длинной структуры не заходит (bug61) —
    # свой обход с префиксом длинного пути на каждом уровне
    def _rmtree_deep(p: Path) -> None:
        try:
            entries = list(os.scandir(filekit.long_path(p)))
        except OSError:
            entries = []
        for e in entries:
            child = p / e.name
            if e.is_dir(follow_symlinks=False):
                _rmtree_deep(child)      # рекурсия удаляет и саму папку
            else:
                os.remove(filekit.long_path(child))
        os.rmdir(filekit.long_path(p))

    _rmtree_deep(base)
    check("2.32b: уборка — длинная структура удалена своим обходом "
          "(обычный rmtree внутрь не заходит)",
          not base.exists(), str(base))


def test_copy_created_232b(tmp_base: Path) -> None:
    """2.32b (bug62, решение владельца «а»): доставленные созданные
    файлы AutoClaw («Готово к скачиванию») копируются как вложения —
    источник source_path, относительный корню воркспейса; «Прочие»
    не копируются. Строки «Готово» md (имя — ссылка на копию) и txt
    (путь копии текстом) и элементы files json (copy_path последним
    ключом) — теми же правилами, что у вложений; у файла без источника
    — пометка «файл недоступен»; строка шапки «Файлы чата:» печатается
    и когда вложений в чате не было вовсе."""
    print("2.32b bug62: созданные файлы AutoClaw копируются («Готово»)")
    from urllib.parse import quote
    import autoclaw_export as ae

    tmp = tmp_base / "copy_created"
    tmp.mkdir()
    ws = tmp / "workspace"
    ws.mkdir()
    ok = ws / "отчёт-232б.md"
    ok.write_text("тело отчёта", encoding="utf-8")
    sub = ws / "out"
    sub.mkdir()
    (sub / "файл-232б.bin").write_bytes(b"\x00BIN-232B")
    other = ws / "прочий-232б.txt"
    other.write_text("прочее", encoding="utf-8")
    db = tmp / "created.sqlite"
    con = sqlite3.connect(db)
    con.executescript("""
        create table work_sessions (session_id text primary key,
            title text, created_at text, updated_at text,
            deleted_at text, workspace_id text, archived_at text);
        create table work_workspaces (workspace_id text primary key,
            display_name text, root_path text, is_default int);
        create table neutral_session_entries (session_id text,
            session_seq int, entry_type text, payload text,
            committed_at text);
        create table governed_tool_artifacts (artifact_id text
            primary key, session_id text, tool_call_id text,
            tool_id text, display_name text, source_path text,
            media_type text, byte_length int, created_at text,
            artifact_presentation text);
        create table work_runs (session_id text, status text,
            created_at text, usage_json text);
    """)
    con.execute("insert into work_workspaces values (?,?,?,1)",
                ("ws-1", "воркспейс", str(ws)))
    con.execute("insert into work_sessions values "
                "('sa', 'свиток созданные', "
                "'2026-12-11T22:00:00.000Z', "
                "'2026-12-11T22:01:00.000Z', NULL, 'ws-1', NULL)")
    con.executemany("insert into neutral_session_entries values "
                    "(?,?,?,?,?)", [
        ("sa", 1, "request", json.dumps(
            {"data": {"effectivePrompt": "привет-232б",
                      "text": "привет-232б",
                      "model": {"model": "zai_glm-5.3-flash"}}}),
         "2026-12-11T22:00:00.000Z"),
        ("sa", 2, "answer", json.dumps(
            {"data": {"finishReason": "stop", "text": "ОТВЕТ-232Б",
                      "model": {"model": "zai_glm-5.3-flash"}}}),
         "2026-12-11T22:00:40.000Z"),
    ])

    def card(aid: str, name: str, path: str, deliver: bool,
             media: str = "text/markdown") -> None:
        con.execute("insert into governed_tool_artifacts values "
                    "(?,?,?,?,?,?,?,?,?,?)",
                    (aid, "sa", "call-1",
                     "filesystem.deliver" if deliver else "filesystem.write",
                     name, path, media, 12,
                     "2026-12-11T22:00:30.000Z", "card"))

    card("a-ok", "отчёт-232б.md", "отчёт-232б.md", True)
    card("a-bin", "файл-232б.bin", "out/файл-232б.bin", True,
         media="application/octet-stream")
    card("a-gone", "нет-232б.md", "нет-такого-232б.md", True)
    card("a-other", "прочий-232б.txt", "прочий-232б.txt", False)
    con.commit()

    ad = adapter_for("autoclaw")
    zc = ad.open(db)
    artifacts = ae.load_artifacts(zc, "sa", lang="1")
    turns = ae.build_turns(zc, "sa", artifacts, lang="1")
    folder = tmp / "Чат.files"
    copies = ae.copy_attachments(
        {"session_id": "sa", "title": "свиток созданные"}, turns,
        str(ws), folder)
    check("2.32b bug62: доставленные копируются (2), без файла — "
          "missing, «Прочие» ключа не имеет",
          copies["отчёт-232б.md"].status == "ok"
          and copies["out/файл-232б.bin"].status == "ok"
          and copies["нет-такого-232б.md"].status == "missing"
          and "прочий-232б.txt" not in copies
          and sorted(p.name for p in folder.iterdir())
          == ["отчёт-232б.md", "файл-232б.bin"],
          str({k: c.status for k, c in copies.items()}))

    def export(fmt: str, all_files: bool = False) -> tuple:
        res = ad.export_chat(
            zc, "sa", tmp / "out232b",
            ExportOptions(fmt=fmt, lang="1", all_files=all_files,
                          copy_files=True))
        p = Path(res["path"])
        return (p.read_text(encoding="utf-8-sig"),
                p.stem + ".files")     # фактическая папка копий

    md, rel_folder = export("md")
    check("2.32b bug62: md — «Готово»: имя доставленного в ссылке на "
          "копию (путь процентно закодирован), у без-файла пометка; "
          "шапка «Файлы чата» есть и без вложений",
          f'- "[отчёт-232б.md]('
          f'{quote(f"{rel_folder}/отчёт-232б.md", safe="/")})"' in md
          and '"нет-232б.md" — md, 12 Б, файл недоступен' in md
          and "Файлы чата: скопировано 2, недоступно 1" in md,
          [l for l in md.splitlines()
           if "232б" in l or "Файлы чата" in l][:6])
    txt, rel_folder = export("txt")
    check("2.32b bug62: txt — «Готово»: путь копии в кавычках (2.33b, "
          "bug68), пометка у без-файла; «Прочие» без пути",
          f'"отчёт-232б.md" (md, 12 Б) — "{rel_folder}/отчёт-232б.md"'
          in txt
          and '"нет-232б.md" (md, 12 Б, файл недоступен)' in txt
          and f"{rel_folder}/файл-232б.bin" in txt
          and txt.count("файл недоступен") == 1,
          txt[txt.find("Готово к скачиванию"):][:600])
    payload, rel_folder = export("json")
    files = json.loads(payload)["turns"][0]["files"]
    check("2.32b bug62: json — files: copy_path последним ключом у "
          "доставленных с копией, у без-файла поля нет",
          [f["name"] for f in files]
          == ["отчёт-232б.md", "файл-232б.bin", "нет-232б.md"]
          and list(files[0]) == ["name", "path", "kind", "size",
                                 "delivered", "at", "copy_path"]
          and files[0]["copy_path"] == f"{rel_folder}/отчёт-232б.md"
          and "copy_path" not in files[2],
          str(files))
    payload_all, rel_folder = export("json", all_files=True)
    files_all = json.loads(payload_all)["turns"][0]["files"]
    check("2.32b bug62: json — «Прочие» при all_files без copy_path",
          [f["name"] for f in files_all]
          == ["отчёт-232б.md", "файл-232б.bin", "нет-232б.md",
              "прочий-232б.txt"]
          and "copy_path" not in files_all[3],
          str(files_all))
    # --- 2.34b (замечания 3–6): строка «Файлы» и числа в json ---
    check("2.34b AC md: строка «Файлы» — запятые вместо « · », нулей "
          "«—» нет (вложений нет, есть созданные)",
          "Файлы: вложено 0, готово к скачиванию"
          in md and " · " not in md,
          [l for l in md.splitlines() if l.startswith("Файлы: ")])
    ses = json.loads(payload)["session"]
    check("2.34b AC json: files_chat_copied/files_chat_unavailable — "
          "те же числа, что в строке «Файлы чата», последними ключами",
          ses["files_chat_copied"] == 2
          and ses["files_chat_unavailable"] == 1
          and list(ses)[-2:] == ["files_chat_copied",
                                 "files_chat_unavailable"],
          f"{list(ses)[-3:]} / {ses['files_chat_copied']}"
          f"/{ses['files_chat_unavailable']}")
    res_off = ad.export_chat(zc, "sa", tmp / "out232b_off",
                             ExportOptions(fmt="json", lang="1",
                                           copy_files=False))
    ses_off = json.loads(Path(res_off["path"]).read_text(
        encoding="utf-8-sig"))["session"]
    check("2.34b AC json: без копирования ключей копирования нет "
          "(экспорт прежних данных не меняется)",
          "files_chat_copied" not in ses_off
          and "files_chat_unavailable" not in ses_off,
          str(list(ses_off)))
    ad.close(zc)
    con.close()    # иначе sqlite-файл держится — rmtree не уберёт папку


def test_copy_from_preview_232b(tmp_base: Path) -> None:
    """2.32b (Р6.1.20., решение владельца «д»): файла на диске нет,
    превью в базе непустое и не обрезано — копия вложения создаётся из
    текста превью (UTF-8), с предупреждением «⚠ Файл вложения не
    прочитан» в шапке; обрезанное или пустое превью — как прежде
    («файл недоступен»; предупреждение даёт copy_chat_files). Файл,
    который существует на диске, копируется с диска как прежде (без
    предупреждения). Развёрнутая из базы вставка не копируется (bug64,
    покрыто WT31)."""
    print("2.32b: копия вложения из превью базы (ZCode)")
    import zcode_export as ze

    tmp = tmp_base / "copy_preview"
    tmp.mkdir()
    db = tmp / "preview.sqlite"
    con = sqlite3.connect(db)
    con.executescript("""
        create table session (id text primary key, title text,
            directory text, time_created int, time_updated int,
            time_deleted int, time_archived int, task_type text,
            parent_id text, version text, revert text);
        create table message (id text primary key, session_id text,
            sequence int, data text, time_created int);
        create table part (message_id text, sequence int, data text);
        create table session_purge (session_id text primary key,
            state text);
    """)
    con.execute("insert into session values ('sp', 'свиток превью', "
                "'C:/x', 1, 999, null, null, 'interactive', null, "
                "'9.9.9', null)")
    gone = tmp / "gone"

    def file_part(name: str, url: str, preview: str | None = None,
                  truncated: bool = False) -> dict:
        meta: dict = {"sizeBytes": 12, "storageKind": "file"}
        if preview is not None:
            meta["preview"] = {"text": preview, "truncated": truncated,
                               "originalBytes": 300, "totalLines": 9,
                               "startLine": 0}
        return {"type": "file", "mime": "text/plain", "filename": name,
                "url": url, "metadata": meta}

    con.execute("insert into message values ('sp_m1', 'sp', 1, ?, 1)",
                (json.dumps({"role": "user"}),))
    parts = [
        ("sp_m1", 1, json.dumps({"type": "text", "text": "вопрос-232б"})),
        # (1) файла нет — превью полное: копия из базы
        ("sp_m1", 2, json.dumps(file_part("полное-232б.txt",
                                          str(gone / "full.txt"),
                                          preview="ТЕЛО-ИЗ-БАЗЫ"))),
        # (2) файла нет — превью обрезано: «файл недоступен»
        ("sp_m1", 3, json.dumps(file_part("обрезка-232б.txt",
                                          str(gone / "cut.txt"),
                                          preview="НАЧАЛО",
                                          truncated=True))),
        # (3) файла нет, превью нет: «файл недоступен»
        ("sp_m1", 4, json.dumps(file_part("пустое-232б.txt",
                                          str(gone / "none.txt")))),
    ]
    con.executemany("insert into part values (?,?,?)", parts)
    con.commit()

    ad = adapter_for("zcode")
    zc = ad.open(db)
    res = ad.export_chat(zc, "sp", tmp / "out",
                         ExportOptions(fmt="json", lang="1",
                                       copy_files=True))
    payload = json.loads(Path(res["path"]).read_text(encoding="utf-8-sig"))
    atts = {a["name"]: a for a in payload["turns"][0]["attachments"]}
    warns = payload.get("warnings") or []
    check("2.32b превью: полное — copy_path (копия из базы), обрезка и "
          "пустое — поля нет",
          atts["полное-232б.txt"].get("copy_path") is not None
          and "copy_path" not in atts["обрезка-232б.txt"]
          and "copy_path" not in atts["пустое-232б.txt"],
          str({k: a.get("copy_path") for k, a in atts.items()}))
    warn_files = [w for w in warns if "не прочитан" in w]
    check("2.33b превью: предупреждений о непрочитанных файлах в шапке "
          "нет (2.33b, bug66: подробные строки убраны; копия из базы "
          "делается без предупреждения; прочие предупреждения схемы не "
          "считаются)",
          warn_files == [], str(warns))
    # содержимое копии — текст превью в UTF-8
    folder = Path(res["path"]).parent
    copies_dir = next(folder.glob("*.files"))
    body = (copies_dir / "полное-232б.txt").read_bytes()
    check("2.32b превью: содержимое копии — текст превью в UTF-8; "
          "обрезки и пустой в папке нет",
          body == "ТЕЛО-ИЗ-БАЗЫ".encode("utf-8")
          and sorted(p.name for p in copies_dir.iterdir())
          == ["полное-232б.txt"],
          str((body, sorted(p.name for p in copies_dir.iterdir()))))
    # файл на диске есть — копия с диска, предупреждения только по
    # отсутствующим
    on_disk = tmp / "на-диске-232б.txt"
    on_disk.write_text("С-ДИСКА", encoding="utf-8")
    con.execute("update part set data=? where message_id='sp_m1' "
                "and sequence=2",
                (json.dumps(file_part("полное-232б.txt", str(on_disk))),))
    con.commit()
    res2 = ad.export_chat(zc, "sp", tmp / "out2",
                          ExportOptions(fmt="md", lang="1",
                                        copy_files=True))
    md2 = Path(res2["path"]).read_text(encoding="utf-8-sig")
    folder2 = Path(res2["path"]).parent
    body2 = (next(folder2.glob("*.files"))
             / "полное-232б.txt").read_text(encoding="utf-8")
    check("2.32b превью: файл на диске — копия с диска; строк о "
          "непрочитанных файлах в шапке нет (2.33b, bug66)",
          body2 == "С-ДИСКА"
          and md2.count("не прочитан") == 0
          and "[полное-232б.txt](" in md2,
          str((body2, md2.count("не прочитан"),
               [l for l in md2.splitlines() if "не прочитан" in l][:3])))
    ad.close(zc)
    con.close()


def test_copy_series_232b(tmp_base: Path) -> None:
    """2.32b (bug63 «б»): копии файлов чата — один раз за серию форматов
    (делает первый формат с флажком «Копировать файлы чата»): в задании
    JobRunner (готовый приём — submit и drain_until до batch_done,
    адаптер настоящий) второй формат не копирует; 2.33b (bug66, решение
    владельца): в шапках ВСЕХ форматов серии — одни и те же числа
    первого копирования («скопировано ранее» больше нет; html — из md);
    недоступное вложение — «скопировано 0, недоступно 1» во всех
    форматах и папки копий нет; флажок поднят только у второго формата
    — копии делает второй; после задания filekit.copy_series снова
    None (вне runner копии каждый раз свежие)."""
    print("2.32b bug63: копирование — один раз за серию (JobRunner)")
    import job_runner as jr
    import filekit

    tmp = tmp_base / "copy_series"
    tmp.mkdir()
    ws = tmp / "workspace"
    att_dir = ws / ".zwork" / "attachments" / "r"
    att_dir.mkdir(parents=True)
    (att_dir / "серийный-232б.txt").write_text("СЕРИЙНОЕ ТЕЛО",
                                               encoding="utf-8")
    db = tmp / "series.sqlite"
    con = sqlite3.connect(db)
    con.executescript("""
        create table work_sessions (session_id text primary key,
            title text, created_at text, updated_at text,
            deleted_at text, workspace_id text, archived_at text);
        create table work_workspaces (workspace_id text primary key,
            display_name text, root_path text, is_default int);
        create table neutral_session_entries (session_id text,
            session_seq int, entry_type text, payload text,
            committed_at text);
        create table governed_tool_artifacts (artifact_id text
            primary key, session_id text, tool_call_id text,
            tool_id text, display_name text, source_path text,
            media_type text, byte_length int, created_at text,
            artifact_presentation text);
        create table work_runs (session_id text, status text,
            created_at text, usage_json text);
    """)
    con.execute("insert into work_workspaces values (?,?,?,1)",
                ("ws-1", "воркспейс", str(ws)))
    con.execute("insert into work_sessions values "
                "('sa', 'свиток серия', '2026-12-11T22:00:00.000Z', "
                "'2026-12-11T22:01:00.000Z', NULL, 'ws-1', NULL)")
    NAME_S = "серийный-232б.txt"
    con.executemany("insert into neutral_session_entries values "
                    "(?,?,?,?,?)", [
        ("sa", 1, "request", json.dumps(
            {"data": {"effectivePrompt":
                      "Attached workspace files (use read when needed):\n"
                      + f"- {NAME_S}: .zwork/attachments/r/{NAME_S} "
                        "(text/plain, 13 bytes)",
                      "text": "вопрос-серия",
                      "model": {"model": "zai_glm-5.3-flash"}}}),
         "2026-12-11T22:00:00.000Z"),
        ("sa", 2, "attachment", json.dumps({"data": {"attachment": {
            "kind": "staged", "mediaType": "text/plain",
            "byteLength": 13, "revision": "r",
            "contentDigest": "7" * 36,
            "name": NAME_S,
            "workspacePath": f".zwork/attachments/r/{NAME_S}"}}}),
         "2026-12-11T22:00:01.000Z"),
    ])
    con.commit()
    con.close()

    def submit_and_wait(out: Path, options: dict,
                        items: "list | None" = None) -> dict:
        runner = jr.JobRunner(lambda mode: adapter_for("autoclaw"))
        runner.submit({"kind": "batch", "mode": "autoclaw", "db": str(db),
                       "items": items or [("sa", "md"), ("sa", "txt")],
                       "out_dir": str(out), "options": options})
        thread = runner._thread          # поток снимает _thread в finally
        events = drain_until(runner, lambda e: e[0] == "batch_done")
        thread.join(10)
        return next(e for e in events if e[0] == "batch_done")

    out = tmp / "out"
    done = submit_and_wait(out, {"md": {"copy_files": True},
                                 "txt": {"copy_files": True},
                                 "html": {"copy_files": True}},
                           items=[("sa", "md"), ("sa", "txt"),
                                  ("sa", "html")])
    check("2.32b серия: задание — три формата готовы, ошибок нет",
          done[1] == 3 and done[2] == [] and done[3] is False, str(done))
    md_path = next(out.rglob("*.md"))
    txt_path = next(out.rglob("*.txt"))
    html_path = next(out.rglob("*.html"))
    folder_md = md_path.parent / (md_path.stem + ".files")
    extra = [p.name for p in md_path.parent.glob("*.files*")
             if p.name != folder_md.name]
    check("2.32b серия: копии один раз — папка одна (у md), второй "
          "формат не плодит « (1).files»; html дописывает страницу-"
          "просмотрщик текста рядом с копией",
          folder_md.is_dir()
          and sorted(p.name for p in folder_md.iterdir())
          == ["серийный-232б.txt", "серийный-232б.txt.viewer.html"]
          and extra == [],
          str((sorted(p.name for p in folder_md.iterdir()), extra)))
    md = md_path.read_text(encoding="utf-8-sig")
    txt = txt_path.read_text(encoding="utf-8-sig")
    html = html_path.read_text(encoding="utf-8")
    head = "Файлы чата: скопировано 1, недоступно 0"
    check("2.32b серия: шапка с числами первого копирования — одна и та "
          "же строка во всех трёх форматах (2.33b, bug66: «скопировано "
          "ранее» больше нет); в txt путь копии — в папку md",
          md.count(head) == 1 and txt.count(head) == 1
          and html.count(head) == 1
          and "скопировано ранее" not in md + txt + html
          and f'— "{folder_md.name}/серийный-232б.txt"' in txt,
          str((md[md.find("Файлы чата"):][:60],
               txt[txt.find("Файлы чата"):][:60],
               html[html.find("Файлы чата"):][:60])))

    out2 = tmp / "out2"
    done2 = submit_and_wait(out2, {"md": {}, "txt": {"copy_files": True}})
    check("2.32b серия: флажок только у второго — задание готово, "
          "ошибок нет",
          done2[1] == 2 and done2[2] == [] and done2[3] is False,
          str(done2))
    txt2_path = next(out2.rglob("*.txt"))
    folders2 = [p for p in out2.glob("*.files") if p.is_dir()]
    extra2 = [p.name for p in out2.glob("*.files (1)")]
    txt2 = txt2_path.read_text(encoding="utf-8-sig")
    check("2.32b серия: флажок только у txt — копии делает второй "
          "формат (папка одна, « (1).files» не заведено), шапка txt "
          "с числами",
          len(folders2) == 1
          and sorted(p.name for p in folders2[0].iterdir())
          == ["серийный-232б.txt"]
          and extra2 == []
          and "Файлы чата: скопировано 1, недоступно 0" in txt2
          and "скопировано ранее" not in txt2,
          str(([p.name for p in out2.glob("*files*")],
               txt2[txt2.find("Файлы чата"):][:60])))
    check("2.32b серия: после задания copy_series снова None",
          filekit.copy_series is None, str(filekit.copy_series))

    # 2.33b (bug66): недоступное вложение — «скопировано 0, недоступно 1»
    # в шапках всех форматов серии, папка копий не создаётся (как прежде)
    (att_dir / NAME_S).unlink()
    out3 = tmp / "out3"
    done3 = submit_and_wait(out3, {"md": {"copy_files": True},
                                   "txt": {"copy_files": True}})
    check("2.33b bug66 серия: недоступное вложение — задание готово, "
          "ошибок нет",
          done3[1] == 2 and done3[2] == [] and done3[3] is False,
          str(done3))
    head0 = "Файлы чата: скопировано 0, недоступно 1"
    md3 = next(out3.rglob("*.md")).read_text(encoding="utf-8-sig")
    txt3 = next(out3.rglob("*.txt")).read_text(encoding="utf-8-sig")
    check("2.33b bug66 серия: ноль копий — одна и та же строка «скопировано "
          "0, недоступно 1» в md и txt, папки копий нет",
          md3.count(head0) == 1 and txt3.count(head0) == 1
          and not list(out3.rglob("*.files")),
          str((md3[md3.find("Файлы чата"):][:60],
               txt3[txt3.find("Файлы чата"):][:60],
               [p.name for p in out3.rglob("*files*")])))


def test_zcode_created_233b(tmp_base: Path) -> None:
    """2.33b (пункт Е — решение владельца «Да», вариант Б; ответа на
    Р6.1.29. не было — правило шага 7: инструменты записи Write/Edit):
    созданные моделью файлы ZCode копируются теми же правилами, что
    вложения ( WT24), в ту же папку «<имя чата>.files». Write — копия;
    Edit того же файла — одна копия; файла нет — «файл недоступен» в
    строке, без предупреждения в шапке (шаг 5); шапка «Файлы чата:» с
    числами; TXT путь в кавычках (bug68); md имя — ссылкой; json —
    ключ files только у хода с файлами, copy_path у скопированных."""
    print("2.33b пункт Е: созданные моделью файлы ZCode копируются")
    import json as _json
    import zcode_export as ze

    tmp = tmp_base / "zc_created"
    tmp.mkdir()
    w1 = tmp / "отчёт-233б.md"
    w1.write_text("тело-233б", encoding="utf-8")
    gone = tmp / "нет-233б.txt"

    db = tmp / "created.sqlite"
    con = sqlite3.connect(db)
    con.executescript("""
        create table session (id text primary key, title text,
            directory text, time_created int, time_updated int,
            time_deleted int, time_archived int, task_type text,
            parent_id text, version text);
        create table message (id text primary key, session_id text,
            sequence int, data text, time_created int);
        create table part (message_id text, sequence int, data text);
        create table session_purge (session_id text primary key,
            state text);
        create table model_usage (id text primary key, session_id text,
            input_tokens int, started_at int, assistant_message_id text,
            model_id text, variant text, agent text, duration_ms int,
            provider_total_tokens int, computed_total_tokens int,
            query_source text, output_tokens int);
    """)
    con.execute("insert into session values "
                "('s233', 'созданные-233б', '', 1, 2, NULL, NULL, NULL, "
                "NULL, '1.0.0')")
    con.execute("insert into message values "
                "('m1', 's233', 1, ?, 10)",
                (_json.dumps({"role": "user"}),))
    con.execute("insert into part values ('m1', 1, ?)",
                (_json.dumps({"type": "text", "text": "вопрос-233б"}),))
    con.execute("insert into message values "
                "('m2', 's233', 2, ?, 20)",
                (_json.dumps({"role": "assistant"}),))
    tools = [
        {"type": "tool", "tool": "Write",
         "state": {"status": "completed",
                   "input": {"file_path": str(w1)},
                   "output": "File created successfully at: " + str(w1)}},
        {"type": "tool", "tool": "Edit",
         "state": {"status": "completed",
                   "input": {"file_path": str(w1)},
                   "output": "updated"}},
        {"type": "tool", "tool": "Write",
         "state": {"status": "completed",
                   "input": {"file_path": str(gone)},
                   "output": "File created"}},
        {"type": "tool", "tool": "Bash",
         "state": {"status": "completed", "input": {"command": "dir"},
                   "output": "x"}},
        {"type": "text", "text": "ОТВЕТ-233Б"},
    ]
    for k, tool in enumerate(tools, 1):
        con.execute("insert into part values ('m2', ?, ?)",
                    (k, _json.dumps(tool)))
    con.commit()
    con.close()

    ad = adapter_for("zcode")
    zc = ad.open(db)

    def export(fmt: str, out: str, copy_files: bool = True) -> str:
        res = ad.export_chat(zc, "s233", tmp / out,
                             ExportOptions(fmt=fmt, lang="1",
                                           copy_files=copy_files))
        return Path(res["path"]).read_text(encoding="utf-8-sig")

    md = export("md", "out_md")
    folder = next((tmp / "out_md").rglob("*.files"))
    check("2.33b Е: копия одна (Write и Edit того же файла), крупной "
          "папки нет, недоступный не копируется",
          sorted(p.name for p in folder.iterdir()) == ["отчёт-233б.md"],
          str(sorted(p.name for p in folder.iterdir())))
    check("2.33b Е: шапка «Файлы чата» с числами — скопировано 1, "
          "недоступно 1 (вложений в чате не было вовсе)",
          "Файлы чата: скопировано 1, недоступно 1" in md,
          [l for l in md.split("\n") if "Файлы чата" in l])
    from urllib.parse import quote as _q
    check("2.33b Е: md — блок «Создано моделью:», имя скопированного "
          "ссылкой на копию, у недоступного пометка",
          "**Создано моделью:**" in md
          and f'- "[отчёт-233б.md]({_q(f"{folder.name}/отчёт-233б.md", safe="/")})"'
              in md
          and '"нет-233б.txt" (0 Б, файл недоступен)' in md.replace(
              '"нет-233б.txt" (файл недоступен)',
              '"нет-233б.txt" (0 Б, файл недоступен)')
          or '"нет-233б.txt" (файл недоступен)' in md,
          [l for l in md.split("\n") if "233б" in l][:6])
    txt = export("txt", "out_txt")
    check("2.33b Е: txt — путь копии в кавычках (bug68), у недоступного "
          "пометка, без строки «⚠» (шаг 5)",
          f'— "{folder.name}/отчёт-233б.md"' in txt
          and '"нет-233б.txt" (файл недоступен)' in txt
          and "не прочитан" not in txt,
          [l for l in txt.split("\n") if "233б" in l][:6])
    payload = _json.loads(export("json", "out_json"))
    turns = payload["turns"]
    check("2.33b Е: json — ключ files только у хода с вызовами "
          "(ход один: запрос и ответ в нём)",
          len(turns) == 1 and "files" in turns[0]
          and "attachments" in turns[0],
          str([sorted(turn) for turn in turns]))
    files = turns[0]["files"]
    check("2.33b Е: json files — по записи на файл (повтор пути — одна "
          "запись, Edit дедуплицирован), copy_path у скопированного, "
          "без копии поля нет",
          len(files) == 2
          and list(files[0]) == ["name", "path", "size", "tool",
                                 "copy_path"]
          and files[0]["tool"] == "Write"
          and files[0]["copy_path"] == f"{folder.name}/отчёт-233б.md"
          and files[1]["tool"] == "Write"
          and "copy_path" not in files[1],
          str(files))
    md_off = export("md", "out_off", copy_files=False)
    block = [l for l in md_off.split("\n")
             if l.startswith(("- \"", "**Создано"))]
    check("2.33b Е: без флажка копирования — блок с именами и размером "
          "есть, ссылок и путей нет (пометка «файл недоступен» — у "
          "копий, как у вложений)",
          "**Создано моделью:**" in md_off
          and block.count('- "отчёт-233б.md" (14 Б)') == 1
          and '- "нет-233б.txt"' in block
          and not any("](" in l for l in block),
          str(block))

    # --- 2.34b (замечания 3–6): строка «Файлы» и числа в json ---
    zc_line = "Файлы: вложено 0, создано моделью 2"
    check("2.34b ZC md: строка «Файлы» — вложено и создано моделью "
          "(вложений нет, созданные — 2)",
          zc_line in md and " · " not in md,
          [l for l in md.splitlines() if l.startswith("Файлы: ")])
    check("2.34b ZC txt: та же строка «Файлы»",
          zc_line in txt,
          [l for l in txt.splitlines() if l.startswith("Файлы: ")])
    ses = payload["session"]
    check("2.34b ZC json: files_created (2) и итог копирования — "
          "последними ключами, числа как в строках шапки",
          ses["files_created"] == 2
          and ses["files_chat_copied"] == 1
          and ses["files_chat_unavailable"] == 1
          and list(ses)[-3:] == ["files_chat_copied",
                                 "files_chat_unavailable",
                                 "files_created"],
          f"{list(ses)[-4:]} / {ses['files_created']}"
          f"/{ses['files_chat_copied']}/{ses['files_chat_unavailable']}")
    ses_off = _json.loads(export("json", "out_json_off",
                                 copy_files=False))["session"]
    check("2.34b ZC json: без копирования — files_created остаётся "
          "(созданные есть), ключей копирования нет",
          ses_off["files_created"] == 2
          and "files_chat_copied" not in ses_off
          and "files_chat_unavailable" not in ses_off,
          str(list(ses_off)))

    # серия форматов (JobRunner): копии один раз, шапки с одними числами
    import job_runner as _jr
    out_s = tmp / "out_series"
    runner = _jr.JobRunner(lambda mode: adapter_for("zcode"))
    runner.submit({"kind": "batch", "mode": "zcode", "db": str(db),
                   "items": [("s233", "md"), ("s233", "txt")],
                   "out_dir": str(out_s),
                   "options": {"md": {"copy_files": True},
                               "txt": {"copy_files": True}}})
    thread = runner._thread          # поток снимает _thread в finally
    events = drain_until(runner, lambda e: e[0] == "batch_done")
    thread.join(10)
    done = next(e for e in events if e[0] == "batch_done")
    s_md = next(out_s.rglob("*.md")).read_text(encoding="utf-8-sig")
    s_txt = next(out_s.rglob("*.txt")).read_text(encoding="utf-8-sig")
    s_folders = [p for p in out_s.rglob("*.files")]
    head_s = "Файлы чата: скопировано 1, недоступно 1"
    check("2.33b Е: серия md+txt — копия одна (папка одна, делает первый "
          "формат), в обеих шапках одни числа, в txt путь в кавычках",
          done[1] == 2 and done[2] == []
          and len(s_folders) == 1
          and sorted(p.name for p in s_folders[0].iterdir())
          == ["отчёт-233б.md"]
          and s_md.count(head_s) == 1 and s_txt.count(head_s) == 1
          and f'— "{s_folders[0].name}/отчёт-233б.md"' in s_txt,
          str((done, [p.name for p in s_folders])))

    # пак: созданные файлы — в подпапку чата папки копий пака
    res_pack = ad.export_single_file(
        zc, tmp / "out_pack",
        ExportOptions(fmt="md", copy_files=True, lang="1"), ["s233"])
    pack_path = Path(res_pack["path"])
    pack_md = pack_path.read_text(encoding="utf-8-sig")
    pack_files = next(p for p in pack_path.parent.iterdir()
                      if p.is_dir() and p.name.endswith(".files"))
    subs = [p for p in pack_files.iterdir() if p.is_dir()]
    check("2.33b Е: пак — копия созданного файла в подпапке чата папки "
          "«<имя пака>.files», вне подпапок пусто, имя — ссылкой в неё",
          len(subs) == 1
          and (subs[0] / "отчёт-233б.md").is_file()
          and not [p for p in pack_files.iterdir() if p.is_file()]
          and f"]({_q(f'{pack_files.name}/{subs[0].name}/отчёт-233б.md', safe='/')})" in pack_md,
          str((pack_files.name, [p.name for p in subs])))
    ad.close(zc)


def test_window_markdown_233b(tmp_base: Path) -> None:
    """2.33b (bug49, bug51 — пункт А, решение владельца): HTML и TXT
    показывают текст так же, как окно чата ZCode — по пробе символов
    (строки П — без слеша, С — со слешем, К — блок кода, D1; скриншоты
    владельца и разбор по карточкам KNOWN_BUGS).

    TXT: слеш экранирования снят, знак буквальный (в том числе перед «_»
    и обратной кавычкой); «а *** б» сохраняется; маркер «2)» — «2.»
    (решение агента по образцу окна); экранированные знаки оформления
    не начинают; блок кода и код-спаны — слеши на месте. HTML: «2)» —
    пункт списка «2.»; «2*3*4» — «2» + курсив «3» + «4»; «*курсив*»,
    «_курсив_» (внутри слов подчёркивания буквальны), «__жирный__»,
    «~~…~~», «`код`»; слеши сняты вне кода, в коде на месте;
    экранированная ссылка не ссылка. MD и JSON не меняются (исходник —
    факты карточки bug49)."""
    print("2.33b bug49/51: HTML и TXT как окно чата (проба символов)")
    import html_export as he
    import textfmt as tf

    s = {
        "p2": "2) скобка после цифры, в начале строки -- П2",
        "p8": "П8 звёздочки в середине строки: 2*3*4 и **жирный текст** "
              "и *курсив*",
        "p9": "П9 подчёркивания в середине строки: snake_case_name и "
              "имя_файла.txt и __жирный__ и _курсив_",
        "p13": "П13 тильды: ~~зачёркнутый текст~~ и одна~волна~одна",
        "p17": "П17 дефисы и звёздочки подряд: а --- б и а *** б",
        "s1": "1\\. точка после единицы со слешем, в начале строки -- С1",
        "s7": "С7 звёздочки со слешем: 2\\*3\\*4 и \\*\\*жирный\\*\\*",
        "s8": "С8 подчёркивания со слешем: snake\\_case\\_name и \\_курсив\\_",
        "s9": "С9 скобки со слешем: \\[квадратная\\] и \\(круглая\\) и "
              "\\`кавычка\\`",
        "s11": "С11 прочее со слешем: \\! \\. \\, \\: \\; \\\" \\' \\# \\- "
               "\\+ \\> \\< \\{ \\} \\= \\| \\_ \\` \\~ \\[ \\] \\( \\) "
               "\\* \\\\",
        "s12": "С12 двойной слеш: а\\\\б",
        # bug70 (факт «М15»): код-спан, содержимое которого кончается
        # обратным слешем, — закрывающая кавычка пара к открывающей
        "m15": "Префикс `\\\\?\\` снимает ограничение длины. "
               "После этого `C:\\adr-skill\\SKILL.md` откроется "
               "обычным редактором.",
        "link_esc": "С-ссылка: \\[текст\\](http://example.com/)",
    }
    code_block = "```\nК1 1\\. точка\nК4 \\* \\_ \\~ \\\\\n```\n"

    txt = tf.md_to_text("\n".join([s[k] for k in
                                   ("p2", "p8", "p9", "p13", "p17", "s1",
                                    "s7", "s8", "s9", "s11", "s12", "m15",
                                    "link_esc")]) + "\n" + code_block)
    for key, want in [
        ("p2", "2. скобка после цифры, в начале строки -- П2"),
        ("p8", "П8 звёздочки в середине строки: 234 и жирный текст и "
               "курсив"),
        ("p9", "П9 подчёркивания в середине строки: snake_case_name и "
               "имя_файла.txt и жирный и курсив"),
        ("p13", "П13 тильды: зачёркнутый текст и одна~волна~одна"),
        ("p17", "П17 дефисы и звёздочки подряд: а --- б и а *** б"),
        ("s1", "1. точка после единицы со слешем, в начале строки -- С1"),
        ("s7", "С7 звёздочки со слешем: 2*3*4 и **жирный**"),
        ("s8", "С8 подчёркивания со слешем: snake_case_name и _курсив_"),
        ("s9", "С9 скобки со слешем: [квадратная] и (круглая) и `кавычка`"),
        ("s12", "С12 двойной слеш: а\\б"),
        ("m15", "Префикс \\\\?\\ снимает ограничение длины. "
                "После этого C:\\adr-skill\\SKILL.md откроется обычным "
                "редактором."),
    ]:
        check(f"2.33b TXT {key} — вид как в окне",
              want in txt and txt.count(want) == 1,
              [l for l in txt.split("\n") if l.startswith(want[:4])])
    check("2.33b TXT С11 — все знаки буквальны, кавычка на месте, "
          "конец — один слеш",
          "! . , : ; \" ' # - + > < { } = | _ ` ~ [ ] ( ) * \\" in txt,
          [l for l in txt.split("\n") if l.startswith("С11")])
    check("2.33b TXT экранированная ссылка — не ссылка (знаки буквальны)",
          "[текст] (http://example.com/)" not in txt
          and "[текст](http://example.com/)" in txt,
          [l for l in txt.split("\n") if "текст]" in l])
    check("2.33b TXT блок кода — слеши на месте",
          "К4 \\* \\_ \\~ \\\\" in txt,
          [l for l in txt.split("\n") if l.startswith("К")])

    def html(line: str) -> str:
        pat = (re.compile(r"^### \["), re.compile(r"^### \[Пользователь"),
               re.compile(r"(?!x)x"), re.compile(r"(?!x)x"))
        return he._render_lines([line], [], pat=pat).strip()

    for key, want in [
        ("p2", '<ol start="2">\n<li>скобка после цифры, в начале строки '
               "-- П2</li>\n</ol>"),
        ("p8", "<p>П8 звёздочки в середине строки: 2<em>3</em>4 и "
               "<strong>жирный текст</strong> и <em>курсив</em></p>"),
        ("p9", "<p>П9 подчёркивания в середине строки: snake_case_name и "
               "имя_файла.txt и <strong>жирный</strong> и "
               "<em>курсив</em></p>"),
        ("p13", "<p>П13 тильды: <del>зачёркнутый текст</del> и "
                "одна~волна~одна</p>"),
        ("p17", "<p>П17 дефисы и звёздочки подряд: а --- б и а *** б</p>"),
        ("s1", "<p>1. точка после единицы со слешем, в начале строки "
               "-- С1</p>"),
        ("s7", "<p>С7 звёздочки со слешем: 2*3*4 и **жирный**</p>"),
        ("s8", "<p>С8 подчёркивания со слешем: snake_case_name и "
               "_курсив_</p>"),
        ("s9", "<p>С9 скобки со слешем: [квадратная] и (круглая) и "
               "`кавычка`</p>"),
        ("s12", "<p>С12 двойной слеш: а\\б</p>"),
        ("m15", "<p>Префикс <code>\\\\?\\</code> снимает ограничение "
                "длины. После этого <code>C:\\adr-skill\\SKILL.md</code> "
                "откроется обычным редактором.</p>"),
    ]:
        check(f"2.33b HTML {key} — вид как в окне",
              html(s[key]) == want, html(s[key])[:160])
    check("2.33b HTML С11 — знаки буквальны (HTML-экранирование чужой "
          "разметки остаётся)",
          "&gt; &lt; { } = | _ ` ~ [ ] ( ) * \\" in html(s["s11"])
          and "<code>" not in html(s["s11"]),
          html(s["s11"])[:160])
    check("2.33b HTML экранированная ссылка — ссылкой не стала "
          "(знаки буквальны); голый адрес внутри — автоссылкой, как в "
          "окне (bug65 «е»)",
          "[текст](" in html(s["link_esc"])
          and 'href="http://example.com/"' in html(s["link_esc"])
          and ">текст</a>" not in html(s["link_esc"]),
          html(s["link_esc"])[:160])
    check("2.33b HTML блок кода — слеши на месте, оформления нет",
          "К4 \\* \\_ \\~ \\\\" in he._render_lines(
              code_block.split("\n"), [],
              pat=(re.compile(r"^### \["), re.compile(r"^### \[Пользователь"),
                   re.compile(r"(?!x)x"), re.compile(r"(?!x)x"))),
          "")

    # --- 2.34b (Р6.2.55): номера пунктов списка — как в окне ---
    print("2.34b HTML: номера пунктов списка — как в окне")
    _pat = (re.compile(r"^### \["), re.compile(r"^### \[Пользователь"),
            re.compile(r"(?!x)x"), re.compile(r"(?!x)x"))
    # чат «50 продолжение»: абзац, за ним список с пустой строкой
    # перед «2)» — отдельный список из одного пункта, номер — «2.»
    seq = ["Строки П — набраны без слеша",
           "1. точка после единицы, в начале строки -- П1",
           "",
           "2) скобка после цифры, в начале строки -- П2",
           "",
           "3) скобка после цифры, в начале строки -- П3"]
    out2 = he._render_lines(seq, [], pat=_pat)
    check("2.34b HTML список 1-2-3 подряд: start у первого — 1 (атрибута "
          "нет), у второго — 2, у третьего — 3",
          "<ol>\n<li>точка после единицы" in out2
          and '<ol start="2">' in out2 and '<ol start="3">' in out2,
          out2[:220])
    check("2.34b HTML список с 5: <ol start=\"5\">, в тексте пункта номер "
          "не дублируется",
          '<ol start="5">\n<li>пятый</li>\n<li>шестой</li>\n</ol>'
          == he._render_lines(["5. пятый", "6. шестой"], [],
                              pat=_pat).strip(),
          he._render_lines(["5. пятый", "6. шестой"], [], pat=_pat).strip())
    check("2.34b HTML обычный список с 1: прежний <ol> без атрибута",
          "<ol>\n<li>первый</li>\n<li>второй</li>\n</ol>"
          == he._render_lines(["1. первый", "2. второй"], [],
                              pat=_pat).strip(),
          he._render_lines(["1. первый", "2. второй"], [], pat=_pat).strip())
    check("2.34b HTML маркированный список — прежний <ul> (числа чужих "
          "строк не трогаем)",
          "<ul>\n<li>точка</li>\n</ul>"
          == he._render_lines(["* точка"], [], pat=_pat).strip(),
          he._render_lines(["* точка"], [], pat=_pat).strip())
    check("2.34b HTML абзац и сразу список без пустой строки: список со "
          "своим start, текст — абзац",
          "<p>текст до</p>\n<ol start=\"5\">\n<li>пятый</li>\n</ol>"
          == he._render_lines(["текст до", "5. пятый"], [],
                              pat=_pat).strip(),
          he._render_lines(["текст до", "5. пятый"], [], pat=_pat).strip())


def test_files_line_234b(tmp_base: Path) -> None:
    """2.34b (замечания 3–6 владельца): правила чисел файлов в шапке —
    одни во всех форматах и обоих двигателях. Между частями — запятая
    с пробелом (было « · »); «Файлы: —» больше нет: нулевой случай
    печатает числа (AutoClaw «вложено 0, готово к скачиванию 0»,
    ZCode «вложено 0, создано моделью 0»); у ZCode второе число —
    созданные моделью файлы (turn.created, как в блоке «Создано
    моделью:»), у AutoClaw — «готово к скачиванию» и «прочих
    созданных», как прежде. JSON чата без файлов и без копирования —
    без новых ключей (байт-в-байт прежний)."""
    print("2.34b: строка «Файлы» шапки — нули и запятые, json без лишних ключей")
    import autoclaw_export as ae
    import zcode_export as ze
    import turns as turns_mod

    def _ac_row() -> sqlite3.Row:
        con = sqlite3.connect(":memory:")
        con.row_factory = sqlite3.Row
        con.execute("create table s (session_id, title, deleted_at,"
                    " archived_at, created_at, updated_at)")
        con.execute("insert into s values (?,?,?,?,?,?)",
                    ("s", "заголовок", None, None, None, None))
        row = con.execute("select * from s").fetchone()
        con.close()
        return row

    turn_full = turns_mod.Turn(
        request="вопрос", request_at="2026-01-01T10:00:00",
        attachments=[turns_mod.Attachment(name="a.txt", path="C:/a.txt",
                                          media="text/plain", size=10)],
        answers=[turns_mod.Answer(text="ответ",
                                  at="2026-01-01T10:01:00")],
        created=[turns_mod.CreatedFile(name="card.md", path="C:/c.md",
                                       media="text/markdown", size=5,
                                       at="2026-01-01T10:01:00",
                                       delivered=True),
                 turns_mod.CreatedFile(name="draft.md", path="C:/d.md",
                                       media="text/markdown", size=6,
                                       at="2026-01-01T10:01:30",
                                       delivered=False)],
        model="GLM-5.3")
    opts = ExportOptions(fmt="txt", lang="1")
    head = ae.render_text(_ac_row(), [turn_full],
                          options=opts).split("-" * 60)[0]
    check("2.34b AC txt: запятые вместо « · », прочих созданных в txt нет "
          "(как прежде)",
          "Файлы: вложено 1, готово к скачиванию 1" in head
          and "прочих созданных" not in head,
          [l for l in head.splitlines() if l.startswith("Файлы: ")])
    head_all = ae.render_text(
        _ac_row(), [turn_full],
        options=ExportOptions(fmt="txt", lang="1",
                              all_files=True)).split("-" * 60)[0]
    check("2.34b AC txt: all_files — три части через запятую",
          "Файлы: вложено 1, готово к скачиванию 1, прочих созданных 1"
          in head_all,
          [l for l in head_all.splitlines() if l.startswith("Файлы: ")])
    zero_ac = ae.render_text(_ac_row(), [], options=opts)
    check("2.34b AC txt: пустой чат — «вложено 0, готово к скачиванию 0» "
          "вместо «—»",
          "Файлы: вложено 0, готово к скачиванию 0" in zero_ac
          and "Файлы: —" not in zero_ac,
          [l for l in zero_ac.splitlines() if l.startswith("Файлы: ")])
    ses_ac = ae.session_payload(_ac_row(), [turn_full], options=opts)
    check("2.34b AC json: без копирования ключей копирования нет",
          "files_chat_copied" not in ses_ac["session"]
          and "files_chat_unavailable" not in ses_ac["session"]
          and "files_created" not in ses_ac["session"],
          str(list(ses_ac["session"])))

    # ZCode: чат без вложений и созданных файлов — нули, json без ключей
    tmp = tmp_base / "files_line"
    tmp.mkdir()
    db = tmp / "plain.sqlite"
    con = sqlite3.connect(db)
    con.executescript("""
        create table session (id text primary key, title text,
            directory text, time_created int, time_updated int,
            time_deleted int, time_archived int, task_type text,
            parent_id text, version text);
        create table message (id text primary key, session_id text,
            sequence int, data text, time_created int);
        create table part (message_id text, sequence int, data text);
        create table session_purge (session_id text primary key,
            state text);
        create table model_usage (id text primary key, session_id text,
            input_tokens int, started_at int, assistant_message_id text,
            model_id text, variant text, agent text, duration_ms int,
            provider_total_tokens int, computed_total_tokens int,
            query_source text, output_tokens int);
    """)
    con.execute("insert into session values "
                "('s0', 'без файлов', '', 1, 2, NULL, NULL, NULL, "
                "NULL, '1.0.0')")
    con.execute("insert into message values "
                "('m1', 's0', 1, ?, 10)",
                (json.dumps({"role": "user"}),))
    con.execute("insert into part values ('m1', 1, ?)",
                (json.dumps({"type": "text", "text": "вопрос"}),))
    con.commit()
    con.close()
    adz = adapter_for("zcode")
    zc = adz.open(db)
    res = adz.export_chat(zc, "s0", tmp / "out_plain",
                          ExportOptions(fmt="md", lang="1",
                                        copy_files=True))
    md_plain = Path(res["path"]).read_text(encoding="utf-8-sig")
    check("2.34b ZC md: чат без файлов — «вложено 0, создано моделью 0», "
          "строки «Файлы чата» нет",
          "Файлы: вложено 0, создано моделью 0" in md_plain
          and "Файлы: —" not in md_plain
          and "Файлы чата:" not in md_plain,
          [l for l in md_plain.splitlines()
           if l.startswith("Файлы")])
    js_plain = json.loads(Path(next(
        (tmp / "out_plain").rglob("*.json"))).read_text(
        encoding="utf-8-sig"))["session"]
    check("2.34b ZC json: чат без файлов и без созданных — новых ключей "
          "нет (экспорт прежних данных байт-в-байт прежний)",
          "files_created" not in js_plain
          and "files_chat_copied" not in js_plain
          and "files_chat_unavailable" not in js_plain,
          str(list(js_plain)))
    adz.close(zc)


def test_copy_txt_quotes_233b(tmp_base: Path) -> None:
    """2.33b (bug68, решение владельца): в строке вложения TXT путь
    копии печатается в кавычках («— "<имя чата>.files/<файл>"») —
    видно, где путь начинается (в имени чата бывают пробелы); оба
    движка, три языка, имя папки копий с пробелами и без; md и json
    не меняются (путь без кавычек — проверка copy_path в json у
    test_copy_alias_231b)."""
    print("2.33b bug68: путь копии в строке вложения TXT — в кавычках")
    import functools
    import filekit
    import autoclaw_export as ae
    import zcode_export as ze

    base = tmp_base / "txt_quotes"
    base.mkdir()
    src = base / "файл-233б.txt"
    src.write_text("тело", encoding="utf-8")
    item = {"name": "файл-233б.txt", "path": str(src),
            "media": "text/plain", "size": 4}

    class _ZTurn:
        unfolded = None

        def __init__(self, attachments: list) -> None:
            self.attachments = attachments

    for title in ("Мой чат 233", "Чат233"):
        folder = base / (title + ".files")
        copies = filekit.copy_chat_files(
            [(str(src), "файл-233б.txt", "text/plain", src)],
            folder, "")
        rel = copies[str(src)].rel
        for num in ("1", "2", "3"):
            t_ = functools.partial(ze.t, lang=num)
            ztxt = "".join(ze._txt_attach_block(
                _ZTurn([item]), t_, lang=num, copies=copies))
            check(f"2.33b bug68: ZCode txt («{title}», язык {num}) — "
                  'путь копии в кавычках',
                  f'— "{rel}"' in ztxt and f"— {rel}" not in ztxt,
                  ztxt)
            t_ = functools.partial(ae.t, lang=num)
            aline = ae._txt_file_line(item, copies, t_, lang=num)
            check(f"2.33b bug68: AutoClaw txt («{title}», язык {num}) — "
                  'путь копии в кавычках',
                  f'— "{rel}"' in aline and f"— {rel}" not in aline,
                  aline)


def main() -> int:
    """Прогон всех групп юнит-проверок во временной папке; код 0 —
    провалов нет (итог печатается перед выходом)."""
    tmp_base = Path(tempfile.mkdtemp(prefix="z5_units_"))
    real_appdata = os.environ.get("APPDATA")
    try:
        test_config(tmp_base, real_appdata)
        test_db_profiles(tmp_base, real_appdata)
        test_i18n(tmp_base)
        test_job_runner(tmp_base)
        test_connect_ro(tmp_base)
        test_connect_ac(tmp_base)
        test_err_lang_before_export()
        test_tool_limit_default()
        test_fence_marker()
        test_dates_utc()
        test_reserved_names(tmp_base)
        test_labels_13()
        test_write_export_normalize(tmp_base)
        test_html_format_224(tmp_base)
        test_context_tokens_17()
        test_repeated_you_18()
        test_service_inserts_24()
        test_model_windows_26()
        test_json_comments_32()
        test_quiet_places_s1(tmp_base)
        test_dead_turns_wt5()
        test_html_wt4()
        test_html_pack_links_225()
        test_texts_from_file_229b(tmp_base)
        test_etalon_guard_230b(tmp_base)
        test_html_stuck_lines_230b()
        test_narration_service_230b()
        test_lang_files_230b(tmp_base)
        test_lenient_keys_230b(tmp_base)
        test_lang_field_235rc(tmp_base)
        test_colwidth_235rc()
        test_colwidth_236rc()
        test_colwidth_238rc()
        test_ctx_window_238rc()
        test_model_limits_238rc()
        test_dodelka_238rc()
        test_header_quotes_238rc()
        test_config_236rc(tmp_base)
        test_html_prompt_bg_231b()
        test_unfolded_prompt_230b()
        test_unfolded_prompt_231b()
        test_txt_wrap_230b()
        test_copy_chat_files_wt24(tmp_base)
        test_copy_alias_231b(tmp_base)
        test_copy_chat_files_232b(tmp_base)
        test_copy_created_232b(tmp_base)
        test_copy_from_preview_232b(tmp_base)
        test_copy_series_232b(tmp_base)
        test_copy_txt_quotes_233b(tmp_base)
        test_window_markdown_233b(tmp_base)
        test_zcode_created_233b(tmp_base)
    finally:
        os.environ.pop("EXPORTCHAT_CONFIG_DIR", None)
        if real_appdata is None:
            os.environ.pop("APPDATA", None)
        else:
            os.environ["APPDATA"] = real_appdata
        shutil.rmtree(tmp_base, ignore_errors=True)

    # 2.30b (языковые файлы): проверки ниже — ВСТРОЕННЫЙ запас, поэтому
    # оперативные таблицы движков сбрасываются на встроенные: тесты
    # языковых файлов оставили после себя таблицы с перекрытиями файлов,
    # а база недостающих ключей в них теперь встроенный английский
    # (раньше совпадала со встроенным запасом номера — состояние не
    # мешало)
    import labels as _labels
    _labels.set_runtime_tables(None)
    # --- р50: авторы (synthetic + модель из model_usage); сортировка ---
    print("р50: авторы (synthetic / model_usage) / _iso_ts")
    import zcode_export as ze
    import autoclaw_export as ec
    import textfmt
    import headerkit
    from app import _iso_ts
    check("р50: харнесс = «ZCode» в трёх языках, нет «Система»",
          ze.LABELS["1"]["exp_zc_system"] == "ZCode"
          and ze.LABELS["2"]["exp_zc_system"] == "ZCode"
          and ze.LABELS["3"]["exp_zc_system"] == "ZCode"
          and ze.LABELS["1"]["exp_llm_unknown"] == "LLM")
    check("р64 (E5a): model_label — workflow-агент = «· Субагент»",
          ze.model_label("GLM-5.3", "max", "zcode-workflow", lang="1")
          == "GLM-5.3 Max · Субагент",
          ze.model_label("GLM-5.3", "max", "zcode-workflow", lang="1"))
    check("р50: model_label — GUI-стиль, субагент, фолбэк LLM",
          ze.model_label("GLM-5.3-Flash", "max", "zcode-agent", lang="1")
          == "GLM-5.3-Flash Max"
          and ze.model_label("GLM-5.3-Flash", "high", "zcode-Explore",
                             lang="1") == "GLM-5.3-Flash High · Explore"
          and ze.model_label(None, None, None, lang="1") == "LLM")
    check("р50: ac_model_label — Auto/Auto-Fast/GLM/фолбэк",
          ec.ac_model_label({"model": "zai_auto"}, lang="1") == "Auto"
          and ec.ac_model_label({"model": "zai_auto-fast"}, lang="1") == "Auto-Fast"
          and ec.ac_model_label({"model": "zai_glm-5.3-flash"}, lang="1")
          == "GLM-5.3-Flash"
          and ec.ac_model_label({"model": "zaicoding_glm-5.3"}, lang="1") == "GLM-5.3"
          and ec.ac_model_label(None, lang="1") == "LLM"
          and ec.ac_model_label("", lang="1") == "LLM")
    # карточка 7 копилки (2.19b): zai_glm-x-preview — «GLM-5.4», как в
    # каталоге моделей самого AutoClaw; и строкой, и словарём
    check("2.5: ac_model_label — zai_glm-x-preview = «GLM-5.4»",
          ec.ac_model_label({"model": "zai_glm-x-preview"}, lang="1") == "GLM-5.4"
          and ec.ac_model_label("zai_glm-x-preview", lang="1") == "GLM-5.4",
          f"{ec.ac_model_label({'model': 'zai_glm-x-preview'}, lang="1")} / "
          f"{ec.ac_model_label('zai_glm-x-preview', lang="1")}")
    # минибаза: synthetic=true → ход-харнесс «ZCode»; человек → «Вы»;
    # ответ — модель из model_usage; без строки → «LLM»
    # bug41: одна временная папка с префиксом z5_ на весь блок (базы и
    # папки экспорта — её подкаталоги); соединения закрыть до уборки,
    # уборка — в finally (прежде утекало 4 папки tmp* за прогон)
    TMP_UNIT = Path(tempfile.mkdtemp(prefix="z5_units_mini_"))
    mc = mc2 = zcon = zcon2 = None
    try:
        mini = TMP_UNIT / "mini50.sqlite"
        mc = sqlite3.connect(mini)
        mc.executescript("""
        create table session (id text primary key, title text, directory text,
            time_created int, time_updated int, time_deleted int,
            time_archived int, task_type text, parent_id text,
            version text);
        create table message (id text primary key, session_id text,
            sequence int, data text, time_created int);
        create table part (message_id text, sequence int, data text);
        create table session_purge (session_id text primary key, state text);
        create table model_usage (id text primary key, session_id text,
            input_tokens int, started_at int, assistant_message_id text,
            model_id text, variant text, agent text, duration_ms int);
        """)
        mc.execute("insert into session values ('s1','минибаза','C:/x',1,2,"
                   "null,null,'interactive',null,'9.9.9-rc')")
        mc.executemany("insert into message values (?,?,?,?,?)", [
            ("h1", "s1", 1, json.dumps({"role": "user"}), 1),
            ("a1", "s1", 2, json.dumps({"role": "assistant"}), 2),
            ("sys1", "s1", 3, json.dumps({"role": "user", "synthetic": True,
                                          "visibility": "model-only"}), 3),
            ("hm1", "s1", 4, json.dumps({"role": "user",
                                         "visibility": "model-only"}), 4),
            ("a2", "s1", 5, json.dumps({"role": "assistant"}), 5),
        ])
        mc.executemany("insert into part values (?,?,?)", [
            ("h1", 1, json.dumps({"type": "text", "text": "ЧЕЛОВЕК-МАРК"})),
            ("a1", 1, json.dumps({"type": "text", "text": "ОТВЕТ-МАРК"})),
            ("sys1", 1, json.dumps({"type": "text", "text":
                "You are powered by the model named x."})),
            ("hm1", 1, json.dumps({"type": "text", "text":
                "ЧЕЛОВЕК-MODEL-ONLY-МАРК"})),
            ("a2", 1, json.dumps({"type": "text", "text": "ОТВЕТ-2-МАРК"})),
        ])
        mc.executemany("insert into model_usage values (?,?,?,?,?,?,?,?,?)", [
            # только a1 задокументирован — a2 остаётся без модели → «LLM»
            ("mu1", "s1", 5000, 20, "a1", "GLM-5.3-Flash", "max", "zcode-agent", 2130),
        ])
        mc.commit()
        zc = adapter_for("zcode")
        zcon = zc.open(mini)
        turns = ze.build_turns(zcon, "s1", ctx_mode=True, lang="1")
        check("р50: три user-хода в ctx-режиме", len(turns) == 3, str(len(turns)))
        # п.1.3 (2.17b): ходы — записи backend/turns.py, поля атрибутами
        import turns as turns_mod
        check("п.1.3: build_turns ZCode отдаёт записи ZcTurn",
              isinstance(turns[0], turns_mod.ZcTurn)
              and turns[0].request == "ЧЕЛОВЕК-МАРК"
              and turns[0].answers[0].text == "ОТВЕТ-МАРК"
              and turns[0].answers[0].at == 2,
              f"{type(turns[0]).__name__}: {getattr(turns[0], 'request', '?')!r}")
        check("р50: человек — system=False; synthetic=true — system=True",
              turns[0].system is False and turns[1].system is True
              and turns[2].system is False)
        check("р50: модель ответа привязана к assistant-сообщению",
              turns[0].model == "GLM-5.3-Flash Max"
              and turns[2].model == "LLM",
              f"{turns[0].model!r} / {turns[2].model!r}")
        ctx_opt = ExportOptions(fmt="txt", lang="1", context_view=True)
        res = zc.export_chat(zcon, "s1", TMP_UNIT / "out_ctx", ctx_opt)
        body = Path(res["path"]).read_text(encoding="utf-8-sig")
        check("р50: подписи ZCODE (харнесс)/ВЫ×2/GLM-5.3-Flash Max/LLM в txt",
              body.count("ZCODE") == 1 and body.count("ВЫ") == 2
              and "GLM-5.3-Flash Max" in body and "LLM" in body
              and "СИСТЕМА" not in body
              and "ЧЕЛОВЕК-MODEL-ONLY-МАРК" in body, body[:400])
        # р51: шапка — харнесс с версией из session.version;
        # р81 (п.1): подпись «Харнесс-ядро» (версия встроенного ядра, не приложения)
        check("р51/р81: шапка «Харнесс-ядро: ZCode 9.9.9-rc» в txt",
              "Харнесс-ядро: ZCode 9.9.9-rc" in body, body[:200])
        check("р81 (п.2): «Сообщений: N / M (вопросы/ответы)»",
              "(вопросы/ответы)" in body, body[:200])
        check("р49: _iso_ts парсит ISO с Z и возвращает возрастающую величину",
              _iso_ts("2026-01-01T10:00:00Z") < _iso_ts("2026-01-05T10:00:00Z"))
        check("р49: _iso_ts пустое/битое → 0.0",
              _iso_ts("") == 0.0 and _iso_ts("мусор") == 0.0 and _iso_ts(None) == 0.0)

        # --- 2.21b (шаг 6): сводка сжатия не считается ходом ---
        # фикстура с частью сжатия: старый ход (до границы), сообщение-сводка,
        # два настоящих хода с ответами. Экспорт в режиме «Только актуальный
        # контекст»: номер получают только настоящие ходы («1.»), ход-сводка
        # номера не имеет и в счёт не входит; в JSON index настоящих ходов —
        # с 1, у сводки null (ключ на своём месте).
        print("2.21b (шаг 6): сводка сжатия без номера в md/txt/json")
        mini2 = TMP_UNIT / "mini_compact.sqlite"
        mc2 = sqlite3.connect(mini2)
        mc2.executescript("""
        create table session (id text primary key, title text, directory text,
            time_created int, time_updated int, time_deleted int,
            time_archived int, task_type text, parent_id text,
            version text);
        create table message (id text primary key, session_id text,
            sequence int, data text, time_created int);
        create table part (message_id text, sequence int, data text);
        create table session_purge (session_id text primary key, state text);
        create table model_usage (id text primary key, session_id text,
            input_tokens int, started_at int, assistant_message_id text,
            model_id text, variant text, agent text, duration_ms int);
        """)
        mc2.execute("insert into session values ('s1','сжатие','C:/x',1,9,"
                    "null,null,'interactive',null,'9.9.9-rc')")
        mc2.executemany("insert into message values (?,?,?,?,?)", [
            ("m_old", "s1", 1, json.dumps({"role": "user"}), 1),
            ("m_sum", "s1", 2, json.dumps({"role": "user"}), 2),
            ("m_new1", "s1", 3, json.dumps({"role": "user"}), 3),
            ("a_new1", "s1", 4, json.dumps({"role": "assistant"}), 4),
            ("m_new2", "s1", 5, json.dumps({"role": "user"}), 5),
            ("a_new2", "s1", 6, json.dumps({"role": "assistant"}), 6),
        ])
        mc2.executemany("insert into part values (?,?,?)", [
            ("m_old", 1, json.dumps({"type": "text", "text": "СТАРЫЙ-ХОД"})),
            ("m_sum", 1, json.dumps({"type": "text", "text": "СВОДКА-ТЕКСТ"})),
            # часть сжатия: хвост — с m_new1; сводка — сообщение m_sum
            ("m_sum", 2, json.dumps({"type": "compaction",
                                     "tail_start_id": "m_new1",
                                     "summaryMessageId": "m_sum",
                                     "preCompactTokenCount": 12345})),
            ("m_new1", 1, json.dumps({"type": "text", "text": "НОВЫЙ-ХОД-ОДИН"})),
            ("a_new1", 1, json.dumps({"type": "text", "text": "ОТВЕТ-ОДИН"})),
            ("m_new2", 1, json.dumps({"type": "text", "text": "НОВЫЙ-ХОД-ДВА"})),
            ("a_new2", 1, json.dumps({"type": "text", "text": "ОТВЕТ-ДВА"})),
        ])
        mc2.commit()
        zc2 = adapter_for("zcode")
        zcon2 = zc2.open(mini2)
        turns2 = ze.build_turns(zcon2, "s1", ctx_mode=True, lang="1")
        check("шаг 6: сводка + два настоящих хода в ctx-режиме",
              len(turns2) == 3
              and turns2[0].summary_history
              and turns2[0].request == "СВОДКА-ТЕКСТ"
              and not turns2[1].summary_history
              and turns2[1].compaction_before
              and turns2[1].request == "НОВЫЙ-ХОД-ОДИН",
              str([(t.summary_history, t.request) for t in turns2]))
        out2 = TMP_UNIT / "out_compact"
        md_opt = ExportOptions(fmt="md", lang="1", context_view=True)
        res_md = zc2.export_chat(zcon2, "s1", out2, md_opt)
        md_body = Path(res_md["path"]).read_text(encoding="utf-8-sig")
        check("шаг 6 (md): первый настоящий ход — «### 1. Вы», сводка без номера",
              "### 1. Вы —" in md_body and "### 2. Вы —" in md_body
              and "### 3." not in md_body
              and "### ⟪Сводка уплотнённой истории⟫" in md_body,
              "\n".join(md_body.splitlines()[:14]))
        txt_opt = ExportOptions(fmt="txt", lang="1", context_view=True)
        res_txt = zc2.export_chat(zcon2, "s1", out2, txt_opt)
        txt_body = Path(res_txt["path"]).read_text(encoding="utf-8-sig")
        check("шаг 6 (txt): первый настоящий ход — «[1]», сводка без номера",
              "[1] ВЫ —" in txt_body and "[2] ВЫ —" in txt_body
              and "[3]" not in txt_body
              and "⟪СВОДКА УПЛОТНЁННОЙ ИСТОРИИ⟫" in txt_body.upper(),
              "\n".join(txt_body.splitlines()[:14]))
        json_opt = ExportOptions(fmt="json", lang="1", context_view=True)
        res_json = zc2.export_chat(zcon2, "s1", out2, json_opt)
        payload = json.loads(Path(res_json["path"]).read_text(encoding="utf-8-sig"))
        idx = [(t["summary_history"], t["index"], t["request"]["text"])
               for t in payload["turns"]]
        check("шаг 6 (json): настоящие ходы с 1, у сводки index=null",
              idx == [(True, None, "СВОДКА-ТЕКСТ"),
                      (False, 1, "НОВЫЙ-ХОД-ОДИН"),
                      (False, 2, "НОВЫЙ-ХОД-ДВА")], str(idx))
        check("шаг 6 (json): ключ index первый в записи хода",
              all(list(t.keys())[0] == "index" for t in payload["turns"]))
    finally:
        if zcon is not None:
            zc.close(zcon)
        if zcon2 is not None:
            zc2.close(zcon2)
        if mc is not None:
            mc.close()
        if mc2 is not None:
            mc2.close()
        shutil.rmtree(TMP_UNIT, ignore_errors=True)

    # --- 2.21b (шаг 7): вызов инструмента обрезается тем же полем ---
    # Закрепление существующего поведения (работает с р63 в обоих движках,
    # текстfmt.clip вокруг json.dumps(tool.input) тем же лимитом, что у
    # результата; код шаг не меняет — красной до правки нет): вызов
    # длиннее лимита обрезается до лимита с припиской об обрезке — md
    # и txt, оба движка, три языка. В JSON вызов — данные без обрезки
    # (session_payload), так и оставлено.
    print("2.21b (шаг 7): вызов инструмента обрезается тем же лимитом")
    import autoclaw_export as ec
    import textfmt
    from functools import partial
    from turns import ToolCall, Turn, ZcToolCall, ZcTurn
    big_input = {"cmd": "ЗАПРОС" * 30, "tail": "ХВОСТ-ЗА-ЛИМИТОМ"}
    full = json.dumps(big_input, ensure_ascii=False, indent=2)
    note_frag = {"1": "обрезано", "2": "truncated", "3": "已截断"}
    for lang in ("1", "2", "3"):
        clipped = textfmt.clip(full, 100, lang)
        ac_tool = ToolCall(name="t", input=big_input, output="КОРОТКИЙ")
        zc_tool = ZcToolCall(name="t", status="ok", input=big_input,
                             output="КОРОТКИЙ")
        # в txt вызов печатается с отступом «  » у каждой строки
        variants = {
            "ac md": (ec.render_tool(ac_tool, 100, lang=lang), clipped),
            "ac txt": ("\n".join(ec._txt_tools_block(
                Turn(tools=[ac_tool]), 100, partial(ec.t, lang=lang),
                lang=lang)), "  " + clipped.replace("\n", "\n  ")),
            "zc md": (ze.render_tool_md(zc_tool, 100, lang=lang), clipped),
            "zc txt": ("\n".join(ze._txt_tools_block(
                ZcTurn(tools=[zc_tool]), 100, partial(ze.t, lang=lang),
                lang=lang)), "  " + clipped.replace("\n", "\n  ")),
        }
        for mark, (block, frag) in variants.items():
            check(f"шаг 7 ({lang}, {mark}): вызов — первые {100} литер, "
                  f"приписка об обрезке, хвост за лимитом не печатается",
                  frag in block
                  and clipped.startswith(full[:100])
                  and note_frag[lang] in clipped
                  and block.count(note_frag[lang]) == 1
                  and "ХВОСТ-ЗА-ЛИМИТОМ" not in block,
                  clipped[-80:])

    # --- р62: форматтеры времени/токенов, fence txt, подчёркивания ---
    print("р62: форматтеры (я2/я5), fence txt (я9), underline (я3)")
    # с 2.16b (п.1.4-г) обёртки AutoClaw, с 2.17b — и ZCode
    # (fmt_duration/fmt_num/n_tokens) удалены из движков — textfmt
    # напрямую с языком; fmt_pct осталась (от языка не зависит)
    check("р62 (я5): fmt_duration — 0.8 сек / 15 сек / 1 мин / "
          "2 мин 12 сек / 1 час 5 мин",
          textfmt.fmt_duration(0.84, "1") == "0.8 сек"
          and textfmt.fmt_duration(14.6, "1") == "15 сек"
          and textfmt.fmt_duration(60, "1") == "1 мин"
          and textfmt.fmt_duration(132, "1") == "2 мин 12 сек"
          and textfmt.fmt_duration(3900, "1") == "1 час 5 мин"
          and textfmt.fmt_duration(None, "1") == "",
          str([textfmt.fmt_duration(x, "1")
               for x in (0.84, 14.6, 60, 132, 3900)]))
    check("р62 (я5): en — sec/min/hour",
          textfmt.fmt_duration(14.6, "2") == "15 sec")
    check("р62 (я2): fmt_num/fmt_window/fmt_compact_k/fmt_pct",
          textfmt.fmt_num(16161, "1") == "16 161"
          and textfmt.fmt_window(1048576, "1") == "1М"
          and textfmt.fmt_window(524288, "1") == "512К"
          and textfmt.fmt_compact_k(811622, "1") == "812 К"
          and textfmt.fmt_compact_k(635494, "1") == "635 К"
          and ec.fmt_pct(16161, 1048576) == "1.5%"
          and ec.fmt_pct(811622, 1048576) == "77%",
          str((textfmt.fmt_num(16161, "1"), textfmt.fmt_window(1048576, "1"),
               textfmt.fmt_compact_k(811622, "1"),
               ec.fmt_pct(16161, 1048576))))
    check("р62 (я2): n_tokens — падежи 1/3/5/7 токен…",
          textfmt.n_tokens(1, "1") == "1 токен"
          and textfmt.n_tokens(32362, "1") == "32 362 токена"
          and textfmt.n_tokens(255507, "1") == "255 507 токенов",
          str((textfmt.n_tokens(1, "1"), textfmt.n_tokens(32362, "1"),
               textfmt.n_tokens(255507, "1"))))
    lines62 = ec.token_header_lines({"context": 16161, "window": 1048576,
                                     "compact": 811622, "total_spent": 32362},
                                    lang="1")
    check("р62 (я2): token_header_lines — 3 строки формата владельца",
          lines62 == ["Контекст чата: 16 161 из 1М (1.5%)",
                      "Автосжатие при: 812 К (77%)",
                      "Всего израсходовано: 32 362 токена"],
          str(lines62))
    check("р62 (я2): token_header_lines — пусто/нет данных",
          ec.token_header_lines(None, lang="1") == []
          and ec.token_header_lines({"context": None}, lang="1") == []
          # р81 (п.3): «токенов» всегда; % — только по карте моделей
          # (2.17b: язык — параметр lang)
          and ze.token_header_lines({"context": 5}, lang="1") ==
          ["Контекст чата: 5 токенов"]
          and ze.token_header_lines({"context": 28019,
                                     "model": "GLM-5.3"}, lang="1") ==
          ["Контекст чата: 28 019 токенов (2.8%/1М)"]
          and ze.token_header_lines({"context": 28019,
                                     "model": "GLM-4"}, lang="1") ==
          ["Контекст чата: 28 019 токенов"],
          str(ze.token_header_lines({"context": 28019,
                                     "model": "GLM-5.3"}, lang="1")))
    fence_in = ("до\n\n```python\ndef f():\n    # комм\n"
                "    return '```x'\n```\n\nпосле")
    out62 = textfmt.md_to_text(fence_in)
    check("р62 (я9): md_to_text — «python { … }», код нетронут",
          out62 == "до\n\npython\n{\ndef f():\n    # комм\n"
          "    return '```x'\n}\n\nпосле"
          and textfmt.md_to_text(fence_in) == out62,
          out62)
    check("р62 (я9): md_to_text — fence без языка",
          textfmt.md_to_text("```\nкод\n```") == "{\nкод\n}",
          textfmt.md_to_text("```\nкод\n```"))
    check("р62 (я3): underline — длина ровно в строку",
          textfmt.underline("[1] ВЫ — 20.11.2026 13:51")
          == "-" * len("[1] ВЫ — 20.11.2026 13:51") + "\n")
    # раунд 2.04b: адреса переведены на headerkit; сравнение движков
    # (ze и ec) оставлено как было — с 2.03b функция у них одна
    check("р63 (я1/я2): exporter_header — пустая строка + txt-рамка",
          headerkit.exporter_header("md", "1.58 RC")
          == "\nZ.ai Chats Exporter by Vadim R.M. ver. 1.58 RC — "
             "[https://www.vmgames.com](https://www.vmgames.com)\n"
          and headerkit.exporter_header("txt", "1.58 RC")
          == "\n" + "-" * 71 + "\nZ.ai Chats Exporter by Vadim R.M."
             " ver. 1.58 RC  https://www.vmgames.com\n" + "-" * 71 + "\n"
          and headerkit.exporter_header("md", "") == ""
          and headerkit.exporter_header("txt", "1.58 RC") ==
          headerkit.exporter_header("txt", "1.58 RC"),
          repr(headerkit.exporter_header("txt", "1.58 RC")))
    check("р63 (я2): exporter_footer txt — рамка из черт",
          headerkit.exporter_footer("txt", "1.58 RC")
          == headerkit.exporter_header("txt", "1.58 RC")
          and headerkit.exporter_footer("md", "1.58 RC").endswith(
              "[https://www.vmgames.com](https://www.vmgames.com)\n"),
          repr(headerkit.exporter_footer("txt", "1.58 RC")))
    # р63 (я7): сценарии повреждения конфига (владелец: «сам проверь»)
    base_cfg = copy.deepcopy(config.DEFAULTS)
    check("р63 (я7): validate — валидный конфиг = True",
          config.validate(base_cfg) is True)
    bad = copy.deepcopy(base_cfg)
    bad["_version"] = 5
    check("р63 (я7): _version 5 → повреждён", config.validate(bad) is False)
    bad = copy.deepcopy(base_cfg)
    del bad["options"]["md"]["narration"]
    check("р63 (я7): удалён ключ narration → повреждён",
          config.validate(bad) is False)
    bad = copy.deepcopy(base_cfg)
    bad["options"]["md"]["nar"] = False
    check("р63 (я7): «nar» вместо «narration» → повреждён",
          config.validate(bad) is False)
    bad = copy.deepcopy(base_cfg)
    bad["extra_key"] = 1
    check("р63 (я7): лишний ключ → повреждён", config.validate(bad) is False)
    bad = copy.deepcopy(base_cfg)
    bad["tool_limit"] = "1000"
    check("р63 (я7): тип не тот (tool_limit строкой) → повреждён",
          config.validate(bad) is False)
    bad = copy.deepcopy(base_cfg)
    bad["single_file"] = "yes"
    check("р63 (я7): single_file строкой → повреждён",
          config.validate(bad) is False)
    check("р63 (я7): мусор (не словарь) → повреждён",
          config.validate([1, 2]) is False and config.validate("x") is False)

    print("-" * 60)
    print(f"Итого: PASS={PASS_COUNT}, FAIL={FAIL_COUNT}")
    for line in FAILURES:
        print(f"  провал: {line}")
    return 1 if FAIL_COUNT else 0


if __name__ == "__main__":
    sys.exit(main())

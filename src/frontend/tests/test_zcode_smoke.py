# -*- coding: utf-8 -*-
"""Смоук-тесты адаптера ZCode (backend/zcode_export.py, раунд 19).

Запуск из корня репозитория:  python frontend\\tests\\test_zcode_smoke.py

Адаптер вызывается напрямую (без subprocess — CLI больше нет).
Читает реальную базу ZCode (~/.zcode/cli/db/db.sqlite) ТОЛЬКО на чтение;
при блокировке адаптер сам читает временную копию. Все создаваемые файлы —
только в frontend/tests/_tmp/zcode_smoke. Проверка Z3 (чистота txt от
markdown) — на синтетической базе-фикстуре (make_fixture_db, bug14,
исправлено в 2.13b), а не на первом чате живой базы.
"""
from __future__ import annotations

import glob
import os
import shutil
import sys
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
sys.path.insert(0, str(ROOT / "backend"))

from adapter import AdapterError, ExportOptions, adapter_for  # noqa: E402

TMP = Path(__file__).resolve().parent / "_tmp" / "zcode_smoke"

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


def make_fixture_db(path: Path) -> None:
    """Синтетическая база ZCode для Z3 (bug14, исправлено в 2.13b): одна
    сессия «z3fix» с заранее заданным текстом — блок кода с языком
    (```python), строка текста, начинающаяся с «```» и длиннее двух слов
    (ломала старую проверку на живой базе), inline-код и жирный шрифт.
    Проверка Z3 получает детерминированный корпус вместо первого чата
    ЖИВОЙ базы владельца (самоссылка: содержимое сессии агента менялось
    по ходу работы)."""
    import json
    import sqlite3
    con = sqlite3.connect(path)
    con.executescript("""
        create table session (id text primary key, title text, directory text,
            time_created int, time_updated int, time_deleted int,
            time_archived int, task_type text, parent_id text, version text);
        create table message (id text primary key, session_id text,
            sequence int, data text, time_created int);
        create table part (message_id text, sequence int, data text);
        create table session_purge (session_id text primary key, state text);
        create table model_usage (id text primary key, session_id text,
            input_tokens int, started_at int, assistant_message_id text,
            model_id text, variant text, agent text, duration_ms int);
    """)
    con.execute("insert into session values ('z3fix','Z3 фикс','C:/z3fix',"
                "1,2,null,null,'interactive',null,'9.9.9')")
    con.executemany("insert into message values (?,?,?,?,?)", [
        ("m1", "z3fix", 1, json.dumps({"role": "user"}), 1),
        ("m2", "z3fix", 2, json.dumps({"role": "assistant"}), 2),
    ])
    con.executemany("insert into part values (?,?,?)", [
        ("m1", 1, json.dumps({"type": "text", "text":
            "проверка Z3\n```python\nx = 1\n```\n"
            "```json``` с надписью — три слова после решёток\nконец"})),
        ("m2", 1, json.dumps({"type": "text", "text":
            "Ответ с **жирным** и `кодом`"})),
    ])
    con.commit()
    con.close()


def main() -> int:
    """Смоук ZCode: экспорт всех форматов из живой базы во временную
    папку и проверки содержимого; код 0 — зелёный (итог — в выводе)."""
    db = Path.home() / ".zcode" / "cli" / "db" / "db.sqlite"
    print(f"База: {db}")
    shutil.rmtree(TMP, ignore_errors=True)
    TMP.mkdir(parents=True, exist_ok=True)

    ad = adapter_for("zcode")

    # --- Z1: список диалогов ---
    print("Z1. list_chats")
    rows: list = []
    try:
        con = ad.open(db)
        rows = ad.list_chats(con)
        check("Z1 список непустой", isinstance(rows, list) and len(rows) > 0,
              f"len={len(rows)}")
    except AdapterError as exc:
        check("Z1 список непустой", False, exc.message)
    if rows:
        expected = {"id", "title", "directory", "created_at", "updated_at",
                    "created_local", "updated_local", "requests"}
        check("Z1 поля строки (включая directory)", expected <= set(rows[0]),
              f"нет: {expected - set(rows[0])}")
        check("Z1 нет subagent_child-сессий (Я7/р37)",
              all((r.get("type") or "") != "subagent_child" for r in rows))
        actor_rows = [r for r in rows
                      if "subagent" in (r.get("title") or "").lower()]
        if actor_rows:
            check("Z1c: workflow_child скрыты, метка wfchld (р26/37)",
                  all(r.get("hidden") and r.get("type") == "wfchld"
                      for r in actor_rows),
                  str(len(actor_rows)))
        else:
            print("      (workflow-чатов в базе нет — Z1c пропущен)")
        check("Z1 кириллица без искажений (U+FFFD)",
              "\ufffd" not in "".join(r.get("title") or "" for r in rows[:5]))

    # --- Z1b: открытие несуществующего файла ---
    print("Z1b. open <нет такого файла>")
    try:
        ad.open(TMP / "нет-такой-базы.sqlite")
        check("Z1b AdapterError «файл не найден»", False, "исключения не было")
    except AdapterError as exc:
        check("Z1b AdapterError «файл не найден»", "не найден" in exc.message,
              exc.message)

    if not rows:
        print("База ZCode недоступна — дальнейшие тесты невозможны.")
        return finish()

    dialog_id = rows[0]["id"]

    # --- Z2: экспорт md по умолчанию (BOM) ---
    print("Z2. export_chat md")
    out_md = TMP / "one"
    res = ad.export_chat(con, dialog_id, out_md, ExportOptions(fmt="md"))
    path = Path(res["path"])
    check("Z2 {path, requests}", path.is_file() and res.get("requests", 0) >= 1,
          f"res={res}")
    check("Z2 файл не пуст", path.stat().st_size > 0)
    check("Z2 md с BOM", path.read_bytes()[:3] == b"\xef\xbb\xbf")
    if path.is_file():
        text = path.read_text(encoding="utf-8-sig")
        # р50: секция ответа подписана моделью («### GLM-5.3-Flash Max») —
        # проверяем структуру, конкретная модель зависит от базы
        check("Z2 заголовок и роли", text.startswith("# ")
              and "## 1. Вы" in text and "### " in text)

    # --- Z3: txt + en + narration на синтетической фикстуре (bug14, 2.13b:
    # раньше — первый чат ЖИВОЙ базы, проверка была дата-зависимой) ---
    print("Z3. export_chat txt /lang en /narration (фикстура №14)")
    fix_db = TMP / "z3_fixture.sqlite"
    make_fixture_db(fix_db)
    fix_con = ad.open(fix_db)
    out_txt = TMP / "one_en"
    ad.export_chat(fix_con, "z3fix", out_txt,
                   ExportOptions(fmt="txt", lang="2", narration=True))
    ad.close(fix_con)
    files_txt = sorted(out_txt.rglob("ZC-*.txt"))
    check("Z3 файл txt создан (папка проекта)", len(files_txt) == 1,
          str([p.name for p in files_txt]))
    if files_txt:
        text = files_txt[0].read_text(encoding="utf-8-sig")
        check("Z3 подписи en", "Session" in text and "YOU" in text)
        # р60 (я5): fence-заголовки ```язык в txt СОХРАНЯЮТСЯ (владелец:
        # «в txt нет надписи python»); («**» может быть — степень формул)
        check("Z3 txt: fence-строки только с языком, не текст (р60)",
              all(not line.strip().startswith("```")
                  or len(line.strip().split()) <= 2
                      for line in text.splitlines()))
        # чистота от markdown (Я8) на фиксированном корпусе: в тексте были
        # блок ```python, строка «```json``` …» и inline-код — в txt не
        # остаётся ни одной обратной кавычки; язык блока — отдельной строкой
        check("Z3 txt: обратных кавычек нет (чистота от markdown)",
              "`" not in text, text[:200])
        check("Z3 txt: блок кода — язык строкой, код в { }, текст на месте",
              "\npython\n{\nx = 1\n}" in text and "конец" in text,
              text[:300])

    # --- Z4: tools в txt (ER-4) ---
    print("Z4. export_chat txt /tools")
    out_txt_t = TMP / "one_tools"
    ad.export_chat(con, dialog_id, out_txt_t,
                   ExportOptions(fmt="txt", tools=True))
    files_tt = sorted(out_txt_t.rglob("ZC-*.txt"))
    check("Z4 файл txt создан", len(files_tt) == 1)
    if files_tt:
        check("Z4 блок инструментов", "🔧" in files_tt[0].read_text(encoding="utf-8-sig"))

    # --- Z5: json без BOM, структура turns ---
    print("Z5. export_chat json /tools")
    out_json = TMP / "one_json"
    ad.export_chat(con, dialog_id, out_json,
                   ExportOptions(fmt="json", tools=True))
    files_json = sorted(out_json.rglob("ZC-*.json"))
    check("Z5 файл json создан", len(files_json) == 1)
    if files_json:
        check("Z5 json без BOM", files_json[0].read_bytes()[:3] != b"\xef\xbb\xbf")
        payload = json_loads(files_json[0])
        turn_keys = set(payload.get("turns", [{}])[0]) if payload.get("turns") else set()
        check("Z5 turns с tools/narration",
              {"request", "answers", "tools", "narration"} <= turn_keys,
              f"keys={sorted(turn_keys)}")
        any_tools = any(t["tools"] for t in payload.get("turns", []))
        check("Z5 инструменты попали в json (в этом чате)", any_tools)

    # --- Z6: bom=False — только выбранный формат без BOM ---
    print("Z6. bom=False")
    nb = TMP / "bomless"
    ad.export_chat(con, dialog_id, nb, ExportOptions(fmt="md", bom=False))
    files_nb = sorted(nb.rglob("ZC-*.md"))
    check("Z6 md без BOM", files_nb
          and files_nb[0].read_bytes()[:3] != b"\xef\xbb\xbf")

    # --- Z7: суффикс (1) при повторном экспорте ---
    print("Z7. повторный экспорт -> суффикс (1)")
    first = Path(ad.export_chat(con, dialog_id, TMP / "twice",
                                ExportOptions(fmt="md"))["path"])
    second = Path(ad.export_chat(con, dialog_id, TMP / "twice",
                                 ExportOptions(fmt="md"))["path"])
    check("Z7 имя с (1)", second.stem.endswith(" (1)"), second.name)
    check("Z7 исходный файл не перезаписан",
          first.read_bytes()[:3] == b"\xef\xbb\xbf")

    # --- Z8: несуществующий диалог -> AdapterError ---
    print("Z8. export_chat <несуществующий>")
    try:
        ad.export_chat(con, "zzz-net-takogo", TMP / "nope", ExportOptions())
        check("Z8 AdapterError с message", False, "исключения не было")
    except AdapterError as exc:
        check("Z8 AdapterError с message", bool(exc.message.strip()), exc.message)

    # --- Z9: чужая база (AutoClaw runtime.sqlite) -> понятная ошибка ---
    print("Z9. open <AutoClaw runtime.sqlite>")
    appdata = os.environ.get("APPDATA", "")
    ac_candidates = glob.glob(os.path.join(
        appdata, "AutoClaw*", "accounts", "*", "runtime", "runtime.sqlite"))
    if ac_candidates:
        try:
            ad.open(ac_candidates[0])
            check("Z9 AdapterError «не база ZCode»", False, "исключения не было")
        except AdapterError as exc:
            check("Z9 AdapterError «не база ZCode»",
                  "не база ZCode" in exc.message, exc.message)
    else:
        print("      (AutoClaw runtime.sqlite не найден — Z9 пропущен)")

    # --- Z10: папки проектов (Я6): файл в субпапке последнего компонента directory ---
    print("Z10. папка проекта (Я6)")
    with_dir = next((r for r in rows if r.get("project")), None)
    if with_dir is not None:
        out_proj = TMP / "project"
        res_p = ad.export_chat(con, with_dir["id"], out_proj, ExportOptions(fmt="md"))
        ppath = Path(res_p["path"])
        import filekit
        # имя папки — после очистки недопустимых в имени знаков (в живой
        # базе владельца имя проекта бывает с путём и двоеточием)
        expected_leaf = filekit.safe_filename(with_dir["project"])
        check("Z10 файл в папке проекта — по ИМЕНИ проекта (р30)",
              ppath.parent.name == expected_leaf,
              f"parent={ppath.parent.name}, ожидался={expected_leaf!r}")
    else:
        print("      (все диалоги без проекта — Z10 пропущен)")

    # --- Z11: всё в один файл (ER-2) ---
    print("Z11. export_single_file md")
    single_dir = TMP / "single"
    res = ad.export_single_file(con, single_dir, ExportOptions(fmt="md"))
    spath = Path(res["path"])
    check("Z11 один файл ZC-ALL-*.md",
          spath.is_file() and spath.name.startswith("ZC-ALL-"), str(res))
    check("Z11 sessions >= 1", res.get("sessions", 0) >= 1, str(res))
    # доделка 2.38rc: прогресс пака — hook после каждого чата
    import adapter
    pack_seen: list = []
    adapter.pack_hook = lambda done, total: pack_seen.append((done, total))
    try:
        res_p = ad.export_single_file(con, TMP / "single_progress",
                                      ExportOptions(fmt="md"))
    finally:
        adapter.pack_hook = None
    check("Z11 прогресс пака: событие на каждый чат, последнее (N, N)",
          bool(pack_seen) and len(pack_seen) == res_p["sessions"]
          and pack_seen[-1] == (res_p["sessions"], res_p["sessions"])
          and all(total == res_p["sessions"] for _, total in pack_seen),
          str(pack_seen[:5]))
    if spath.is_file():
        text = spath.read_text(encoding="utf-8-sig")
        check("Z11 несколько чатов внутри", text.count("## 1. Вы") >= 1)
        check("Z11 двойной разделитель --- (Я5)", "---\n---" in text)
        check("Z11 метка «Новый диалог» (Я5)",
              text.count("Новый диалог ") >= res.get("sessions", 10**9))

    # --- Z12: Tasks ZCode (directory внутри ~/.zcode/workspace) — без проекта (р25) ---
    task_rows = [r for r in rows
                 if r.get("directory")
                 and ".zcode" in r["directory"].replace("\\", "/").lower()]
    if task_rows:
        check("Z12: Tasks ZCode — без проекта, в корне (р25)",
              all(r.get("project") == "" for r in task_rows),
              str([(r["title"][:20], r.get("project")) for r in task_rows]))
    else:
        print("      (Tasks ZCode в базе нет — Z12 пропущен)")

    ad.close(con)
    return finish()


def json_loads(path: Path) -> dict:
    """Прочитать JSON-файл экспорта (utf-8)."""
    import json

    return json.loads(path.read_text(encoding="utf-8"))


def finish() -> int:
    print("-" * 60)
    print(f"Итого: PASS={PASS_COUNT}, FAIL={FAIL_COUNT}")
    for line in FAILURES:
        print(f"  провал: {line}")
    return 1 if FAIL_COUNT else 0


if __name__ == "__main__":
    sys.exit(main())

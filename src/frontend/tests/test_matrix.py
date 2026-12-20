# -*- coding: utf-8 -*-
"""Матричный тест комбинаций опций (раунд 27) на ФИКСТУРНЫХ базах.

Проверяет автоматизированно то, что раньше проверял владелец руками:
для каждого режима (AutoClaw/ZCode) × всех комбинаций опций
(tools/narration/all_files/bom — 16 с р81: no_files удалён; copy_files —
32 с 2.30b, WT26; 2.31b, WT24: флажок обрабатывают оба движка — папка
копий «<имя файла чата>.files», строки вложений с путём/пометкой) ×
4 форматов выполняется
экспорт одного известного чата и проверяются инварианты содержимого
(наличие/отсутствие блоков инструментов/реплик/файлов, BOM по-форматно).
2.30b (WT26): у html — свой набор флажков (своя колонка опций в окне):
при значениях, равных столбцу MD, выход байт-в-байт прежний (конвертер
от MD тех же опций); с другими значениями HTML следует своим флажкам.
Затем — инварианты списка чатов по фикстуре ZCode: проект, Tasks без
проекта, флаг субагентов (раунд 26), и паковки «в один файл».

Фикстуры — маленькие sqlite с той же схемой, которую читают адаптеры;
содержимое помечено маркерами (REQUEST-/ANSWER-/TOOLMARK-/NARRATION-/
ATTACH-/CRE-), поэтому утверждения точные. Реальные базы не используются.
Запуск: python frontend\\tests\\test_matrix.py
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path
from urllib.parse import unquote  # bug22: href решается как браузер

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

import html_export  # noqa: E402  (WT4 этап 2, 2.24b: html = конвертер от md)
import filekit  # noqa: E402  (2.31b, WT24: лимит размера копии)
from adapter import ExportOptions, adapter_for  # noqa: E402
import options_table  # noqa: E402  (п.1.1: флаги комбинаций — из таблицы)

PASS_COUNT = 0
FAIL_COUNT = 0
FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    """Зачёт одной проверки: PASS/FAIL в счётчики и вывод
    (detail — пояснение при провале)."""
    global PASS_COUNT, FAIL_COUNT
    if cond:
        PASS_COUNT += 1
    else:
        FAIL_COUNT += 1
        FAILURES.append(f"{name}: {detail}")
        print(f"  FAIL  {name} — {detail}")


def combo_check(name: str, issues: list[str]) -> None:
    """Зачёт комбинации: замечаний нет — PASS; иначе один FAIL с
    перечнем замечаний (накапливаются в FAILURES)."""
    global PASS_COUNT, FAIL_COUNT
    if issues:
        FAIL_COUNT += 1
        FAILURES.append(f"{name}: " + "; ".join(issues))
        print(f"  FAIL  {name} — {'; '.join(issues[:4])}")
    else:
        PASS_COUNT += 1


# ------------------------------------------------------------- фикстуры

def make_autoclaw_fixture(db: Path) -> None:
    """Синтетическая база AutoClaw (схема и заготовленные сессии/
    ходы/файлы) — вход матричного прогона."""
    con = sqlite3.connect(db)
    con.executescript("""
        create table work_sessions (
            session_id text primary key, title text, created_at text,
            updated_at text, deleted_at text, workspace_id text,
            archived_at text);
        create table work_workspaces (
            workspace_id text primary key, display_name text, is_default int);
        create table neutral_session_entries (
            session_id text, session_seq int, entry_type text,
            payload text, committed_at text);
        create table governed_tool_artifacts (
            artifact_id text primary key, session_id text, tool_call_id text,
            tool_id text, display_name text, source_path text,
            media_type text, byte_length int, created_at text,
            artifact_presentation text);
        create table work_runs (
            session_id text, status text, created_at text, usage_json text);
    """)
    con.execute("insert into work_workspaces values ('wsdef', '默认项目', 1)")
    con.execute("insert into work_workspaces values ('wsproj', 'Материнский проект', 0)")
    # три чата: не-дефолтный воркспейс, дефолтный, архивный (р48)
    con.execute("insert into work_sessions values ('fmain', 'Фикстура чат', "
                "'2026-01-01T10:00:00Z', '2026-01-02T10:00:00Z', NULL, "
                "'wsproj', NULL)")
    # 2.31b (WT24): чат с вложениями всех видов для копирования —
    # целый файл; файла нет; больше 10 МБ; совпадение имён; картинка
    con.execute("insert into work_sessions values ('fcopy', "
                "'Фикстура чат копия', "
                "'2026-01-07T10:00:00Z', '2026-01-07T10:01:00Z', NULL, "
                "'wsproj', NULL)")
    # р63 (я6): чат с повторами источника ответа
    con.execute("insert into work_sessions values ('frep', 'Фикстура повтор', "
                "'2026-01-06T10:00:00Z', '2026-01-06T10:02:00Z', NULL, "
                "'wsdef', NULL)")
    con.execute("insert into work_sessions values ('fdef', 'Фикстура дефолт', "
                "'2026-01-01T10:00:00Z', '2026-01-03T10:00:00Z', NULL, "
                "'wsdef', NULL)")
    con.execute("insert into work_sessions values ('farch', 'Фикстура архив', "
                "'2026-01-01T10:00:00Z', '2026-01-04T10:00:00Z', NULL, "
                "'wsproj', '2026-01-04T12:00:00Z')")
    # р49: удалённый чат AutoClaw (на базе владельца их 2)
    con.execute("insert into work_sessions values ('fdel', 'Фикстура удалён', "
                "'2026-01-01T10:00:00Z', '2026-01-05T10:00:00Z', "
                "'2026-01-05T11:00:00Z', 'wsproj', NULL)")
    entries = [
        ("fmain", 1, "request", json.dumps({"data": {
            "effectivePrompt": "REQUEST-MARK\nAttached workspace files\n"
                               "- ATTACH-NAME.txt: C:/x/ATTACH-NAME.txt "
                               "(text/plain, 10 bytes)"}}),
         "2026-01-02T10:00:00Z"),
        # 2.31b (WT24): вложения всех видов; пути — в папку фикстур
        ("fcopy", 1, "request", json.dumps({"data": {
            "effectivePrompt": "FCOPY-REQUEST-MARK\nAttached workspace files\n"
                               f"- COPY-OK.txt: {db.parent / 'ac_copy_ok.txt'} "
                               "(text/plain, 16 bytes)\n"
                               f"- COPY-MISSING.txt: "
                               f"{db.parent / 'ac_copy_missing.txt'} "
                               "(text/plain, 9 bytes)\n"
                               f"- COPY-BIG.bin: {db.parent / 'ac_copy_big.bin'} "
                               "(application/octet-stream, 10485761 bytes)\n"
                               f"- COPY-DUP.txt: {db.parent / 'ac_copy_dup1.txt'} "
                               "(text/plain, 13 bytes)\n"
                               f"- COPY-DUP.txt: {db.parent / 'ac_copy_dup2.txt'} "
                               "(text/plain, 14 bytes)\n"
                               f"- COPY-PIC.png: {db.parent / 'ac_copy_pic.png'} "
                               "(image/png, 8 bytes)"}}),
         "2026-01-07T10:00:00Z"),
        ("fcopy", 2, "answer", json.dumps({"data": {
            "text": "FCOPY-ANSWER-MARK"}}), "2026-01-07T10:01:00Z"),
        ("fmain", 2, "tool_call", json.dumps({"data": {
            "toolName": "TOOLMARK-tool", "toolCallId": "call1",
            "input": {"cmd": "x"}}}), "2026-01-02T10:00:01Z"),
        ("fmain", 3, "tool_result", json.dumps({"data": {
            "content": "TOOL-RESULT-MARK"}}), "2026-01-02T10:00:02Z"),
        ("fmain", 4, "assistant", json.dumps({"data": {"content": [
            {"type": "text", "text": "NARRATION-MARK"}]}}),
         "2026-01-02T10:00:03Z"),
        # р50: model в answer-данных → подпись «GLM-5.3-Flash»;
        # р61: usage.totalTokens → графа «Ток»
        ("fmain", 5, "answer", json.dumps({"data": {
            "text": "ANSWER-MARK",
            "model": {"model": "zai_glm-5.3-flash"},
            "usage": {"inputTokens": 13492, "outputTokens": 3407,
                      "totalTokens": 165507}}}),
         "2026-01-02T10:00:04Z"),
        ("fdef", 1, "request", json.dumps({"data": {
            "effectivePrompt": "DEF-REQUEST-MARK"}}), "2026-01-03T10:00:00Z"),
        # р50: роутер → «Auto» (как в GUI AutoClaw); р61: usage
        ("fdef", 2, "answer", json.dumps({"data": {
            "text": "DEF-ANSWER-MARK",
            "model": {"model": "zai_auto"},
            "usage": {"inputTokens": 500, "outputTokens": 60,
                      "totalTokens": 560}}}), "2026-01-03T10:00:01Z"),
        # р63 (я6): повторы источника — Auto, Auto (повтор), Flash
        ("frep", 1, "request", json.dumps({"data": {
            "effectivePrompt": "REP-REQ-1"}}), "2026-01-06T10:00:00Z"),
        ("frep", 2, "answer", json.dumps({"data": {
            "text": "REP-ANS-1", "model": {"model": "zai_auto"},
            "usage": {"totalTokens": 100}}}), "2026-01-06T10:00:01Z"),
        ("frep", 3, "request", json.dumps({"data": {
            "effectivePrompt": "REP-REQ-2"}}), "2026-01-06T10:01:00Z"),
        ("frep", 4, "answer", json.dumps({"data": {
            "text": "REP-ANS-2", "model": {"model": "zai_auto"},
            "usage": {"totalTokens": 100}}}), "2026-01-06T10:01:01Z"),
        ("frep", 5, "request", json.dumps({"data": {
            "effectivePrompt": "REP-REQ-3"}}), "2026-01-06T10:02:00Z"),
        ("frep", 6, "answer", json.dumps({"data": {
            "text": "REP-ANS-3", "model": {"model": "zai_glm-5.3-flash"},
            "usage": {"totalTokens": 100}}}), "2026-01-06T10:02:01Z"),
        # р64 (E1): два ответа ПОДРЯД в одном ходе — второй жирный
        ("frep", 7, "request", json.dumps({"data": {
            "effectivePrompt": "REP-REQ-4"}}), "2026-01-06T10:03:00Z"),
        ("frep", 8, "answer", json.dumps({"data": {
            "text": "REP-ANS-4", "model": {"model": "zai_auto"},
            "usage": {"totalTokens": 100}}}), "2026-01-06T10:03:01Z"),
        ("frep", 9, "answer", json.dumps({"data": {
            "text": "REP-ANS-5", "model": {"model": "zai_auto"},
            "usage": {"totalTokens": 100}}}), "2026-01-06T10:03:02Z"),
    ]
    con.executemany("insert into neutral_session_entries values (?,?,?,?,?)",
                    entries)
    # р62 (я2): work_runs.usage_json — источник «Ток»/строк шапки.
    # fmain: ход 1 без contextTokens (старые данные), ход 2 полный;
    # fdef: порог автосжатия кодинг-модели (635 К); fdel — без ходов;
    # fmain run со статусом stopped — игнорируется.
    con.executemany("insert into work_runs values (?,?,?,?)", [
        ("fmain", "completed", "2026-01-02T10:00:03Z",
         json.dumps({"totalTokens": 90000})),
        ("fmain", "stopped", "2026-01-02T10:00:03Z",
         json.dumps({"contextTokens": 1, "totalTokens": 777777})),
        ("fmain", "completed", "2026-01-02T10:00:04Z",
         json.dumps({"contextTokens": 16161, "windowTokens": 1048576,
                     "compactAtTokens": 811622, "totalTokens": 165507})),
        ("fdef", "completed", "2026-01-03T10:00:01Z",
         json.dumps({"contextTokens": 555, "windowTokens": 1048576,
                     "compactAtTokens": 635494, "totalTokens": 560})),
    ])
    con.executemany(
        "insert into governed_tool_artifacts values (?,?,?,?,?,?,?,?,?,?)", [
            ("a1", "fmain", "call1", "filesystem.deliver", "CRE-READY-MARK.txt",
             "CRE-READY-MARK.txt", "text/plain", 100,
             "2026-01-02T10:00:05Z", "card"),
            ("a2", "fmain", "call1", "filesystem.write", "CRE-SERVICE-MARK.txt",
             "CRE-SERVICE-MARK.txt", "text/plain", 50,
             "2026-01-02T10:00:06Z", "card"),
        ])
    con.commit()
    con.close()
    # 2.31b (WT24): файлы вложений чата fcopy на диске (big — sparse
    # 10 МБ + 1 байт; dup1/dup2 — два разных файла под одним именем)
    base = db.parent
    (base / "ac_copy_ok.txt").write_text("COPY-OK-CONTENT-AC", encoding="utf-8")
    (base / "ac_copy_dup1.txt").write_text("COPY-DUP-ONE", encoding="utf-8")
    (base / "ac_copy_dup2.txt").write_text("COPY-DUP-TWO-", encoding="utf-8")
    (base / "ac_copy_pic.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    big = base / "ac_copy_big.bin"
    with open(big, "wb") as fh:
        fh.write(b"\x00")
        fh.truncate(filekit.COPY_LIMIT + 1)


def make_index_fixture(db: Path) -> None:
    """Фикстура 2-й базы (tasks-index, р39): прямая связь tasks.project_id,
    фильтры deleted/archived, дубли task_id, приоритет корней
    is_primary → position → длина. bug16 (2.19b): таблицы планировщиков —
    метка «auto» (в automations колонки session_id нет — запрос
    молча пропускается, как в настоящем индексе)."""
    con = sqlite3.connect(db)
    con.executescript("""
        create table projects (project_id text primary key, name text,
            deleted int default 0);
        create table tasks (workspace_key text, task_id text,
            project_id text, deleted int default 0, archived int default 0,
            updated_at int);
        create table project_roots (project_id text, root_path text,
            position int, is_primary int);
        create table automations (id text primary key, name text);
        create table automation_runs (id text primary key, session_id text);
        create table off_peak_tasks (id text primary key, session_id text);
    """)
    con.executemany("insert into projects values (?,?,?)", [
        ("P1", "Прямой проект", 0),
        ("P2", "Длинный", 0),
        ("P3", "Главный", 0),
        ("P6", "Проект удалён", 1),
    ])
    con.executemany("insert into tasks values (?,?,?,?,?,?)", [
        ("wk1", "zmain", "P1", 0, 0, 10),   # прямая связь — сильнее корней
        ("wk1", "ztask", "P1", 1, 0, 10),   # задача deleted → имя не выдаётся
        ("wk1", "zarch", "P1", 0, 1, 10),   # задача archived → имя не выдаётся
        ("wk1", "zdup", "P2", 0, 0, 10),    # дубль task_id, старее
        ("wk2", "zdup", "P1", 0, 0, 20),    # дубль task_id, свежее — выигрывает
        ("wk1", "zov", "P6", 0, 0, 10),     # проект deleted → связь пропускается
        ("wk1", "zf1b", "P1", 0, 1, 10),    # р41: архив UI — форк скрыт (arch)
        # р48 (база владельца): UI удалил задачу — deleted=1 И archived=1
        ("wk1", "zdelidx", "P1", 1, 1, 10),
        # bug16: del/arch важнее метки «auto» (сессия и в планировщике, и
        # удалена/архивирована в UI)
        ("wk1", "zautodel", "P1", 1, 0, 10),
        ("wk1", "zautoarch", "P1", 0, 1, 10),
    ])
    con.executemany("insert into project_roots values (?,?,?,?)", [
        ("P2", "C:\\proj\\alpha\\sub\\deep", 0, 0),  # длинный, НЕ primary
        ("P3", "C:\\proj\\alpha", 0, 1),             # короткий, primary
    ])
    con.executemany("insert into automation_runs values (?,?)", [
        ("run1", "zauto"),
    ])
    con.executemany("insert into off_peak_tasks values (?,?)", [
        ("idle1", "zauto"),
        ("idle2", "zautodel"),
        ("idle3", "zautoarch"),
    ])
    con.commit()
    con.close()


def make_zcode_fixture(db: Path) -> None:
    """Синтетическая база ZCode (схема и заготовленные session/
    message/part) — вход матричного прогона."""
    con = sqlite3.connect(db)
    con.executescript("""
        create table session (
            id text primary key, title text, directory text,
            time_created int, time_updated int, time_deleted int,
            time_archived int, task_type text, parent_id text);
        create table message (
            id text primary key, session_id text, sequence int,
            data text, time_created int);
        create table part (
            message_id text, sequence int, data text);
        create table session_purge (session_id text primary key, state text);
        create table model_usage (id text primary key, session_id text,
            input_tokens int, started_at int, assistant_message_id text,
            model_id text, variant text, agent text, duration_ms int,
            provider_total_tokens int, computed_total_tokens int,
            query_source text, output_tokens int);
    """)
    t0 = 1767225600000  # фиксированный epoch-ms
    # (id, title, directory, created, updated, time_deleted, time_archived,
    #  task_type, parent_id) — р37: del/arch; р40: fork-цепочка
    rows = [
        ("zmain", "Фикстура ZC чат", "C:\\proj\\alpha", t0, t0 + 1000,
         None, None, "interactive", None),
        ("ztask", "Фикстура Task", "C:\\Users\\Anyone\\.zcode\\workspace\\draft-x",
         t0, t0 + 2000, None, None, "interactive", None),
        ("zsub", "Фикстура субагент", "C:\\proj\\alpha", t0, t0 + 3000,
         None, None, "workflow_child", None),
        ("zdel", "Фикстура удалённая", "C:\\proj\\alpha", t0, t0 + 4000,
         t0 + 5000, None, "interactive", None),
        ("zpurge", "Фикстура в purge", "C:\\proj\\alpha", t0, t0 + 4500,
         None, None, "interactive", None),
        ("zarch", "Фикстура архивная", "C:\\proj\\alpha", t0, t0 + 6000,
         None, t0 + 7000, "interactive", None),
        ("zfork", "Фикстура форк", "C:\\proj\\alpha", t0, t0 + 8000,
         None, None, "fork", None),
        ("zwfprnt", "Фикстура wf-родитель", "C:\\proj\\alpha", t0, t0 + 9000,
         None, None, "workflow_parent", None),
        # р39: для индексной фикстуры (прямая связь/корни/дубли)
        ("zdup", "Фикстура дубль", "C:\\proj\\alpha", t0, t0 + 10000,
         None, None, "interactive", None),
        ("zov", "Фикстура корни", "C:\\proj\\alpha\\sub\\deep", t0,
         t0 + 11000, None, None, "interactive", None),
        # р40: форки — zf1/zf1b братья zmain, zf2 — форк форка
        ("zf1", "Фикстура форк1", "C:\\proj\\alpha", t0, t0 + 12000,
         None, None, "fork", "zmain"),
        ("zf1b", "Фикстура форк1б", "C:\\proj\\alpha", t0, t0 + 13000,
         None, None, "fork", "zmain"),
        ("zf2", "Фикстура форк2", "C:\\proj\\alpha", t0, t0 + 14000,
         None, None, "fork", "zf1"),
        # р60: selchat-копия контекста (user model-only БЕЗ synthetic)
        ("zsel", "Фикстура selchat", "C:\\proj\\alpha", t0, t0 + 16000,
         None, None, "selection_side_chat", None),
        # р48: удаление ТОЛЬКО в tasks-index (time_deleted ещё не доехал)
        ("zdelidx", "Фикстура удалена в индексе", "C:\\proj\\alpha",
         t0, t0 + 15000, None, None, "interactive", None),
        # р62 (я10): смена effort по ходу чата — две записи в «Модели»
        ("zeffort", "Фикстура effort", "C:\\proj\\alpha", t0, t0 + 17000,
         None, None, "interactive", None),
        # bug16 (2.19b): чат, в котором работала idle-задача, — метка «auto»,
        # но НЕ скрытый (как в самом ZCode); del/arch важнее
        ("zauto", "Фикстура auto", "C:\\proj\\alpha", t0, t0 + 18000,
         None, None, "interactive", None),
        ("zautodel", "Фикстура auto-удалена", "C:\\proj\\alpha",
         t0, t0 + 19000, None, None, "interactive", None),
        ("zautoarch", "Фикстура auto-архив", "C:\\proj\\alpha",
         t0, t0 + 20000, None, None, "interactive", None),
    ]
    con.executemany("insert into session values (?,?,?,?,?,?,?,?,?)", rows)
    con.execute("insert into session_purge values ('zpurge', 'pending')")
    # 2.31b (WT24): чат с вложениями всех видов для копирования —
    # целый файл; файла нет; больше 10 МБ; совпадение имён; вставленная
    # картинка без имени (имя копии — из чата, решение владельца)
    con.execute("insert into session values ('zcopy', "
                "'Фикстура ZC копия', 'C:\\proj\\alpha', ?, ?, "
                "NULL, NULL, 'interactive', NULL)", (t0, t0 + 21000))
    msgs = [
        ("m1", "zmain", 1, json.dumps({"role": "user"}), t0),
        ("m2", "zmain", 2, json.dumps({"role": "assistant"}), t0 + 500),
        ("m3", "ztask", 1, json.dumps({"role": "user"}), t0),
        ("m4", "ztask", 2, json.dumps({"role": "assistant"}), t0 + 500),
        ("m5", "zsub", 1, json.dumps({"role": "user"}), t0),
        ("m6", "zsub", 2, json.dumps({"role": "assistant"}), t0 + 500),
        # р40: форки — скопированная история zf1, контент zf2, уведомления
        ("m7", "zf1", 1, json.dumps({"role": "user"}), t0 + 100),
        ("m8", "zf1", 2, json.dumps({"role": "assistant"}), t0 + 200),
        ("m9", "zf2", 2, json.dumps({"role": "user"}), t0 + 300),
        ("m10", "zf1", 3, json.dumps({
            "role": "user", "synthetic": True, "source": "fork",
            "metadata": {"forkContext": {"kind": "session_fork",
                                         "parentSessionId": "zmain",
                                         "targetMessageId": "m1"}}}), t0 + 400),
        ("m11", "zf1b", 1, json.dumps({
            "role": "user", "synthetic": True, "source": "fork"}), t0 + 500),
        ("m12", "zf2", 1, json.dumps({
            "role": "user", "synthetic": True, "source": "fork",
            "metadata": {"forkContext": {"kind": "session_fork",
                                         "parentSessionId": "zf1",
                                         "targetMessageId": "m7"}}}), t0 + 600),
        # р43: модельный контекст zmain — model-only, хвост, сводка
        ("m13", "zmain", 4, json.dumps({
            "role": "user", "synthetic": True, "source": "todo_reminder",
            "visibility": "model-only"}), t0 + 700),
        ("m14", "zmain", 3, json.dumps({"role": "user"}), t0 + 800),
        ("mS", "zmain", 5, json.dumps({"role": "user"}), t0 + 900),
        # р49: автор по флагу synthetic — системная вставка харнесса
        ("m15", "ztask", 2, json.dumps({
            "role": "user", "synthetic": True,
            "visibility": "model-only"}), t0 + 1600),
        # р49: человеческая model-only реплика (без synthetic — как в
        # базе владельца: русский текст владельца с visibility=model-only)
        ("m16", "ztask", 3, json.dumps({
            "role": "user", "visibility": "model-only"}),
         t0 + 1700),
        # р60: selchat — копия запроса человека из главного чата
        # (model-only, synthetic НЕТ) + ответ + вставка харнесса
        ("ms1", "zsel", 1, json.dumps({"role": "user",
                                     "visibility": "model-only"}), t0 + 16100),
        ("ms2", "zsel", 2, json.dumps({"role": "assistant"}), t0 + 16200),
        ("ms3", "zsel", 3, json.dumps({"role": "user", "synthetic": True,
                                     "visibility": "model-only"}), t0 + 16300),
        # р50: ответ zf2 БЕЗ строки model_usage → подпись «LLM»
        ("ma9", "zf2", 3, json.dumps({"role": "assistant"}), t0 + 350),
        # р62 (я10): два хода zeffort — ответ max, потом high
        ("me1", "zeffort", 1, json.dumps({"role": "user"}), t0 + 17100),
        ("me2", "zeffort", 2, json.dumps({"role": "assistant"}), t0 + 17200),
        ("me3", "zeffort", 3, json.dumps({"role": "user"}), t0 + 17300),
        ("me4", "zeffort", 4, json.dumps({"role": "assistant"}), t0 + 17400),
        # р63 (я6): третий ход — та же модель/effort (high) → повтор
        ("me5", "zeffort", 5, json.dumps({"role": "user"}), t0 + 17500),
        ("me6", "zeffort", 6, json.dumps({"role": "assistant"}), t0 + 17600),
    ]
    con.executemany("insert into message values (?,?,?,?,?)", msgs)
    msgs = [
        ("mc1", "zcopy", 1, json.dumps({"role": "user"}), t0 + 21100),
    ]
    con.executemany("insert into message values (?,?,?,?,?)", msgs)
    parts = [
        ("m1", 1, json.dumps({"type": "text", "text": "REQUEST-MARK-Z"})),
        # р49: размер вложения — metadata.sizeBytes (62464 → «61 КБ»)
        ("m1", 2, json.dumps({"type": "file", "filename": "ATTACH-NAME-Z.txt",
                              "url": "C:/x/ATTACH-NAME-Z.txt",
                              "mime": "text/plain",
                              "metadata": {"sizeBytes": 62464}})),
        ("m2", 1, json.dumps({"type": "reasoning", "text":
            "NARRATION-MARK-Z\n```js\nvar x = 1;\n```"})),
        ("ms1", 1, json.dumps({"type": "text", "text": "SEL-COPY-MARK"})),
        ("ms2", 1, json.dumps({"type": "text", "text": "SEL-ANSWER-MARK"})),
        ("ms3", 1, json.dumps({"type": "text", "text": "SEL-SYS-MARK"})),
        ("m2", 2, json.dumps({"type": "tool", "tool": "TOOLMARK-Z",
                              "state": {"status": "done", "input": {"a": 1},
                                        "output": "TOOL-RESULT-MARK-Z"}})),
        ("m2", 3, json.dumps({"type": "text", "text": "ANSWER-MARK-Z"})),
        # р43: compaction-граница в zmain — хвост с m2, сводка в mS
        ("m2", 4, json.dumps({"type": "compaction",
                              "tail_start_id": "m14",
                              "summaryMessageId": "mS",
                              "preCompactTokenCount": 150000})),
        ("m13", 1, json.dumps({"type": "text", "text": "CTX-ONLY-MARK"})),
        ("m14", 1, json.dumps({"type": "text", "text": "POST-COMPACT-MARK"})),
        ("mS", 1, json.dumps({"type": "text", "text": "SUMMARY-MARK-ZC"})),
        ("m3", 1, json.dumps({"type": "text", "text": "TASK-REQUEST-MARK"})),
        ("m4", 1, json.dumps({"type": "text", "text": "TASK-ANSWER-MARK"})),
        # р49: системная вставка + человеческая model-only реплика
        ("m15", 1, json.dumps({"type": "text", "text":
            "You are powered by the model named account:zai-test/model-1."})),
        ("m16", 1, json.dumps({"type": "text", "text": "HUMAN-MODEL-ONLY-MARK"})),
        ("m5", 1, json.dumps({"type": "text", "text": "SUB-REQUEST-MARK"})),
        ("m6", 1, json.dumps({"type": "text", "text": "SUB-ANSWER-MARK"})),
        # р40: контент форков; m11 — уведомление БЕЗ metadata (fallback
        # по строкам текста parentSessionId/targetMessageId)
        ("m7", 1, json.dumps({"type": "text", "text": "ZF1-COPIED-MARK"})),
        ("m8", 1, json.dumps({"type": "text", "text": "ZF1-ANSWER-MARK"})),
        ("m9", 1, json.dumps({"type": "text", "text": "FORK2-REQUEST-MARK"})),
        ("m11", 1, json.dumps({"type": "text", "text":
            "This session was forked from a previous session message.\n"
            "parentSessionId: zmain\ntargetMessageId: m2"})),
        ("ma9", 1, json.dumps({"type": "text", "text": "ZF2-ANSWER-MARK"})),
        # р62 (я10): реплики zeffort
        ("me1", 1, json.dumps({"type": "text", "text": "EFFORT-REQ-1"})),
        ("me2", 1, json.dumps({"type": "text", "text": "EFFORT-ANS-MAX"})),
        ("me3", 1, json.dumps({"type": "text", "text": "EFFORT-REQ-2"})),
        ("me4", 1, json.dumps({"type": "text", "text": "EFFORT-ANS-HIGH"})),
        ("me5", 1, json.dumps({"type": "text", "text": "EFFORT-REQ-3"})),
        ("me6", 1, json.dumps({"type": "text", "text": "EFFORT-ANS-HIGH-2"})),
    ]
    con.executemany("insert into part values (?,?,?)", parts)
    # 2.31b (WT24): вложения всех видов у zcopy; пути — в папку фикстур
    base = db.parent
    parts = [
        ("mc1", 1, json.dumps({"type": "text",
                               "text": "FCOPY-REQUEST-MARK-Z"})),
        ("mc1", 2, json.dumps({"type": "file", "filename": "COPY-OK-Z.txt",
                               "url": str(base / "zc_copy_ok.txt"),
                               "mime": "text/plain",
                               "metadata": {"sizeBytes": 17}})),
        ("mc1", 3, json.dumps({"type": "file",
                               "filename": "COPY-MISSING-Z.txt",
                               "url": str(base / "zc_copy_missing.txt"),
                               "mime": "text/plain",
                               "metadata": {"sizeBytes": 9}})),
        ("mc1", 4, json.dumps({"type": "file", "filename": "COPY-BIG-Z.bin",
                               "url": str(base / "zc_copy_big.bin"),
                               "mime": "application/octet-stream",
                               "metadata": {"sizeBytes": 10485761}})),
        ("mc1", 5, json.dumps({"type": "file", "filename": "COPY-DUP-Z.txt",
                               "url": str(base / "zc_copy_dup1.txt"),
                               "mime": "text/plain",
                               "metadata": {"sizeBytes": 13}})),
        ("mc1", 6, json.dumps({"type": "file", "filename": "COPY-DUP-Z.txt",
                               "url": str(base / "zc_copy_dup2.txt"),
                               "mime": "text/plain",
                               "metadata": {"sizeBytes": 14}})),
        # вставленная картинка без имени: filename нет — имя копии из чата
        ("mc1", 7, json.dumps({"type": "file",
                               "url": str(base / "zc_copy_pic.png"),
                               "mime": "image/png",
                               "metadata": {"sizeBytes": 8}})),
    ]
    con.executemany("insert into part values (?,?,?)", parts)
    # р62 (я2): +2 колонки (provider_total_tokens / computed_total_tokens):
    # u4 — provider NULL, computed 999 → проверка fallback при суммировании.
    # bug17 (2.19b): +2 колонки (query_source / output_tokens): «Ток» и
    # «Контекст чата» — вход + выход ПОСЛЕДНЕГО ОСНОВНОГО хода
    # (query_source='main_turn'); служебный запрос контекст не меняет
    con.executemany(
        "insert into model_usage values (?,?,?,?,?,?,?,?,?,?,?,?,?)", [
        # р43/bug17: «Ток» — вход+выход последнего main_turn; р50: модель
        ("u1", "zmain", 123456, t0 + 5000, None, "GLM-5.3-Flash", "max",
         "zcode-agent", 2100, 124000, 124000, "main_turn", 1100),
        ("u2", "zmain", 234567, t0 + 6000, None, "GLM-5.3-Flash", "max",
         "zcode-agent", 2100, 245000, 245000, "main_turn", 2200),
            # свежее — побеждает
        ("u3", "zf1", 63000, t0 + 7000, None, "GLM-5.3-Flash", "high",
         "zcode-agent", 2100, 64000, 64000, "main_turn", 300),
        ("u4", "zmain", None, t0 + 8000, None, "GLM-5.3-Flash", "max",
         "zcode-agent", 2100, None, 999, "session_title", 0),
            # bug17: служебный (название чата), свежее всех — не контекст;
            # provider NULL, computed 999 — fallback при суммировании
        # р50: привязка к assistant-сообщениям (ответы zmain/ztask/zsub);
        # input_tokens=None — «Ток» (р43) эти строки не трогают
        ("u5", "zmain", None, t0 + 510, "m2", "GLM-5.3-Flash", "max",
         "zcode-agent", 2100, 36000, 36000, "main_turn", 4400),
        ("u6", "ztask", None, t0 + 510, "m4", "GLM-5.3-Flash", "max",
         "zcode-agent", 2100, 1000, 1000, "main_turn", 1000),
        ("u7", "zsub", None, t0 + 510, "m6", "GLM-5.3-Flash", "max",
         "zcode-Explore", 4300, 5000, 5000, "main_turn", 5000),
            # субагент — « · Explore»
        ("u8", "zf2", None, t0 + 310, "ma9", None, None, None, None,
         None, None, "main_turn", 0),
        # р62 (я10): zeffort — смена effort max → high по ходу чата;
        # р63 (я6): me6 — повтор high
        ("u9", "zeffort", 40000, t0 + 17200, "me2", "GLM-5.3-Flash", "max",
         "zcode-agent", 2100, 41000, 41000, "main_turn", 900),
        ("u10", "zeffort", 42000, t0 + 17400, "me4", "GLM-5.3", "high",
         "zcode-agent", 2100, 43000, 43000, "main_turn", 800),
        ("u11", "zeffort", 44000, t0 + 17600, "me6", "GLM-5.3", "high",
         "zcode-agent", 2100, 45000, 45000, "main_turn", 700),
    ])
    con.commit()
    con.close()
    # 2.31b (WT24): файлы вложений чата zcopy на диске (big — sparse
    # 10 МБ + 1 байт; dup1/dup2 — два разных файла под одним именем;
    # картинка — без имени в базе, подпись PNG)
    base = db.parent
    (base / "zc_copy_ok.txt").write_text("COPY-OK-CONTENT-ZC", encoding="utf-8")
    (base / "zc_copy_dup1.txt").write_text("COPY-DUP-ONE", encoding="utf-8")
    (base / "zc_copy_dup2.txt").write_text("COPY-DUP-TWO-", encoding="utf-8")
    (base / "zc_copy_pic.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    big = base / "zc_copy_big.bin"
    with open(big, "wb") as fh:
        fh.write(b"\x00")
        fh.truncate(filekit.COPY_LIMIT + 1)


# ------------------------------------------------------------- инварианты

def check_body(fmt: str, raw: bytes, opts: dict, mode: str) -> list[str]:
    """Инварианты содержимого одного экспорта для комбинации opts.

    2.24b (WT4 этап 2): html проверяется теми же текстовыми инвариантами,
    что md/txt (тексты в html те же, чужая разметка экранируется);
    BOM в html никогда; байт-в-байт равенство конвертеру от MD тех же
    опций проверяет основной цикл."""
    issues: list[str] = []
    bom = raw[:3] == b"\xef\xbb\xbf"
    text = raw.decode("utf-8-sig", "replace")

    # --- BOM (ER-3): md/txt по флагу, json и html — никогда ---
    want_bom = bool(opts["bom"]) and fmt in ("md", "txt")
    if fmt in ("json", "html"):
        if bom:
            issues.append(f"{fmt} с BOM")
    elif bom != want_bom:
        issues.append(f"BOM={bom}, ожидалось {want_bom}")

    if fmt == "json":
        payload = json.loads(text)
        turn = payload["turns"][0]
        tools = turn.get("tools", [])
        if opts["tools"]:
            if not tools or "TOOLMARK" not in json.dumps(tools, ensure_ascii=False):
                issues.append("tools on: блок инструментов пуст")
        elif tools:
            issues.append("tools off: блок инструментов есть")
        narr = turn.get("narration", [])
        if opts["narration"]:
            if not any("NARRATION-MARK" in n for n in narr):
                issues.append("narration on: реплик нет")
        elif narr:
            issues.append("narration off: реплики есть")
        attach = turn.get("attachments", [])
        files = turn.get("files", [])
        # р81 (п.4): no_files удалён — файловые блоки всегда
        if not any("ATTACH-NAME" in a.get("name", "") for a in attach):
            issues.append("вложение не показано")
        if mode == "autoclaw":
            # созданные/доставленные файлы — только у AutoClaw;
            # ZCode их в базе не хранит (р25)
            if not any("CRE-READY-MARK" in f.get("name", "") for f in files):
                issues.append("готовый файл не показан")
            has_service = any("CRE-SERVICE-MARK" in f.get("name", "")
                              for f in files)
            if bool(opts["all_files"]) != has_service:
                issues.append(f"all_files={opts['all_files']}, "
                              f"служебный файл {'есть' if has_service else 'нет'}")
        if "ANSWER-MARK" not in text:
            issues.append("нет финального ответа")
        if opts.get("copy_files"):
            # WT24: вложение фикстуры на диске нет — поля copy_path нет
            if '"copy_path"' in text:
                issues.append("copy_files on: copy_path у копии, которой нет")
        elif '"copy_path"' in text:
            issues.append("copy_files off: поле copy_path есть")
        return issues

    # --- md / txt / html (2.24b: те же тексты в html) ---
    if opts["tools"]:
        if "🔧" not in text or "TOOLMARK" not in text:
            issues.append("tools on: блока инструментов нет")
        if "TOOL-RESULT-MARK" not in text:
            issues.append("tools on: результата инструмента нет")
    elif "🔧" in text:
        issues.append("tools off: блок инструментов есть")
    if opts["narration"]:
        if "NARRATION-MARK" not in text:
            issues.append("narration on: реплик нет")
    elif "NARRATION-MARK" in text:
        issues.append("narration off: реплики есть")
    # р81 (п.4): no_files удалён — файловые блоки всегда
    if "ATTACH-NAME" not in text:
        issues.append("вложение не показано")
    if mode == "autoclaw":
        # созданные/доставленные файлы — только у AutoClaw (р25)
        if "CRE-READY-MARK" not in text:
            issues.append("готовый файл не показан")
        has_service = "CRE-SERVICE-MARK" in text
        if bool(opts["all_files"]) != has_service:
            issues.append(f"all_files={opts['all_files']}, "
                          f"служебный файл {'есть' if has_service else 'нет'}")
    if "ANSWER-MARK" not in text:
        issues.append("нет финального ответа")
    if opts.get("copy_files"):
        # WT24: вложение фикстуры на диске нет — пометка у строки вложения
        # и итог «Файлы чата: …» в шапке; 2.32b (bug62 «а»): у AutoClaw
        # доставленный CRE-READY-MARK.txt фикстуры тоже без файла —
        # недоступно 2, у ZCode созданных файлов нет — недоступно 1
        total = ("скопировано 0, недоступно 2" if mode == "autoclaw"
                 else "скопировано 0, недоступно 1")
        if "файл недоступен" not in text:
            issues.append("copy_files on: пометки «файл недоступен» нет")
        if f"Файлы чата: {total}" not in text:
            issues.append("copy_files on: итога шапки нет")
    elif "файл недоступен" in text or "Файлы чата:" in text:
        issues.append("copy_files off: пометки/итога быть не должно")
    return issues


def option_combos():
    # р81 (п.4): no_files удалён — файловые блоки всегда; комбинаций 16.
    # 2.30b (WT26): в таблице пятый флаг обоих движков — copy_files
    # (обработка — WT24), комбинаций 32.
    # п.1.1 (е): опции-флаги — из таблицы (ряды, применимые к AutoClaw;
    # ряд только ZCode — ctx — в матрице не варьируется: его покрывают
    # проверки р43)
    """Все 32 комбинации пяти опций (tools, narration, all_files, bom,
    copy_files) — по маске битов (2.30b, WT26: было 16 из четырёх);
    список флагов берётся из таблицы опций."""
    keys = tuple(row.cfg_key for row in options_table.OPTIONS
                 if row.kind == "flag" and "autoclaw" in row.engines)
    for mask in range(1 << len(keys)):
        yield {key: bool(mask >> i & 1) for i, key in enumerate(keys)}


def column_fields(fmt: str, mode: str, flags: dict) -> dict:
    """Поля-флаги ExportOptions формата fmt из «столбца» флажков flags —
    как их собирает окно (gui/options_matrix._options_for, 2.30b, WT26):
    флажок вне графы «формат» строки (BOM в json/html, copy_files вне
    html) или вне графы «движок» (all_files — AutoClaw, ctx — ZCode) —
    False; неизвестного ключа нет — False. Лимит и служебные поля
    задаёт вызов."""
    return {row.key: (bool(flags.get(row.cfg_key, False))
                      and fmt in row.formats and mode in row.engines)
            for row in options_table.OPTIONS if row.kind == "flag"}


# ------------------------------------------------------------- прогон

def main() -> int:
    """Прогон матрицы: две синтетические базы × форматы × комбинации
    опций; код 0 — провалов нет (итог — в выводе)."""
    tmp = Path(tempfile.mkdtemp(prefix="z5_matrix_"))
    try:
        ac_db = tmp / "autoclaw.sqlite"
        zc_db = tmp / "zcode.sqlite"
        make_autoclaw_fixture(ac_db)
        make_zcode_fixture(zc_db)

        # --- список чатов ZCode: проект, Tasks, флаг субагентов (р24/26) ---
        adz = adapter_for("zcode")
        conz = adz.open(zc_db)
        rowsz = {r["id"]: r for r in adz.list_chats(conz)}
        check("матрица: фикстурная сессия не в реальном индексе → пусто (р29)",
              rowsz["zmain"].get("project") == "",
              str(rowsz["zmain"].get("project")))
        check("матрица: Task (.zcode/workspace) — без проекта (р26)",
              rowsz["ztask"].get("project") == "",
              str(rowsz["ztask"].get("project")))
        check("матрица: workflow_child скрыт, метка wfchld (р37)",
              rowsz["zsub"].get("hidden") is True
              and rowsz["zsub"].get("type") == "wfchld",
              str((rowsz["zsub"].get("hidden"), rowsz["zsub"].get("type"))))
        check("матрица: обычный чат — видим, без метки",
              rowsz["zmain"].get("hidden") is False
              and rowsz["zmain"].get("type") == "")
        check("матрица: time_deleted — скрыт, метка del (р37)",
              rowsz["zdel"].get("hidden") is True
              and rowsz["zdel"].get("type") == "del",
              str((rowsz["zdel"].get("hidden"), rowsz["zdel"].get("type"))))
        check("матрица: session_purge — скрыт, метка del (р37)",
              rowsz["zpurge"].get("hidden") is True
              and rowsz["zpurge"].get("type") == "del",
              str((rowsz["zpurge"].get("hidden"), rowsz["zpurge"].get("type"))))
        check("матрица: архив — скрыт, метка arch (р37)",
              rowsz["zarch"].get("hidden") is True
              and rowsz["zarch"].get("type") == "arch",
              str((rowsz["zarch"].get("hidden"), rowsz["zarch"].get("type"))))
        check("матрица: fork — ОБЫЧНЫЙ белый чат (р37)",
              rowsz["zfork"].get("hidden") is False
              and rowsz["zfork"].get("type") == "fork",
              str((rowsz["zfork"].get("hidden"), rowsz["zfork"].get("type"))))
        check("матрица: workflow_parent — обычный wfprnt (р37)",
              rowsz["zwfprnt"].get("hidden") is False
              and rowsz["zwfprnt"].get("type") == "wfprnt",
              str((rowsz["zwfprnt"].get("hidden"), rowsz["zwfprnt"].get("type"))))
        # --- р43 (A)/bug17: контекст в токенах из model_usage — вход+выход
        # последнего main_turn; служебный запрос (u4, session_title) не
        # считается, хотя свежее всех
        check("матрица: №17 tokens — вход+выход последнего main_turn",
              rowsz["zmain"].get("tokens") == 234567 + 2200,
              str(rowsz["zmain"].get("tokens")))
        check("матрица: №17 tokens у другой сессии",
              rowsz["zf1"].get("tokens") == 63000 + 300,
              str(rowsz["zf1"].get("tokens")))
        check("матрица: №17 tokens отсутствуют → None",
              rowsz["ztask"].get("tokens") is None,
              str(rowsz["ztask"].get("tokens")))
        # --- р40: суффиксы форков (frkN по границе в родителе, цепочки) ---
        check("матрица: р40 первый форк (граница m1) — « frk1» в названии",
              rowsz["zf1"].get("title", "").endswith(" frk1"),
              str(rowsz["zf1"].get("title")))
        check("матрица: р40 второй форк (граница m2, fallback по тексту) — « frk2»",
              rowsz["zf1b"].get("title", "").endswith(" frk2"),
              str(rowsz["zf1b"].get("title")))
        check("матрица: р40 вложенный форк — цепочка « frk1 frk1»",
              rowsz["zf2"].get("title", "").endswith(" frk1 frk1"),
              str(rowsz["zf2"].get("title")))
        check("матрица: р40 обычный чат — без суффикса",
              " frk" not in (rowsz["zmain"].get("title") or ""),
              str(rowsz["zmain"].get("title")))
        # --- р39: прямая связь tasks.project_id, фильтры, приоритет корней ---
        idx_fixture = tmp / "index_fixture.sqlite"
        make_index_fixture(idx_fixture)
        rows_ix = {r["id"]: r
                   for r in adz.list_chats(conz, index_db=str(idx_fixture))}
        check("матрица: р39 прямая связь session→project сильнее корней",
              rows_ix["zmain"].get("project") == "Прямой проект",
              str(rows_ix["zmain"].get("project")))
        check("матрица: р39 задача deleted=1 не выдаёт имя (Task-папка вне корней)",
              rows_ix["ztask"].get("project") == "",
              str(rows_ix["ztask"].get("project")))
        check("матрица: р39 задача archived=1 не выдаёт имя → fallback по корню",
              rows_ix["zarch"].get("project") == "Главный",
              str(rows_ix["zarch"].get("project")))
        check("матрица: р39 дубль task_id — побеждает свежая запись",
              rows_ix["zdup"].get("project") == "Прямой проект",
              str(rows_ix["zdup"].get("project")))
        check("матрица: р39 is_primary бьёт более длинный корень",
              rows_ix["zov"].get("project") == "Главный",
              str(rows_ix["zov"].get("project")))
        check("матрица: р41 tasks.archived=1 — форк скрыт, метка arch",
              rows_ix["zf1b"].get("hidden") is True
              and rows_ix["zf1b"].get("type") == "arch",
              str((rows_ix["zf1b"].get("hidden"), rows_ix["zf1b"].get("type"))))
        check("матрица: р41 архив не сбивает нумерацию форков ( frk2)",
              rows_ix["zf1b"].get("title", "").endswith(" frk2"),
              str(rows_ix["zf1b"].get("title")))
        # --- р48: удаление по tasks-index (сильнее arch), системные вставки ---
        check("матрица: р48 tasks.deleted=1 (даже с archived=1) — del, не arch",
              rows_ix["zdelidx"].get("hidden") is True
              and rows_ix["zdelidx"].get("type") == "del",
              str((rows_ix["zdelidx"].get("hidden"),
                   rows_ix["zdelidx"].get("type"))))
        # --- bug16 (2.19b): чат idle-задачи (таблицы планировщиков в индексе)
        # — виден без чекбокса и входит в пак «все чаты», метка «auto»
        # остаётся; del/arch по-прежнему важнее
        check("матрица: №16 auto — виден без чекбокса, метка auto",
              rows_ix["zauto"].get("hidden") is False
              and rows_ix["zauto"].get("type") == "auto",
              str((rows_ix["zauto"].get("hidden"),
                   rows_ix["zauto"].get("type"))))
        check("матрица: №16 del важнее auto",
              rows_ix["zautodel"].get("hidden") is True
              and rows_ix["zautodel"].get("type") == "del",
              str((rows_ix["zautodel"].get("hidden"),
                   rows_ix["zautodel"].get("type"))))
        check("матрица: №16 arch важнее auto",
              rows_ix["zautoarch"].get("hidden") is True
              and rows_ix["zautoarch"].get("type") == "arch",
              str((rows_ix["zautoarch"].get("hidden"),
                   rows_ix["zautoarch"].get("type"))))
        # bug16: пакет «все чаты» (без «включая скрытые») включает auto-чат
        rows_pk = {r["id"] for r in
                   adz.list_chats(conz, index_db=str(idx_fixture))
                   if not r.get("hidden")}
        check("матрица: №16 auto-чат в списке видимых",
              "zauto" in rows_pk, "zauto отфильтрован")
        out48 = tmp / "sys_out"
        # р49/р50: автор по synthetic — в ctx-режиме; харнесс = «ZCODE»
        res48 = adz.export_chat(conz, "ztask", out48,
                                ExportOptions(fmt="txt", lang="1",
                                              context_view=True))
        sys_txt = Path(res48["path"]).read_text(encoding="utf-8-sig")
        check("матрица: р50 ctx — харнесс ZCODE, человек (в т.ч. model-only) ВЫ",
              "[1] ВЫ" in sys_txt and "[2] ZCODE" in sys_txt
              and "[3] ВЫ" in sys_txt and "СИСТЕМА" not in sys_txt
              and "HUMAN-MODEL-ONLY-MARK" in sys_txt,
              sys_txt[:400])
        # р50: автор ответа — модель из model_usage (GUI-стиль)
        check("матрица: р50 ответ ztask — «GLM-5.3-Flash Max»",
              "GLM-5.3-Flash Max" in sys_txt, sys_txt[:200])
        res48m = adz.export_chat(conz, "ztask", out48,
                                 ExportOptions(fmt="md", lang="1",
                                               context_view=True))
        sys_md = Path(res48m["path"]).read_text(encoding="utf-8-sig")
        check("матрица: р50 ctx md — «## 2. ZCode», человек — «## 1./3. Вы»",
              "## 1. Вы" in sys_md and "## 2. ZCode" in sys_md
              and "## 3. Вы" in sys_md and "Система" not in sys_md,
              sys_md[:400])
        check("матрица: р50 md-ответ — «### GLM-5.3-Flash Max»",
              "### GLM-5.3-Flash Max" in sys_md, sys_md[:200])
        res48n = adz.export_chat(conz, "ztask", out48,
                                 ExportOptions(fmt="txt", lang="1"))
        plain_txt = Path(res48n["path"]).read_text(encoding="utf-8-sig")
        check("матрица: р49 обычный экспорт — synthetic/model-only пропущены",
              "ZCODE" not in plain_txt
              and "HUMAN-MODEL-ONLY-MARK" not in plain_txt
              and "[1] ВЫ" in plain_txt and "TASK-REQUEST-MARK" in plain_txt,
              plain_txt[:300])
        # р50: субагентный ответ — «GLM-5.3-Flash Max · Explore»
        res50 = adz.export_chat(conz, "zsub", out48,
                                ExportOptions(fmt="txt", lang="1"))
        sub_txt = Path(res50["path"]).read_text(encoding="utf-8-sig")
        check("матрица: р50 субагент — «GLM-5.3-Flash Max · Explore»",
              "GLM-5.3-Flash Max · Explore" in sub_txt, sub_txt[:200])
        # р50: ответ без строки model_usage → «LLM»
        res50b = adz.export_chat(conz, "zf2", out48,
                                 ExportOptions(fmt="txt", lang="1"))
        llm_txt = Path(res50b["path"]).read_text(encoding="utf-8-sig")
        check("матрица: р50 модель неизвестна → «LLM»",
              "ZF2-ANSWER-MARK" in llm_txt and "LLM — " in llm_txt
              and "GLM" not in llm_txt,
              llm_txt[:200])
        # р49 (я4-доп): размер вложения — metadata.sizeBytes → «61 КБ»
        res48s = adz.export_chat(conz, "zmain", out48,
                                 ExportOptions(fmt="txt", lang="1"))
        size_txt = Path(res48s["path"]).read_text(encoding="utf-8-sig")
        check("матрица: р49 размер вложения «61 КБ» рядом с именем",
              "ATTACH-NAME-Z.txt" in size_txt
              and '"ATTACH-NAME-Z.txt" (61 КБ)' in size_txt,
              [line for line in size_txt.splitlines()
               if "ATTACH-NAME-Z" in line][:1])
        # --- р51: шапка чата ZCode (харнесс/проект/чат/файлы/модели) ---
        # р63 (я3): «нет» → «—»; в шапке «Тип: —»
        zhead = size_txt.split("-" * 60)[0]
        check("матрица: р51 шапка ZCode — харнесс/проект/чат/файлы/модели",
              "Харнесс-ядро: ZCode" in zhead and "Проект: —" in zhead
              and 'Чат: "Фикстура ZC чат"' in zhead
              and "Тип: —" in zhead
              and "Файлы: вложено 1, создано моделью 0" in zhead
              and "Модели: GLM-5.3-Flash Max" in zhead,
              zhead[:400])
        # --- р43 (B/C): актуальный контекст и маркер уплотнения ---
        out_c = tmp / "ctx_out"
        res_n = adz.export_chat(conz, "zmain", out_c,
                                ExportOptions(fmt="md", lang="1"))
        n_text = Path(res_n["path"]).read_text(encoding="utf-8-sig")
        check("матрица: р43 (C) маркер уплотнения в обычном экспорте",
              "Уплотнение" in n_text and "150000" in n_text, n_text[:200])
        check("матрица: р43 (C) обычный экспорт — всё на месте",
              "REQUEST-MARK-Z" in n_text and "POST-COMPACT-MARK" in n_text
              and "CTX-ONLY-MARK" not in n_text, "контент сломан")
        res_c = adz.export_chat(conz, "zmain", out_c,
                                ExportOptions(fmt="md", lang="1",
                                              context_view=True))
        c_text = Path(res_c["path"]).read_text(encoding="utf-8-sig")
        check("матрица: р43 (B) сводка уплотнённой истории в ctx-экспорте",
              "Сводка уплотнённой истории" in c_text
              and "SUMMARY-MARK-ZC" in c_text, c_text[:200])
        check("матрица: р43 (B) модель-only сообщение включено",
              "CTX-ONLY-MARK" in c_text, "нет model-only")
        check("матрица: р43 (B) ход до границы отрезан",
              "REQUEST-MARK-Z" not in c_text, "старый ход остался")
        check("матрица: р43 (B) хвост после границы на месте, до границы — нет",
              "POST-COMPACT-MARK" in c_text and "ANSWER-MARK-Z" not in c_text,
              f"POST={'POST-COMPACT-MARK' in c_text}, "
              f"ANSWER={'ANSWER-MARK-Z' in c_text}")
        # --- р40: экспорт форка — суффиксы, точка расхождения, синтетика ---
        out_f = tmp / "fork_out"
        res_f2 = adz.export_chat(conz, "zf2", out_f,
                                 ExportOptions(fmt="md", lang="1"))
        f2_path = Path(res_f2["path"])
        check("матрица: р40 имя файла вложенного форка — « frk1 frk1»",
              " frk1 frk1" in f2_path.name, f2_path.name)
        f2_text = f2_path.read_text(encoding="utf-8-sig")
        check("матрица: р40 заголовок внутри файла — суффикс",
              "# Фикстура форк2 frk1 frk1" in f2_text, f2_text[:100])
        check("матрица: р40 точка расхождения — родитель и снippet истории",
              "Форк от «Фикстура форк1 frk1»" in f2_text
              and "точка расхождения" in f2_text
              and "ZF1-COPIED-MARK" in f2_text,
              f2_text[:300])
        check("матрица: р40 синтетическое уведомление НЕ в экспорте",
              "This session was forked" not in f2_text,
              "протёк текст уведомления")
        check("матрица: р40 запрос форка на месте",
              "FORK2-REQUEST-MARK" in f2_text, "нет нового запроса")
        res_f1 = adz.export_chat(conz, "zf1", out_f,
                                 ExportOptions(fmt="md", lang="1"))
        f1_path = Path(res_f1["path"])
        check("матрица: р40 файл первого форка — « frk1.md»",
              "Фикстура форк1 frk1.md" in f1_path.name, f1_path.name)
        f1_text = f1_path.read_text(encoding="utf-8-sig")
        check("матрица: р40 точка расхождения — снippет родителя (m1)",
              "Форк от «Фикстура ZC чат»" in f1_text
              and "REQUEST-MARK-Z" in f1_text,
              f1_text[:300])
        # --- список AutoClaw: default workspace — не проект (р26) ---
        ada = adapter_for("autoclaw")
        cona = ada.open(ac_db)
        rowsa = {r["id"]: r for r in ada.list_chats(cona)}
        check("матрица: не-дефолтный workspace — проект (р26)",
              rowsa["fmain"].get("project") == "Материнский проект",
              str(rowsa["fmain"].get("project")))
        check("матрица: default workspace («默认项目») — НЕ проект (р26)",
              rowsa["fdef"].get("project") == "",
              str(rowsa["fdef"].get("project")))
        # --- р48: архив AutoClaw (archived_at) — скрыт, метка arch ---
        check("матрица: р48 archived_at — скрыт, метка arch",
              rowsa["farch"].get("hidden") is True
              and rowsa["farch"].get("type") == "arch",
              str((rowsa["farch"].get("hidden"), rowsa["farch"].get("type"))))
        # --- р49: удалённый AutoClaw (deleted_at) — скрыт, метка del ---
        check("матрица: р49 deleted_at — скрыт, метка del",
              rowsa["fdel"].get("hidden") is True
              and rowsa["fdel"].get("type") == "del",
              str((rowsa["fdel"].get("hidden"), rowsa["fdel"].get("type"))))
        check("матрица: р48 обычные чаты AutoClaw — видимы, без метки",
              rowsa["fmain"].get("hidden") is False
              and rowsa["fmain"].get("type") == ""
              and rowsa["fdef"].get("hidden") is False
              and rowsa["fdef"].get("type") == "")
        # --- р51: шапка чата AutoClaw (харнесс/проект/чат/файлы/модели) ---
        res51 = ada.export_chat(cona, "fmain", out48,
                                ExportOptions(fmt="txt", lang="1"))
        ahead = Path(res51["path"]).read_text(encoding="utf-8-sig")
        # р62 (я2): графа «Ток» у AutoClaw = contextTokens последнего
        # completed-хода (размер контекста; run без contextTokens и
        # stopped-ход не влияют; прежде ошибочно totalTokens)
        check("матрица: р62 «Ток» AutoClaw — contextTokens последнего хода",
              rowsa["fmain"].get("tokens") == 16161
              and rowsa["fdef"].get("tokens") == 555
              and rowsa["fdel"].get("tokens") is None,
              str((rowsa["fmain"].get("tokens"),
                   rowsa["fdef"].get("tokens"),
                   rowsa["fdel"].get("tokens"))))
        check("матрица: р51 шапка AutoClaw — харнесс/проект/чат/файлы/модели",
              "Харнесс: AutoClaw" in ahead
              and 'Проект: "Материнский проект"' in ahead
              and 'Чат: "Фикстура чат"' in ahead
              and "вложено 1, готово к скачиванию 1" in ahead
              and " · " not in ahead
              and "Модели: GLM-5.3-Flash" in ahead,
              ahead[:400])

        # --- р60 (я6): КРОСС-ТЕСТ — один чат × 3 формата × оба движка:
        # одни и те же факты обязаны присутствовать везде; структура
        # шапки AC и ZC совпадает ---
        print("р60: кросс-сравнение форматов и движков")
        FULL = dict(tools=True, narration=True, app_version="1.55 RC")
        cross = {}
        for label, ad, con, sid in (("ac", ada, cona, "fmain"),
                                    ("zc", adz, conz, "zmain")):
            for fmt in ("md", "txt", "json"):
                r = ad.export_chat(con, sid, out48,
                                   ExportOptions(fmt=fmt, lang="1", **FULL))
                cross[(label, fmt)] = Path(r["path"]).read_text(
                    encoding="utf-8-sig")
        # 1) шапка одинаковой структуры в txt обоих движков
        # р81 (п.1): у ZCode подпись «Харнесс-ядро:», у AutoClaw «Харнесс:»
        fields = ("Проект:", "Чат:", "Сессия:", "Создана:",
                  "Обновлена:", "Сообщений:", "Файлы:", "Модели:")
        for label in ("ac", "zc"):
            head = cross[(label, "txt")].split("-" * 60)[0]
            harness_lbl = "Харнесс:" if label == "ac" else "Харнесс-ядро:"
            check(f"р60 кросс: {label}-txt шапка — все 9 полей",
                  harness_lbl in head and all(f in head for f in fields),
                  [f for f in (harness_lbl,) + fields if f not in head])
        # 2) ключевые факты во всех 3 форматах каждого движка
        import json as _json
        for label, sid_mark in (("ac", "3e07"), ("zc", "zmain")):
            for fmt in ("md", "txt"):
                check(f"р60 кросс: {label} {fmt} — ход 1 и модель ответа",
                      ("## 1. Вы" if fmt == "md" else "[1] ВЫ")
                      in cross[(label, fmt)]
                      and "GLM-5.3-Flash" in cross[(label, fmt)],
                      cross[(label, fmt)][:200])
            payload = _json.loads(cross[(label, "json")])
            t1 = payload["turns"][0]
            want = "GLM-5.3-Flash" if label == "ac" else "GLM-5.3-Flash Max"
            check(f"р60 кросс: {label} json — модель хода 1 = md/txt",
                  t1.get("model") == want
                  and payload["session"].get("harness") in ("AutoClaw",
                                                            "ZCode"),
                  str(t1.get("model")))
        # 3) футер экспортёра во всех файлах, exporter в json
        for label in ("ac", "zc"):
            for fmt in ("md", "txt"):
                check(f"р60 кросс: {label} {fmt} — футер экспортёра",
                      "Z.ai Chats Exporter by Vadim R.M. ver. 1.55 RC"
                      in cross[(label, fmt)],
                      "нет строки")
        check("р60 кросс: кликабельный линк в md",
              "[https://www.vmgames.com](https://www.vmgames.com)"
              in cross[("ac", "md")]
              and "[https://www.vmgames.com](https://www.vmgames.com)"
              in cross[("zc", "md")], "нет линка")
        # 4) время работы у ответов (я3; р62/я5 — «сек/мин/час», целые
        # секунды, десятые только <1 сек)
        import re as _re
        time_re = _re.compile(r"\(\d+([.,]\d+)? сек\)"
                              r"|\(\d+ мин( \d+ сек)?\)"
                              r"|\(\d+ час( \d+ мин)?\)")
        for label in ("ac", "zc"):
            for fmt in ("md", "txt"):
                check(f"р62 кросс: {label} {fmt} — время у ответа «(…сек)»",
                      time_re.search(cross[(label, fmt)]) is not None,
                      "нет времени")
                check(f"р62 кросс: {label} {fmt} — нет старых единиц « с)»",
                      _re.search(r"\(\d+([.,]\d+)? с\)", cross[(label, fmt)])
                      is None,
                      "осталась «с»")
        # 5) р60 (я7): пустой чат — файл с шапкой, без ошибки
        r_empty = adz.export_chat(conz, "zpurge", out48,
                                  ExportOptions(fmt="txt", lang="1",
                                                app_version="1.55 RC"))
        empty_txt = Path(r_empty["path"]).read_text(encoding="utf-8-sig")
        check("р60: пустой чат — файл с шапкой (без err_empty)",
              "Харнесс-ядро: ZCode" in empty_txt and "ВЫ" not in empty_txt
              and "Z.ai Chats Exporter" in empty_txt,
              empty_txt[:200])
        # 6) р60 (я7): selchat — ходы-копии подписаны «КОНТЕКСТ», не «ВЫ»
        r_sel = adz.export_chat(conz, "zsel", out48,
                                ExportOptions(fmt="txt", lang="1",
                                              app_version="1.55 RC",
                                              context_view=True))
        sel_txt = Path(r_sel["path"]).read_text(encoding="utf-8-sig")
        check("р60: selchat — копии контекста «КОНТЕКСТ», не «ВЫ»",
              "[1] КОНТЕКСТ" in sel_txt and "[1] ВЫ" not in sel_txt,
              sel_txt[:300])
        # 7) р62 (я9): блок кода в txt — язык строкой + код в { };
        # бэктиков больше нет; # и код не тронуты чистками
        r_fn = adz.export_chat(conz, "zmain", out48,
                               ExportOptions(fmt="txt", lang="1",
                                             narration=True))
        fn_txt = Path(r_fn["path"]).read_text(encoding="utf-8-sig")
        check("р62: txt — блок кода «язык { … }» (реплика с ```js)",
              "js\n{\nvar x = 1;\n}" in fn_txt,
              fn_txt[:300])
        check("р62: txt — бэктиков fence не осталось",
              "```" not in fn_txt, "есть ```")

        # --- р62 (я7): кросс-тест форматов и движков — расширение р60 ---
        print("р62: кросс-сравнение форматов и движков (я7)")
        # a) я2: строки токенов в шапке — формат владельца
        check("р62 кросс: ac txt — «Контекст чата: 16 161 из 1М (1.5%)»",
              "Контекст чата: 16 161 из 1М (1.5%)" in ahead, ahead[:400])
        check("р62 кросс: ac txt — «Автосжатие при: 812 К (77%)»",
              "Автосжатие при: 812 К (77%)" in ahead, ahead[:400])
        check("р62 кросс: ac txt — «Всего израсходовано: 255 507 токенов»",
              "Всего израсходовано: 255 507 токенов" in ahead, ahead[:400])
        r_fdef = ada.export_chat(cona, "fdef", out48,
                                 ExportOptions(fmt="txt", lang="1"))
        fdef_txt = Path(r_fdef["path"]).read_text(encoding="utf-8-sig")
        check("р62 кросс: ac txt (fdef) — порог кодинг-модели 635 К (61%)",
              "Автосжатие при: 635 К (61%)" in fdef_txt,
              fdef_txt[:400])
        # zmain: контекст 236 767 (bug17: 234 567+2200 последнего main_turn);
        # расход 124000+245000+999+36000=405 999;
        # окна/автосжатия у ZCode нет — строк автосжатия быть не должно
        check("р62 кросс: zc txt — «Контекст чата: 236 767» (№17)",
              "Контекст чата: 236 767" in cross[("zc", "txt")], "нет строки")
        check("р62 кросс: zc txt — «Всего израсходовано: 405 999 токенов»",
              "Всего израсходовано: 405 999 токенов" in cross[("zc", "txt")],
              "нет строки")
        check("р62 кросс: zc txt — строки автосжатия НЕТ (нет данных)",
              "Автосжатие при:" not in cross[("zc", "txt")], "лишняя строка")
        # json: те же числа в session (оба движка)
        ac_json = _json.loads(cross[("ac", "json")])["session"]
        zc_json = _json.loads(cross[("zc", "json")])["session"]
        check("р62 кросс: ac json — поля токенов session",
              ac_json.get("context_tokens") == 16161
              and ac_json.get("context_window") == 1048576
              and ac_json.get("compact_at_tokens") == 811622
              and ac_json.get("total_spent_tokens") == 255507,
              str({k: ac_json.get(k) for k in
                   ("context_tokens", "context_window",
                    "compact_at_tokens", "total_spent_tokens")}))
        check("р62 кросс: zc json — поля токенов session (№17: вход+выход)",
              zc_json.get("context_tokens") == 236767
              and zc_json.get("total_spent_tokens") == 405999,
              str({k: zc_json.get(k) for k in
                   ("context_tokens", "total_spent_tokens")}))
        # b) я3/я4: подчёркивания в txt = длина строки заголовка
        for label, title in (("ac", "Фикстура чат"), ("zc", "Фикстура ZC чат")):
            lines = cross[(label, "txt")].splitlines()
            ok_title = (lines[0] == title
                        and lines[1] == "-" * len(title))
            i_you = next(i for i, l in enumerate(lines)
                         if l.startswith("[1] ВЫ — "))
            ok_you = lines[i_you + 1] == "-" * len(lines[i_you])
            i_ans = next(i for i, l in enumerate(lines)
                         if _re.match(r"^GLM[^\n]* — \d{2}\.\d{2}", l))
            ok_ans = lines[i_ans + 1] == "-" * len(lines[i_ans])
            check(f"р62 кросс: {label} txt — подчёркивания (заголовок/ход/ответ)",
                  ok_title and ok_you and ok_ans,
                  str((ok_title, ok_you, ok_ans)))
        # c) я6: метка «Промежуточные реплики:» — md обоих движков + txt ZC
        check("р62 кросс: ac md — метка «Промежуточные реплики:»",
              "**Промежуточные реплики:**" in cross[("ac", "md")], "нет метки")
        check("р62 кросс: zc md — метка «Промежуточные реплики:»",
              "**Промежуточные реплики:**" in cross[("zc", "md")], "нет метки")
        check("р62 кросс: zc txt — метка «Промежуточные реплики:»",
              "Промежуточные реплики:" in cross[("zc", "txt")], "нет метки")
        # d) я8: строка экспортёра — в шапке И в футере (2 раза)
        for label in ("ac", "zc"):
            for fmt in ("md", "txt"):
                check(f"р62 кросс: {label} {fmt} — экспортёр в шапке и футере",
                      cross[(label, fmt)].count(
                          "Z.ai Chats Exporter by Vadim R.M. ver. 1.55 RC")
                      >= 2, "меньше двух")
        check("р62 кросс: шапка md — линк экспортёра кликабельный",
              "Z.ai Chats Exporter by Vadim R.M. ver. 1.55 RC — "
              "[https://www.vmgames.com](https://www.vmgames.com)"
              in cross[("ac", "md")]
              and "Z.ai Chats Exporter by Vadim R.M. ver. 1.55 RC — "
              "[https://www.vmgames.com](https://www.vmgames.com)"
              in cross[("zc", "md")], "нет линка в шапке")
        # e) я7: md↔txt одного чата — каждая строка шапки md есть в txt
        # р81 (п.1): у ZCode подпись «Харнесс-ядро:», у AutoClaw «Харнесс:»
        base_fields = ("Проект:", "Чат:", "Сессия:", "Создана:",
                       "Обновлена:", "Сообщений:", "Файлы:", "Модели:",
                       "Контекст чата:", "Всего израсходовано:", "Экспорт:")
        for label in ("ac", "zc"):
            harness_lbl = "Харнесс:" if label == "ac" else "Харнесс-ядро:"
            for fmt in ("md", "txt"):
                head = cross[(label, fmt)].split("-" * 60)[0]
                check(f"р62 кросс: {label} {fmt} шапка — все 12 полей (я7)",
                      harness_lbl in head and all(f in head for f in base_fields),
                      [f for f in (harness_lbl,) + base_fields if f not in head])
        # f) я7: AC↔ZC — одинаковые форматы однотипных данных
        date_re = _re.compile(r"\d{2}\.\d{2}\.\d{4} \d{2}:\d{2}")
        sig_re = _re.compile(r"^GLM[^\n]* — \d{2}\.\d{2}\.\d{4} \d{2}:\d{2}"
                             r"( \([^)]+\))?$", _re.M)
        for label in ("ac", "zc"):
            body_txt = cross[(label, "txt")]
            check(f"р62 кросс: {label} txt — формат даты/времени единый",
                  date_re.search(body_txt) is not None, "нет даты")
            check(f"р62 кросс: {label} txt — подпись ответа «Модель — дата (время)»",
                  sig_re.search(body_txt) is not None, "нет подписи")
            check(f"р62 кросс: {label} txt — «Инструменты: 1»",
                  "Инструменты: 1" in body_txt, "нет блока")
            # р63 (я1): пустой строки после «Чат:» больше нет; шапка
            # сплошная, «Тип:» сразу после «Чат:» (р63 я3)
            check(f"р63 кросс: {label} txt — шапка без пустых строк",
                  "\n\nСессия:" not in body_txt.split("-" * 60)[0]
                  and "Тип: —\nСессия:" in body_txt, "есть пустая строка")
        # g) я10: смена effort по ходу чата — обе записи в «Модели»
        #    (доправка 2.38rc: сьют без каталога машины — у имени модели окно
        #    из карты моделей, без лимита вывода: «(контекст 1М)»)
        r_eff = adz.export_chat(conz, "zeffort", out48,
                                ExportOptions(fmt="md", lang="1"))
        eff_md = Path(r_eff["path"]).read_text(encoding="utf-8-sig")
        check("р62 (я10): «Модели:» с effort; смена — две записи",
              "Модели: GLM-5.3-Flash Max (контекст 1М), GLM-5.3 High (контекст 1М)" in eff_md
              and "### GLM-5.3-Flash Max (контекст 1М) — " in eff_md
              and "### GLM-5.3 High (контекст 1М) — " in eff_md,
              [l for l in eff_md.splitlines() if l.startswith("Модели:")]
              + [l for l in eff_md.splitlines() if l.startswith("### GLM")])
        # р64 (E1): после КАЖДОГО промпта ответ снова «###» (источник
        # сменился человек→ИИ); жирный — только повтор подряд
        check("р64 (E1): все ответы zeffort «###», жирных нет",
              eff_md.count("### GLM-5.3 High (контекст 1М) — ") == 2
              and "**GLM" not in eff_md
              and "EFFORT-ANS-HIGH-2" in eff_md,
              [l for l in eff_md.splitlines() if "GLM-5.3 High" in l])

        # --- р63: заголовки ###, повторы, рамка txt, тип, клип вызова ---
        print("р63: ###, повторы, рамка, тип, клип вызова")
        # a) я6: ходы человека — «###», не «##»
        for label in ("ac", "zc"):
            body_md = cross[(label, "md")]
            check(f"р63 (я6): {label} md — ходы «### N. Вы», не «##»",
                  f"### 1. {'Вы' if label == 'ac' else 'Вы'} — " in body_md
                  and "\n## 1. " not in body_md
                  and body_md.count("\n### ") >= 2,
                  [l for l in body_md.splitlines() if l.startswith("##")][:4])
        # AC frep: Auto (###), Auto-повтор (жирный), Flash (###)
        r_rep = ada.export_chat(cona, "frep", out48,
                                ExportOptions(fmt="md", lang="1"))
        rep_md = Path(r_rep["path"]).read_text(encoding="utf-8-sig")
        check("р64 (E1): AC — каждый ответ после промпта «###»",
              rep_md.count("### Auto — ") == 3
              and rep_md.count("### GLM-5.3-Flash — ") == 1,
              [l for l in rep_md.splitlines()
               if l.startswith("###") and " — " in l])
        check("р64 (E1): жирный — только 2-й ответ ПОДРЯД (REP-ANS-5)",
              rep_md.count("**Auto — ") == 1
              and "REP-ANS-5" in rep_md.split("**Auto — ")[1][:200],
              [l for l in rep_md.splitlines() if l.startswith("**")])
        # b) я2: рамка txt — черта длиной в строку экспортёра (шапка+футер)
        frame_line = ("Z.ai Chats Exporter by Vadim R.M. ver. 1.55 RC"
                      "  https://www.vmgames.com")
        frame = ("-" * len(frame_line) + "\n" + frame_line + "\n"
                 + "-" * len(frame_line))
        for label in ("ac", "zc"):
            check(f"р63 (я2): {label} txt — рамка экспортёра ×2 (шапка/футер)",
                  cross[(label, "txt")].count(frame) == 2, "нет рамки")
        check("р63 (я1): md — пустая строка перед строкой экспортёра шапки",
              "\n\nZ.ai Chats Exporter by Vadim R.M. ver. 1.55 RC — "
              "[https://www.vmgames.com](https://www.vmgames.com)"
              in cross[("ac", "md")]
              and "\n\nZ.ai Chats Exporter by Vadim R.M. ver. 1.55 RC — "
              "[https://www.vmgames.com](https://www.vmgames.com)"
              in cross[("zc", "md")], "нет пустой строки")
        # c) я3: тип чата — del/arch в шапке (скрытые чаты)
        r_fd = ada.export_chat(cona, "fdel", out48,
                               ExportOptions(fmt="txt", lang="1"))
        fd_txt = Path(r_fd["path"]).read_text(encoding="utf-8-sig")
        check("р63 (я3): AC del-чат — «Тип: del» в шапке",
              "Тип: del" in fd_txt, fd_txt[:200])
        r_zd = adz.export_chat(conz, "zdel", out48,
                               ExportOptions(fmt="txt", lang="1"))
        zd_txt = Path(r_zd["path"]).read_text(encoding="utf-8-sig")
        check("р63 (я3): ZC del-чат — «Тип: del» в шапке",
              "Тип: del" in zd_txt, zd_txt[:200])
        # d) я4: «Максимальная длина» клипает и ВЫЗОВ инструмента
        r_lim = ada.export_chat(cona, "fmain", out48,
                                ExportOptions(fmt="txt", lang="1",
                                              tools=True, tool_limit=5))
        lim_txt = Path(r_lim["path"]).read_text(encoding="utf-8-sig")
        tool_block = lim_txt.split("🔧 exec", 1)[-1][:600]
        check("р63 (я4): AC txt — вызов обрезан лимитом (5 литер)",
              "обрезано, всего" in tool_block, tool_block[:300])
        r_lz = adz.export_chat(conz, "zmain", out48,
                               ExportOptions(fmt="md", lang="1",
                                             tools=True, tool_limit=5))
        lz_md = Path(r_lz["path"]).read_text(encoding="utf-8-sig")
        check("р63 (я4): ZC md — вызов обрезан лимитом (5 литер)",
              lz_md.count("обрезано, всего") >= 2,  # вызов + результат
              [l for l in lz_md.splitlines() if "обрезано" in l][:3])
        # e) я3: «—» вместо «нет» в пустых полях обоих движков
        # (fmain с проектом; «Проект: —» у zmain — в проверке р51 выше)
        for label in ("ac", "zc"):
            head = cross[(label, "txt")].split(frame_line)[0]
            check(f"р63 (я3): {label} txt — «—» вместо «нет» в шапке",
                  ": нет" not in head, "нашлось «нет»")

        # --- матрица export_chat: 2 режима × 32 комбинации × 4 формата ---
        # (2.30b, WT26: комбинаций 32 — пятый флаг copy_files; поля
        # формата — из «своего столбца», column_fields)
        out = tmp / "matrix_out"
        for mode, ad, con, chat_id in (
                ("autoclaw", ada, cona, "fmain"),
                ("zcode", adz, conz, "zmain")):
            for opts in option_combos():
                for fmt in ("md", "txt", "json", "html"):
                    # п.1.1 (е): имена полей ExportOptions — по таблице
                    fields = column_fields(fmt, mode, opts)
                    res = ad.export_chat(con, chat_id, out,
                                         ExportOptions(fmt=fmt, lang="1",
                                                       **fields))
                    raw = Path(res["path"]).read_bytes()
                    issues = check_body(fmt, raw, opts, mode)
                    if fmt == "html":
                        # WT4 этап 2 (2.24b): html — байт-в-байт конвертер
                        # от MD тех же опций; оглавление на месте; title —
                        # имя файла (BOM уже проверил check_body)
                        r_md = ad.export_chat(con, chat_id, out,
                                              ExportOptions(fmt="md",
                                                            lang="1",
                                                            **column_fields(
                                                                "md", mode,
                                                                opts)))
                        md_text = (Path(r_md["path"]).read_text(
                            encoding="utf-8-sig").replace("\r\n", "\n"))
                        want = html_export.convert(
                            md_text, title=Path(res["path"]).stem, lang="1")
                        got = raw.decode("utf-8").replace("\r\n", "\n")
                        if got != want:
                            issues.append(
                                "html != конвертер от md тех же опций")
                        if '<nav class="toc">' not in got:
                            issues.append("html: нет оглавления")
                        if (f"<title>{Path(res['path']).stem}</title>"
                                not in got):
                            issues.append("html: title не имя файла")
                    combo_check(f"{mode} {'+'.join(k for k, v in opts.items() if v)}"
                                f" [{fmt}]",
                                issues)
        # --- р29: чат дефолтного воркспейса — в КОРНЕ, без заглушки «chat» ---
        res_d = ada.export_chat(cona, "fdef", out, ExportOptions(fmt="md", lang="1"))
        # tempfile может вернуть короткий путь (7C77~1) — сравниваем resolve()
        check("матрица: default workspace — файл в КОРНЕ (р29)",
              Path(res_d["path"]).parent.resolve() == out.resolve(),
              str(Path(res_d["path"]).parent))
        check("матрица: папка-заглушка «chat» не создаётся (р29)",
              not (out / "chat").exists())
        shutil.rmtree(out, ignore_errors=True)

        # --- 2.30b (WT26): у html — свой набор флажков ----------------------
        # В окне у каждого формата своя колонка опций: HTML экспортируется
        # со своими флажками, а не с флажками столбца MD (как в 2.24b–2.29b).
        # Здесь — на уровне движков, поля формата — из «своего столбца»
        # (column_fields, как собирает окно):
        # 1) флажки «столбца HTML», равные флажкам столбца MD, дают файл
        #    байт-в-байт прежний — конвертер от MD тех же опций (столбец
        #    HTML после обновления начинается копией MD);
        # 2) другие значения в столбце HTML, чем в MD, — другой файл HTML,
        #    и он следует СВОИМ флажкам, а не флажкам MD;
        # 3) copy_files движками пока не читается (обработка — WT24): файлы
        #    с включённым флажком байт-в-байт равны файлам с выключенным.
        out26 = tmp / "wt26_htmlcol"
        flags_on = {"tools": True, "narration": True, "all_files": True,
                    "bom": True}
        flags_off = {"tools": False, "narration": False, "all_files": False,
                     "bom": True}

        def export_file(ad, con, chat_id: str, fmt: str, mode: str,
                        flags: dict, sub: str) -> tuple:
            """(путь, байты) файла одного чата в своей подпапке sub (имя
            файла не занято — сравнимы байты); флажки — «столбца» формата."""
            res = ad.export_chat(con, chat_id, out26 / sub,
                                 ExportOptions(fmt=fmt, lang="1",
                                               **column_fields(fmt, mode,
                                                               flags)))
            path = Path(res["path"])
            return path, path.read_bytes()

        def html_of(text: str, title: str) -> str:
            """Конвертер от Markdown (WT4 этап 2) — ожидаемый файл HTML."""
            return html_export.convert(text.replace("\r\n", "\n"),
                                       title=title, lang="1")

        for mode, ad, con, chat_id in (
                ("autoclaw", ada, cona, "fmain"),
                ("zcode", adz, conz, "zmain")):
            html_on = export_file(ad, con, chat_id, "html", mode, flags_on, "a")
            html_off = export_file(ad, con, chat_id, "html", mode, flags_off, "b")
            md_on = export_file(ad, con, chat_id, "md", mode, flags_on, "c")
            md_off = export_file(ad, con, chat_id, "md", mode, flags_off, "d")
            want_on = html_of(md_on[1].decode("utf-8-sig"), html_on[0].stem)
            want_off = html_of(md_off[1].decode("utf-8-sig"), html_off[0].stem)
            # файлы записываются с каноном концов строк (CRLF) — сравниваем
            # тексты, как основной цикл матрицы
            got_on = html_on[1].decode("utf-8").replace("\r\n", "\n")
            got_off = html_off[1].decode("utf-8").replace("\r\n", "\n")
            check(f"WT26: {mode} html — при флажках столбца HTML, равных "
                  "столбцу MD, файл байт-в-байт прежний (конвертер от MD "
                  "тех же опций; инструменты/реплики/файлы вкл и выкл)",
                  got_on == want_on and got_off == want_off,
                  f"вкл: {len(got_on)}/{len(want_on)}; "
                  f"выкл: {len(got_off)}/{len(want_off)}")
            md_off_text = md_off[1].decode("utf-8-sig")
            check(f"WT26: {mode} html — свой набор флажков: столбец HTML "
                  "вкл, MD выкл → в HTML инструменты, реплики и (AutoClaw) "
                  "служебные файлы есть, в MD их нет",
                  got_on != got_off
                  and all(mark in got_on and mark not in got_off
                          and mark not in md_off_text
                          for mark in ("TOOLMARK", "NARRATION-MARK"))
                  and (("CRE-SERVICE-MARK" in got_on) == (mode == "autoclaw"))
                  and "CRE-SERVICE-MARK" not in got_off
                  and "CRE-SERVICE-MARK" not in md_off_text,
                  f"{html_on[0].name}")
            # --- 2.31b (WT24): флажок copy_files обрабатывается движками
            # (было в WT26: не читался — файлы с флажком вкл/выкл равны) ---
            # у вложения фикстуры файла на диске нет: файл с флажком
            # отличается пометкой «файл недоступен» и итогом шапки
            # «Файлы чата: скопировано 0, недоступно 1»; папка копий НЕ
            # создаётся (пустая папка не создаётся — решение владельца)
            wt24_ok = True
            wt24_detail = ""
            for fmt in ("md", "txt", "json", "html"):
                with_cf = export_file(ad, con, chat_id, fmt, mode,
                                      dict(flags_on, copy_files=True),
                                      f"cf_{fmt}_on")
                without_cf = export_file(ad, con, chat_id, fmt, mode,
                                         dict(flags_on, copy_files=False),
                                         f"cf_{fmt}_off")
                on_text = with_cf[1].decode("utf-8-sig")
                off_text = without_cf[1].decode("utf-8-sig")
                if fmt == "json":
                    fmt_ok = ('"copy_path"' not in on_text
                              and '"copy_path"' not in off_text)
                else:
                    # 2.32b (bug62 «а»): у AutoClaw недоступно 2 — доставленный
                    # CRE-READY-MARK.txt фикстуры тоже без файла; у ZCode 1
                    total = ("скопировано 0, недоступно 2"
                             if mode == "autoclaw"
                             else "скопировано 0, недоступно 1")
                    fmt_ok = ("файл недоступен" in on_text
                              and "файл недоступен" not in off_text
                              and f"Файлы чата: {total}" in on_text
                              and "Файлы чата:" not in off_text)
                if not fmt_ok:
                    wt24_ok = False
                    wt24_detail = f"{fmt}: {on_text[:120]!r}"
            check(f"WT24: {mode} copy_files («Копировать файлы чата») — "
                  "вложение без файла: во всех форматах пометка «файл "
                  "недоступен» и итог шапки, без флажка — как прежде",
                  wt24_ok, wt24_detail)
            check(f"WT24: {mode} пустая папка копий не создаётся "
                  "(вложения без файла; md/txt/json/html)",
                  all(not list((out26 / f"cf_{fmt}_on").glob("*.files"))
                      for fmt in ("md", "txt", "json", "html")),
                  str({fmt: [p.name for p in
                             (out26 / f"cf_{fmt}_on").glob("*.files")]
                       for fmt in ("md", "txt", "json", "html")}))
        shutil.rmtree(out26, ignore_errors=True)

        # --- 2.31b (WT24): «Копировать файлы чата» — учебная база с
        # вложениями всех видов (fcopy/zcopy): целый файл; файла нет;
        # больше 10 МБ; совпадение имён (по содержимому: « (2)»);
        # вставленная картинка без имени (ZCode) — четыре формата и пак ---
        print("WT24: копирование файлов чата (fcopy/zcopy)")
        from urllib.parse import quote as _quote

        def wt24_cases(mode: str):
            """Ожидаемые имена копий и пометки по движку: (имя файла
            копии для «целый файл», имя второй копии дубликата, имя
            копии картинки, слово в запросе чата). 2.32b (bug63): имя
            по содержимому — суффикс « (2)», « (1)» не бывает."""
            if mode == "autoclaw":
                return dict(ok="COPY-OK.txt", dup="COPY-DUP.txt",
                            dup2="COPY-DUP (2).txt",
                            pic="COPY-PIC.png", req="FCOPY-REQUEST-MARK")
            return dict(ok="COPY-OK-Z.txt", dup="COPY-DUP-Z.txt",
                        dup2="COPY-DUP-Z (2).txt",
                        pic="Фикстура ZC копия.png",
                        req="FCOPY-REQUEST-MARK-Z")

        out24 = tmp / "wt24_copy"
        for mode, ad, con, chat_id in (
                ("autoclaw", ada, cona, "fcopy"),
                ("zcode", adz, conz, "zcopy")):
            case = wt24_cases(mode)
            flags24 = {"tools": False, "narration": False,
                       "all_files": False, "bom": True, "copy_files": True}

            def exp(fmt: str, flags: dict, sub: str):
                """Экспорт чата в свою подпапку (имена файлов не
                сталкиваются — сравнимы папки и байты)."""
                return ad.export_chat(
                    con, chat_id, out24 / sub,
                    ExportOptions(fmt=fmt, lang="1",
                                  **column_fields(fmt, mode, flags)))

            res_md = exp("md", flags24, "md_on")
            md_path = Path(res_md["path"])
            folder = md_path.parent / (md_path.stem + ".files")
            copied = sorted(p.name for p in folder.iterdir())
            check(f"WT24 {mode}: папка «<имя файла>.files» собралась — "
                  "целый файл, обе копии дубликата (другое содержимое — "
                  "« (2)»), картинка (без имени — из чата); большого и "
                  "недоступного нет",
                  copied == sorted([case["ok"], case["dup"], case["dup2"],
                                    case["pic"]]),
                  f"MD {md_path.name} → {copied}")
            src_ok = (folder / case["ok"]).read_text(encoding="utf-8")
            src_dup2 = (folder / case["dup2"]).read_text(encoding="utf-8")
            check(f"WT24 {mode}: содержимое копий на месте (байт-в-байт)",
                  src_ok.startswith("COPY-OK-CONTENT")
                  and (folder / case["dup"]).read_text(encoding="utf-8")
                  == "COPY-DUP-ONE"
                  and src_dup2 == "COPY-DUP-TWO-"
                  and (folder / case["pic"]).read_bytes()
                  == b"\x89PNG\r\n\x1a\n",
                  f"{src_ok!r}/{src_dup2!r}")
            md_text = md_path.read_text(encoding="utf-8-sig")
            rel_ok = f"{folder.name}/{case['ok']}"
            href_ok = _quote(rel_ok, safe="/")
            href_dup2 = _quote(f"{folder.name}/{case['dup2']}", safe="/")
            href_pic = _quote(f"{folder.name}/{case['pic']}", safe="/")
            check(f"WT24 {mode}: md — итог шапки «скопировано 4, "
                  "недоступно 1» (больше 10МБ в итог не входит)",
                  "Файлы чата: скопировано 4, недоступно 1" in md_text,
                  [line for line in md_text.splitlines()
                   if "Файлы чата" in line][:1])
            check(f"WT24 {mode}: md — имя вложения-ссылки на копию "
                  "(относительный путь, пробелы процентно закодированы)",
                  f'[{case["ok"]}]({href_ok})' in md_text
                  and f'[{case["dup"]}]({href_dup2})' in md_text,
                  [line for line in md_text.splitlines()
                   if case["ok"] in line][:2])
            check(f"WT24 {mode}: md — пометки «файл недоступен» и «файл "
                  "пропущен: он больше 10МБ» у строк вложений",
                  "файл недоступен" in md_text
                  and "файл пропущен: он больше 10МБ" in md_text,
                  [line for line in md_text.splitlines()
                   if "недоступен" in line or "больше 10МБ" in line][:3])
            res_txt = exp("txt", flags24, "txt_on")
            txt_text = Path(res_txt["path"]).read_text(encoding="utf-8-sig")
            check(f"WT24 {mode}: txt — путь к копии в кавычках (2.33b, "
                  "bug68) после строки вложения, итог шапки на месте",
                  f'— "{rel_ok}"' in txt_text
                  and "Файлы чата: скопировано 4, недоступно 1" in txt_text
                  and "файл пропущен: он больше 10МБ" in txt_text,
                  [line for line in txt_text.splitlines()
                   if case["ok"] in line or "Файлы чата" in line][:3])
            res_json = exp("json", flags24, "json_on")
            payload = json.loads(Path(res_json["path"]).read_text(
                encoding="utf-8-sig"))
            atts = payload["turns"][0]["attachments"]
            by_name = {}
            for att in atts:
                by_name.setdefault(att["name"], []).append(att)
            miss_name = ("COPY-MISSING.txt" if mode == "autoclaw"
                         else "COPY-MISSING-Z.txt")
            big_name = ("COPY-BIG.bin" if mode == "autoclaw"
                        else "COPY-BIG-Z.bin")
            check(f"WT24 {mode}: json — у скопированных вложений поле "
                  "copy_path (последним ключом), у недоступного и "
                  "крупного поля нет; содержимое не встраивается",
                  [a.get("copy_path") for a in by_name[case["ok"]]]
                  == [rel_ok]
                  and [a.get("copy_path") for a in by_name[case["dup"]]]
                  == [f"{folder.name}/{case['dup']}",
                      f"{folder.name}/{case['dup2']}"]
                  and "copy_path" not in by_name[miss_name][0]
                  and "copy_path" not in by_name[big_name][0]
                  and "COPY-OK-CONTENT" not in
                  json.dumps(payload, ensure_ascii=False),
                  str([(a["name"], a.get("copy_path"))
                       for a in atts]))
            res_html = exp("html", flags24, "html_on")
            html_path = Path(res_html["path"])
            html_text = html_path.read_text(encoding="utf-8")
            html_folder = html_path.parent / (html_path.stem + ".files")
            viewer_href = _quote(f"{html_folder.name}/{case['ok']}"
                                 ".viewer.html", safe="/")
            check(f"WT24 {mode}: html — картинка ссылкой в новой вкладке "
                  "(вариант показа владельца), текстовый файл — "
                  "страницей-просмотрщиком рядом с копией",
                  f'href="{href_pic}" target="_blank"' in html_text
                  and f'href="{viewer_href}"' in html_text
                  and f'href="{href_ok}"' not in html_text,
                  [line for line in html_text.splitlines()
                   if f'href="{href_ok}"' in line][:1])
            viewer_page_text = (html_folder
                                / f"{case['ok']}.viewer.html") \
                .read_text(encoding="utf-8")
            check(f"WT24 {mode}: страница-просмотрщик рядом с копией — "
                  "текст внутри, без сценариев",
                  "COPY-OK-CONTENT" in viewer_page_text
                  and "<script" not in viewer_page_text
                  and "<pre>" in viewer_page_text,
                  viewer_page_text[:120])
            # 2.31b (решение владельца 11.12.2026): у вложения без своего
            # имени (вставленная картинка ZCode — отображаемое имя
            # заглушка-путь) копия названа из названия чата, и её имя
            # стоит в скобках после отображаемого: md — внутри ссылки,
            # html — текст ссылки, txt — перед закрывающей кавычкой (WT30
            # переносит строки — текст схлопнут по пробелам)
            txt_flat = " ".join(txt_text.split())
            cond = dict(
                md=f' ({case["pic"]})]({href_pic})' in md_text,
                html=f' ({case["pic"]})</a>' in html_text,
                txt=f'zc_copy_pic.png ({case["pic"]})"' in txt_flat,
                path=f'— "{folder.name}/{case["pic"]}"' in txt_flat,
                ok_file=f'[{case["ok"]} (' not in md_text,
                pic_own=f'[{case["pic"]} (' not in md_text)
            with_alias = (cond["md"] and cond["html"] and cond["txt"]
                          and cond["path"])
            pic_lines = [line for line in md_text.splitlines()
                         if "zc_copy_pic" in line or "COPY-PIC" in line]
            check(f"WT24 {mode}: имя копии в скобках — только у вложения "
                  "без своего имени (zcode: картинка); у вложений со своим "
                  "именем (autoclaw: вся картинка, оба: обычный файл) "
                  "скобок нет",
                  with_alias == (mode == "zcode")
                  and cond["ok_file"] and cond["pic_own"],
                  f"{cond}; md: {pic_lines[0][:120] if pic_lines else '—'} "
                  f"… {pic_lines[0][-100:] if pic_lines else ''}")
            # задание владельца 13.12.2026: каждая md-ссылка, ведущая
            # в «*.files», — правильная ссылка на СУЩЕСТВУЮЩИЙ файл
            # (адрес раскодирован, решён относительно md-файла), битых
            # нет; обратно — каждая копия в папке упомянута хотя бы
            # одной ссылкой (не ссылаются лишь то, что код намеренно не
            # копирует: «Прочие» AutoClaw, крупные/недоступные — их в
            # папке нет — WT24, filekit.copy_chat_files)
            files_links = [h for h in re.findall(
                               r"\[[^\]]*\]\(([^)]+)\)", md_text)
                           if ".files/" in h]
            broken = sorted(h for h in files_links
                            if not (md_path.parent
                                    / unquote(h)).is_file())
            linked = {unquote(h) for h in files_links}
            not_linked = sorted(
                p.relative_to(md_path.parent).as_posix()
                for p in folder.rglob("*") if p.is_file()
                and p.relative_to(md_path.parent).as_posix()
                not in linked)
            check(f"WT24 {mode}: md — каждая ссылка в «*.files» ведёт "
                  "на существующий файл (адрес раскодирован, решён "
                  "относительно md-файла), битых нет",
                  not broken, str(broken))
            check(f"WT24 {mode}: md — каждая копия в папке «*.files» "
                  "упомянута хотя бы одной ссылкой",
                  not not_linked, str(not_linked))
            res_off = exp("md", dict(flags24, copy_files=False), "md_off")
            check(f"WT24 {mode}: дефолтный прогон (флажок выключен) "
                  "папку НЕ создаёт",
                  not list(Path(res_off["path"]).parent.glob("*.files")),
                  str(list(Path(res_off["path"]).parent.glob("*.files"))))
        shutil.rmtree(out24, ignore_errors=True)

        # --- паковка «в один файл» с субпапками и метками (р25) ---
        res = adz.export_single_file(conz, tmp / "pack_zc",
                                     ExportOptions(fmt="md", lang="1"))
        pack = Path(res["path"]).read_text(encoding="utf-8-sig")
        check("матрица: пак ZCode — двойной разделитель",
              "---\n---" in pack)
        check("матрица: метка фикстурного чата без префикса (индекс не знает его)",
              re.search(r"^Новый диалог ZC-.*Фикстура ZC чат\.md$", pack, re.M))
        check("матрица: Task в паке без префикса проекта (р25/26)",
              re.search(r"^Новый диалог ZC-.*Фикстура Task\.md$", pack, re.M),
              "метки Task нет")

        res_a = ada.export_single_file(cona, tmp / "pack_ac",
                                       ExportOptions(fmt="md", lang="1"))
        pack_a = Path(res_a["path"]).read_text(encoding="utf-8-sig")
        check("матрица: пак AutoClaw — метка с проектом (р25)",
              "Новый диалог Материнский проект\\" in pack_a)

        # --- 2.24b (WT4 этап 2): пак html — папка + супероглавление ---
        def html_pack_checks(label, ad, con, out_root):
            """Пак html движка: папка <XX>-ALL-* рядом с супероглавлением,
            файлы чатов .html в папке без подпапок, каждая ссылка
            супероглавления решается КАК БРАУЗЕР — путь из href процентно
            раскодирован, относительно папки, где лежит само
            супероглавление (bug22), и ведёт на существующий файл и
            существующий якорь; заголовок пака — как в паке md («… (N)»)."""
            res = ad.export_single_file(con, out_root,
                                        ExportOptions(fmt="html", lang="1"))
            super_path = Path(res["path"])
            folder = super_path.parent / super_path.stem
            ok = (folder.is_dir() and super_path.is_file()
                  and super_path.suffix == ".html")
            prefix = "AC-ALL-" if label.startswith("ac") else "ZC-ALL-"
            ok = ok and super_path.stem.startswith(prefix)
            doc = super_path.read_text(encoding="utf-8-sig")
            links = [h for h in re.findall(r'href="([^"]+)"', doc)
                     if not h.startswith(("#", "http"))]

            def resolves_like_browser(h: str) -> bool:
                """Ссылку решает браузер: путь до «#» процентно
                раскодирован и берётся относительно папки самого
                супероглавления (bug22 — ссылка без имени папки не
                находится)."""
                path, _, frag = h.partition("#")
                target = super_path.parent / unquote(path)
                if not target.is_file():
                    return False
                return (not frag
                        or f'id="{frag}"' in target.read_text(
                            encoding="utf-8-sig"))

            browser_ok = all(resolves_like_browser(h) for h in links)
            titles = doc.count("</a></p>")
            chats = len(list(folder.glob("*.html")))
            check(f"матрица: пак html {label} — папка+супероглавление, "
                  f"ссылки решаются как браузер (№22)",
                  ok and bool(links) and browser_ok
                  and titles == chats and chats >= 2,
                  f"links={links[:2]}, titles={titles}, chats={chats}")
            check(f"матрица: пак html {label} — файлы чатов в папке без "
                  f"подпапок, заголовок пака как в md",
                  all(p.parent == folder for p in folder.iterdir())
                  and re.search(r"<h1>[^<]+ \(\d+\)</h1>", doc) is not None,
                  str(list(folder.iterdir()))[:120])

        html_pack_checks("zc", adz, conz, tmp / "pack_zc_html")
        html_pack_checks("ac", ada, cona, tmp / "pack_ac_html")

        # --- 2.31b (WT24): пак — одна папка «<имя пака>.files» рядом с
        # файлом пака (вариант 1 владельца), в ней подпапка каждого чата
        # (имя — как у файла чата); у чата без копий подпапки нет ---
        print("WT24: пак с копиями файлов чатов (md и html)")
        flags_pack = {"tools": False, "narration": False,
                      "all_files": False, "bom": True, "copy_files": True}
        for mode, ad, con in (("autoclaw", ada, cona), ("zcode", adz, conz)):
            case = wt24_cases(mode)
            res_p = ad.export_single_file(
                con, tmp / f"wt24_pack_md_{mode}",
                ExportOptions(fmt="md", lang="1",
                              **column_fields("md", mode, flags_pack)))
            pack_path = Path(res_p["path"])
            pf = pack_path.parent / (pack_path.stem + ".files")
            subs = sorted(p.name for p in pf.iterdir()) if pf.is_dir() else []
            check(f"WT24 {mode}: пак md — одна папка «<имя пака>.files», "
                  "в ней подпапка только чата с копиями (имя — как у "
                  "файла чата)",
                  pf.is_dir() and len(subs) == 1
                  and subs[0].endswith("копия"),
                  f"{pf} → {subs}")
            rel_pack = f"{pf.name}/{subs[0]}/{case['ok']}"
            pack_text = pack_path.read_text(encoding="utf-8-sig")
            check(f"WT24 {mode}: пак md — ссылка на копию относительная "
                  "от файла пака",
                  f']({_quote(rel_pack, safe="/")})' in pack_text,
                  [line for line in pack_text.splitlines()
                   if case["ok"] in line][:1])
            # задание владельца 13.12.2026: в паке md ссылки ведут в одну
            # папку «<имя пака>.files» (подпапка чата) — каждая решается
            # в существующий файл относительно файла пака, битых нет;
            # каждая копия в папке упомянута хотя бы одной ссылкой
            pack_links = [h for h in re.findall(
                              r"\[[^\]]*\]\(([^)]+)\)", pack_text)
                          if ".files/" in h]
            broken = sorted(h for h in pack_links
                            if not (pack_path.parent
                                    / unquote(h)).is_file())
            linked = {unquote(h) for h in pack_links}
            not_linked = sorted(
                p.relative_to(pack_path.parent).as_posix()
                for p in pf.rglob("*") if p.is_file()
                and p.relative_to(pack_path.parent).as_posix()
                not in linked)
            check(f"WT24 {mode}: пак md — каждая ссылка в «*.files» "
                  "ведёт на существующий файл (адрес раскодирован, "
                  "решён относительно файла пака), битых нет",
                  not broken, str(broken))
            check(f"WT24 {mode}: пак md — каждая копия в папке "
                  "«*.files» упомянута хотя бы одной ссылкой",
                  not not_linked, str(not_linked))
            # пак html: папка копий — СЕСТРА папки чатов; путь из файла
            # чата — «../», решается как браузер (bug22)
            res_ph = ad.export_single_file(
                con, tmp / f"wt24_pack_html_{mode}",
                ExportOptions(fmt="html", lang="1",
                              **column_fields("html", mode, flags_pack)))
            super_path = Path(res_ph["path"])
            pack_folder = super_path.parent / super_path.stem
            phf = super_path.parent / (super_path.stem + ".files")
            chat_html = next(pack_folder.glob("*копия*.html"))
            doc = chat_html.read_text(encoding="utf-8")
            # картинка в паке — ссылка на сам файл копии (текстовый файл
            # ведёт на страницу-просмотрщик рядом с копией)
            rel_chat = f"../{phf.name}/{subs[0]}/{case['pic']}"
            target = chat_html.parent / unquote(rel_chat)
            viewer_rel = (f"../{phf.name}/{subs[0]}/{case['ok']}"
                          ".viewer.html")
            check(f"WT24 {mode}: пак html — папка копий рядом с папкой "
                  "пака, ссылка из файла чата «../» и ведёт на файл "
                  "(решается как браузер); картинка — сам файл, "
                  "текстовый файл — просмотрщик",
                  phf.is_dir() and phf.parent == super_path.parent
                  and pack_folder != phf
                  and f'href="{_quote(rel_chat, safe="/")}"' in doc
                  and f'href="{_quote(viewer_rel, safe="/")}"' in doc
                  and target.is_file()
                  and (chat_html.parent / unquote(viewer_rel)).is_file(),
                  f"{phf} → {target}")
            check(f"WT24 {mode}: пак html — в папке пака только файлы "
                  "чатов, папки копий внутри нет",
                  all(p.parent == pack_folder
                      for p in pack_folder.iterdir()),
                  str([p.name for p in pack_folder.iterdir()
                       if p.is_dir()]))
        # р64 (E4): пустые чаты (fdel — 0 ходов, скрытый del) попадают
        # в пак при include_subagents (чекбокс «Показывать скрытые»)
        res_a2 = ada.export_single_file(cona, tmp / "pack_ac2",
                                        ExportOptions(fmt="md", lang="1"),
                                        include_subagents=True)
        pack_a2 = Path(res_a2["path"]).read_text(encoding="utf-8-sig")
        check("р64 (E4): пак AutoClaw — пустой чат с шапкой",
              'Чат: "Фикстура удалён"' in pack_a2
              and "Тип: del" in pack_a2,
              [l for l in pack_a2.splitlines() if "Фикстура удалён" in l][:2])
        # р64 (E5b): wfchld (zsub) — user-ход «КОНТЕКСТ», не «ВЫ»
        r_sub = adz.export_chat(conz, "zsub", out48,
                                ExportOptions(fmt="txt", lang="1"))
        sub_txt = Path(r_sub["path"]).read_text(encoding="utf-8-sig")
        check("р64 (E5b): wfchld — ход «КОНТЕКСТ», не «ВЫ»",
              "[1] КОНТЕКСТ" in sub_txt and "ВЫ —" not in sub_txt,
              sub_txt[:300])

        # --- include_subagents=False: скрытые чаты не попадают в пак (р37) ---
        res2 = adz.export_single_file(conz, tmp / "pack_nosub",
                                      ExportOptions(fmt="json", lang="1"))
        payload = json.loads(Path(res2["path"]).read_text(encoding="utf-8-sig"))
        ids = [s["session"]["id"] for s in payload["sessions"]]
        check("матрица: паковка без скрытых (р37, по умолчанию)",
              "zsub" not in ids and "zdel" not in ids and "zarch" not in ids
              and {"zmain", "ztask"} <= set(ids), str(ids))
        res3 = adz.export_single_file(conz, tmp / "pack_sub",
                                      ExportOptions(fmt="json", lang="1"),
                                      include_subagents=True)
        payload3 = json.loads(Path(res3["path"]).read_text(encoding="utf-8-sig"))
        ids3 = [s["session"]["id"] for s in payload3["sessions"]]
        check("матрица: паковка со скрытыми при include (р26/37)",
              "zsub" in ids3 and "zf1" in ids3 and "zf2" in ids3, str(ids3))

        ada.close(cona)
        adz.close(conz)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("-" * 60)
    print(f"Итого: PASS={PASS_COUNT}, FAIL={FAIL_COUNT}")
    for line in FAILURES:
        print(f"  провал: {line}")
    return 1 if FAIL_COUNT else 0


if __name__ == "__main__":
    sys.exit(main())

# -*- coding: utf-8 -*-
"""Самопроверка GUI: языки, сортировка ↑/↓, ☑-колонка, матрица, серия
экспорта, «всё в один файл», режим Zcode Chats (реальный), правки раунда 2,
раунды 7–13 («SQL база:», копия db+wal+shm, колонка «Обзор…»/«Экспорт SQL
базы»/«Donate» в панели; субпапки «AutoClaw SQL»/«ZCode SQL»/«AutoClaw
Chats»/«ZCode Chats»; без имени движка в статусе; /db в /list; Ctrl+C
статуса; копируемое окно ошибок; «Обновить чаты»/«Поиск чата»).

Окно создаётся скрытым (withdraw) — на экране ничего не мигает.
Запуск: python frontend\\tests\\gui_selftest.py
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "frontend"))
sys.path.insert(0, str(ROOT / "backend"))

import tkinter as tk
from tkinter import messagebox as _real_messagebox

from adapter import ExportOptions, adapter_for
import config
import db_profiles
import filekit  # 2.30b (WT28): подставной адаптер пишет файлы настоящим write_export
import i18n
import job_runner as jr  # 2.30b (WT28): runner с малыми ожиданиями ступеней
import labels  # 2.29b: запас ключей экспорта (exp_*) для проверок 7.3
import app as app_module
from app import BRAND, CHECK_OFF, CHECK_ON, App
from gui import jobs as jobs_module  # 2.30b (WT28): STOP_BUTTON_MS
from i18n import tr

# Диалоги в скрытом окне никто не закроет — глушим.
app_module.messagebox.showwarning = lambda *a, **k: None
app_module.messagebox.showerror = lambda *a, **k: None
app_module.messagebox.askyesno = lambda *a, **k: True

# Окно ошибок (раунд 13) — Toplevel не должен всплывать в скрытом прогоне;
# записываем вызовы и проверяем содержимое.
ERROR_WINDOWS: list[tuple[str, str]] = []


def _fake_error_window(self, title: str, text: str) -> None:
    ERROR_WINDOWS.append((title, text))


app_module.App._show_error_window = _fake_error_window

TMP = ROOT / "frontend" / "tests" / "_tmp"
TMP_OUT = TMP / "selftest_out"
TMP_ZCODE = TMP / "selftest_zcode"

# 2.30b (WT26): серые клетки матрицы («неприменимо»): BOM в JSON и HTML
# (BOM к ним не относится) и «Копировать файлы чата» во всех четырёх
# столбцах (в MD/TXT/JSON неприменим; в HTML заработает в WT24)
GREY_CELLS_26 = (("bom", "json"), ("bom", "html"))

# 2.30b (WT28): три надписи кнопки «Прервать экспорт» — тексты утверждены
# владельцем 09.12.2026 (план, Р7.12.6. (1), (2), (10)); 1=ru, 2=en, 3=zh
WT28_BUTTON = {
    "1": "Прервать экспорт", "2": "Stop export", "3": "中止导出"}
WT28_STOPPED = {
    "1": "Экспорт прерван: готово 2 файл(ов) из 5, ошибок: 1",
    "2": "Export stopped: 2 file(s) of 5, 1 failed",
    "3": "导出已中止：共 5 个文件，已完成 2 个，1 个错误"}
WT28_STOP_FAILED = {
    "1": "Экспорт прерван, но остановить сбойный поток не удалось — "
         "перезапустите программу",
    "2": "Export stopped, but the stuck worker thread could not be stopped "
         "— restart the program",
    "3": "导出已中止，但无法终止卡住的工作线程——请重启程序"}

# Детерминированность (раунд 12/19: ExportChat.cfg портативный): изолируем
# от реальных файлов пользователя (ExportChat.cfg и db_profiles.cfg).
TMP.mkdir(parents=True, exist_ok=True)
os.environ["EXPORTCHAT_CONFIG_DIR"] = str(TMP)
# р76: как и db_profiles — ЧИСТЫЙ первый запуск: старый cfg из
# персистентной TMP нёс бы прошлый last_mode; создаём с дефолтами
cfg76 = TMP / "ExportChat.cfg"
if cfg76.exists():
    cfg76.unlink()
cfg76.write_text(
    json.dumps(config.DEFAULTS, ensure_ascii=False), encoding="utf-8-sig")
# р72: наоборот — ЧИСТЫЙ сценарий «нет файла» (как у владельца): убираем
# db_profiles.cfg (и .err) до прогона; App создаст заводской и отложит
# жёлтую заметку dbp_missing — самотест её проверяет (ниже, р72)
for leftover in ("db_profiles.cfg", "db_profiles.cfg.err"):
    path = TMP / leftover
    if path.exists():
        path.unlink()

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


def new_lang_text(num: str, name: str, **overrides: str) -> str:
    """Текст языкового файла НОВОГО формата (WT20; 2.28b — версия 2):
    «_version» = i18n.FILE_FORMAT, «lang_name», все ключи встроенного
    запаса номера (надписи и оформление fmt_*); overrides — правки по
    ключам. Правки lang-файлов в самотесте — JSON."""
    import labels
    doc: dict = {"_version": i18n.FILE_FORMAT, "lang_name": name}
    doc.update({k: v for k, v in i18n.BUILTIN[num].items()
                if k != "lang_name"})
    doc.update(labels.BUILTIN[num])
    doc.update(overrides)
    return "// правка самотеста\n" + json.dumps(doc, ensure_ascii=False) + "\n"


def wait_idle(app: App, timeout: int = 180) -> bool:
    """Ждать (до timeout сек), пока серия экспорта и очередь заданий
    опустеют (крутить _poll вручную — mainloop нет); True — дождались."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        app._poll()
        if app._batch is None and not app.runner.busy():
            return True
        time.sleep(0.05)
    return False


class _PlanAdapter230B:
    """Подставной адаптер сценариев «Прервать экспорт» (2.30b, WT28): пять
    методов протокола; элемент № n серии ведёт себя по plan[n-1]:
    «ok» — настоящий файл stop<n>.md (filekit.write_export) в folder;
    «fail» — AdapterError (ошибка элемента); «loop» — вечный цикл обычного
    кода с предохранителем (зацикливание вида bug46: ступень 2); «sleep» —
    системный вызов time.sleep(3) (ступень 3 «не вышло»). count — сколько
    элементов начато; reached — событие «зацикленный/спящий элемент
    начался» (сценарий ждёт его перед нажатием кнопки)."""

    def __init__(self, folder: Path, plan: list) -> None:
        """Запомнить папку вывода и план элементов."""
        self.folder, self.plan = folder, plan
        self.count = 0
        self.warnings: list = []
        self.reached = threading.Event()

    def open(self, db_path, *, lang: str = "1") -> object:
        """База не нужна: соединение — пустой объект."""
        return object()

    def close(self, con) -> None:
        """Закрывать нечего."""

    def list_chats(self, con, index_db=None, *, lang: str = "1") -> list:
        """Списка у подставного адаптера нет."""
        return []

    def export_chat(self, con, chat_id, out_dir, options,
                    index_db=None) -> dict:
        """Один элемент серии — по плану."""
        self.count += 1
        act = self.plan[min(self.count, len(self.plan)) - 1]
        if act == "fail":
            raise jr.AdapterError(f"сбой элемента {self.count}")
        if act in ("loop", "sleep"):
            self.reached.set()
        if act == "loop":
            deadline = time.monotonic() + 20      # предохранитель проверки
            out: list[str] = []
            while time.monotonic() < deadline:
                out.append("<p></p>\n")
        if act == "sleep":
            try:
                time.sleep(3)
            except BaseException:
                pass                             # позднее внедрённое исключение
        path = filekit.write_export(self.folder / f"stop{self.count}.md",
                                    f"тело {self.count}", "md", False)
        return {"path": str(path), "requests": 1}


def main() -> int:
    """Прогон самотеста GUI без mainloop: окно собирается, сценарии
    переключений/копирования/экспорта идут на update()-цикле; код 0 —
    провалов нет (итог — в выводе)."""
    root = tk.Tk()
    root.withdraw()
    # р82 (фикс самотеста): стартовый диалог импорта («Отсутствует копия —
    # импортировать?») с р72 собственный (_dialog → wait_window) — без
    # mainloop его никто не закроет. Прежде проходило ВСЛЕПУЮ: в
    # персистентной _tmp оставалась AutoClawData прошлых прогонов и диалог
    # не возникал; после чистки _tmp юнитами — зависание. Отвечаем «Да»
    # на уровне класса (мок askyesno р46 умер вместе с messagebox в р72).
    app_module.App._dialog = (lambda self, kind, text,
                              yes_no=False: True)
    # WT19 (2.25b): заводские языковые файлы в песочнице — без них старт
    # добавлял бы заметку об ошибке lang.1 («файл не найден») и менял
    # startup-ноты р72/р73; в песочнице файлы заводские, ошибки нет
    for _slot in i18n.LANG_SLOTS:
        i18n.write_factory(_slot, TMP / f"lang.{_slot}")
    app = App(root, persist_config=False)
    first_mode = app.mode_var.get()  # р82: стартовый режим — до переключений

    # --- р72: dbp_missing — жёлтый СТАТУС (не окно), переживает список ---
    check("р72: db_profiles.cfg отсутствовал → заводской создан при старте",
          (TMP / "db_profiles.cfg").is_file())
    # р73 (владелец): нота видна СРАЗУ (до диалога/списка), жёлтым
    check("р73: dbp_missing — жёлтый статус СРАЗУ при старте",
          "записан заводской" in app.status_lbl.cget("text")
          and str(app.status_lbl.cget("foreground")).lower() == "#a05a00",
          f"{app.status_lbl.cget('foreground')} | "
          f"{app.status_lbl.cget('text')}")
    check("р73: dbp-нота НЕ в отложенных заметках (не повторится)",
          app._notes == [], str(app._notes))
    app._on_list_ready([])
    check("р73: после загрузки списка — обычный статус (нота не лезет)",
          "записан заводской" not in app.status_lbl.cget("text"),
          app.status_lbl.cget("text"))

    # --- bug20 (S1): путь заметок minimal-импорта — без NameError ---
    # р65: import_done с minimal=True (нет 2-й базы ZCode) кладёт заметку
    # «минимального состава» в _notes; _on_list_ready печатает её жёлтым
    # (WARN_FG). В 2.21b WARN_FG в импорте jobs.py отсутствовал —
    # NameError, перехват _poll; статус красный, заметка терялась.
    _min_err = None
    try:
        app._notes.append(tr("status_import_minimal"))
        app._on_list_ready([])
    except Exception as exc:  # до правки — NameError: WARN_FG
        _min_err = exc
    check("№20: minimal-заметка — _on_list_ready без NameError",
          _min_err is None, repr(_min_err))
    check("№20: minimal-заметка — жёлтый статус (WARN_FG)",
          _min_err is None
          and tr("status_import_minimal") in app.status_lbl.cget("text")
          and str(app.status_lbl.cget("foreground")).lower() == "#a05a00",
          f"{_min_err} | {app.status_lbl.cget('text')} | "
          f"{app.status_lbl.cget('foreground')}")
    check("№20: заметка израсходована (не повторится при загрузке)",
          app._notes == [], str(app._notes))

    # --- S1 (2.22b): предупреждения «тихих мест» в строке состояния ---
    # после загрузки списка с предупреждением — текст в статусе и цвет
    # WARN_FG; на нормальной базе — «Диалогов: N» как прежде (зелёным)
    app._on_list_ready([], [("table", "model_usage")])
    check("S1: статус с предупреждением — текст warn_no_table в статусе",
          tr("warn_no_table", name="model_usage")
          in app.status_lbl.cget("text"),
          app.status_lbl.cget("text"))
    check("S1: статус с предупреждением — цвет WARN_FG",
          str(app.status_lbl.cget("foreground")).lower() == "#a05a00",
          str(app.status_lbl.cget("foreground")))
    app._on_list_ready([])
    check("S1: нормальная база — обычный статус «Диалогов: N», без текста",
          tr("status_loaded", n=app._chat_count())
          in app.status_lbl.cget("text")
          and "нет таблицы" not in app.status_lbl.cget("text")
          and str(app.status_lbl.cget("foreground")).lower() != "#a05a00",
          f"{app.status_lbl.cget('text')} | "
          f"{app.status_lbl.cget('foreground')}")

    # --- р72: диалоги собственные — текст копируется, Да/Нет работают ---
    top, result, tw = app._build_dialog("warn", "DLG-MARK-72", yes_no=True)
    check("р72: _dialog — Text-виджет с текстом (выделяется/копируется)",
          tw.get("1.0", "end").strip() == "DLG-MARK-72"
          and tw.cget("state") == "disabled")
    def all_buttons(widget):
        """Все tk.Button в дереве виджетов, рекурсивно."""
        found = []
        for child in widget.winfo_children():
            if isinstance(child, tk.Button):
                found.append(child)
            found += all_buttons(child)
        return found

    buttons72 = all_buttons(top)
    yes_btn = [b for b in buttons72 if b.cget("text") == "Да"]
    check("р72: кнопки диалога локализованы (Да/Нет)",
          sorted(b.cget("text") for b in buttons72) == ["Да", "Нет"],
          [b.cget("text") for b in buttons72])
    yes_btn[0].invoke()
    check("р72: «Да» возвращает True", result["choice"] == 1)
    top2, result2, _tw2 = app._build_dialog("error", "ERR-72", False)
    ok_btn = all_buttons(top2)[0]
    ok_btn.invoke()
    check("р72: ОК-диалог — одна кнопка, выбор 1",
          result2["choice"] == 1 and not top2.winfo_exists())

    # --- р75: «Копировать текст» по правому клику из любого элемента ---
    check("р75: _widget_text — текст кнопки/метки читается",
          app._widget_text(app.btn_refresh) != ""
          and app._widget_text(app.tree) == "",
          app._widget_text(app.btn_refresh))
    app._to_clipboard("MARK-75")
    check("р75: _to_clipboard кладёт в буфер",
          root.clipboard_get() == "MARK-75", root.clipboard_get())
    check("р76: пункт «все надписи окна» убран (метода нет)",
          not hasattr(app, "_copy_all_texts")
          and "m_copy_window" not in i18n.BUILTIN["1"])

    # --- р77: смена языка — статус переводится; старого меню нет ---
    check("р77: старое меню статуса удалено",
          not hasattr(app, "status_menu")
          and not hasattr(app, "_copy_title"))
    app._apply_language()
    check("р77: смена языка — dbp-нота остаётся (переведённой)",
          "заводской" in app.status_lbl.cget("text"),
          app.status_lbl.cget("text"))
    app._on_list_ready([])
    app._apply_language()
    check("р77: смена языка — статус списка на новом языке",
          app._chat_count() >= 0 and app.status_lbl.cget("text") != "",
          app.status_lbl.cget("text"))

    # --- р78: правый клик по таблице — строка ПОД КЛИКОМ ---
    iid1 = app.tree.insert("", "end", values=("T78-a", "x", "y"))
    root.deiconify()          # bbox требует отрисовки — показать на миг
    app.tree.update()
    bbox = app.tree.bbox(iid1)
    check("р78: _tree_row_text — текст строки под кликом",
          bbox and app._tree_row_text(app.tree, bbox[1] + 1) == "T78-a | x | y",
          str(bbox))
    check("р78: клик мимо строк — пусто (уйдёт в меню заголовка)",
          app._tree_row_text(app.tree, 4000) == "")
    # р79: клик на ЗАГОЛОВКЕ — текст колонки; список чатов без скрытых
    app.rows = [{"id": "r79a", "hidden": False},
                {"id": "r79h", "hidden": True}]
    app.rows_by_id = {r["id"]: r for r in app.rows}
    app.tree.delete(*app.tree.get_children(""))
    app.tree.insert("", "end", iid="r79a", values=("V79-a", "p", "t"))
    app.tree.insert("", "end", iid="r79h", values=("V79-hidden", "p", "del"))
    app.tree.update()
    head_y = 4
    check("р79: identify_region на заголовке — heading",
          app.tree.identify_region(30, head_y) == "heading",
          app.tree.identify_region(30, head_y))
    heads80 = app._tree_headings_text(app.tree)
    check("р80: заголовки ВСЕХ колонок через « | »",
          " | " in heads80 and len(heads80.split(" | ")) >= 2,
          heads80)
    list_text = app._chat_list_text()
    check("р79: _chat_list_text — шапка + чаты БЕЗ скрытых",
          "V79-a" in list_text and "V79-hidden" not in list_text
          and list_text.splitlines()[0].count(" | ") >= 2,
          list_text[:200])
    app.tree.delete(*app.tree.get_children(""))
    app.rows, app.rows_by_id = [], {}
    root.withdraw()

    # Детерминированность: не зависим от реального конфига пользователя.
    # 2.30b (WT26): столбцов четыре; bom применим только к md/txt (в json
    # и html клетка серая — значение выключено)
    for fmt in config.FORMATS:
        for key in config.OPTION_KEYS:
            app.opt_vars[fmt][key].set(
                fmt in ("md", "txt") if key == "bom" else False)
    app.fmt_vars["md"].set(True)
    app.fmt_vars["txt"].set(True)
    app.fmt_vars["json"].set(False)
    app.single_var.set(False)
    app.show_hidden_var.set(False)
    app.tool_limit_var.set("1000")
    app._update_limit_state()

    # --- р46: стартовый импорт локальной копии (диалоги auto-Да — мок
    # класса в начале main; мастер — реальный автоклава, автопоиск).
    # р82 (фикс): с р76 старт в Zcode и при ЧИСТОЙ _tmp копию AutoClaw
    # никто не создаёт — переключаем режим явно, как радиокнопка.
    # 2.05b (KNOWN_BUGS bug8): стартовая проверка запланирована таймером Tk
    # (after 600 мс) и срабатывает на первом же update() — при медленном
    # старте (нагрузка на машину) ещё ДО этого места: окно импортирует
    # копию ZCode фоном. Переключение режима в этот момент ставит отмену,
    # а импорт AutoClaw отбрасывается — исполнитель занят (app._start_import
    # молча выходит). Поэтому: дождаться простоя, затем вернуть списку то
    # состояние, какое здесь было всегда, — «ещё не загружен» (тот же сброс,
    # что выше после проверок р78–80). Без сброса первое посещение Zcode
    # ниже восстановило бы прежнее выделение, и «первый чат отмечен» падал
    # бы, если сортировка к тому моменту изменилась.
    wait_idle(app, 600)            # стартовый импорт ZCode + список из копии
    app.rows, app.rows_by_id, app.checked = [], {}, set()
    app.mode_var.set("autoclaw")
    app._on_mode_change()
    app._startup_data_check()      # локальной копии нет → вопрос → импорт
    ok = wait_idle(app, 600)       # импорт + автозагрузка списка из копии
    check("р46: локальная копия AutoClaw создана при старте",
          ok and config.local_db_path("autoclaw").is_file(),
          str(config.local_db_path("autoclaw")))

    # --- языки: брендинг статичен, пояснение переводится ---
    print("Языки и заголовок")
    for lang in i18n.LANG_SLOTS:      # 1=ru, 2=en, 3=zh (WT19)
        i18n.set_lang(lang)
        app._apply_language()
        check(f"язык {lang}: заголовок с версией (раунд 14)",
              root.title() == f"{BRAND} ver. {app_module.APP_VERSION}"
                              f" - {tr('title_explain')}")
        check(f"язык {lang}: кнопки",
              app.btn_refresh.cget("text") == tr("refresh")
              and app.btn_export_selected.cget("text") == tr("btn_export_selected"))
        check(f"язык {lang}: база/donate",
              app.btn_sql_db.cget("text") == tr("btn_db")
              and app.btn_output_folder.cget("text") == tr("btn_output_folder")
              and app.btn_donate.cget("text") == tr("btn_donate"))
        # р77: старое меню статуса удалено — статус переводится целиком
        check(f"язык {lang}: статус переводится (_apply_language)",
              app.status_lbl.cget("text") != "" or app._dbp_note == "",
              app.status_lbl.cget("text"))
        # 2.30b (WT28): три надписи кнопки «Прервать экспорт» — на каждом
        # языке дословно (тексты владельца); надпись кнопки во время
        # остановки при смене языка остаётся надписью остановки
        check(f"язык {lang}: WT28 — «Прервать экспорт», статус остановки "
              "и предупреждение — дословно",
              tr("btn_stop_export") == WT28_BUTTON[lang]
              and tr("status_batch_stopped", ok=2, total=5, err=1)
              == WT28_STOPPED[lang]
              and tr("status_stop_failed") == WT28_STOP_FAILED[lang],
              f"{tr('btn_stop_export')!r} | "
              f"{tr('status_batch_stopped', ok=2, total=5, err=1)!r}")
        app._stop_armed = True             # кнопка в роли остановки
        app._apply_language()
        check(f"язык {lang}: WT28 — смена языка при идущем экспорте: кнопка "
              "остаётся «Прервать экспорт» на новом языке",
              app.btn_export_selected.cget("text") == WT28_BUTTON[lang],
              app.btn_export_selected.cget("text"))
        app._stop_armed = False
        app._apply_language()
    i18n.set_lang("1")
    app._apply_language()

    # --- Я4 (раунд 18; раунд 20: кнопка «…в один файл» стала чекбоксом) —
    # Сайт/Donate/Открыть папку экспорта — одной ширины на всех языках ---
    check("ширина Сайт/Donate/Открыть папку экспорта одинакова (р18/20)",
          app.btn_site.cget("width")
          == app.btn_donate.cget("width")
          == app.btn_open_folder.cget("width")
          and int(app.btn_site.cget("width") or 0) > 0,
          f"{app.btn_site.cget('width')} / {app.btn_donate.cget('width')} / "
          f"{app.btn_open_folder.cget('width')}")

    # --- раунды 7–14: блок базы и компоновка низа окна ---
    check("URL Donate", app_module.DONATE_URL == "https://www.paypal.me/vmgames/5")
    # р36: номер версии называет владелец — проверка без конкретного номера
    check("титул содержит версию (раунд 14/19–36)",
          root.title() == f"{BRAND} ver. {app_module.APP_VERSION}"
                          f" - {tr('title_explain')}"
          and bool(app_module.APP_VERSION) and " ver. " in root.title(),
          root.title())
    # --- релиз 1.27 (раунд 22): текст подсказки BOM удалён; виджет-пустышка
    # держит ячейку — блок «SQL база» не сдвинут ---
    check("р44: ячейка пустышки занята кнопкой пресета (под матрицей)",
          not hasattr(app, "hint_bom") and hasattr(app, "btn_as_model")
          and app.btn_as_model.master is app.matrix_labels["bom"].master
          and app.btn_as_model.cget("text") == tr("btn_as_model"),
          app.btn_as_model.cget("text"))
    check("кнопки базы (р46): «Путь к SQL базе»/«Обновить SQL базу», "
          "старые удалены",
          app.btn_output_folder.winfo_exists()
          and app.btn_sql_db.winfo_exists()
          and tr("btn_output_folder") == "Папка экспорта"
          and tr("btn_db") == "Путь к SQL базе"
          and tr("refresh") == "Обновить SQL базу"
          and not hasattr(app, "btn_export_db")
          and not hasattr(app, "btn_db2"))
    check("старые виджеты удалены (Обзор…/надписи/подсказка)",
          not hasattr(app, "btn_browse_output")
          and not hasattr(app, "btn_browse_db")
          and not hasattr(app, "lbl_db") and not hasattr(app, "lbl_output")
          and not hasattr(app, "hint_db"))
    dbe = app.db_entry.grid_info()
    # р49 (я5/я6): поле пути — ПОД кнопкой (левые края совпадают, вся
    # ширина), «Обновить SQL базу» — справа от «Путь к SQL базе»
    brf = app.btn_refresh.grid_info()
    check("р49: поле пути под кнопкой (row=1, colspan 2, ew, тот же фрейм)",
          dbe["row"] == 1 and dbe["column"] == 0
          and dbe["columnspan"] == 2 and dbe["sticky"] == "ew"
          and app.btn_sql_db.master is dbe["in"],
          str(dbe))
    check("р50: «Обновить SQL базу» справа от «Путь к SQL базе», правый край по полю (sticky e)",
          app.btn_sql_db.grid_info()["row"] == 0
          and app.btn_sql_db.grid_info()["column"] == 0
          and brf["row"] == 0 and brf["column"] == 1
          and brf["sticky"] == "e"
          and app.btn_refresh.master is app.btn_sql_db.master,
          str(brf))
    # р51–р54: видимая рамка — 8 зон захвата (р54: 8px везде, кант
    # #e2e2e2; отступы контента 20px — канты не накрывают виджеты)
    handles = getattr(app, "_resize_handles", {})
    n_h = int(handles["n"].place_info()["height"] or 0)
    se_w = int(handles["se"].place_info()["width"] or 0)
    check("р54: рамка окна — 8 зон по 8px, кант #e2e2e2",
          len(handles) == 8
          and str(handles["se"].cget("cursor")) == "bottom_right_corner"
          and str(handles["n"].cget("cursor")) == "top_side"
          and n_h == 8 and se_w == 8
          and str(handles["n"].cget("background")) == "#e2e2e2"
          and handles["se"].winfo_exists(),
          f"n_h={n_h}, se_w={se_w}, "
          f"bg={handles['n'].cget('background') if handles else '-'}")
    # р54: кант не перекрывает элементы GUI — отступы краевых фреймов
    # (top/main/actions, по 20px с р53) больше толщины полосы (8px)
    top_f = app.lbl_search.master            # верхняя строка
    main_f = app.tree.master.master          # таблица → main
    act_f = app.btn_select_all.master        # нижний ряд действий
    tp, mp, ap = (top_f.cget("padding"), main_f.cget("padding"),
                  act_f.cget("padding"))
    check("р54: кант 8px не перекрывает виджеты — отступы краёв ≥ 8px",
          tp[0] >= 8 and tp[1] >= 8 and tp[2] >= 8
          and mp[0] >= 8 and mp[2] >= 8
          and ap[0] >= 8 and ap[1] >= 8,
          f"top={tp}, main={mp}, actions={ap}")
    # р55: нижний ряд — в actions (не у границы отдельным фреймом):
    # прогресс под «Папка экспорта», «Vadim R.M. …» под «Donate»,
    # статус между ними
    pg, sg, site_g = (app.progress.grid_info(),
                      app.status_lbl.grid_info(),
                      app.btn_site.grid_info())
    check("р55: прогресс точно под «Папкой экспорта» (row2/col0; 2.29b: "
          "ряд пути — pathrow в том же actions)",
          pg["row"] == 2 and pg["column"] == 0
          and app.btn_output_folder.master.master
          is app.progress.master,
          str(pg))
    check("р55: «Vadim R.M. …» в строке статуса (row2/col9; 2.29b: Donate "
          "в pathrow, прижата вправо)",
          site_g["row"] == 2 and site_g["column"] == 9
          and app.btn_donate.master is app.output_entry.master
          and app.btn_site.master is app.progress.master,
          str(site_g))
    check("р55: статус-строка между ними (row2, cols1-6, тянется)",
          sg["row"] == 2 and sg["column"] == 1
          and (sg["columnspan"] or 0) >= 6 and sg["sticky"] == "ew",
          str(sg))
    # --- 2.35rc (bug78): минимальная высота окна — та, при которой видны
    # все элементы: под полем «Путь к SQL базе» пустого места нет (прежде
    # жёстко 560 px — лишних 105 px ≈ пять строк списка) ---------------
    print("2.35rc (bug78): минимальная высота окна")
    _top78 = app.radio_zcode.master
    _main78 = app.tree.master.master
    _act78 = app.btn_select_all.master
    _right78 = app.btn_as_model.master.master
    _dbf78 = app.db_entry.master
    _mw78, _mh78 = root.minsize()
    check("2.35rc (bug78): минимальная высота = верхняя строка + центр + "
          "низ (сумма высот виджетов окна)",
          _mh78 == (_top78.winfo_reqheight() + _main78.winfo_reqheight()
                    + _act78.winfo_reqheight()),
          f"{_mh78} / {_top78.winfo_reqheight()} + "
          f"{_main78.winfo_reqheight()} + {_act78.winfo_reqheight()}")
    check("2.35rc (bug78): центр не ниже правой панели (матрица + блок "
          "базы); минимум меньше прежних 560 px",
          _main78.winfo_reqheight() >= _right78.winfo_reqheight()
          and 300 < _mh78 < 560,
          f"{_main78.winfo_reqheight()} / {_right78.winfo_reqheight()} "
          f"/ {_mh78}")
    root.deiconify()
    root.update()
    check("2.35rc (bug79): первый запуск (в песочнице нет сохранённой "
          "геометрии) — окно открывается минимального размера, все "
          "элементы видны",
          _mw78 < 1281 and _mh78 < 560 and _mw78 >= 900
          and root.winfo_width() == _mw78 and root.winfo_height() == _mh78,
          f"{root.winfo_width()}x{root.winfo_height()} / "
          f"min={_mw78}x{_mh78}")
    check("2.35rc (bug78): окно минимального размера — под полем «Путь к "
          "SQL базе» пустого места нет (панель кончается на его нижнем "
          "крае)",
          _right78.winfo_height() == _dbf78.winfo_y() + _dbf78.winfo_height()
          and _main78.winfo_height() == _right78.winfo_height()
          and root.winfo_height() == _mh78 and root.winfo_width() == _mw78,
          f"right={_right78.winfo_height()} "
          f"dbf_bottom={_dbf78.winfo_y() + _dbf78.winfo_height()} "
          f"main={_main78.winfo_height()} "
          f"root={root.winfo_width()}x{root.winfo_height()}")
    _rx78, _ry78 = root.winfo_rootx(), root.winfo_rooty()
    check("2.35rc (bug78): в окне минимального размера видны строки списка "
          "и все кнопки по краям (сайт — снизу, папка экспорта и Donate — "
          "справа)",
          app.tree.winfo_height() >= 100
          and app.btn_site.winfo_rooty() + app.btn_site.winfo_height()
          <= _ry78 + root.winfo_height()
          and app.btn_open_folder.winfo_rootx()
          + app.btn_open_folder.winfo_width()
          <= _rx78 + root.winfo_width()
          and app.btn_donate.winfo_rootx() + app.btn_donate.winfo_width()
          <= _rx78 + root.winfo_width(),
          f"tree_h={app.tree.winfo_height()} "
          f"site_bottom={app.btn_site.winfo_rooty() + app.btn_site.winfo_height()} "
          f"root_bottom={_ry78 + root.winfo_height()} "
          f"folder_right={app.btn_open_folder.winfo_rootx() + app.btn_open_folder.winfo_width()} "
          f"root_right={_rx78 + root.winfo_width()}")
    root.geometry(f"{_mw78 - 80}x{_mh78 - 80}+100+100")
    root.update()
    check("2.35rc (bug78): окно не сжимается ниже минимума",
          root.winfo_height() >= _mh78 and root.winfo_width() >= _mw78,
          f"{root.winfo_width()}x{root.winfo_height()} при "
          f"{_mw78 - 80}x{_mh78 - 80}")
    # геометрия сохранена в настройках — она по-прежнему имеет приоритет
    _saved_geom78 = app.cfg.get("window_geometry", "")
    app.cfg["window_geometry"] = "1100x700+30+40"
    app._restore_geometry()
    root.update()
    check("2.35rc (bug79): геометрия из настроек — приоритет (окно "
          "1100×700, а не минимальное)",
          root.winfo_width() == 1100 and root.winfo_height() == 700,
          f"{root.winfo_width()}x{root.winfo_height()}")
    app.cfg["window_geometry"] = _saved_geom78
    # р53/р55: имитация захвата-перетаскивания за юго-восточный угол —
    # окно обязано увеличиться на дельту (клавиша регресса «не двигает»).
    # р55: motion только НАКАПЛИВАЕТ цель (geometry не дёргается на
    # каждый шаг), отпускание применяет финал сразу.
    # event_generate не доставляет события withdrawn-окну — показываем
    # (deiconify) на время пробы, затем прячем снова
    root.geometry("1000x700+100+100")
    root.deiconify()
    root.update()
    handles["se"].event_generate("<ButtonPress-1>", rootx=1100, rooty=800)
    handles["se"].event_generate("<B1-Motion>", rootx=1150, rooty=850)
    _t = getattr(app, "_resize_target", "") or ""
    check("р55: во время тяги geometry не дёргается (цель накоплена)",
          root.winfo_width() == 1000
          and _t.startswith("1050x750+")   # позиция не меняется (стороны e/s)
          and getattr(app, "_resize_scheduled", False) is True,
          f"target={_t or '-'}")
    for _ in range(5):  # поток событий — цель перезаписывается
        handles["se"].event_generate("<B1-Motion>", rootx=1160, rooty=860)
    handles["se"].event_generate("<ButtonRelease-1>", rootx=1160, rooty=860)
    root.update()
    check("р53: drag за угол меняет размер окна (финал применён)",
          root.winfo_width() == 1060 and root.winfo_height() == 760,
          f"{root.winfo_width()}x{root.winfo_height()}")
    check("р53: после отпускания состояние тянущего сброшено",
          getattr(app, "_resize_state", (None,))[0] == "se"
          and not handles["se"].grab_current()
          and getattr(app, "_resize_target", None) is None
          and getattr(app, "_resize_skip_fit", True) is False,
          f"state={getattr(app, '_resize_state', '-')}")
    # --- bug48 (2.31b шаг 2, 2.32b шаг 9): тяга за внутреннюю рамку —
    # ширины столбцов пересчитываются так же, как при изменении размера
    # рамкой Windows (путь <Configure> на таблице). 2.32b (шаг 9, слова
    # владельца): ПОСРЕДИ тяги столбцы пересчитываются таймером — не
    # чаще раза в 100 мс (_RESIZE_FIT_MS), в обход пропуска р55;
    # событие <Configure> при тяге по-прежнему пропускается. Конец
    # тяги — тот же пересчёт ПОСЛЕ оседания геометрии (after_idle,
    # как _apply_resize), он доводит его и без <Configure> после
    # отпускания, и когда тяга закончилась без движения; отложенный
    # таймер при отпускании снят.
    print("bug48: тяга за внутреннюю рамку — посреди тяги таймером раз "
          "в 100 мс, конец как у пути <Configure>")
    _b48_cols = ("check", "project", "title", "type", "requests", "tokens",
                 "updated", "created")

    def _b48_reset() -> dict:
        """Окно 1000x700, стартовый пересчёт — вернуть ширины по умолчанию."""
        root.geometry("1000x700+100+100")
        root.update()
        app._fit_width = None
        app._fit_columns()
        root.update()
        return {c: app.tree.column(c)["width"] for c in _b48_cols}

    # (а) эталон — путь рамки Windows: прямой geometry(), пересчёт идёт
    # по привязке <Configure> на таблице
    _b48_reset()
    root.geometry("1040x740+100+100")
    root.update()
    _b48_ref_w = app.tree.winfo_width()
    _b48_ref = {c: app.tree.column(c)["width"] for c in _b48_cols}
    check("bug48: путь <Configure> (рамка Windows) — столбцы заняли всю "
          "ширину таблицы",
          abs(sum(_b48_ref.values()) - _b48_ref_w) <= 7,
          f"сумма={sum(_b48_ref.values())}, ширина={_b48_ref_w}")
    # (б) та же цель тягой за юго-восточный угол: посреди тяги столбцы
    # пересчитываются ТОЛЬКО таймером (не чаще раза в 100 мс, в обход
    # пропуска р55) и по фактической ширине после применённой геометрии —
    # результат тот же, что у пути <Configure>; конец тяги — как прежде,
    # отложенный таймер снят
    _b48_base = _b48_reset()
    # эталон для промежуточного размера 1020x720 — путь рамки Windows;
    # эталон финала — путь рамки с ТЕМИ ЖЕ двумя остановками (пропорции
    # после двух пересчётов отличаются от прямого пути на округление)
    root.geometry("1020x720+100+100")
    root.update()
    _b48_mid = {c: app.tree.column(c)["width"] for c in _b48_cols}
    root.geometry("1040x740+100+100")
    root.update()
    _b48_ref2 = {c: app.tree.column(c)["width"] for c in _b48_cols}
    _b48_reset()
    check("bug48: интервал таймерного пересчёта — 100 мс, атрибут класса",
          type(app)._RESIZE_FIT_MS == 100 and app._RESIZE_FIT_MS == 100,
          repr(getattr(app, "_RESIZE_FIT_MS", None)))
    app._RESIZE_FIT_MS = 400  # в пробе интервал увеличен: долгий update()
    # (перекладка окна) не должен съедать интервал — «до истечения» и
    # «по истечении» проверяются без гонки с реальным временем
    handles["se"].event_generate("<ButtonPress-1>", rootx=1100, rooty=800)
    root.update()
    handles["se"].event_generate("<B1-Motion>", rootx=1120, rooty=820)
    root.update()  # геометрия применилась, таймер (400 мс) ещё не истёк
    check("bug48: посреди тяги до истечения таймера столбцы ещё прежние "
          "(р55 — <Configure> пропускается), таймер заведён",
          {c: app.tree.column(c)["width"] for c in _b48_cols} == _b48_base
          and getattr(app, "_resize_skip_fit", False) is True
          and getattr(app, "_drag_fit_after", None) is not None,
          f"skip={getattr(app, '_resize_skip_fit', None)}, "
          f"after={getattr(app, '_drag_fit_after', None)}")
    time.sleep(0.5)  # bug48 (2.32b): таймер истёк — пересчёт по таймеру
    root.update()
    _b48_mid_now = {c: app.tree.column(c)["width"] for c in _b48_cols}
    check("bug48: по истечении таймера столбцы как у пути <Configure> "
          "для размера тяги",
          _b48_mid_now == _b48_mid, str(_b48_mid_now))
    handles["se"].event_generate("<B1-Motion>", rootx=1140, rooty=840)
    root.update()  # новое движение в пределах интервала: пересчёта нет
    check("bug48: чаще раза за интервал пересчёта нет — столбцы ещё "
          "промежуточные",
          {c: app.tree.column(c)["width"] for c in _b48_cols} == _b48_mid,
          "")
    time.sleep(0.5)
    root.update()  # второй таймер истёк — столбцы у цели 1040x740
    check("bug48: второй пересчёт — столбцы как у пути <Configure> с теми "
          "же двумя остановками",
          {c: app.tree.column(c)["width"] for c in _b48_cols} == _b48_ref2,
          str({c: app.tree.column(c)["width"] for c in _b48_cols}))
    handles["se"].event_generate("<ButtonRelease-1>", rootx=1140, rooty=840)
    root.update()
    time.sleep(0.06)  # bug48: повтор пересчёта (after 25 мс) — сошёлся
    root.update()
    del app._RESIZE_FIT_MS  # дальше — значение класса (100 мс)
    _b48_drag_w = app.tree.winfo_width()
    check("bug48: конец тяги — окно у цели (1040×740)",
          root.winfo_width() == 1040 and root.winfo_height() == 740,
          f"{root.winfo_width()}x{root.winfo_height()}")
    check("bug48: после отпускания отложенного таймера нет, итог — "
          "как у пути <Configure> с теми же остановками",
          getattr(app, "_drag_fit_after", None) is None
          and _b48_drag_w == _b48_ref_w
          and {c: app.tree.column(c)["width"] for c in _b48_cols}
          == _b48_ref2,
          f"after={getattr(app, '_drag_fit_after', None)}, "
          f"{_b48_drag_w} != {_b48_ref_w}")
    check("bug48: база пересчёта — фактическая ширина таблицы",
          getattr(app, "_fit_width", None) == _b48_drag_w,
          f"_fit_width={getattr(app, '_fit_width', None)}")
    # (в) настоящее окно: последний <Configure> таблицы после отпускания
    # может не прийти вовсе (геометрия осела ещё при тяге, а немедленный
    # пересчёт читал ширину до перекладки) — конец тяги обязан довести
    # пересчёт сам. Привязка <Configure> снята на время пробы и возвращена.
    _b48_reset()
    _b48_bind = app.tree.bind("<Configure>")
    try:
        app.tree.unbind("<Configure>")
        handles["se"].event_generate("<ButtonPress-1>", rootx=1100, rooty=800)
        root.update()
        handles["se"].event_generate("<B1-Motion>", rootx=1120, rooty=820)
        root.update()
        handles["se"].event_generate("<B1-Motion>", rootx=1140, rooty=840)
        handles["se"].event_generate("<ButtonRelease-1>", rootx=1140,
                                     rooty=840)
        root.update()
        # bug48: повторы пересчёта — перекладка таблицы доходит отдельным
        # проходом очереди после нативного размера окна
        root.update()
        time.sleep(0.06)
        root.update()
        time.sleep(0.06)
        root.update()
        check("bug48: конец тяги без <Configure> после отпускания — "
              "столбцы заняли всю ширину таблицы, как у пути <Configure> "
              "(пересчёт доведён самим концом тяги; ширины столбцов "
              "могут отличаться на округление промежуточного прохода)",
              root.winfo_width() == 1040
              and app.tree.winfo_width() == _b48_ref_w
              and sum(app.tree.column(c)["width"] for c in _b48_cols)
              == _b48_ref_w,
              f"{root.winfo_width()}x{root.winfo_height()} / "
              f"tree_w={app.tree.winfo_width()} / "
              f"sum={sum(app.tree.column(c)['width'] for c in _b48_cols)} "
              f"/ ref_w={_b48_ref_w}")
    finally:
        app.tree.bind("<Configure>", _b48_bind)
    check("bug48: привязка <Configure> возвращена",
          _b48_bind != "" and app.tree.bind("<Configure>") == _b48_bind,
          repr(app.tree.bind("<Configure>")))
    # (г) тяга закончилась БЕЗ движения (press -> release, цели нет):
    # окно и столбцы на месте, состояние согласовано
    _b48_before = _b48_reset()
    handles["se"].event_generate("<ButtonPress-1>", rootx=1100, rooty=800)
    handles["se"].event_generate("<ButtonRelease-1>", rootx=1100, rooty=800)
    root.update()
    time.sleep(0.06)  # bug48: повтор пересчёта сходится без изменений
    root.update()
    check("bug48: тяга без движения — окно и столбцы на месте, состояние "
          "согласовано",
          root.winfo_width() == 1000
          and {c: app.tree.column(c)["width"] for c in _b48_cols}
          == _b48_before
          and getattr(app, "_fit_width", None) == app.tree.winfo_width(),
          f"{root.winfo_width()} / " + str(
              {c: app.tree.column(c)["width"] for c in _b48_cols}))
    root.withdraw()
    root.geometry("1000x700+100+100")  # вернуть, остальное не зависит
    check("р49: поиск сразу за чекбоксом скрытых (col 5/6), кнопки обновления вверху нет",
          app.lbl_search.grid_info()["column"] == 5
          and app.lbl_search.grid_info()["sticky"] == "w"
          and app.search_entry.grid_info()["column"] == 6
          and app.search_entry.master is app.lbl_search.master,
          str(app.lbl_search.grid_info()))
    # 2.29b (bug31): ряд поля пути — собственный фрейм (pack): поле
    # тянется с окном, флажки форматов ряда 0 стоят вплотную, свободная
    # ширина уходит направо от кнопки экспорта; pack_info — безопасно
    # (на старом коде entry в grid — красная проверка без падения)
    def _pack_of(widget):
        try:
            return widget.pack_info()
        except tk.TclError:
            return {}
    _pack_entry = _pack_of(app.output_entry)
    check("2.29b (bug31): ряд поля пути — свой фрейм в actions, поле "
          "тянется (pack fill=x expand)",
          app.btn_output_folder.master is app.output_entry.master
          and app.output_entry.master is not app.btn_export_selected.master
          and app.output_entry.master.master is app.btn_export_selected.master
          and "x" in _pack_entry.get("fill", "")
          and _pack_entry.get("expand") in ("1", True)
          and app.chk_single.master is app.output_entry.master
          and app.btn_donate.master is app.output_entry.master,
          f"out={app.btn_output_folder.master}, "
          f"entry={app.output_entry.master}, "
          f"pack={_pack_entry}")
    check("2.29b (bug31): колонка 5 (JSON) не тянущаяся",
          int(app.btn_export_selected.master.columnconfigure(
              5, "weight") or 0) == 0,
          str(app.btn_export_selected.master.columnconfigure(5, "weight")))
    aselected = app.btn_export_selected.grid_info()
    aopen = app.btn_open_folder.grid_info()
    check("ряд 0: selected (col7) и Открыть папку экспорта (col9) — ОДНА линия "
          "(раунд 17; 2.24b: ряд форматов вырос на «HTML», колонки +1)",
          aselected["row"] == 0 and aselected["column"] == 7
          and aopen["row"] == 0 and aopen["column"] == 9
          and aopen["sticky"] == "e"
          and aopen["in"] == aselected["in"],
          f"selected={aselected.get('row')},{aselected.get('column')}; "
          f"open={aopen.get('row')},{aopen.get('column')}")
    check("2.29b (bug31): Donate прижата вправо ряда пути, «Сайт» под ней "
          "(actions col9)",
          app.btn_donate.master is app.output_entry.master
          and app.btn_site.master is app.btn_export_selected.master
          and app.btn_site.grid_info()["column"] == 9,
          f"donate={app.btn_donate.master}, "
          f"site={app.btn_site.grid_info()}")
    check("«Снять выбор» и «Открыть папку экспорта» (переименования, раунд 15)",
          app.btn_clear_all.cget("text") == tr("btn_clear_all")
          == "Снять выбор"
          and app.btn_open_folder.cget("text") == tr("btn_open_folder")
          == "Открыть папку экспорта",
          f"{app.btn_clear_all.cget('text')!r} / "
          f"{app.btn_open_folder.cget('text')!r}")
    check("progress уже «Выбрать всё» (раунд 14)",
          int(app.progress.cget("length"))
          == app.btn_select_all.winfo_reqwidth(),
          f"{app.progress.cget('length')} vs {app.btn_select_all.winfo_reqwidth()}")
    check("«Выбрать всё»/«Снять выбор» = «Папка экспорта» по ширине (раунд 16)",
          app.btn_select_all.cget("width")
          == app.btn_clear_all.cget("width")
          == app.btn_output_folder.cget("width")
          == max(app_module._ui_width(tr("btn_output_folder")),
                 app_module._ui_width(tr("btn_select_all")),
                 app_module._ui_width(tr("btn_clear_all"))) + 2,
          f"{app.btn_select_all.cget('width')} / "
          f"{app.btn_clear_all.cget('width')} / "
          f"{app.btn_output_folder.cget('width')}")
    check("чекбокс «Записать в один файл» (доделка 2.38rc — с большой буквы) "
          "на месте кнопки (р20/21), старой нет",
          not hasattr(app, "btn_export_single")
          and app.chk_single.cget("text") == tr("chk_single")
          and tr("chk_single") == "Записать в один файл")
    # --- раунд 23: внешний языковой файл читается при переключении ---
    # WT20: файлы lang.N — единый JSON («_version», «lang_name», тексты);
    # у песочницы есть заводские lang.1/2/3 — lang.2 перекрывается по ключу
    (TMP / "lang.2").write_text(
        new_lang_text("2", "en", refresh="Test-override"),
        encoding="utf-8-sig")
    app.lang_var.set("en")
    app._on_lang_change()
    check("внешний lang.2 перекрывает подпись кнопки (р23)",
          app.btn_refresh.cget("text") == "Test-override",
          app.btn_refresh.cget("text"))
    (TMP / "lang.2").unlink()
    app.lang_var.set("en")
    app._on_lang_change()
    # 2.29b (правило старта): файла нет — ручной выбор «en» даёт
    # встроенный английский номера 2 (прежде — запасной номер 1);
    # settings_lang — getattr для красного прогона на старом коде
    _settings_lang = getattr(i18n, "settings_lang", None)
    check("файл удалён → выбор «en» — встроенный английский номера 2 "
          "(2.29b)",
          app.btn_refresh.cget("text") == "Update SQL database"
          and i18n.current_lang() == "2"
          and _settings_lang is not None and _settings_lang() == "2",
          f"{app.btn_refresh.cget('text')!r} / {i18n.current_lang()}")
    i18n.write_factory("2", TMP / "lang.2")   # вернуть заводской
    app._on_lang_change()                     # поле снова видит все три

    # --- WT19 (2.25b): поле языка и сообщение об ошибке lang.1 --------
    print("Поле языка и ошибка lang.1 (WT19)")
    check("WT19: поле языка — краткие имена доступных файлов",
          list(app.lang_box.cget("values")) == ["ru", "en", "zh"]
          and app.lang_var.get() == i18n.current_name(),
          f"{list(app.lang_box.cget('values'))} / {app.lang_var.get()!r}")
    app.lang_var.set("zh")
    app._on_lang_change()
    check("WT19: выбор «zh» по имени → номер 3, надписи китайские",
          i18n.current_lang() == "3"
          and app.btn_refresh.cget("text") == "更新SQL数据库",
          f"{i18n.current_lang()} / {app.btn_refresh.cget('text')!r}")
    app.lang_var.set("ru")
    app._on_lang_change()
    check("WT19: выбор «ru» по имени → номер 1",
          i18n.current_lang() == "1", i18n.current_lang())
    # битый lang.1 — ошибка в статусе (заметка старта), в поле встроенные
    # имена ru, en, zh (решение владельца по bug25; WT20): второй экземпляр
    # окна в отдельной песочнице
    tmp19 = TMP / "selftest_wt19_langerr"
    shutil.rmtree(tmp19, ignore_errors=True)
    tmp19.mkdir(parents=True, exist_ok=True)
    db_profiles.write_factory(tmp19 / "db_profiles.cfg")
    (tmp19 / "lang.1").write_text("битый файл", encoding="utf-8")
    # 2.32b (bug59): файл 2 — формата 3 (прежде старый двухстрочный вид
    # «1/en/{}», который теперь битый и давал второе сообщение)
    (tmp19 / "lang.2").write_text(
        json.dumps({"_version": 3, "lang_name": "en"}),
        encoding="utf-8-sig")
    old_env19 = os.environ.get("EXPORTCHAT_CONFIG_DIR")
    os.environ["EXPORTCHAT_CONFIG_DIR"] = str(tmp19)
    try:
        root19 = tk.Tk()
        root19.withdraw()
        app19 = App(root19, persist_config=False)
        # 2.29b (проверка 7.4, правило старта): битый файл номера 1 —
        # окно и сообщение на встроенном английском, в настройках номер
        # не меняется; getattr — красный прогон на старом коде без
        # settings_lang/broken_slots
        settings_lang = getattr(i18n, "settings_lang", None)
        broken_slots = getattr(i18n, "broken_slots", None)
        # 2.30b (bug37): заметки о языковых файлах — своим списком
        # (_lang_notes: стартовая нота показывает их сразу), в отложенных
        # _notes их больше нет
        check("2.29b (7.4): битый lang.1 — окно и сообщение на встроенном "
              "английском",
              app19._lang_notes == [i18n.BUILTIN["2"]["lang_file_error"]
                                    .format(
                                        file="lang.1",
                                        reason=i18n.BUILTIN["2"]
                                        ["lang_file_r_json"])]
              and app19._notes == []
              and app19.btn_refresh.cget("text") == "Update SQL database"
              and i18n.current_lang() == "2"
              and settings_lang is not None and settings_lang() == "1",
              f"{app19._lang_notes} / {app19._notes} / "
              f"{app19.btn_refresh.cget('text')!r} / "
              f"{i18n.current_lang()}")
        # 2.30b (bug37): сообщение видно в строке состояния СРАЗУ при
        # старте — жёлтым, до загрузки списка и без базы (в песочнице баз
        # нет); прежде — только отложенная заметка, показ после первой
        # загрузки списка, без базы не показывалась вовсе
        note19 = i18n.BUILTIN["2"]["lang_file_error"].format(
    file="lang.1", reason=i18n.BUILTIN["2"]["lang_file_r_json"])
        check("2.30b (bug37): битый lang.1 — сообщение в статусе СРАЗУ при "
              "старте, жёлтым, без базы и до загрузки списка",
              app19.status_lbl.cget("text") == note19
              and str(app19.status_lbl.cget("foreground")).lower() == "#a05a00"
              and app19._notes == [],
              f"{app19.status_lbl.cget('text')!r} | "
              f"{app19.status_lbl.cget('foreground')}")
        app19._on_list_ready([])
        check("2.30b (bug37): сообщение переживает загрузку списка — жёлтым",
              app19.status_lbl.cget("text") == note19
              and str(app19.status_lbl.cget("foreground")).lower() == "#a05a00"
              and app19._lang_notes == [] and app19._notes == [],
              f"{app19.status_lbl.cget('text')!r} | "
              f"{app19.status_lbl.cget('foreground')}")
        app19._on_list_ready([])
        check("2.30b (bug37): израсходована — следующая загрузка списка "
              "даёт обычный статус",
              note19 not in app19.status_lbl.cget("text")
              and app19.status_lbl.cget("text")
              == i18n.tr("status_loaded", n=0),
              app19.status_lbl.cget("text"))
        check("2.29b (7.4)/2.35rc (bug76): в поле «Язык» — только целый "
              "файл (en); битый 1 и отсутствующий 3 не предлагаются",
              list(app19.lang_box.cget("values")) == ["en"]
              and app19.lang_var.get() == "en"
              and broken_slots is not None and broken_slots() == ("1",),
              f"{list(app19.lang_box.cget('values'))} / "
              f"{app19.lang_var.get()!r}")
        app19.lang_var.set("ru")
        app19._on_lang_change()
        check("2.29b (7.4): выбор «ru» — русский интерфейс (встроенный "
              "запас номера 1), в настройках «1»",
              i18n.current_lang() == "1"
              and app19.btn_refresh.cget("text") == "Обновить SQL базу"
              and settings_lang is not None and settings_lang() == "1",
              f"{i18n.current_lang()} / {app19.btn_refresh.cget('text')!r}")
        # 2.30b (bug37): результат смены языка — файлы прочитаны заново,
        # сообщение о битом файле показано, на языке выбора (прежде
        # результат set_lang игнорировался — сообщения не было)
        check("2.30b (bug37): смена языка — сообщение о битом файле на "
              "языке выбора («ru»), жёлтым",
              app19.status_lbl.cget("text")
              == i18n.BUILTIN["1"]["lang_file_error"].format(
                     file="lang.1",
                     reason=i18n.BUILTIN["1"]["lang_file_r_json"])
              and str(app19.status_lbl.cget("foreground")).lower() == "#a05a00",
              f"{app19.status_lbl.cget('text')!r} | "
              f"{app19.status_lbl.cget('foreground')}")
        app19.lang_var.set("en")
        app19._on_lang_change()
        check("7.8/bug25: выбор «en» без целых файлов — номер 2 и "
              "английские надписи",
              i18n.current_lang() == "2"
              and app19.btn_refresh.cget("text") == "Update SQL database",
              f"{i18n.current_lang()} / {app19.btn_refresh.cget('text')!r}")
        check("2.30b (bug37): снова «en» — сообщение на английском, жёлтым",
              app19.status_lbl.cget("text") == note19
              and str(app19.status_lbl.cget("foreground")).lower() == "#a05a00",
              f"{app19.status_lbl.cget('text')!r} | "
              f"{app19.status_lbl.cget('foreground')}")
        app19.lang_var.set("ru")
        app19._on_lang_change()
        root19.destroy()
    finally:
        os.environ["EXPORTCHAT_CONFIG_DIR"] = old_env19 or str(TMP)

    # --- 2.35rc (bug76, замечание владельца 1 к 2.34b): поле языка после
    # старта БЕЗ файлов настроек — только языки с целым файлом рядом с
    # программой; встроенный текст без файла не предлагается ------------
    print("2.35rc (bug76): поле языка — только языки с целым файлом")
    tmp76 = TMP / "selftest_235rc_langfield"
    shutil.rmtree(tmp76, ignore_errors=True)
    tmp76.mkdir(parents=True, exist_ok=True)
    db_profiles.write_factory(tmp76 / "db_profiles.cfg")
    old_env76 = os.environ.get("EXPORTCHAT_CONFIG_DIR")
    os.environ["EXPORTCHAT_CONFIG_DIR"] = str(tmp76)
    try:
        # (а) сценарий владельца: конфигов нет, один lang_russian.1
        i18n.write_factory("1", tmp76 / "lang_russian.1")
        root76 = tk.Tk()
        root76.withdraw()
        app76 = App(root76, persist_config=False)
        _v76 = list(app76.lang_box.cget("values"))
        check("2.35rc (bug76): без файлов настроек, один lang_russian.1 — "
              "в поле только «ru», окно на русском (файла)",
              not (tmp76 / "ExportChat.cfg").exists()
              and _v76 == ["ru"] and app76.lang_var.get() == "ru"
              and i18n.current_lang() == "1"
              and app76.btn_refresh.cget("text") == "Обновить SQL базу",
              f"{_v76} / {app76.lang_var.get()!r} / "
              f"{app76.btn_refresh.cget('text')!r}")
        # (размер окна первого запуска проверен на ПОКАЗАННОМ окне —
        # блок 2.35rc (bug78/bug79) выше: у скрытого окна Tk показывает
        # естественный размер раскладки, а не запрошенный)
        # (б) появился второй файл — перечитывание: в поле два, третьего нет
        i18n.write_factory("2", tmp76 / "lang_english.2")
        app76._on_lang_box_click()   # список — по файлам на диску (открытие поля)
        _v76 = list(app76.lang_box.cget("values"))
        check("2.35rc (bug76): файл добавили при работающей программе — "
              "при открытии поля в списке «ru», «en» (без перезапуска)",
              _v76 == ["ru", "en"] and i18n.current_lang() == "1",
              f"{_v76} / {i18n.current_lang()}")
        app76.lang_var.set("ru")
        app76._on_lang_change()
        _v76 = list(app76.lang_box.cget("values"))
        check("2.35rc (bug76): два файла lang.1 и lang.2 — в поле «ru», "
              "«en»; китайский без файла не предлагается",
              _v76 == ["ru", "en"], str(_v76))
        app76.lang_var.set("en")
        app76._on_lang_change()
        check("2.35rc (bug76): выбор «en» — английский интерфейс (файл "
              "номера 2)",
              i18n.current_lang() == "2"
              and app76.btn_refresh.cget("text") == "Update SQL database"
              and i18n.settings_lang() == "2",
              f"{i18n.current_lang()} / "
              f"{app76.btn_refresh.cget('text')!r}")
        (tmp76 / "lang_english.2").unlink()
        app76.lang_var.set("ru")
        app76._on_lang_change()
        _v76 = list(app76.lang_box.cget("values"))
        check("2.35rc (bug76): файл номера 2 удалён при работе — после "
              "перечитывания в поле снова только «ru»",
              _v76 == ["ru"] and i18n.current_lang() == "1", str(_v76))
        root76.destroy()
        # (в) в настройках номер 2, файла 2 нет — первый целый (1)
        cfg76 = json.loads(json.dumps(config.DEFAULTS))
        cfg76["lang"] = "2"
        (tmp76 / "ExportChat.cfg").write_text(
            json.dumps(cfg76, ensure_ascii=False), encoding="utf-8-sig")
        root76b = tk.Tk()
        root76b.withdraw()
        app76b = App(root76b, persist_config=False)
        _v76 = list(app76b.lang_box.cget("values"))
        check("2.35rc (bug76): в настройках номер 2, файла 2 нет — берётся "
              "первый целый файл (ru), номер в настройках не изменён",
              _v76 == ["ru"] and i18n.current_lang() == "1"
              and app76b.lang_var.get() == "ru"
              and app76b.btn_refresh.cget("text") == "Обновить SQL базу"
              and i18n.settings_lang() == "2",
              f"{_v76} / {i18n.current_lang()} / {i18n.settings_lang()}")
        root76b.destroy()
        # (г) целых файлов нет вовсе — три встроенных имени, английский
        (tmp76 / "lang_russian.1").unlink()
        root76c = tk.Tk()
        root76c.withdraw()
        app76c = App(root76c, persist_config=False)
        _v76 = list(app76c.lang_box.cget("values"))
        check("2.35rc (bug76): языковых файлов нет — в поле ru, en, zh "
              "(встроенные), окно на встроенном английском",
              _v76 == ["ru", "en", "zh"] and i18n.current_lang() == "2"
              and app76c.lang_var.get() == "en"
              and app76c.btn_refresh.cget("text") == "Update SQL database",
              f"{_v76} / {i18n.current_lang()} / "
              f"{app76c.btn_refresh.cget('text')!r}")
        root76c.destroy()
    finally:
        os.environ["EXPORTCHAT_CONFIG_DIR"] = old_env76 or str(TMP)
    # 2.29b (7.4): целый файл номера 1 и битый номера 2 — окно на
    # русском, сообщение о файле 2 на русском; слоты читаются независимо
    tmp29 = TMP / "selftest_229b_langerr2"
    shutil.rmtree(tmp29, ignore_errors=True)
    tmp29.mkdir(parents=True, exist_ok=True)
    db_profiles.write_factory(tmp29 / "db_profiles.cfg")
    i18n.write_factory("1", tmp29 / "lang_russian.1")
    (tmp29 / "lang_english.2").write_text("битый файл", encoding="utf-8")
    old_env29 = os.environ.get("EXPORTCHAT_CONFIG_DIR")
    os.environ["EXPORTCHAT_CONFIG_DIR"] = str(tmp29)
    try:
        root29 = tk.Tk()
        root29.withdraw()
        app29 = App(root29, persist_config=False)
        note29 = i18n.BUILTIN["1"]["lang_file_error"].format(
    file="lang_english.2",
    reason=i18n.BUILTIN["1"]["lang_file_r_json"])
        check("2.29b (7.4): целый файл 1, битый 2 — окно на русском, "
              "сообщение о файле 2 на русском",
              app29._lang_notes == [note29] and app29._notes == []
              and app29.btn_refresh.cget("text") == "Обновить SQL базу"
              and i18n.current_lang() == "1",
              f"{app29._lang_notes} / {app29._notes} / "
              f"{app29.btn_refresh.cget('text')!r}")
        check("2.30b (bug37): сообщение о файле 2 видно сразу при старте, "
              "жёлтым",
              app29.status_lbl.cget("text") == note29
              and str(app29.status_lbl.cget("foreground")).lower() == "#a05a00",
              f"{app29.status_lbl.cget('text')!r} | "
              f"{app29.status_lbl.cget('foreground')}")
        check("2.29b (7.4)/2.35rc (bug76): в поле — только ru (файл 1); "
              "битый 2 и отсутствующий 3 не предлагаются",
              list(app29.lang_box.cget("values")) == ["ru"],
              str(list(app29.lang_box.cget("values"))))
        # 2.30b (bug37): файл починили при работающей программе — смена
        # языка перечитывает файлы, сообщения больше нет
        i18n.write_factory("2", tmp29 / "lang_english.2")
        app29.lang_var.set("en")
        app29._on_lang_change()
        check("2.30b (bug37): файл 2 починили при работающей программе, "
              "выбрали «en» — сообщения нет, интерфейс английский",
              i18n.current_lang() == "2" and app29._lang_notes == []
              and "Language file" not in app29.status_lbl.cget("text")
              and app29.btn_refresh.cget("text") == "Update SQL database",
              f"{app29._lang_notes} / {app29.status_lbl.cget('text')!r}")
        # список загружен; файл 3 испортили при работающей программе —
        # смена языка показывает сообщение (прежде его не было до
        # перезапуска); оно переживает и следующую загрузку списка
        app29._on_list_ready([])
        (tmp29 / "lang_chinese.3").write_text("битый файл", encoding="utf-8")
        app29.lang_var.set("ru")
        app29._on_lang_change()
        note29b = i18n.BUILTIN["1"]["lang_file_error"].format(
    file="lang_chinese.3",
    reason=i18n.BUILTIN["1"]["lang_file_r_json"])
        check("2.30b (bug37): при загруженном списке файл 3 испортили, "
              "смена языка — сообщение о файле 3, жёлтым поверх статуса "
              "списка",
              app29.status_lbl.cget("text") == note29b
              and str(app29.status_lbl.cget("foreground")).lower() == "#a05a00"
              and app29._lang_notes == [note29b],
              f"{app29.status_lbl.cget('text')!r} | "
              f"{app29.status_lbl.cget('foreground')}")
        app29._on_list_ready([])
        check("2.30b (bug37): сообщение после смены языка переживает "
              "следующую загрузку списка",
              app29.status_lbl.cget("text") == note29b
              and str(app29.status_lbl.cget("foreground")).lower() == "#a05a00"
              and app29._lang_notes == [] and app29._notes == [],
              f"{app29.status_lbl.cget('text')!r} | "
              f"{app29.status_lbl.cget('foreground')}")
        root29.destroy()
    finally:
        os.environ["EXPORTCHAT_CONFIG_DIR"] = old_env29 or str(TMP)

    # --- 2.30b (bug38): два файла под одним номером — сообщение в статусе
    # сразу при старте (жёлтым), переживает загрузку списка, при смене
    # языка — на новом языке; в поле «Язык» своего языка по-прежнему нет
    tmp38 = TMP / "selftest_230b_langdup"
    shutil.rmtree(tmp38, ignore_errors=True)
    tmp38.mkdir(parents=True, exist_ok=True)
    db_profiles.write_factory(tmp38 / "db_profiles.cfg")
    i18n.write_factory("1", tmp38 / "lang_russian.1")
    i18n.write_factory("2", tmp38 / "lang_english.2")
    (tmp38 / "lang_francais.2").write_text(
        i18n.factory_text("2").replace('"lang_name": "en"',
                                       '"lang_name": "fr"'),
        encoding="utf-8-sig")
    old_env38 = os.environ.get("EXPORTCHAT_CONFIG_DIR")
    os.environ["EXPORTCHAT_CONFIG_DIR"] = str(tmp38)
    try:
        root38 = tk.Tk()
        root38.withdraw()
        app38 = App(root38, persist_config=False)
        note38 = i18n.BUILTIN["1"]["lang_file_duplicate"].format(
            num="2", used="lang_english.2", skipped="lang_francais.2")
        check("2.30b (bug38): два файла номера 2 — сообщение в статусе "
              "СРАЗУ при старте, жёлтым, называет оба файла; битых нет",
              app38.status_lbl.cget("text") == note38
              and str(app38.status_lbl.cget("foreground")).lower() == "#a05a00"
              and app38._lang_notes == [note38] and app38._notes == []
              and i18n.broken_slots() == ()
              and i18n.duplicate_skips()
              == (("2", "lang_english.2", "lang_francais.2"),),
              f"{app38.status_lbl.cget('text')!r} | "
              f"{app38.status_lbl.cget('foreground')} | "
              f"{i18n.duplicate_skips()}")
        check("2.30b (bug38)/2.35rc (bug76): в поле — ru, en (файла 3 "
              "нет); свой язык нечитаемого файла не появился — как прежде",
              list(app38.lang_box.cget("values")) == ["ru", "en"],
              str(list(app38.lang_box.cget("values"))))
        app38._on_list_ready([])
        check("2.30b (bug38): сообщение переживает загрузку списка",
              app38.status_lbl.cget("text") == note38
              and str(app38.status_lbl.cget("foreground")).lower() == "#a05a00"
              and app38._lang_notes == [] and app38._notes == [],
              f"{app38.status_lbl.cget('text')!r}")
        app38.lang_var.set("en")
        app38._on_lang_change()
        check("2.30b (bug38): смена языка — сообщение на новом языке, "
              "жёлтым",
              app38.status_lbl.cget("text")
              == i18n.BUILTIN["2"]["lang_file_duplicate"].format(
                  num="2", used="lang_english.2", skipped="lang_francais.2")
              and str(app38.status_lbl.cget("foreground")).lower() == "#a05a00",
              f"{app38.status_lbl.cget('text')!r} | "
              f"{app38.status_lbl.cget('foreground')}")
        root38.destroy()
    finally:
        os.environ["EXPORTCHAT_CONFIG_DIR"] = old_env38 or str(TMP)

    # --- 2.30b (bug39): прежний файл под старым именем при старте
    # перенесён в lang_ru.1 и читается как номер 1 — без ошибки (прежде
    # оставался под прежним именем: «файл 1 повреждён»). 2.32b (bug59,
    # владелец: языковые файлы «с нуля»): переносится только ЦЕЛЫЙ файл
    # формата 3; прежняя проверка с двухстрочным файлом (сборки
    # 2.25b–2.26b) заменена — тот формат теперь битый
    tmp39 = TMP / "selftest_230b_migrate"
    shutil.rmtree(tmp39, ignore_errors=True)
    tmp39.mkdir(parents=True, exist_ok=True)
    db_profiles.write_factory(tmp39 / "db_profiles.cfg")
    i18n.write_factory("2", tmp39 / "lang_english.2")
    i18n.write_factory("3", tmp39 / "lang_chinese.3")
    body39 = json.dumps(
        {"_version": 3, "lang_name": "ru",
         **{k: v for k, v in i18n.BUILTIN["1"].items()
            if k != "lang_name"}, "refresh": "Тест-перенос"},
        ensure_ascii=False) + "\n"
    (tmp39 / "lang_ru.cfg").write_text(body39, encoding="utf-8-sig")
    old_env39 = os.environ.get("EXPORTCHAT_CONFIG_DIR")
    os.environ["EXPORTCHAT_CONFIG_DIR"] = str(tmp39)
    try:
        root39 = tk.Tk()
        root39.withdraw()
        app39 = App(root39, persist_config=False)
        check("2.30b (bug39): lang_ru.cfg формата 3 — при старте перенесён "
              "в lang_ru.1 и читается как номер 1, без ошибки (статус пуст)",
              (tmp39 / "lang_ru.1").is_file()
              and not (tmp39 / "lang_ru.cfg").exists()
              and i18n.broken_slots() == () and i18n.duplicate_skips() == ()
              and app39._lang_notes == [] and app39._notes == []
              and app39.status_lbl.cget("text") == ""
              and i18n.current_lang() == "1"
              and app39.btn_refresh.cget("text") == "Тест-перенос",
              f"{(tmp39 / 'lang_ru.1').is_file()}/"
              f"{(tmp39 / 'lang_ru.cfg').exists()}/"
              f"{i18n.broken_slots()}/{app39._lang_notes}/"
              f"{app39.status_lbl.cget('text')!r}/"
              f"{app39.btn_refresh.cget('text')!r}")
        root39.destroy()
    finally:
        os.environ["EXPORTCHAT_CONFIG_DIR"] = old_env39 or str(TMP)
    # 2.32b (bug59): прежний файл старого формата (две служебные строки)
    # под старым именем — битый: НЕ переносится, файл слота 1 не появился
    tmp59 = TMP / "selftest_232b_oldfmt"
    shutil.rmtree(tmp59, ignore_errors=True)
    tmp59.mkdir(parents=True, exist_ok=True)
    db_profiles.write_factory(tmp59 / "db_profiles.cfg")
    i18n.write_factory("2", tmp59 / "lang_english.2")
    i18n.write_factory("3", tmp59 / "lang_chinese.3")
    old59 = ("1\nru\n" + json.dumps(
        {k: v for k, v in i18n.BUILTIN["1"].items() if k != "lang_name"},
        ensure_ascii=False) + "\n").encode("utf-8-sig")
    (tmp59 / "lang_ru.cfg").write_bytes(old59)
    os.environ["EXPORTCHAT_CONFIG_DIR"] = str(tmp59)
    try:
        root59 = tk.Tk()
        root59.withdraw()
        app59 = App(root59, persist_config=False)
        # (язык окна при старте — из настроек, в песочнице «en»: к
        # переносу отношения не имеет)
        check("2.32b (bug59): lang_ru.cfg старого двухстрочного формата — "
              "при старте НЕ перенесён (файла lang_ru.1 нет), без сообщения "
              "о битом (слот 1 пуст)",
              not (tmp59 / "lang_ru.1").exists()
              and (tmp59 / "lang_ru.cfg").read_bytes() == old59
              and i18n.broken_slots() == () and app59._lang_notes == []
              and app59._notes == [],
              f"{(tmp59 / 'lang_ru.1').exists()}/"
              f"{(tmp59 / 'lang_ru.cfg').exists()}/"
              f"{i18n.broken_slots()}/{app59._lang_notes}/"
              f"{i18n.current_lang()}/{app59.btn_refresh.cget('text')!r}")
        root59.destroy()
    finally:
        os.environ["EXPORTCHAT_CONFIG_DIR"] = old_env39 or str(TMP)
    app.lang_var.set("ru")
    app._on_lang_change()

    # --- 2.29b, проверка 7.3 (bug27/bug28): кнопка окна ошибок — ключ
    # m_copy; пять строк bug28 — на трёх языках по пункту 5.1 ---
    print("Тексты окна bug27/bug28 (2.29b)")
    srcs28 = ""
    for rel28 in ("frontend/gui/dialogs.py", "frontend/gui/jobs.py",
                  "frontend/job_runner.py", "frontend/db_import.py",
                  "frontend/gui/import_flow.py"):
        srcs28 += (ROOT / rel28).read_text(encoding="utf-8-sig")
    check("7.3 (bug27): в исходнике окна нет tr(\"copy\")",
          'tr("copy")' not in srcs28, "")
    tr_for = getattr(i18n, "tr_for", None)
    bug28_wanted = {
        "job_all_in_one": (lambda num: tr_for(num, "job_all_in_one"),
                           {"1": "всё в один файл",
                            "2": "all in one file",
                            "3": "全部写入一个文件"}),
        "err_unknown_job": (lambda num: tr_for(num, "err_unknown_job",
                                               kind="X"),
                            {"1": "неизвестный тип задания: X",
                             "2": "unknown job type: X",
                             "3": "未知任务类型：X"}),
        "err_unknown_mode": (lambda num: tr_for(num, "err_unknown_mode",
                                                mode="m"),
                             {"1": "неизвестный режим: m",
                              "2": "unknown mode: m",
                              "3": "未知模式：m"}),
        "err_db_read": (lambda num: tr_for(num, "err_db_read",
                                           exc="E", master="M"),
                        {"1": "не удалось прочитать файл как базу SQLite "
                              "(E): M",
                         "2": "failed to read the file as an SQLite "
                              "database (E): M",
                         "3": "无法将文件读取为 SQLite 数据库（E）：M"}),
    }
    bad28 = []
    if tr_for is None:
        bad28.append("нет i18n.tr_for")
    else:
        for key28, (call28, texts28) in bug28_wanted.items():
            for num28 in ("1", "2", "3"):
                got28 = call28(num28)
                if got28 != texts28[num28]:
                    bad28.append(f"{key28}/{num28}: {got28!r}")
    check("7.3 (bug28): четыре строки окна — на трёх языках по пункту 5.1",
          not bad28, "; ".join(bad28)[:200])
    bad28e = []
    if tr_for is not None:
        for num28 in ("1", "2", "3"):
            for key28 in ("exp_ac_err_db_invalid", "exp_zc_err_db_invalid"):
                got28 = tr_for(num28, key28, p="P")
                if got28 != labels.BUILTIN[num28][key28].format(p="P"):
                    bad28e.append(f"{key28}/{num28}")
    check("7.3 (bug28): пятая строка (импорт) — существующими ключами "
          "exp_*_err_db_invalid на трёх языках",
          tr_for is not None and not bad28e,
          "нет i18n.tr_for" if tr_for is None else "; ".join(bad28e))

    # --- WT20 (2.27b; продолжение bug23): окно отдаёт движкам НОМЕР
    # языкового файла (current_lang): в опции экспорта, в заданиях списка,
    # пака и серии; файл, экспортированный окном, равен прямому экспорту
    # с этим номером (цифры времени экспорта не считаются)
    print("Язык экспорта из окна (WT20: номер)")
    _ad23 = adapter_for("autoclaw")
    _con23 = _ad23.open(config.local_db_path("autoclaw"), lang="1")
    _rows23 = _ad23.list_chats(_con23, lang="1")

    def _export_as(lang_value: str, tag: str) -> str:
        out23 = TMP / "selftest_lang" / tag
        shutil.rmtree(out23, ignore_errors=True)
        out23.mkdir(parents=True)
        res23 = _ad23.export_chat(_con23, _rows23[0]["id"], out23,
                                  ExportOptions(fmt="md", lang=lang_value))
        return re.sub(r"\d", "#",
                      Path(res23["path"]).read_text(encoding="utf-8-sig"))

    for _name, _num in (("en", "2"), ("zh", "3"), ("ru", "1")):
        app.lang_var.set(_name)
        app._on_lang_change()
        _passed = app._options_for("md")["lang"]
        check(f"WT20: интерфейс {_name} — в опции экспорта номер {_num}",
              _passed == _num, repr(_passed))
        _jobs23 = (app._list_job()["lang"],
                   app._single_job(["md"], TMP_OUT, ["x"])["lang"])
        check(f"WT20: интерфейс {_name} — в заданиях списка и пака номер",
              _jobs23 == (_num, _num), str(_jobs23))
        check(f"WT20: интерфейс {_name} — файл окном равен прямому экспорту "
              f"с номером {_num}",
              _export_as(_passed, f"win-{_name}")
              == _export_as(_num, f"ref-{_name}"))
    _ad23.close(_con23)
    app.lang_var.set("ru")
    app._on_lang_change()

    # --- 2.26b (bug24): выбранный язык переживает перезапуск — при выходе в
    # настройки пишется НОМЕР, и новый экземпляр читает его. Сборка 2.25b
    # писала краткое имя («en»), и второй старт давал русский ------------
    print("Язык и настройки (№24, 2.26b)")
    app.persist_config = True     # у самотест-окна False — на время блока
    app.lang_var.set("en")
    app._on_lang_change()
    app._persist()
    _saved24 = config.load()
    check("№24: при выходе в настройки записан номер языка («2»)",
          _saved24["lang"] == "2", repr(_saved24.get("lang")))
    i18n.refresh(_saved24.get("lang", "1"))   # что прочитает новый экземпляр
    check("№24: после перезапуска язык английский",
          i18n.current_lang() == "2" and i18n.current_name() == "en",
          f"{i18n.current_lang()}/{i18n.current_name()}")
    app.lang_var.set("ru")                    # вернуть состояние блока
    app._on_lang_change()
    app._persist()                            # файл настроек — снова русский
    app.persist_config = False

    # --- 7.9 (WT20; 2.28b — решение владельца): два файла с одним
    # именем «ru» (в номерах 1 и 2) — в поле «ru 1» и «ru 2», выбор
    # второго даёт номер 2 и надпись ВТОРОГО файла; в настройках — «2» ---
    print("Поле языка: два одинаковых имени (7.9)")
    (TMP / "lang.2").unlink(missing_ok=True)  # в номере 2 будет свой «ru»
    (TMP / "lang_ru.2").write_text(
        new_lang_text("2", "ru", refresh="Моя SQL база"),
        encoding="utf-8-sig")
    i18n.refresh("1")
    app.lang_var.set("ru")
    app._on_lang_change()
    _vals79 = list(app.lang_box.cget("values"))
    check("7.9: в поле «ru 1» и «ru 2» (одинаковое имя — с номером файла)",
          _vals79 == ["ru 1", "ru 2", "zh"], repr(_vals79))
    app.lang_var.set("ru 2")                  # второй «ru»
    app._on_lang_change()
    check("7.9: выбор «ru 2» → номер 2 и его надпись кнопки",
          i18n.current_lang() == "2"
          and app.btn_refresh.cget("text") == "Моя SQL база",
          f"{i18n.current_lang()} / {app.btn_refresh.cget('text')!r}")
    app.persist_config = True
    app._persist()
    _saved79 = config.load()
    check("7.9: в настройках записан «2»", _saved79["lang"] == "2",
          repr(_saved79.get("lang")))
    app.persist_config = False
    (TMP / "lang_ru.2").unlink()
    i18n.write_factory("2", TMP / "lang.2")   # вернуть заводской
    app.lang_var.set("ru")
    app._on_lang_change()

    # --- 7.11 (2.28b, шаг 6 — bug26): «чужой» язык через окно — файл
    # экспорта (HTML) равен прямому экспорту с этим номером; HTML с
    # оглавлением и якорями ходов ---
    print("Чужой язык через окно (7.11)")
    (TMP / "lang.2").unlink(missing_ok=True)
    (TMP / "lang_fr.2").write_text(
        new_lang_text("2", "fr", exp_you="Vous", exp_tools="Outils",
                      exp_project="Projet"),
        encoding="utf-8-sig")
    i18n.refresh("2")
    app.lang_var.set("fr")
    app._on_lang_change()
    _ad111 = adapter_for("autoclaw")
    _con111 = _ad111.open(config.local_db_path("autoclaw"), lang="1")
    _rows111 = _ad111.list_chats(_con111, lang="1")

    def _export_html_as(lang_value: str, tag: str) -> str:
        out111 = TMP / "selftest_lang" / tag
        shutil.rmtree(out111, ignore_errors=True)
        out111.mkdir(parents=True)
        res111 = _ad111.export_chat(_con111, _rows111[0]["id"], out111,
                                    ExportOptions(fmt="html",
                                                  lang=lang_value))
        return Path(res111["path"]).read_text(encoding="utf-8-sig")

    _num111 = app._options_for("html")["lang"]
    _win111 = _export_html_as(_num111, "win-fr")
    _ref111 = _export_html_as("2", "ref-fr")
    check("7.11: окно на «fr» — в опции экспорта номер 2, файл окном равен "
          "прямому экспорту с этим номером",
          _num111 == "2"
          and re.sub(r"\d", "#", _win111) == re.sub(r"\d", "#", _ref111),
          f"{_num111}")
    check("7.11: HTML чужого языка из окна — оглавление и якоря ходов",
          '<nav class="toc">' in _win111 and 'id="t1"' in _win111
          and 'href="#t1"' in _win111,
          f"toc={'<nav class=\"toc\">' in _win111} "
          f"t1={'id=\"t1\"' in _win111}")
    _ad111.close(_con111)
    (TMP / "lang_fr.2").unlink()
    i18n.write_factory("2", TMP / "lang.2")
    i18n.refresh("1")
    app.lang_var.set("ru")
    app._on_lang_change()

    # --- раунд 21: CJK-ширина — кнопка экспорта не уже чекбокса, zh не обрезан ---
    i18n.set_lang("3")
    app._apply_language()
    check("zh: ширина кнопки экспорта = max(кнопка, чекбокс)+2 (р21)",
          app.btn_export_selected.cget("width")
          == max(app_module._ui_width(tr("btn_export_selected")),
                 app_module._ui_width(tr("chk_single"))) + 2
          and app.btn_export_selected.cget("width")
          >= app_module._ui_width(tr("btn_export_selected")),
          f"width={app.btn_export_selected.cget('width')}")
    i18n.set_lang("1")
    app._apply_language()

    # --- раунд 19 (дополнение): db_profiles.cfg — источник путей баз ---
    # р82 (фикс): стартовый режим фиксируем при создании App — ниже по
    # ходу теста р46 переключает режим для импорта AutoClaw
    check("р76: первый запуск — режим Zcode (дефолт last_mode)",
          first_mode == "zcode",
          first_mode)
    check("р76: Zcode Chats — радиобокс первый (слева)",
          int(app.radio_zcode.grid_info()["column"])
          < int(app.radio_autoclaw.grid_info()["column"]),
          (app.radio_zcode.grid_info()["column"],
           app.radio_autoclaw.grid_info()["column"]))
    check("db_profiles загружены (заводские)",
          app.db_profiles == db_profiles.DEFAULT_PROFILES)
    check("db_profiles.cfg существует рядом (в изолированной папке теста)",
          (TMP / "db_profiles.cfg").is_file())
    # р72: сценарий самотеста — файла НЕ было → note dbp_missing (ушёл
    # в жёлтые заметки, проверено блоком р72 выше)
    check("db_profiles_note = dbp_missing (файл создан при старте)",
          app.db_profiles_note == "dbp_missing", str(app.db_profiles_note))

    # --- р46: база в задании списка — ЛОКАЛЬНАЯ копия ---
    local_db = config.local_db_path(app._mode)  # р76: старт zcode
    list_job = app._list_job()
    check("задание списка получает ЛОКАЛЬНУЮ копию (р46)",
          list_job["kind"] == "list" and list_job["mode"] == app._mode
          and list_job["db"] == str(local_db), str(list_job))
    # р82 (фикс): грузим список ЯВНО — выше по тесту импорт старта мог
    # быть отменён переключением режима, и статус остался с нотой
    app.refresh_list()
    ok_list82 = wait_idle(app, 300)
    check("р46: статус содержит «копия от»",
          ok_list82 and "копия от" in app.status_lbl.cget("text"),
          app.status_lbl.cget("text"))
    app._set_status("текст ошибки для копии")
    app._copy_status()  # сразу: фоновая загрузка может сменить статус
    root.update()
    check("Ctrl+C копирует статус в буфер",
          root.clipboard_get() == "текст ошибки для копии",
          root.clipboard_get())
    app._set_status("")
    app._copy_status()
    check("пустой статус → копируется титул с версией (раунд 14)",
          root.clipboard_get() == root.title(), root.clipboard_get())

    # --- 2.34b: хоткеи полей ввода на русской раскладке ---
    # Пробник 15.12.2026: у синтетического события задаётся только
    # keycode (keysym под кириллицей не мапится, «??»); keycode —
    # виртуальный код клавиши, на русской раскладке тот же (С=67, М=86,
    # Ч=88, Я=90, Ф=65). Окно на время пробы показываем (как р55).
    print("Хоткеи полей ввода (2.34b)")

    def press(widget: object, keycode: int) -> None:
        """Нажатие Ctrl+клавиша в поле: фокус, событие по keycode."""
        widget.focus_set()
        widget.focus_force()
        root.update()
        widget.event_generate("<Control-KeyPress>", keycode=keycode)
        root.update()

    root.geometry("1000x700+100+100")
    root.deiconify()
    root.update()
    se = app.search_entry
    root.clipboard_clear()
    root.clipboard_append("альфа")
    se.delete(0, "end")
    se.selection_range(0, "end")
    press(se, 86)  # Ctrl+V и Ctrl+М — один keycode
    check("вставка по Ctrl+V (keycode 86 = М) в «Поиск чата:»",
          se.get() == "альфа", repr(se.get()))
    press(se, 90)  # Ctrl+Z и Ctrl+Я
    check("Ctrl+Z (keycode 90 = Я) отменяет вставку",
          se.get() == "", repr(se.get()))
    press(se, 90)
    check("Ctrl+Z с пустой историей — без ошибки",
          se.get() == "", repr(se.get()))
    press(se, 86)
    press(se, 65)  # Ctrl+A и Ctrl+Ф
    check("Ctrl+A (keycode 65 = Ф) выделяет всё поле",
          se.selection_present(), repr(se.selection_present()))
    press(se, 67)  # Ctrl+C и Ctrl+С
    check("Ctrl+C (keycode 67 = С) с выделением копирует выделенное",
          root.clipboard_get() == "альфа", root.clipboard_get())
    se.selection_clear()
    app._set_status("статус 234b")
    press(se, 67)
    check("Ctrl+C без выделения копирует статус (как прежде)",
          root.clipboard_get() == "статус 234b", root.clipboard_get())
    press(se, 88)  # Ctrl+X и Ctrl+Ч
    check("Ctrl+X без выделения текст не режет",
          se.get() == "альфа", repr(se.get()))
    press(se, 65)
    press(se, 88)
    check("Ctrl+X с выделением вырезает текст",
          se.get() == "" and root.clipboard_get() == "альфа",
          f"{se.get()!r} / {root.clipboard_get()!r}")
    press(se, 90)
    check("Ctrl+Z отменяет вырезание",
          se.get() == "альфа", repr(se.get()))
    press(se, 70)  # незнакомый keycode — прежняя обработка
    check("незнакомый keycode не ломает поле",
          se.get() == "альфа", repr(se.get()))
    se.delete(0, "end")
    app._set_status("")
    # поле пути базы: те же хоткеи, исходный текст возвращаем
    db_orig = app.db_var.get()
    root.clipboard_clear()
    root.clipboard_append("путь")
    app.db_entry.delete(0, "end")
    app.db_entry.selection_range(0, "end")
    press(app.db_entry, 86)
    check("вставка по Ctrl+М в поле пути базы",
          app.db_entry.get() == "путь", repr(app.db_entry.get()))
    press(app.db_entry, 90)
    check("Ctrl+Я отменяет вставку в поле пути базы",
          app.db_entry.get() == "", repr(app.db_entry.get()))
    app.db_var.set(db_orig)
    check("путь базы восстановлен после пробы",
          app.db_var.get() == db_orig, repr(app.db_var.get()))
    # предел инструментов: серое поле tk не выделяет — включаем на пробу,
    # в конце _update_limit_state возвращает положенное состояние
    tb = app.tool_limit_box
    tl_orig = app.tool_limit_var.get()
    tb.state(["!disabled"])
    ev = tk.Event()
    ev.widget = tb
    ev.char = "5"
    app._entry_hot_key(ev)  # снимок «до набора» — как от клавиши
    tb.insert("end", "5")
    press(tb, 90)
    check("снимок печатания: Ctrl+Z возвращает до набора цифры",
          app.tool_limit_var.get() == tl_orig,
          repr(app.tool_limit_var.get()))
    app.tool_limit_var.set("42")
    press(tb, 65)
    check("Ctrl+Ф выделяет текст предела инструментов (Spinbox)",
          tb.selection_present(), repr(tb.selection_present()))
    press(tb, 67)
    check("Ctrl+С в Spinbox копирует выделенное",
          root.clipboard_get() == "42", root.clipboard_get())
    app.tool_limit_var.set(tl_orig)
    app._update_limit_state()
    root.withdraw()

    check("подписи: «Обновить SQL базу» и «Поиск чата:» (ru, р46)",
          tr("refresh") == "Обновить SQL базу" and tr("search") == "Поиск чата:",
          f"{tr('refresh')!r} / {tr('search')!r}")

    # --- сортировка: стрелки ↑/↓ (Я7) ---
    print("Сортировка")
    check("старт: Обновлён ↓", app.tree.heading("updated")["text"].endswith("↓"))
    app._on_heading_click("title")
    check("клик Название → ↑", app.tree.heading("title")["text"].endswith("↑"))
    app._on_heading_click("title")
    check("повторный клик Название → ↓", app.tree.heading("title")["text"].endswith("↓"))

    rows = [
        {"id": "c", "title": "Вишня", "updated_at": "2026-01-03T10:00:00Z",
         "created_at": "2026-01-01T10:00:00Z", "updated_local": "03.01.2026 13:00",
         "created_local": "01.01.2026 13:00", "requests": 1},
        {"id": "a", "title": "Абрикос", "updated_at": "2026-01-02T10:00:00Z",
         "created_at": "2026-01-02T10:00:00Z", "updated_local": "02.01.2026 13:00",
         "created_local": "02.01.2026 13:00", "requests": 3},
        {"id": "b", "title": "Банан", "updated_at": "2026-01-01T10:00:00Z",
         "created_at": "2026-01-03T10:00:00Z", "updated_local": "01.01.2026 13:00",
         "created_local": "03.01.2026 13:00", "requests": 2},
    ]
    app.rows = rows
    app.rows_by_id = {r["id"]: r for r in rows}
    app.checked.clear()
    app._sort_col, app._sort_desc = "updated", True
    app._apply_filter()
    check("updated ↓ → c,a,b", list(app.tree.get_children()) == ["c", "a", "b"])
    app._on_heading_click("title")
    check("Чат ↑ → Абрикос,Банан,Вишня",
          [app.tree.item(i, "values")[2] for i in app.tree.get_children()]
          == ["Абрикос", "Банан", "Вишня"])
    app._on_heading_click("requests")
    check("Число ↓ → 3,2,1 (р37: values[4] — «Число» за новой «Тип»)",
          [int(app.tree.item(i, "values")[4]) for i in app.tree.get_children()]
          == [3, 2, 1])

    # --- р48: сортировка по «Тип» (А→Я; одинаковый тип — «Обновлён» ↓) ---
    print("Сортировка по «Тип» (р48)")
    trows = [
        {"id": "td1", "title": "д1", "type": "del",
         "updated_at": "2026-01-01T10:00:00Z", "created_at": "",
         "updated_local": "01.01.2026 13:00", "created_local": "",
         "requests": 1},
        {"id": "ta1", "title": "а1", "type": "arch",
         "updated_at": "2026-01-02T10:00:00Z", "created_at": "",
         "updated_local": "02.01.2026 13:00", "created_local": "",
         "requests": 1},
        {"id": "tn1", "title": "б1", "type": "",
         "updated_at": "2026-01-03T10:00:00Z", "created_at": "",
         "updated_local": "03.01.2026 13:00", "created_local": "",
         "requests": 1},
        {"id": "ta2", "title": "а2", "type": "arch",
         "updated_at": "2026-01-05T10:00:00Z", "created_at": "",
         "updated_local": "05.01.2026 13:00", "created_local": "",
         "requests": 1},
        {"id": "td2", "title": "д2", "type": "del",
         "updated_at": "2026-01-04T10:00:00Z", "created_at": "",
         "updated_local": "04.01.2026 13:00", "created_local": "",
         "requests": 1},
    ]
    app.rows = trows
    app.rows_by_id = {r["id"]: r for r in trows}
    app.checked.clear()
    app._on_heading_click("type")   # первый клик: А→Я, пустое — ПОСЛЕДНЕЕ (р49)
    check("р49: «Тип» ↑ — arch, del… по алфавиту, обычные ПОСЛЕДНИЕ; внутри типа «Обновлён» ↓",
          list(app.tree.get_children()) == ["ta2", "ta1", "td2", "td1", "tn1"],
          str(list(app.tree.get_children())))
    app._on_heading_click("type")   # второй клик: пустое первым, далее обратно
    check("р49: «Тип» ↓ — обычные первыми, далее по убыванию",
          list(app.tree.get_children()) == ["tn1", "td1", "td2", "ta1", "ta2"],
          str(list(app.tree.get_children())))
    app._sort_col, app._sort_desc = "updated", True  # вернуть по умолчанию

    # --- раунд 24: группировка по проектам ---
    print("Группировка по проектам (р24)")
    prows = [
        {"id": "px", "project": "Альфа", "title": "X",
         "updated_at": "2026-01-05T10:00:00Z", "created_at": "2026-01-01T10:00:00Z",
         "updated_local": "05.01.2026 13:00", "created_local": "01.01.2026 13:00",
         "requests": 1},
        {"id": "py", "project": "Альфа", "title": "Y",
         "updated_at": "2026-01-02T10:00:00Z", "created_at": "2026-01-01T10:00:00Z",
         "updated_local": "02.01.2026 13:00", "created_local": "01.01.2026 13:00",
         "requests": 2},
        {"id": "pz", "project": "Бета", "title": "Z",
         "updated_at": "2026-01-04T10:00:00Z", "created_at": "2026-01-01T10:00:00Z",
         "updated_local": "04.01.2026 13:00", "created_local": "01.01.2026 13:00",
         "requests": 3},
        {"id": "pa", "title": "A", "updated_at": "2026-01-03T10:00:00Z",
         "created_at": "2026-01-01T10:00:00Z", "updated_local": "03.01.2026 13:00",
         "created_local": "01.01.2026 13:00", "requests": 4},
    ]
    app.rows = prows
    app._sort_col, app._sort_desc = "updated", True
    app._apply_filter()
    order = list(app.tree.get_children())
    check("р24: updated ↓ — проекты подряд, топовый передаёт параметры",
          order == ["px", "py", "pz", "pa"], str(order))
    check("р36: имя проекта на верхней строке, далее «++», одиночный — пусто",
          [app.tree.item(i, "values")[1] for i in order]
          == ["Альфа", "•", "Бета", ""],
          str([app.tree.item(i, "values")[1] for i in order]))
    app._sort_col, app._sort_desc = "updated", False
    app._apply_filter()
    order = list(app.tree.get_children())
    check("р24: updated ↑ — топовым стал Y, группы перепорядочились",
          order == ["py", "px", "pa", "pz"], str(order))
    check("р24: ↑ — Y показал имя Альфы, X — «++»",
          [app.tree.item(i, "values")[1] for i in order]
          == ["Альфа", "•", "", "Бета"],
          str([app.tree.item(i, "values")[1] for i in order]))

    # --- раунд 28: сортировка по графе «Проект» ---
    p2rows = [
        {"id": "ax", "project": "Альфа", "title": "X",
         "updated_at": "2026-01-05T10:00:00Z", "created_at": "2026-01-01T10:00:00Z",
         "updated_local": "05.01.2026 13:00", "created_local": "01.01.2026 13:00",
         "requests": 1},
        {"id": "ay", "project": "Альфа", "title": "Y",
         "updated_at": "2026-01-02T10:00:00Z", "created_at": "2026-01-01T10:00:00Z",
         "updated_local": "02.01.2026 13:00", "created_local": "01.01.2026 13:00",
         "requests": 2},
        {"id": "bz", "project": "Бета", "title": "Z",
         "updated_at": "2026-01-04T10:00:00Z", "created_at": "2026-01-01T10:00:00Z",
         "updated_local": "04.01.2026 13:00", "created_local": "01.01.2026 13:00",
         "requests": 3},
        {"id": "sa", "title": "A", "updated_at": "2026-01-03T10:00:00Z",
         "created_at": "2026-01-01T10:00:00Z", "updated_local": "03.01.2026 13:00",
         "created_local": "01.01.2026 13:00", "requests": 4},
        {"id": "sb", "title": "B", "updated_at": "2026-01-01T10:00:00Z",
         "created_at": "2026-01-01T10:00:00Z", "updated_local": "01.01.2026 13:00",
         "created_local": "01.01.2026 13:00", "requests": 5},
    ]
    app.rows = p2rows
    app._on_heading_click("project")  # первый клик → А→Я
    order = list(app.tree.get_children())
    check("р28: Проект ↑ — одиночные первыми, проекты А→Я",
          order == ["sa", "sb", "ax", "ay", "bz"], str(order))
    check("р28: Проект ↑ — имена/++ на местах",
          [app.tree.item(i, "values")[1] for i in order]
          == ["", "", "Альфа", "•", "Бета"],
          str([app.tree.item(i, "values")[1] for i in order]))
    check("р28: Проект ↑ — внутри Альфы чаты по названию",
          [app.tree.item(i, "values")[2] for i in order][2:4] == ["X", "Y"],
          str([app.tree.item(i, "values")[2] for i in order]))
    app._on_heading_click("project")  # второй клик → Я→А
    order = list(app.tree.get_children())
    check("р28: Проект ↓ — проекты Я→А, одиночные в конце",
          order == ["bz", "ay", "ax", "sb", "sa"], str(order))
    check("р28: Проект ↓ — стрелка на заголовке ↓",
          app.tree.heading("project")["text"].endswith("↓"))
    app._sort_col, app._sort_desc = "updated", True
    app._apply_filter()
    # вернуть строки a,b,c и сортировку «Число ↓» — так, как было до блока
    # (дальнейшие секции ☑/фильтр ждут эти строки в дереве)
    app.rows = rows
    app._sort_col, app._sort_desc = "requests", True
    app._apply_filter()

    # --- ☑-колонка ---
    print("Чекбоксы чатов")
    app._set_checked("a", True)
    check("☑ появился", app.tree.item("a", "values")[0] == CHECK_ON)
    app._set_checked("a", False)
    check("☐ после снятия", app.tree.item("a", "values")[0] == CHECK_OFF)
    app._select_all_visible()
    check("Выбрать всё — 3 отмечено", app.checked == {"a", "b", "c"})
    app._clear_all_visible()
    check("Стереть всё — пусто", not app.checked)
    app.search_var.set("бан")
    check("фильтр: виден только Банан", app.visible_ids == ["b"])
    app.search_var.set("")

    # --- раунды 26/37: чекбокс «Показывать скрытые чаты» ---
    subrow = {"id": "sub1", "hidden": True, "type": "wfchld",
              "title": "workflow subagent actor#1@1",
              "updated_at": "2026-01-06T10:00:00Z", "created_at": "2026-01-01T10:00:00Z",
              "updated_local": "06.01.2026 13:00", "created_local": "01.01.2026 13:00",
              "requests": 1}
    app.rows = rows + [subrow]
    app._apply_filter()
    check("р37: скрытый чат по умолчанию невидим", "sub1" not in app.visible_ids)
    app.show_hidden_var.set(True)
    app._apply_filter()
    check("р37: чекбокс показывает скрытый чат", "sub1" in app.visible_ids)
    check("р37: графа «Тип» = wfchld у скрытого",
          app.tree.item("sub1", "values")[3] == "wfchld",
          str(app.tree.item("sub1", "values")[3]))
    check("р26/37: пометка «++»/имя проекта у скрытого корректна",
          app.tree.item("sub1", "values")[1] == "",
          str(app.tree.item("sub1", "values")[1]))
    check("р36/37: фон строки скрытого светло-серый (тег svc)",
          "svc" in app.tree.item("sub1", "tags")
          and str(app.tree.tag_configure("svc")["background"]) == "#e8e8e8",
          str(app.tree.item("sub1", "tags")))
    check("р37: счётчик с чекбоксом = все (N+M одним числом)",
          app._chat_count() == len(app.rows), str(app._chat_count()))
    app.show_hidden_var.set(False)
    app._apply_filter()
    check("р37: снова скрыт", "sub1" not in app.visible_ids)
    check("р37: счётчик без чекбокса — только обычные",
          app._chat_count() == len(rows), str(app._chat_count()))

    # --- WT18 (2.25b): выбранные цветом, диапазон с Shift ---
    print("Выбранные цветом и Shift-диапазон (WT18)")
    d_row = {"id": "d", "title": "Дыня", "updated_at": "2025-12-31T10:00:00Z",
             "created_at": "2025-12-01T10:00:00Z",
             "updated_local": "31.12.2025 13:00",
             "created_local": "01.12.2025 13:00", "requests": 4}
    e_row = {"id": "e", "title": "Ежевика", "updated_at": "2025-12-30T10:00:00Z",
             "created_at": "2025-12-01T10:00:00Z",
             "updated_local": "30.12.2025 13:00",
             "created_local": "01.12.2025 13:00", "requests": 5}
    app.rows = rows + [subrow, d_row, e_row]
    app.rows_by_id = {r["id"]: r for r in app.rows}
    app.checked = set()
    app.show_hidden_var.set(True)
    app._apply_filter()
    app.root.update()
    vis = list(app.visible_ids)
    check("WT18: раскладка — 6 строк, скрытый виден",
          len(vis) == 6 and "sub1" in vis, str(vis))

    class _Ev:
        """Подставное событие клика: y-координата строки и модификаторы
        (0x0001 — Shift); клики идут через общий _on_tree_click."""

        def __init__(self, y: int, state: int = 0) -> None:
            self.y = y
            self.state = state

    def _click(iid: str, shift: bool = False) -> None:
        """Клик по строке в свёрнутом окне: bbox пуст — y ищется
        сканированием identify_row с шагом 5px (строки ~20px)."""
        for y in range(0, 700, 5):
            if app.tree.identify_row(y) == iid:
                app._on_tree_click(_Ev(y, 0x0001 if shift else 0))
                return
        raise AssertionError(f"строка {iid} не найдена по y")

    hid = "sub1"
    first = vis[1]
    _click(first)
    check("WT18: клик по невыбранной строке — флаг поднят",
          getattr(app, "_select_flag", None) is True, "")
    check("WT18: подсветки последней щёлкнутой строки нет",
          not app.tree.selection(), str(app.tree.selection()))
    _click(hid)
    check("WT18: цвет по сочетаниям — выбранный «sel», скрытый "
          "выбранный «sel_svc» темнее (константы модуля)",
          list(app.tree.item(first, "tags")) == ["sel"]
          and list(app.tree.item(hid, "tags")) == ["sel_svc"]
          and str(app.tree.tag_configure("sel").get("background"))
          == str(app_module.TREE_SELECT_BG)
          and str(app.tree.tag_configure("sel_svc").get("background"))
          == str(app_module.TREE_SELECT_HIDDEN_BG),
          f"{app.tree.item(first, 'tags')}/"
          f"{app.tree.item(hid, 'tags')}")
    _click(first)
    check("WT18: клик по выбранной — снятие выбора, флаг сброшен, "
          "обычный без окраски",
          not getattr(app, "_select_flag", True)
          and list(app.tree.item(first, "tags")) == [],
          f"tags={app.tree.item(first, 'tags')}")
    _click(hid)
    check("WT18: скрытый невыбранный — серый svc, как прежде",
          list(app.tree.item(hid, "tags")) == ["svc"]
          and str(app.tree.tag_configure("svc")["background"]) == "#e8e8e8",
          f"tags={app.tree.item(hid, 'tags')}")
    # Shift без флага — одиночный выбор, флаг поднимается
    _click(vis[1], shift=True)
    check("WT18: Shift без флага — одиночный выбор, флаг поднят",
          app.checked == {vis[1]}
          and getattr(app, "_select_flag", None) is True,
          str(sorted(app.checked)))
    # Shift с флагом — диапазон ДОБАВЛЯЕТСЯ к прежним отметкам (2.29b,
    # bug32: прежнее решение «диапазон заменяет выбор» отменено
    # владельцем 03.12.2026); чаты вне диапазона не меняются, включая
    # скрытые; диапазон строится вдали от скрытой строки
    hid_pos = vis.index(hid)
    safe = [i for i in range(len(vis)) if i != hid_pos]
    outside, p1, p3 = vis[safe[0]], vis[safe[1]], vis[safe[3]]
    app.checked = {outside, hid}
    _click(p1)
    _click(p3, shift=True)
    check("2.29b (7.5): Shift добавляет диапазон к прежним отметкам, "
          "внешние и скрытый не тронуты",
          app.checked == ({outside, hid}
                          | set(vis[safe[1]:safe[3] + 1])),
          str(sorted(app.checked)))
    check("2.29b (7.5): якорь — последняя щёлкнутая строка",
          getattr(app, "_select_numstr", None) == p3,
          str(getattr(app, "_select_numstr", None)))
    # 2.32b (bug57, решение владельца 11.12.2026): Shift по отмеченной
    # строке диапазона НИЧЕГО не снимает — диапазон от последней
    # щёлкнутой (p3) до новой (p1) остаётся отмечен; якорь — новая
    # строка (p1). Прежняя проверка «диапазон снимается» заменена:
    # владелец отменил снятие («клик с шифтом никогда не должен
    # приводить к сбросу каких-либо чекбоксов»)
    _click(p1, shift=True)
    check("2.32b (bug57): Shift по отмеченной строке диапазон не снимает",
          app.checked == ({outside, hid}
                          | set(vis[safe[1]:safe[3] + 1])),
          str(sorted(app.checked)))
    check("2.32b (bug57): после Shift-клика последняя щёлкнутая — новая "
          "строка, флаг поднят",
          getattr(app, "_select_numstr", None) == p1
          and getattr(app, "_select_flag", None) is True,
          str(getattr(app, "_select_numstr", None)))
    # случай владельца: первая и последняя строки отмечены ОБЫЧНЫМИ
    # кликами, затем Shift по последней — и они, и все промежуточные
    # остаются отмеченными (прежде — сбрасывались; флаг последней
    # щёлкнутой при этом должен жить — отметки чистим напрямую, без
    # _apply_filter, который сбрасывает флаг по правилу WT18)
    for d in list(app.checked):
        app._set_checked(d, False)
    vis = list(app.visible_ids)
    _click(vis[0])
    _click(vis[-1])
    _click(vis[-1], shift=True)
    check("2.32b (bug57): первая и последняя отмечены, Shift по последней "
          "— отмечены все строки списка",
          app.checked == set(vis), str(len(app.checked)))
    # Shift по неотмеченной строке добавляет, не снимая отмеченных: после
    # случая владельца отмечено всё; снимем одну строку напрямую (не
    # кликом — клик сместил бы последнюю щёлкнутую), затем Shift по
    # соседней с последней: диапазон из двух нижних строк добавляется,
    # снятая строка (она выше) снятой и остаётся, прочие живы
    mid = vis[len(vis) // 2]
    app._set_checked(mid, False)
    _click(vis[-2], shift=True)
    check("2.32b (bug57): Shift по новой строке — диапазон добавлен, "
          "снятая прежде строка не вернулась, прочие отметки живы",
          app.checked == set(vis) - {mid}
          and getattr(app, "_select_numstr", None) == vis[-2],
          str(len(app.checked)))
    # Shift вниз по списку до снятой строки — она отмечается (диапазон
    # от последней щёлкнутой vis[-2] до неё)
    _click(mid, shift=True)
    check("2.32b (bug57): Shift до снятой строки — весь список отмечен",
          app.checked == set(vis), str(len(app.checked)))
    # Shift не обязан быть нажат на последней щёлкнутой строке: она
    # отмечена обычным кликом, Shift — только на новой
    for d in list(app.checked):
        app._set_checked(d, False)
    _click(vis[2])
    _click(vis[5], shift=True)
    check("2.32b (bug57): Shift только на новой строке — диапазон от "
          "последней щёлкнутой, включая обе",
          app.checked == set(vis[2:6]), str(sorted(app.checked)))
    # 2.33b (bug67, решение владельца 12.12.2026): началом диапазона —
    # чат с курсором (тёмно-синяя полоса дерева). В самотесте клики
    # идут напрямую, классовая привязка дерева выделение не ставит —
    # курсор ставится selection_set (в окне его ставит клик или стрелки)
    for d in list(app.checked):
        app._set_checked(d, False)
    vis = list(app.visible_ids)
    app.checked.discard(vis[2])
    app.tree.selection_set(vis[2])    # курсор на невыбранном чате
    _click(vis[4], shift=True)        # Shift ниже курсора
    check("2.33b (bug67): курсор на невыбранном, Shift ниже — отмечены "
          "все строки от курсора до клика, включая обе",
          app.checked == set(vis[2:5]), str(sorted(app.checked)))
    check("2.33b (bug67): после Shift-клика последняя щёлкнутая — "
          "строка клика, флаг поднят",
          getattr(app, "_select_numstr", None) == vis[4]
          and getattr(app, "_select_flag", None) is True, "")
    # Shift выше курсора — диапазон от клика до курсора; отмеченная вне
    # диапазона строка не снимается
    for d in list(app.checked):
        app._set_checked(d, False)
    app.checked.add(vis[5])
    app.tree.selection_set(vis[2])
    _click(vis[0], shift=True)        # Shift выше курсора
    check("2.33b (bug67): Shift выше курсора — отмечены от клика до "
          "курсора, отмеченная вне диапазона не снята",
          app.checked == set(vis[0:3]) | {vis[5]}, str(sorted(app.checked)))
    # сценарий владельца: клик по строке дважды — отметка и снятие,
    # флаг сброшен, курсор остался на ней; Shift по другой — диапазон
    for d in list(app.checked):
        app._set_checked(d, False)
    _click(vis[3])
    _click(vis[3])                    # снятие, флаг сброшен
    app.tree.selection_set(vis[3])    # курсор на невыбранной
    _click(vis[5], shift=True)
    check("2.33b (bug67): курсор на невыбранном после снятия кликами — "
          "Shift отмечает от курсора до клика",
          app.checked == set(vis[3:6])
          and getattr(app, "_select_flag", None) is True,
          str(sorted(app.checked)))
    # курсор, сдвинутый без клика (стрелки — в окне), тоже якорь:
    # Shift от новой позиции курсора
    app.tree.selection_set(vis[4])
    _click(vis[1], shift=True)
    check("2.33b (bug67): курсор со стрелок — Shift от него до клика, "
          "вне диапазона не тронут",
          set(vis[1:5]) <= app.checked and vis[0] not in app.checked
          and vis[5] in app.checked, str(sorted(app.checked)))
    app.tree.selection_remove(*app.tree.selection())
    check("2.33b (bug67): курсор снят — как в самотесте прежде",
          not app.tree.selection(), str(app.tree.selection()))
    # обычный клик по отмеченной — по-прежнему снимает (это не Shift)
    _click(vis[3])
    check("2.32b (bug57): обычный клик по отмеченной снимает её (это не "
          "Shift), флаг сброшен",
          vis[3] not in app.checked
          and not getattr(app, "_select_flag", True),
          str(sorted(app.checked)))
    # обычный клик — одиночная отметка, флаг поднимается; повторный —
    # снятие и флаг сброшен
    _click(p3)
    check("WT18: клик по снятой строке — одиночная отметка, флаг поднят",
          p3 in app.checked
          and getattr(app, "_select_flag", None) is True,
          str(sorted(app.checked)))
    _click(p3)
    check("WT18: клик по выбранной — снятие, флаг сброшен",
          p3 not in app.checked
          and not getattr(app, "_select_flag", True),
          str(sorted(app.checked)))
    # сортировка сбрасывает флаг
    app.checked.discard(vis[3])
    _click(vis[3])
    app._on_heading_click("title")
    check("WT18: сортировка сбрасывает флаг «выбор чата»",
          not getattr(app, "_select_flag", True), "")
    app._sort_col, app._sort_desc = "updated", True
    app._apply_filter()
    app.root.update()
    vis = list(app.visible_ids)
    # поиск сбрасывает флаг
    _click(vis[3])
    app.search_var.set("ын")
    check("WT18: поиск сбрасывает флаг «выбор чата»",
          not getattr(app, "_select_flag", True), "")
    app.search_var.set("")
    app.root.update()
    vis = list(app.visible_ids)
    # обновление списка сбрасывает флаг
    _click(vis[3])
    app._on_list_ready(list(app.rows))
    check("WT18: обновление списка сбрасывает флаг «выбор чата»",
          not getattr(app, "_select_flag", True), "")
    # кнопки — как прежде, флаг не поднимают
    app.checked = set()
    app._apply_filter()
    app._select_all_visible()
    check("WT18: «Выбрать всё» — все отмечены, флаг не поднят",
          app.checked == set(app.visible_ids)
          and not getattr(app, "_select_flag", True),
          str(len(app.checked)))
    app._clear_all_visible()
    check("WT18: «Снять выбор» — пусто, флаг не поднят",
          not app.checked and not getattr(app, "_select_flag", True), "")
    # вернуть состояние блока р37 (дальнейшие секции ждут его)
    app.rows = rows + [subrow]
    app.rows_by_id = {r["id"]: r for r in app.rows}
    app.checked = set()
    app.show_hidden_var.set(False)
    app._apply_filter()

    # --- р43: «Ток», пресет «как видит модель» ---
    # 2.29b (проверка 7.3): единицы колонки «Ток» — из текстов языка
    # (fmt_unit_k/fmt_unit_m, как в экспорте): русский — «К/М»
    check("р43/2.29b: _fmt_tokens сокращает, единицы языка (русский — К/М)",
          app_module._fmt_tokens(911520) == "912К"
          and app_module._fmt_tokens(234567) == "235К"
          and app_module._fmt_tokens(1500000) == "1.5М"
          and app_module._fmt_tokens(999) == "999"
          and app_module._fmt_tokens(None) == "",
          f"{app_module._fmt_tokens(911520)},"
          f"{app_module._fmt_tokens(234567)}")
    app.lang_var.set("en")
    app._on_lang_change()
    check("2.29b: «Ток» на английском — K/M",
          app_module._fmt_tokens(911520) == "912K"
          and app_module._fmt_tokens(1500000) == "1.5M",
          f"{app_module._fmt_tokens(911520)}")
    app.lang_var.set("ru")
    app._on_lang_change()
    check("р43: контекстный чекбокс по умолчанию выкл",
          app._options_for("md")["context_view"] is False,
          str(app._options_for("md")))
    app.mode_var.set("zcode")
    app.opt_vars["md"]["ctx"].set(True)
    check("р43: context_view=True в ZCode при вкл. ряде",
          app._options_for("md")["context_view"] is True, "")
    app.mode_var.set("autoclaw")
    check("р43: context_view=False в AutoClaw (ряд скрыт)",
          app._options_for("md")["context_view"] is False, "")
    app.opt_vars["md"]["ctx"].set(False)
    # invoke() на disabled-кнопке — no-op: дождаться простоя фоновых заданий
    for _ in range(200):
        if not app.runner.busy():
            break
        wait_idle(app, 25)
    app.btn_as_model.invoke()
    check("р43: пресет выставил матрицу (ctx/tools вкл, narration выкл) во "
          "всех столбцах (2.30b, WT26: + html)",
          all(app.opt_vars[f]["ctx"].get() and app.opt_vars[f]["tools"].get()
              and not app.opt_vars[f]["narration"].get()
              for f in ("md", "txt", "json", "html")),
          str({f: dict(app.opt_vars[f]) for f in ("md",)}))
    check("р43/р82: статус пресета",
          "актуальный контекст" in app.status_lbl.cget("text"),
          app.status_lbl.cget("text"))
    for f in ("md", "txt", "json", "html"):
        app.opt_vars[f]["ctx"].set(False)
        app.opt_vars[f]["tools"].set(False)

    # --- матрица опций → ExportOptions по форматам ---
    print("Матрица опций → ExportOptions")
    app.opt_vars["md"]["tools"].set(True)
    app.opt_vars["md"]["bom"].set(False)
    check("BOM txt независим (остался True)", app.opt_vars["txt"]["bom"].get() is True)
    app.tool_limit_var.set("500")
    opts_md = app._options_for("md")
    check("md: tools=True", opts_md["tools"] is True, str(opts_md))
    check("md: tool_limit 500", opts_md["tool_limit"] == 500)
    app.tool_limit_var.set("0")
    check("доделка 2.38rc: лимит 0 принимается полем (0 = без ограничения)",
          app._tool_limit_int() == 0
          and app._options_for("md")["tool_limit"] == 0)
    app.tool_limit_var.set("500")
    _old_batch, _old_status = app._batch, app.status_lbl.cget("text")
    app._batch = {"total": 1, "ok": 0, "errors": []}
    app._handle_event(("progress", 0, 1))
    app._handle_event(("pack", 10, 120))
    check("доделка 2.38rc: статус пака — «0 из 1 (10 из 120)» в скобках",
          app.status_lbl.cget("text")
          == tr("status_batch_pack", done=0, total=1, pdone=10, ptotal=120),
          repr(app.status_lbl.cget("text")))
    app._batch = _old_batch
    app.status_lbl.config(text=_old_status)
    check("md: bom=False (по-форматно, ER-3)", opts_md["bom"] is False)
    opts_txt = app._options_for("txt")
    check("txt: tools=False (матрица независима)", opts_txt["tools"] is False)
    check("txt: bom=True (BOM независим)", opts_txt["bom"] is True)
    opts_json = app._options_for("json")
    check("json: bom всегда False", opts_json["bom"] is False)
    app.opt_vars["md"]["all_files"].set(True)
    check("autoclaw: all_files передаётся",
          app._options_for("md")["all_files"] is True)
    app.mode_var.set("zcode")
    check("zcode: all_files не передаётся (раунд 19)",
          app._options_for("md")["all_files"] is False)
    app.mode_var.set("autoclaw")
    app.opt_vars["md"]["all_files"].set(False)

    app.opt_vars["md"]["bom"].set(True)
    check("md: bom=True при BOM on", app._options_for("md")["bom"] is True)

    app.opt_vars["md"]["tools"].set(False)
    app._update_limit_state()
    check("лимит серый при всех tools off", app.tool_limit_box.instate(["disabled"]))

    # --- р81: no_files удалён; папка экспорта; копирование без выделения ---
    print("р81: no_files удалён; некорректная папка; копирование поля")
    check("р81 (п.4): строк no_files в матрице нет (ряды — как в таблице "
          "опций; 2.30b, WT26: первый ряд — copy_files)",
          [key for key, _i18n in app_module.MATRIX_ROWS]
          == ["copy_files", "tools", "narration", "all_files", "bom", "ctx"]
          and {key for key, _i18n in app_module.MATRIX_ROWS}
          == {"copy_files", "tools", "narration", "all_files", "bom", "ctx"}
          and all("no_files" not in app.opt_vars[f]
                  for f in ("md", "txt", "json", "html")),
          str([key for key, _i18n in app_module.MATRIX_ROWS]))
    old_out = app.output_var.get()
    app.last_file = None
    app.output_var.set(r"C:\__нет_такой_папки__")
    app._open_folder()
    check("р81 (п.5): несуществующая папка → статус, ничего не открыто",
          app.status_lbl.cget("text") == tr("msg_bad_outdir")
          and app_module.ERROR_FG in str(app.status_lbl.cget("foreground")),
          app.status_lbl.cget("text"))
    app.output_var.set(old_out)

    entry81 = tk.Entry(app.root)
    entry81.insert(0, "ABCDEF")
    entry81.selection_clear()
    app._entry_copy_cut(entry81, False)
    check("р81 (п.6): копирование без выделения — весь текст",
          root.clipboard_get() == "ABCDEF", root.clipboard_get())
    entry81.selection_range(2, 4)
    app._entry_copy_cut(entry81, False)
    check("р81 (п.6): копирование с выделением — только оно",
          root.clipboard_get() == "CD", root.clipboard_get())
    entry81.selection_clear()
    app._entry_copy_cut(entry81, True)
    check("р81 (п.6): вырезание без выделения — весь текст, поле пусто",
          root.clipboard_get() == "ABCDEF" and entry81.get() == "",
          f"{root.clipboard_get()!r}, поле={entry81.get()!r}")
    entry81.destroy()

    # --- р82: новые подписи пресета/кнопок; снятие ошибки папки ---
    print("р82: подписи пресета/кнопок; ошибка папки снимается")
    check("р82 (п.1): чекбокс «Только актуальный контекст»",
          tr("row_ctx") == "Только актуальный контекст")
    check("р82 (п.1): кнопка «Пресет: актуальный контекст модели»",
          app.btn_as_model.cget("text") == "Пресет: актуальный контекст модели",
          app.btn_as_model.cget("text"))
    check("р82 (п.2): сайт и Donate",
          app.btn_site.cget("text") == "Vadim R.M. - vmgames.com"
          and app.btn_donate.cget("text") == "Vadim R.M. - Donate",
          f"{app.btn_site.cget('text')!r} / {app.btn_donate.cget('text')!r}")
    good_dir82 = str(TMP)
    real_ask82 = app_module.filedialog.askdirectory
    app_module.filedialog.askdirectory = lambda **_k: good_dir82
    try:
        app._browse_output()
    finally:
        app_module.filedialog.askdirectory = real_ask82
    check("р82 (п.3): выбрана корректная папка → ошибка снята",
          app.output_var.get() == good_dir82
          and app.status_lbl.cget("text") != tr("msg_bad_outdir"),
          f"поле={app.output_var.get()!r}, статус={app.status_lbl.cget('text')!r}")
    app.output_var.set(old_out)

    # --- р83: сверхдлинные строки — обрезка 500 + жёлтая нота ---
    # WT19: файлы lang.N (формат: номер, имя, JSON); нота называет lang.1
    print("р83: длинные строки — обрезка 500 + жёлтая нота")
    lang_path83 = TMP / "lang.1"
    backup83 = (lang_path83.read_text(encoding="utf-8-sig")
                if lang_path83.exists() else None)
    lang_path83.write_text(
        json.dumps({"_version": 3, "lang_name": "ru",
                    "btn_donate": "D" * 600}, ensure_ascii=False),
        encoding="utf-8-sig")   # 2.32b (bug59): файл формата 3
    app.lang_var.set("en")   # смена туда-обратно перечитает lang.1
    app._on_lang_change()
    app.lang_var.set("ru")
    app._on_lang_change()
    check("р83: значение lang-файла обрезано до 500",
          len(tr("btn_donate")) == 500, len(tr("btn_donate")))
    # 2.30b (языковые файлы): файл lang.1 частичный (один ключ btn_donate)
    # — надпись ноты в нём отсутствует, и текст ноты — встроенный
    # английский (номер 2), каким бы ни был номер файла; сравнение — с
    # текущей строкой tr, не с конкретным языком
    check("р83: жёлтая нота о длинных строках называет lang.1 (текст "
          "надписи — встроенный английский: ключа в частичном файле нет)",
          app.status_lbl.cget("text")
          == i18n.tr("msg_long_strings").format(files="lang.1")
          and app_module.WARN_FG in str(app.status_lbl.cget("foreground")),
          f"{app.status_lbl.cget('text')!r} / "
          f"{i18n.tr('msg_long_strings')!r}")
    if backup83 is None:
        lang_path83.unlink()
        i18n.write_factory("1", lang_path83)   # WT19: вернуть заводской
    else:
        lang_path83.write_text(backup83, encoding="utf-8-sig")
    app._on_lang_change()
    check("р83: восстановлено — ноты нет",
          i18n.tr("msg_long_strings").split(":")[0]
          not in app.status_lbl.cget("text")
          and tr("btn_donate") == "Vadim R.M. - Donate",
          app.status_lbl.cget("text"))
    app.opt_vars["json"]["tools"].set(True)
    app._update_limit_state()
    check("лимит активен при tools on (json)", app.tool_limit_box.instate(["!disabled"]))
    app.opt_vars["json"]["tools"].set(False)
    app._update_limit_state()

    # --- single-задание (ER-2 + chat_ids раунда 20) ---
    print("single-задание")
    app.mode_var.set("autoclaw")  # р76: стартовый режим теперь zcode;
    app._mode = "autoclaw"        # блок проверяет субпапку AutoClaw
    app.output_var.set(str(TMP_OUT))
    single_job = app._single_job(["md"], app._chat_output_dir(), ["a", "b"])
    check("single: kind=single, out_dir = субпапка режима, chat_ids (р13/20)",
          single_job["kind"] == "single"
          and single_job["out_dir"] == str(TMP_OUT / "AutoClaw Chats")
          and single_job["chat_ids"] == ["a", "b"],
          str(single_job))
    check("имена субпапок чатов (раунд 13)",
          app_module.CHAT_SUBDIRS == {"autoclaw": "AutoClaw Chats",
                                      "zcode": "ZCode Chats"})
    check("single: формат md", single_job["formats"] == ["md"])
    check("single: options — поля ExportOptions (р43: +context_view; "
          "р81: no_files удалён; 2.30b, WT26: +copy_files)",
          set(single_job["options"]["md"])
          == {"copy_files", "tools", "narration", "tool_limit", "all_files",
              "bom", "lang", "context_view", "app_version"})

    # --- реальный список AutoClaw ---
    print("Список диалогов (AutoClaw)")
    # р49: список — из ЛОКАЛЬНОЙ копии (архитектура р46; экспорт-задания
    # тоже читают копию — раньше здесь был мастер, списки расходились)
    _ad = adapter_for("autoclaw")
    _con = _ad.open(config.local_db_path("autoclaw"))
    real_rows = _ad.list_chats(_con)
    _ad.close(_con)
    check("движок вернул диалоги", len(real_rows) > 0)
    # р48: для экспорта берём ВИДИМЫЕ чаты (архивные скрыты за чекбоксом)
    vis_rows = [r for r in real_rows if not r.get("hidden")] or real_rows
    app.rows = real_rows
    app.rows_by_id = {r["id"]: r for r in real_rows}
    app.checked.clear()
    app._apply_filter()
    # р48: в списке есть скрытые (архивные) чаты — таблица показывает
    # только видимые (равно visible_ids), скрытые ждут чекбокса
    check("таблица заполнена (р48: только видимые, скрытые за чекбоксом)",
          len(app.tree.get_children()) == len(app.visible_ids)
          == sum(1 for r in real_rows if not r.get("hidden")),
          f"дерево={len(app.tree.get_children())}, "
          f"видимые={len(app.visible_ids)}, всего={len(real_rows)}")
    app._on_list_ready(real_rows)
    check("по умолчанию отмечен первый видимый",
          len(app.checked) == 1 and app.visible_ids[0] in app.checked)
    # --- S1 (шаг 3, WT16): столбцы окна списка — свободная ширина ---
    ALL_COLS = ("check", "project", "title", "type", "requests", "tokens",
                "updated", "created")
    NON_CHECK = ("project", "title", "type", "requests", "tokens",
                 "updated", "created")
    # старт: дефолтные ширины пропорционально под ширину таблицы (598)
    app.cfg["column_widths"] = {}   # 2.36rc: старт без сохранённых ширин
    app._fit_width = None
    app._fit_columns(598)
    total598 = sum(app.tree.column(c)["width"] for c in ALL_COLS)
    check("S1-3: старт — сумма колонок ≈ 598px", abs(total598 - 598) <= 8,
          f"сумма={total598}")
    check("S1-3: старт — «Чат» = 340 пропорционально (562 из 804)",
          app.tree.column("title")["width"] == round(340 * 562 / 804),
          str(app.tree.column("title")["width"]))
    # (1) ручная правка переживает пересчёт с той же шириной
    app._fit_width = app.tree.winfo_width()  # база = фактическая ширина
    app.tree.column("title", width=123)
    app._fit_columns(None)  # пересчёта нет (ширина та же) — правка жива
    win_w = app.tree.winfo_width()
    sum_now = sum(app.tree.column(c)["width"] for c in ALL_COLS)
    check("S1-3 (1): ручная ширина «Чат»=123 пережила пересчёт",
          app.tree.column("title")["width"] == 123,
          f"«Чат»={app.tree.column('title')['width']}")
    # (1а/1б → 2.29b, bug33): после подгонки сумма ширин равна ширине
    # таблицы — пустого места справа и горизонтальной прокрутки нет
    app._fit_width = None
    app._fit_columns()
    sum_fit = sum(app.tree.column(c)["width"] for c in ALL_COLS)
    check("2.29b (bug33): сумма ширин равна ширине таблицы",
          abs(sum_fit - app.tree.winfo_width()) <= 7,
          f"сумма={sum_fit}, ширина={app.tree.winfo_width()}")
    check("2.29b (bug33): горизонтальной прокрутки нет",
          not app.tree.cget("xscrollcommand"),
          str(app.tree.cget("xscrollcommand")))
    # (2 → 2.29b, bug33; 2.35rc, bug77): окно шире на 20% — когда во всех
    # столбцах всё видно (здесь — план без литер), расширение идёт
    # пропорционально (сумма = новой ширине); все по 24 — у равных поровну
    _saved_src = app._plan_src
    app._plan_src = {}
    app._plan = None
    for c in NON_CHECK:
        app.tree.column(c, width=24, minwidth=24)
    w0 = app.tree.winfo_width()
    app._fit_width = w0
    w1 = round(w0 * 1.2)
    expected2 = round(24 * (w1 - app_module.TREE_DEFAULT_WIDTHS["check"])
                      / (len(NON_CHECK) * 24))
    app._fit_columns(w1)
    for c in NON_CHECK:
        got = app.tree.column(c)["width"]
        check(f"S1-3 (2): окно +20%, всё видно — «{c}» = {expected2} "
              "(пропорционально)",
              abs(got - expected2) <= (4 if c == NON_CHECK[-1] else 1),
              f"24 -> {got} (ожидалось {expected2})")
    app._plan_src = _saved_src      # настоящий список — план заново
    app._plan = None

    # (3 → 2.35rc, bug77 — алгоритм владельца, слова 17.12.2026): при
    # расширении добавленная ширина идёт по одной литере в столбец с
    # наибольшим числом невидимых литер. Модельный список: 30 строк,
    # «Чат» около 90 литер (скрытых в разы больше, чем в датах), даты по
    # 16, проект 6, тип и число короткие; столбцы по 24 px; база
    # _fit_width = сумма столбцов (168) + «☑» (36) = 204
    _saved_rows = app.rows
    app.rows = [
        {"id": f"m77_{i}",
         "title": f"Очень длинное название чата номер {i}: подробное "
                  "описание темы разговора и всего остального, что было "
                  "сказано за это время",
         "project": f"prj-{i % 5:02d}", "type": "q", "requests": 123,
         "tokens": 0, "hidden": False, "updated_at": "", "created_at": "",
         "updated_local": "17.12.2026 14:03",
         "created_local": "17.12.2026 09:15"}
        for i in range(30)]
    app._apply_filter()
    from gui import colwidth
    plan77 = app._hidden_plan()
    for c in NON_CHECK:
        app.tree.column(c, width=24, minwidth=24)

    def _hidden77(widths: dict) -> dict:
        # 2.36rc: число невидимых литер столбца — по самой обрезанной строке
        return {c: colwidth.hidden_letters(plan77.get(c, ()), widths[c])
                for c in NON_CHECK}

    before77 = {c: app.tree.column(c)["width"] for c in NON_CHECK}
    hidden77 = _hidden77(before77)
    most77 = max(NON_CHECK, key=lambda c: hidden77[c])
    check("2.35rc (bug77): модельный список — больше всего невидимых литер "
          "у «Чата»; у коротких столбцов всё видно",
          most77 == "title" and hidden77["title"] > 50
          and hidden77["type"] == 0 and hidden77["requests"] == 0
          and hidden77["tokens"] == 0,
          str(hidden77))
    app._fit_width = 204
    app._fit_columns(204 + 300)
    after77 = {c: app.tree.column(c)["width"] for c in NON_CHECK}
    grown77 = {c: after77[c] - before77[c] for c in NON_CHECK}
    check("2.35rc (bug77): +300 px — все 300 получает «Чат» (обрезан "
          "сильнее всех), остальные столбцы не меняются",
          grown77["title"] == 300
          and all(grown77[c] == 0 for c in NON_CHECK if c != "title"),
          str(grown77))
    hidden_after = _hidden77(after77)
    check("2.35rc (bug77): в «Чате» видно больше литер, невидимых меньше",
          hidden_after["title"] < hidden77["title"]
          and hidden_after["type"] == 0,
          f"{hidden77['title']} -> {hidden_after['title']}")
    app._fit_columns(204 + 301)
    after78 = {c: app.tree.column(c)["width"] for c in NON_CHECK}
    check("2.35rc (bug77): ещё +1 px — снова «Чат» (по-прежнему больше "
          "всех невидимых литер)",
          after78["title"] == after77["title"] + 1
          and all(after78[c] == after77[c] for c in NON_CHECK
                  if c != "title"),
          f"{after77['title']} -> {after78['title']}")
    # всё видно — дальнейшее расширение пропорционально текущим ширинам
    app._fit_columns(204 + 20000)
    after79 = {c: app.tree.column(c)["width"] for c in NON_CHECK}
    hidden79 = _hidden77(after79)
    check("2.35rc (bug77): +20 000 px — во всех столбцах все литеры видны; "
          "сумма = ширине таблицы",
          all(h == 0 for h in hidden79.values())
          and sum(after79.values()) + app_module.TREE_DEFAULT_WIDTHS["check"]
          == 204 + 20000,
          f"{hidden79} / {sum(after79.values())}")
    ratio4 = (sum(after79.values()) + 700) / sum(after79.values())
    app._fit_columns(204 + 20700)
    after4 = {c: app.tree.column(c)["width"] for c in NON_CHECK}
    check("2.35rc (bug77): все литеры видны — дальнейшее расширение "
          "пропорционально ширинам столбцов",
          all(abs(after4[c] - round(after79[c] * ratio4))
              <= (4 if c == NON_CHECK[-1] else 1) for c in NON_CHECK),
          str({c: (after79[c], after4[c]) for c in NON_CHECK}))
    # сжатие — пропорционально, число невидимых литер не считается
    ratio5 = (sum(after4.values()) - 1000) / sum(after4.values())
    app._fit_columns(204 + 19700)
    after5 = {c: app.tree.column(c)["width"] for c in NON_CHECK}
    check("2.35rc (bug77): сжатие — все столбцы пропорционально ширинам "
          "(невидимые литеры не считаются)",
          all(abs(after5[c] - round(after4[c] * ratio5))
              <= (4 if c == NON_CHECK[-1] else 1) for c in NON_CHECK),
          str({c: (after4[c], after5[c]) for c in NON_CHECK}))
    # настоящий список — назад; столбцы — под фактическую ширину таблицы
    app.rows = _saved_rows
    app._apply_filter()
    app._fit_width = None
    app._fit_columns()
    # --- 2.36rc (bug77): число невидимых литер столбца — по самой
    # обрезанной его строке, а не сумма по строкам (2.35rc: дата, обрезанная
    # в каждой строке, набирала сумму и растёт первой — замечание владельца
    # 3 к ver. 2.35). Модельный список: 60 строк, даты по 16 литер в каждой
    # (по сумме невидимых литер дата первая), два длинных названия; столбцы
    # по 24 px, база _fit_width = 204
    _saved_rows36 = app.rows
    app.rows = [
        {"id": f"m236_{i}",
         "title": ("Очень длинное название чата с подробным описанием темы "
                   "разговора и всего остального, что было сказано за это "
                   "время и позже" if i in (3, 40) else f"Чат номер {i}"),
         "project": "p", "type": "q", "requests": 1,
         "tokens": 0, "hidden": False, "updated_at": "", "created_at": "",
         "updated_local": "17.12.2026 14:03",
         "created_local": "17.12.2026 09:15"}
        for i in range(60)]
    app._apply_filter()
    plan36 = app._hidden_plan()
    flat36 = colwidth.make_plan(app._plan_src)
    hidden36 = {c: colwidth.hidden_letters(plan36.get(c, ()), 24)
                for c in NON_CHECK}
    sum36 = {c: len(flat36[c]) - colwidth.visible_count(flat36[c], 24)
             for c in NON_CHECK}
    for c in NON_CHECK:
        app.tree.column(c, width=24, minwidth=24)
    check("2.36rc (bug77): дата обрезана в каждой из 60 строк — по сумме "
          "невидимых литер она первая, по самой обрезанной строке — «Чат»",
          hidden36["title"] > hidden36["updated"] >= 10
          and sum36["updated"] > sum36["title"],
          f"строка {hidden36} / сумма {sum36}")
    base36 = {c: app.tree.column(c)["width"] for c in NON_CHECK}
    app._fit_width = 204
    app._fit_columns(304)
    grown36 = {c: app.tree.column(c)["width"] - base36[c] for c in NON_CHECK}
    check("2.36rc (bug77): +100 px — всё «Чату» (самое длинное название "
          "обрезано сильнее всех), «Обновлён» и остальные не меняются",
          grown36["title"] == 100
          and all(grown36[c] == 0 for c in NON_CHECK if c != "title"),
          str(grown36))
    app._fit_columns(1204)
    grown36 = {c: app.tree.column(c)["width"] - base36[c] for c in NON_CHECK}
    check("2.36rc (bug77): ещё +900 px — во всех столбцах всё видно "
          "(даты получили своё после «Чата»), остаток всем пропорционально; "
          "сумма = ширине таблицы",
          colwidth.hidden_letters(plan36["title"],
                                  app.tree.column("title")["width"]) == 0
          and grown36["updated"] > 0 and grown36["created"] > 0
          and sum(app.tree.column(c)["width"] for c in ALL_COLS) == 1204,
          str(grown36))

    # --- 2.36rc (bug80): ширины в настройках — старт с сохранёнными ----
    saved36 = {"check": 36, "project": 150, "title": 400, "type": 60,
               "requests": 70, "tokens": 50, "updated": 100, "created": 100}
    app.cfg["column_widths"] = dict(saved36)
    app._fit_width = None
    app._fit_columns(sum(saved36.values()))
    check("2.36rc (bug80): старт с сохранёнными ширинами в окне той же "
          "ширины — ширины ровно сохранённые",
          {c: app.tree.column(c)["width"] for c in ALL_COLS} == saved36,
          str({c: app.tree.column(c)["width"] for c in ALL_COLS}))
    app._fit_width = None
    app._fit_columns(700)
    got36 = {c: app.tree.column(c)["width"] for c in ALL_COLS}
    ratio36 = (700 - 36) / (sum(saved36.values()) - 36)
    check("2.36rc (bug80): окно уже (таблица 700 px) — сохранённые ширины "
          "сжаты пропорционально, как при тяге окна; сумма = ширине таблицы",
          got36["check"] == 36
          and all(abs(got36[c] - round(saved36[c] * ratio36)) <= 1
                  for c in NON_CHECK)
          and sum(got36.values()) == 700, str(got36))
    app._fit_width = None
    app._fit_columns(1166)
    got36 = {c: app.tree.column(c)["width"] for c in ALL_COLS}
    check("2.36rc (bug80): окно шире сохранённых (таблица 1166 px) — "
          "добавка по невидимым литерам: +200 px «Чату», остальные как "
          "сохранены",
          got36 == {**saved36, "title": 600}, str(got36))
    app.cfg["column_widths"] = {"title": 300, "check": 36}   # не все столбцы
    app._fit_width = None
    app._fit_columns(875)
    check("2.36rc (bug80): в настройках не все столбцы — старт по ширинам по "
          "умолчанию (пропорционально)",
          app.tree.column("title")["width"] == round(340 * (875 - 36) / 804),
          str(app.tree.column("title")["width"]))
    app.cfg["column_widths"] = {}
    app.rows = _saved_rows36                      # настоящий список — назад
    app._apply_filter()
    app._fit_width = None
    app._fit_columns()

    # --- 2.36rc (bug80): тяга границы столбцов — меняются только два
    # соседних столбца, правая граница последнего на месте --------------
    class _Ev36:
        def __init__(self, x: int, y: int) -> None:
            self.x, self.y, self.state = x, y, 0

    _iid36 = app.tree.get_children("")[0]

    def _edge36(col: str) -> int:
        x, _y, w, _h = app.tree.bbox(_iid36, col)
        return x + w

    total36 = sum(app.tree.column(c)["width"] for c in ALL_COLS)
    before36 = {c: app.tree.column(c)["width"] for c in ALL_COLS}
    x36 = _edge36("title")
    ev36 = _Ev36(x36, 10)                         # граница «Чат|Тип»
    _drag36 = None
    _ret36 = app._on_tree_click(ev36)
    _drag36 = app._col_drag
    check("2.36rc (bug80): нажатие на границу «Чат|Тип» — тяга начата, "
          "классовая тяга ttk не запускается («break»)",
          _ret36 == "break" and _drag36 is not None and _drag36["index"] == 2,
          f"{_ret36} / "
          f"{app.tree.identify_region(x36, 10)} {app.tree.identify_column(x36)}")
    def _widths36() -> dict:
        return {c: app.tree.column(c)["width"] for c in ALL_COLS}

    ev36.x = x36 + 10
    app._col_drag_motion(ev36)
    got36 = _widths36()
    check("2.36rc (bug80): граница «Чат|Тип» на +10 px — «Чат» шире на 10, "
          "«Тип» уже на 10, остальные и сумма ширин не меняются",
          before36["type"] >= 34
          and got36 == {**before36, "title": before36["title"] + 10,
                        "type": before36["type"] - 10}, str(got36))
    ev36.x = x36 - 10
    app._col_drag_motion(ev36)
    check("2.36rc (bug80): та же тяга на −10 px от старта — снова только "
          "«Чат» и «Тип»",
          _widths36() == {**before36, "title": before36["title"] - 10,
                          "type": before36["type"] + 10}, str(_widths36()))
    ev36.x = x36 + 5000
    app._col_drag_motion(ev36)
    got36 = _widths36()
    # 2.38rc (bug81): за несжимаемым «Типом» сжимаются следующие столбцы
    right36 = ALL_COLS[ALL_COLS.index("type"):]
    mins36 = {c: app.tree.column(c)["minwidth"] for c in ALL_COLS}
    slack36 = sum(before36[c] - mins36[c] for c in right36)
    check("2.36rc (bug80): тяга далеко вправо — столбцы справа от границы не "
          "уже минимума, всё освобождённое «Чату»; сумма ширин прежняя "
          "(2.38rc, bug81: за несжимаемыми — следующие)",
          got36 == {**before36, "title": before36["title"] + slack36,
                    **{c: mins36[c] for c in right36}}
          and sum(got36.values()) == total36, str(got36))
    ev36.x = x36 - 5000
    app._col_drag_motion(ev36)
    got36 = _widths36()
    left36 = ALL_COLS[:ALL_COLS.index("type")]
    slackL36 = sum(before36[c] - mins36[c] for c in left36)
    check("2.36rc (bug80): тяга далеко влево — столбцы слева от границы не "
          "уже минимума, всё освобождённое «Типу»; правая граница последнего "
          "столбца на месте (сумма ширин прежняя)",
          got36 == {**before36, **{c: mins36[c] for c in left36},
                    "type": before36["type"] + slackL36}
          and sum(got36.values()) == total36
          and got36["created"] == before36["created"], str(got36))
    _cfg36 = config.config_path()                 # файл песочницы — назад
    _bytes36 = _cfg36.read_bytes() if _cfg36.is_file() else None
    _cols36 = app.cfg.get("column_widths")
    app.persist_config = True     # у самотест-окна False — на время проверки
    try:
        _ret36 = app._col_drag_end(ev36)
        check("2.36rc (bug80): отпускание границы — ширины столбцов в "
              "настройках (column_widths: «Чат» 24-минимум переносён)",
              _ret36 == "break" and app._col_drag is None
              and config.load()["column_widths"] == got36,
              str(config.load().get("column_widths")))
    finally:
        app.persist_config = False
        if _bytes36 is None:
            _cfg36.unlink(missing_ok=True)
        else:
            _cfg36.write_bytes(_bytes36)
        app.cfg["column_widths"] = _cols36 if _cols36 is not None else {}
    # правый край последнего столбца — полоса «separator» у края таблицы
    x36 = next(x for x in range(total36, total36 - 8, -1)
               if app.tree.identify_region(x, 10) == "separator")
    ev36 = _Ev36(x36, 10)
    _ret36 = app._on_tree_click(ev36)
    ev36.x = x36 - 100
    app._col_drag_motion(ev36)
    app._col_drag_end(ev36)
    check("2.36rc (bug80): правая граница последнего столбца — край окна: "
          "не тянется, ширины те же",
          _ret36 == "break"
          and {c: app.tree.column(c)["width"] for c in ALL_COLS} == got36,
          f"{_ret36} / {app.tree.identify_region(x36, 10)} "
          f"{app.tree.identify_column(x36)}")
    ev36 = _Ev36(_edge36("title") - 30, 10)       # заголовок, не граница
    check("2.36rc (bug80): щелчок по заголовку (не по границе) — не тяга; "
          "классовые привязки ttk работают как прежде (None)",
          app._on_tree_click(ev36) is None and app._col_drag is None)
    check("2.36rc (bug80): щелчок по строке списка — не тяга (None)",
          app._on_tree_click(_Ev36(_edge36("title") - 30, 40)) is None
          and app._col_drag is None)
    # настоящая цепочка привязок (event_generate: виджет → класс ttk):
    # классовая тяга не запускается, ширины меняет своя
    for c in ALL_COLS:
        app.tree.column(c, width=before36[c])
    x36 = _edge36("title")
    app.tree.event_generate("<ButtonPress-1>", x=x36, y=10)
    app.tree.event_generate("<B1-Motion>", x=x36 + 10, y=10)
    app.tree.event_generate("<ButtonRelease-1>", x=x36 + 10, y=10)
    app.root.update_idletasks()
    check("2.36rc (bug80): настоящая цепочка привязок (события мыши по "
          "границе) — «Чат» +10, «Тип» −10, сумма та же; тяга закончена",
          _widths36() == {**before36, "title": before36["title"] + 10,
                          "type": before36["type"] - 10}
          and app._col_drag is None, str(_widths36()))

    # --- 2.38rc (bug81): тяга через несжимаемые столбцы — настоящей тягой.
    # Раскладка: «Тип», «Число», «Ток» на минимуме, «☑» на своём минимуме
    tight81 = {"check": 36, "project": 200, "title": 300, "type": 24,
               "requests": 24, "tokens": 24, "updated": 200, "created": 200}
    check("2.38rc (bug81): раскладка проверки — восемь столбцов таблицы",
          set(tight81) == set(ALL_COLS)
          and {c: app.tree.column(c)["minwidth"] for c in ALL_COLS}
          == {"check": 36, **{c: 24 for c in ALL_COLS if c != "check"}},
          str({c: app.tree.column(c)["minwidth"] for c in ALL_COLS}))
    _skip81 = getattr(app, "_resize_skip_fit", False)
    app._resize_skip_fit = True          # на время ручной раскладки
    for c in ALL_COLS:
        app.tree.column(c, width=tight81[c])
    app.root.update_idletasks()
    x81 = _edge36("title")               # граница «Чат|Тип»
    ev81 = _Ev36(x81, 10)
    _ret81 = app._on_tree_click(ev81)
    check("2.38rc (bug81): нажатие на границу «Чат|Тип» при несжимаемых "
          "«Типе», «Числе», «Токе» — тяга начата («break»)",
          _ret81 == "break" and app._col_drag is not None
          and app._col_drag["index"] == ALL_COLS.index("title"),
          f"{_ret81} / {app.tree.identify_region(x81, 10)}")
    ev81.x = x81 + 30
    app._col_drag_motion(ev81)
    got81 = _widths36()
    check("2.38rc (bug81): тяга вправо на +30 px через три несжимаемых "
          "столбца — «Чат» +30, сжимается следующий за ними «Обновлён» "
          "(−30); «Тип», «Число», «Ток» на минимуме, прочие и сумма те же",
          got81 == {**tight81, "title": 330, "updated": 170}
          and sum(got81.values()) == sum(tight81.values()), str(got81))
    ev81.x = x81 + 230
    app._col_drag_motion(ev81)
    got81 = _widths36()
    check("2.38rc (bug81): та же тяга на +230 px — «Обновлён» до минимума "
          "(24), остаток (54) снимает «Создан»; «Чат» 530",
          got81 == {**tight81, "title": 530, "updated": 24, "created": 146},
          str(got81))
    ev81.x = x81 + 5000
    app._col_drag_motion(ev81)
    got81 = _widths36()
    check("2.38rc (bug81): тяга далеко вправо — сжимать справа некому: все "
          "четыре столбца справа на минимуме, граница встаёт («Чат» 652); "
          "сумма ширин прежняя — правый край последнего на месте",
          got81 == {**tight81, "title": 652, "updated": 24, "created": 24}
          and sum(got81.values()) == sum(tight81.values()), str(got81))
    _ret81 = app._col_drag_end(ev81)
    check("2.38rc (bug81): отпускание — тяга закончена («break»)",
          _ret81 == "break" and app._col_drag is None)
    # влево: «Чат» на минимуме, за ним «Проект» (может 176) и «☑» (минимум)
    left81 = {**tight81, "title": 24, "type": 200, "updated": 24}
    for c in ALL_COLS:
        app.tree.column(c, width=left81[c])
    app.root.update_idletasks()
    x81 = _edge36("title")
    ev81 = _Ev36(x81, 10)
    app._on_tree_click(ev81)
    ev81.x = x81 - 30
    app._col_drag_motion(ev81)
    got81 = _widths36()
    check("2.38rc (bug81): тяга влево на −30 px, «Чат» на минимуме — "
          "сжимается следующий слева «Проект» (−30), всё получает «Тип» (+30)",
          got81 == {**left81, "project": 170, "type": 230}
          and sum(got81.values()) == sum(left81.values()), str(got81))
    ev81.x = x81 - 300
    app._col_drag_motion(ev81)
    got81 = _widths36()
    check("2.38rc (bug81): та же тяга на −300 px — «Проект» до минимума "
          "(24, отдал 176), «☑» уже на своём минимуме 36: сжимать некому, "
          "граница встаёт («Тип» 376)",
          got81 == {**left81, "project": 24, "type": 376}
          and got81["check"] == 36
          and sum(got81.values()) == sum(left81.values()), str(got81))
    ev81.x = x81 - 5000
    app._col_drag_motion(ev81)
    check("2.38rc (bug81): тяга далеко влево — шире не становится: те же "
          "ширины",
          _widths36() == got81, str(_widths36()))
    app._col_drag_end(ev81)
    # настоящая цепочка привязок: события мыши по границе «Чат|Тип»
    for c in ALL_COLS:
        app.tree.column(c, width=tight81[c])
    app.root.update_idletasks()
    x81 = _edge36("title")
    app.tree.event_generate("<ButtonPress-1>", x=x81, y=10)
    app.tree.event_generate("<B1-Motion>", x=x81 + 10, y=10)
    app.tree.event_generate("<ButtonRelease-1>", x=x81 + 10, y=10)
    app.root.update_idletasks()
    check("2.38rc (bug81): настоящая цепочка привязок (события мыши) — тяга "
          "вправо через несжимаемые: «Чат» +10, «Обновлён» −10; тяга "
          "закончена",
          _widths36() == {**tight81, "title": 310, "updated": 190}
          and app._col_drag is None, str(_widths36()))
    app._resize_skip_fit = _skip81
    # настоящий список под фактическую ширину таблицы — как прежде
    app._fit_width = None
    app._fit_columns()

    # --- 2.29b (проверка 7.5): три ширины окна — флажок HTML возле JSON,
    # столбцы занимают всю ширину, поле пути тянется. Второе окно —
    # за пределами экрана (overrideredirect, +30000): настоящая
    # геометрия без показа на экране (главное окно selftest withdrawn).
    # Второе окно перечитывает язык ГЛОБАЛЬНОГО i18n — заводские файлы
    # всех трёх слотов на месте, после блока язык главного окна вернут
    _prev_lang = i18n.current_lang()
    for _slot in i18n.LANG_SLOTS:
        i18n.write_factory(_slot, TMP / f"lang.{_slot}")
    _layout = {}
    _lt = tk.Toplevel(app.root)
    _lt.overrideredirect(True)
    _app = None
    try:
        for _w in (800, 1100, 1400):
            _lt.geometry(f"{_w}x600+30000+30000")
            if _app is None:
                _app = App(_lt, persist_config=False)
            _lt.update_idletasks()
            _lt.update()
            _app._fit_columns(None)
            _lt.update_idletasks()
            _layout[_w] = (
                _app.fmt_checks["html"].winfo_x()
                - (_app.fmt_checks["json"].winfo_x()
                   + _app.fmt_checks["json"].winfo_width()),
                sum(_app.tree.column(c)["width"] for c in ALL_COLS),
                _app.tree.winfo_width(),
                _app.output_entry.winfo_width())
    finally:
        _lt.destroy()
        i18n.set_lang(_prev_lang)
    check("2.29b (7.5): флажок HTML возле JSON на трёх ширинах "
          "(зазор не растёт)",
          all(_layout[b][0] - _layout[a][0] <= 2
              for a, b in ((800, 1100), (800, 1400))),
          str({w: _layout[w][0] for w in _layout}))
    check("2.29b (7.5): пустого места справа не больше 10 px на трёх "
          "ширинах",
          all(0 <= _layout[w][2] - _layout[w][1] <= 10 for w in _layout),
          str({w: (_layout[w][1], _layout[w][2]) for w in _layout}))
    check("2.29b (7.5): поле пути растягивается с окном",
          _layout[1400][3] > _layout[800][3] + 100,
          f"800 -> {_layout[800][3]}, 1400 -> {_layout[1400][3]}")
    # (4) столбец дат уже своих цифр (минимум 24 при ручном сужении)
    app.tree.column("updated", width=24, minwidth=24)
    app.tree.column("title", width=30, minwidth=24)
    needed_upd = getattr(app, "_needed", {}).get("updated", 0)
    check("S1-3 (4): «Обновлён» сужен до 24 — уже своих цифр",
          app.tree.column("updated")["width"] == 24 and needed_upd > 40,
          f"ширина={app.tree.column('updated')['width']}, "
          f"нужная={needed_upd}")
    check("S1-3 (4): «Чат» сужается до 30 (прежде минимум был 96)",
          app.tree.column("title")["width"] == 30,
          str(app.tree.column("title")["width"]))
    # вернуть естественную раскладку для дальнейших сценариев
    app._fit_width = None
    app._fit_columns()
    check("порядок колонок: ☑, Проект, Чат, Тип, Число, Ток, Обновлён, Создан (р43)",
          list(app.tree["columns"])
          == ["check", "project", "title", "type", "requests", "tokens",
              "updated", "created"],
          str(list(app.tree["columns"])))
    # --- WT17 (2.25b): массивы ширин «заморозки», чекбокс без прохода ---
    print("Список диалогов (WT17: ширины заморозки)")
    # красная до правки: переключение чекбокса скрытых вызывало
    # _measure_columns — проход по строкам (tree.item на каждую строку)
    app.rows = real_rows
    app.show_hidden_var.set(False)
    app._apply_filter()
    tree_item = app.tree.item
    item_calls = [0]

    def _counting_item(*a, **kw):
        item_calls[0] += 1
        return tree_item(*a, **kw)

    app.tree.item = _counting_item  # type: ignore[assignment]
    app.show_hidden_var.set(True)
    app._on_hidden_toggle()
    app.show_hidden_var.set(False)
    app._on_hidden_toggle()
    check("WT17: переключение чекбокса скрытых — без прохода по строкам",
          item_calls[0] == 0, f"tree.item вызван {item_calls[0]} раз")
    check("WT17: без поиска активен массив не скрытых (array[0])",
          app._needed == getattr(app, "_needed_vis", None),
          f"{len(app._needed or {})} / "
          f"{len(getattr(app, '_needed_vis', {}) or {})}")
    # оба массива пересчитываются при каждом обновлении списка: новый
    # объект rows с длинным скрытым чатом — array[1] пересчитан шире
    fake = {"id": "wt17fake", "title": "WT17 " + "очень длинное название " * 8,
            "project": "", "type": "", "requests": 0, "tokens": None,
            "hidden": True, "updated_local": "", "created_local": "",
            "updated_at": "2000-01-01T00:00:00",
            "created_at": "2000-01-01T00:00:00"}
    old_all = app._needed_all["title"]
    app.rows = list(real_rows) + [fake]
    app._apply_filter()
    check("WT17: новый список — оба массива пересчитаны (скрытый в array[1])",
          app._needed_all["title"] > old_all
          and app._needed_all["title"] > app._needed_vis["title"]
          and app._needed == app._needed_vis,
          f"было={old_all}, all={app._needed_all['title']}, "
          f"vis={app._needed_vis['title']}")
    # чекбокс включён — активен массив всех (array[1])
    app.show_hidden_var.set(True)
    app._on_hidden_toggle()
    check("WT17: чекбокс включён — активен массив всех (array[1])",
          app._needed == app._needed_all,
          f"all={app._needed_all['title']}, vis={app._needed_vis['title']}")
    app.show_hidden_var.set(False)
    app._on_hidden_toggle()
    # поиск: проход остаётся (решение владельца 1) — замер по показанным
    item_calls[0] = 0
    app.tree.item = _counting_item  # type: ignore[assignment]
    app.search_var.set(real_rows[0]["title"][:6])
    check("WT17: при поиске замер по показанным строкам остаётся",
          item_calls[0] > 0, f"tree.item вызван {item_calls[0]} раз")
    app.tree.item = tree_item
    app.search_var.set("")
    app.rows = real_rows
    app._apply_filter()
    wait_idle(app, 60)

    # --- серия экспорта 2×2 ---
    print("Серия экспорта (AutoClaw)")
    TMP_OUT.mkdir(parents=True, exist_ok=True)
    for old in TMP_OUT.iterdir():
        # в _tmp могут остаться субпапки (экспорт SQL-базы раунда 8)
        shutil.rmtree(old) if old.is_dir() else old.unlink()
    app.checked = {vis_rows[0]["id"], vis_rows[1]["id"]}
    app.fmt_vars["md"].set(True)
    app.fmt_vars["txt"].set(True)
    app.fmt_vars["json"].set(False)
    app.output_var.set(str(TMP_OUT))
    app.export_selected()
    check("серия запущена", app._batch is not None)
    ok = wait_idle(app, 180)
    check("серия завершилась", ok and app._batch is None)
    check("файлов 2×2 (md+txt) в «AutoClaw Chats» (субпапка workspace, р25)",
          len(list((TMP_OUT / "AutoClaw Chats").rglob("AC-*.md"))) == 2
          and len(list((TMP_OUT / "AutoClaw Chats").rglob("AC-*.txt"))) == 2)
    check("итоговый статус «Готово: …»", app.status_lbl.cget("text").startswith("Готово:"))
    check("кнопки снова активны", app.btn_export_selected.instate(["!disabled"]))
    # 2.30b (WT28), (д): серия кончилась раньше таймера — кнопки не касается:
    # надпись обычная, таймер снят; сработавший после окончания таймер
    # (вызов напрямую — настоящие ожидания в самотесте не нужны) кнопку
    # не трогает
    check("WT28 (д): серия кончилась до таймера — кнопка не менялась, "
          "таймер снят, остановки не было",
          app.btn_export_selected.cget("text") == tr("btn_export_selected")
          and app._stop_after is None and app._stop_armed is False
          and app._stop_pressed is False)
    app._arm_stop_button()
    check("WT28 (д): сработавший после окончания таймер кнопку не трогает",
          app.btn_export_selected.cget("text") == tr("btn_export_selected")
          and app._stop_armed is False and app._batch is None
          and app._stop_after is None)
    check("JSON BOM остался серым после задач (Я3)",
          app.matrix_checks[("bom", "json")].instate(["disabled"]))
    # 2.30b (WT26): серых клеток стало шесть — после задач (занятость
    # интерфейса снимается общим списком) все остаются серыми, прочие
    # флажки — активны
    check("2.31b (WT24): после задач серые клетки серые, а все прочие "
          "флажки матрицы снова активны",
          all(app.matrix_checks[cell].instate(["disabled"])
              for cell in GREY_CELLS_26)
          and all(app.matrix_checks[(key, fmt)].instate(["!disabled"])
                  for key, _i18n in app_module.MATRIX_ROWS
                  for fmt in ("md", "txt", "json", "html")
                  if (key, fmt) not in GREY_CELLS_26),
          str([(k, f, app.matrix_checks[(k, f)].state())
               for k, f in GREY_CELLS_26]))
    # 2.26b (bug23): серия выше шла из окна на русском — подписи шапки в
    # файле обязаны быть русскими (до правки: «Сообщений: N requests,
    # M answers» — окно передавало номер «1», движок печатал английские
    # слова)
    _md23 = sorted((TMP_OUT / "AutoClaw Chats").rglob("AC-*.md"))
    _msgs23 = next((line for line in (_md23[0].read_text(encoding="utf-8-sig")
                                      .split("\n") if _md23 else [])
                    if line.startswith("Сообщений:")), "")
    check("№23: серия из окна на русском — строка «Сообщений» по-русски",
          re.fullmatch(r"Сообщений: \d+ (?:запрос|запроса|запросов), "
                       r"\d+ (?:ответ|ответа|ответов)\s*", _msgs23) is not None,
          repr(_msgs23))

    # --- 2.30b (WT28): кнопка «Прервать экспорт» ---
    # Серия идёт дольше 3 секунд только на подставном адаптере
    # (настоящая выше кончается сразу): «ok» пишет настоящий файл, «fail» —
    # ошибка элемента, «loop» — зацикливание (ступень 2), «sleep» —
    # системный вызов (ступень 3). Таймер кнопки вызывается прямо
    # (_arm_stop_button), без настоящих ожиданий; ожидания ступеней у
    # runner-а на время сценария — малые. Нажатие — invoke() кнопки.
    print("Прервать экспорт (2.30b, WT28)")
    stop_dir = TMP / "selftest_stop230b"
    shutil.rmtree(stop_dir, ignore_errors=True)
    stop_dir.mkdir(parents=True)
    real_runner = app.runner
    real_export = app.export_selected
    real_dialog = app._dialog
    error_windows_before = len(ERROR_WINDOWS)
    clicked: list[str] = []           # «функция экспорта» кнопки после возврата
    persisted: list[int] = []         # сохранение настроек в финале серии
    warned: list = []                 # диалоги предупреждений
    app.export_selected = lambda: clicked.append("export")
    app._persist = lambda *args: persisted.append(1)
    app._dialog = lambda kind, text, yes_no=False: warned.append(
        (kind, text)) or True
    try:
        loop_adapter = _PlanAdapter230B(stop_dir, ["ok", "fail", "loop", "ok"])
        app.runner = jr.JobRunner(lambda mode: loop_adapter,
                                  stop_grace=0.3, force_grace=0.3)
        width_before = int(app.btn_export_selected.cget("width"))
        real_export()                 # серия: 2 чата × md+txt = 4 элемента
        check("WT28: серия запущена — кнопка экспорта активна, остальные "
              "кнопки серые",
              app._batch is not None
              and app.btn_export_selected.instate(["!disabled"])
              and app.btn_refresh.instate(["disabled"])
              and app.btn_select_all.instate(["disabled"]))
        check("WT28: до 3 секунд надпись обычная, кнопка ещё не в роли "
              "остановки",
              app.btn_export_selected.cget("text") == tr("btn_export_selected")
              and app._stop_armed is False)
        check("WT28: таймер превращения заведён — 3000 мс (слова владельца: "
              "«с задержкой в 3 секунды»)",
              app._stop_after is not None and jobs_module.STOP_BUTTON_MS == 3000)
        app._arm_stop_button()        # таймер сработал прямо — экспорт идёт
        check("WT28: после таймера при идущем экспорте — «Прервать экспорт», "
              "кнопка активна",
              app.btn_export_selected.cget("text") == tr("btn_stop_export")
              and app._stop_armed is True
              and app.btn_export_selected.instate(["!disabled"]),
              app.btn_export_selected.cget("text"))
        check("WT28: раскладка не изменилась — ширина кнопки та же",
              int(app.btn_export_selected.cget("width")) == width_before)
        check("WT28: до нажатия остановки не просили",
              app._stop_pressed is False and app.runner._stop_requested is False)
        assert loop_adapter.reached.wait(5)   # два элемента сделаны, третий зациклен
        app.btn_export_selected.invoke()   # нажатие «Прервать экспорт»
        check("WT28: нажатие — кнопке сразу возвращены надпись и роль, до "
              "конца задания она серая",
              app.btn_export_selected.cget("text") == tr("btn_export_selected")
              and app._stop_armed is False
              and app.btn_export_selected.instate(["disabled"]))
        check("WT28: нажатие — остановка командована runner-у, таймер снят",
              app._stop_pressed is True and app.runner._stop_requested is True
              and app._stop_after is None)
        ok = wait_idle(app, 60)
        check("WT28: серия остановлена и закрыта (зацикленный элемент "
              "оборван)", ok and app._batch is None and not app.runner.busy())
        check("WT28: статус «Экспорт прерван: готово N файл(ов) из M, "
              "ошибок: K»",
              app.status_lbl.cget("text")
              == tr("status_batch_stopped", ok=1, total=4, err=1),
              app.status_lbl.cget("text"))
        check("WT28: цвет статуса — как у «Готово» (с ошибками — красный)",
              str(app.status_lbl.cget("foreground")).lower() == "#b00020",
              app.status_lbl.cget("foreground"))
        check("WT28: ошибки, накопленные до остановки, — окном ошибок "
              "как обычно",
              len(ERROR_WINDOWS) == error_windows_before + 1
              and "сбой элемента 2" in ERROR_WINDOWS[-1][1],
              str(ERROR_WINDOWS[error_windows_before:]))
        check("WT28: настройки сохранены, как при обычном окончании",
              len(persisted) == 1, str(persisted))
        check("WT28: после остановки кнопка активна",
              app.btn_export_selected.instate(["!disabled"]))
        app.btn_export_selected.invoke()   # функция кнопки — снова экспорт
        check("WT28: функция кнопки возвращена (нажатие — экспорт, не "
              "остановка)", clicked == ["export"], str(clicked))
        check("WT28: файлы, готовые до остановки, — на диске; зацикленный "
              "не записан, четвёртый не начат",
              sorted(path.name for path in stop_dir.iterdir()) == ["stop1.md"]
              and loop_adapter.count == 3,
              f"{sorted(path.name for path in stop_dir.iterdir())} / "
              f"{loop_adapter.count}")
        check("WT28: ступень 3 не понадобилась — предупреждения нет",
              warned == [], str(warned))
        check("WT28: после остановки runner свободен, кнопка остановки "
              "не вооружена",
              app._stop_armed is False and app._stop_pressed is False
              and app._stop_after is None)

        # --- ступень 3 «не вышло»: поток застрял в системном вызове ---
        stop_dir2 = TMP / "selftest_stop230b_sleep"
        shutil.rmtree(stop_dir2, ignore_errors=True)
        stop_dir2.mkdir(parents=True)
        sleep_adapter = _PlanAdapter230B(stop_dir2, ["ok", "ok", "sleep", "ok"])
        app.runner = jr.JobRunner(lambda mode: sleep_adapter,
                                  stop_grace=0.3, force_grace=0.3)
        real_export()
        app._arm_stop_button()        # таймер сработал прямо
        assert sleep_adapter.reached.wait(5)   # третий элемент — в системном вызове
        app.btn_export_selected.invoke()
        ok = wait_idle(app, 60)
        check("WT28 (ступень 3): поток в системном вызове — серия закрыта, "
              "статус «Экспорт прерван: готово 2 файл(ов) из 4, ошибок: 0»",
              ok and app._batch is None and not app.runner.busy()
              and app.status_lbl.cget("text")
              == tr("status_batch_stopped", ok=2, total=4, err=0),
              app.status_lbl.cget("text"))
        check("WT28 (ступень 3): предупреждение — диалог с утверждённым "
              "текстом (перезапустите программу)",
              warned == [("warn", tr("status_stop_failed"))], str(warned))
        check("WT28 (ступень 3): кнопка снова активна, надпись обычная",
              app.btn_export_selected.instate(["!disabled"])
              and app.btn_export_selected.cget("text")
              == tr("btn_export_selected"))
    finally:
        app.runner = real_runner
        app._dialog = real_dialog
        del app.export_selected       # снова метод класса
        del app._persist
        # окно ошибок сценария — служебное: ниже проверка раунда 13 ждёт
        # в списке только своё окно
        del ERROR_WINDOWS[error_windows_before:]
    # настоящее задание списка: кнопка серая, надписи остановки нет
    app.refresh_list()
    check("WT28: задание списка — кнопка серая, надпись обычная, таймера "
          "нет (как прежде)",
          app.btn_export_selected.instate(["disabled"])
          and app.btn_export_selected.cget("text") == tr("btn_export_selected")
          and app._stop_after is None and app._stop_armed is False)
    ok = wait_idle(app, 120)
    check("WT28: список загрузился, кнопка снова активна, обычной надписи",
          ok and len(app.rows) > 0
          and app.btn_export_selected.instate(["!disabled"])
          and app.btn_export_selected.cget("text") == tr("btn_export_selected"))

    # --- ошибка в серии не прерывает остальные ---
    fake = {"id": "zzz-fake", "title": "нет такого", "created_at": "2026-01-01T00:00:00Z",
            "updated_at": "2026-01-01T00:00:00Z", "created_local": "01.01.2026 00:00",
            "updated_local": "01.01.2026 00:00", "requests": 0}
    app.rows = real_rows + [fake]
    app.rows_by_id[fake["id"]] = fake
    app._apply_filter()
    app.checked = {fake["id"]}
    app.export_selected()
    check("серия с ошибкой запущена", app._batch is not None)
    ok = wait_idle(app, 120)
    check("серия с ошибкой завершилась", ok and app._batch is None)
    check("итог: 0 файлов, 2 ошибки (фейк × 2 формата)",
          "0 файл(ов), ошибок: 2" in app.status_lbl.cget("text"))
    check("окно ошибок открылось с текстом (копируемый диалог, раунд 13)",
          len(ERROR_WINDOWS) == 1 and "нет такого" in ERROR_WINDOWS[0][1],
          str(ERROR_WINDOWS[:1]))

    # --- р46: поле «Путь к SQL базе» хранит путь МАСТЕРА ---
    print("Путь к SQL базе (р46)")
    orig_db = app.db_var.get()
    db_src = TMP / "fake_db.sqlite"
    db_src.write_bytes(b"SQLite format 3 fake")
    Path(str(db_src) + "-wal").write_bytes(b"wal-part")
    app.db_var.set(str(db_src))
    check("источник базы из поля (мастер, р46)",
          app._db_source_path() == db_src)
    app.db_var.set(orig_db)  # вернуть поле как было — дальнейшие секции не меняются

    # --- чекбокс «Экспорт в один файл» (ER-2 + раунд 20) ---
    print("Экспорт в один файл (выбранные чаты)")
    app.fmt_vars["md"].set(True)
    app.fmt_vars["txt"].set(False)
    app.checked = set()
    app.export_selected()
    check("без отмеченных чатов экспорт не запускается, новый текст (р20)",
          app._batch is None
          and app.status_lbl.cget("text") == tr("status_select_row"),
          app.status_lbl.cget("text"))
    app.checked = {vis_rows[0]["id"], vis_rows[1]["id"]}
    app.single_var.set(True)
    app.export_selected()
    check("single запущен по чекбоксу", app._batch is not None)
    ok = wait_idle(app, 300)
    check("single завершился", ok and app._batch is None)
    all_files = list((TMP_OUT / "AutoClaw Chats").glob("AC-ALL-*.md"))
    check("файл AC-ALL-*.md создан (один)", len(all_files) == 1)
    check("итог single «Готово: 1 файл(ов), ошибок: 0»",
          "Готово: 1 файл(ов), ошибок: 0" in app.status_lbl.cget("text"),
          app.status_lbl.cget("text"))
    if all_files:
        pack_text = all_files[0].read_text(encoding="utf-8-sig")
        # подсчёт якорем строки-метки: контент реальных чатов содержит те же
        # фразы (это же наши чаты) — наивный count ненадёжен
        check("single: внутри только 2 выбранных диалога (р20/25)",
              len(re.findall(r"^Новый диалог (?:[^\\\r\n]+\\)?AC-.*\.md$",
                             pack_text, re.M)) == 2,
              f"меток: {len(re.findall(r'^Новый диалог (?:[^\\\\\\r\\n]+\\\\)?AC-.*\\.md$', pack_text, re.M))}")
        check("single: заголовок «Выбранные диалоги AutoClaw (2)» (р20)",
              "# Выбранные диалоги AutoClaw (2)" in pack_text)
        check("single: двойной разделитель ---", "---\n---" in pack_text)
        check("single: оба выбранных названия присутствуют",
              (vis_rows[0]["title"] or "") in pack_text
              and (vis_rows[1]["title"] or "") in pack_text)
    app.single_var.set(False)  # дальше — обычная серия (zcode-блок)

    # --- р46: «SQL база 2»/«Экспорт SQL базы» удалены ---
    check("р46: кнопки «SQL база 2»/«Экспорт SQL базы» отсутствуют",
          not hasattr(app, "btn_db2") and not hasattr(app, "db2_entry")
          and not hasattr(app, "btn_export_db"))
    app.mode_var.set("zcode")
    app._on_mode_change()
    ok = wait_idle(app, 600)   # ensure-поток: импорт реального мастера ZCode
    check("р46: локальная копия ZCode создана при переключении режима",
          ok and config.local_db_path("zcode").is_file()
          and config.local_index_path().is_file(),
          f"db={config.local_db_path('zcode').is_file()}, "
          f"idx={config.local_index_path().is_file()}")
    # «Обновить SQL базу»: переимпорт + перезагрузка списка
    # р47 (исправление 1.42b): кнопка обязана ПЕРЕЗИМПОРТИРОВАТЬ копию
    # с мастера (mtime локальной базы меняется), а не перечитывать старую
    mtime_before = config.local_db_path("zcode").stat().st_mtime
    app.btn_refresh.invoke()
    ok = wait_idle(app, 600)
    mtime_after = config.local_db_path("zcode").stat().st_mtime
    check("р47: «Обновить SQL базу» переимпортирует копию (mtime) и "
          "перезагружает («копия от»)",
          ok and mtime_after != mtime_before
          and "копия от" in app.status_lbl.cget("text"),
          f"mtime {mtime_before}→{mtime_after}, "
          f"статус={app.status_lbl.cget('text')!r}")
    # р47: «Путь к SQL базе» — выбор файла мастера запускает импорт сразу
    master_zc = db_profiles.find_db("zcode", app.db_profiles)
    if master_zc:
        real_askopen = app_module.filedialog.askopenfilename
        app_module.filedialog.askopenfilename = (
            lambda *a, **k: str(master_zc))
        m0 = config.local_db_path("zcode").stat().st_mtime
        app.btn_sql_db.invoke()
        ok = wait_idle(app, 600)
        m1 = config.local_db_path("zcode").stat().st_mtime
        app_module.filedialog.askopenfilename = real_askopen
        check("р47: «Путь к SQL базе» — выбор = импорт сразу",
              ok and m1 != m0,
              f"mtime {m0}→{m1}, ok={ok}")
    app.mode_var.set("autoclaw")   # вернуться, как возвращал старый блок
    app._on_mode_change()
    wait_idle(app, 120)

    # --- 2.21b (шаг 8): окно не молчит при занятости ---
    # Правило (вариант «а» владельца): «Обновить»/«Обновить SQL базу»,
    # запрошенные при занятом исполнителе, не исчезают молча — запрос
    # запоминается (один слот, повторные нажатия не дублируют), в статусе
    # надпись ожидания обычным цветом; когда программа освободилась —
    # выполняется один раз (к режиму, который текущий в тот момент).
    # Переключение режима во время работы отменяет её как прежде, но
    # список нового режима загружается сам.
    print("2.21b (шаг 8): запрос списка/базы при занятости")
    busy_text = i18n.tr("status_busy_wait")
    # (1) «Обновить» (список) во время импорта: надпись ожидания, после
    # освобождения список загружен
    app.btn_refresh.invoke()  # «Обновить SQL базу» — импорт, занятость
    # 2.30b (WT28): импорт базы идёт как прежде — кнопка экспорта серая,
    # надписи остановки нет, таймер кнопки не заведён
    check("WT28: задание импорта базы — кнопка серая, надпись обычная, "
          "таймера нет (как прежде)",
          app.runner.busy() and app.btn_export_selected.instate(["disabled"])
          and app.btn_export_selected.cget("text") == tr("btn_export_selected")
          and app._stop_after is None and app._stop_armed is False,
          f"{app.btn_export_selected.state()} | "
          f"{app.btn_export_selected.cget('text')!r}")
    app.refresh_list()        # при занятости — запомниться, не исчезнуть
    check("шаг 8 (1): «Обновить» при занятости — надпись ожидания "
          "обычным цветом",
          app.status_lbl.cget("text") == busy_text
          and str(app.status_lbl.cget("foreground")) == "black",
          f"{app.status_lbl.cget('foreground')} | "
          f"{app.status_lbl.cget('text')!r}")
    ok = wait_idle(app, 600)
    check("шаг 8 (1): после освобождения список загружен",
          ok and "Диалогов:" in app.status_lbl.cget("text")
          and len(app.tree.get_children()) > 0,
          f"ok={ok}, статус={app.status_lbl.cget('text')!r}")
    # (2) переключение режима во время фоновой загрузки: список нового
    # режима загружен сам (стэш очищен — как первое посещение)
    app._mode_state["zcode"] = None
    app.btn_refresh.invoke()  # импорт в autoclaw — занятость
    app.mode_var.set("zcode")
    app._on_mode_change()     # отмена; zcode без стэша — запрос списка
    ok = wait_idle(app, 600)
    check("шаг 8 (2): переключение при занятости — список нового режима "
          "загружен без действий пользователя",
          ok and app._mode == "zcode"
          and len(app.tree.get_children()) > 0
          and "Диалогов:" in app.status_lbl.cget("text"),
          f"ok={ok}, режим={app._mode}, строк={len(app.rows)}, "
          f"статус={app.status_lbl.cget('text')!r}")
    app.mode_var.set("autoclaw")  # вернуть блоку исходный режим
    app._on_mode_change()
    wait_idle(app, 120)

    # --- режим Zcode Chats (реальный движок) ---
    print("Режим Zcode Chats")
    ac_db = app.db_var.get()  # значение поля AutoClaw до переключения
    TMP_ZCODE.mkdir(parents=True, exist_ok=True)
    for old in TMP_ZCODE.rglob("*"):
        if old.is_file():
            old.unlink()
    autoclaw_count = len(app.tree.get_children())  # как есть, вместе с фейком
    wait_idle(app, 60)  # дождаться фоновой ver-задачи перед переключением
    app.mode_var.set("zcode")
    app._on_mode_change()
    ok = wait_idle(app, 120)
    check("zcode: список загрузился", ok and len(app.tree.get_children()) > 0,
          f"ok={ok}, строк={len(app.rows)}, visible={len(app.visible_ids)}, "
          f"статус={app.status_lbl.cget('text')!r}")
    check("zcode: без сабагентских сессий (Я7)",
          all("Search for ZCode" not in (app.rows_by_id[i].get("title") or "")
              for i in app.visible_ids))
    zcode_first = app.visible_ids[0]
    check("zcode: первый чат отмечен", zcode_first in app.checked)
    app.checked = {zcode_first}
    app.fmt_vars["md"].set(True)
    app.fmt_vars["txt"].set(False)
    app.output_var.set(str(TMP_ZCODE))
    app.export_selected()
    ok = wait_idle(app, 180)
    check("zcode: экспорт завершился", ok and app._batch is None)
    zc_files = list(TMP_ZCODE.rglob("ZC-*.md"))
    check("zcode: файл ZC-*.md создан в субпапке «ZCode Chats»",
          len(zc_files) == 1
          and (TMP_ZCODE / "ZCode Chats") in (zc_files[0].parents if zc_files else []),
          str(zc_files[0].parent if zc_files else "-"))
    expected_leaf = (app.rows_by_id[zcode_first].get("project") or "")
    ok_leaf = (zc_files[0].parent.name == expected_leaf if expected_leaf
               else zc_files[0].parent == TMP_ZCODE / "ZCode Chats")
    check("zcode: файл в папке проекта — по ИМЕНИ проекта (р30)",
          len(zc_files) == 1 and ok_leaf,
          f"parent={zc_files[0].parent if zc_files else '-'}, "
          f"ожидался={expected_leaf!r}")
    check("zcode: статус «Готово: …»", app.status_lbl.cget("text").startswith("Готово:"))
    check("zcode: all_files не передаётся (раунд 19)",
          app._options_for("md")["all_files"] is False)
    app.db_var.set("C:\\zcode_test\\db.sqlite")
    app._persist()

    # --- WT4 этап 2 (2.24b): флажок «HTML» — ставится и снимается,
    # сохраняется в настройках и читается назад. 2.30b (WT26): у html своя
    # колонка опций — экспорт html получает флажки столбца HTML (прежде
    # читал столбец MD), группа html пишется в настройки отдельно от md.
    # У самотест-окна persist_config=False — на время блока включаем
    # запись настроек, как у настоящего окна, затем возвращаем
    print("Флажок формата HTML (WT4, 2.24b)")
    check("html: флажок есть в ряду форматов окна, надпись «HTML»",
          "html" in app.fmt_checks
          and app.fmt_checks["html"].cget("text") == "HTML", "")
    app.persist_config = True
    app.fmt_vars["html"].set(True)
    app.opt_vars["md"]["tools"].set(True)
    app.opt_vars["html"]["tools"].set(False)
    app._persist()
    saved = config.load()
    check("html: флажок сохраняется в настройках",
          "html" in saved["export_formats"]
          and app.fmt_vars["html"].get() is True,
          str(saved["export_formats"]))
    check("WT26: своя группа html в настройках — пишется отдельно от md "
          "(версия файла 11, copy_files и bom в html выключены)",
          saved["_version"] == 11
          and set(saved["options"]) == {"md", "txt", "json", "html"}
          and saved["options"]["html"]["tools"] is False
          and saved["options"]["md"]["tools"] is True
          and saved["options"]["html"]["bom"] is False
          and saved["options"]["html"]["copy_files"] is False,
          str(saved["options"]))
    check("html: опции — значения столбца HTML, а не MD (2.30b, WT26: "
          "прежде — колонка MD)",
          app._options_for("html")["tools"] is False
          and app._options_for("md")["tools"] is True
          and app._options_for("html")["bom"] is False
          and app._options_for("md")["bom"] is True, "")
    app.opt_vars["html"]["tools"].set(True)
    app.opt_vars["md"]["tools"].set(False)
    check("html: инструменты включены только в столбце HTML — уходят "
          "только в экспорт html (столбец MD не затронут)",
          app._options_for("html")["tools"] is True
          and app._options_for("md")["tools"] is False
          and app._options_for("txt")["tools"] is False
          and app._options_for("json")["tools"] is False, "")
    app.opt_vars["html"]["tools"].set(False)
    app.fmt_vars["html"].set(False)
    app._persist()
    saved = config.load()
    check("html: флажок снимается и в настройках снят",
          "html" not in saved["export_formats"]
          and app.fmt_vars["html"].get() is False,
          str(saved["export_formats"]))
    app.persist_config = False

    # --- 2.30b (WT26): четвёртый столбец матрицы — HTML со своими
    # флажками; ряд «Копировать файлы чата» — первый, серый до WT24;
    # серые клетки «неприменимо» — по графу «формат» строки таблицы
    print("Матрица опций: четвёртый столбец HTML (2.30b, WT26)")
    cols26 = ("md", "txt", "json", "html")
    headers26 = [app.matrix_headers[fmt] for fmt in cols26]
    check("WT26: матрица — четыре столбца с надписями MD, TXT, JSON, HTML "
          "(HTML правее JSON: столбцы сетки 1–4 в ряду 0)",
          list(app.matrix_headers) == list(cols26)
          and [h.cget("text") for h in headers26]
          == ["MD", "TXT", "JSON", "HTML"]
          and [int(h.grid_info()["column"]) for h in headers26] == [1, 2, 3, 4]
          and all(int(h.grid_info()["row"]) == 0 for h in headers26),
          str([h.cget("text") for h in headers26]))
    # на время проверки все ряды под сеткой (в ZCode ряд all_files спрятан
    # grid_remove — у спрятанной клетки нет данных сетки)
    app._set_all_files_visible(True)
    app._set_ctx_visible(True)
    check("WT26: у каждого ряда матрицы флажки во всех четырёх столбцах — "
          "под своим заголовком",
          len(app.matrix_checks) == len(app_module.MATRIX_ROWS) * 4
          and all([int(app.matrix_checks[(key, fmt)].grid_info()["column"])
                   for fmt in cols26] == [1, 2, 3, 4]
                  for key, _i18n in app_module.MATRIX_ROWS)
          and all(app.matrix_checks[(key, fmt)].master is headers26[i].master
                  for key, _i18n in app_module.MATRIX_ROWS
                  for i, fmt in enumerate(cols26)),
          str(sorted(app.matrix_checks)))
    app._set_all_files_visible(app.mode_var.get() == "autoclaw")
    app._set_ctx_visible(app.mode_var.get() == "zcode")
    check("WT26: BOM × JSON и BOM × HTML — серые (неприменимо), значение "
          "выключено; в MD и TXT флажок BOM активен",
          all(app.matrix_checks[("bom", fmt)].instate(["disabled"])
              and app.opt_vars[fmt]["bom"].get() is False
              for fmt in ("json", "html"))
          and all(app.matrix_checks[("bom", fmt)].instate(["!disabled"])
                  for fmt in ("md", "txt")),
          str([(fmt, app.matrix_checks[("bom", fmt)].state())
               for fmt in cols26]))
    check("WT26: ряд «Копировать файлы чата» — первый в матрице, надпись "
          "ряда — утверждённый текст",
          app_module.MATRIX_ROWS[0] == ("copy_files", "row_copy_files")
          and int(app.matrix_labels["copy_files"].grid_info()["row"]) == 1
          and int(app.matrix_labels["tools"].grid_info()["row"]) == 2
          and app.matrix_labels["copy_files"].cget("text")
          == tr("row_copy_files") == "Копировать файлы чата",
          str((app.matrix_labels["copy_files"].cget("text"),
               app.matrix_labels["copy_files"].grid_info())))
    check("2.31b (WT24): «Копировать файлы чата» — свой активный флажок "
          "в каждом столбце (до WT24 клетки были серые), умолчание — выкл",
          all(app.matrix_checks[("copy_files", fmt)].instate(["!disabled"])
              and app.opt_vars[fmt]["copy_files"].get() is False
              for fmt in cols26),
          str([(fmt, app.matrix_checks[("copy_files", fmt)].state(),
                app.opt_vars[fmt]["copy_files"].get()) for fmt in cols26]))
    check("2.31b (WT24): серые клетки матрицы — ровно две (BOM × "
          "JSON/HTML; было шесть — с «Копировать файлы чата»), прочие активны",
          sorted((key, fmt) for (key, fmt), widget in app.matrix_checks.items()
                 if widget.instate(["disabled"])) == sorted(GREY_CELLS_26)
          and all(app.matrix_checks[(key, fmt)].instate(["!disabled"])
                  for key, _i18n in app_module.MATRIX_ROWS for fmt in cols26
                  if (key, fmt) not in GREY_CELLS_26),
          str(sorted((key, fmt) for (key, fmt), widget
                     in app.matrix_checks.items()
                     if widget.instate(["disabled"]))))
    check("WT26: серые клетки не входят в _busy_widgets (занятость "
          "интерфейса их не «оживит»), прочие флажки — входят",
          all(app.matrix_checks[cell] not in app._busy_widgets
              for cell in GREY_CELLS_26)
          and all(app.matrix_checks[(key, fmt)] in app._busy_widgets
                  for key, _i18n in app_module.MATRIX_ROWS for fmt in cols26
                  if (key, fmt) not in GREY_CELLS_26), "")
    limit26 = app.tool_limit_box.grid_info()
    preset26 = app.btn_as_model.grid_info()
    check("WT26: поле лимита — на четыре столбца форматов (column 1, "
          "columnspan 4), кнопка пресета — на всю ширину матрицы "
          "(column 0, columnspan 5 = подпись ряда + 4 формата)",
          int(limit26["column"]) == 1 and int(limit26["columnspan"]) == 4
          and int(preset26["column"]) == 0 and int(preset26["columnspan"]) == 5,
          f"{limit26} / {preset26}")

    def row26_managed(key: str) -> tuple:
        """Ряд матрицы под сеткой? (метка управляется, [4 флажка управляются])."""
        return (bool(app.matrix_labels[key].grid_info()),
                [bool(app.matrix_checks[(key, fmt)].grid_info())
                 for fmt in cols26])

    # окно сейчас в режиме ZCode: ряд all_files спрятан во ВСЕХ столбцах,
    # ряд ctx показан во всех
    check("WT26: ZCode прячет ряд «Показать служебные файлы» во всех "
          "четырёх столбцах (и подпись), ряд «Только актуальный контекст» "
          "показан во всех",
          app.mode_var.get() == "zcode"
          and row26_managed("all_files") == (False, [False] * 4)
          and row26_managed("ctx") == (True, [True] * 4),
          f"all_files={row26_managed('all_files')}, ctx={row26_managed('ctx')}")

    # возврат в AutoClaw — состояние восстановлено
    app.mode_var.set("autoclaw")
    app._on_mode_change()
    ok = wait_idle(app, 60)
    check("autoclaw: состояние восстановлено",
          len(app.tree.get_children()) == autoclaw_count
          and app.status_lbl.cget("text").startswith("Диалогов:"))
    check("autoclaw: значение поля базы возвращено (раздельные пути)",
          app.db_var.get() == ac_db,
          f"db_var={app.db_var.get()!r}, ac_db={ac_db!r}")
    check("WT26: AutoClaw прячет ряд «Только актуальный контекст» во всех "
          "четырёх столбцах (и подпись), ряд «Показать служебные файлы» "
          "показан во всех",
          app.mode_var.get() == "autoclaw"
          and row26_managed("ctx") == (False, [False] * 4)
          and row26_managed("all_files") == (True, [True] * 4),
          f"all_files={row26_managed('all_files')}, ctx={row26_managed('ctx')}")
    app._on_list_ready(real_rows)
    wait_idle(app, 60)

    # --- 2.30b (WT26): старт окна с файлом настроек прежней версии (v9:
    # три группы, без copy_files — как у владельца до обновления) — файл
    # не повреждён (.err нет), столбец HTML получил значения столбца MD
    # (bom выключен), copy_files выключен; после сохранения — v10 с
    # четвёртой группой. Отдельный конфиг-каталог, скрытый root
    print("Старт с файлом настроек v9 (2.30b, WT26)")
    tmp26 = TMP / "selftest_230b_htmlcol"
    shutil.rmtree(tmp26, ignore_errors=True)
    tmp26.mkdir(parents=True, exist_ok=True)
    cfg26 = json.loads(json.dumps(config.DEFAULTS))
    cfg26["_version"] = 9                         # как писала сборка 2.29b
    cfg26["options"].pop("html")
    for sub26 in cfg26["options"].values():
        sub26.pop("copy_files")
    cfg26["options"]["md"].update(tools=True, narration=True)
    cfg26["options"]["txt"].update(bom=False)
    (tmp26 / "ExportChat.cfg").write_text(
        json.dumps(cfg26, ensure_ascii=False), encoding="utf-8-sig")
    db_profiles.write_factory(tmp26 / "db_profiles.cfg")
    for _slot in i18n.LANG_SLOTS:
        i18n.write_factory(_slot, tmp26 / f"lang.{_slot}")
    old_env26 = os.environ.get("EXPORTCHAT_CONFIG_DIR")
    os.environ["EXPORTCHAT_CONFIG_DIR"] = str(tmp26)
    try:
        root26 = tk.Tk()
        root26.withdraw()
        app26 = App(root26, persist_config=False)
        check("WT26: старт с файлом v9 — не повреждён (файл на месте, .err "
              "нет), столбец HTML = столбцу MD, bom и copy_files выключены",
              (tmp26 / "ExportChat.cfg").is_file()
              and not (tmp26 / "ExportChat.cfg.err").exists()
              and app26.opt_vars["html"]["tools"].get() is True
              and app26.opt_vars["html"]["narration"].get() is True
              and app26.opt_vars["html"]["bom"].get() is False
              and app26.opt_vars["md"]["bom"].get() is True
              and app26.opt_vars["txt"]["bom"].get() is False
              and all(app26.opt_vars[fmt]["copy_files"].get() is False
                      for fmt in ("md", "txt", "json", "html"))
              and app26._options_for("html")["tools"] is True
              and app26._options_for("html")["copy_files"] is False,
              str({fmt: {k: v.get() for k, v in row.items()}
                   for fmt, row in app26.opt_vars.items()}))
        app26.persist_config = True
        app26._persist()
        saved26 = config.load()
        check("WT26: после сохранения — файл v11 с четвёртой группой html "
              "(копия md со своим значением), copy_files выключен",
              saved26["_version"] == 11
              and saved26["options"]["html"]
              == {**saved26["options"]["md"], "bom": False}
              and saved26["options"]["html"]["tools"] is True
              and all(saved26["options"][fmt]["copy_files"] is False
                      for fmt in ("md", "txt", "json", "html"))
              and not (tmp26 / "ExportChat.cfg.err").exists(),
              str(saved26["options"]["html"]))
        root26.destroy()
    finally:
        os.environ["EXPORTCHAT_CONFIG_DIR"] = old_env26 or str(TMP)

    # --- р47 (исправление 1.42b): старт при last_mode=zcode — окно
    # открывается в ZCode и грузит список ZCode. Раньше mode_var всегда
    # был "autoclaw": старт грузил AutoClaw, клик по «Zcode Chats»
    # отбрасывался (new_mode == self._mode), список менялся только
    # по кнопке обновления. Отдельный конфиг-каталог, второй скрытый root.
    print("Старт в last_mode=zcode (р47)")
    tmp2 = TMP / "selftest_zstart"
    tmp2.mkdir(parents=True, exist_ok=True)
    cfg2 = dict(config.DEFAULTS)
    cfg2["last_mode"] = "zcode"
    (tmp2 / "ExportChat.cfg").write_text(
        json.dumps(cfg2, ensure_ascii=False), encoding="utf-8-sig")
    db_profiles.write_factory(tmp2 / "db_profiles.cfg")
    # WT19: без lang-файлов старт дал бы заметку об ошибке lang.1 —
    # она попала бы в статус «Диалогов: N» (проверка ниже)
    for _slot in i18n.LANG_SLOTS:
        i18n.write_factory(_slot, tmp2 / f"lang.{_slot}")
    old_env = os.environ.get("EXPORTCHAT_CONFIG_DIR")
    os.environ["EXPORTCHAT_CONFIG_DIR"] = str(tmp2)
    try:
        root2 = tk.Tk()
        root2.withdraw()
        app2 = App(root2, persist_config=False)
        check("р47: last_mode=zcode → радио и режим совпадают при старте",
              app2.mode_var.get() == "zcode" and app2._mode == "zcode",
              f"mode_var={app2.mode_var.get()}, _mode={app2._mode}")
        app2._startup_data_check()   # копии в tmp2 нет → вопрос → импорт
        ok = wait_idle(app2, 600)
        check("р47: старт в zcode грузит список ZCode (не AutoClaw)",
              ok and config.local_db_path("zcode").is_file()
              and len(app2.tree.get_children()) > 0
              and app2.status_lbl.cget("text").startswith("Диалогов:"),
              f"ok={ok}, строк={len(app2.tree.get_children())}, "
              f"статус={app2.status_lbl.cget('text')!r}")
        root2.destroy()
    finally:
        os.environ["EXPORTCHAT_CONFIG_DIR"] = old_env or str(TMP)

    root.destroy()
    print("-" * 60)
    print(f"Итого: PASS={PASS_COUNT}, FAIL={FAIL_COUNT}")
    for line in FAILURES:
        print(f"  провал: {line}")
    return 1 if FAIL_COUNT else 0


if __name__ == "__main__":
    sys.exit(main())

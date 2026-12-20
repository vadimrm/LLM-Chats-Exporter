# -*- coding: utf-8 -*-
"""Z.ai Chats Exporter by Vadim R.M. ver. 2.38 - AutoClaw and ZCode chat export

Copyright © 2026 by Vadim Madgazin

Главное окно приложения (Tkinter/ttk, тема «vista»).

Версия 2 (GUI_SPEC_V2 + AGREEMENTS_ARCHIVE.md):
- брендинг в заголовке; режимы AutoClaw Chats / Zcode Chats (радиокнопки);
- таблица с ☑-колонкой выбора чатов и сортировкой по заголовкам (▲/▼);
- поформатная матрица опций (MD/TXT/JSON/HTML — 2.30b, WT26: у HTML свой
  столбец, прежде его опции читались из столбца MD) + общее поле
  «Максимальная длина, литер»;
- серия экспорта «выбранные чаты × отмеченные форматы» с прогрессом «k из N»;
- чекбокс «Экспорт в один файл»: выбранные чаты пакуются в один файл
  каждого формата (раунд 20, ER-2; прежде кнопка-заглушка);
- кнопка сайта автора; папка вывода внизу, рядом с «Открыть папку вывода».

Раунды 7–11 (v4.2–v4.6): надпись «SQL база:» едина для обоих режимов; кнопки
«Экспорт SQL базы» (копия db+wal+shm, SQLite GUI не читает) и «Donate» —
столбиком над нижним «Обзор…» (в пустом углу панели; вниз под ним места нет —
строка действий), «Обзор…» — в строке «Папка вывода» как в v4.1, вся колонка
на 5px левее (place x=-5); имя движка в статусе не печатается; копии баз —
в субпапки «AutoClaw SQL» / «ZCode SQL» папки вывода.

Все обращения к движкам — in-process через job_runner (раунд 19: один exe,
адаптеры backend/ вместо внешнего процесса engine exe); из фонового потока
Tk не трогается: события идут через очередь и _poll().
"""
from __future__ import annotations

from datetime import datetime
import json
import os
import subprocess
import sys
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import config
import db_profiles
import i18n
import job_runner as jr
from config import EXPORT_FORMATS, FORMATS  # 2.30b (WT26): html и в матрице опций
from gui.common import (BRAND, CHAT_SUBDIRS, COLUMNS, DEFAULT_TOOL_LIMIT,
                        ERROR_FG, MODE_LABELS, MATRIX_ROWS, OK_FG,
                        SORTABLE, WARN_FG, _ui_width)
from gui.browser import BrowserMixin  # фаза G: обзор папок и базы
from gui.copy_menus import CopyMenusMixin  # фаза G: копирование
from gui.import_flow import ImportFlowMixin  # фаза G: импорт мастер-базы
from gui.options_matrix import OptionsMatrixMixin, grey_cell  # фаза G: матрица опций; серые клетки — WT26
from gui.table import (CHECK_OFF, CHECK_ON, TREE_DEFAULT_WIDTHS,
                        TREE_MIN_WIDTH, TREE_SELECT_BG,
                        TREE_SELECT_HIDDEN_BG, TableMixin, _fmt_tokens,
                        _iso_ts, tree_drag_mins, tree_min_widths)  # CHECK_*/функции — реимпорт для тестов
from gui.dialogs import DialogsMixin  # фаза G: диалоги
from gui.status import StatusMixin  # фаза G: статус-строка
from gui.resize import ResizeMixin  # п.1.5 (2.18b): размеры окна
from gui.persist import PersistMixin  # п.1.5 (2.18b): состояние
from gui.modes import ModesMixin  # п.1.5 (2.18b): режим и язык
from gui.jobs import JobsMixin  # п.1.5 (2.18b): задания и очередь
from gui.paths import PathsMixin  # п.1.5 (2.18b): пути вывода
from i18n import tr

# Номер беты/релиза называет владелец; обновляется вручную при выпуске
# сборки — вместе с первой строкой докстринга модуля (их совпадение
# проверяет tests/test_structure.py, раунд 2.01b).
APP_VERSION = "2.38"
SITE_URL = "https://www.vmgames.com"
DONATE_URL = "https://www.paypal.me/vmgames/5"
GRAY_FG = "#777777"

# р46: «Экспорт SQL базы» удалён — юзер копирует из папки exe вручную
# COLUMNS/SORTABLE и MATRIX_ROWS приходят импортом из gui/common
# (один источник; bug4 задвоения — дубль в app удалён в 2.13b)


class App(BrowserMixin, DialogsMixin, CopyMenusMixin, ImportFlowMixin,
         OptionsMatrixMixin, StatusMixin, TableMixin, ResizeMixin,
         PersistMixin, ModesMixin, JobsMixin, PathsMixin):
    """Главное окно; сборка из миксинов gui/ (фаза G) — методы диалогов
    и следующих подшагов живут в gui/, имена на классе стережёт
    tests/test_structure (APP_BASELINE)."""
    def __init__(self, root: tk.Tk, persist_config: bool = True) -> None:
        """Сборка приложения при старте: конфиги, язык, режим, переменные
        Tk, окно, фоновая очередь.

        Алгоритм: прочитать ExportChat.cfg (битый — в .err + предупреждение)
        и db_profiles (заметка — жёлтым позже); язык — i18n.refresh по
        языковым файлам lang.N — слоты читаются независимо (правило
        старта 2.29b, bug36: битый файл текущего номера — окно и сообщения
        на встроенном английском); заметки о файлах (битые, не читаемые
        из-за повторного номера — 2.30b, bug37/bug38) — жёлтой стартовой
        нотой СРАЗУ, до загрузки списка и без базы, и переживают первую
        загрузку списка; режим last_mode
        (мусор — AutoClaw + предупреждение); первый старт — пути мастеров
        автопоиском db_profiles; создать JobRunner и пустые списки строк/
        отметок; переменные Tk (форматы, матрица опций, лимит, один файл,
        папка вывода — пустая заполняется папкой exe, поле базы —
        автозаполнение); _build; видимость строк all_files/ctx по режиму;
        язык, заголовки, лимит; геометрия окна; правый клик и протокол
        закрытия; опрос событий через 100 мс и проверка баз через 600 мс;
        первое сохранение конфига (persist_config)."""
        self.root = root
        self.persist_config = persist_config
        self.cfg = config.load()
        # р69/р72: предупреждения-заметки, которые должны пережить первую
        # загрузку списка (жёлтый статус вместо окна/затирания)
        self._notes: list[str] = []
        # 2.30b (bug37, bug38): заметки о языковых файлах — своим списком
        # (i18n.file_notes: по одному сообщению на битый файл и на файл,
        # не читаемый из-за повторного номера). Прежде они лежали только
        # в _notes и показывались после первой загрузки списка — без базы
        # не показывались вовсе. Теперь стартовая нота (status.
        # _startup_note) показывает их СРАЗУ — жёлтым, до списка и без
        # базы; первую загрузку списка они переживают вместе с прочими
        # заметками (jobs._on_list_ready), при смене языка читаются
        # заново (modes._on_lang_change).
        self._lang_notes: list[str] = []
        # 2.29b (правило старта, bug36): языковые файлы lang.N читаются
        # при старте (refresh) НЕЗАВИСИМО; о каждом битом файле — заметка
        # (lang_file_error: имя файла и причина — 12.12.2026, Р6.1.25.; файл
        # новее программы — lang_file_newer); файл текущего номера бит — окно и
        # все сообщения на встроенном английском до ручного выбора.
        i18n.refresh(self.cfg.get("lang", "1"))
        self._lang_notes = i18n.file_notes()
        # Раунд 37/bug16 (2.19b): показывать скрытые чаты (del/arch/wfchld/
        # selchat; чат idle-задачи «auto» — не скрытый; ключ настроек
        # show_subagents сохранён — без миграции)
        self.show_hidden_var = tk.BooleanVar(
            value=bool(self.cfg.get("show_subagents", False)))
        # Раунд 19 (дополнение): пути баз — из отдельного db_profiles.cfg рядом
        # с exe (лежит в поставке); если файла не было/он битый — программа
        # записала заводской и сообщит об этом предупреждением.
        # р46: повреждённый ExportChat.cfg — как db_profiles: .err + заново;
        # р63 (я7): строго — не только мусорный JSON, но и чужая структура
        # (удалённый/переименованный ключ, неверный _version; прежде такие
        # файлы молча «исправлялись», стирая содержимое)
        cfg_path = config.config_path()
        if cfg_path.is_file():
            try:
                # bug19 (2.21b): перенос v6 → v7 до строгой проверки — файл
                # старой версии читается, а не отправляется в .err
                raw_cfg = config.migrate_v6(json.loads(
                    config.strip_json_comments(
                        cfg_path.read_text(encoding="utf-8-sig"))))
                cfg_damaged = not config.validate(raw_cfg)
            except (json.JSONDecodeError, UnicodeDecodeError):
                cfg_damaged = True
            if cfg_damaged:
                os.replace(cfg_path, Path(str(cfg_path) + ".err"))
                self.root.after(400, lambda: self._dialog(
                    "warn", tr("msg_cfg_corrupt")))
        self.cfg = config.load()
        self.db_profiles, self.db_profiles_note = db_profiles.load()
        # р72/р73 (владелец): не пугать окном — жёлтый статус СРАЗУ при
        # определении (до диалога импорта); показывается сразу после
        # создания статус-строки ниже; рабочие статусы («Загрузка…»,
        # «Загружено N») затем сменяют его как обычно
        self._dbp_note = (tr(self.db_profiles_note)
                          if self.db_profiles_note else "")
        # р83 (п.2): сверхдлинные строки (config/i18n/db_profiles уже
        # прочитаны к этому моменту; set_lang тоже успел прочитать lang) —
        # жёлтая нота одним статусом с dbp-нотой
        self._long_note = self._long_strings_note()
        # первое создание ExportChat.cfg: пути мастеров = автопоиск
        # db_profiles («пути в обоих файлах совпадают», решение владельца)
        if not cfg_path.is_file():
            for m in ("autoclaw", "zcode"):
                found = db_profiles.find_db(m, self.db_profiles)
                if found:
                    self.cfg[f"db_path_{m}"] = str(found)
        # р46: мусор в last_mode → AutoClaw + сообщение об ошибке конфига
        raw_mode = self.cfg.get("last_mode", "autoclaw")
        self._mode = (raw_mode
                      if raw_mode in ("autoclaw", "zcode")
                      else "autoclaw")
        if raw_mode not in ("autoclaw", "zcode"):
            self.root.after(400, lambda: self._dialog(
                "warn", tr("msg_last_mode_err")))
        self.runner = jr.JobRunner()
        self._mode_state: dict[str, dict] = {}
        self.rows: list[dict] = []
        self.rows_by_id: dict[str, dict] = {}
        self.checked: set[str] = set()
        self.visible_ids: list[str] = []
        self.last_file: Path | None = None
        self._batch: dict | None = None
        # шаг 8 задания D (2.21b): запомненный запрос «list»/«db» на время
        # занятости (слот один; выполняется при освобождении — jobs.py)
        self._pending_refresh: str | None = None
        # 2.30b (WT28): кнопка «Прервать экспорт» — остановка идущего задания
        # экспорта запрошена (jobs._stop_export), кнопка сейчас в роли
        # остановки (надпись и команда заменены), таймер её превращения
        # (jobs._export_started). Методы — JobsMixin.
        self._stop_pressed = False
        self._stop_armed = False
        self._stop_after: str | None = None
        self._sort_col = "updated"
        self._sort_desc = True

        # р47 (исправление 1.42b): старт в режиме last_mode. Раньше
        # mode_var всегда был "autoclaw": при last_mode=zcode список грузился
        # из AutoClawData, а клик по «Zcode Chats» отбрасывался проверкой
        # new_mode == self._mode — список менялся только по кнопке обновления.
        self.mode_var = tk.StringVar(value=self._mode)
        # WT19: в поле языка — краткое имя из строки 2 файла (только
        # доступные файлы; номер вычисляется num_of_name)
        self.lang_var = tk.StringVar(value=i18n.current_name())
        self.search_var = tk.StringVar()
        self.fmt_vars = {fmt: tk.BooleanVar(value=fmt in self.cfg.get("export_formats", ["md", "txt"]))
                         for fmt in EXPORT_FORMATS}
        # 2.30b (WT26): столбцов матрицы четыре (FORMATS) — у html свои
        # флажки; значения — из своей группы options настроек
        self.opt_vars = {fmt: {key: tk.BooleanVar(value=bool(self.cfg["options"][fmt][key]))
                               for key in config.OPTION_KEYS}
                         for fmt in FORMATS}
        self.tool_limit_var = tk.StringVar(
            value=str(self.cfg.get("tool_limit", DEFAULT_TOOL_LIMIT)))
        # Раунд 20: чекбокс «Экспорт в один файл» вместо кнопки «…всё в один
        # файл» — пакует в один файл ВЫБРАННЫЕ чаты («Выбрать всё» = прежнее).
        self.single_var = tk.BooleanVar(value=bool(self.cfg.get("single_file", False)))
        self.output_var = tk.StringVar(value=self.cfg.get("output_dir", ""))
        # Раунд 16: папка экспорта НИКОГДА не пуста — при первом запуске
        # (без config.json) сразу заполняется папкой exe; иначе «Открыть
        # папку экспорта» на 8.1 открывала «Документы» (выбор Windows).
        if not self.output_var.get().strip():
            self.output_var.set(str(config.default_output_dir()))
        # р36: ключ настроек переименован db_path → db_path_autoclaw
        self.db_var = tk.StringVar(value=self.cfg.get(
            "db_path_zcode" if self._mode == "zcode" else "db_path_autoclaw",
            ""))
        # Раунд 31: 2-я база ZCode (tasks-index — названия проектов)
        # Раунд 17: поле базы тоже заполняется при старте (раунд 17)
        self._autofill_db_var()

        self._build()
        # р43: ряд «Только актуальный контекст» — только в ZCode
        self._set_ctx_visible(self._mode == "zcode")
        # р44: all_files — только AutoClaw (актуально при старте в ZCode)
        self._set_all_files_visible(self._mode != "zcode")
        self._apply_language()
        self._update_headings()
        self._update_limit_state()
        self._restore_geometry()
        # р75: правый клик по любому элементу — «Копировать текст»
        self.root.bind_all("<Button-3>", self._any_text_menu)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(100, self._poll)
        self.root.after(600, self._startup_data_check)
        self.search_var.trace_add("write", lambda *_: self._apply_filter())
        # Раунд 16: config.json создаётся при ПЕРВОМ старте (не при первом
        # изменении) — на 8.1 первый запуск полностью детерминирован
        if self.persist_config:
            self._persist()

    # ------------------------------------------------------------------ UI

    def _build(self) -> None:
        """Построить все виджеты окна (сетка root: верхняя строка / центр /
        низ); тексты расставит _apply_language.

        Алгоритм: тема «vista» (нет такой — любая); минимальный размер
        окна — по элементам, после расстановки надписей
        (_update_minsize в gui/resize; 2.35rc, bug78/bug79 — прежде было
        жёстко 940×560);
        верхняя строка — радиокнопки режимов, язык, «показывать скрытые»,
        поиск; центр — таблица (колонки с ширинами, сортировка по
        заголовкам, ☑ кликом, подгонка «Названия», серый фон скрытых) и
        правая панель: матрица опций MD/TXT/JSON/HTML (2.30b, WT26:
        четвёртый столбец HTML со своими флажками; первый ряд — «Копировать
        файлы чата», серый до WT24; серые клетки «неприменимо» — по
        grey_cell: BOM в JSON и HTML, прочие форматы у ряда копирования),
        ряд «Максимальная длина, литер», кнопка пресета «как у модели»,
        блок базы («Путь к SQL базе», «Обновить SQL базу», поле пути);
        низ — «Выбрать всё»/«Снять выбор», форматы, «Экспортировать
        выбранные чаты», «Открыть папку экспорта», «Папка экспорта» с
        полем, чекбокс одного файла, «Donate»; третий ряд actions —
        прогресс и статус (заметки старта — сразу жёлтым), сайт; собрать
        _busy_widgets (серые клетки исключены — их занятость не
        «оживляет»); напоследок полосы/углы
        изменения размера поверх краёв (р51)."""
        try:
            ttk.Style().theme_use("vista")
        except tk.TclError:
            pass
        # 2.35rc (bug78/bug79): minsize — по элементам окна, задаёт
        # _update_minsize после расстановки надписей (_apply_language)

        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(1, weight=1)

        # --- верхняя строка: режимы, язык, поиск, обновить ---
        # р53: отступы краевых фреймов = толщине канта 20px, чтобы полосы-
        # захваты лежали в поле и не накрывали виджеты
        top = ttk.Frame(self.root, padding=(20, 20, 20, 4))
        top.grid(row=0, column=0, sticky="ew")

        # р76 (владелец): Zcode Chats — первым слева, AutoClaw — правее
        self.radio_zcode = ttk.Radiobutton(
            top, value="zcode", variable=self.mode_var, text="Zcode Chats",
            command=self._on_mode_change)
        self.radio_zcode.grid(row=0, column=0, sticky="w")
        self.radio_autoclaw = ttk.Radiobutton(
            top, value="autoclaw", variable=self.mode_var, text="AutoClaw Chats",
            command=self._on_mode_change)
        self.radio_autoclaw.grid(row=0, column=1, sticky="w", padx=(4, 14))

        self.lbl_lang = ttk.Label(top)
        self.lbl_lang.grid(row=0, column=2, sticky="w")
        self.lang_box = ttk.Combobox(top, textvariable=self.lang_var,
                                     values=list(i18n.lang_names()), state="readonly", width=5)
        self.lang_box.grid(row=0, column=3, sticky="w", padx=(4, 12))
        self.lang_box.bind("<<ComboboxSelected>>", self._on_lang_change)
        # 2.35rc (bug76): в поле только языки с целым файлом — список
        # обновляется по файлам на диску при каждом открытии поля
        self.lang_box.bind("<Button-1>", self._on_lang_box_click)

        # раунд 26: чекбокс «Показывать чаты субагентов» — правее языка
        self.chk_hidden = ttk.Checkbutton(
            top, variable=self.show_hidden_var,
            command=self._on_hidden_toggle)
        self.chk_hidden.grid(row=0, column=4, sticky="w", padx=(8, 0))

        # р49 (решение владельца): поиск — сразу правее чекбокса скрытых
        # чатов (прежде был у правого края); «Обновить SQL базу» переехала
        # в блок базы (ряд кнопки «Путь к SQL базе»)
        self.lbl_search = ttk.Label(top)
        self.lbl_search.grid(row=0, column=5, sticky="w", padx=(10, 0))
        self.search_entry = ttk.Entry(top, textvariable=self.search_var, width=30)
        self.search_entry.bind("<Button-3>", self._entry_menu)  # р71
        self._bind_entry_hotkeys(self.search_entry)  # 2.34b: Ctrl+C/V/X/Z/A + С/М/Ч/Я/Ф
        self.search_entry.grid(row=0, column=6, sticky="w", padx=(4, 0))
        top.columnconfigure(7, weight=1)

        # --- таблица + матрица опций ---
        main = ttk.Frame(self.root, padding=(20, 0, 20, 0))
        main.grid(row=1, column=0, sticky="nsew")
        main.columnconfigure(0, weight=1)
        main.rowconfigure(0, weight=1)

        table_frame = ttk.Frame(main)
        table_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        table_frame.rowconfigure(0, weight=1)
        table_frame.columnconfigure(1, weight=1)

        self.tree = ttk.Treeview(
            table_frame,
            columns=[name for name, _key in COLUMNS],
            show="headings", selectmode="browse")
        self.tree.grid(row=0, column=1, sticky="nsew")
        vsb = ttk.Scrollbar(table_frame, orient="vertical", command=self.tree.yview)
        vsb.grid(row=0, column=2, sticky="ns")
        self.tree.configure(yscrollcommand=vsb.set)
        # 2.29b (bug33): горизонтальной прокрутки больше нет — столбцы
        # всегда занимают всю ширину таблицы (_fit_columns в gui/table);
        # ширины по умолчанию и минимум (24) — TREE_DEFAULT_WIDTHS и
        # TREE_MIN_WIDTH; все столбцы stretch=False: пропорции ручных
        # ширин живы, «☑» фиксированная, как прежде. 2.35rc (bug79):
        # таблица создаётся с МИНИМАЛЬНЫМИ запрошенными ширинами
        # (tree_min_widths, сумма 376 px) — прежде сумма дефолтов (840 px)
        # задавала ширину окна первого запуска (1281 px); показанному окну
        # ширину столбцов даёт _fit_columns
        start_widths = tree_min_widths()
        drag_mins = tree_drag_mins()  # 2.36rc (bug80): минимум при тяге границы
        for name, _key in COLUMNS:
            anchor = {"check": "center", "project": "w", "requests": "e",
                      "tokens": "e", "updated": "center",
                      "created": "center"}.get(name, "w")
            self.tree.column(
                name, width=start_widths[name], minwidth=drag_mins[name],
                anchor=anchor, stretch=False)
        for name, _key in COLUMNS:
            if name in SORTABLE:
                self.tree.heading(name, command=lambda c=name: self._on_heading_click(c))
        self.tree.bind("<Button-1>", self._on_tree_click)
        # 2.36rc (bug80): тяга границы столбцов — своя (_col_drag_*
        # в gui/table): классовая тяга ttk меняет один столбец и уводит
        # правый край последнего с края окна
        self.tree.bind("<B1-Motion>", self._col_drag_motion)
        self.tree.bind("<ButtonRelease-1>", self._col_drag_end)
        # S1 (шаг 3): столбцы следуют за шириной окна (_fit_columns в
        # gui/table); 2.35rc (bug77): при расширении добавленная ширина
        # идёт по литере в столбец с наибольшим числом невидимых литер,
        # когда всё видно — всем столбцам пропорционально; сжатие —
        # пропорционально (gui/colwidth).
        self.tree.bind("<Configure>", lambda *_e: self._fit_columns())
        # Раунд 36/37: скрытые чаты (показаны чекбоксом) — светло-серый фон.
        self.tree.tag_configure("svc", background="#e8e8e8")
        # WT18 (2.25b): выбранные чаты — светло-голубым (скрытые
        # выбранные — темнее, константы gui/table); подсветки последней
        # щёлкнутой строки нет (решение владельца)
        self.tree.tag_configure("sel", background=TREE_SELECT_BG)
        self.tree.tag_configure("sel_svc", background=TREE_SELECT_HIDDEN_BG)

        # Правая панель: постоянная ширина (все дети фиксированной ширины —
        # не зависит от режима/языка, AGREEMENTS_ARCHIVE раунд 6); матрица опций
        # и строка базы в отдельных фреймах — поле базы не распирает столбцы.
        right = ttk.Frame(main)
        right.grid(row=0, column=2, sticky="nsew")
        right.columnconfigure(0, weight=1)

        opts = ttk.LabelFrame(right, padding=(8, 6))
        opts.grid(row=0, column=0, sticky="new")
        opts.columnconfigure(0, minsize=210, weight=1)
        # столбцы форматов — одной ширины (2.30b, WT26: их четыре)
        for index in range(1, len(FORMATS) + 1):
            opts.columnconfigure(index, uniform="fmt")

        self.matrix_headers: dict[str, ttk.Label] = {}
        for index, fmt in enumerate(FORMATS, start=1):
            label = ttk.Label(opts, text=fmt.upper(), font=("Segoe UI", 7, "bold"))
            label.grid(row=0, column=index, sticky="e", padx=(3, 3), pady=(0, 4))
            self.matrix_headers[fmt] = label

        self.matrix_labels: dict[str, ttk.Label] = {}
        self.matrix_checks: dict[tuple[str, str], ttk.Checkbutton] = {}
        row_index = 1
        for key, i18n_key in MATRIX_ROWS:
            label = ttk.Label(opts, wraplength=200)
            label.grid(row=row_index, column=0, sticky="w", pady=2)
            self.matrix_labels[key] = label
            for col_index, fmt in enumerate(FORMATS, start=1):
                var = self.opt_vars[fmt][key]
                if grey_cell(key, fmt):
                    # «неприменимо» (2.30b, WT26: общий вопрос по графу
                    # «формат» строки таблицы — прежде только BOM × JSON):
                    # серый флажок, значение выключено
                    var.set(False)
                    widget = ttk.Checkbutton(opts, variable=var, state="disabled")
                else:
                    command = (self._update_limit_state if key == "tools"
                               else self._persist)
                    widget = ttk.Checkbutton(opts, variable=var, command=command)
                # sticky="e": правые края чекбоксов на одной линии, зазор ~9px
                # («1 2 3», Я1); край поля лимита = край чекбокса (Я2).
                widget.grid(row=row_index, column=col_index, sticky="e",
                            padx=(3, 3), pady=2)
                self.matrix_checks[(key, fmt)] = widget
            if key == "tools":
                row_index += 1
                self.lbl_tool_limit = ttk.Label(opts)
                self.lbl_tool_limit.grid(row=row_index, column=0, sticky="w", pady=2)
                self.tool_limit_box = ttk.Spinbox(opts, textvariable=self.tool_limit_var,
                                                  from_=0, to=1000000, increment=100,
                                                  width=6)
                self.tool_limit_box.bind("<Button-3>", self._entry_menu)  # р71
                self._bind_entry_hotkeys(self.tool_limit_box)  # 2.34b
                # поле лимита одно на все форматы: занимает все столбцы
                # форматов (2.30b, WT26: четыре)
                self.tool_limit_box.grid(row=row_index, column=1,
                                         columnspan=len(FORMATS),
                                         sticky="ew", padx=(7, 3), pady=2)
                self.tool_limit_box.bind("<FocusOut>", self._normalize_limit)
            row_index += 1

        # Релиз 1.27 (раунд 22): текст подсказки удалён по требованию
        # владельца; виджет-пустышка оставлен на своей ячейке, чтобы НИ
        # один элемент (блок «SQL база» ниже) не сдвинулся.
        # р22: серая подсказка удалена, пустышка держала ячейку;
        # р44 (решение владельца): ячейку заняла кнопка пресета —
        # непосредственно под чекбоксами, которые она меняет
        self.btn_as_model = ttk.Button(opts, command=self._apply_model_view)
        # на всю ширину матрицы: столбец подписи ряда + все столбцы
        # форматов (2.30b, WT26: 1 + 4 = 5; прежде 1 + 3 = 4)
        self.btn_as_model.grid(row=row_index, column=0,
                               columnspan=len(FORMATS) + 1,
                               sticky="w", pady=(6, 0))

        # Строка базы (раунд 14; р49 по решению владельца): ряд 0 — кнопка
        # «Путь к SQL базе», справа — «Обновить SQL базу» (на освободив-
        # шемся месте поля); ряд 1 — поле пути НА ВСЮ ширину, его левый
        # край по левому краю кнопки (прежде поле стояло справа от
        # кнопки в один ряд).
        dbf = ttk.Frame(right, padding=(8, 12, 8, 2))
        dbf.grid(row=1, column=0, sticky="ew")

        self.btn_sql_db = ttk.Button(dbf, command=self._browse_db)
        self.btn_sql_db.grid(row=0, column=0, sticky="w")
        # р47: «Обновить SQL базу» — переимпорт копии с мастера, не чтение
        # р49: переехала из верхней строки сюда — справа от кнопки пути
        # р50: прижата к ПРАВОМУ краю поля пути (правые края совпадают)
        self.btn_refresh = ttk.Button(dbf, command=self._refresh_db)
        self.btn_refresh.grid(row=0, column=1, sticky="e")
        self.db_entry = ttk.Entry(dbf, textvariable=self.db_var, width=20)
        self.db_entry.bind("<Button-3>", self._entry_menu)  # р71
        self._bind_entry_hotkeys(self.db_entry)  # 2.34b
        self.db_entry.grid(row=1, column=0, columnspan=2, sticky="ew",
                           pady=(4, 0))
        # р46: кнопки «Экспорт SQL базы» и «SQL база 2» удалены
        # (импорт сам находит 2-ю базу; юзер копирует из папки exe)
        dbf.columnconfigure(0, weight=1)
        dbf.columnconfigure(1, weight=1)

        # --- строка действий (раунд 17): ОДИН фрейм на оба нижних ряда,
        # без пустых ячеек: ряд 0 — «Выбрать всё»/«Снять выбор»/«Формат»/
        # «Экспортировать выбранные чаты» + «Открыть папку экспорта» в том
        # же ряду; ряд 1 — «Папка экспорта»+поле (заполняют слот слева),
        # «Экспортировать всё в один файл» + «Donate» справа. Кнопка
        # «Экспортировать выбранные чаты» стоит на одной линии с «Открыть
        # папку экспорта» (требование владельца, раунд 17) ---
        actions = ttk.Frame(self.root, padding=(20, 20))  # р53: низ = кант 20px
        actions.grid(row=2, column=0, sticky="ew")
        self.btn_select_all = ttk.Button(actions, command=self._select_all_visible)
        self.btn_select_all.grid(row=0, column=0, sticky="w")
        self.btn_clear_all = ttk.Button(actions, command=self._clear_all_visible)
        self.btn_clear_all.grid(row=0, column=1, sticky="w", padx=(6, 16))

        self.lbl_format = ttk.Label(actions)
        self.lbl_format.grid(row=0, column=2, sticky="w")
        self.fmt_checks: dict[str, ttk.Checkbutton] = {}
        # WT4 этап 2 (2.24b): ряд форматов — MD/TXT/JSON/HTML (с 2.30b,
        # WT26 у html и своя колонка опций в матрице)
        for col_index, fmt in enumerate(EXPORT_FORMATS, start=3):
            widget = ttk.Checkbutton(actions, variable=self.fmt_vars[fmt],
                                     text=fmt.upper(), command=self._persist)
            widget.grid(row=0, column=col_index, sticky="w", padx=(6, 6))
            self.fmt_checks[fmt] = widget

        self.btn_export_selected = ttk.Button(actions, command=self.export_selected)
        self.btn_export_selected.grid(row=0, column=7, sticky="w", padx=(16, 0))
        actions.columnconfigure(8, weight=1)
        self.btn_open_folder = ttk.Button(actions, command=self._open_folder)
        self.btn_open_folder.grid(row=0, column=9, sticky="e")

        # 2.29b (bug31): ряд поля пути — собственный фрейм на всю ширину
        # (pack): поле тянется с окном, флажки форматов ряда 0 стоят
        # вплотную (тянущаяся прежде колонка 5 — теперь без веса),
        # свободная ширина уходит направо от кнопки экспорта (колонка 8)
        pathrow = ttk.Frame(actions)
        pathrow.grid(row=1, column=0, columnspan=10, sticky="ew")
        self.btn_output_folder = ttk.Button(pathrow,
                                            command=self._browse_output)
        self.btn_output_folder.pack(side="left")
        self.output_entry = ttk.Entry(pathrow, textvariable=self.output_var)
        self.output_entry.bind("<Button-3>", self._entry_menu)  # р71
        self._bind_entry_hotkeys(self.output_entry)  # 2.34b
        self.output_entry.pack(side="left", fill="x", expand=True,
                               padx=(4, 0))
        # Раунд 20: чекбокс на месте прежней кнопки «…всё в один файл»:
        # включён — «Экспортировать выбранные чаты» пакует ВЫБРАННЫЕ чаты
        # в один файл каждого формата; выключен — каждый чат в свой файл.
        self.chk_single = ttk.Checkbutton(pathrow, variable=self.single_var,
                                          command=self._persist)
        self.chk_single.pack(side="left", padx=(16, 0))
        self.btn_donate = ttk.Button(pathrow,
                                     command=lambda: webbrowser.open(DONATE_URL))
        self.btn_donate.pack(side="right")

        # --- ряд 2: статус (прогресс, текст ошибок, сайт автора) ---
        # р55 (решение владельца): нижняя строка больше НЕ отдельный фрейм
        # у самой границы (8px) — третий ряд actions: прогресс ТОЧНО под
        # кнопкой «Папка экспорта», «Vadim R.M. …» ТОЧНО под «Donate»,
        # зазор по вертикали тот же, что между рядами 0 и 1; контент
        # остаётся внутри поля канта
        self.progress = ttk.Progressbar(actions, mode="indeterminate",
                                        length=130)
        self.progress.grid(row=2, column=0, sticky="w")
        self.status_lbl = ttk.Label(actions, anchor="w")
        # р73: сразу, до диалога/списка; р83: рядом — нота длинных строк;
        # 2.30b (bug37/bug38): здесь же — заметки о языковых файлах
        startup = self._startup_note()
        if startup:
            self._set_status(startup, WARN_FG)
        self.status_lbl.grid(row=2, column=1, columnspan=6, sticky="ew",
                             padx=8)
        self.btn_site = ttk.Button(actions,
                                   command=lambda: webbrowser.open(SITE_URL))
        self.btn_site.grid(row=2, column=9, sticky="e")
        # р77 (владелец): старое меню статуса «Copy / Copy window title»
        # УДАЛЕНО — правый клик по статусу открывает единое меню
        # «Копировать текст: …» (bind_all из р75); Ctrl+C по-прежнему
        # копирует статус (или выделение в поле ввода)
        self.root.bind("<Control-c>", self._copy_status)
        self.root.bind("<Control-C>", self._copy_status)

        self._busy_widgets = [self.btn_refresh, self.btn_select_all, self.btn_clear_all,
                              self.btn_export_selected, self.tool_limit_box,
                              self.search_entry, self.db_entry, self.btn_sql_db,
                              self.btn_output_folder,
                              self.chk_single, self.chk_hidden,
                              self.btn_as_model]
        self._busy_widgets += list(self.fmt_checks.values())
        # Я3/AGREEMENTS_ARCHIVE раунд 2 №3: серые клетки («неприменимо»)
        # всегда серые — исключаем из «оживляемых» (2.30b, WT26: вопрос
        # общий — grey_cell; прежде было частное условие JSON BOM)
        self._busy_widgets += [widget for (key, fmt), widget
                               in self.matrix_checks.items()
                               if not grey_cell(key, fmt)]
        # р51: видимая рамка — в самом конце _build, поверх краёв окна
        # (кнопка «Экспортировать выбранные чаты» остаётся в списке: при
        # загрузке списка и импорте базы она серая, как прежде; на время
        # задания экспорта jobs._export_started её оживляет — 2.30b, WT28)
        self._make_resize_handles()

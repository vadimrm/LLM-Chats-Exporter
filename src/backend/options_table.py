# -*- coding: utf-8 -*-
"""Таблица опций экспорта — один источник (work_docs/work_plan.txt, п.1.1).

Зачем: опция экспорта живёт в нескольких файлах (матрица окна,
настройки, надписи, ExportOptions, тесты), и забытое место
обнаруживается у пользователя. Новая опция теперь — строка в этой
таблице плюс её обработка в движке; матрица окна и умолчания настроек
строятся по таблице, а согласованность всех мест стережёт проверка
целостности (frontend/tests/test_structure.py, check_options_table).

Модуль только с данными, без логики (п.1.1-а): backend не импортирует
frontend; frontend импортирует backend (config.py, app.py,
gui/options_matrix.py, test_matrix.py).

Поля строки (OptionRow):
- key        — имя поля ExportOptions и ключ результата _options_for;
- cfg_key    — ключ в настройках ExportChat.cfg (у флага — внутри
               options[формат], у лимита — верхний уровень) и ключ ряда
               матрицы окна; совпадает с key, кроме context_view —
               в настройках и матрице он «ctx» (р43);
- title      — ключ заголовка ряда в i18n.STRINGS; None — ряда в матрице
               нет (tool_limit — спинбокс под рядом tools);
- default    — умолчание; то же значение, что у поля ExportOptions;
- engines    — граф «движок»: к каким движкам опция относится (ряд
               матрицы прячется в чужом режиме; поле ExportOptions в
               чужом режиме получает False);
- formats    — граф «формат»: к каким форматам применяется (в остальных
               поле получает False, а клетка матрицы окна серая — BOM в
               json и html невозможен; 2.30b, WT26: у html своя колонка
               матрицы);
- kind       — «flag» (флаг матрицы) либо «limit» (поле лимита);
- depends_on — для лимита: ряд-флаг, от которого активна строка.

Порядок строк — порядок рядов матрицы окна и порядок ключей в
настройках (tool_limit ряда не образует и порядок не меняет).
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class OptionRow:
    """Одна опция экспорта: поля перечислены в докстринге модуля."""

    key: str                      # имя поля ExportOptions
    cfg_key: str                  # ключ в настройках и в матрице окна
    title: str | None             # ключ заголовка в i18n (None — не ряд)
    default: object               # умолчание = умолчанию поля ExportOptions
    engines: tuple[str, ...]      # граф «движок»
    formats: tuple[str, ...]      # граф «формат»
    kind: str = "flag"            # flag | limit
    depends_on: str | None = None  # ряд-флаг, от которого активна строка


ALL_ENGINES = ("autoclaw", "zcode")
# Форматы экспорта (WT4 этап 2, 2.24b: + html). 2.30b (WT26): у html своя
# колонка опций (прежде, 2.24b–2.29b, отдельной колонки не было и его
# опции брались из колонки Markdown), поэтому графы «формат» строк
# перечисляют html наравне с остальными; исключение - bom (BOM к HTML не
# относится, как к json).
ALL_FORMATS = ("md", "txt", "json", "html")

OPTIONS: tuple[OptionRow, ...] = (
    # copy_files — «Копировать файлы чата» (2.30b, WT26: ряд введён для
    # html; 2.31b, WT24 — общий ряд для всех форматов): вложения
    # пользователя копируются в папку «<имя файла чата>.files» рядом с
    # файлом чата (у пака — одна папка «<имя пака>.files»); по умолчанию
    # выключен, дефолтный вывод не меняется. Обработка — WT24 (оба
    # движка, все форматы)
    OptionRow("copy_files", "copy_files", "row_copy_files", False,
              ALL_ENGINES, ALL_FORMATS),
    # tools и narration: вызовы инструментов и промежуточные реплики —
    # оба движка, все форматы; лимит результата (tool_limit) активен,
    # пока tools включён хотя бы в одном формате
    OptionRow("tools", "tools", "row_tools", False, ALL_ENGINES, ALL_FORMATS),
    OptionRow("narration", "narration", "row_narration", False,
              ALL_ENGINES, ALL_FORMATS),
    OptionRow("tool_limit", "tool_limit", None, 1000,
              ALL_ENGINES, ALL_FORMATS, kind="limit", depends_on="tools"),
    # all_files — служебные файлы: только у AutoClaw (р44)
    OptionRow("all_files", "all_files", "row_all_files", False,
              ("autoclaw",), ALL_FORMATS),
    # bom: в md и txt; в json невозможен (графа «формат» без json)
    OptionRow("bom", "bom", "row_bom", True, ALL_ENGINES, ("md", "txt")),
    # context_view («как видит модель», р43): только ZCode; в настройках
    # и матрице — ключ «ctx»
    OptionRow("context_view", "ctx", "row_ctx", False, ("zcode",),
              ALL_FORMATS),
)

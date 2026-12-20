# -*- coding: utf-8 -*-
"""Общие константы GUI (фаза G, раунд 2.08b; 2.09b — колонки таблицы;
2.18b — ряды матрицы опций и ширина текста): единый источник для app.py
и миксинов gui/ — миксины не импортируют app (циклический импорт).
Имена и значения — как были в app.py до переезда (код 2.07b); имена
остаются доступны и в app (реимпорт) — их берут gui_selftest и разбор
test_release. APP_VERSION здесь НЕТ: он живёт в app.py рядом с первой
строкой докстринга (их совпадение стережёт test_structure).
Модуль импортируется после config (путь backend даёт config): таблица
опций — backend/options_table.py."""

import options_table  # п.1.1: путь backend даёт config (импортируется первым)

BRAND = "Z.ai Chats Exporter by Vadim R.M."
DEFAULT_TOOL_LIMIT = 1000
# р44: лимит инструмента для пресета «актуальный контекст» — кап ZCode
# (MIDDLE_TRUNCATION_MAX_CHARS = 10_000 в исходниках ZCode)
TOOL_LIMIT_MODEL_VIEW = 10000
ERROR_FG = "#b00020"
WARN_FG = "#a05a00"  # р65: предупреждения (не ошибка) — «минимальный состав»
OK_FG = "#0a7a0a"
# Субпапки экспорта чатов (раунд 13): папка вывода — общая материнская.
CHAT_SUBDIRS = {"autoclaw": "AutoClaw Chats", "zcode": "ZCode Chats"}
MODE_LABELS = {"autoclaw": "AutoClaw", "zcode": "ZCode"}

# колонки таблицы: (имя, ключ i18n или None для служебной); порядок —
# раунд 24 + р37: ☑, Проект, Чат, Тип, Число, Обновлён, Создан
COLUMNS = (("check", None), ("project", "col_project"), ("title", "col_title"),
           ("type", "col_type"), ("requests", "col_requests"),
           ("tokens", "col_tokens"), ("updated", "col_updated"),
           ("created", "col_created"))
# р48: «Тип» сортируемая (А→Я; одинаковый тип — по «Обновлён» по умолчанию)
SORTABLE = ("title", "project", "updated", "created", "requests", "tokens",
            "type")

# п.1.1 плана (2.15b; из app.py — п.1.5, 2.18b): ряды матрицы — флаговые
# строки таблицы опций с заголовком, в порядке таблицы (лимит ряда не
# образует: спинбокс под рядом tools в _build)
MATRIX_ROWS = tuple((row.cfg_key, row.title)
                    for row in options_table.OPTIONS if row.title)


def _ui_width(text: str) -> int:
    """Текстовая ширина для формул кнопок (из app.py — п.1.5, 2.18b):
    CJK-глифы считаются двойными (раунд 21: иначе кнопки на китайском
    обрезаются — ширина Tk считается по средней ширине латиницы, а
    китайский глиф вдвое шире)."""
    return sum(2 if ord(ch) > 0x2E80 else 1 for ch in text)

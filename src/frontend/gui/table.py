# -*- coding: utf-8 -*-
"""Таблица чатов (фаза G, раунд 2.09b): сортировка по заголовкам,
группировка по проектам, фильтр-поиск, ☑-отметки, ширина колонок.
Константы колонок (COLUMNS, SORTABLE) — общие с _build app: живут в
gui/common; отметки и сокращения (CHECK_*, _iso_ts, _fmt_tokens)
переезжают сюда вместе с методами, в app реимпортируются — их берут
gui_selftest и test_units с прежнего адреса. Методы переезжают из
app.py (код 2.08b) дословно; класс App наследует TableMixin,
поверхность имён стережёт tests/test_structure (APP_BASELINE)."""

from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
from datetime import datetime
from tkinter import ttk
from typing import Iterator

from gui.common import COLUMNS, SORTABLE
# 2.35rc (bug77): расширение списка — по числу невидимых литер (чистая
# арифметика без Tk: тесты units зовут её прямо); 2.36rc (bug77, bug80):
# число литер — по самой обрезанной строке (make_cells, fit_widths), тяга
# границы (drag_widths), сохранённые ширины (valid_saved)
from gui.colwidth import (drag_widths, fit_widths, make_cells, scale_widths,
                          valid_saved)
import i18n  # 2.29b (bug28): номер текущего языка для колонки «Ток»
import labels  # 2.29b (bug28): единицы колонки «Ток» — из текстов языка
from i18n import tr

# ☑/☐ — отметка выбора чата в первой колонке таблицы (в app реимпорт:
# gui_selftest берёт их с адреса app)
CHECK_ON = "☑"
CHECK_OFF = "☐"

# WT18 (2.25b): «выбранные» чаты — светло-голубым; скрытые выбранные —
# немного темнее (разница яркости та же, что у невыбранных обычных и
# скрытых: белый → #e8e8e8 — минус 0x17 по каждому каналу). Подсветки
# последней щёлкнутой строки нет — выбранные видны только цветом
# (решение владельца); невыбранные обычные — без окраски.
TREE_SELECT_BG = "#cce8ff"
TREE_SELECT_HIDDEN_BG = "#b5d1e8"

# S1 (шаг 3, WT16): ширины столбцов по умолчанию («нынешние ширины») и
# минимум при ручном сужении. Старт без сохранённых ширин — эти ширины
# пропорционально под ширину таблицы (кроме «☑» в 36); 2.36rc (bug80) —
# ширины запоминаются в настройках и при старте восстанавливаются. «☑» не
# уже 36 (минимум как прежде — тянуть её правую границу шире можно).
TREE_MIN_WIDTH = 24
# 2.35rc (bug79): запрошенная ширина таблицы — для минимальной ширины
# окна и окна первого запуска: «☑» и «Проект» как по умолчанию, «Чат» не
# меньше TREE_TITLE_MIN_WIDTH (≈ 15 литер), служебные столбцы (Тип, Число,
# Ток, Обновлён, Создан) — по минимуму TREE_MIN_WIDTH. Прежде таблица
# запрашивала сумму ширин по умолчанию (840 px) — и задавала ширину окна
# первого запуска (1281 px). На раскладку показанного окна не влияет: там
# ширину таблице даёт окно.
TREE_TITLE_MIN_WIDTH = 120
TREE_DEFAULT_WIDTHS = {
    "check": 36, "project": 100, "title": 340, "type": 52,
    "requests": 60, "tokens": 44, "updated": 104, "created": 104,
}


def tree_min_widths() -> dict[str, int]:
    """Запрошенные (минимальные) ширины столбцов по COLUMNS (2.35rc,
    bug79): см. TREE_TITLE_MIN_WIDTH. С ними таблица создаётся —
    запрошенная ширина таблицы равна их сумме (376 px); старт таблицы
    (_fit_columns) всё равно раскладывает ширину по TREE_DEFAULT_WIDTHS."""
    return {name: TREE_DEFAULT_WIDTHS[name] if name in ("check", "project")
            else TREE_TITLE_MIN_WIDTH if name == "title" else TREE_MIN_WIDTH
            for name, _key in COLUMNS}


def tree_drag_mins() -> dict[str, int]:
    """Минимум ширины столбца при тяге его границы — по COLUMNS (2.36rc,
    bug80): «☑» не уже 36 (TREE_DEFAULT_WIDTHS), остальные —
    TREE_MIN_WIDTH. Ими столбцы создаются (minwidth) и ими же проверяются
    ширины, сохранённые в настройках (colwidth.valid_saved)."""
    return {name: TREE_DEFAULT_WIDTHS["check"] if name == "check"
            else TREE_MIN_WIDTH for name, _key in COLUMNS}


def _iso_ts(value: str | None) -> float:
    """р48: ISO-строка → epoch-секунды (0.0 для пустого/битого) —
    вторичный ключ сортировки по «Тип»."""
    try:
        return datetime.fromisoformat(
            (value or "").replace("Z", "+00:00")).timestamp()
    except (ValueError, TypeError):
        return 0.0


def _fmt_tokens(n: int) -> str:
    """р43 (A): сокращение токенов для узкой колонки: 911520 -> 912K.
    2.29b (проверка 7.3): буквы — из текстов ТЕКУЩЕГО языка
    (fmt_unit_k/fmt_unit_m — те же единицы, что в экспорте:
    русский — «К/М»; пустое значение печатается пустым)."""
    if not isinstance(n, int) or n < 0:
        return ""
    rows = labels.rows(i18n.current_lang())
    if n < 1000:
        return str(n)
    if n < 1_000_000:
        return f"{round(n / 1000)}{rows['fmt_unit_k']}"
    return f"{n / 1_000_000:.1f}{rows['fmt_unit_m']}"


class TableMixin:
    """Миксин таблицы: _update_headings/_on_heading_click (сортировка
    по заголовкам), _group_and_sort (проекты группами), _apply_filter
    (перерисовка по поиску и скрытым), _on_tree_click/_on_row_click/
    _set_checked/_select_all_visible/_clear_all_visible (☑; WT18 —
    флаг «выбор чата», Shift-диапазон, теги цвета), _fit_columns
    (ширина «Чата»); WT17 (2.25b): _recompute_widths/_pick_widths —
    два массива ширин «заморозки» (не скрытые / все), пересчёт при
    обновлении списка, выбор по чекбоксу скрытых; при поиске — замер
    по показанным (_measure_columns). Виджеты self.tree/self.search_var/
    self.show_hidden_var и состояние self.rows/self.checked/
    self.visible_ids/self._sort_col/self._sort_desc — создаются в App."""

    def _update_headings(self) -> None:
        """Заголовки сортируемых колонок: подпись по языку, у активной
        колонки — стрелка направления («↓» по убыванию, «↑» по возрастанию)."""
        for name, key in COLUMNS:
            if name not in SORTABLE:
                continue
            text = tr(key)
            if name == self._sort_col:
                text += " ↓" if self._sort_desc else " ↑"
            self.tree.heading(name, text=text)

    def _on_heading_click(self, column: str) -> None:
        """Сортировка кликом по заголовку: та же колонка — сменить
        направление; новая — направление по умолчанию. Затем заголовки
        и список перерисовываются."""
        if self._sort_col == column:
            self._sort_desc = not self._sort_desc
        else:
            self._sort_col = column
            # названия/проекты/тип — А→Я, остальное — по убыванию
            self._sort_desc = column not in ("title", "project", "type")
        self._update_headings()
        self._apply_filter()

    def _group_and_sort(self, rows: list[dict]) -> Iterator[tuple[dict, str]]:
        """Группировка по проектам (раунд 24): чаты одного проекта идут
        подряд, внутри проекта — по активному правилу; «топовый» чат
        проекта передаёт ему свои параметры, и проекты сортируются вместе
        с одиночными чатами по этим параметрам. Одиночный чат (без
        проекта) — группа из одного. Возвращает пары (row, текст графы
        «Проект»: имя на верхней строке блока, «+++» — продолжение,
        пусто — вне проекта)."""
        project_chats: dict[str, list[dict]] = {}
        singles: list[dict] = []
        for row in rows:
            project = row.get("project") or ""
            if project:
                project_chats.setdefault(project, []).append(row)
            else:
                singles.append(row)

        def chat_key(row: dict) -> tuple:
            """Ключ сортировки строки по текущей колонке: «Название» —
            без регистра; «Проект» — имя проекта + название чата;
            «Тип» — тип (пустой — как последняя литера алфавита) с
            обратным вторичным ключом даты; «Запросов»/«Токенов» — число
            (мусор — 0); прочие — ISO-время «*_at» (updated/created)."""
            column = self._sort_col
            if column == "title":
                return (row.get("title") or "").casefold()
            if column == "project":
                # раунд 28: по имени проекта; внутри проекта и у одиночных
                # — вторичный ключ по названию чата
                return ((row.get("project") or "").casefold(),
                        (row.get("title") or "").casefold())
            if column == "type":
                # р49: отсутствие типа (обычный чат) — КАК ПОСЛЕДНЯЯ
                # литера алфавита (прежде пустое шло первым, обычные чаты
                # вставали выше arch); одинаковый тип — по дате обновления
                # как «по умолчанию» (свежие сверху). Вторичный ключ
                # отрицательный: при том же reverse-флаге даёт ↓
                return ((row.get("type") or "\uffff"),
                        -_iso_ts(row.get("updated_at")))
            if column in ("requests", "tokens"):
                try:
                    return int(row.get(column) or 0)
                except (TypeError, ValueError):
                    return 0
            return row.get(f"{column}_at") or ""  # updated_at / created_at (ISO)

        groups: list[tuple[str, list[dict]]] = (
            [(p, chats) for p, chats in project_chats.items()]
            + [("", [chat]) for chat in singles])

        def group_key(group: tuple[str, list[dict]]) -> tuple:
            """Ключ сортировки группы: ключ лучшей её строки (по текущей
            колонке) + имя тай-брейка — проект или название лучшего
            чата (без регистра)."""
            project, chats = group
            top = sorted(chats, key=chat_key, reverse=self._sort_desc)[0]
            # тай-брейк при равных параметрах — по имени (проекта или чата)
            name = project or (top.get("title") or "")
            return (chat_key(top), name.casefold())

        more = tr("col_project_more")
        for project, chats in sorted(groups, key=group_key,
                                     reverse=self._sort_desc):
            chats = sorted(chats, key=chat_key, reverse=self._sort_desc)
            for index, row in enumerate(chats):
                yield row, (project if project and index == 0 else
                            (more if project else ""))

    def _apply_filter(self, *_args: object) -> None:
        """Перерисовка таблицы по поиску и чекбоксу скрытых: остаются
        строки с подстрокой в названии (без регистра); скрытые чаты —
        только с включённым чекбоксом. Порядок — _group_and_sort
        (проекты идут группами). Метка ☑/☐ — по self.checked; тег строки
        по сочетанию «выбран/скрытый» (WT18): выбранный — sel
        (светло-голубой), скрытый выбранный — sel_svc (темнее), скрытый
        невыбранный — svc (серый), невыбранный обычный — без окраски;
        здесь же сбрасывается флаг «выбор чата» (WT18: сортировка,
        поиск, обновление списка). Токены — сокращённо (_fmt_tokens).
        self.visible_ids — id только показанных строк: по ним действуют
        «Выбрать всё»/«Снять выбор» и Shift-диапазон."""
        needle = self.search_var.get().strip().casefold()
        # WT18 (решение владельца 3): сортировка, поиск и обновление
        # списка идут через _apply_filter — флаг «выбор чата» сбрасывается
        self._select_flag = False
        self._select_numstr = None
        self.tree.delete(*self.tree.get_children())
        self.visible_ids = []
        show_hidden = self.show_hidden_var.get()
        rows = [row for row in self.rows
                if (not needle or needle in (row.get("title") or "").casefold())
                and (show_hidden or not row.get("hidden"))]
        # 2.35rc (bug77): источник плана невидимых литер — (ширина текста,
        # число литер) каждой показанной ячейки, шрифтом таблицы (кэш по
        # тексту — тот же, что у замеров); сам план строится при первом
        # расширении списка (_hidden_plan) и сбрасывается каждой
        # перерисовкой: данные, поиск, чекбокс скрытых, язык
        fit_names = [name for name, _key in COLUMNS if name != "check"]
        fit_cell, _fit_head = self._tree_fonts()
        cache = getattr(self, "_px_cache", None)
        if cache is None:
            cache = self._px_cache = {}
        src: dict[str, list[tuple[int, int]]] = {name: [] for name in fit_names}
        for row, project_display in self._group_and_sort(rows):
            dialog_id = row["id"]
            self.visible_ids.append(dialog_id)
            checked = dialog_id in self.checked
            mark = CHECK_ON if checked else CHECK_OFF
            hidden = bool(row.get("hidden"))
            # р37/WT18: скрытые невыбранные — тег svc (серый фон);
            # выбранные — светло-голубой (скрытые выбранные — темнее)
            if checked:
                tags = ("sel_svc",) if hidden else ("sel",)
            elif hidden:
                tags = ("svc",)
            else:
                tags = ()
            tokens = row.get("tokens")
            values = (mark, project_display,
                      row.get("title") or "",
                      row.get("type") or "",
                      row.get("requests", 0),
                      _fmt_tokens(tokens) if tokens else "",
                      row.get("updated_local", ""),
                      row.get("created_local", ""))
            for name, value in zip(fit_names, values[1:]):
                text = str(value or "")
                if text:
                    px = cache.get(text)
                    if px is None:
                        px = cache[text] = fit_cell.measure(text)
                    src[name].append((px, len(text)))
            self.tree.insert("", "end", iid=dialog_id, tags=tags,
                             values=values)
        self._plan_src = src      # 2.35rc (bug77): новый список — план заново
        self._plan = None
        if needle:
            # WT17 (решение владельца 1): при поиске «заморозка» — по
            # показанным строкам, как прежде; проход остаётся только тут
            self._measure_columns()
        else:
            # WT17: без поиска прохода по строкам нет — активный массив
            # ширин выбирается по чекбоксу скрытых
            self._pick_widths(show_hidden)

    def _on_tree_click(self, event: tk.Event) -> str | None:
        """Я8/WT18: клик в окне чатов — клик по строке выбора чата или
        сброс флага «выбор чата» (клик мимо строк — любой клик мышью
        без выбора чата сбрасывает флаг, решение владельца). 2.36rc
        (bug80): нажатие на границу столбцов в заголовке — начало тяги
        границы, «break» (классовая тяга ttk не запускается)."""
        if self._col_drag_begin(event):
            return "break"
        self._on_row_click(self.tree.identify_row(event.y),
                           shift=bool(event.state & 0x0001))
        return None

    # ------------------------------------ 2.36rc (bug80): тяга границы

    def _col_drag_begin(self, event: tk.Event) -> bool:
        """Нажатие мышью в таблице: на границе столбцов (полоса «separator»
        — ±3 px у правого края заголовка) — запомнить границу и стартовые
        ширины, вернуть True. Вызов возвращает «break»: классовая тяга
        ttk::treeview не запускается — она меняет ОДИН столбец слева от
        границы и уводит правый край последнего столбца с края окна.
        Правее последнего столбца границы для тяги нет (край окна):
        запоминается, но ничего не меняет."""
        drag = None
        x = getattr(event, "x", -1)
        if self.tree.identify_region(x, event.y) == "separator":
            column = self.tree.identify_column(x)      # «#N»
            names = [name for name, _key in COLUMNS]
            if column.startswith("#") and column[1:].isdigit():
                drag = {
                    "names": names,
                    # «#N» — столбец слева от границы; №1 — первый показанный
                    "index": int(column[1:]) - 1,
                    "widths": {name: self.tree.column(name)["width"]
                               for name in names},
                    "mins": {name: self.tree.column(name)["minwidth"]
                             for name in names},
                    "x": x,
                }
        self._col_drag = drag
        return drag is not None

    def _col_drag_motion(self, event: tk.Event) -> str | None:
        """Тяга границы столбцов (2.36rc, bug80): ширины — по сдвигу мыши
        (colwidth.drag_widths); сумма ширин не меняется — правая граница
        последнего столбца на месте. 2.38rc (bug81): если соседний столбец
        уже минимальной ширины, сжимаются следующие за ним — поэтому в
        таблицу пишутся все столбцы, чья ширина изменилась, а не только
        два у границы. «break» — классовая тяга ttk не запускалась и не
        нужна."""
        drag = getattr(self, "_col_drag", None)
        if not drag:
            return None
        index = drag["index"]
        if 0 <= index < len(drag["names"]) - 1:
            new = drag_widths(drag["names"], drag["widths"], index,
                              event.x - drag["x"], drag["mins"])
            for name in drag["names"]:
                if self.tree.column(name)["width"] != new[name]:
                    self.tree.column(name, width=new[name])
        return "break"

    def _col_drag_end(self, event: tk.Event) -> str | None:
        """Отпускание границы (2.36rc, bug80): конец тяги, ширины — в
        настройки (_persist); «break» — классовый отпуск ttk::treeview
        не нужен (его тяга не запускалась). Не тянули — None: классовая
        привязка работает как прежде (щелчок по заголовку — сортировка)."""
        if getattr(self, "_col_drag", None) is None:
            return None
        self._col_drag = None
        self._persist()
        return "break"

    def _on_row_click(self, iid: str | None, shift: bool = False) -> None:
        """WT18 (2.25b), клик выбора чата: ☑ строки переключается;
        подсветки последней щёлкнутой строки нет — выбранные видны
        цветом (тег sel/sel_svc, решение владельца). Флаг
        self._select_flag «выбор чата» поднимается только кликом выбора
        (запоминается щёлкнутая строка — self._select_numstr, numstr
        владельца); клик без выбора чата (снятие выбора, мимо строк)
        флаг сбрасывает. 2.29b (bug32, решение владельца 03.12.2026 —
        прежнее «диапазон заменяет выбор» отменено): Shift-клик при
        поднятом флаге отмечает/снимает ДИАПАЗОН от якоря до новой
        строки — диапазон получает НОВОЕ состояние щёлкнутой строки
        (была не отмечена — отмечается, была отмечена — снимается) и
        добавляется к прежним отметкам: чаты вне диапазона, включая
        скрытые, своего состояния не меняют. Якоря в видимом списке нет
        — обычный щелчок по одной строке. Кнопки «Выбрать всё»/«Снять
        выбор» флаг не поднимают и не сбрасывают — работают как прежде.
        2.32b (bug57, решение владельца 11.12.2026): Shift-клик НИКОГДА
        не снимает отметок — ОТМЕЧАЮТСЯ все строки от последней
        щёлкнутой (где был предыдущий клик) до новой, включая обе,
        независимо от того, была ли последняя сама отмечена; Shift
        на последней строке нажимать не обязательно. После Shift-клика
        последней щёлкнутой становится новая строка. Якоря в видимом
        списке нет — обычный щелчок по одной строке (переключение).
        Если новой строкой оказалась сама последняя щёлкнутая (отметили
        первую и последнюю обычными кликами, затем Shift по последней —
        случай владельца), одиночной строки для диапазона мало:
        берётся ближайшая отмеченная строка списка, и отмечается всё
        между ними. 2.33b (bug67, решение владельца 12.12.2026): началом
        диапазона — чат с курсором (тёмно-синяя полоса дерева): курсор
        бывает и на невыбранном чате (повторный клик по нему снимает
        отметку, стрелки двигают его без клика), и тогда прежний якорь
        «последняя щёлкнутая» отмечал один чат. Курсора в видимом
        списке нет — диапазон от последней щёлкнутой (bug57); нет и
        её — обычный щелчок по одной строке (переключение)."""
        if not iid:
            self._select_flag = False
            self._select_numstr = None
            return
        if shift:
            # курсор дерева читается до классовой привязки клика —
            # выделение здесь ещё прежнее (курсор до клика); в самотесте
            # клики идут напрямую, выделение пусто — как прежде, якорь
            # «последняя щёлкнутая»
            sel = self.tree.selection()
            anchor = sel[0] if len(sel) == 1 else self._select_numstr
            if anchor in self.visible_ids:
                lo = self.visible_ids.index(anchor)
                hi = self.visible_ids.index(iid)
                if lo == hi:
                    marked = [k for k, d in enumerate(self.visible_ids)
                              if d in self.checked and k != lo]
                    if marked:
                        near = min(marked, key=lambda k: (abs(k - lo), k))
                        lo, hi = min(lo, near), max(lo, near)
                if lo > hi:
                    lo, hi = hi, lo
                for dialog_id in self.visible_ids[lo:hi + 1]:
                    self._set_checked(dialog_id, True)
                selecting = True
            else:
                selecting = iid not in self.checked
                self._set_checked(iid, selecting)
        else:
            selecting = iid not in self.checked
            self._set_checked(iid, selecting)
        if selecting:
            self._select_flag = True
            self._select_numstr = iid
        else:
            self._select_flag = False
            self._select_numstr = None
        return None

    def _set_checked(self, dialog_id: str, on: bool) -> None:
        """☑/☐ одного чата: множество self.checked и метка в его строке
        таблицы (если строка сейчас показана); WT18 — тег цвета по
        сочетанию «выбран/скрытый» (sel / sel_svc / svc / без окраски)."""
        if on:
            self.checked.add(dialog_id)
        else:
            self.checked.discard(dialog_id)
        if self.tree.exists(dialog_id):
            values = list(self.tree.item(dialog_id, "values"))
            values[0] = CHECK_ON if on else CHECK_OFF
            hidden = bool((getattr(self, "rows_by_id", None) or {})
                          .get(dialog_id, {}).get("hidden"))
            if on:
                tags = ("sel_svc",) if hidden else ("sel",)
            elif hidden:
                tags = ("svc",)
            else:
                tags = ()
            self.tree.item(dialog_id, values=values, tags=tags)

    def _select_all_visible(self) -> None:
        """☑ всем показанным чатам (self.visible_ids)."""
        for dialog_id in self.visible_ids:
            self._set_checked(dialog_id, True)

    def _clear_all_visible(self) -> None:
        """☐ всем показанным чатам (self.visible_ids)."""
        for dialog_id in self.visible_ids:
            self._set_checked(dialog_id, False)

    # ---------------------------------------------- S1 (шаг 3): ширины

    def _tree_fonts(self) -> tuple[tkfont.Font, tkfont.Font]:
        """Шрифты таблицы (ячейки) и её заголовков — по стилю ttk; один
        tkfont.Font на вызов (Tk кэширует замеры по имени шрифта)."""
        style = ttk.Style()
        cell = tkfont.Font(font=style.lookup("Treeview", "font")
                           or "TkDefaultFont")
        head = tkfont.Font(font=style.lookup("Treeview.Heading", "font")
                           or "TkDefaultFont")
        return cell, head

    def _measure_columns(self) -> None:
        """S1 (шаг 3): нужная ширина столбца — максимум ширины текста
        (шрифтом таблицы) по заголовку и всем ячейкам показанных строк,
        одним проходом; ширина строки кэшируется по тексту (даты,
        проекты, типы повторяются). К замеру +8 пикселей на поля ячейки.
        Результат — self._needed: {столбец: пиксели}; им пользуется
        заморозка _fit_columns (насыщенный столбец — ширина ≥ нужной)."""
        names = [name for name, _key in COLUMNS if name != "check"]
        cell, head = self._tree_fonts()
        cache = getattr(self, "_px_cache", None)
        if cache is None:
            cache = self._px_cache = {}
        needed = {}
        for name, key in COLUMNS:
            if name == "check":
                continue
            text = self.tree.heading(name, "text") or (tr(key) if key else "")
            needed[name] = head.measure(text) + 8
        for iid in self.tree.get_children(""):
            values = self.tree.item(iid, "values")
            for (name, _key), value in zip(COLUMNS, values):
                if name == "check":
                    continue
                text = str(value or "")
                width = cache.get(text)
                if width is None:
                    width = cache[text] = cell.measure(text)
                width += 8
                if width > needed[name]:
                    needed[name] = width
        self._needed = needed

    def _needed_from_rows(self, include_hidden: bool) -> dict:
        """WT17 (2.25b): массив ширин «заморозки» по списку чатов
        self.rows — БЕЗ прохода по дереву. Заголовки + все ячейки, как их
        печатает _apply_filter (токены сокращённо, дата локальная);
        графа «☑» фиксированная и не меряется. include_hidden False —
        только не скрытые чаты (array[0][] владельца), True — все
        включая скрытые (array[1][]). Отображаемое имя проекта —
        полное: в таблице оно печатается на верхней строке блока
        проекта, «+++» короче; максимум по строкам совпадает с проходом
        по дереву."""
        names = [name for name, _key in COLUMNS if name != "check"]
        cell, head = self._tree_fonts()
        cache = getattr(self, "_px_cache", None)
        if cache is None:
            cache = self._px_cache = {}
        needed = {}
        for name, key in COLUMNS:
            if name == "check":
                continue
            text = self.tree.heading(name, "text") or (tr(key) if key else "")
            needed[name] = head.measure(text) + 8
        for row in self.rows:
            if not include_hidden and row.get("hidden"):
                continue
            tokens = row.get("tokens")
            values = (row.get("project") or "", row.get("title") or "",
                      row.get("type") or "", row.get("requests", 0),
                      _fmt_tokens(tokens) if tokens else "",
                      row.get("updated_local", ""),
                      row.get("created_local", ""))
            for name, value in zip(names, values):
                text = str(value or "")
                width = cache.get(text)
                if width is None:
                    width = cache[text] = cell.measure(text)
                width += 8
                if width > needed[name]:
                    needed[name] = width
        return needed

    def _recompute_widths(self) -> None:
        """WT17 (2.25b), алгоритм владельца: ОБА массива ширин
        «заморозки» пересчитываются при каждом обновлении списка
        («Обновить SQL базу», смена базы, старт) — _apply_filter видит
        новый объект self.rows. array[0][] = self._needed_vis (не
        скрытые), array[1][] = self._needed_all (включая скрытые);
        активный массив выбирает _pick_widths по чекбоксу скрытых.
        Кэш ширины текста остаётся."""
        self._needed_vis = self._needed_from_rows(False)
        self._needed_all = self._needed_from_rows(True)
        self._widths_rows = self.rows

    def _pick_widths(self, show_hidden: bool) -> None:
        """WT17 (2.25b): активный массив ширин «заморозки» — БЕЗ прохода
        по строкам. Чекбокс скрытых включён — array[1][] (все чаты,
        self._needed_all), выключен — array[0][] (не скрытые,
        self._needed_vis). Ширина заголовков в активной копии
        обновляется по текущим надписям (язык, стрелка сортировки) —
        заголовки не строки таблицы."""
        if getattr(self, "_widths_rows", None) is not self.rows:
            self._recompute_widths()
        needed = dict(self._needed_all if show_hidden else self._needed_vis)
        _cell, head = self._tree_fonts()
        for name, key in COLUMNS:
            if name == "check":
                continue
            text = self.tree.heading(name, "text") or (tr(key) if key else "")
            width = head.measure(text) + 8
            if width > needed.get(name, 0):
                needed[name] = width
        self._needed = needed

    def _hidden_plan(self) -> dict[str, list[list[float]]]:
        """План невидимых литер — по столбцу границы литер каждой
        показанной строки (colwidth.make_cells; 2.35rc — общий список на
        столбец, 2.36rc — по строкам: число невидимых литер столбца
        считается по самой обрезанной строке). Источник собирает
        _apply_filter при перерисовке — данные, поиск, чекбокс скрытых,
        язык. Строится один раз на список — при первом расширении; кэш
        ширин текста (_px_cache) общий с замерами: шрифт таблицы за сеанс
        не меняется, тексты дат и названий — данные строк."""
        plan = getattr(self, "_plan", None)
        if plan is None:
            plan = self._plan = make_cells(getattr(self, "_plan_src", None)
                                           or {})
        return plan

    def _saved_widths(self) -> dict[str, int] | None:
        """2.36rc (bug80): ширины столбцов из настроек (ключ
        column_widths; colwidth.valid_saved) — или None: сохранённых нет,
        в файле чужой набор столбцов или мусор — старт по ширинам по
        умолчанию."""
        return valid_saved(getattr(self, "cfg", {}).get("column_widths"),
                           [name for name, _key in COLUMNS], tree_drag_mins())

    def _column_widths(self) -> dict[str, int]:
        """Ширины столбцов для настроек (2.36rc, bug80): как стоят в
        таблице. Таблица ещё не расставлена (стартовый запуск с
        запрошенных минимумов, _fit_width не задан) — прежние
        сохранённые, чтобы минимумы не вытеснили ширины владельца."""
        if getattr(self, "_fit_width", None):
            return {name: self.tree.column(name)["width"]
                    for name, _key in COLUMNS}
        saved = getattr(self, "cfg", {}).get("column_widths")
        return dict(saved) if isinstance(saved, dict) else {}

    def _fit_columns(self, width: int | None = None) -> None:
        """2.29b (bug33): столбцы всегда занимают всю ширину таблицы —
        пустого места справа и горизонтальной прокрутки нет (решение
        владельца 04.12.2026: заморозка насыщенных столбцов WT17
        отменена).

        Правила:
        - старт без сохранённых ширин (первый запуск): нынешние ширины
          по умолчанию (TREE_DEFAULT_WIDTHS) пропорционально под ширину
          таблицы; округлительная разница — последнему столбцу, как при
          сжатии (2.30b, WT26: прежде на старте не поправлялась; с
          четвёртым столбцом матрицы опций таблица на некоторых ширинах
          окна начиналась суммой на 1 px шире себя);
        - старт с сохранёнными ширинами (2.36rc, bug80): ширины из
          настроек, подогнанные под таблицу тем же правилом, что и тяга
          окна (colwidth.fit_widths): окно уже — пропорционально сжаты,
          шире — добавка по невидимым литерам;
        - ширина таблицы УВЕЛИЧИЛАСЬ — 2.35rc (bug77, алгоритм
          владельца): добавленная ширина идёт по одной литере в столбец
          с наибольшим числом невидимых литер (2.36rc: число — по самой
          обрезанной строке столбца), столбец выбирается заново на каждую
          литеру; когда во всех столбцах всё видно — остаток
          пропорционально текущим ширинам (colwidth.grow_widths; план
          литер — _hidden_plan);
        - ширина таблицы УМЕНЬШИЛАСЬ — все столбцы на один коэффициент
          (пропорции ширин сохраняются; невидимые литеры не считаются),
          не меньше TREE_MIN_WIDTH; округлительная разница — последнему
          столбцу, чтобы сумма равнялась ширине;
        - тяга границы столбцов (_col_drag_*) и пропорциональная подгонка
          суммы ширин не меняют: «☑» — своей ширины (36, если границу
          справа от неё не тянули), остальные делят остальное."""
        if getattr(self, "_resize_skip_fit", False):
            return  # р55: тяга за кант — колонки после отпускания
        if width is None:
            width = self.tree.winfo_width()
        if width <= 1:
            return  # окно ещё не отрисовано
        names = [name for name, _key in COLUMNS if name != "check"]
        fit_width = getattr(self, "_fit_width", None)
        if not fit_width:
            saved = self._saved_widths()
            if saved is None:
                # старт: дефолты пропорционально под ширину таблицы
                rest = max(width - TREE_DEFAULT_WIDTHS["check"], 1)
                new_widths = scale_widths(names, TREE_DEFAULT_WIDTHS, rest,
                                          TREE_MIN_WIDTH)
                for name in names:
                    self.tree.column(name, width=new_widths[name])
                self._fit_width = width
                return
            # 2.36rc (bug80): старт с сохранёнными ширинами — та же
            # подгонка, что при тяге окна (ниже); база — их сумма
            for name, _key in COLUMNS:
                self.tree.column(name, width=saved[name])
            fit_width = sum(saved.values())
        if width == fit_width:
            return  # ручные правки ширин не трогаем (пересчёта не было)
        old_widths = {name: self.tree.column(name)["width"] for name in names}
        rest_new = max(width - self.tree.column("check")["width"], 1)
        new_widths = fit_widths(names, old_widths, rest_new,
                                self._hidden_plan(), TREE_MIN_WIDTH)
        for name in names:
            self.tree.column(name, width=new_widths[name])
        self._fit_width = width

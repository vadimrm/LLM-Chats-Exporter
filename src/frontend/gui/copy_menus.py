# -*- coding: utf-8 -*-
"""Копирование текста из GUI (фаза G, раунд 2.08b): правый клик по
любому элементу — меню «Копировать текст: …» (р75–р80), меню полей
ввода (р71/р81), копирование статуса по Ctrl+C (р71/р77). Методы
переехали из app.py дословно (код 2.07b); класс App наследует
CopyMenusMixin, поверхность имён стережёт tests/test_structure
(APP_BASELINE)."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from i18n import tr


class CopyMenusMixin:
    """Миксин копирования: единое меню правого клика (bind_all в
    App.__init__), меню полей ввода (биндится на конкретные Entry/
    Spinbox в _build) и копирование статус-строки. Виджеты окна берутся
    у self.root/self.tree — создаются в App.__init__/_build."""

    def _any_text_menu(self, event: tk.Event) -> str:
        """р75 (владелец): правый клик по ЛЮБОМУ элементу GUI — меню
        «Копировать текст: …» (этот элемент) и «Копировать все надписи
        окна». Поля ввода и статус сюда не попадают — их собственные
        биндинги срабатывают раньше и прерывают обработку."""
        widget = event.widget
        text = self._widget_text(widget)
        menu = tk.Menu(self.root, tearoff=0)
        if not text and isinstance(widget, ttk.Treeview):
            # р79 (владелец): клик на ЗАГОЛОВКЕ таблицы — два пункта:
            # копировать заголовок колонки и «заголовок + список чатов»
            if widget.identify_region(event.x, event.y) == "heading":
                # р80 (владелец): копируются заголовки ВСЕХ колонок,
                # а не только той, на которой кликнули
                heading = self._tree_headings_text(widget)
                menu.add_command(
                    label=tr("m_copy_item", text=heading),
                    command=lambda: self._to_clipboard(heading))
                menu.add_command(
                    label=tr("m_copy_chatlist"),
                    command=lambda: self._to_clipboard(
                        self._chat_list_text()))
                menu.tk_popup(event.x_root, event.y_root)
                return "break"
            # р78: текст СТРОКИ ПОД КЛИКОМ (не синего выделения);
            # клик мимо строк → пусто → меню заголовка окна
            text = self._tree_row_text(widget, event.y)
        if text:
            short = text if len(text) <= 40 else text[:40] + "…"
            menu.add_command(label=tr("m_copy_item", text=short),
                             command=lambda: self._to_clipboard(text))
        else:
            # р77 (владелец): клик вне элементов GUI — заголовок окна
            title = self.root.title()
            short = title if len(title) <= 40 else title[:40] + "…"
            menu.add_command(label=tr("m_copy_title", text=short),
                             command=lambda: self._to_clipboard(title))
        menu.tk_popup(event.x_root, event.y_root)
        return "break"

    def _tree_headings_text(self, tree: ttk.Treeview) -> str:
        """р80: заголовки ВСЕХ колонок таблицы через « | »."""
        return " | ".join(
            tree.heading(column, "text")
            for column in (tree["columns"] or ())
            if tree.heading(column, "text"))

    def _chat_list_text(self) -> str:
        """р79 (владелец): шапка всех колонок + все чаты, выведенные в
        окне (текущий фильтр), СКРЫТЫЕ не включаются — текстом, как
        таблица: колонки через « | », чаты построчно."""
        tree = self.tree
        lines = [self._tree_headings_text(tree)]
        for iid in tree.get_children(""):
            row = self.rows_by_id.get(iid) or {}
            if row.get("hidden"):
                continue  # скрытые чаты не копируем (владелец)
            values = [str(v) for v in tree.item(iid, "values") if v]
            if values:
                lines.append(" | ".join(values))
        return "\n".join(lines)

    def _tree_row_text(self, tree: ttk.Treeview, y: int) -> str:
        """р78: строка таблицы под координатой клика — все колонки через
        « | »; мимо строк (заголовок/пустая зона) — пусто."""
        row = tree.identify_row(y)
        if not row:
            return ""
        return " | ".join(
            str(v) for v in tree.item(row, "values") if v)

    def _widget_text(self, widget: tk.Widget) -> str:
        """р75: текст виджета (подписи/кнопки/чекбоксы), если есть."""
        try:
            value = widget.cget("text")
        except tk.TclError:
            return ""
        return str(value or "").strip()

    def _to_clipboard(self, text: str) -> None:
        """Положить текст в буфер обмена (пустой текст — ничего)."""
        if text:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)

    def _entry_copy_cut(self, widget: ttk.Entry, cut: bool) -> None:
        """р81 (п.6): Копировать/Вырезать в поле ввода — с выделением
        только выделенное (как прежде), БЕЗ выделения — весь текст поля
        (прежде пункты были недоступны). Вырезать — только editable."""
        try:
            has_sel = widget.selection_present()
            editable = str(widget.cget("state")) == "normal"
        except (tk.TclError, AttributeError):
            return
        if has_sel:
            widget.event_generate("<<Cut>>" if cut else "<<Copy>>")
            widget.focus_set()
            return
        text = widget.get()
        if not text:
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        if cut and editable:
            widget.delete(0, "end")
        widget.focus_set()

    def _entry_menu(self, event: tk.Event) -> str:
        """р71 (владелец): правая кнопка в любом поле ввода — меню
        Копировать/Вставить/Выделить всё (Ctrl+C в полях и так работает,
        меню делает это очевидным; readonly-поля — только копирование).
        р81 (п.6): Копировать/Вырезать доступны и без выделения —
        действуют на весь текст поля (см. _entry_copy_cut)."""
        widget = event.widget
        menu = tk.Menu(self.root, tearoff=0)
        try:
            editable = str(widget.cget("state")) == "normal"
        except (tk.TclError, AttributeError):
            editable = False

        def run(what: str) -> None:
            widget.event_generate(what)
            widget.focus_set()

        menu.add_command(label=tr("m_copy"),
                         command=lambda: self._entry_copy_cut(widget, False))
        if editable:
            menu.add_command(label=tr("m_paste"),
                             command=lambda: run("<<Paste>>"))
            menu.add_command(label=tr("m_cut"),
                             command=lambda: self._entry_copy_cut(widget, True))
        menu.add_command(
            label=tr("m_select_all"),
            command=lambda: (widget.focus_set(),
                             widget.selection_range(0, "end")))
        menu.tk_popup(event.x_root, event.y_root)
        return "break"

    def _copy_status(self, *_args: object) -> None:
        """Раунды 12–14: копировать текст статус-строки; пустой статус —
        копируется заголовок окна (с версией); р71 — и правой кнопкой."""
        try:
            focus = self.root.focus_get()
            if focus is not None and focus.selection_present():
                return  # в поле ввода есть выделение — Ctrl+C копирует его
        except (tk.TclError, AttributeError):
            pass
        text = self.status_lbl.cget("text") or self.root.title()
        if text:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)

    # --- 2.34b (замечания 1–2 владельца): хоткеи полей ввода ---
    # На русской раскладке привязки по keysym (наши <Control-c> и класс
    # Tk) не совпадают: у события keysym — кириллица. Диспетчер смотрит
    # keycode — виртуальный код клавиши, от раскладки не зависит
    # (пробник 15.12.2026: C=67, V=86, X=88, Z=90, A=65 — это же
    # С, М, Ч, Я, Ф); keysym — запасной путь, если keycode пуст.
    # undo у ttk-полей нет (пробник: unknown option -undo) — своя
    # история снимков (текст, курсор) перед печатанием/вставкой/вырезанием.

    _HOTKEY_KEYS = {67: "copy", 86: "paste", 88: "cut",
                    90: "undo", 65: "all"}
    _HOTKEY_SYMS = {"c": "copy", "v": "paste", "x": "cut", "z": "undo",
                    "a": "all", "cyrillic_es": "copy", "cyrillic_em": "paste",
                    "cyrillic_che": "cut", "cyrillic_ya": "undo",
                    "cyrillic_a": "all"}

    def _bind_entry_hotkeys(self, widget) -> None:
        """Повесить хоткеи и историю отмены на поле ввода (2.34b);
        вызывается из _build для поиска чата, пути базы, папки вывода
        и предела инструментов. Меню правой кнопки не трогается."""
        widget._hot_undo = []
        widget._hot_redo = []
        widget.bind("<Control-KeyPress>", self._entry_hotkey)
        widget.bind("<Key>", self._entry_hot_key)
        widget.bind("<<Paste>>", self._entry_hot_paste_cut)
        widget.bind("<<Cut>>", self._entry_hot_paste_cut)

    def _entry_hot_key(self, event) -> None:
        """<Key>: снимок перед одиночным символом (печатание, BackSpace,
        Delete); служебные клавиши (стрелки, модификаторы) историю не
        растят. Ничего не прерывает — символ вставляет класс Tk."""
        if len(event.char or "") == 1:
            self._entry_hot_push(event.widget)

    def _entry_hot_paste_cut(self, event) -> None:
        """<<Paste>>/<<Cut>> (в том числе от диспетчера и меню правой
        кнопки): снимок перед изменением; дальше вставляет класс Tk."""
        self._entry_hot_push(event.widget)

    def _entry_hot_push(self, widget) -> None:
        """Снимок (текст, курсор) в историю отмены; правки из var.set()
        историю не пополняют — отмена ведёт к последнему набору/вставке."""
        stack = getattr(widget, "_hot_undo", None)
        if stack is None:
            return
        try:
            state = (widget.get(), widget.index("insert"))
        except (tk.TclError, AttributeError):
            return
        stack.append(state)
        if len(stack) > 100:
            del stack[:50]
        redo = getattr(widget, "_hot_redo", None)
        if redo:
            redo.clear()

    def _entry_hot_undo(self, widget) -> None:
        """Ctrl+Z/Ctrl+Я: отмена последнего изменения (и вставки по
        Ctrl+V/Ctrl+М). История пуста — ничего не делает."""
        stack = getattr(widget, "_hot_undo", None)
        if not stack:
            return
        try:
            cur = (widget.get(), widget.index("insert"))
            text, pos = stack.pop()
            widget.delete(0, "end")
            if text:
                widget.insert(0, text)
            widget.icursor(min(pos, len(text)))
        except (tk.TclError, AttributeError):
            return
        widget._hot_redo.append(cur)

    def _entry_hotkey(self, event):
        """Диспетчер Ctrl+C/V/X/Z/A в поле ввода: выбор по keycode (см.
        комментарий выше). Ctrl+C без выделения копирует текст статуса
        (_copy_status, как прежде); прочие действия — штатные события
        класса (<<Copy>>/<<Paste>>/<<Cut>>). Любое обработанное — «break»,
        чтобы класс Tk и биндинг <Control-c> на окне не сработали дважды;
        незнакомая клавиша — None (обработка идёт как прежде)."""
        widget = event.widget
        action = self._HOTKEY_KEYS.get(int(getattr(event, "keycode", 0) or 0))
        if action is None:
            sym = (getattr(event, "keysym", "") or "").lower()
            action = self._HOTKEY_SYMS.get(sym)
        if action is None:
            return None
        if action == "copy":
            try:
                if widget.selection_present():
                    widget.event_generate("<<Copy>>")
                    return "break"
            except (tk.TclError, AttributeError):
                pass
            self._copy_status()
            return "break"
        try:
            # у ttk-полей серое состояние — флаг state(), не cget("state")
            # (пробник 15.12.2026: Spinbox cget даёт «normal» и в сером)
            editable = (str(widget.cget("state")) == "normal"
                        and "disabled" not in widget.state())
        except (tk.TclError, AttributeError):
            editable = False
        if not editable:
            return "break"
        if action == "paste":
            widget.event_generate("<<Paste>>")
        elif action == "cut":
            widget.event_generate("<<Cut>>")
        elif action == "undo":
            self._entry_hot_undo(widget)
        elif action == "all":
            widget.selection_range(0, "end")
        return "break"

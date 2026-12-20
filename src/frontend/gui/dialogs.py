# -*- coding: utf-8 -*-
"""Диалоги GUI (фаза G, раунд 2.08b): собственные окна вместо системных
messagebox — текст лежит в Text-виджете, выделяется и копируется
(р72). Методы переехали из app.py дословно (код 2.07b); класс App
наследует DialogsMixin, поверхность имён стережёт tests/test_structure
(APP_BASELINE)."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from gui.common import BRAND
from i18n import tr


class DialogsMixin:
    """Миксин диалогов: _dialog (модальное окно info/warn/error/ask),
    _build_dialog (построение без показа — им пользуются тесты) и
    _show_error_window (список ошибок серии с копируемым текстом,
    раунд 13). Виджеты окна берутся у self.root — они создаются в
    App.__init__/_build."""

    def _dialog(self, kind: str, text: str, yes_no: bool = False) -> bool:
        """р72 (владелец): собственные диалоги вместо messagebox — текст
        лежит в Text-виджете, ВЫДЕЛЯЕТСЯ и копируется (Ctrl+C / правая
        кнопка), в отличие от системных окон. kind: info/warn/error/ask;
        yes_no — кнопки Да/Нет (возврат bool), иначе ОК."""
        top, result, _tw = self._build_dialog(kind, text, yes_no)
        top.grab_set()
        top.wait_window(top)
        return bool(result["choice"])

    def _build_dialog(self, kind: str, text: str,
                      yes_no: bool) -> tuple[tk.Toplevel, dict[str, object],
                                             tk.Text]:
        """Построить окно диалога (без показа) — для _dialog и тестов.
        Возвращает (Toplevel, {'choice': …}, Text-виджет). 2.30b (bug30):
        аннотация обещала окно — исправлена на кортеж из трёх."""
        top = tk.Toplevel(self.root)
        top.title(BRAND)
        top.transient(self.root)
        top.resizable(False, False)
        icon = {"warn": "⚠", "error": "✖", "ask": "?"}.get(kind, "ℹ")
        box = tk.Frame(top, padx=16, pady=12)
        box.pack(fill="both", expand=True)
        row = tk.Frame(box)
        row.pack(fill="x")
        tk.Label(row, text=icon, font=("", 14, "bold"),
                 foreground={"error": "#b00020"}.get(kind, "#a05a00")
                 ).pack(side="left", padx=(0, 10))
        text_widget = tk.Text(row, width=52, height=min(10, max(2,
                          text.count("\n") + 1)), wrap="word", borderwidth=0,
                          background=top.cget("background"), font=("Segoe UI", 9))
        text_widget.insert("1.0", text)
        text_widget.configure(state="disabled")
        text_widget.pack(side="left", fill="both", expand=True)
        # выделение в disabled Text работает; Ctrl+C — класс Text; правый
        # клик — копировать всё (если нет выделения — весь текст)
        def copy_text(_event: tk.Event | None = None) -> None:
            """Копировать в буфер выделение окна текста; выделения нет —
            весь текст (правый клик по окну)."""
            try:
                sel = text_widget.get("sel.first", "sel.last")
            except tk.TclError:
                sel = text_widget.get("1.0", "end").strip()
            if sel:
                self.root.clipboard_clear()
                self.root.clipboard_append(sel)
        text_widget.bind("<Button-3>", lambda e: (copy_text(e), "break")[1])

        result = {"choice": None}

        def choose(value: object) -> None:
            """Запомнить выбор и закрыть диалог (обработчик кнопок)."""
            result["choice"] = value
            top.destroy()

        buttons = tk.Frame(box)
        buttons.pack(pady=(10, 0))
        if yes_no:
            mk = tk.Button(buttons, text=tr("dlg_yes"), width=10,
                           command=lambda: choose(1))
            mk.pack(side="left", padx=6)
            tk.Button(buttons, text=tr("dlg_no"), width=10,
                      command=lambda: choose(0)).pack(side="left", padx=6)
            mk.focus_set()
            top.bind("<Return>", lambda e: choose(1))
            top.bind("<Escape>", lambda e: choose(0))
        else:
            only = tk.Button(buttons, text=tr("dlg_ok"), width=10,
                             command=lambda: choose(1))
            only.pack()
            only.focus_set()
            top.bind("<Return>", lambda e: choose(1))
            top.bind("<Escape>", lambda e: choose(1))
        top.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width()
                                       - top.winfo_width()) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height()
                                       - top.winfo_height()) // 2
        top.geometry(f"+{max(0, x)}+{max(0, y)}")
        return top, result, text_widget

    def _show_error_window(self, title: str, text: str) -> None:
        """Раунд 13: окно ошибок с копируемым текстом (Text + Ctrl+C,
        кнопка «Копировать» — как в статус-строке)."""
        win = tk.Toplevel(self.root)
        win.title(title)
        win.transient(self.root)
        win.grab_set()
        box = tk.Text(win, wrap="word", width=72, height=12,
                      font=("Segoe UI", 9))
        box.insert("1.0", text)
        box.config(state="disabled")
        box.pack(fill="both", expand=True, padx=10, pady=(10, 6))
        buttons = ttk.Frame(win)
        buttons.pack(fill="x", padx=10, pady=(0, 10))

        def _copy_all() -> None:
            win.clipboard_clear()
            win.clipboard_append(text)

        ttk.Button(buttons, text=tr("m_copy"), command=_copy_all)\
            .pack(side="left")
        ttk.Button(buttons, text=tr("btn_close"), command=win.destroy)\
            .pack(side="right")
        win.bind("<Escape>", lambda *_e: win.destroy())

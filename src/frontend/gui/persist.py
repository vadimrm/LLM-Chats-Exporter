# -*- coding: utf-8 -*-
"""Сохранение состояния окна (фаза G продолжение, п.1.5 плана, 2.18b):
stash режимов, настройки ExportChat.cfg и протокол закрытия. Методы
переехали из app.py дословно (код 2.17b); класс App наследует
PersistMixin, поверхность имён стережёт tests/test_structure
(APP_BASELINE)."""

from __future__ import annotations

import config
from config import EXPORT_FORMATS  # 2.24b: html — в списке форматов окна
from i18n import settings_lang, tr


class PersistMixin:
    """Миксин сохранения состояния: stash режима перед переключением
    (_stash_state/_restore_state), запись настроек (_persist — вызывается
    из чекбоксов и финалов заданий) и закрытие окна (_on_close —
    подтверждение бежащей серии). Переключение режимов (_on_mode_change
    миксина modes) зовёт stash/restore; runner и переменные Tk создаёт
    App.__init__."""

    def _stash_state(self) -> None:
        """Убрать состояние текущего режима в stash перед переключением:
        строки, индекс, отметки, последний файл, поле базы."""
        self._mode_state[self._mode] = {
            "rows": self.rows,
            "rows_by_id": self.rows_by_id,
            "checked": set(self.checked),
            "last_file": self.last_file,
            "db": self.db_var.get(),
        }

    def _restore_state(self, state: dict) -> None:
        """Вернуть состояние режима из stash: строки, индекс, отметки,
        последний файл, поле базы (ключ «db» мог не сохраниться),
        перерисовать; ничего не отмечено — первый видимый."""
        self.rows = state["rows"]
        self.rows_by_id = state["rows_by_id"]
        self.checked = set(state["checked"])
        self.last_file = state["last_file"]
        if "db" in state:
            self.db_var.set(state["db"])
        self._apply_filter()
        if self.visible_ids and not any(d in self.checked for d in self.visible_ids):
            self._set_checked(self.visible_ids[0], True)

    def _persist(self, *_args: object) -> None:
        """Сохранить настройки в ExportChat.cfg: язык, форматы, матрица
        опций, лимит, один файл, скрытые чаты, режим, папка вывода, пути
        баз (чужой режим — прежнее значение), геометрия окна, 2.36rc
        (bug80) — ширины столбцов списка (column_widths, gui.table).
        persist_config=False (тесты) — не сохранять; каталог не пишется —
        молча (настройки не критичны)."""
        if not self.persist_config:
            return
        self.cfg.update({
            # 2.26b (bug24): в файле настроек язык хранится НОМЕРОМ файла
            # lang.N; 2.29b (bug36): settings_lang — номер из настроек,
            # меняется только ручным выбором: битый файл текущего номера
            # (окно на встроенном английском) выбор не переписывает
            "lang": settings_lang(),
            "export_formats": [fmt for fmt in EXPORT_FORMATS
                               if self.fmt_vars[fmt].get()],
            "options": {fmt: {key: var.get() for key, var in row.items()}
                        for fmt, row in self.opt_vars.items()},
            "tool_limit": self._tool_limit_int(),
            "single_file": self.single_var.get(),
            "show_subagents": self.show_hidden_var.get(),
            "last_mode": self._mode,  # р44 (v5): режим этой сессии
            "output_dir": self.output_var.get().strip(),
            "db_path_autoclaw": self.db_var.get().strip() if self._mode == "autoclaw"
                                else self.cfg.get("db_path_autoclaw", ""),
            "db_path_zcode": self.db_var.get().strip() if self._mode == "zcode"
                             else self.cfg.get("db_path_zcode", ""),
            "window_geometry": self.root.winfo_geometry(),
            "column_widths": self._column_widths(),  # 2.36rc (bug80)
        })
        try:
            config.save(self.cfg)
        except OSError:
            pass  # каталог конфига недоступен для записи — настройки не критичны

    def _on_close(self) -> None:
        """Закрытие окна: серия бежит — подтвердить («Нет» — остаться),
        задание отменить; сохранить конфиг и уничтожить окно."""
        if self.runner.busy():
            if not self._dialog(
                    "ask", tr("confirm_exit_title") + ": "
                    + tr("confirm_exit_msg"), yes_no=True):
                return
            self.runner.cancel()
        self._persist()
        self.root.destroy()

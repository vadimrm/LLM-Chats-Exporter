# -*- coding: utf-8 -*-
"""Обзор папок и базы (фаза G, раунд 2.08b): диалоги выбора папки
вывода и главного файла базы, открытие папки вывода с выделением
последнего файла. Методы переехали из app.py дословно (код 2.07b);
класс App наследует BrowserMixin, поверхность имён стережёт
tests/test_structure (APP_BASELINE)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from tkinter import filedialog

import config
import db_profiles
from gui.common import ERROR_FG, MODE_LABELS
from i18n import tr


class BrowserMixin:
    """Миксин обзора: _browse_output (папка вывода), _browse_db (главный
    файл базы режима — с немедленным импортом, р46/р47) и _open_folder
    (открыть папку вывода). Виджеты self.output_var/self.db_var/
    self.db_profiles/self.status_lbl — создаются в App."""

    def _browse_output(self) -> None:
        """Диалог выбора папки вывода; выбор персистится и снимает висящую
        в статусе ошибку «папки нет» (р81/р82). Начальная папка диалога —
        из поля, иначе папка exe (frozen) или папка по умолчанию."""
        # р63 (я5): несуществующий путь в поле — диалог открывается в
        # папке самого exe (на W8.1 Tk прежде уводил в «Документы»)
        current = (self.output_var.get() or "").strip()
        if current and Path(current).exists():
            initial = current
        elif getattr(sys, "frozen", False):
            initial = str(Path(sys.executable).resolve().parent)
        else:
            initial = str(config.default_output_dir())
        chosen = filedialog.askdirectory(
            parent=self.root, title=tr("dlg_pick_folder"), initialdir=initial)
        if chosen:
            self.output_var.set(chosen)
            self._persist()
            # р82 (п.3): выбрана корректная папка — снять ошибку р81,
            # если она висела в статусе после «Открыть папку экспорта»
            if self.status_lbl.cget("text") == tr("msg_bad_outdir"):
                self._set_status("")

    def _browse_db(self) -> None:
        """Диалог выбора главного файла базы режима (db.sqlite /
        runtime.sqlite из db_profiles; р65); путь персистится и сразу
        запускает импорт в локальную копию (р46/р47)."""
        # Раунд 17: диалог открывает папку из поля «SQL база» (файл → его
        # папка), а не «любую по выбору Windows» (жалоба с 8.1)
        # р75 (владелец, W8.1): путь из cfg существует → его папка;
        # НЕТ (другой компьютер) → папка самого exe, а не «какая попало»
        raw = self.db_var.get().strip()
        current = Path(raw) if raw else None
        if current and current.is_file():
            initial = current.parent
        elif getattr(sys, "frozen", False):
            initial = Path(sys.executable).resolve().parent
        else:
            initial = config.default_output_dir()
        # р65: в диалоге — ТОЛЬКО главное имя базы режима (db.sqlite /
        # runtime.sqlite из db_profiles); tasks-index и прочие .sqlite
        # не видны (владелец); вручную чужой файл отсечёт _start_import
        main_name = db_profiles.main_file_of(
            self.mode_var.get(), self.db_profiles)  # р67: v3
        chosen = filedialog.askopenfilename(
            parent=self.root, title=tr("dlg_pick_db"), initialdir=str(initial),
            filetypes=[(f"{MODE_LABELS[self.mode_var.get()]} {main_name}",
                        main_name)])
        if chosen:
            self.db_var.set(chosen)
            self._persist()
            # р46/р47 (решение владельца): путь найден — импорт сразу
            # (раньше только перечитывалась старая копия), без поиска
            # дополнительных путей
            self._refresh_db()

    def _open_folder(self) -> None:
        """Открыть папку вывода: с выделением последнего файла, если он
        внутри (раунд 13), иначе саму папку (os.startfile, раунд 16);
        несуществующий путь — честный статус вместо молчаливого падения
        (р81)."""
        out_dir = self._resolve_output_dir()
        # р81 (п.5): несуществующий путь (или файл вместо папки) — раньше
        # os.startfile молча падал; теперь честный статус и ничего не открываем
        if not out_dir.is_dir():
            self._set_status(tr("msg_bad_outdir"), ERROR_FG)
            return
        # раунд 13: файлы теперь в субпапках — выделять последний, если он
        # где-то внутри папки вывода
        if self.last_file is not None and self.last_file.exists() \
                and (self.last_file.parent == out_dir
                     or out_dir in self.last_file.parents):
            subprocess.Popen(["explorer", f"/select,{self.last_file}"])
        else:
            # раунд 16: os.startfile вместо explorer <путь> — без сюрпризов
            # аргументной строки explorer на 8.1 (первый запуск, пустой конфиг)
            os.startfile(str(out_dir))

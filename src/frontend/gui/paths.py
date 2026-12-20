# -*- coding: utf-8 -*-
"""Пути вывода (фаза G продолжение, п.1.5 плана, 2.18b): папка вывода,
субпапка чатов, локальная 2-я база. Методы переехали из app.py дословно
(код 2.17b); класс App наследует PathsMixin, поверхность имён стережёт
tests/test_structure (APP_BASELINE)."""

from __future__ import annotations

from pathlib import Path

import config
from gui.common import CHAT_SUBDIRS


class PathsMixin:
    """Миксин путей вывода — ОТДЕЛЬНЫЙ миксин (решение п.1.5-а по фактам
    использования, 2.18b): _resolve_output_dir нужен не только заданиям
    (JobsMixin: export_selected/_chat_output_dir), но и обзору папок
    (BrowserMixin: _open_folder). Переменную output_var и режим _mode
    создаёт App.__init__."""

    def _resolve_output_dir(self) -> Path:
        """Папка вывода из поля; пусто — папка по умолчанию (вернуть и
        записать в поле). Саму папку не создаёт — это в _chat_output_dir."""
        text = self.output_var.get().strip()
        if not text:
            text = str(config.default_output_dir())
            self.output_var.set(text)
        return Path(text)

    def _chat_output_dir(self) -> Path:
        """Раунд 13: чаты пишутся в субпапки «AutoClaw Chats»/«ZCode Chats»
        общей папки вывода (она же материнская для «… SQL»)."""
        target = self._resolve_output_dir() / CHAT_SUBDIRS[self._mode]
        target.mkdir(parents=True, exist_ok=True)
        return target

    def _index_db_path(self) -> str:
        """р46: 2-я база читается из ЛОКАЛЬНОЙ копии (ZCodeData)."""
        local = config.local_index_path()
        return str(local) if local.is_file() else ""

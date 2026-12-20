# -*- coding: utf-8 -*-
"""Статус-строка GUI (фаза G, раунд 2.08b): единственная точка смены
статуса и стартовые жёлтые ноты (р72/р73/р83; 2.30b, bug37 — в стартовой
ноте заметки о языковых файлах: видны сразу при старте, жёлтым).
Методы переехали из app.py дословно (код 2.07b); класс App наследует
StatusMixin, поверхность имён стережёт tests/test_structure (APP_BASELINE)."""

from __future__ import annotations

import config
from i18n import tr


class StatusMixin:
    """Миксин статус-строки: _set_status (текст и цвет), _startup_note
    (склейка стартовых нот через « · ») и _long_strings_note (р83).
    Виджет self.status_lbl создаётся в App._build; ноты считаются при
    старте в App.__init__."""

    def _set_status(self, text: str, color: str | None = None) -> None:
        """Единственная точка смены статус-строки: текст и цвет
        (None — чёрный; WARN_FG/ERROR_FG/OK_FG — константы модуля)."""
        self.status_lbl.config(text=text, foreground=color or "black")

    def _startup_note(self) -> str:
        """р83: стартовые жёлтые ноты одним текстом — ноты о языковых
        файлах (2.30b, bug37/bug38: битые и не читаемые из-за повторного
        номера — App._lang_notes, читаются заново при смене языка) +
        dbp-нота (р72/р73) + «Слишком длинные строки в файле: …» (р83),
        склеенные « · ». Пусто — пустая строка."""
        parts = [*self._lang_notes, self._dbp_note, self._long_note]
        return " · ".join(part for part in parts if part)

    def _long_strings_note(self) -> str:
        """р83 (п.2): жёлтая нота о сверхдлинных строках в конфигах
        (config.LONG_STRING_FILES заполняют config/i18n/db_profiles)."""
        files = ", ".join(dict.fromkeys(config.LONG_STRING_FILES))
        return tr("msg_long_strings", files=files) if files else ""

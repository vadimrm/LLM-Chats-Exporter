# -*- coding: utf-8 -*-
"""Импорт мастер-базы (фаза G, раунд 2.08b): стартовая проверка локальной
копии, вопрос импорта, резолв мастера (cfg → автопоиск db_profiles),
фоновый импорт через job_runner, «откат к самому началу» (р46/р65/р70),
автозаполнение поля базы (р17). Методы переехали из app.py дословно
(код 2.07b); класс App наследует ImportFlowMixin, поверхность имён
стережёт tests/test_structure (APP_BASELINE)."""

from __future__ import annotations

import os
from pathlib import Path

import config
import db_profiles
from gui.common import ERROR_FG, MODE_LABELS
from i18n import current_lang, tr


class ImportFlowMixin:
    """Миксин импорта: копии баз живут в папке вывода (AutoClaw SQL /
    ZCode SQL), мастер берётся из cfg или автопоиском db_profiles;
    запуск задания — self.runner (job_runner), статус — StatusMixin.
    Виджеты self.db_var/self.db_profiles — создаются в App."""

    def _startup_data_check(self) -> None:
        """р46: при старте — есть ли локальная копия стартового режима.
        Есть — сразу грузим список из неё; нет → диалог импорта (или
        сообщение «нужен Путь к SQL базе»)."""
        if config.local_db_path(self._mode).is_file():
            self.refresh_list()  # копия есть — список из неё (после 1.42b
            return               # стартовая загрузка живёт здесь)
        self._ensure_local(self._mode)

    def _ensure_local(self, mode: str) -> None:
        """р46: локальной копии нет → мастер из cfg → вопрос импорта;
        мастера нет → сообщение «нужен Путь к SQL базе»; путь cfg битый →
        откат обоих конфигов к начальной («откат к самому началу»)."""
        if config.local_db_path(mode).is_file():
            return
        master = self._resolve_master(mode)
        if master is None:
            self._set_status(
                tr("msg_import_missing", mode=MODE_LABELS[mode]), ERROR_FG)
            return
        if self._dialog(
                "ask", tr("msg_import_ask", mode=MODE_LABELS[mode]),
                yes_no=True):
            self._start_import(mode, master)
        else:
            self._set_status(
                tr("msg_import_missing", mode=MODE_LABELS[mode]), ERROR_FG)

    def _resolve_master(self, mode: str) -> str | None:
        """р46/р70: мастер режима — путь из cfg, если файл существует.
        р70 (владелец): битый путь ≠ битый конфиг — перенесённая на
        другую ОС программа прежде СТИРАЛА оба конфига (.err); теперь
        мёртвый путь просто игнорируется и работает автопоиск по
        db_profiles (найденное пишется ТОЛЬКО в ExportChat.cfg).
        .err — только для действительно повреждённых файлов или чужой
        версии формата (проверяется при старте)."""
        master = self._master_db_path(mode)
        if master and Path(master).is_file():
            return Path(master)
        found = db_profiles.find_db(mode, self.db_profiles)
        if found:
            if mode == self._mode:
                self.db_var.set(str(found))
            self.cfg[f"db_path_{mode}"] = str(found)
            self._persist()
            return found
        return None

    def _master_db_path(self, mode: str) -> str:
        """Мастер-путь режима: текущий — из поля (оно персистится),
        другой — из cfg."""
        if mode == self._mode:
            return self.db_var.get().strip()
        return str(self.cfg.get(f"db_path_{mode}", "") or "").strip()

    def _reset_configs(self) -> None:
        """р46: «откат к самому началу» — оба конфига в .err, заново."""
        for path in (config.config_path(), db_profiles.profiles_path()):
            if path.is_file():
                os.replace(path, Path(str(path) + ".err"))
        self.cfg = config.load()
        self.db_profiles, self.db_profiles_note = db_profiles.load()
        self.db_var.set(self.cfg.get(
            "db_path_zcode" if self._mode == "zcode"
            else "db_path_autoclaw", ""))
        self._set_status(tr("msg_cfg_reset"), ERROR_FG)

    def _start_import(self, mode: str, master: str) -> None:
        """р46: импорт фоном (job_runner, kind=import) с бегающим
        индикатором; по завершении — перезагрузка списка."""
        if self.runner.busy():
            return
        # р65: выбран не главный файл (вписан вручную tasks-index и
        # т.п.) — только статус-ошибка, импорт не начинаем
        main_name = db_profiles.main_file_of(mode, self.db_profiles)
        if main_name and Path(str(master)).name.lower() != main_name.lower():
            self._set_status(tr("err_not_main_file", name=main_name),
                             ERROR_FG)
            return
        # р64 (E3): мастер = локальная копия — копировать нечего (на
        # W8.1 такое «обновление» могло ПОВРЕДИТЬ базу); только статус
        try:
            same = (Path(str(master)).resolve()
                    == config.local_db_path(mode).resolve())
        except OSError:
            same = False
        if same:
            self._set_status(tr("status_import_self"), ERROR_FG)
            return
        self._begin_busy()
        self._set_status(tr("status_loading"))
        # 2.29b (bug28): номер языка в задании импорта — ошибки импорта
        # переводятся в рабочем потоке
        self.runner.submit({"kind": "import", "mode": mode,
                            "master": str(master),
                            "lang": current_lang(),
                            "profiles": self.db_profiles})  # р65

    def _autofill_db_var(self) -> None:
        """Раунд 17: поле «SQL база» при старте/первом визите режима не
        пустое: автопоиск нашёл базу — в поле её путь; не нашёл — путь к
        exe (диалог откроет эту папку, а не «любую» Windows)."""
        if self.db_var.get().strip():
            return
        found = self._db_source_path()
        self.db_var.set(str(found) if found
                        else str(config.default_output_dir()))

    def _db_source_path(self) -> Path | None:
        """Файл текущей базы: из поля, иначе автопоиск по db_profiles.cfg
        (раунд 19: пути — в отдельном человеко-редактируемом файле)."""
        text = self.db_var.get().strip()
        if text:
            return Path(text)
        return db_profiles.find_db(self._mode, self.db_profiles)

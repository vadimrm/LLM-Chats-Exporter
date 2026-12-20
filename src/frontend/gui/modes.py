# -*- coding: utf-8 -*-
"""Режим и язык окна (фаза G продолжение, п.1.5 плана, 2.18b): расстановка
надписей (_apply_language), смена языка (_on_lang_change), чекбокс
скрытых чатов (_on_hidden_toggle) и переключение режимов с сохранением
состояния (_on_mode_change). Методы переехали из app.py дословно (код
2.17b); класс App наследует ModesMixin, поверхность имён стережёт
tests/test_structure (APP_BASELINE)."""

from __future__ import annotations

import config
import i18n
from gui.common import (BRAND, COLUMNS, MATRIX_ROWS, OK_FG, WARN_FG,
                        _ui_width)
from i18n import tr
# ряды матрицы опций и цвета статуса — gui/common (общий источник;
# MATRIX_ROWS переезжает вместе с зоной, см. gui/common.py)


class ModesMixin:
    """Миксин режима и языка: _apply_language (все надписи окна, ширины
    кнопок в CJK-единицах), _on_lang_change (внешний языковый файл,
    р83; 2.30b, bug37 — сообщения о языковых файлах по новому чтению,
    жёлтым в статусе), _on_hidden_toggle (чекбокс скрытых) и _on_mode_change
    (переключение AutoClaw/ZCode через stash миксина persist). APP_VERSION
    берётся поздним импортом (правило «миксины не импортируют app»);
    список/статус — методы табличного, статусного и (после подшага 4)
    jobs-миксинов."""

    def _apply_language(self) -> None:
        # поздний импорт: APP_VERSION живёт в app рядом с первой строкой
        # докстринга (2.08b); во время вызова app давно загружен — цикла
        # импорта нет (правило «миксины не импортируют app» — про импорт
        # на уровне модуля)
        import app
        self.root.title(f"{BRAND} ver. {app.APP_VERSION} - {tr('title_explain')}")
        # р77 (владелец): текст статуса — на новом языке (прежде
        # оставался староязычным); список уже грузился — пересобрать
        # «Диалогов: N · копия от …», иначе — пусто
        if getattr(self, "rows", None):
            self._set_status(tr("status_loaded", n=self._chat_count())
                             + self._copy_tail(), OK_FG)
        elif self._startup_note():
            self._set_status(self._startup_note(), WARN_FG)  # ноты — переведённые
        else:
            self._set_status("")
        self.lbl_lang.config(text=tr("lang_label"))
        self.lbl_search.config(text=tr("search"))
        self.btn_refresh.config(text=tr("refresh"))
        self.chk_hidden.config(text=tr("chk_hidden"))
        self.btn_as_model.config(text=tr("btn_as_model"))
        for name, key in COLUMNS:
            if key:
                self.tree.heading(name, text=tr(key))
        self._update_headings()
        self.lbl_format.config(text=tr("lbl_format"))
        for key, i18n_key in MATRIX_ROWS:
            self.matrix_labels[key].config(text=tr(i18n_key))
        self.lbl_tool_limit.config(text=tr("lbl_tool_limit"))
        self.btn_output_folder.config(text=tr("btn_output_folder"))
        self.btn_sql_db.config(text=tr("btn_db"))
        self.btn_donate.config(text=tr("btn_donate"))
        # Раунд 21: контекстное меню статуса создаётся один раз при старте —
        # подписи обязаны обновляться при смене языка (иначе «Копировать»
        # остаётся русским на всех языках)
        self.btn_select_all.config(text=tr("btn_select_all"))
        self.btn_clear_all.config(text=tr("btn_clear_all"))
        # 2.30b (WT28): кнопка в роли «Прервать экспорт» (экспорт идёт дольше
        # 3 секунд) — надпись остаётся надписью остановки и на новом языке,
        # иначе смена языка вернула бы ей вид кнопки экспорта при команде
        # остановки; ширины кнопок ниже — для обеих надписей хватает
        self.btn_export_selected.config(text=tr(
            "btn_stop_export" if self._stop_armed else "btn_export_selected"))
        self.chk_single.config(text=tr("chk_single"))
        self.btn_open_folder.config(text=tr("btn_open_folder"))
        self.btn_site.config(text=tr("btn_site"))
        # Я4 (раунды 17–18; раунд 20: кнопка «…в один файл» стала чекбоксом,
        # тройка правых кнопок сохраняет единую ширину; раунд 21: ширины
        # в CJK-единицах — китайские глифы двойные, иначе обрезаются)
        wide = _ui_width(tr("btn_site")) + 2
        self.btn_site.config(width=wide)
        self.btn_donate.config(width=wide)
        self.btn_open_folder.config(width=wide)
        # раунд 16: «Выбрать всё»/«Снять выбор» — шириной с «Папку экспорта»
        # (элементы правее сдвигаются grid'ом сами)
        wide_left = max(_ui_width(tr("btn_output_folder")),
                        _ui_width(tr("btn_select_all")),
                        _ui_width(tr("btn_clear_all"))) + 2
        self.btn_select_all.config(width=wide_left)
        self.btn_clear_all.config(width=wide_left)
        self.btn_output_folder.config(width=wide_left)
        # раунд 20/21: кнопка не уже чекбокса под ней («записать в один
        # файл» — продолжение предложения кнопки)
        wide_export = max(_ui_width(tr("btn_export_selected")),
                          _ui_width(tr("chk_single"))) + 2
        self.btn_export_selected.config(width=wide_export)
        # раунд 14: ширина прогресс-бара = ширине кнопки «Выбрать всё»
        # (после установки текста и ширины — reqwidth уже по факту)
        self.progress.config(length=self.btn_select_all.winfo_reqwidth())
        # 2.35rc (bug78/bug79): минимальный размер окна зависит от
        # надписей (язык, режим) — пересчитать; показанное окно меньше
        # нового минимума — дорастить, чтобы все элементы были видны
        min_w, min_h = self._update_minsize()
        cur_w, cur_h = self.root.winfo_width(), self.root.winfo_height()
        if cur_w > 1 and (cur_w < min_w or cur_h < min_h):
            self.root.geometry(f"{max(cur_w, min_w)}x{max(cur_h, min_h)}")

    def _on_lang_box_click(self, *_args: object) -> None:
        """2.35rc (bug76): список поля «Язык» — по файлам на диску в
        момент открытия (<Button-1> раньше классовой привязки, список
        ещё не показан). Прежде в поле всегда стояли все три имени, в
        том числе встроенные, и файл, добавленный или починенный при
        работающей программе, был доступен по встроенному имени; теперь
        в поле только языки с целым файлом — новое имя берётся с диска
        здесь (i18n.scan_lang_names: без смены языка и таблиц)."""
        self.lang_box.config(values=list(i18n.scan_lang_names()))

    def _on_lang_change(self, *_args: object) -> None:
        # WT19 (2.25b): в поле языка — краткие имена доступных файлов
        # lang.N; переключение перечитывает файлы (refresh пересчитывает
        # и список доступных); файла выбранного номера нет или он бит —
        # встроенный запас выбранного номера (2.29b, bug36); 2.35rc
        # (bug76): в поле только языки с целым файлом (i18n.offered_slots)
        # р83 (п.2): реестр длинных строк пересобирается по этому чтению
        config.LONG_STRING_FILES.clear()
        i18n.set_lang(i18n.num_of_name(self.lang_var.get()))
        self.lang_box.config(values=list(i18n.lang_names()))
        self.lang_var.set(i18n.current_name())
        # 2.30b (bug37): результат смены языка — файлы прочитаны заново
        # (файл мог испортиться при работающей программе): сообщения о
        # них (битые, не читаемые из-за повторного номера — bug38) — по
        # этому чтению и на новом языке; прежде результат set_lang
        # игнорировался, и сообщение появлялось только после перезапуска
        self._lang_notes = i18n.file_notes()
        self._long_note = self._long_strings_note()
        self._apply_language()
        # ноты — жёлтым поверх статуса списка, следующий статус сменит
        note = " · ".join(part for part in (" · ".join(self._lang_notes),
                                            self._long_note) if part)
        if note:
            self._set_status(note, WARN_FG)

    def _on_hidden_toggle(self, *_args: object) -> None:
        """Раунд 37/bug16 (2.19b): показать/скрыть скрытые чаты
        (del/arch/wfchld/selchat; «auto» — не скрытый). Настройка
        сохраняется один раз, сразу по щелчку (2.30b, bug30: прежде
        сохранялась дважды — до и после перерисовки)."""
        self._persist()
        self._apply_filter()
        if self.rows and not self._batch:
            self._set_status(tr("status_loaded", n=self._chat_count())
                             + self._copy_tail(), OK_FG)

    def _on_mode_change(self) -> None:
        """Переключение AutoClaw Chats / Zcode Chats с сохранением состояния."""
        new_mode = self.mode_var.get()
        if new_mode == self._mode:
            return
        if self.runner.busy():
            self.runner.cancel()
        self._batch = None
        # 2.30b (WT28): кнопка «Прервать экспорт» — вернуть прежний вид
        self._disarm_stop_button()
        self._stop_pressed = False
        self._stash_state()
        self._mode = new_mode
        self.rows = []
        self.rows_by_id = {}
        self.checked = set()
        self.last_file = None
        self._apply_filter()
        self._set_all_files_visible(new_mode == "autoclaw")
        self._set_ctx_visible(new_mode == "zcode")  # р43: контекст — ZCode
        self._apply_language()  # подписи от режима больше не зависят — безвредно
        state = self._mode_state.get(new_mode)
        if state and state.get("rows"):
            self._restore_state(state)
            self._set_status(tr("status_loaded", n=self._chat_count())
                             + self._copy_tail(), OK_FG)
            if self.runner.busy():
                # 2.21b (шаг 8): работа отменяется, но список нового
                # режима загрузится сам, когда программа освободится
                self._remember_pending("list")
        else:
            # первое посещение режима: своё значение поля «База»
            self.db_var.set(self.cfg.get(
                "db_path_zcode" if new_mode == "zcode"
                else "db_path_autoclaw", ""))
            self._autofill_db_var()  # раунд 17: поле не остаётся пустым
            self.refresh_list()

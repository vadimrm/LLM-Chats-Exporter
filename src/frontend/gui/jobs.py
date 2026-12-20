# -*- coding: utf-8 -*-
"""Задания и очередь (фаза G продолжение, п.1.5 плана, 2.18b): задания
для JobRunner, серия экспорта, занятость интерфейса, опрос очереди и
приём событий (список, прогресс, импорт). Методы переехали из app.py
дословно (код 2.17b; две половины — подшаги 4 и 5); класс App наследует
JobsMixin, поверхность имён стережёт tests/test_structure
(APP_BASELINE).

2.30b (WT28) — кнопка «Прервать экспорт»: во время задания экспорта
кнопка «Экспортировать выбранные чаты» остаётся активной; через
STOP_BUTTON_MS миллисекунд, если экспорт ещё идёт, она становится кнопкой
остановки (надпись btn_stop_export, команда _stop_export); нажатие —
команда runner.stop() (три ступени — job_runner), кнопке сразу
возвращаются надпись и функция, до конца задания она серая; финал серии —
статус «Экспорт прерван: готово N файл(ов) из M, ошибок: K»
(status_batch_stopped), ошибки и сохранение настроек — как при обычном
окончании. Загрузка списка и импорт базы идут как прежде: кнопка серая,
надписи остановки нет."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import config
import i18n
import job_runner as jr
import labels  # S1 (2.22b): предупреждения «тихих мест» в статусе
from config import EXPORT_FORMATS  # 2.24b: html — в списке форматов окна
from gui.common import ERROR_FG, MODE_LABELS, OK_FG, WARN_FG
from i18n import tr

# 2.30b (WT28): через столько миллисекунд идущего экспорта кнопка
# «Экспортировать выбранные чаты» становится «Прервать экспорт» (слова
# владельца: «с задержкой в 3 секунды»)
STOP_BUTTON_MS = 3000


class JobsMixin:
    """Миксин заданий и очереди: задания «list»/«batch»/«single»
    (база — локальная копия, язык интерфейса — bug15), кнопки
    «Обновить SQL базу» и «Экспортировать выбранные чаты», финал серии
    (_finish_batch), занятость интерфейса (_begin_busy/_end_busy),
    запомненный запрос списка/базы на время занятости (_remember_pending,
    _run_pending_refresh — шаг 8 задания D, 2.21b) и опрос очереди
    с приёмом событий (_poll, _handle_event, _on_list_ready и далее).
    2.30b (WT28): кнопка «Прервать экспорт» на время идущего задания
    экспорта (_export_started, _arm_stop_button, _stop_export,
    _cancel_stop_timer; состояние кнопки — App._stop_armed/_stop_pressed/
    _stop_after). runner и переменные Tk создаёт App.__init__; статус —
    StatusMixin, диалоги — DialogsMixin, импорт — ImportFlowMixin, опции —
    OptionsMatrixMixin, фильтр — TableMixin."""

    def _list_job(self) -> dict:
        """Задание «загрузить список»: база — из поля «SQL база:» (раунд 12 —
        выбранный «Обзором» файл действует сразу, без перезапуска); lang —
        НОМЕР языкового файла (bug15: ошибки открытия — на нём; WT20, 2.27b:
        движкам идёт номер — i18n.current_lang). То же поле — в заданиях
        batch и single (экспорт, паки)."""
        return {"kind": "list", "mode": self.mode_var.get(),
                "db": str(config.local_db_path(self.mode_var.get())),
                "index_db": self._index_db_path(),
                "lang": i18n.current_lang()}

    def refresh_list(self) -> None:
        """Загрузить список чатов текущего режима: задание уже бежит —
        запомнить запрос и показать надпись ожидания (2.21b, шаг 8:
        нажатие не исчезает молча); локальной копии базы нет — диалог
        импорта (_ensure_local); есть — занять интерфейс, статус
        «Загрузка…», задание «list» в очередь."""
        if self.runner.busy():
            self._remember_pending("list")
            return
        mode = self.mode_var.get()
        if not config.local_db_path(mode).is_file():
            # р46: локальной копии нет — диалог импорта/сообщение
            self._ensure_local(mode)
            return
        self._begin_busy()
        self._set_status(tr("status_loading"))
        self.runner.submit(self._list_job())

    def _refresh_db(self) -> None:
        """р47 (исправление 1.42b): кнопка «Обновить SQL базу» — заново
        снять снапшот мастера в локальную копию (kind=import); по
        завершении import_done перезагружает список и обновляет «копия от».
        Раньше кнопка только перечитывала старую копию — изменения мастера
        (архив, новые чаты) не попадали в список. Копии нет → путь
        _ensure_local (вопрос импорта), мастера нет → «нужен Путь…».
        Занято — запрос запоминается (2.21b, шаг 8)."""
        if self.runner.busy():
            self._remember_pending("db")
            return
        mode = self.mode_var.get()
        if not config.local_db_path(mode).is_file():
            self.refresh_list()
            return
        master = self._resolve_master(mode)
        if master is None:
            # р70: копия есть, мастер не найден — прошлый текст врал
            # («Отсутствует копия данных»); чаты продолжают работать
            self._set_status(
                tr("msg_master_missing", mode=MODE_LABELS[mode]), ERROR_FG)
            return
        self._start_import(mode, master)

    def export_selected(self) -> None:
        """Экспорт выбранных чатов (кнопка «Экспортировать выбранные
        чаты»): задание бежит — выйти; отмеченные видимые чаты ×
        отмеченные форматы (пусто — красный статус); папка вывода
        (ошибка — диалог); ОДНО задание в ОДНОМ потоке: чекбокс одного
        файла — «single» (пак выбранных в файл каждого формата), иначе
        «batch» (файл на пару чат×формат); счётчик серии — по файлам."""
        if self.runner.busy():
            return
        selected = [dialog_id for dialog_id in self.visible_ids if dialog_id in self.checked]
        formats = [fmt for fmt in EXPORT_FORMATS if self.fmt_vars[fmt].get()]
        if not selected or not formats:
            self._set_status(tr("status_select_row"), ERROR_FG)
            return
        try:
            out_dir = self._chat_output_dir()
        except OSError as exc:
            self._dialog("error", str(exc))
            return
        # Раунд 19/20: вся работа — ОДНО задание в ОДНОМ рабочем потоке.
        # Чекбокс «Экспорт в один файл»: выбранные чаты пакуются в один
        # файл каждого формата; иначе — каждый чат в свой файл.
        items = [(dialog_id, fmt) for dialog_id in selected for fmt in formats]
        self._batch = {"total": len(formats) if self.single_var.get()
                       else len(items), "ok": 0, "errors": []}
        self._begin_busy()
        self._export_started()
        if self.single_var.get():
            self.runner.submit(self._single_job(formats, out_dir, selected))
        else:
            self.runner.submit(self._batch_job(items, formats, out_dir))

    def _batch_job(self, items: list[tuple], formats: list[str],
                   out_dir: Path) -> dict:
        """Задание «batch»: файл на каждую пару (чат, формат); база —
        локальная копия текущего режима, опции форматов — _options_map,
        2-я база ZCode — локальный tasks-index."""
        return {"kind": "batch", "mode": self.mode_var.get(),
                "db": str(config.local_db_path(self.mode_var.get())),
                "items": items,
                "out_dir": str(out_dir),
                "index_db": self._index_db_path(),
                "lang": i18n.current_lang(),  # bug15: язык ошибок открытия
                "options": self._options_map(formats)}

    def _single_job(self, formats: list[str], out_dir: Path,
                    chat_ids: list[str]) -> dict:
        """Задание «single» (ER-2): выбранные чаты в ОДИН файл каждого
        формата; скрытые субагенты — по чекбоксу «Показывать скрытые»;
        база и опции — как в «batch»."""
        return {"kind": "single", "mode": self.mode_var.get(),
                "db": str(config.local_db_path(self.mode_var.get())),
                "formats": formats,
                "out_dir": str(out_dir), "chat_ids": chat_ids,
                "include_subagents": self.show_hidden_var.get(),
                "index_db": self._index_db_path(),
                "lang": i18n.current_lang(),  # bug15: язык ошибок открытия
                "options": self._options_map(formats)}

    def _finish_batch(self, cancelled: bool = False, ok: "int | None" = None,
                      errors: "list | None" = None) -> None:
        """Финал серии: снять серию и занятость; отмена (закрытие окна/
        смена режима) — статус покажет новое действие; иначе «Готово: N,
        ошибок M» (цвет по ошибкам), сохранить конфиг; ошибки — до 8
        строк «чат [формат]: текст» в окне ошибок.

        2.30b (WT28): остановка по кнопке «Прервать экспорт» (cancelled и
        флаг _stop_pressed) — статус «Экспорт прерван: готово N файл(ов)
        из M, ошибок: K» тем же цветом, что «Готово»; ошибки и сохранение
        настроек — как при обычном окончании. Готово и ошибки берутся из
        события batch_done (ok, errors — их кладёт job_runner): на ступени
        3 (поток брошен) часть событий серии окно могло не получить, и
        свой счётчик был бы неполным. Обычное окончание считает по своим
        счётчикам, как прежде."""
        batch, self._batch = self._batch, None
        self._disarm_stop_button()
        stopped = bool(cancelled and self._stop_pressed)
        self._stop_pressed = False
        self._end_busy()
        if cancelled and not stopped:
            return  # окно закрывается/режим меняется — статус покажет новое
        if batch is None:
            return  # серия сброшена сменой режима — статуса не будет
        if stopped:
            if errors is None:
                errors = batch["errors"]
            if ok is None:
                ok = batch["ok"]
            self._set_status(tr("status_batch_stopped", ok=ok,
                                total=batch["total"], err=len(errors)),
                             OK_FG if not errors else ERROR_FG)
        else:
            errors = batch["errors"]
            self._set_status(tr("status_batch_done", ok=batch["ok"],
                                err=len(errors)),
                             OK_FG if not errors else ERROR_FG)
        self._persist()
        if errors:
            lines = [f"«{self._error_title(dialog_id)}» [{fmt}]: {message}"
                     for dialog_id, fmt, message in errors[:8]]
            if len(errors) > 8:
                lines.append("…")
            self._show_error_window(tr("err_batch", n=len(errors)),
                                    "\n".join(lines))

    def _export_started(self) -> None:
        """Задание экспорта запущено (2.30b, WT28): кнопка «Экспортировать
        выбранные чаты» остаётся активной (она в _busy_widgets и только
        что посерела в _begin_busy) и заводится таймер STOP_BUTTON_MS —
        по нему кнопка станет «Прервать экспорт», если экспорт ещё идёт
        (_arm_stop_button). Флаги кнопки сбрасываются: серию только что
        начали, остановки ещё не просили."""
        self._stop_pressed = False
        self._stop_armed = False
        self.btn_export_selected.state(["!disabled"])
        self._cancel_stop_timer()
        self._stop_after = self.root.after(STOP_BUTTON_MS, self._arm_stop_button)

    def _arm_stop_button(self) -> None:
        """Сработал таймер (2.30b, WT28): экспорт ещё идёт — кнопка
        становится «Прервать экспорт» (надпись и команда); кончился
        раньше — кнопка не меняется (таймер и так снят в _finish_batch,
        а эта проверка страхует вызов в тот же миг)."""
        self._stop_after = None
        if (self._batch is None or not self.runner.busy()
                or self._stop_pressed or self._stop_armed):
            return
        self._stop_armed = True
        self.btn_export_selected.config(text=tr("btn_stop_export"),
                                        command=self._stop_export)

    def _stop_export(self) -> None:
        """Нажата «Прервать экспорт» (2.30b, WT28): команда остановки
        рабочему потоку (runner.stop — три ступени); кнопке сразу
        возвращаются надпись и функция, до конца задания она серая.
        Флаг _stop_pressed отличит эту отмену от закрытия окна и смены
        режима в _finish_batch — там статус «Экспорт прерван: …»."""
        if not self.runner.busy():
            return
        self._cancel_stop_timer()
        self._stop_armed = False
        self._stop_pressed = True
        self.btn_export_selected.config(text=tr("btn_export_selected"),
                                        command=self.export_selected)
        self.btn_export_selected.state(["disabled"])
        self.runner.stop()

    def _cancel_stop_timer(self) -> None:
        """Снять таймер кнопки остановки (2.30b, WT28): задание кончилось,
        серия сброшена либо кнопка нажата — надпись меняться не должна."""
        after_id, self._stop_after = self._stop_after, None
        if after_id is not None:
            self.root.after_cancel(after_id)

    def _disarm_stop_button(self) -> None:
        """Вернуть кнопке надпись и функцию экспорта, снять таймер
        (2.30b, WT28): серия кончилась (_finish_batch) или сброшена
        сменой режима (_on_mode_change) — кнопки остановки больше нет."""
        self._cancel_stop_timer()
        was_armed, self._stop_armed = self._stop_armed, False
        if was_armed:
            self.btn_export_selected.config(text=tr("btn_export_selected"),
                                            command=self.export_selected)

    def _begin_busy(self) -> None:
        """Занять интерфейс на время задания: все виджеты _busy_widgets —
        disabled, индикатор прогресса запущен."""
        for widget in self._busy_widgets:
            widget.state(["disabled"])
        self.progress.start(60)

    def _end_busy(self) -> None:
        self.progress.stop()
        for widget in self._busy_widgets:
            widget.state(["!disabled"])
        self._update_limit_state()

    def _remember_pending(self, kind: str) -> None:
        """Запомнить запрос списка/базы на время занятости (шаг 8 задания
        D, 2.21b — вариант «а» владельца): слот один — «list» или «db»,
        повторные нажатия его не дублируют; в строке состояния — надпись
        ожидания обычным цветом. Выполняется один раз, когда программа
        освободилась (_run_pending_refresh из _poll), и относится к
        режиму, который текущий в момент выполнения (refresh_list и
        _refresh_db сами читают mode_var)."""
        self._pending_refresh = kind
        self._set_status(tr("status_busy_wait"))

    def _run_pending_refresh(self) -> None:
        """Выполнить запомненный запрос, если программа освободилась
        (после разбора всех событий опроса — тогда обработчики уже
        перезапустили свои загрузки, и двойного запуска нет); слот
        очищается до вызова — запрос выполняется один раз."""
        if self._pending_refresh and not self.runner.busy():
            kind, self._pending_refresh = self._pending_refresh, None
            if kind == "db":
                self._refresh_db()
            else:
                self.refresh_list()

    def _poll(self) -> None:
        """Опрос очереди JobRunner каждые 100 мс: события — по одному в
        _handle_event; исключение обработчика не вешает интерфейс —
        занятость снята, серия сброшена, статус красным. После событий —
        запомненный запрос списка/базы, если программа освободилась
        (2.21b, шаг 8)."""
        for event in self.runner.drain():
            try:
                self._handle_event(event)
            except Exception as exc:  # баг обработчика не должен вешать UI
                self._end_busy()
                self._batch = None
                self._disarm_stop_button()
                self._set_status(f"{type(exc).__name__}: {exc}", ERROR_FG)
        self._run_pending_refresh()
        self.root.after(100, self._poll)

    def _handle_event(self, event: tuple) -> None:
        """Разобрать событие рабочего потока: «list» — принять список
        (чужой режим — отбросить, р31); «progress» — «k из N»;
        «pack» — 2.38rc: чаты пака в скобках к «k из N»;
        «item_done» — счётчик и последний файл; «item_error» — в копилку
        серии; «batch_done» — финал (флаг отмены); «import_done» —
        перезагрузить список (minimal — жёлтая нота ПОСЛЕ загрузки,
        р69); «import_error» — статус и диалог; «list_error» — только
        статус (чужой режим — молча); прочие «*_error» — фатально:
        занятость снята, серия сброшена, диалог с текстом.
        2.30b (WT28): «batch_done» несёт готово и ошибки runner-а (нужны
        статусу остановки); «stop_failed» — ступень 3 «не вышло»: поток
        экспорта остановить не удалось — предупреждение диалогом."""
        name = event[0]
        if name == "list":
            self._end_busy()
            # раунд 31: результат чужого режима (режим переключили, пока
            # задание бежало) — отбрасываем, строки текущего режима не трогаем
            if len(event) > 2 and event[2] != self.mode_var.get():
                return
            # S1 (2.22b): предупреждения «тихих мест» (4-й элемент события,
            # кортежи) — в строку состояния
            self._on_list_ready(event[1],
                                event[3] if len(event) > 3 else None)
        elif name == "progress":
            if self._batch is not None:
                self._batch["progress"] = (event[1], event[2])  # 2.38rc: для «pack»
            self._set_status(tr("status_batch", done=event[1], total=event[2]))
        elif name == "pack":
            # 2.38rc (доделка 18.12.2026): пак «в один файл» — в скобках
            # прогресс по чатам пака: «k из N (done из total)…»
            done, total = (self._batch or {}).get("progress", (0, 0))
            self._set_status(tr("status_batch_pack", done=done, total=total,
                                pdone=event[1], ptotal=event[2]))
        elif name == "item_done":
            self._on_item_done(event[1], event[3])
        elif name == "item_error":
            if self._batch is not None:
                self._batch["errors"].append((event[1], event[2], event[3]))
        elif name == "batch_done":
            self._finish_batch(cancelled=event[3], ok=event[1],
                               errors=event[2])
        elif name == "stop_failed":
            # 2.30b (WT28): после статуса «Экспорт прерван: …» (batch_done
            # пришёл раньше) — предупреждение: сбойный поток жив, программу
            # нужно перезапустить
            self._dialog("warn", tr("status_stop_failed"))
        elif name == "import_done":
            # р46: локальная копия готова — перезагрузить список;
            # р65: minimal (нет 2-й базы ZCode) — предупреждение статусом.
            # р69: статус списка (в _on_list_ready) перетирал предупреждение
            # через мгновение — поэтому minimal показывается ПОСЛЕ загрузки
            self._end_busy()
            minimal = len(event) > 3 and bool(event[3])
            if minimal and event[1] == self.mode_var.get():
                self._notes.append(tr("status_import_minimal"))
            else:
                self._set_status(tr("status_import_done"), OK_FG)
            if event[1] == self.mode_var.get():
                self.refresh_list()
        elif name == "import_error":
            self._end_busy()
            self._set_status(tr("err_import", msg=event[2]), ERROR_FG)
            self._dialog("error", tr("err_import", msg=event[2]))
        elif name == "list_error":
            self._end_busy()
            # раунд 31: ошибка чужого режима не показывается
            if len(event) > 2 and event[2] != self.mode_var.get():
                return
            self._set_status(event[1], ERROR_FG)
        elif name == "job_error" or name.endswith("_error"):
            # фатально для задания (база не открылась и т.п.) — как раньше
            self._end_busy()
            self._batch = None
            self._set_status(event[1], ERROR_FG)
            self._dialog("error", event[1])

    def _on_item_done(self, dialog_id: str, result: dict) -> None:
        """Файл серии готов: счётчик +1; путь из результата существует —
        запомнить как «последний файл»."""
        if self._batch is not None:
            self._batch["ok"] += 1
        path = Path(result.get("path", ""))
        if path.is_file():
            self.last_file = path

    def _error_title(self, dialog_id: str) -> str:
        """Заголовок для строки ошибки: id «__single__» — «всё в один
        файл» (2.29b, bug28: ключ job_all_in_one); иначе название чата из
        строк списка (нет строки — сам id)."""
        if dialog_id == "__single__":
            return tr("job_all_in_one")
        return (self.rows_by_id.get(dialog_id) or {}).get("title", dialog_id)

    def _on_list_ready(self, rows: list[dict],
                       warnings: list | None = None) -> None:
        """Список готов: сохранить строки и индекс по id, отметки
        исчезнувших убрать, перерисовать по фильтру; ничего не отмечено —
        отметить первый видимый. Заметки старта (о языковых файлах —
        2.30b, bug37/bug38: App._lang_notes, minimal, db_profiles,
        длинные строки) — одним жёлтым статусом через « · »; иначе —
        «Загружено N» + «копия от» зелёным (версию движка в статус не
        печатать — раунд 11). S1 (2.22b): предупреждения «тихих мест»
        (warnings — кортежи от адаптера) — после обычного текста статуса
        через « · », цвет WARN_FG; на нормальной базе статуса не меняют."""
        self.rows = rows
        self.rows_by_id = {row["id"]: row for row in rows}
        self.checked &= set(self.rows_by_id)  # убираем исчезнувшие диалоги
        self._apply_filter()
        if self.visible_ids and not any(d in self.checked for d in self.visible_ids):
            self._set_checked(self.visible_ids[0], True)  # по умолчанию первый чат
        # S1 (2.22b): тексты предупреждений без «⚠» (статус — не файл),
        # без повторов; пусто на нормальной базе
        warn_texts = [labels.warning_text(item, tr)
                      for item in labels.dedupe_warnings(warnings or ())]
        warn_tail = (" · " + " · ".join(warn_texts) if warn_texts else "")
        if self._lang_notes or self._notes:
            # р69/р72: предупреждения (minimal, восстановление db_profiles)
            # переживают загрузку списка — жёлтым, склеенные через « · »;
            # 2.30b (bug37/bug38): заметки о языковых файлах — тем же
            # путём (они уже показаны стартовой нотой сразу при старте)
            notes = " · ".join([*self._lang_notes, *self._notes])
            self._lang_notes = []
            self._notes = []
            self._set_status(notes + warn_tail + self._copy_tail(), WARN_FG)
            return
        self._set_status(tr("status_loaded", n=self._chat_count())
                         + self._copy_tail() + warn_tail,
                         WARN_FG if warn_texts else OK_FG)
        # раунд 11: имя/версию движка в статусе не печатаем (просьба владельца)

    def _copy_tail(self) -> str:
        """р46: «копия от ДД.ММ ЧЧ:ММ» по mtime локальной копии (без
        обращения к мастер-базам — решение владельца)."""
        local_db = config.local_db_path(self.mode_var.get())
        if not local_db.is_file():
            return ""
        when = datetime.fromtimestamp(
            local_db.stat().st_mtime).strftime("%d.%m.%Y %H:%M")
        return " · " + tr("status_copy_of", when=when)

    def _chat_count(self) -> int:
        """Раунд 37 (решение владельца): число в статусе — обычные чаты,
        а с чекбоксом «Показывать скрытые чаты» — ОДНО число N+M (все)."""
        if self.show_hidden_var.get():
            return len(self.rows)
        return sum(1 for row in self.rows if not row.get("hidden"))

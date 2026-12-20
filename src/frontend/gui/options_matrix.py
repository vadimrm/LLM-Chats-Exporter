# -*- coding: utf-8 -*-
"""Матрица опций (фаза G, раунд 2.09b): поле лимита инструментов
(нормализация при потере фокуса, активность по чекбоксам), пресет
«как у модели» (р43/р44), сборка полей ExportOptions для формата
(_options_for/_options_map) и видимость строк all_files/ctx по режиму.
Методы переехали из app.py (код 2.08b) дословно, кроме оговорённого
прямо в теле _options_for позднего импорта версии; класс App наследует
OptionsMatrixMixin, поверхность имён стережёт tests/test_structure
(APP_BASELINE). 2.30b (WT26): у html своя колонка (четвёртая), серые
клетки матрицы («неприменимо») решает общая функция grey_cell — по графу
«формат» строки таблицы опций и списку отложенных клеток PENDING_CELLS."""

from __future__ import annotations

from config import FORMATS
from gui.common import OK_FG, TOOL_LIMIT_MODEL_VIEW
import i18n
import options_table  # п.1.1: графы «движок»/«формат» — путь backend даёт config
from i18n import tr

# ряд лимита (единственный kind="limit"); его depends_on — ряд-флаг,
# от которого активно поле лимита
_LIMIT_ROW = next(r for r in options_table.OPTIONS if r.kind == "limit")
# ряды матрицы по ключу ряда (2.30b, WT26): граф «формат» ряда решает,
# какая клетка «неприменимо»
_ROWS = {row.cfg_key: row for row in options_table.OPTIONS}

# 2.30b (WT26): клетки, серые НЕ по графу «формат»: ряд к формату
# относится, но движки его ещё не обрабатывают. Список пуст с 2.31b
# (WT24): «Копировать файлы чата» обрабатывается всеми движками во всех
# форматах — клетка убрана. Механика остаётся: будущая опция, которая
# есть в таблице, но ещё без обработки в движках, ставит свою клетку
# сюда — серую, с выключенным значением в полях.
PENDING_CELLS: frozenset[tuple[str, str]] = frozenset()


def grey_cell(key: str, fmt: str) -> bool:
    """Серая клетка матрицы — «неприменимо» (2.30b, WT26; общий вопрос
    вместо частного условия «BOM × JSON» в App._build).

    Зачем: серых клеток есть и помимо копирования файлов (BOM в JSON и
    в HTML), и в трёх местах нужен один ответ — постройка
    матрицы (серый флажок, значение выключено), список _busy_widgets
    (серую клетку занятость интерфейса не «оживляет») и _options_for
    (в ExportOptions уходит False).

    Алгоритм: True, если формат вне графы «формат» строки таблицы
    (key — ключ ряда, fmt — формат) либо клетка в PENDING_CELLS; иначе
    False."""
    return fmt not in _ROWS[key].formats or (key, fmt) in PENDING_CELLS


class OptionsMatrixMixin:
    """Миксин матрицы опций: _tool_limit_int/_normalize_limit/
    _update_limit_state (поле лимита), _apply_model_view (пресет),
    _options_for/_options_map (поля ExportOptions для колонок форматов),
    _set_all_files_visible/_set_ctx_visible (строки all_files/ctx по
    режиму). Виджеты self.opt_vars/self.tool_limit_var/self.tool_limit_box/
    self.matrix_labels/self.matrix_checks — создаются в App._build.
    2.30b (WT26): колонок четыре (FORMATS: md, txt, json, html) — поле
    лимита, пресет и видимость рядов действуют на все."""

    def _tool_limit_int(self) -> int:
        """Я4: пустое/нечисловое поле = 0; отрицательное тоже приводится к 0."""
        try:
            value = int(self.tool_limit_var.get())
        except ValueError:
            return 0
        return max(value, 0)

    def _normalize_limit(self, *_args: object) -> None:
        """При потере фокуса пустое/нечисловое поле становится 0 (Я4)."""
        text = self.tool_limit_var.get().strip()
        try:
            value = int(text)
            if value < 0:
                value = 0
        except ValueError:
            value = 0
        self.tool_limit_var.set(str(value))

    def _update_limit_state(self) -> None:
        """Поле лимита инструментов активно, пока «Инструменты» включён
        хотя бы в одном формате; иначе серое (лимит не действует). Ряд,
        от которого зависит лимит, даёт таблица (depends_on, п.1.1)."""
        any_tools = any(self.opt_vars[fmt][_LIMIT_ROW.depends_on].get()
                        for fmt in FORMATS)
        if any_tools:
            self.tool_limit_box.state(["!disabled"])
        else:
            self.tool_limit_box.state(["disabled"])

    def _apply_model_view(self) -> None:
        """Раунды 43/44 (решение владельца — пресет вместо подавления):
        одним действием выставляет матрицу под реплей контекста:
        «Только актуальный контекст» вкл (срез после уплотнения + model-only),
        инструменты вкл (они в контексте), реплики выкл, лимит
        инструментов 10000 литер — кап ZCode (truncateMiddleForModel,
        исходники; больше в контекст инструмента не попадает). 2.30b
        (WT26): действует на все четыре столбца (HTML тоже); BOM и
        «Копировать файлы чата» пресет не трогает."""
        for fmt in FORMATS:
            self.opt_vars[fmt]["ctx"].set(True)
            self.opt_vars[fmt]["tools"].set(True)
            self.opt_vars[fmt]["narration"].set(False)
        self.tool_limit_var.set(str(TOOL_LIMIT_MODEL_VIEW))
        self._persist()
        self._update_limit_state()
        self._set_status(tr("status_preset_applied"), OK_FG)

    def _options_for(self, fmt: str) -> dict:
        """Поля ExportOptions для колонки формата (fmt добавит job_runner).

        Поля и значения — по таблице опций (п.1.1): флаг — чекбокс
        матрицы СВОЕГО формата (2.30b, WT26: у html своя колонка; в
        2.24b–2.29b html читал чекбоксы колонки MD); серая клетка
        (grey_cell: формат вне графы «формат» строки — BOM в json и html;
        либо клетка отложена до обработки в движках — «Копировать файлы
        чата», WT24) — False; движок вне графы «движок» строки (all_files
        — только AutoClaw, «актуальный контекст» — только ZCode) — False;
        лимит — поле спинбокса (одно на все форматы). Служебные поля
        поверх таблицы: lang — НОМЕР языкового файла (i18n.current_lang;
        WT20, 2.27b: движкам идёт номер, имён ru/en/zh в логике нет),
        app_version — версия (поздний импорт app — правило «миксины не
        импортируют app»). р81 (п.4): no_files («Скрыть блоки файлов»)
        удалён — файловые блоки показываются всегда.
        """
        opts = self.opt_vars[fmt]      # 2.30b (WT26): своя колонка формата
        values: dict = {}
        for row in options_table.OPTIONS:
            if row.kind == "limit":
                values[row.key] = self._tool_limit_int()
                continue
            on = bool(opts[row.cfg_key].get())
            if grey_cell(row.cfg_key, fmt):     # серая клетка — False
                on = False
            # граф «движок»: ряд одного движка — False в чужом режиме
            if len(row.engines) < len(options_table.ALL_ENGINES) \
                    and self.mode_var.get() not in row.engines:
                on = False
            values[row.key] = on
        # поздний импорт: APP_VERSION живёт в app рядом с докстрингом
        # (2.08b); во время вызова app давно загружен — цикла импорта нет
        # (правило «миксины не импортируют app» — про импорт на уровне
        # модуля, который сломался бы при любом порядке загрузки)
        import app
        # WT20 (2.27b): движкам идёт НОМЕР языкового файла (current_lang)
        values["lang"] = i18n.current_lang()
        # р60 (я1): версия для футера «Z.ai Chats Exporter …»
        values["app_version"] = app.APP_VERSION
        return values

    def _options_map(self, formats: list[str]) -> dict[str, dict]:
        """Те же поля (_options_for) для каждой выбранной колонки формата."""
        return {fmt: self._options_for(fmt) for fmt in formats}

    def _set_row_visible(self, key: str, visible: bool) -> None:
        """Показать/спрятать ряд матрицы: метка и чекбоксы всех форматов
        (2.30b, WT26: всех четырёх столбцов)."""
        widgets = [self.matrix_labels[key]] + [
            self.matrix_checks[(key, fmt)] for fmt in FORMATS]
        for widget in widgets:
            if visible:
                widget.grid()
            else:
                widget.grid_remove()

    def _set_all_files_visible(self, visible: bool) -> None:
        """Ключ /all-files есть только у AutoClaw-движка — строка прячется
        (граф «движок» таблицы опций, п.1.1)."""
        self._set_row_visible("all_files", visible)

    def _set_ctx_visible(self, visible: bool) -> None:
        """Раунд 43: «Только актуальный контекст» — только в ZCode (у AutoClaw
        model_usage нет; граф «движок» таблицы опций, п.1.1)."""
        self._set_row_visible("ctx", visible)

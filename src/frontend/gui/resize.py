# -*- coding: utf-8 -*-
"""Изменение размеров окна (фаза G продолжение, п.1.5 плана, 2.18b):
полосы и углы захвата по краям окна (р51/53/55/58) и восстановление
геометрии из конфига. Методы переехали из app.py дословно (код 2.17b);
класс App наследует ResizeMixin, поверхность имён стережёт
tests/test_structure (APP_BASELINE)."""

from __future__ import annotations

import re
import tkinter as tk

from gui.table import tree_min_widths  # 2.35rc (bug79): минимальная ширина таблицы

# строка геометрии окна в конфиге «Ш×В+X+Y» — только для _restore_geometry
# (была в app.py до переезда)
_GEOMETRY_RE = re.compile(r"^\d+x\d+\+\-?\d+\+\-?\d+$")


class ResizeMixin:
    """Миксин изменения размеров окна: 8 полос/углов поверх краёв
    (place, сетку не трогают — _make_resize_handles), тяга с ГЛОБАЛЬНЫМ
    захватом мыши и отложенным применением geometry (_resize_press,
    _resize_drag, _apply_resize, _resize_release) и восстановление
    геометрии (_restore_geometry). Полосы ставятся в самом конце
    App._build (поверх остальных детей root); пересчёт колонок после
    тяги — _fit_columns табличного миксина."""

    # bug48 (2.32b, шаг 9): частота таймерного пересчёта столбцов
    # посреди тяги (мс); атрибут класса — самотест может уменьшить
    _RESIZE_FIT_MS = 100

    def _make_resize_handles(self) -> None:
        """р51 (решение владельца): тонкую границу Windows трудно поймать
        курсором — по краям окна накладываются 4 полосы и 4 угла (place,
        сетку не трогают), цветной кант виден, тащить можно за весь кант.
        Drag через grab_set: курсор не срывается с полосы при быстром
        движении."""
        self._resize_handles: dict[str, tk.Frame] = {}
        # р54 (решение владельца — resize работает): толщина 8px везде
        # (полосы и углы), кант светлый #e2e2e2; отступы контента
        # оставлены 20px (р53) — полосы лежат в поле, виджеты не накрыты
        EDGE = 8
        CORNER = 8
        HANDLE_BG = "#e2e2e2"
        for side, cursor in (
                ("n", "top_side"), ("s", "bottom_side"),
                ("w", "left_side"), ("e", "right_side"),
                ("nw", "top_left_corner"), ("ne", "top_right_corner"),
                ("sw", "bottom_left_corner"), ("se", "bottom_right_corner")):
            frame = tk.Frame(self.root, bg=HANDLE_BG, cursor=cursor)
            if side == "n":
                frame.place(relx=0, rely=0, relwidth=1, height=EDGE)
            elif side == "s":
                frame.place(relx=0, rely=1, y=-EDGE, relwidth=1, height=EDGE)
            elif side == "w":
                frame.place(x=0, rely=0, relheight=1, width=EDGE)
            elif side == "e":
                frame.place(relx=1, x=-EDGE, rely=0, relheight=1, width=EDGE)
            elif side == "nw":
                frame.place(x=0, y=0, width=CORNER, height=CORNER)
            elif side == "ne":
                frame.place(relx=1, x=-CORNER, y=0, width=CORNER, height=CORNER)
            elif side == "sw":
                frame.place(x=0, rely=1, y=-CORNER, width=CORNER, height=CORNER)
            else:
                frame.place(relx=1, x=-CORNER, rely=1, y=-CORNER,
                            width=CORNER, height=CORNER)
            frame.bind("<ButtonPress-1>",
                       lambda e, s=side, f=frame: self._resize_press(e, s, f))
            frame.bind("<B1-Motion>",
                       lambda e: self._resize_drag(e))  # сторона в _resize_state
            frame.bind("<ButtonRelease-1>",
                       lambda e, f=frame: self._resize_release(f))
            self._resize_handles[side] = frame
        for frame in self._resize_handles.values():
            frame.lift()  # углы и полосы поверх остальных детей root

    def _resize_press(self, event: tk.Event, side: str,
                      frame: tk.Frame) -> None:
        """Начало тяги за полосу/угол (р51/53/55): запомнить сторону и
        стартовое положение окна, пересчёт колонок отложить до отпускания,
        взять ГЛОБАЛЬНЫЙ захват мыши (локальный теряет <B1-Motion> за
        пределами окна; не виден — локальный, тоже мимо — молча)."""
        self._resize_state = (side, event.x_root, event.y_root,
                              self.root.winfo_rootx(), self.root.winfo_rooty(),
                              self.root.winfo_width(), self.root.winfo_height())
        # р55: во время тяги колонки не пересчитывать (тяжёлый вложенный
        # ре-лейаут — источник «искажений») — один раз при отпускании
        self._resize_skip_fit = True
        self._resize_target = None
        self._resize_scheduled = False
        # bug48 (2.32b, шаг 9): таймерного пересчёта ещё нет
        self._drag_fit_after = None
        # р53: только ГЛОБАЛЬНЫЙ захват. Локальный grab_set теряет
        # <B1-Motion>, как только курсор выходит за пределы окна (тяга
        # южного/восточного края НАРУЖУ = рост окна) — события уходили
        # в никуда, и окно «не двигало». Глобальный захват доставляет
        # события полосе при любом положении курсора.
        try:
            frame.grab_set_global()
        except tk.TclError:  # не виден (тестовое скрытое окно) и т.п.
            try:
                frame.grab_set()
            except tk.TclError:
                pass

    def _resize_drag(self, event: tk.Event) -> None:
        """р55: БЫСТРАЯ тяга — цель только ЗАПОМИНАЕТСЯ, geometry()
        применяется ОДИН раз за цикл отрисовки (after_idle): потоки
        <B1-Motion> приходят быстрее перерисовки, и дёргать geometry()
        на каждый — источник рывков и «искажённого» промежуточного
        вида (наблюдение владельца на фоне плавной родной рамки)."""
        side, x0, y0, rx, ry, w0, h0 = getattr(self, "_resize_state",
                                               (None,) * 7)
        if side is None:
            return
        try:
            min_w, min_h = self.root.minsize()
            min_w, min_h = int(min_w) or 940, int(min_h) or 560
        except (TypeError, ValueError):
            min_w, min_h = 940, 560
        dx, dy = event.x_root - x0, event.y_root - y0
        x, y, w, h = rx, ry, w0, h0
        if "e" in side:
            w = max(min_w, w0 + dx)
        if "w" in side:
            w = max(min_w, w0 - dx)
            x = rx + (w0 - w)
        if "s" in side:
            h = max(min_h, h0 + dy)
        if "n" in side:
            h = max(min_h, h0 - dy)
            y = ry + (h0 - h)
        self._resize_target = f"{w}x{h}+{x}+{y}"
        if not self._resize_scheduled:
            self._resize_scheduled = True
            # р58: after_idle вернули (проба 20 мс владельцу не помогла —
            # надёжнее стандартный вариант «когда очередь рассосётся»)
            self.root.after_idle(self._apply_resize)
        # bug48 (2.32b, шаг 9): посреди тяги столбцы пересчитываются
        # таймером, не чаще раза в _RESIZE_FIT_MS (событие <Configure>
        # при тяге по-прежнему пропускается — р55)
        if getattr(self, "_drag_fit_after", None) is None:
            self._drag_fit_after = self.root.after(self._RESIZE_FIT_MS,
                                                   self._drag_fit)

    def _apply_resize(self) -> None:
        """р55: применить последнюю накопленную геометрию (один раз за
        цикл отрисовки — очередь <B1-Motion> успевает рассосаться)."""
        self._resize_scheduled = False
        target = getattr(self, "_resize_target", None)
        if target:
            self._resize_target = None
            self._resize_applied = target  # bug48 (2.32b): для _drag_fit
            self.root.geometry(target)

    def _drag_fit(self) -> None:
        """bug48 (2.32b, шаг 9): таймерный пересчёт столбцов ПОСРЕДИ
        тяги — не чаще раза в _RESIZE_FIT_MS (слова владельца: «если
        тянуть за внутреннюю рамку то столбцы перерисовываются только
        при отпускании кнопки мыши, а во время перемещения - не
        перерисовываются. Наверное надо перехватывать события
        перемещения мышки (если левая кнопка нажата) и примерно каждые
        100 мсек перерисовывать GUI»). Пропуск р55 (_resize_skip_fit) на
        время вызова снимается: пересчёт при тяге идёт только отсюда,
        событие <Configure> по-прежнему пропускается. Последняя
        накопленная цель применяется здесь же — пересчёт идёт по
        фактической ширине таблицы после применённой геометрии: если
        нативный размер окна ещё не дошёл (тяга быстрее отрисовки),
        пересчитывать по переходной ширине нельзя — таймер повторяется
        через 25 мс, пока размер не осядет (тот же приём, что у
        _release_fit). Очередной <B1-Motion> заводит таймер заново:
        при непрерывной
        тяге пересчёт раз в _RESIZE_FIT_MS, при остановившемся пальце —
        не продолжается. При отпускании отложенный таймер снимается
        (_resize_release), финал — как прежде (_release_fit)."""
        self._drag_fit_after = None
        if getattr(self, "_resize_skip_fit", False) is not True:
            return  # тяга кончилась между заводом и истечением (страховка)
        self._apply_resize()
        m = re.match(r"^(\d+)x(\d+)\+", getattr(self, "_resize_applied", ""))
        if m and (self.root.winfo_width() != int(m.group(1))
                  or self.root.winfo_height() != int(m.group(2))):
            self._drag_fit_after = self.root.after(25, self._drag_fit)
            return
        self._resize_skip_fit = False
        try:
            self._fit_columns()
        finally:
            self._resize_skip_fit = True

    def _resize_release(self, frame: tk.Frame) -> None:
        """р55: финал тяги — последняя цель применяется немедленно,
        колонки пересчитываются один раз (bug48: с подтверждением
        перекладки — _release_fit)."""
        frame.grab_release()
        self._resize_skip_fit = False
        # bug48 (2.32b, шаг 9): отложенный таймерный пересчёт снимается —
        # дальше как прежде (_release_fit)
        if getattr(self, "_drag_fit_after", None) is not None:
            self.root.after_cancel(self._drag_fit_after)
            self._drag_fit_after = None
        target = getattr(self, "_resize_target", None)
        self._resize_target = None
        if target:
            self._resize_applied = target  # bug48 (2.32b): для _drag_fit
            self.root.geometry(target)
        self._release_fit_left = 3
        self.root.after_idle(self._release_fit)

    def _release_fit(self) -> None:
        """bug48 (2.31b, шаг 2): пересчёт колонок в конце тяги — ПОСЛЕ
        того, как геометрия осела и таблица переложилась. Прежде
        пересчёт шёл сразу из _resize_release: geometry() только
        ЗАПРАШИВАЕТ размер окна — нативный размер доходит сразу, а
        перекладка таблицы под него (grid) — отдельным проходом очереди
        ПОЗЖЕ (промер 10.12.2026: tree_w ещё старая при уже новом
        размере корня). Пересчёт читал эту старую ширину и при
        совпадении с прошлой базой выходил по «ширина не изменилась», а
        при промежуточных применениях геометрии пересчитывал столбцы
        под промежуточную ширину. Последний <Configure> таблицы при
        тяге приходил при поднятом _resize_skip_fit (р55), и когда
        нового после отпускания не бывало (последняя геометрия осела
        ещё при тяге), список оставался с прежними столбцами. Теперь
        пересчёт повторяется ещё до трёх раз (after 25 мс — то же
        ограничение частоты, что у _apply_resize); лишние проходы
        бесплатны (_fit_columns при той же ширине выходит сам).
        Работает и для тяги, закончившейся без движения (цели нет —
        пересчёт просто сходится с фактом)."""
        self._fit_columns()
        if getattr(self, "_release_fit_left", 0) > 0:
            self._release_fit_left -= 1
            self.root.after(25, self._release_fit)

    def _update_minsize(self) -> tuple[int, int]:
        """2.35rc (bug78, bug79): минимальный размер окна — тот, при
        котором видны все элементы. Высота — верхняя строка + центр
        (правая панель целиком: матрица опций и блок базы — под полем
        «Путь к SQL базе» пустого места нет; таблица рядом не ниже
        запрошенной) + нижние строки. Ширина — самая широкая из верхней
        строки, нижних строк (без статус-надписи: она эластичная, её
        текст минимум не задаёт) и центра с таблицей минимальной
        ширины (gui.table.tree_min_widths; запрошенная ширина таблицы
        после подгонки столбцов равна ширине окна — её из запроса центра
        вычитаем).
        Прежде было жёстко 940×560: 105 px лишней высоты ≈ пять строк
        списка. Зависит от надписей (язык, режим) — вызывается из
        _apply_language; возвращает (ширина, высота) и кладёт их в
        self._min_size."""
        root = self.root
        root.update_idletasks()
        top = self.radio_zcode.master
        main = self.tree.master.master
        actions = self.btn_select_all.master
        saved = self.status_lbl.cget("text")
        self.status_lbl.configure(text="")
        root.update_idletasks()
        actions_w = actions.winfo_reqwidth()
        self.status_lbl.configure(text=saved)
        min_w = max(top.winfo_reqwidth(), actions_w,
                    main.winfo_reqwidth() - self.tree.winfo_reqwidth()
                    + sum(tree_min_widths().values()))
        min_h = (top.winfo_reqheight() + main.winfo_reqheight()
                 + actions.winfo_reqheight())
        root.minsize(min_w, min_h)
        self._min_size = (min_w, min_h)
        return min_w, min_h

    def _restore_geometry(self) -> None:
        """Восстановить геометрию окна из конфига: строка вида
        «Ш×В+X+Y» (проверка _GEOMETRY_RE) — применить (сохранённая
        геометрия имеет приоритет; ниже минимума её удержит minsize);
        иначе — 2.35rc (bug79): первый запуск без файлов настроек —
        окно МИНИМАЛЬНОГО размера, при котором видны все элементы
        (_update_minsize; прежде оставался размер Tk «по запросу», а
        таблица запрашивала сумму ширин по умолчанию — окно было
        1281×560). Положение не задаём — его выбирает система."""
        min_w, min_h = self._update_minsize()
        geometry = self.cfg.get("window_geometry", "")
        if geometry and _GEOMETRY_RE.match(geometry):
            self.root.geometry(geometry)
        else:
            self.root.geometry(f"{min_w}x{min_h}")

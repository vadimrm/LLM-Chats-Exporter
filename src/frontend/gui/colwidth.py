# -*- coding: utf-8 -*-
"""Ширины столбцов списка чатов (2.35rc, bug77 — алгоритм владельца, слова
17.12.2026; 2.36rc — число невидимых литер по самой обрезанной строке):
при РАСШИРЕНИИ выбирается один столбец с наибольшим числом невидимых
(или частично видимых) литер и расширяется, пока в нём не станет видно на
одну литеру больше; потом столбец выбирается заново. Когда во всех
столбцах всё видно — дальнейшее расширение и любое сжатие идут
пропорционально текущим ширинам столбцов (при сжатии невидимые литеры не
считают).

Число невидимых литер СТОЛБЦА (2.36rc, исправление bug77) — по самой
обрезанной его строке: максимум по строкам разности «число литер − число
видимых» (hidden_letters). В 2.35rc была сумма по всем строкам списка:
дата — одинаковая строка в каждой строке списка — обрезана на одну литеру,
и по литере с каждой из сотен строк столбец «Обновлён» набирал больше,
чем столбец с названиями, обрезанными на десятки литер, и растёт первым
(замечание владельца 3 к ver. 2.35: «другие столбцы должны быть первыми
в приоритете»).

Чистая арифметика без Tk: всё в пикселях целыми числами; таблица
(gui/table.py) меряет тексты шрифтом таблицы и передаёт их сюда.
Модель литеры приблизительная (слова владельца: «не нужно слишком
точно… достаточно 10 % от ширины литер или 2 пикселя — то, что больше»):
литеры одной строки считаются одной ширины — ширина текста, делённая на
число литер; литера видна, когда в столбце помещается БОЛЬШЕ
max(10 % её ширины, 2 px) её ширины (видна частично — считается
невидимой).

2.36rc (bug80) здесь же: тяга границы столбцов (drag_widths),
сохранённые в настройках ширины (valid_saved — проверка, fit_widths —
подгонка под окно при старте). 2.38rc (bug81): при тяге через столбец,
который уже минимальной ширины, сжимается следующий за ним — вплоть до
края таблицы (drag_widths)."""

from __future__ import annotations

from bisect import bisect_left

LETTER_SHARE = 0.10     # доля ширины литеры: видна, если видно больше
LETTER_MIN_PX = 2       # … или больше этого числа пикселей (что больше)
CELL_PAD = 8            # поля ячейки столбца — как в _measure_columns
MAX_WIDTH = 20000       # 2.36rc: больше — не ширина столбца, а мусор настроек


def letter_bounds(text_px: int, letters: int) -> list[float]:
    """Границы видимости литер одной строки: литера i (счёт с нуля)
    видна, когда внутренняя ширина столбца (ширина столбца минус поля
    ячейки) БОЛЬШЕ bounds[i] = i·cw + max(0,1·cw, 2), где cw = ширина
    текста / число литер. Последняя граница меньше ширины текста —
    столбец нужной ширины (текст + поля) показывает все литеры."""
    if letters <= 0 or text_px <= 0:
        return []
    cw = text_px / letters
    least = max(LETTER_SHARE * cw, LETTER_MIN_PX)
    return [i * cw + least for i in range(letters)]


def make_cells(cells: dict[str, list[tuple[int, int]]]) -> dict[str, list[list[float]]]:
    """План списка по строкам: столбец → границы литер каждой показанной
    строки (cells: столбец → [(ширина текста, число литер), …]). Строится
    один раз на список — им распоряжается grow_widths и hidden_letters
    (gui/table._hidden_plan)."""
    return {name: [letter_bounds(px, n) for px, n in rows]
            for name, rows in cells.items()}


def make_plan(cells: dict[str, list[tuple[int, int]]]) -> dict[str, list[float]]:
    """План списка — по столбцу все границы литер всех показанных строк
    одним списком по возрастанию (общий счёт литер столбца: всего −
    видимых, visible_count). Строки по отдельности — make_cells."""
    return {name: sorted(bound for row in plan for bound in row)
            for name, plan in make_cells(cells).items()}


def visible_count(bounds: list[float], column_width: int) -> int:
    """Число видимых литер при ширине column_width (границы — одной строки
    из letter_bounds либо общий список из make_plan)."""
    return bisect_left(bounds, column_width - CELL_PAD)


def hidden_letters(rows: list[list[float]], column_width: int) -> int:
    """Число невидимых (или частично видимых) литер СТОЛБЦА при ширине
    column_width — по самой обрезанной его строке (2.36rc, bug77): максимум
    по строкам разности «число литер − число видимых»; rows — план столбца
    из make_cells. Строк нет — 0."""
    inner = column_width - CELL_PAD
    return max((len(b) - bisect_left(b, inner) for b in rows), default=0)


def scale_widths(order: list[str], widths: dict[str, int], rest_new: int,
                 min_width: int) -> dict[str, int]:
    """Пропорционально: все столбцы на один коэффициент, сумма равна
    rest_new; при сжатии — не меньше min_width; округлительная разница —
    последнему столбцу (как в таблице с 2.29b)."""
    ratio = rest_new / (sum(widths[name] for name in order) or 1)
    new = {name: max(min_width, round(widths[name] * ratio))
           for name in order}
    diff = rest_new - sum(new.values())
    if diff:
        last = order[-1]
        new[last] = max(min_width, new[last] + diff)
    return new


def grow_widths(order: list[str], widths: dict[str, int],
                plan: dict[str, list[list[float]]], extra: int,
                min_width: int) -> dict[str, int]:
    """Расширение на extra пикселей по числу невидимых литер (алгоритм
    владельца, 2.35rc; 2.36rc — число по самой обрезанной строке,
    hidden_letters). order — столбцы слева направо; widths — нынешние
    ширины; plan — границы литер по строкам (make_cells).

    Пока extra не исчерпан и не всё видно: берётся столбец с наибольшим
    числом невидимых литер (при равенстве — первый по порядку) и
    расширяется ровно до той ширины, где в самой обрезанной его строке
    становится видна ещё одна литера (шаг не больше ширины литеры + 2 px;
    строк с наибольшим обрезом несколько — до ближайшей следующей литеры);
    если до следующей литеры не хватает — столбец получает остаток (литера
    остаётся частично видной, то есть невидимой). Когда во всех столбцах
    всё видно — остаток делится пропорционально текущим ширинам
    (scale_widths). Сумма новых ширин равна прежней сумме + extra."""
    count = len(order)
    inner = [widths[name] - CELL_PAD for name in order]
    rows = [list(plan.get(name, ())) for name in order]
    visible = [[bisect_left(b, inner[i]) for b in rows[i]]
               for i in range(count)]
    deficit = [max((len(rows[i][k]) - visible[i][k]
                    for k in range(len(rows[i]))), default=0)
               for i in range(count)]
    budget = extra
    while budget > 0:
        best = max(range(count), key=lambda i: deficit[i])
        if deficit[best] <= 0:
            break                       # во всех столбцах всё видно
        top = deficit[best]
        need = min(int(rows[best][k][visible[best][k]]) + 1 - inner[best]
                   for k in range(len(rows[best]))
                   if len(rows[best][k]) - visible[best][k] == top)
        need = min(need, budget)
        inner[best] += need
        budget -= need
        visible[best] = [bisect_left(b, inner[best]) for b in rows[best]]
        deficit[best] = max((len(b) - v
                             for b, v in zip(rows[best], visible[best])),
                            default=0)
    new = {name: inner[i] + CELL_PAD for i, name in enumerate(order)}
    if budget > 0:
        new = scale_widths(order, new, sum(new.values()) + budget,
                           min_width)
    return new


def fit_widths(order: list[str], old_widths: dict[str, int], rest_new: int,
               plan: dict[str, list[list[float]]],
               min_width: int) -> dict[str, int]:
    """Столбцы под новую ширину rest_new (2.36rc): стало шире — добавка по
    невидимым литерам (grow_widths), уже — все пропорционально
    (scale_widths); округлительная разница — последнему столбцу, сумма
    равна rest_new. Так список следует за окном (gui/table._fit_columns)
    и так же сохранённые ширины подгоняются под окно при старте (bug80)."""
    rest_old = sum(old_widths[name] for name in order)
    if rest_new > rest_old:
        new = grow_widths(order, old_widths, plan, rest_new - rest_old,
                          min_width)
    else:
        new = scale_widths(order, old_widths, rest_new, min_width)
    diff = rest_new - sum(new.values())
    if diff:
        last = order[-1]
        new[last] = max(min_width, new[last] + diff)
    return new


def drag_widths(order: list[str], widths: dict[str, int], index: int,
                dx: int, min_widths: dict[str, int]) -> dict[str, int]:
    """Тяга границы (2.36rc, bug80; 2.38rc, bug81 — через несжимаемые
    столбцы): граница правее столбца order[index] сдвинута на dx пикселей
    (вправо — положительно). Сумма ширин прежняя, то есть правая граница
    последнего столбца на месте; ни один столбец не уже своего минимума.

    Алгоритм (решение владельца, 17.12.2026): освобождённое место получает
    столбец по ту сторону границы, в которую тянут, а отдают его столбцы
    по другую сторону — начиная с соседнего, каждый сколько может (до
    своего минимума); сосед уже минимален — сжимается следующий за ним, и
    так далее по порядку до края таблицы.
    - вправо (dx > 0): растёт левый столбец order[index], отдают столбцы
      справа от границы — order[index + 1] и далее;
    - влево (dx < 0): сжимаются столбцы слева от границы — order[index] и
      далее влево, всё освобождённое получает правый order[index + 1].
    С той стороны сжимать некому — граница стоит: сдвиг только на то, что
    нашлось. Граница правее последнего столбца — край окна: не тянется,
    ширины те же."""
    new = dict(widths)
    if not 0 <= index < len(order) - 1:
        return new
    if dx > 0:
        getters, givers = order[index:index + 1], order[index + 1:]
    else:
        getters, givers = order[index + 1:index + 2], order[index::-1]
    need, moved = abs(dx), 0
    for name in givers:
        slack = new[name] - min_widths[name]
        if slack <= 0:
            continue  # столбец уже минимальной ширины — следующий за ним
        take = min(slack, need - moved)
        new[name] -= take
        moved += take
        if moved == need:
            break
    if moved:
        new[getters[0]] += moved
    return new


def valid_saved(saved: object, names: list[str],
                min_widths: dict[str, int]) -> dict[str, int] | None:
    """Сохранённые в настройках ширины (2.36rc, bug80): словарь ровно по
    столбцам names, каждая ширина — целое от минимума столбца до
    MAX_WIDTH; иначе (пусто, чужой набор столбцов, мусор) — None, и список
    стартует по ширинам по умолчанию. Ширины в файле не критичны: мусор в
    них портит только их, а не весь файл настроек."""
    if not isinstance(saved, dict) or set(saved) != set(names):
        return None
    if not all(isinstance(v, int) and not isinstance(v, bool)
               and min_widths[name] <= v <= MAX_WIDTH
               for name, v in saved.items()):
        return None
    return dict(saved)

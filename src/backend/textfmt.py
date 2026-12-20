# -*- coding: utf-8 -*-
"""Общее форматирование текста для движков экспорта (раунд 2.01b, фаза A).

Сюда вынесено то, что дословно повторялось в движках AutoClaw и ZCode
(а часть была только в одном из них, но по смыслу общая). Тела и
результаты — как в коде 2.00: значения на фиксированном наборе входов
записаны в frontend/tests/golden_textfmt.json и проверяются
tests/test_structure.py.

Язык здесь — параметр lang — НОМЕР языкового файла («1» русский,
«2» английский, «3» китайский; WT20, 2.27b; раньше — имя ru/en/zh), а
не состояние модуля. Движки получают его от адаптера (options.lang —
п.1.4 плана; AutoClaw 2.16b, ZCode 2.17b) и передают дальше; короткие
обёртки вида fmt_num(n) -> textfmt.fmt_num(n, LANG) из движков удалены.

Функция времени ms_to_dt добавлена в раунде 2.03b (фаза B): под этим же
именем её зовёт движок ZCode для своих отметок времени, а filekit — для
даты в имени файла. Её золотые значения лежат в golden_203b.json.

Функция wrap_txt добавлена в раунде 2.30b (WT30): принудительный перенос
строк TXT-файла не длиннее 120 литер. Зовёт её filekit.write_export —
одна точка на все TXT-выходы программы (оба движка, одиночные чаты и
паки), поэтому у самой функции золотых значений нет — правило проверяют
юнит-проверки test_txt_wrap_230b и сверка с эталоном.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
import labels  # раунд 2.06b, фаза F: надпись «обрезано» (общий ключ truncated)
import langfmt  # 2.28b (WT20, этап 2): оформление чисел и слов — один модуль

# Эпоха ZCode: начало счёта миллисекунд (1 января 1970, UTC). Момент из
# числа эпохи считается арифметикой от неё (bug6): системный fromtimestamp
# на Windows не берёт отрицательные и далёкие значения даже с поясом UTC.
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)



def plural(n: int, one: str, few: str, many: str) -> str:
    """Русская форма слова по числу: 1 запрос, 2 запроса, 5 запросов.
    Алгоритм — в langfmt.plural (2.28b: оформление собрано в одном
    модуле); здесь и в движках — обёртки."""
    return langfmt.plural(n, one, few, many)


# ------------------------------------------------------------- числа


def fmt_num(n: int, lang: str) -> str:
    """Целое число с разделителем тысяч: «16 161» (номера 1 и 3),
    «16,161» (номер 2). Алгоритм — в langfmt.fmt_num (2.28b)."""
    return langfmt.fmt_num(n, lang)


def n_tokens(n: int, lang: str) -> str:
    """Число токенов словом: «32 362 токена» (1), «1 token» (2), номер 3 —
    только число. Алгоритм — в langfmt.n_tokens (2.28b)."""
    return langfmt.n_tokens(n, lang)


def fmt_window(n: int, lang: str) -> str:
    """Окно контекста в токенах, кратко: «1М» для 1 048 576, «512К» (р62).
    Алгоритм — в langfmt.fmt_window (2.28b)."""
    return langfmt.fmt_window(n, lang)


def fmt_compact_k(n: int, lang: str) -> str:
    """Порог автосжатия в тысячах токенов: 811622 -> «812 К» (р62, формат
    владельца). Алгоритм — в langfmt.fmt_compact_k (2.28b)."""
    return langfmt.fmt_compact_k(n, lang)


def fmt_pct(part: int, whole: int) -> str:
    """Доля в процентах: «1.5%» — одна десятая, если меньше 10 %; иначе
    целый процент, «77%» (р62). Алгоритм — в langfmt.fmt_pct (2.28b)."""
    return langfmt.fmt_pct(part, whole)


# ------------------------------------------------------------- время


def to_local_or_utc(dt: datetime) -> datetime:
    """Момент в местном поясе; дата вне диапазона системной функции времени
    (Windows не берёт даты раньше 1970 и позже 3000-го — OSError) — по UTC
    (KNOWN_BUGS bug6, исправлено в 2.13b; допущение 5: даты вне диапазона
    считаются по UTC).

    Алгоритм: обычный astimezone() в местный пояс; OSError — тот же момент
    в UTC: у записи с поясом арифметика поясов чистая, у записи без пояса
    пояс UTC проставляется прежде (настенное время считается UTC-временем).
    """
    try:
        return dt.astimezone()
    except OSError:
        if not dt.tzinfo:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)


def ms_to_dt(ms: int) -> datetime | None:
    """Момент времени в местном поясе из числа эпохи в миллисекундах —
    так хранит время ZCode (time_created, time_updated, отметки ходов).
    Из него движок собирает удобочитаемое время (local_time, iso_time),
    а filekit — дату в имени файла.

    Алгоритм:
    1) пустое значение (None, 0, False, пустая строка, пустой словарь) —
       None;
    2) превратить значение в целое число (строка цифр тоже годится) и
       прибавить к эпохе как миллисекунды (EPOCH + timedelta) — чистая
       арифметика, без системных вызовов; пояс — местный либо UTC для дат
       вне диапазона (to_local_or_utc, bug6);
    3) не бросать ошибку выше, а вернуть None: ValueError (буквы вместо
       числа), OverflowError (число слишком велико даже для арифметики).
       TypeError (в значении список) не ловится и уходит выше — так в
       оригинале движка (раунд 2.03b).
    """
    if not ms:
        return None
    try:
        return to_local_or_utc(EPOCH + timedelta(milliseconds=int(ms)))
    except (ValueError, OverflowError):
        return None


def fmt_duration(secs: int, lang: str) -> str:
    """Время работы модели для человека: «0.8 сек», «15 сек», «2 мин 12 сек»,
    «1 час 5 мин» (р62, я5). Алгоритм — в langfmt.fmt_duration (2.28b)."""
    return langfmt.fmt_duration(secs, lang)


# ------------------------------------------------------------- текст


def underline(line: str) -> str:
    """Строка из дефисов длиной в заголовок — замена крупного шрифта md-
    заголовков в TXT (р62, я3/я4).

    Алгоритм: взять строку без концевых пробелов, поставить по одному
    дефису на символ и добавить перевод строки. Пустая строка даёт один
    перевод строки.
    """
    return "-" * len(line.rstrip()) + "\n"


# ------------------------------------------------------------- текст: снятие Markdown

# Что ловит каждое выражение — в алгоритме md_to_text ниже (шаги 2-6);
# имена и образцы перенесены из движков без изменений.
CODE_FENCE_RE = re.compile(r"^[ \t]*```[^\n]*\n(.*?)^[ \t]*```[ \t]*$", re.S | re.M)
TABLE_SEP_RE = re.compile(r"^\s*\|?[\s:\-|]+\|[\s:\-|]*$", re.M)
HEADING_RE = re.compile(r"^[ \t]{0,3}#{1,6}[ \t]+", re.M)
QUOTE_RE = re.compile(r"^[ \t]{0,3}>[ \t]?", re.M)
BULLET_RE = re.compile(r"^([ \t]*)[-*+][ \t]+", re.M)
# 2.33b (bug51): маркер «2)» — как в окне: пункт списка с номером «2.»
ORDERED_PAREN_RE = re.compile(r"^([ \t]*)(\d+)\)[ \t]+", re.M)
RULE_RE = re.compile(r"^[ \t]{0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$", re.M)
IMAGE_RE = re.compile(r"(?<!\\)!\[([^\]]*)\]\(([^)]*)\)")
LINK_RE = re.compile(r"(?<!\\)\[([^\]]+)\]\(([^)]+)\)")
# 2.33b (bug49/51): у жирного, курсива, зачёркивания, кода и ссылок
# открывающий знак не экранирован («\*звёздочка» — буквальная звёздочка,
# оформления не начинает; слеш снимается в конце, вне кода)
BOLD_RE = re.compile(r"(?<!\\)(?<!\w)(\*\*|__)(?=\S)(.+?)(?<=\S)(?<!\\)\1(?!\w)", re.M)
POWER_RE = re.compile(r"(?<=\w)\*\*(?=\w)")
POWER_PLACEHOLDER = "\x00pow\x00"
STRAY_BOLD_RE = re.compile(r"(?<![\*\\])\*\*(?!\*)(?=\s|$)")
STRAY_TICKS_RE = re.compile(r"(?<!\\)`")
STRAY_STRIKE_RE = re.compile(r"(?<!\\)~~(?=\s|$)")
STRIKE_RE = re.compile(r"(?<!\\)~~(?=\S)(.+?)(?<=\S)~~", re.S)
ITALIC_STAR_RE = re.compile(r"(?<!\\)\*(?!\s)([^*\n]+?)(?<![\s\\])\*(?!\*)")
ITALIC_UND_RE = re.compile(r"(?<![\w_\\])_(?!\s)([^_\n]+?)(?<![\s\\])_(?![\w_])")
# 2.33b (bug70): закрывающая кавычка код-спана — пара к открывающей
# (слеш в конце содержимого — буквальный знак; «\`» вне испана код
# не открывает и не закрывает — С9)
INLINE_CODE_RE = re.compile(r"(?<!\\)`+([^`\n]*)`+")
# Снятие слешей экранирования Markdown: знак буквальный (bug49);
# ASCII-пунктуация, знак после слеша
MD_ESC_RE = re.compile(r"\\([!-/:-@[-`{-~])")
BLANKS_RE = re.compile(r"\n{3,}")


def md_to_text(text: str) -> str:
    """Снимает Markdown-разметку, оставляя читаемый текст (для экспорта в TXT).

    Алгоритм (порядок шагов существенен: каждый работает с результатом
    предыдущего):
    1) пустой текст — пустая строка;
    2) блоки кода в тройных кавычках вынуть и спрятать за служебные метки
       (символ с кодом 0, подобранное слово, номер, снова символ 0), чтобы
       чистка разметки не трогала код. Слово метки подбирается: такого
       «слово+номер» в самом тексте нет (bug1, исправлено в 2.13b). Каждый
       блок станет «язык», затем «{», код, «}» — каждый с новой строки;
       без языка строка языка опускается; пустые строки в конце блока
       отбрасываются;
    3) таблицы: строка «| a | b |» превращается в «a — b» (пустые ячейки
       пропускаются), строка-разделитель «|---|---|» удаляется;
    4) по очереди регулярными выражениями: убрать маркеры заголовков
       (решётки только тогда, когда за ними есть пробел), линии «---»,
       «***», «___» заменить на 60 дефисов, убрать знак цитаты «>»,
       маркеры списков «-», «*», «+» заменить на «• » (отступ строки
       сохраняется; 2.33b, bug51: маркер «2)» — номером «2.», как в
       окне), картинку «![подпись](адрес)» заменить подписью, а
       если её нет — адресом, ссылку «[текст](адрес)» — на «текст
       (адрес)»; код-спаны «`…`» спрятать за плейсхолдеры — содержимое
       (с слешами экранирования, как в окне) не трогают чистка и снятие
       слешей; у ссылок, жирного, курсива, зачёркивания и кода
       открывающий знак не экранирован — «\\*» буквальная звёздочка,
       оформления не начинает (2.33b, bug49/51);
    5) «**» между буквами и цифрами (степень 2**3) спрятать за метку,
       чтобы не принять за жирный шрифт; снять жирный шрифт (**…** и
       __…__), зачёркивание (~~…~~), отдельные «*…*» и «_…_» (не трогая
       подчёркивания внутри слов: snake_case, __init__; «а *** б»
       сохраняется), убрать лишние «**» и «~~»; вернуть степени;
    6) убрать оставшиеся необратные кавычки, снять слеши экранирования
       Markdown — знак буквальный («1\\.» — «1.», bug49), три и больше
       переводов строки подряд сжать до двух, вернуть блоки кода и
       код-спаны на место, снять переводы строк по краям.

    Чужая метка из прежнего «подводного камня» больше не страшна: слово
    метки подбирается, поэтому служебная метка не совпадает ни с чем в
    тексте — поддельная метка в чате проходит как обычный текст (bug1,
    исправлено в 2.13b; раньше IndexError или подмена блока).
    """
    if not text:
        return ""

    # р62 (я9): блоки кода в txt — язык отдельной строкой, код в
    # фигурных скобках («python { … }»; без языка — «{ … }»). Блок
    # целиком прячем в плейсхолдер: чистки разметки не трогают код
    # (прежде «#»-комментарии и «**» внутри кода снимались).
    fences: list[str] = []

    # bug1 (шаг 2.1, 2.13b): слово метки наращивается, пока в тексте
    # встречается чужая метка «слово+цифры» в NUL: раньше слово было
    # фиксированным (FENCE), и чужая метка в чате давала IndexError
    # или подменяла текст чужим блоком кода.
    word = "FENCE"
    while re.search("\x00" + word + r"\d+\x00", text):
        word += "x"

    def _fence(m: re.Match) -> str:
        """Блок кода спрятать в плейсхолдер NUL+слово+n+NUL (слово
        подобрано выше — такой метки в тексте нет; n — номер в списке
        fences); сам блок — заголовок языка и код в фигурных скобках —
        дописать в fences."""
        lang = m.group(0).split("\n")[0].strip()[3:].strip()
        head = (lang + "\n") if lang else ""
        fences.append(head + "{\n" + m.group(1).rstrip("\n") + "\n}")
        return "\x00{}{}\x00".format(word, len(fences) - 1)

    text = CODE_FENCE_RE.sub(_fence, text)

    lines = text.split("\n")
    table_rows: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("|") and stripped.endswith("|"):
            if TABLE_SEP_RE.match(stripped):
                continue
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            table_rows.append(" — ".join(c for c in cells if c))
        else:
            table_rows.append(line)
    text = "\n".join(table_rows)

    text = HEADING_RE.sub("", text)
    text = RULE_RE.sub("-" * 60, text)
    text = QUOTE_RE.sub("", text)
    text = BULLET_RE.sub(lambda m: m.group(1) + "• ", text)
    # 2.33b (bug51): «2)» в начале строки — маркер пункта, как в окне —
    # печатается номером «2.» (решение агента по образцу окна, карточка
    # bug51 — окно показывает «2.»)
    text = ORDERED_PAREN_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}. ", text)
    text = IMAGE_RE.sub(lambda m: (m.group(1) or m.group(2)), text)
    text = LINK_RE.sub(lambda m: f"{m.group(1)} ({m.group(2)})", text)
    # 2.33b: код-спаны — в плейсхолдеры: содержимое (с слешами
    # экранирования, как в окне) не трогают чистка разметки и снятие
    # слешей; кавычки снимаются, как прежде (2.30b-поведение строки)
    codes: list[str] = []
    text = INLINE_CODE_RE.sub(
        lambda m: codes.append(m.group(1))
        or "\x00{}{}\x00".format(word, 100000 + len(codes) - 1), text)
    text = POWER_RE.sub(POWER_PLACEHOLDER, text)
    text = BOLD_RE.sub(lambda m: m.group(2), text)
    text = STRIKE_RE.sub(lambda m: m.group(1), text)
    text = STRAY_BOLD_RE.sub("", text)
    text = STRAY_STRIKE_RE.sub("", text)
    text = ITALIC_STAR_RE.sub(lambda m: m.group(1), text)
    text = ITALIC_UND_RE.sub(lambda m: m.group(1), text)
    text = text.replace(POWER_PLACEHOLDER, "**")
    text = STRAY_TICKS_RE.sub("", text)
    # 2.33b (bug49): слеш экранирования снимается, знак буквальный —
    # вне блоков кода и код-спанов (они ещё спрятаны за плейсхолдерами)
    text = MD_ESC_RE.sub(r"\1", text)
    text = BLANKS_RE.sub("\n\n", text)
    # р62 (я9): вернуть блоки кода (язык + { … }); слово то же, что при
    # прятании, — чужих меток с этим словом в тексте нет (bug1);
    # 2.33b: тем же словом возвращаются код-спаны (номера с 100000)
    def _restore(m: "re.Match") -> str:
        n = int(m.group(1))
        return fences[n] if n < 100000 else codes[n - 100000]

    text = re.sub("\x00" + word + r"(\d+)\x00", _restore, text)
    return text.strip("\n")


def chars_size(text: str, lang: str) -> str:
    """Число литер текста с единицей: «123 симв.» — размер для приписки
    «обрезано» (clip). До раунда 2.06b — human_size движка AutoClaw.

    Алгоритм: длина текста и надпись chars_size (labels COMMON) на языке
    lang — «{n} симв.» / «{n} chars» / «{n} 个字符» (bug13, исправлено
    в 2.14b: прежде единица была вшита по-русски на всех языках)."""
    return labels.common("chars_size", lang, n=len(text))


def clip(text: str | None, limit: int, lang: str) -> str:
    """Обрезка длинного текста с припиской «обрезано» (р63, я4): так
    ограничивается и результат инструмента, и его вызов. До раунда 2.06b —
    две дословно одинаковые копии в движках: clip у ZCode, _clip у AutoClaw.

    Алгоритм:
    1) текста нет (None) — пустая строка;
    2) лимит 0 и меньше — без ограничения (2.38rc, слово владельца
       18.12.2026: 0 в поле «Максимальная длина, литер» — «без лимита»):
       текст как есть; в пределах лимита — тоже как есть;
    3) длиннее лимита — первые limit литер, перевод строки и надпись
       truncated (labels.common) с размером исходного текста — chars_size
       на том же языке.
    lang — язык подписей: движки получают его от адаптера
    (options.lang — п.1.4 плана)."""
    if text is None:
        return ""
    if limit <= 0 or len(text) <= limit:
        return text
    return text[:limit] + "\n" + labels.common("truncated", lang,
                                               size=chars_size(text, lang))


# ---------------------------------------- текст: перенос строк TXT (WT30)

# 2.30b (WT30), решение владельца (окончательное): в TXT-файле экспорта
# одна строка — не длиннее 120 литер, дальше принудительный перенос.
# Предел и знаки, после которых разрыв делают, оставляя знак в конце
# куска; пробел в месте разрыва поглощается, дефис годится только с
# пробелом сразу за ним (запись « - » в роли тире).
TXT_WRAP_LIMIT = 120
TXT_WRAP_STOPS = ".;…!?—"


def _txt_space(ch: str) -> bool:
    """Пробельный знак Юникода, кроме табуляции: только такой знак —
    место разрыва из пробельных (табуляция — обычный знак текста, один
    знак при счёте длины, но не место разрыва)."""
    return ch.isspace() and ch != "\t"


def _txt_has_alnum(first: int, head_len: int, last: int, start: int) -> bool:
    """Годен ли разрыв по правилу «в каждом куске есть буква или цифра»:
    в голове (первые head_len знаков) и в остатке (с знака start, после
    пропускания пробелов). first — знак первой буквы/цифры куска,
    last — последней; кусок без единой буквы или цифры (одинокий «-»
    или «—», например сразу за маркером строки списка) места не даёт."""
    return first < head_len and last >= start


def wrap_txt(text: str) -> str:
    """Принудительный перенос строк TXT-файла не длиннее 120 литер
    (2.30b, WT30; решение владельца — окончательное). Правило одно для
    всего TXT: шапка (длинные пути), текст, таблицы, блоки кода и
    инструментов; для MD, JSON и HTML не вызывается.

    Правило (знак — один символ Юникода, табуляция — один знак):
    1) переносится каждая строка длиннее 120 знаков; 120 и короче — как
       есть; строка из одних пробельных знаков не трогается;
    2) место разрыва — последнее подходящее среди первых 120 знаков
       (кусок выходит не длиннее 120): пробел (любой пробельный символ
       Юникода, кроме табуляции) поглощается — место из пробелов одно
       на серию, первый пробел серии, и уходит вся серия (пробел
       разрыва и пробелы в начале следующего куска: кусок начинается
       со следующего слова, в конце куска пробелов не остаётся);
       знаки «. ; … ! ?» и тире «—» остаются в конце куска; дефис «-» —
       только если сразу за ним пробел (запись « - » в роли тире),
       тоже остаётся; внутри слов, дат и ключей («что-то»,
       «2026-12-09», «--force») дефис места не даёт;
    3) подходящего места нет — разрыв ровно на 120-м знаке (пробелы за
       разрывом не пропускаются: пропуск — только у подходящего места);
    4) место, оставляющее кусок без единой буквы или цифры, не годится
       (проверяются оба куска разрыва);
    5) перенесённый кусок — с начала строки, без отступа и без значка;
       к нему правило применяется снова, пока строка не кончится.

    Вызывается один раз для готового тела файла (filekit.write_export,
    после канона концов строк — разделитель только «\n»): одна точка на
    все TXT-выходы, оба движка, одиночные чаты и паки, после футера.
    Проход по знакам, без регулярных выражений; на длинной строке
    пригодность каждого места решается по первой и последней букве/цифре
    куска (_txt_has_alnum) — без прохода по всему остатку на каждого
    кандидата (строка в сто тысяч знаков — тысячи раз быстрее).
    """
    out: list[str] = []
    for line in text.split("\n"):
        if len(line) <= TXT_WRAP_LIMIT or not line.strip():
            out.append(line)  # короткая или из одних пробелов — как есть
            continue
        piece = line
        while len(piece) > TXT_WRAP_LIMIT:
            # первая и последняя буква/цифра куска: пригодность мест
            # решается мгновенно (кусок без букв — разрыв не годится)
            first = -1
            for j, ch in enumerate(piece):
                if ch.isalnum():
                    first = j
                    break
            last = len(piece) - 1
            while last >= 0 and not piece[last].isalnum():
                last -= 1
            brk = -1       # знак последнего подходящего места
            kept = False   # знак остаётся в конце куска (не поглощён)
            for i in range(TXT_WRAP_LIMIT):
                ch = piece[i]
                if ch in TXT_WRAP_STOPS or (ch == "-"
                                            and _txt_space(piece[i + 1])):
                    keep, start = True, i + 1
                elif _txt_space(ch) and (i == 0
                                         or not piece[i - 1].isspace()):
                    # первый пробел серии: серия уходит целиком — пробел
                    # разрыва и пробелы в начале следующего куска
                    keep, start = False, i
                else:
                    continue
                if _txt_has_alnum(first, i + 1 if keep else i,
                                  last, start):
                    brk, kept = i, keep
            if brk < 0:  # подходящего места нет — ровно 120-й знак
                out.append(piece[:TXT_WRAP_LIMIT])
                piece = piece[TXT_WRAP_LIMIT:]
                continue
            out.append(piece[:brk + 1] if kept else piece[:brk])
            piece = piece[brk + 1 if kept else brk:].lstrip()
        out.append(piece)
    return "\n".join(out)


# ------------------------------------------------- служебные вставки ZCode

# Карточка 2 копилки (2.19b): ответы ZCode несут служебные вставки
# харнесса — ::code-comment{…}, ::zcode-file-citation{…}, ::visualize{…}.
# Вставка занимает строку целиком; атрибуты в фигурных скобках —
# name="value" (в кавычках, с экранированием \") или число без кавычек.
# Флажок «Добавлять вызов инструментов» сброшен — вместо вставок краткие
# строки (code_comments/file_ref/visual_block); поднят — дословно, как
# прежде. JSON не трогается: там вставка — данные.
INSERT_RE = re.compile(r"^::(code-comment|zcode-file-citation|visualize)\{(.*)\}$")
INSERT_ATTR_RE = re.compile(r'(\w+)=(?:"((?:[^"\\]|\\.)*)"|([^\s"}]+))')


def _insert_attrs(blob: str) -> dict[str, str]:
    """Атрибуты вставки из содержимого фигурных скобок: {имя: значение}.

    Значение в кавычках — экранированные \\" и \\\\ раскрываются; без
    кавычек — до пробела (числа start/end/priority)."""
    attrs: dict[str, str] = {}
    for m in INSERT_ATTR_RE.finditer(blob):
        if m.group(2) is not None:
            value = re.sub(r'\\(["\\])', r"\1", m.group(2))
        else:
            value = m.group(3)
        attrs[m.group(1)] = value
    return attrs


def _code_entry(attrs: dict[str, str]) -> str:
    """«файл:start–end» одной записи код-комментария (файл и строки из
    атрибутов file/start/end); без start — просто путь; end, равный
    start, не удваивается."""
    path = attrs.get("file") or ""
    start = attrs.get("start") or ""
    end = attrs.get("end") or ""
    if start and end and end != start:
        return f"{path}:{start}–{end}"
    if start:
        return f"{path}:{start}"
    return path


def service_chunks(text: str, *, lang: str) -> list[tuple[str, bool]]:
    """Разрезать текст ответа на куски: дословные и краткие (вставки).

    Алгоритм (карточка 2, 2.19b):
    1) построчно; строка-огрызок «```» переключает блок кода — внутри
       блока вставки не распознаются (это код);
    2) строка-вставка (::code-comment/::zcode-file-citation/::visualize
       с узнаваемыми атрибутами; иначе строка проходит как есть):
       - код-комментарии идут сериями (подряд, пустые строки между ними —
         внутри серии) — серии соответствует ОДНА краткая строка
         «Комментарии к коду (N): файл:start–end; …»;
       - ссылка на файл — «Файл: путь» (атрибут path или file);
       - интерактивный блок — «Интерактивный блок: путь» (path);
    3) кусок-вставка помечен True, дословные куски False; стыки кусков
       восстанавливаются переводом строки.
    Возвращает [(кусок, краткая_строка_да_нет)]."""
    lines = text.split("\n")
    chunks: list[tuple[str, bool]] = []
    seg: list[str] = []
    fence = False
    i, n = 0, len(lines)

    def flush() -> None:
        if seg:
            chunks.append(("\n".join(seg), False))
            seg.clear()

    def hit(line: str) -> tuple[str, dict[str, str]] | None:
        m = INSERT_RE.match(line.strip())
        if not m:
            return None
        return m.group(1), _insert_attrs(m.group(2))

    while i < n:
        stripped = lines[i].strip()
        if stripped.startswith("```"):
            fence = not fence
            seg.append(lines[i])
            i += 1
            continue
        if not fence:
            found = hit(lines[i])
            if found:
                kind, attrs = found
                if kind == "code-comment" and attrs.get("file"):
                    flush()
                    entries = [_code_entry(attrs)]
                    pending: list[str] = []
                    i += 1
                    while i < n:  # серия: подряд + пустые строки между
                        s2 = lines[i].strip()
                        if s2.startswith("```"):
                            break
                        found2 = hit(lines[i])
                        if found2 and found2[0] == "code-comment" \
                                and found2[1].get("file"):
                            entries.append(_code_entry(found2[1]))
                            pending.clear()
                        elif s2 == "":
                            pending.append(lines[i])
                        else:
                            break
                        i += 1
                    seg.extend(pending)  # пустые вне серии — назад в текст
                    chunks.append((labels.common("code_comments", lang,
                                                 n=len(entries)) + " "
                                   + "; ".join(entries), True))
                    continue
                if kind in ("zcode-file-citation", "visualize"):
                    path = attrs.get("path") or attrs.get("file") or ""
                    if path:
                        flush()
                        key = ("file_ref" if kind == "zcode-file-citation"
                               else "visual_block")
                        chunks.append((labels.common(key, lang, p=path),
                                       True))
                        i += 1
                        continue
        seg.append(lines[i])
        i += 1
    flush()
    return chunks or [(text, False)]


def service_md(text: str, *, brief: bool, lang: str) -> str:
    """Текст ответа для Markdown-экспорта с учётом вставок ZCode.

    brief=True (флажок «Добавлять вызов инструментов» сброшен) — вставки
    заменены краткими строками (service_chunks), остальной текст
    дословно; False — текст как есть (дословно, как прежде)."""
    if not brief:
        return text
    return "\n".join(chunk for chunk, _brief in
                     service_chunks(text, lang=lang))


def service_txt(text: str, *, brief: bool, lang: str) -> str:
    """Текст ответа для TXT-экспорта с учётом вставок ZCode.

    Распознавание — ДО превращения в текст (№карточки 2: путь с
    «__init__» в краткой строке не портится чисткой разметки), кроме
    блоков кода. brief=True — md_to_text только над дословными кусками,
    краткие строки идут как есть (стыки — через пустую строку);
    False — прежний путь: md_to_text всего текста."""
    if not brief:
        return md_to_text(text)
    parts = [chunk if is_brief else md_to_text(chunk)
             for chunk, is_brief in service_chunks(text, lang=lang)]
    return "\n\n".join(part for part in parts if part)

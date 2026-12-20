# -*- coding: utf-8 -*-
"""Оформление чисел и слов для экспорта — один модуль (WT20, этап 2,
2.28b): сюда собрано всё оформление, которое прежде было ветвлениями по
номеру языка в textfmt и движках.

ПРИНЦИП (решение владельца 30.11.2026): любое правило оформления — это
текст языкового файла; код знает только номер и берёт правило из файла
(ключи fmt_* в таблицах labels — labels.rows), а нет его в строках — из
встроенного запаса. 2.30b (языковые файлы): строки номера собирает
окно — файл загружен: его строки поверх встроенного АНГЛИЙСКОГО запаса
(номер 2); файла нет: встроенный запас номера. Недостающий ключ файла
всегда английский, каким бы ни был номер файла: «мы не знаем какой язык
содержится в каждом файле» (решение владельца 09.12.2026, правило
постоянное). Сами значения запаса — backend/labels.py, FMT: то, что
вшито в код 2.27b. Непонятное значение правила форм читается как «none»
— всегда первая форма, файл битым не считается (решение владельца
03.12.2026). Пустая форма слова или пустой разделитель печатаются
пустыми, без подстановки (решение владельца 30.11.2026: ключ есть —
любое значение норма).

Прежние имена функций (textfmt.fmt_num, autoclaw format_size и прочие)
остаются на своих местах обёртками с теми же сигнатурами — вызовы
меняются только внутри модулей.

Единицы и надписи (unit_b, h_context, none) функции берут из общего
запаса labels.common — по тем же ключам, что движки читают из своих
таблиц: надписи и оформление хранятся раздельно.

token_header_lines у движков разные (формат владельца р62 и р81) —
две функции: ac_token_header_lines (AutoClaw: окно и автосжатие) и
zc_token_header_lines (ZCode: доля от окна модели; окно передаёт
обёртка движка — таблица MODEL_WINDOWS живёт в его модуле).

Функции plural/fmt_pct переехали сюда в шаге 1 (алгоритм без языка);
прежде они жили в textfmt — их прежние имена тоже обёртки.
"""
from __future__ import annotations

import labels

# Правило выбора формы слова — конечный набор значений (5.3)
_RULES = ("one_few_many", "one_other", "none")


def _fmt(key: str, lang: str) -> str:
    """Значение ключа оформления из текстов языка: файл перекрывает запас
    — В ТОМ ЧИСЛЕ пустой строкой (пустая форма слова или разделитель
    печатается пустыми, решение владельца 30.11.2026); ключа в строках
    нет — встроенный английский (номер 2; 2.30b, языковые файлы: строки
    номера собирает окно — файл есть, его строки поверх английского
    запаса, — поэтому путь здесь подстраховочный); номер языка неизвестен
    (не файл и не 1–3) — строки запасного номера 1 (labels.rows), как
    прежде."""
    rows = labels.rows(lang)
    if key in rows:
        return rows[key]
    return labels.BUILTIN["2"][key]


def _template(key: str, lang: str, **fields) -> str:
    """Строка-шаблон из текстов языка с подстановкой полей (как у
    надписей — фигурные скобки). Ошибка подстановки (в правленом файле
    «срезаны» скобки или не хватает поля) — шаблон как есть: правленый
    файл не роняет программу (как i18n.tr)."""
    template = _fmt(key, lang)
    try:
        return template.format(**fields)
    except (KeyError, IndexError, ValueError):
        return template


def _form(n: int, one: str, few: str, many: str, lang: str) -> str:
    """Форма слова по числу и правилу fmt_plural_rule из текстов языка:
    one_few_many — русский алгоритм (plural); one_other — 1 → первая,
    иначе последняя («many»); none — всегда первая. Непонятное значение
    правила («one_few_meny») — «none», файл битым не считается (решение
    владельца 03.12.2026 — мягкий вариант)."""
    rule = _fmt("fmt_plural_rule", lang)
    if rule == "one_other":
        return one if n == 1 else many
    if rule == "one_few_many":
        return plural(n, one, few, many)
    return one


def _numbered(n: int, word: str, lang: str) -> str:
    """Число и слово через пробел («32 362 токена»); пустая форма слова
    печатается пустой — число остаётся одним («32 362», без подстановки
    запасного слова)."""
    return f"{fmt_num(n, lang)} {word}" if word else fmt_num(n, lang)


def html_lang(lang: str) -> str:
    """Значение атрибута <html lang> из текстов языка (ключ
    fmt_html_lang; прежде — словарь по номеру; незнакомый номер —
    запасной номер 1)."""
    return _fmt("fmt_html_lang", lang)


def plural(n: int, one: str, few: str, many: str) -> str:
    """Русская форма слова по числу: 1 запрос, 2 запроса, 5 запросов.

    Алгоритм:
    1) взять последнюю цифру числа (n10) и две последние (n100);
    2) n10 равна 1 и n100 не равна 11 — форма «один» (исключение: 11
       запросов, 21 запрос);
    3) n10 от 2 до 4 и n100 не от 12 до 14 — форма «несколько»
       (исключение: 12–14 запросов);
    4) иначе — форма «много».
    Все три формы передаются аргументами, поэтому функция годится для
    любого слова; от языка не зависит. Переехала из textfmt (2.28b).
    """
    n10, n100 = n % 10, n % 100
    if n10 == 1 and n100 != 11:
        return one
    if 2 <= n10 <= 4 and not 12 <= n100 <= 14:
        return few
    return many


def subagent_word(lang: str) -> str:
    """Слово-пояснение безымянного субагента (dwf-актор, р64) из текстов
    языка (ключ fmt_subagent; прежде — словарь по номеру в
    zcode_export.model_label)."""
    return _fmt("fmt_subagent", lang)


# ------------------------------------------------------------- числа


def fmt_num(n: int, lang: str) -> str:
    """Целое число с разделителем тысяч из текстов языка
    (fmt_thousands): «16 161» (номера 1 и 3), «16,161» (номер 2).

    Алгоритм: отформатировать число с группировкой по три цифры (Python
    ставит запятые) и заменить запятые разделителем из файла. Знак
    сохраняется: «-4 567». Пустой разделитель — цифры подряд.
    """
    return f"{n:,}".replace(",", _fmt("fmt_thousands", lang))


def n_tokens(n: int, lang: str) -> str:
    """Число токенов словом из текстов языка: «32 362 токена» (1),
    «1 token» (2), номер 3 — только число (формы пустые, правило none).

    Алгоритм: форма слова fmt_token_one/few/many по правилу
    fmt_plural_rule; пустая форма — число без слова.
    """
    word = _form(n, _fmt("fmt_token_one", lang),
                 _fmt("fmt_token_few", lang),
                 _fmt("fmt_token_many", lang), lang)
    return _numbered(n, word, lang)


def fmt_window(n: int, lang: str) -> str:
    """Окно контекста в токенах, кратко: «1М» для 1 048 576, «512К» (р62).
    Буквы — из текстов языка (fmt_unit_m/fmt_unit_k).

    Алгоритм (К = 1024):
    1) n от 1 048 576 — мегабайты: n / 1 048 576 с одним знаком после
       запятой, причём «.0» отбрасывается («1М», «1.4М»);
    2) иначе — килобайты, округлённые до целого: 1023 даёт «1К»,
       1 048 575 — «1024К», 0 — «0К».
    """
    if n >= 1048576:
        value = n / 1048576
        text = f"{value:.1f}".replace(".0", "")
        return f"{text}{_fmt('fmt_unit_m', lang)}"
    return f"{round(n / 1024)}{_fmt('fmt_unit_k', lang)}"


def fmt_window_dec(n: int, lang: str) -> str:
    """Окно контекста ZCode кратно, десятичные единицы (2.38rc, bug82):
    «500К» для 500 000, «1М» для 1 000 000, «200К» для 200 000. Буквы —
    из текстов языка (fmt_unit_m/fmt_unit_k). У ZCode окна десятичные —
    так их называет GUI ZCode и владелец («500К», «1М»), поэтому
    К = 1000 и М = 1 000 000, не 1024 (fmt_window — окна AutoClaw).

    Алгоритм:
    1) n от 1 000 000 — мегабайты: n / 1 000 000 с одним знаком после
       запятой, причём «.0» отбрасывается («1М», «1.5М»);
    2) от 1 000 — килобайты, округлённые до целого («500К», «263К»);
    3) меньше 1 000 — просто число с разделителем (fmt_num)."""
    if n >= 1_000_000:
        value = n / 1_000_000
        text = f"{value:.1f}".replace(".0", "")
        return f"{text}{_fmt('fmt_unit_m', lang)}"
    if n >= 1000:
        return f"{int(n / 1000 + 0.5)}{_fmt('fmt_unit_k', lang)}"   # 262 500 → «263К»
    return fmt_num(n, lang)


def fmt_compact_k(n: int, lang: str) -> str:
    """Порог автосжатия в тысячах токенов: 811622 -> «812 К» (р62, формат
    владельца). Здесь К = 1000, как в GUI AutoClaw (не 1024). Буква —
    из текстов языка (fmt_unit_k).

    Алгоритм: меньше 1000 — просто число с разделителем (fmt_num);
    иначе — n / 1000, округлённое до целого, пробел и буква «К».
    999 999 даёт «1000 К».
    """
    if n < 1000:
        return fmt_num(n, lang)
    return f"{round(n / 1000)} {_fmt('fmt_unit_k', lang)}"


def fmt_pct(part: int, whole: int) -> str:
    """Доля в процентах: «1.5%» — одна десятая, если меньше 10 %; иначе
    целый процент, «77%» (р62).

    Алгоритм: процент = part / whole * 100; меньше 10 — одна десятая
    (округление форматирования: 9.96 даст «10.0%»); иначе обычное
    округление до целого. Языка не знает — знак % один для всех.
    Подводный камень: whole = 0 даёт ZeroDivisionError — вызывающий код
    обязан проверять знаменатель сам (в движках так и есть).
    Переехала из textfmt (2.28b).
    """
    pct = part / whole * 100
    if pct < 10:
        return f"{pct:.1f}%"
    return f"{round(pct)}%"


# ------------------------------------------------------------- время


def fmt_duration(secs: int, lang: str) -> str:
    """Время работы модели для человека: «0.8 сек», «15 сек», «2 мин 12 сек»,
    «1 час 5 мин» (р62, я5). Единицы — шаблоны из текстов языка
    (fmt_duration_s/m/h с полем {n}); между «мин» и «сек» — разделитель
    fmt_duration_sep (в китайском пустой: «2分12秒»).

    Алгоритм:
    1) превратить аргумент в число; не вышло (None, «abc», пустая строка) —
       пустая строка; отрицательное — считать нулём;
    2) меньше секунды — одна десятая: «0.5 сек» (округление может дать и
       «1.0 сек» — так в оригинале);
    3) иначе взять целое число секунд обычным округлением (59.5 сек уже
       даёт «1 мин»): меньше 60 — «15 сек»; меньше часа — «2 мин» и,
       если секунды не нулевые, «12 сек»; иначе — «1 час» и, если минуты
       не нулевые, «5 мин».
    """
    try:
        secs = float(secs)
    except (TypeError, ValueError):
        return ""
    if secs < 0:
        secs = 0.0
    sep = _fmt("fmt_duration_sep", lang)
    if secs < 1:
        return _template("fmt_duration_s", lang, n=f"{secs:.1f}")
    total = int(round(secs))
    if total < 60:
        return _template("fmt_duration_s", lang, n=total)
    m, s = divmod(total, 60)
    if total < 3600:
        return (_template("fmt_duration_m", lang, n=m)
                + (sep + _template("fmt_duration_s", lang, n=s) if s else ""))
    h, m = divmod(total // 60, 60)
    return (_template("fmt_duration_h", lang, n=h)
            + (sep + _template("fmt_duration_m", lang, n=m) if m else ""))


# ------------------------------------------------- размеры и строки шапки


def format_size(size: int | None, lang: str) -> str:
    """Размер файла человекочитаемо: «700 Б», «1,5 КБ», «12,3 МБ» — тип
    и размер файла в строке вложения (движок AutoClaw).

    Алгоритм:
    1) размера нет или он отрицателен — пустая строка;
    2) единицы — надписи unit_b, unit_kb, unit_mb (labels.common: те же
       ключи, что в таблице движка); знак дроби — из текстов языка
       (fmt_decimal: номер 1 — запятая, остальные — точка);
    3) до 1024 — целое число и мелкая единица; до мегабайта — одна десятая
       и килобайты; дальше — одна десятая и мегабайты.
    """
    if not size or size < 0:
        return ""
    dot = _fmt("fmt_decimal", lang)
    if size < 1024:
        return f"{size} {labels.common('unit_b', lang)}"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} {labels.common('unit_kb', lang)}".replace(".", dot)
    return f"{size / (1024 * 1024):.1f} {labels.common('unit_mb', lang)}".replace(".", dot)


def messages_line(requests: int, answers: int, lang: str) -> str:
    """Строка «Сообщений» шапки: «1 запрос, 2 ответа» (номер 1),
    «N 个请求，M 个回答» (номер 3), «1 request, 2 answers» (номер 2).
    Числа со словами — _numbered/_form (формы fmt_requests_* и
    fmt_answers_* по правилу fmt_plural_rule); сама строка — шаблон
    fmt_messages с полями {req} и {ans} (в китайском слова стоят в
    шаблоне, формы слов пустые)."""
    req = _numbered(requests, _form(requests,
                                    _fmt("fmt_requests_one", lang),
                                    _fmt("fmt_requests_few", lang),
                                    _fmt("fmt_requests_many", lang), lang),
                    lang)
    ans = _numbered(answers, _form(answers,
                                   _fmt("fmt_answers_one", lang),
                                   _fmt("fmt_answers_few", lang),
                                   _fmt("fmt_answers_many", lang), lang),
                    lang)
    return _template("fmt_messages", lang, req=req, ans=ans)


def files_line(attached: int, ready: int,
               other: int | None = None, lang: str = "1") -> str:
    """Строка «Файлов» шапки; 2.34b (замечание 3 владельца): числа
    печатаются всегда — развилки «файлов нет вовсе» больше нет
    («Файлы: вложено 0, готово к скачиванию 0»), между частями —
    запятая с пробелом (было « · »). Части строки — шаблоны
    fmt_files_attached/ready/other с полем {n}."""
    parts = [_template("fmt_files_attached", lang, n=attached),
             _template("fmt_files_ready", lang, n=ready)]
    if other is not None:
        parts.append(_template("fmt_files_other", lang, n=other))
    return ", ".join(parts)


def chat_files_line(copied: int, missing: int, lang: str = "1") -> str:
    """Итог копирования файлов чата (WT24, 2.31b): «скопировано {n},
    недоступно {m}» — строка шапки «Файлы чата: …» под строкой «Файлы»;
    пропущенные (больше 10 МБ) в итог не входят (решение владельца).
    Шаблон fmt_chat_files_copied текстов языка."""
    return _template("fmt_chat_files_copied", lang, n=copied, m=missing)


def ac_token_header_lines(st: dict | None, lang: str) -> list[str]:
    """р62 (я2): строки токенов шапки AutoClaw — формат владельца:
    «Контекст чата: 16 161 из 1М (1.5%)» / «Автосжатие при: 812 К (77%)» /
    «Всего израсходовано: 32 362 токена». Строка без данных опускается;
    st=None/пусто — нет строк. Строка контекста с окном — шаблон
    fmt_ctx_of_window ({n} число, {w} окно, {p} доля)."""
    if not st:
        return []
    lines: list[str] = []
    context = st.get("context")
    if context is not None:
        window = st.get("window")
        if window:
            value = _template("fmt_ctx_of_window", lang,
                              n=fmt_num(context, lang),
                              w=fmt_window(window, lang),
                              p=fmt_pct(context, window))
        else:
            value = fmt_num(context, lang)
        lines.append(f"{labels.common('h_context', lang)}: {value}")
    compact = st.get("compact")
    if compact is not None:
        window = st.get("window")
        pct = (f" ({fmt_pct(compact, window)})" if window else "")
        lines.append(f"{labels.common('h_compact', lang)}: "
                     f"{fmt_compact_k(compact, lang)}{pct}")
    total = st.get("total_spent")
    if total is not None and total >= 0:
        lines.append(f"{labels.common('h_spent', lang)}: "
                     f"{n_tokens(total, lang)}")
    return lines


def _template_with(key: str, lang: str, need: tuple[str, ...],
                   **fields) -> str:
    """Шаблон с обязательными полями (2.38rc, bug82): в тексте языка нет
    хоть одного из полей need — взят встроенный шаблон этого номера (запас
    номера 1, номера нет). Так старый языковой файл, где в шаблон было
    вшито «1М», не возвращает старую ошибку. Ошибка подстановки — шаблон
    как есть (как _template)."""
    template = _fmt(key, lang)
    if any("{" + name + "}" not in template for name in need):
        stock = labels.BUILTIN.get(lang) or labels.BUILTIN[labels.FALLBACK_LANG]
        template = stock.get(key, template)
    try:
        return template.format(**fields)
    except (KeyError, IndexError, ValueError):
        return template


def zc_token_header_lines(st: dict | None, lang: str,
                          window: int | None) -> list[str]:
    """р62 (я2) и р81 (п.3): строки токенов шапки ZCode. У ZCode в базе
    есть контекст (вход + выход последнего основного хода, bug17) и расход
    всего; порога автосжатия в строках нет — эта часть опускается.
    «Контекст чата: 28 019 токенов (2.8%/1М)» — слово «токенов» всегда;
    доля от окна — только если окно модели известно: его передаёт обёртка
    движка (2.38rc, bug82 — настоящее окно чата, token_stats_zc; прежде —
    карта MODEL_WINDOWS по имени модели). Значение — шаблон
    fmt_ctx_zc_plain/fmt_ctx_zc_window ({v} — «число + слово», как его
    печатает n_tokens; {n} — число без слова; {p} — доля; {w} — окно
    кратко, fmt_window_dec; в китайском слово «token» стоит в шаблоне —
    формы слов у номера 3 пустые, а слово в строке контекста есть);
    двоеточие перед значением — из текстов языка (fmt_colon: в китайском
    полное «：»)."""
    if not st:
        return []
    lines: list[str] = []
    context = st.get("context")
    if context is not None:
        if isinstance(window, int) and not isinstance(window, bool) and window > 0:
            value = _template_with(
                "fmt_ctx_zc_window", lang, ("w",),
                v=n_tokens(context, lang), n=fmt_num(context, lang),
                p=f"{context / window * 100:.1f}",
                w=fmt_window_dec(window, lang))
        else:
            value = _template("fmt_ctx_zc_plain", lang,
                              v=n_tokens(context, lang), n=fmt_num(context, lang))
        lines.append(f"{labels.common('h_context', lang)}"
                     f"{_fmt('fmt_colon', lang)}{value}")
    total = st.get("total_spent")
    if total is not None and total >= 0:
        lines.append(f"{labels.common('h_spent', lang)}: "
                     f"{n_tokens(total, lang)}")
    return lines


def model_limits_note(window: int | None, max_output: int | None,
                      lang: str) -> str:
    """Подпись пределов модели рядом с её именем в экспорте (доправка
    2.38rc: «при каждой смене модели внутри одного чата … ещё 2
    параметра»): «(контекст 500К, лимит вывода 128К)»; известен один —
    только он: «(контекст 1М)»; ни одного — пусто (подпись как прежде,
    без скобок). Числа кратко, fmt_window_dec — окна моделей десятичные
    («500К», «300К», «1М»), у обоих движков.

    Тексты — из языка: fmt_model_ctx и fmt_model_out ({w} — число кратко),
    fmt_model_limits — скобки и разделитель двух параметров «({a}, {b})»;
    с одним параметром скобки берутся из него же (всё до «{a}» и всё
    после «{b}»). В правленом файле нет нужных полей — встроенный текст
    номера (как _template_with), в запасе нет и его — «({a}, {b})»."""
    parts: list[str] = []
    for key, value in (("fmt_model_ctx", window),
                       ("fmt_model_out", max_output)):
        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            parts.append(_template_with(key, lang, ("w",),
                                        w=fmt_window_dec(value, lang)))
    if not parts:
        return ""
    template = _fmt("fmt_model_limits", lang)
    if "{a}" not in template or "{b}" not in template:
        stock = labels.BUILTIN.get(lang) or labels.BUILTIN[labels.FALLBACK_LANG]
        template = stock.get("fmt_model_limits", "({a}, {b})")
    if len(parts) == 1:
        start, end = template.index("{a}"), template.index("{b}")
        return template[:start] + parts[0] + template[end + 3:]
    return template.format(a=parts[0], b=parts[1])

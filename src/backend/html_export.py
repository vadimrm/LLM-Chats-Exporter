# -*- coding: utf-8 -*-
"""Конвертер готового Markdown чата в цельный HTML-файл — четвёртый
формат экспорта (WT4; этап 1 — 2.23b, этап 2 «подключение формата» —
2.24b). Решение владельца: HTML строится из готового Markdown — файл
HTML содержит тот же текст, что экспорт MD с теми же опциями, поэтому
расхождений между форматами нет.

Зачем: файл .html открывается на любом устройстве без программы,
пересылается и печатается в PDF. Вид принят владельцем по образцам
29.11.2026: точный образец стилей — «тест 2» (chat export tests/
2.23b/_html_samples/print_test), таблица стилей взята из него дословно.

ВХОД - готовый Markdown чата, как его пишут render_markdown обеих
систем: заголовки «# Название», «### N. Спикер — время» (у отменённого
хода без номера) и «### источник — время (работа)», жирные
строки-подписи, списки, цитаты «> », блоки кода ``` с языком и без,
таблицы, ссылки, вставки «⟪…⟫» и «✂», свёрнутые блоки инструментов,
формулы «$$ … $$».

БЕЗОПАСНОСТЬ: вся HTML-разметка в текстах - ЧУЖАЯ (её пишет модель,
около 0,3% текстов) - показывается текстом (html.escape). Исключение -
СВОЙ блок инструментов: он узнаётся по точному виду строки
«<details><summary>🔧 имя — статус</summary>» (render_tool_md обоих
движков) и остаётся свёрнутым блоком details; внутри него markdown
конвертируется как обычно (код экранируется). Ссылки разрешены только
с схемами http/https/mailto - javascript:/data:/vbscript:/прочие
«гасятся» (от ссылки остаётся только текст, элемента <a> нет); http и
https открываются в новой вкладке (target="_blank" rel="noopener"),
mailto - как прежде.

КАРКАС: charset utf-8, viewport для телефонов, <title> - имя файла без
расширения (браузер так же называет PDF при печати), стили внутри
файла; БЕЗ скриптов, внешних файлов и шрифтов; одинаковый вход -
одинаковый файл (часы модуль не читает). Тёмный режим - автоматически
по prefers-color-scheme. Печать - как на экране: оглавление печатается;
у блока инструментов печатается строка-заголовок («🔧 имя — статус»),
тело - только у развёрнутого в браузере блока; свёрнутый блок в печати
- одна строка без рамки и отступов; длинный развёрнутый блок свободно
переходит со страницы на страницу. Ход по ссылке из оглавления
открывается на 3–4 строки ниже верхнего края окна (scroll-margin-top
5.5em); после конца чата оставлено пустое место, чтобы последние ходы
поднимались выше нижнего края (padding-bottom 70vh - только на экране,
в печати его нет). Заголовок сразу после разделителя или после
оглавления своей линии не рисует (hr + h3, nav.toc + h3).

ОГЛАВЛЕНИЕ: после шапки Markdown (за её вторым разделителем «---»),
перед первым ходом. Список без своей нумерации - остаются только
номера ходов из заголовков; после даты и времени - начало текста
промпта серым, не длиннее двух строк (обрезка по словам до 240 знаков
со знаком «…»; CSS дополнительно держит две строки). Текст промпта -
первый обычный текст после заголовка хода пользователя до следующего
заголовка: без блоков вызовов, кода, цитат, вставок «⟪», «✂»,
«⚠» и строки вызовов (образец — из надписей номера); у прочих ходов
(ответ без запроса, сводка) текста нет. Якорь - только у заголовка хода и он уникальный
(t1, t2, …); у заголовка ответа модели якоря нет (в 2.23b тот же
якорь получал и он - ссылка вела не туда). Формула строкой «$$ … $$»
- точным исходником (без «$$»), моноширинным блоком (class="math"),
без курсива: правило курсива съедало знаки подчёркивания; схема
mermaid - блоком кода, как прежде.

ФОН ПРОМПТОВ (WT33, 2.31b): текст каждого хода человека (заголовки из
turn_head — сам человек, системные вставки, свёртки «⟪…⟫») идёт в
div class="prompt" — фон var(--prompt-bg), чуть темнее фона страницы
(в тёмной теме — чуть светлее); цвет текста и рамки не менялся.
Развёрнутые из вложения промпты (WT31) и записи под ними — внутри того
же блока. Блок открывается сразу за заголовком хода и закрывается перед
следующим заголовком h3 (граница хода) или в конце документа; вложенные
h4+ и самозакрытые блоки (код, детали вызовов) его не рвут.

НАДПИСИ КАРКАСА: «Содержание» - одна надпись в общем каталоге надписей
(backend/labels.py, COMMON, ключ toc_title, в конец порядка ключей обоих
движков; золото таблиц переснято 2.24b с этим различием). Язык -
параметр convert (запасной — номер 1; 2.30b (bug30) — прежде было
«ru запасной»: с 2.27b запасной — номер 1, файл номера может быть любым
языком).

ПСЕВДОБЛОКИ (2.30b, bug46): строка, похожая на начало блока, но не
взятая ни одной ветвью, - обычный текст, абзацем: строка на «|» без
разделителя из дефисов ниже (таблица без «|---|» - по правилу Markdown
не таблица, так показывает GitHub), «```» с текстом в той же строке,
«### » без текста. С соседними строками текста до пустой строки такие
строки идут одним абзацем. Прежде они останавливали набор абзаца, не
сдвинув индекс: конвертер зацикливался, и экспорт в HTML не заканчивался
(чат AutoClaw «Сравнение двух системных»).
"""
from __future__ import annotations

import html
import re
from urllib.parse import unquote

import labels
import langfmt  # 2.28b (WT20, этап 2): карта «<html lang>» — в langfmt


def _label(key: str, lang: str) -> str:
    """Надпись по ключу языкового файла из строк номера (bug26, 2.28b):
    оперативная таблица (файл перекрывает запас) или встроенный запас;
    ключа в строках нет — встроенный английский (номер 2; 2.30b, языковые
    файлы: недостающий в загруженном файле ключ всегда английский, каким
    бы ни был номер файла — строки номера окно собирает с английским
    запасом, i18n._set_engine_tables, поэтому путь подстраховочный);
    номер языка неизвестен (не файл и не 1–3) — строки запасного номера 1
    (labels.rows), как прежде; пустая строка — значение (как в
    langfmt._fmt)."""
    rows = labels.rows(lang)
    if key in rows:
        return rows[key]
    return labels.BUILTIN["2"][key]


def _head_patterns(lang: str):
    """Образцы заголовков ходов и строки вызовов из надписей (bug26,
    малый способ, 2.28b): слова всех ТРЁХ слотов — запас + перекрытия их
    файлов (exp_you, exp_zc_system, exp_zc_context_copy, сводка «⟪…⟫»,
    exp_tools). У заголовков внутри текста чата бывает «чужое» слово —
    в чат вставлен экспорт другого языка, поэтому одних надписей
    текущего номера мало: для заводских файлов образцы — те же, что
    прежде были вшиты (файлы HTML номеров 1–3 байт-в-байт), у «чужого»
    файла его слова попадают в образцы вместе со словами запаса.
    2.30b (языковые файлы): у файла без части надписей недостающие
    слова — встроенного английского (строки номера собирает окно с
    английским запасом), файл битым не считается. Пустая надпись в
    файле — пустой образец (заголовки узнаются шире)."""
    slots = ("1", "2", "3")
    if lang in slots:                      # слова текущего номера — первыми
        slots = (lang, *[s for s in slots if s != lang])
    speakers: dict[str, str] = {}
    for slot in slots:
        rows = labels.rows(slot)
        for key in ("exp_you", "exp_zc_system", "exp_zc_context_copy"):
            speakers.setdefault(rows[key], "")
        summary = rows["exp_zc_ctx_summary"]
        if summary:
            speakers.setdefault("⟪" + summary + "⟫", "")
    alternation = "|".join(re.escape(s) for s in speakers)
    turn_head = re.compile(rf"^### (?:\d+\. )?(?:{alternation})(?: — .*)?$")
    you = "|".join(dict.fromkeys(
        re.escape(labels.rows(slot)["exp_you"]) for slot in slots))
    user_head = re.compile(rf"^### (?:\d+\. )?(?:{you})(?: — |$)")
    # 2.32b (bug56): повтор человека подряд в md — мелкая строка
    # (bug18: тот же автор без заголовка «###»);
    # в HTML это начало нового хода человека — своего серого блока
    user_again = re.compile(rf"^\*\*(?:\d+\. )?(?:{you}) — [^*]+\*\*$")
    tools = "|".join(dict.fromkeys(
        re.escape(labels.rows(slot)["exp_tools"]) for slot in slots))
    tools_line = re.compile(rf"^\*\*(?:{tools}): \d+\*\*$")
    return turn_head, user_head, tools_line, user_again

# Спикеры ходов и строка вызовов — образцы из надписей ТЕКУЩЕГО номера
# (bug26, 2.28b): их собирает _head_patterns(lang) — вшитых слов языков
# в модуле больше нет.
# Формула одной строкой «$$ … $$» - точный исходник без «$$»
_MATH_LINE_RE = re.compile(r"^\$\$(.+)\$\$$")
# Свой блок инструментов - точный вид render_tool_md/render_tool
_TOOL_OPEN_RE = re.compile(r"^<details><summary>(🔧 .+)</summary>$")
_TOOL_CLOSE = "</details>"
# Разрешённые схемы ссылок; прочие (javascript:, data:, ...) гасятся
_SAFE_LINK_RE = re.compile(r"^(?:https?|mailto):", re.IGNORECASE)
# Ссылки, открываемые в новой вкладке (mailto - как прежде)
_NEW_TAB_RE = re.compile(r"^https?:", re.IGNORECASE)
# Относительная ссылка в папку копий файлов чата «<имя>.files/» (WT24,
# 2.31b): схемы нет (двоеточия в имени папки быть не может — Windows
# его запрещает), поэтому допускается только этот вид — ссылки с любой
# другой относительной дорогой гасятся, как прежде
_FILES_LINK_RE = re.compile(r"^[^:]+\.files/", re.IGNORECASE)
# Картинка по расширению пути (WT24, вариант показа владельца: картинка
# из папки копий открывается в новой вкладке)
_IMAGE_EXT_RE = re.compile(r"\.(?:png|jpe?g|gif|webp|bmp|svg|ico)$",
                           re.IGNORECASE)
# Общие виды строк (как их узнаёт _render_lines)
_HEAD_RE = re.compile(r"^(#{1,4}) (.+)$")
_FENCE_RE = re.compile(r"^```(\S*)\s*$")
_HR_RE = re.compile(r"^-{3,}\s*$")
# Разделитель таблицы — строка под первой строкой таблицы («|---|:--:|»)
_TABLE_SEP_RE = re.compile(r"^\s*\|?( *:?-+:? *\|)+ *:?-+:? *\|?\s*$")
# Образец строки, ПОХОЖЕЙ на начало блока: заголовок, огрызок кода, цитата,
# таблица, пункт списка, линия. 2.30b (bug46): вынесен из условия цикла
# набора абзаца (вид прежний); настоящее ли начало блока — решает
# _block_start: подходящей под образец строки может не взять ни одна ветвь
_STOP_RE = re.compile(
    r"^(?:#{1,4} |```|> |\||\s*(?:[-*+] |\d+[.)] )|-{3,}\s*$)")

# Таблица стилей - дословно из принятого владельцем образца «тест 2»
# (chat export tests/2.23b/_html_samples/print_test); правки стиля -
# только по образцам владельца. Исключение по прямому поручению владельца:
# WT33 (2.31b) — фон блоков промпта человека var(--prompt-bg), оттенок
# выбрал агент («немного темнее» фона страницы; в тёмной теме — немного
# светлее), цвет текста и рамки не менялся. Р6.2.24. (2.32b): оттенок
# в 1,5 раза дальше от белого (#f4f6f8 → #eef1f4, #242628 → #272a2d).
_CSS = """\
:root { --bg: #ffffff; --fg: #1a1a1a; --muted: #5f6368;
  --line: #dadce0; --code-bg: #f6f7f8; --accent: #1a56db;
  --tool-bg: #f2f4f7; --prompt-bg: #eef1f4; }
@media (prefers-color-scheme: dark) {
  :root { --bg: #1e1e1e; --fg: #e6e6e6; --muted: #9aa0a6;
    --line: #3c4043; --code-bg: #2a2b2c; --accent: #7ab0ff;
    --tool-bg: #26282a; --prompt-bg: #272a2d; }
}
* { box-sizing: border-box; }
body { margin: 0 auto; padding: 12px; padding-bottom: 70vh;
  max-width: 60em; background: var(--bg); color: var(--fg);
  font: 15px/1.55 -apple-system, "Segoe UI", Roboto, Arial,
  "Microsoft YaHei", sans-serif; word-wrap: break-word; }
a { color: var(--accent); }
h1, h2, h3, h4 { line-height: 1.3; }
h1 { font-size: 1.5em; }
h3 { font-size: 1.12em; border-top: 1px solid var(--line);
  padding-top: 0.6em; scroll-margin-top: 5.5em; }
h4 { font-size: 1em; }
hr + h3, nav.toc + h3 { border-top: 0; padding-top: 0; }
nav.toc { border: 1px solid var(--line); border-radius: 6px;
  padding: 8px 14px; margin: 10px 0 18px; }
nav.toc .toc-title { font-weight: bold; margin-bottom: 4px; }
nav.toc ul { list-style: none; margin: 0; padding: 0; }
nav.toc li { display: -webkit-box; -webkit-line-clamp: 2;
  -webkit-box-orient: vertical; overflow: hidden; margin: 0 0 3px; }
nav.toc a { text-decoration: none; }
nav.toc .toc-text { color: var(--muted); }
pre { background: var(--code-bg); border: 1px solid var(--line);
  border-radius: 4px; padding: 8px; overflow-x: auto;
  white-space: pre-wrap; word-break: break-word; }
code { font-family: Consolas, "Courier New", monospace; font-size: 0.92em; }
pre code { white-space: inherit; }
blockquote { border-left: 3px solid var(--line); margin: 0.4em 0;
  padding: 0.1em 0.9em; color: var(--muted); }
table { border-collapse: collapse; display: block; overflow-x: auto;
  max-width: 100%; }
th, td { border: 1px solid var(--line); padding: 4px 10px;
  text-align: left; vertical-align: top; }
th { background: var(--code-bg); }
details.tool { background: var(--tool-bg); border: 1px solid var(--line);
  border-radius: 4px; padding: 4px 10px; margin: 0.5em 0; }
details.tool > summary { cursor: pointer; }
div.prompt { background: var(--prompt-bg); border-radius: 6px;
  padding: 0.2em 0.7em; }
div.prompt + div.prompt { margin-top: 0.7em; }
div.prompt + div.prompt > :first-child { margin-top: 0; }
hr { border: none; border-top: 1px solid var(--line); margin: 1.2em 0; }
.math { font-family: Consolas, "Courier New", monospace; font-size: 0.95em;
  background: var(--code-bg); border: 1px solid var(--line); border-radius: 4px;
  padding: 6px 10px; margin: 0.4em 0; white-space: pre-wrap;
  word-break: break-word; }
@media print {
  body { max-width: none; padding: 0; }
  pre { white-space: pre-wrap; word-break: break-word; overflow: visible; }
  h3, nav.toc .toc-title, details.tool > summary { break-after: avoid; }
  details.tool:not([open]) { border: none; background: none; padding: 0;
    margin: 0; }
}
"""

# 2.29b (WT25): правила флажка ссылок — ТОЛЬКО в супер-оглавлении пака
# (файл чата остаётся байт-в-байт прежним, без input и без этих правил).
# Одна из пары ссылок прячется по состоянию флажка соседними селекторами,
# БЕЗ сценария; подпись флажка — из надписей номера (exp_toc_new_tab).
# Одной строкой без своих концов строк и приклеивается к последней
# строке _CSS: построчная сверка с эталоном требует равного числа строк.
# 2.32b (bug58): правила стояли наоборот — при ВЫБРАННОМ флажке пряталась
# ссылка новой вкладки (nlk), и щелчок открывал ту же вкладку. Теперь:
# выбран — прячется обычная (smk), остаётся nlk (новая вкладка); снят —
# прячется nlk, остаётся smk (та же вкладка).
_PACK_CSS = ('#newtab { margin: 0 6px 0 0; } '
             '#newtab:checked ~ * a.smk { display: none; } '
             '#newtab:not(:checked) ~ * a.nlk { display: none; }')


def _esc(text: str) -> str:
    """Экранирование HTML чужой разметки: теги показываются текстом."""
    return html.escape(text, quote=False)


# Знаки, которые Markdown разрешает экранировать, — вся ASCII-пунктуация
_MD_ESC_RE = re.compile(r"\\([!-/:-@[-`{-~])")


def _unescape_md(html_text: str) -> str:
    """Снятие слешей экранирования Markdown в готовой строке HTML —
    знак буквальный (bug49). <code>…</code> не трогается: в коде слеши
    остаются, как в окне чата (К-блок и код-спаны пробы). Блоки <pre>
    сюда не доходят (строятся мимо _inline)."""
    parts: list[str] = []
    pos = 0
    for m in re.finditer(r"<code>[^<]*</code>", html_text):
        parts.append(_MD_ESC_RE.sub(r"\1", html_text[pos:m.start()]))
        parts.append(m.group(0))
        pos = m.end()
    parts.append(_MD_ESC_RE.sub(r"\1", html_text[pos:]))
    return "".join(parts)


def _skip_tool(lines: list[str], start: int, n: int):
    """Конец своего блока инструментов от строки start: индекс строки ПОСЛЕ
    закрывающей «</details>» либо None (закрывающей нет - чужой текст,
    блоком не считается). Как это узнаёт _render_lines."""
    close_i = next((k for k in range(start, n)
                    if lines[k].strip() == _TOOL_CLOSE), None)
    return None if close_i is None else close_i + 1


def _table_start(lines: list[str], i: int, n: int) -> bool:
    """Строка i начинает таблицу: сама на «|», следующая — разделитель из
    дефисов. Единственное условие ветви таблицы в _render_lines; им же
    пользуется _block_start (2.30b, bug46) — два места не разойдутся."""
    return (lines[i].lstrip().startswith("|") and i + 1 < n
            and bool(_TABLE_SEP_RE.match(lines[i + 1])))


def _block_start(lines: list[str], i: int, n: int) -> bool:
    """Строка i — НАСТОЯЩЕЕ начало блока: её берёт одна из ветвей
    _render_lines, и набор абзаца на ней останавливается.

    2.30b (bug46): образец останова абзаца (_STOP_RE и вид своего блока
    инструментов) шире ветвей блоков. Строка, подходящая под образец, но
    не взятая ни одной ветвью, — НЕ начало блока, а обычный текст:
    - на «|», а разделителя из дефисов ниже нет — модель напечатала
      таблицу без строки «|---|»; по правилу Markdown это не таблица
      (так показывает GitHub);
    - «```» с текстом в той же строке (огрызок — только «```язык»);
    - «### » без текста (заголовку нужен текст);
    - вид своего блока инструментов без закрывающей «</details>» — чужой
      текст.
    Прежде такая строка останавливала набор абзаца, не сдвинув индекс, и
    внешний цикл повторялся на ней без конца, дописывая пустые абзацы
    (экспорт в HTML не заканчивался). Вид настоящих блоков не изменился,
    поэтому входы без таких строк дают прежний файл байт-в-байт."""
    line = lines[i]
    if _TOOL_OPEN_RE.match(line):
        return _skip_tool(lines, i + 1, n) is not None
    if not _STOP_RE.match(line):
        return bool(_MATH_LINE_RE.match(line))
    # строка подходит под образец: начало блока, если её берёт своя ветвь
    # (заголовок с текстом, огрызок «```язык», таблица с разделителем);
    # цитата, пункт списка и линия — берутся всегда
    if line.startswith("#"):
        return _HEAD_RE.match(line) is not None
    if line.startswith("```"):
        return _FENCE_RE.match(line) is not None
    if line.startswith("|"):
        return _table_start(lines, i, n)
    return True


# Голый адрес (bug65 «е», 2.32b): http/https в обычном тексте — тоже
# ссылка; знаки конца предложения в адрес не входят.
_AUTO_URL_RE = re.compile(r"https?://[^\s<>]+", re.IGNORECASE)
_AUTO_TAIL_RE = re.compile(r"[.,)\"'»”’]+$")
_AUTO_SKIP_RE = re.compile(
    r"<a\s[^>]*>.*?</a>|<code>.*?</code>|<pre[^>]*>.*?</pre>",
    re.IGNORECASE | re.DOTALL)
_AUTO_TAG_RE = re.compile(r"<[^>]+>")


def _autolink(html_text: str) -> str:
    """Готовая строка HTML: голые адреса http:// и https:// в обычном
    тексте становятся ссылками в новой вкладке (bug65 «е»). Не
    трогаются: готовые ссылки <a>…</a> (и их адреса), <code>…</code>,
    блоки <pre>, сами теги (адреса внутри атрибутов). Точка, запятая,
    закрывающие скобка и кавычка в конце адреса остаются снаружи
    ссылки; «&» внутри адреса остаётся как есть. Помощник применим к
    любой готовой строке HTML, включая целый документ, и идемпотентен
    (второй раз ничего не меняет) — правило сверки эталона 2.32b
    применяет его к строкам старого файла."""
    parts: list[str] = []
    pos = 0
    for m in _AUTO_SKIP_RE.finditer(html_text):
        parts.append(_autolink_chunk(html_text[pos:m.start()]))
        parts.append(m.group(0))
        pos = m.end()
    parts.append(_autolink_chunk(html_text[pos:]))
    return "".join(parts)


def _autolink_chunk(chunk: str) -> str:
    """Кусок без запретных зон: теги пропускаются целиком, обычный
    текст — на связывание адресов (_autolink_text)."""
    if "http://" not in chunk and "https://" not in chunk:
        return chunk
    parts: list[str] = []
    pos = 0
    for m in _AUTO_TAG_RE.finditer(chunk):
        parts.append(_autolink_text(chunk[pos:m.start()]))
        parts.append(m.group(0))
        pos = m.end()
    parts.append(_autolink_text(chunk[pos:]))
    return "".join(parts)


def _autolink_text(text: str) -> str:
    def link(m: "re.Match") -> str:
        addr, tail = m.group(0), ""
        cut = _AUTO_TAIL_RE.search(addr)
        if cut and cut.start() >= 8:
            tail, addr = addr[cut.start():], addr[:cut.start()]
        return (f'<a href="{addr}" target="_blank" '
                f'rel="noopener">{addr}</a>{tail}')
    return _AUTO_URL_RE.sub(link, text)


def _inline(text: str) -> str:
    """Строка в строчные элементы: экранирование, ссылки, код, жирный,
    курсив, зачёркивание. Ссылки с неразрешённой схемой (javascript: и
    прочие) «гасятся» - остаётся только текст, элемента <a> нет.
    http/https - в новой вкладке, mailto - как прежде. WT24 (2.31b):
    относительная ссылка в папку копий «<имя>.files/» тоже становится
    элементом <a> — картинка (по расширению пути) в новой вкладке,
    прочие файлы — как прежде (страница-просмотрщик текстового файла —
    обычная ссылка). Голый адрес http(s):// в обычном тексте — тоже
    ссылка (bug65 «е», 2.32b, _autolink в конце).
    2.33b (bug49/bug51, решение владельца — HTML и TXT как окно чата):
    - слеш экранирования Markdown снимается, знак буквальный («1\\.» —
      «1.»), но оформления не начинает: экранированный знак не открывает
      код, жирный, курсив, зачёркивание и ссылку (в окне строки со
      слешем — буквальные знаки без разметки); в код-спанах слеши
      остаются (как в окне);
    - курсив «*…*» и «_…_», жирный «__…__», зачёркивание «~~…~~» —
      как в окне; подчёркивания внутри слов буквальны (snake_case),
      «а *** б» без оформления;
    - №№ пунктов «2)» — как в окне: пункт списка с маркером «2.»."""
    out = _esc(text)

    def link(m: "re.Match") -> str:
        label, url = m.group(1), m.group(2)
        if not (_SAFE_LINK_RE.match(url) or _FILES_LINK_RE.match(url)):
            return label  # схема не разрешена - только текст
        if _NEW_TAB_RE.match(url) or (
                _FILES_LINK_RE.match(url)
                and _IMAGE_EXT_RE.search(unquote(url))):
            return (f'<a href="{url}" target="_blank" '
                    f'rel="noopener">{label}</a>')
        return f'<a href="{url}">{label}</a>'

    out = re.sub(r"(?<!\\)\[([^\]]+)\]\(([^)\s]+)\)", link, out)
    # код-спан: открывающая кавычка не экранирована; содержимое — как
    # есть (слеши в коде не снимаются — снятие ниже идёт вне <code>);
    # закрывающая кавычка — пара к открывающей (bug70): слеш в конце
    # содержимого — буквальный знак
    out = re.sub(r"(?<!\\)`+([^`\n]+?)`+", r"<code>\1</code>", out)
    out = re.sub(r"(?<!\\)\*\*(?=\S)(.+?)(?<=\S)(?<!\\)\*\*",
                 r"<strong>\1</strong>", out)
    out = re.sub(r"(?<![\w_\\])__(?=\S)(.+?)(?<=\S)__(?![\w_])",
                 r"<strong>\1</strong>", out)
    out = re.sub(r"(?<!\\)\*(?!\s|\*)([^*\n]+?)(?<![\s\\])\*(?!\*)",
                 r"<em>\1</em>", out)
    out = re.sub(r"(?<![\w_\\])_(?!\s)([^_\n]+?)(?<![\s\\])_(?![\w_])",
                 r"<em>\1</em>", out)
    out = re.sub(r"(?<!\\)~~(?=\S)(.+?)(?<=\S)~~", r"<del>\1</del>", out)
    out = _unescape_md(out)
    return _autolink(out)


def _inline_br(lines: list[str]) -> str:
    """Абзац из нескольких строк: <br> между ними (жёсткие разрывы
    переписки сохраняются)."""
    return "<br>\n".join(_inline(line) for line in lines)


def _clip_words(text: str) -> str:
    """Обрезка по словам до 240 знаков со знаком «…» (начало текста
    промпта в оглавлении; не длиннее двух строк держит и CSS)."""
    if len(text) <= 240:
        return text
    cut = text[:239].rsplit(" ", 1)[0]
    return cut + "…"


def _plain_line(line: str, tools_line: "re.Pattern",
                user_again: "re.Pattern | None" = None) -> bool:
    """Обычная строка текста промпта: не заголовок, не блок (код, цитата,
    таблица, вызовы, разделитель), без вставок «⟪», «✂», «⚠» и не строка
    вызовов (образец — из надписей номера, _head_patterns).
    2.32b (bug56): повтор человека подряд (мелкая строка md с номером,
    спикером и временем в жирном — тот же автор без заголовка «###»,
    образец user_again) — тоже не обычная строка: на нём текст промпта в
    оглавлении кончается (иначе заголовок второго промпта попадал в
    краткий текст первого)."""
    if user_again is not None and user_again.match(line):
        return False
    return bool(line.strip()) and not _HEAD_RE.match(line) \
        and not _FENCE_RE.match(line) and not line.startswith(">") \
        and not line.lstrip().startswith("|") and not _HR_RE.match(line) \
        and not _TOOL_OPEN_RE.match(line) \
        and "⟪" not in line and "✂" not in line and "⚠" not in line \
        and not tools_line.match(line)


def _prompt_text(lines: list[str], start: int, n: int,
                 tools_line: "re.Pattern",
                 user_again: "re.Pattern | None" = None) -> str:
    """Начало текста промпта хода пользователя: первый обычный текст
    после заголовка до следующего заголовка (или до повтора человека
    подряд, 2.32b bug56). Блоки вызовов, код,
    цитаты, таблицы, вставки «⟪», «✂», «⚠» и строка вызовов
    пропускаются; 2.29b (bug34, решение владельца 03.12.2026): пустые
    строки внутри текста не заканчивают и не разбивают его, серии
    пробелов схлопываются в один; текст заканчивается первой
    структурной строкой (заголовок, «```», «>», «|», линия, свой
    details, строка вызовов — как прежде) или концом промпта. Строки
    склеиваются через пробел и обрезаются по словам до 240 знаков
    с «…». Обычного текста до следующего заголовка нет - пустая
    строка."""
    para: list[str] = []
    i = start
    while i < n:
        line = lines[i]
        if not line.strip():
            i += 1          # 2.29b (bug34): пустая строка — не конец
            continue
        if not _plain_line(line, tools_line,
                                           user_again):
            if para:
                break  # текст уже собран - структурная строка его кончает
            m_close = _TOOL_OPEN_RE.match(line)
            if m_close:
                after = _skip_tool(lines, i + 1, n)
                i = n if after is None else after
                continue
            if _FENCE_RE.match(line):
                i += 1
                while i < n and not lines[i].startswith("```"):
                    i += 1
                i += 1
                continue
            if line.startswith(">"):
                while i < n and (lines[i].startswith(">") or lines[i] == ">"):
                    i += 1
                continue
            i += 1
            continue
        while i < n:
            line = lines[i]
            if not line.strip():
                i += 1      # пустая строка внутри текста — пропустить
                continue
            if not _plain_line(line, tools_line, user_again):
                break       # структурная строка заканчивает текст
            para.append(line)
            i += 1
        return _clip_words(re.sub(r" {2,}", " ", " ".join(para)))
    return ""


def _scan_toc(lines: list[str], pat) -> list[tuple[str, str]]:
    """Ходы документа в порядке следования: (заголовок, текст промпта).
    Логика блоков - та же, что у _render_lines (вызовы, код), поэтому
    записи совпадают с якорями один к одному: заголовки внутри кода и
    внутри свёрнутого блока вызовов - не ходы."""
    turn_head, user_head, tools_line, user_again = pat
    turns: list[tuple[str, str]] = []
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        if _TOOL_OPEN_RE.match(line):
            after = _skip_tool(lines, i + 1, n)
            i = i + 1 if after is None else after
            continue
        if _FENCE_RE.match(line):
            i += 1
            while i < n and not lines[i].startswith("```"):
                i += 1
            i += 1
            continue
        m_head = _HEAD_RE.match(line)
        if m_head and turn_head.match(line):
            is_user = user_head.match(line) is not None
            turns.append((m_head.group(2),
                          _prompt_text(lines, i + 1, n,
                                       tools_line, user_again)
                          if is_user else ""))
        i += 1
    return turns


def _render_lines(lines: list[str], anchors: list,
                  collect: bool = True,
                  pat=None) -> str:
    """Блоки Markdown -> HTML. anchors (список пар «якорь, текст»)
    получает запись по каждому заголовку хода - только у него id
    (t1, t2, …, уникальный); заголовки ответов модели и чужие
    заголовки якоря не получают. collect=False - внутри блока
    инструментов записи оглавления не собираются. pat — образцы
    заголовков из надписей номера (_head_patterns).

    2.30b (bug46): абзац собирается до пустой строки или НАСТОЯЩЕГО
    начала блока (_block_start); строка, похожая на начало блока, но не
    взятая ни одной ветвью (строка на «|» без разделителя таблицы, «```»
    с текстом, «### » без текста), — обычный текст: с соседними строками
    до пустой строки идёт одним абзацем. Отсюда движение вперёд при
    любом входе: раньше такая строка останавливала набор абзаца, не
    сдвинув индекс, и цикл не кончался."""
    turn_head, _user_head, _tools_line, user_again = pat
    out: list[str] = []
    in_prompt = False
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]

        # --- свой блок инструментов: точный вид, остаётся details ----
        m_tool = _TOOL_OPEN_RE.match(line)
        if m_tool:
            after = _skip_tool(lines, i + 1, n)
            if after is not None:
                out.append(f'<details class="tool"><summary>'
                           f"{_esc(m_tool.group(1))}</summary>\n")
                out.append(_render_lines(lines[i + 1:after - 1], anchors,
                                         collect=False, pat=pat))
                out.append("</details>\n")
                i = after
                continue
        # (нет закрывающей «</details>» - чужой текст, уходит в абзац)

        # --- блок кода ----------------------------------------------
        m_fence = _FENCE_RE.match(line)
        if m_fence:
            lang_cls = (f' class="language-{m_fence.group(1)}"'
                        if m_fence.group(1) else "")
            body_code: list[str] = []
            i += 1
            while i < n and not lines[i].startswith("```"):
                body_code.append(lines[i])
                i += 1
            i += 1  # закрывающий ``` (или конец текста)
            out.append(f"<pre><code{lang_cls}>"
                       f"{_esc(chr(10).join(body_code))}</code></pre>\n")
            continue

        # --- формула одной строкой «$$ … $$» ------------------------
        m_math = _MATH_LINE_RE.match(line)
        if m_math:
            out.append(f'<div class="math">{_esc(m_math.group(1))}</div>\n')
            i += 1
            continue

        # --- заголовки ----------------------------------------------
        m_head = _HEAD_RE.match(line)
        if m_head:
            level = len(m_head.group(1))
            text = m_head.group(2)
            head_id = ""
            if level == 3 and collect and turn_head.match(line):
                head_id = f"t{len(anchors) + 1}"
                anchors.append((head_id, text))
            id_attr = f' id="{head_id}"' if head_id else ""

            # WT33: перед новым ходом (заголовком h3) блок промпта
            # закрывается; блоки внутри промпта самозакрыты, поэтому
            # чужие h4+ и блоки кода рамку не рвут.
            if in_prompt and level == 3:
                out.append("</div>\n")
                in_prompt = False
            out.append(f"<h{level}{id_attr}>{_inline(text)}</h{level}>\n")
            if head_id:
                out.append('<div class="prompt">\n')
                in_prompt = True
            i += 1
            continue

        # --- повтор человека подряд (2.32b, bug56) ----------------------
        # md: мелкая строка с номером, спикером и временем в жирном
        # (bug18 — тот же автор без заголовка
        # «###»). В HTML это новый ход человека: прежний серый блок
        # закрывается, новый открывается — между ними полоска фона
        # страницы (владелец: иначе непонятно, что это два промпта).
        # Только внутри блока промпта: в ответах модели такая строка —
        # обычный жирный абзац (цитата чужого хода).
        if in_prompt and user_again.match(line):
            out.append("</div>\n<div class=\"prompt\">\n")
            out.append(f"<p><strong>{_inline(line[2:-2])}</strong></p>\n")
            i += 1
            continue

        # --- разделитель --------------------------------------------
        if _HR_RE.match(line):
            out.append("<hr>\n")
            i += 1
            continue

        # --- цитаты ---------------------------------------------------
        if line.startswith(">"):
            quote: list[str] = []
            while i < n and (lines[i].startswith(">") or lines[i] == ">"):
                piece = lines[i][1:]
                quote.append(piece[1:] if piece.startswith(" ") else piece)
                i += 1
            out.append(f"<blockquote>\n{_inline_br(quote)}\n</blockquote>\n")
            continue

        # --- таблицы ---------------------------------------------------
        if _table_start(lines, i, n):
            rows: list[list[str]] = []

            def cells(row: str) -> list[str]:
                row = row.strip().strip("|")
                return [c.strip() for c in row.split("|")]

            rows.append(cells(line))
            i += 2
            while i < n and lines[i].lstrip().startswith("|"):
                rows.append(cells(lines[i]))
                i += 1
            out.append("<table>\n<thead>\n<tr>"
                       + "".join(f"<th>{_inline(c)}</th>" for c in rows[0])
                       + "</tr>\n</thead>\n<tbody>\n")
            for row in rows[1:]:
                out.append("<tr>"
                           + "".join(f"<td>{_inline(c)}</td>" for c in row)
                           + "</tr>\n")
            out.append("</tbody>\n</table>\n")
            continue

        # --- списки (один уровень вложенности по отступу); маркер
        # номера «N.» и «N)» — 2.33b (bug51, как в окне: «2)» даёт
        # пункт «2.») -------------------------------------------------
        if re.match(r"^\s*(?:[-*+] |\d+[.)] )", line):
            items: list[tuple[int, str]] = []
            while i < n and re.match(r"^\s*(?:[-*+] |\d+[.)] )", lines[i]):
                indent = len(lines[i]) - len(lines[i].lstrip())
                items.append((indent,
                              re.sub(r"^\s*(?:[-*+] |\d+[.)] )", "",
                                     lines[i])))
                i += 1
            ordered = bool(re.match(r"^\s*\d+[.)] ", lines[i - len(items)]))
            tag = "ol" if ordered else "ul"
            # 2.34b (Р6.2.55): номер первого пункта — как в окне. Список
            # из одного пункта «2) …» между абзацами (чат «50
            # продолжение») прежде давал <ol> без начала — браузер ставил
            # «1.»; теперь у <ol> атрибут start с номером исходника.
            first = re.match(r"^\s*(\d+)[.)] ", lines[i - len(items)])
            start = int(first.group(1)) if first else 1
            if ordered and start != 1:
                out.append(f'<{tag} start="{start}">\n')
            else:
                out.append(f"<{tag}>\n")
            sub: list[str] = []
            for k, (indent, text) in enumerate(items):
                if indent >= 2 and k > 0:  # вложенный пункт - к предыдущему
                    sub.append(text)
                    continue
                if sub:
                    out.append("<ul>\n"
                               + "".join(f"<li>{_inline(s)}</li>\n"
                                         for s in sub)
                               + "</ul>\n")
                    sub = []
                out.append(f"<li>{_inline(text)}</li>\n")
            if sub:
                out.append("<ul>\n"
                           + "".join(f"<li>{_inline(s)}</li>\n" for s in sub)
                           + "</ul>\n")
            out.append(f"</{tag}>\n")
            continue

        # --- абзац (пустые строки и разрывы между блоками) -----------
        if not line.strip():
            i += 1
            continue
        # 2.30b (bug46): абзац останавливают только пустая строка и
        # НАСТОЯЩЕЕ начало блока (_block_start); строка, похожая на начало
        # блока, но не взятая ни одной ветвью, — обычный текст: с соседними
        # строками текста до пустой строки она идёт одним абзацем
        para: list[str] = []
        while i < n and lines[i].strip() and not _block_start(lines, i, n):
            para.append(lines[i])
            i += 1
        if not para:
            # гарантия движения вперёд при любом входе: строка, на которой
            # абзац остановился, ничего не взяв, печатается абзацем —
            # иначе внешний цикл повторился бы на ней без конца
            para.append(lines[i])
            i += 1
        out.append(f"<p>{_inline_br(para)}</p>\n")
    if in_prompt:                      # чат кончился промптом человека
        out.append("</div>\n")
    return "".join(out)


def turn_entries(md: str, lang: str = "1") -> list[tuple[str, str]]:
    """Ходы готового Markdown в порядке следования: (заголовок, текст
    промпта или "") — те же данные, из которых строится оглавление
    файла чата; супероглавлению пак-папки их отдаёт движок. Заголовки
    узнаются по надписям номера lang (bug26, 2.28b)."""

    return _scan_toc(md.split("\n"), _head_patterns(lang))


def _link_path(folder_name: str, file_name: str) -> str:
    """Путь ссылки супероглавления: «<имя папки>/<файл чата>» (bug22,
    2.25b — раньше ссылка была без папки и браузер, решая её
    относительно самого супероглавления, файла не находил). Знаки «#» и
    «%» в пути кодируются (%23, %25) — они бывают в названиях чатов
    (safe_filename их не заменяет) и ломали бы ссылку: «#» отрезал бы
    путь, «%» — процентное раскрытие; остальное — как прежде
    (html.escape)."""
    raw = f"{folder_name}/{file_name}" if folder_name else file_name
    raw = raw.replace("%", "%25").replace("#", "%23")
    return html.escape(raw, quote=True)


def convert_pack(title: str, *, pack_label: str,
                 warns: list[str] | None = None,
                 chats: list[tuple[str, str, list[tuple[str, str]]]] | None = None,
                 lang: str = "1",
                 folder_name: str = "",
                 toc: list | None = None) -> str:
    """Супероглавление папки HTML — файл «<имя папки>.html» рядом с ней
    (чекбокс «все чаты в один файл» для HTML, WT4 этап 2).

    Параметры: title — имя файла супероглавления без расширения (в
    <title>); pack_label — ГОТОВЫЙ заголовок пака, тот же, что в паке
    MD («Все диалоги ZCode (3)»); warns — готовые строки предупреждений
    пака («⚠ …»), как в паке MD; chats — [(имя файла чата в папке,
    название чата, [(заголовок хода, текст промпта)])]; lang — язык
    (номер, WT20) атрибута html, образцов и подписи флажка — записи
    ходов чатов движок собирает turn_entries по надписям того же номера
    (bug26, 2.28b); toc — отметки ходов «на вырост» (2.28b), пока всегда
    пуст;
    folder_name — НАСТОЯЩЕЕ
    имя папки пака
    на диске (не ствол имени супероглавления — у того бывает суффикс
    « (1)»): каждая ссылка — «<имя папки>/<файл чата>.html[#tN]» и
    решается относительно самого супероглавления (bug22, 2.25b). Каркас и
    стили — те же, что у файла чата, без скриптов; одинаковый вход —
    одинаковый файл.

    2.29b (WT25, решение владельца 04.12.2026): в самом верху — флажок
    «Открывать ссылки в новой вкладке» (подпись — из надписей номера,
    ключ exp_toc_new_tab), по умолчанию выбран; СЦЕНАРИЯ НЕТ (сценария
    в файлах HTML нет — докстринг и проверки это закрепляют). Каждая
    ссылка на другой файл печатается ДВАЖДЫ: обычная (class="smk") и с
    target="_blank" rel="noopener" (class="nlk"); таблица стилей
    показывает одну из пары по состоянию флажка (соседние селекторы
    «#newtab:checked ~ *», без сценария): выбран — обычный щелчок
    открывает новую вкладку и сразу переходит на неё (так браузеры
    открывают target="_blank"), снят — переход в той же вкладке, как
    прежде. Ссылки на ходы внутри того же файла и внешние (http/https)
    флажок не трогает — в супер-оглавлении ссылок этих видов нет;
    щелчок с Ctrl или средней кнопкой браузер открывает фоновой
    вкладкой — страница этого не меняет.

    Алгоритм: флажок (input+label — первые элементы body), заголовок
    пака (h1), строки предупреждений (абзацы), разделитель; далее на
    каждый чат — название-ссылка на его файл в папке и под ним
    оглавление чата (nav class="toc": строка «заголовок хода» со
    ссылкой «файл.html#якорь» и текстом промпта серым, как в
    оглавлении файла чата; якоря t1, t2, … — по порядку ходов); у чата
    без ходов — только название."""
    items: list[str] = []
    for file_name, chat_title, entries in (chats or ()):
        href = _link_path(folder_name, file_name)
        title_esc = _esc(chat_title)
        items.append(f'<p><a class="smk" href="{href}">{title_esc}</a>'
                     f'<a class="nlk" href="{href}" target="_blank" '
                     f'rel="noopener">{title_esc}</a></p>\n')
        if not entries:
            continue
        rows = ""
        for i, (turn_title, excerpt) in enumerate(entries, start=1):
            span = (f' <span class="toc-text">{_esc(excerpt)}</span>'
                    if excerpt else "")
            turn_esc = _esc(turn_title)
            # 2.32b (bug58): обе ссылки пары стоят РЯДОМ, до краткого
            # текста промпта. Прежде вторая шла после него — при снятом
            # флажке (видна обычная ссылка smk, прежде спрятанная)
            # заголовки ходов уезжали в конец строки за текст промпта
            rows += (f'<li><a class="smk" href="{href}#t{i}">'
                     f"{turn_esc}</a>"
                     f'<a class="nlk" href="{href}#t{i}" target="_blank" '
                     f'rel="noopener">{turn_esc}</a>{span}</li>\n')
        items.append(f'<nav class="toc">\n<ul>\n{rows}</ul>\n</nav>\n')
    warn_html = "".join(f"<p>{_esc(line)}</p>\n" for line in (warns or ()))
    new_tab = _esc(labels.common("toc_new_tab", lang))
    # флажок и подпись — на одной строке с заголовком пака: первых
    # элементов body input является, а построчная сверка с эталоном
    # (export_diff) требует равного числа строк
    body = (f'<input id="newtab" type="checkbox" checked>'
            f'<label for="newtab">{new_tab}</label>'
            f"<h1>{_esc(pack_label)}</h1>\n{warn_html}<hr>\n"
            + "".join(items))
    html_lang = langfmt.html_lang(lang)
    return (
        "<!doctype html>\n"
        f'<html lang="{html.escape(html_lang)}">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, '
        'initial-scale=1">\n'
        f"<title>{_esc(title)}</title>\n"
        f"<style>{_CSS}{_PACK_CSS}</style>\n"
        "</head>\n"
        "<body>\n"
        f"{body}"
        "</body>\n"
        "</html>\n"
    )


def convert(md: str, *, title: str, lang: str = "1",
            toc: list | None = None) -> str:
    """Готовый Markdown чата -> цельный HTML-документ (формат HTML).

    Параметры: title - имя файла без расширения (заголовок вкладки
    <title>; браузер так же называет PDF); lang - язык (номер, WT20)
    надписей каркаса и образцов заголовков ходов (bug26, 2.28b;
    неверный номер - запасной номер 1); toc - отметки ходов «на
    вырост» (2.28b): готовый список пар (заголовок, текст промпта)
    вместо сканирования — движки пока не передают, всегда пуст.
    Одинаковый вход - одинаковый файл: часы модуль не читает.

    Алгоритм: тело - _render_lines (блоки инструментов остаются
    details, чужая разметка экранируется, якорь - только у заголовка
    хода); оглавление - _scan_toc или готовый toc (заголовки ходов и
    тексты промптов), вставляется после шапки Markdown - перед первым
    ходом (за вторым разделителем «---»); надпись «Содержание» -
    общий каталог надписей (backend/labels.py, ключ toc_title). Без
    скриптов, внешних файлов и шрифтов."""
    pat = _head_patterns(lang)
    lines = md.split("\n")
    anchors: list[tuple[str, str]] = []
    body = _render_lines(lines, anchors, pat=pat)
    if anchors:
        entries = toc if toc else _scan_toc(lines, pat)
        toc_title = labels.common("toc_title", lang)
        items = ""
        for (head_id, head_text), (_, excerpt) in zip(anchors, entries):
            span = (f' <span class="toc-text">{_esc(excerpt)}</span>'
                    if excerpt else "")
            items += (f'<li><a href="#{head_id}">{_esc(head_text)}</a>'
                      f"{span}</li>\n")
        toc = (f'<nav class="toc">\n<div class="toc-title">'
               f"{_esc(toc_title)}</div>\n<ul>\n{items}</ul>\n</nav>\n")
        idx = body.find('<h3 id="')
        body = (body[:idx] + toc + body[idx:]) if idx >= 0 else body + toc
    html_lang = langfmt.html_lang(lang)
    return (
        "<!doctype html>\n"
        f'<html lang="{html.escape(html_lang)}">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, '
        'initial-scale=1">\n'
        f"<title>{_esc(title)}</title>\n"
        f"<style>{_CSS}</style>\n"
        "</head>\n"
        "<body>\n"
        f"{body}"
        "</body>\n"
        "</html>\n"
    )


def viewer_page(title: str, text: str) -> str:
    """Страница-просмотрщик текстового файла из папки копий (WT24,
    2.31b, вариант показа владельца): лежит рядом с копией
    («<имя файла>.viewer.html»), текст внутри <pre>, СЦЕНАРИЕВ НЕТ —
    как во всех файлах HTML программы. Стили — те же, что у файла чата
    (светлая и тёмная темы); язык атрибута html не нужен: своих надписей
    у страницы нет, кроме заголовка вкладки (<title> — имя файла).

    Алгоритм: чужая разметка экранируется целиком (просмотрщик показывает
    текст как текст); одинаковый вход — одинаковый файл, часы модуль
    не читает."""
    html_lang = langfmt.html_lang("1")
    return (
        "<!doctype html>\n"
        f'<html lang="{html.escape(html_lang)}">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, '
        'initial-scale=1">\n'
        f"<title>{_esc(title)}</title>\n"
        f"<style>{_CSS}</style>\n"
        "</head>\n"
        "<body>\n"
        f"<pre>{_esc(text)}</pre>\n"
        "</body>\n"
        "</html>\n"
    )

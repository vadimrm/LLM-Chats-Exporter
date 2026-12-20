# -*- coding: utf-8 -*-
"""Шапка экспорта и подпись экспортёра (раунды 2.03b и 2.04b).

Две части:

- подпись программы (фаза B): строка «Z.ai Chats Exporter by Vadim R.M.
  ver. N» с адресом сайта, её место в шапке и в конце чата и тот же
  состав словарём для JSON — в обоих движках была одинаковой;
- сборка шапки одного чата (фаза C): каркас, который в движках
  повторялся четыре раза (MD и TXT × два движка), — header_rows и
  header_lines. Что остаётся движкам: строки, которые у них считаются
  по-разному (сообщения, файлы, каталог), и строки токенов — их формат
  у движков разный (решения владельца: р62 и р81, п.3).

Надписи сюда передаёт движок своей функцией t — язык и таблица LABELS
остаются у движка (как и в фазе A). Подпись сверяется с золотыми
значениями (frontend/tests/golden_203b.json, tests/test_structure.py);
сборка шапки — побайтово контрольными экспортами
(frontend/tests/reference_exports.py): шапка есть в каждом файле MD и TXT.
"""
from __future__ import annotations

from datetime import datetime
from typing import Callable

import textfmt

EXPORTER_NAME = "Z.ai Chats Exporter"
EXPORTER_AUTHOR = "Vadim R.M."
EXPORTER_URL = "https://www.vmgames.com"


def exporter_line(fmt: str, version: str) -> str:
    """Строка экспортёра: «Z.ai Chats Exporter by Vadim R.M. ver. <версия>»
    и адрес сайта (р63, я2).

    Алгоритм: в md адрес — кликабельная ссылка «— [адрес](адрес)»; в txt
    и любом другом формате — адрес текстом через два пробела. Пустая
    версия не проверяется (получится «ver. »): вызывающий код с пустой
    версией строку вообще не строит — см. exporter_header и
    exporter_footer."""
    base = f"{EXPORTER_NAME} by {EXPORTER_AUTHOR} ver. {version}"
    if fmt == "md":
        return base + " — [" + EXPORTER_URL + "](" + EXPORTER_URL + ")"
    return base + "  " + EXPORTER_URL


def _framed(line: str) -> str:
    """Строка в рамке из дефисов длиной в эту строку — для txt: пустая
    строка, верхняя черта, строка, нижняя черта, перевод строки."""
    rule = "-" * len(line)
    return "\n" + rule + "\n" + line + "\n" + rule + "\n"


def exporter_header(fmt: str, version: str) -> str:
    """Строка экспортёра последней строкой шапки (р62, я8; р63, я1–я2).

    Алгоритм: пустая версия — пустая строка (строки нет); в md — пустая
    строка, строка экспортёра, перевод строки; в txt — строка экспортёра
    в рамке из дефисов (_framed); рамка завершает шапку, поэтому
    разделитель «-»×60 больше не нужен."""
    if not version:
        return ""
    line = exporter_line(fmt, version)
    if fmt == "md":
        return "\n" + line + "\n"
    return _framed(line)


def exporter_footer(fmt: str, version: str) -> str:
    """Строка экспортёра в конце каждого чата (р60, я1; р63, я2).

    Алгоритм: пустая версия — пустая строка; в md — разделитель «---»,
    пустая строка, строка экспортёра, перевод строки; в txt — строка
    экспортёра в рамке из дефисов (_framed; в txt футер совпадает с
    шапкой — так в оригинале)."""
    if not version:
        return ""
    line = exporter_line(fmt, version)
    if fmt == "md":
        return "\n---\n\n" + line + "\n"
    return _framed(line)


def exporter_info(version: str) -> dict:
    """Подпись экспортёра словарём для JSON (р60, я1): имя программы,
    автор, версия, адрес сайта — в этом порядке.

    Алгоритм: собрать словарь из констант модуля и версии. С пустой
    версией словарь в JSON не попадает — это проверяет вызывающий код
    (render_json и сборщик пака): р60, я1."""
    return {"name": EXPORTER_NAME, "author": EXPORTER_AUTHOR,
            "version": version, "url": EXPORTER_URL}


# ------------------------------------------------------------- шапка чата

def quoted_name(name: object) -> str:
    """Имя проекта или чата в шапке экспорта — в прямых двойных кавычках
    (2.38rc, bug83; требование владельца 17.12.2026: Проект: "…", Чат: "…"
    — видны границы имени, даже когда в нём пробелы или путь). Кавычка
    внутри имени удваивается, как в CSV: по удвоению видно, что она часть
    имени, а не его конец."""
    return '"' + str(name or "").replace('"', '""') + '"'


def header_rows(meta: dict, t: Callable[..., str], detail_rows: list[str],
                after_session: list[str] | None = None) -> list[str]:
    """Строки-поля шапки чата — «Надпись: значение», каждая с переводом
    строки; общие для движков и для форматов MD и TXT.

    Алгоритм (порядок полей — формат владельца: р51, р60, р63):
    1) от адаптера есть харнесс (meta["harness"]) — четыре строки: харнесс,
       проект (пустой — «—», без кавычек), чат, тип чата (обычный — «—»);
       имя проекта и имя чата — в прямых двойных кавычках (2.38rc, bug83;
       заголовок файла и поле JSON остаются без кавычек);
    2) «Сессия»: идентификатор; затем строки движка after_session (у ZCode
       так идёт каталог);
    3) «Создана» и «Обновлена» — местное время;
    4) строки движка detail_rows — то, что движки считают по-разному
       (сообщения, файлы);
    5) «Модели»: через запятую в порядке появления, нет — «—»
       (доправка 2.38rc: подписи с пределами модели — из
       meta["model_captions"]).
    meta — словарь session_meta движка; надписи даёт функция t движка
    (его язык и таблица LABELS). Строки токенов, «Экспорт:» и подпись
    экспортёра сюда не входят — их ставит header_lines."""
    rows: list[str] = []
    if meta["harness"]:
        project = quoted_name(meta["project"]) if meta["project"] else t('none')
        rows.append(f"{t('harness')}: {meta['harness']}\n")
        rows.append(f"{t('project')}: {project}\n")
        rows.append(f"{t('chat')}: {quoted_name(meta['title'])}\n")
        rows.append(f"{t('chat_type')}: {meta['chat_type'] or t('none')}\n")
    rows.append(f"{t('session')}: {meta['id']}\n")
    rows.extend(after_session or ())
    rows.append(f"{t('created')}: {meta['created_local']}\n")
    rows.append(f"{t('updated')}: {meta['updated_local']}\n")
    rows.extend(detail_rows)
    # доправка 2.38rc: подписи с пределами модели (meta['model_captions']);
    # их нет (словарь не от session_meta) — имена, как прежде
    captions = meta.get('model_captions') or meta['models']
    rows.append(f"{t('models')}: {', '.join(captions) or t('none')}\n")
    return rows


def header_lines(fmt: str, title: str, rows: list[str], token_lines: list[str],
                 exported_label: str, app_version: str,
                 warnings: list[str] | None = None) -> list[str]:
    """Шапка одного чата целиком — начало текста экспорта в MD и TXT.

    Алгоритм:
    1) заголовок: в md — «# название», пустая строка и линия «---»;
       в txt — название и черта из дефисов под ним (textfmt.underline);
    2) строки-поля rows (header_rows) и строки токенов token_lines — их
       строит движок;
    3) предупреждения warnings (S1, 2.22b; готовые строки «⚠ …» от
       движка) — по одной строке после обычных строк шапки; None/пустой
       список — ничего (нормальная база: шапка байт-в-байт прежняя);
    4) «Экспорт: <дата и время сейчас>» (р62, я7) и подпись экспортёра
       (exporter_header) — последней строкой шапки (р62, я8); надпись
       «Экспорт» передана готовой (exported_label);
    5) в md после подписи — ещё одна линия «---»; в txt шапку линией не
       завершают: рамка подписи и есть завершение (р63, я1–я2).
    Возвращает список кусков — движок продолжает его ходами чата."""
    if fmt == "md":
        out = [f"# {title}\n\n", "---\n"]
    else:
        out = [f"{title}\n", textfmt.underline(title)]
    out.extend(rows)
    for line in token_lines:
        out.append(line + "\n")
    for line in warnings or ():  # S1 (2.22b): предупреждения «тихих мест»
        out.append(line + "\n")
    out.append(f"{exported_label}: "
               f"{datetime.now().strftime('%d.%m.%Y %H:%M')}\n")
    out.append(exporter_header(fmt, app_version))
    if fmt == "md":
        out.append("\n---\n")
    return out

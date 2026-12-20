# -*- coding: utf-8 -*-
"""Общий каркас рендеров (фаза D, раунд 2.07b).

Зачем: у движков AutoClaw и ZCode дословно совпадают финал render_json
(время экспорта, подпись экспортёра, сборка текста json) и сборка
паков single-file (обёртка json, разделители txt/md, футер, запись
с BOM по формату); у md/txt-рендеров совпадает скелет хода (заголовок
хода, запрос, блоки вложений и инструментов, реплики, ответы) при
разных деталях. Общие куски собираются здесь; движки передают
делегатов — функции своего модуля (MdDelegates и TxtDelegates, шаги
D2–D3). Надписи даёт функция t движка (язык и LABELS остаются у
движка — как в headerkit с 2.04b); ходы — записи backend/turns.py
(AutoClaw с 2.16b, ZCode с 2.17b — п.1.3 плана), сессия — sqlite3.Row.
JSON-контракты session_payload остаются у
движков: наборы полей расходятся сильнее, чем совпадают (у AutoClaw —
цитаты, созданные файлы, all_files; у ZCode — author, сводка/
компакция/форк, ISO-время, статус инструмента), порядок ключей —
часть байтового результата. Поведение закреплено золотым набором
golden_207b.json (check_render_golden), матрицей и сверкой с эталоном
2.00 (AGREEMENTS.md, раунд 2.07b).

История шагов фазы D:
- D1: json_text — общий финал render_json;
- D2: каркас txt-хода (txt_turns);
- D3: каркас md-хода (md_turns);
- D4: сборка паков (pack_json, pack_text).
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import TYPE_CHECKING, Callable

import headerkit
import langfmt
import textfmt

if TYPE_CHECKING:
    from adapter import ExportOptions


def json_text(payload: dict, app_version: str,
              warnings: list[str] | None = None) -> str:
    """Общий финал render_json обоих движков.

    Алгоритм: payload (его собирает session_payload движка) дополняется
    «exported_at» (местное время с зоной, с точностью до секунд) и
    «exporter» (если задана версия — объект от headerkit, р60);
    json.dumps с отступом 2, без ascii-замены, перевод строки в конце.
    payload изменяется на месте — как в движках до переезда.
    warnings (S1, 2.22b): непустой список строк — поле «warnings» в
    конце записи верхнего уровня; None/пустой — записи нет (нормальная
    база: файл байт-в-байт прежний)."""
    payload["exported_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    if app_version:  # р60 (я1)
        payload["exporter"] = headerkit.exporter_info(app_version)
    if warnings:  # S1 (2.22b): предупреждения «тихих мест» — в конце
        payload["warnings"] = list(warnings)
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


# ------------------------------------------------------------- txt (D2)

class TxtDelegates:
    """Делегаты движка для txt-каркаса txt_turns.

    Все поля — функции движка: язык, база надписей и способ преобразования
    времени остаются у движка (как в фазах A/C). Различия движков:
    - turn_head(turn, index, t) -> (строки, ход_заменён): заголовок хода
      «[N] СПИКЕР — время» с чертой и блоки перед запросом; index — номер
      настоящего хода, ход-сводке каркас передаёт None (2.21b); у ZCode
      ход-сводка (summary_history) заменяет ход целиком — тогда строки
      содержат весь ход, а флаг True;
    - attach_block(turn, t) -> строки: блок вложений (заголовок и строки
      различаются у движков: ключи attached_txt/attached, вид строк);
    - tools_block(turn, limit, t) -> строки: блок инструментов (у ZCode в
      заголовке инструмента есть статус, результат обрезается иначе);
    - narration_block(turn, t, brief, lang) -> строки: блок реплик (у
      AutoClaw каждая строка-piece с «  › » и переносами внутри, у ZCode —
      pieces списком); 2.30b (bug45): каждая реплика — textfmt.service_txt
      с флажком brief (сброшен — вместо вставки краткая строка, поднят —
      дословно);
    - stamp(момент) -> строка: местное время (у движков разный тип входа);
    - work_note(ход, ответ) -> строка: приписка времени работы
      (« (2 мин 12 сек)» или пусто; источник секунд разный —
      ac_answer_secs / work_secs);
    - files_block(turn, t, all_files) -> строки: блок созданных файлов
      (у AutoClaw — «Готово»/«Прочие», у ZCode файлов нет — пусто)."""

    def __init__(self, turn_head: Callable[..., tuple],
                 attach_block: Callable[..., list],
                 tools_block: Callable[..., list],
                 narration_block: Callable[..., list],
                 stamp: Callable[[object], str],
                 work_note: Callable[..., str],
                 files_block: Callable[..., list]) -> None:
        """Разложить делегаты движка по полям каркаса (порядок — как в
        докстринге класса)."""
        self.turn_head = turn_head
        self.attach_block = attach_block
        self.tools_block = tools_block
        self.narration_block = narration_block
        self.stamp = stamp
        self.work_note = work_note
        self.files_block = files_block


def model_source(turn, t: Callable[..., str], lang: str) -> str:
    """Источник ответа — имя модели хода (без поля — надпись llm_unknown,
    р50) с пределами модели, когда они известны (доправка 2.38rc: ход
    несёт model_limits — (окно контекста, максимум вывода); подпись —
    langfmt.model_limits_note): «GLM-5.3-Flash Max (контекст 1М, лимит
    вывода 128К)»; пределов нет — как прежде, без скобок; без имени модели
    — только надпись llm_unknown (пределы без имени не печатаются). Оба
    движка, md и txt (html строится из md)."""
    name = turn.model or t("llm_unknown", lang=lang)
    limits = getattr(turn, "model_limits", None) if turn.model else None
    note = langfmt.model_limits_note(limits[0], limits[1], lang) \
        if limits else ""
    return f"{name} {note}" if note else name


def limits_fields(limits: tuple | None) -> dict:
    """Поля пределов модели для json хода (доправка 2.38rc): context_window
    и max_output_tokens — числами, только известные; пределов нет — пусто
    (запись хода байт-в-байт прежняя). Оба движка."""
    out: dict = {}
    if limits:
        if isinstance(limits[0], int) and not isinstance(limits[0], bool) \
                and limits[0] > 0:
            out["context_window"] = limits[0]
        if len(limits) > 1 and isinstance(limits[1], int) \
                and not isinstance(limits[1], bool) and limits[1] > 0:
            out["max_output_tokens"] = limits[1]
    return out


def txt_answer(turn, answer, stamp_of: Callable[[object], str],
               time_note: str, t: Callable[..., str], lang: str,
               body: str) -> str:
    """Один ответ чата в txt — общий вид обоих движков. Ход и ответ —
    записи backend/turns.py (п.1.3 плана).

    Алгоритм: заголовок «источник — время (работа)» (источник — модель
    хода с пределами, model_source; без поля — надпись llm_unknown, р50;
    время даёт stamp_of —
    делегат движка, применённый к answer.at); пустая строка,
    заголовок, черта (underline, р62), текст ответа текстом — body
    (карточка 2, 2.19b: его собирает txt_turns — service_txt, вставки
    ZCode распознаются до превращения в текст)."""
    stamp = stamp_of(answer.at)
    head = f"{model_source(turn, t, lang)} — {stamp}{time_note}"
    return (f"\n{head}\n" + textfmt.underline(head) + body + "\n")


def txt_turns(out: list[str], turns: list, t: Callable[..., str],
              d: TxtDelegates, *,
              options: "ExportOptions") -> None:
    """Ходы чата в txt — общий скелет обоих движков; различия у делегатов.

    Опции — один объект ExportOptions, только по ключевому слову
    (п.1.2-б плана work_docs/work_plan.txt): tools, narration,
    tool_limit, all_files (у ZCode files_block — заглушка, all_files
    не действует).
    Алгоритм: по ходам — заголовок и блоки до запроса (d.turn_head; флаг
    «ход заменён» заканчивает ход — ход-сводка ZCode); запрос текстом
    (md_to_text; пустой — надпись empty_request); блок вложений
    (d.attach_block, р81: всегда); блок инструментов (d.tools_block, по
    options.tools); блок реплик (d.narration_block, по options.narration;
    2.30b, bug45: делегат получает brief = not options.tools — каждая
    реплика через textfmt.service_txt, как ответ); ответы по одному
    (txt_answer: stamp и work_note даёт движок; тело —
    service_txt: карточка 2, 2.19b — вставки ZCode, при сброшенном
    флажке tools краткими строками); блок созданных файлов
    (d.files_block). Строки дописываются в out.

    Номера ходов (2.21b, замечание bug18): только у настоящих ходов —
    ход-сводка (summary_history) номера не получает и в счёт не входит,
    поэтому первый настоящий ход — «[1]» (делегату сводки передаётся
    None). S1 (2.23b, WT5): отменённый ход ZCode (reverted) — тоже без
    номера и вне счёта (у AutoClaw поля нет — getattr)."""
    number = 0
    for turn in turns:
        if getattr(turn, "summary_history", False) \
                or getattr(turn, "reverted", False):
            index = None
        else:
            number += 1
            index = number
        head, replaced = d.turn_head(turn, index, t)
        out.extend(head)
        if replaced:
            continue
        out.append((textfmt.md_to_text(turn.request)
                    or t("empty_request")) + "\n")
        out.extend(d.attach_block(turn, t, lang=options.lang))
        if options.tools and turn.tools:
            out.extend(d.tools_block(turn, options.tool_limit, t,
                                     lang=options.lang))
        if options.narration and turn.narration:
            out.extend(d.narration_block(turn, t,
                                         brief=not options.tools,  # 2.30b (bug45)
                                         lang=options.lang))
        for answer in turn.answers:
            out.append(txt_answer(turn, answer, d.stamp,
                                  d.work_note(turn, answer, lang=options.lang),
                                  t, options.lang,
                                  textfmt.service_txt(answer.text,
                                                      brief=not options.tools,
                                                      lang=options.lang)))
        out.extend(d.files_block(turn, t, options.all_files,
                                 lang=options.lang))


# ------------------------------------------------------------- md (D3)

class MdDelegates:
    """Делегаты движка для md-каркаса md_turns — по смыслу те же, что в
    TxtDelegates (см. её докстринг), с md-различиями:
    - turn_head(turn, index, t, prev_author) -> (строки, ход_заменён,
      спикер): заголовок хода; index — номер настоящего хода, ход-сводке
      каркас передаёт None (2.21b); bug18 (2.19b) — крупный «### N. СПИКЕР —
      время» только при смене автора, повтор того же автора — мелкой
      строкой с номером «**N. СПИКЕР — время**»; prev_author — автор
      последнего напечатанного текста перед ходом (запрос, ответ,
      реплика модели, системный или контекстный ход; None в начале
      файла). У ZCode — ещё цитаты-блоки (граница контекста «> ⟪…⟫»,
      форк «> ✂ …») и замена хода сводкой; спикер — надпись движка
      («Вы»/«Система»/«Контекст»), у ход-сводки None;
    - attach_block/tools_block/files_block — md-виды строк и заголовков
      («**Прикреплено**», свёрнутые инструменты render_tool);
    - narration_label(t) -> строка вместо narration_block: цитаты «> »
      общие (каждая строка piece с «> », пустая — «>»), различается
      только надпись («Промежуточные реплики» / «Рассуждения»); 2.30b
      (bug45): каждая реплика — textfmt.service_md с флажком ответов ДО
      расстановки «> » (сброшен — вместо вставки краткая строка)."""

    def __init__(self, turn_head: Callable[..., tuple],
                 attach_block: Callable[..., list],
                 tools_block: Callable[..., list],
                 narration_label: Callable[..., str],
                 stamp: Callable[[object], str],
                 work_note: Callable[..., str],
                 files_block: Callable[..., list]) -> None:
        """Разложить делегатов движка по полям каркаса (порядок — как в
        докстринге класса)."""
        self.turn_head = turn_head
        self.attach_block = attach_block
        self.tools_block = tools_block
        self.narration_label = narration_label
        self.stamp = stamp
        self.work_note = work_note
        self.files_block = files_block


def md_answer(turn, answer, stamp_of: Callable[[object], str],
              time_note: str, last_source: str | None,
              t: Callable[..., str], lang: str, text: str) -> tuple:
    """Один ответ чата в md — общий вид обоих движков. Ход и ответ —
    записи backend/turns.py (п.1.3 плана).

    Алгоритм (правило ответов из bug18, 2.19b — крупно только при смене
    автора): приписка « — время» (stamp_of — делегат движка) и времени
    работы; источник — модель хода с пределами (model_source), без
    поля — надпись llm_unknown
    (р50); сменился источник — «### источник», повтор того же подряд —
    жирной строкой (внутри хода сброс не нужен: перед первым ответом
    напечатан запрос — его автор «Вы», не модель); далее текст ответа —
    text (карточка 2, 2.19b: его собирает md_turns — service_md,
    вставки ZCode при сброшенном флажке tools заменены краткими
    строками). Возвращает (блок, новый источник)."""
    stamp = stamp_of(answer.at)
    suffix = f" — {stamp}" if stamp else ""
    suffix += time_note
    source = model_source(turn, t, lang)
    if source == last_source:
        block = f"\n**{source}{suffix}**\n\n"
    else:
        block = f"\n### {source}{suffix}\n\n"
    return block + text + "\n", source


def md_turns(out: list[str], turns: list, t: Callable[..., str],
             d: MdDelegates, *,
             options: "ExportOptions") -> None:
    """Ходы чата в md — общий скелет обоих движков; различия у делегатов.

    Опции — один объект ExportOptions, только по ключевому слову
    (п.1.2-б плана work_docs/work_plan.txt): tools, narration,
    tool_limit, all_files (у ZCode files_block — заглушка, all_files
    не действует).
    Алгоритм: по ходам — заголовок и блоки до запроса (d.turn_head;
    bug18, 2.19b: каркас ведёт автора последнего напечатанного текста —
    запрос, ответ или реплика модели — и передаёт его следующему
    заголовку хода; флаг «ход заменён» заканчивает ход — ход-сводка
    ZCode, автора не меняет); запрос как есть (пустой — курсивом надпись
    empty_request); блок вложений (d.attach_block, р81: всегда); блок
    инструментов (d.tools_block, по options.tools); блок реплик (надпись
    d.narration_label, цитаты «> », по options.narration; 2.30b, bug45:
    каждая реплика — textfmt.service_md с флажком ответов ДО расстановки
    «> » — при сброшенном флажке tools вставки ZCode заменены краткими
    строками, примеры внутри блоков кода остаются как были); ответы по
    одному (md_answer: смена источника сбрасывается на каждом ходе,
    stamp/work_note даёт движок); блок созданных файлов (d.files_block).
    Строки дописываются в out.

    Номера ходов (2.21b, замечание bug18): только у настоящих ходов —
    ход-сводка (summary_history) номера не получает и в счёт не входит,
    поэтому первый настоящий ход — «### 1.» (делегату сводки передаётся
    None). S1 (2.23b, WT5): отменённый ход ZCode (reverted) — тоже без
    номера и вне счёта; правило повтора автора (bug18) отменённый ход
    не меняет — следующий живой ход печатается, как если бы отменённого
    не было (автор, бывший до него, восстанавливается)."""
    prev_author: str | None = None  # bug18: автор последнего напечатанного
    number = 0
    for turn in turns:
        if getattr(turn, "summary_history", False) \
                or getattr(turn, "reverted", False):
            index = None
        else:
            number += 1
            index = number
        head, replaced, speaker = d.turn_head(turn, index, t, prev_author)
        out.extend(head)
        if replaced:
            continue
        out.append((turn.request or f"_{t('empty_request')}_") + "\n")
        out.extend(d.attach_block(turn, t, lang=options.lang))
        if options.tools and turn.tools:
            out.extend(d.tools_block(turn, options.tool_limit, t,
                                     lang=options.lang))
        printed_narration = options.narration and turn.narration
        if printed_narration:
            out.append(f"\n**{d.narration_label(t)}:**\n\n")
            # 2.30b (bug45): каждая реплика — service_md с тем же флажком,
            # что и ответ, ДО расстановки «> »: прежде цитаты печатались
            # прямо из turn.narration, и вставки ZCode (::code-comment и
            # прочие) оставались в файле дословно при сброшенном флажке
            pieces = [textfmt.service_md(piece, brief=not options.tools,
                                         lang=options.lang)
                      for piece in turn.narration]
            quoted = "\n".join(
                "> " + line if line.strip() else ">"
                for piece in pieces for line in piece.split("\n"))
            out.append(quoted + "\n")
        last_source = None
        for answer in turn.answers:
            block, last_source = md_answer(turn, answer, d.stamp,
                                           d.work_note(turn, answer,
                                                       lang=options.lang),
                                           last_source, t, options.lang,
                                           textfmt.service_md(
                                               answer.text,
                                               brief=not options.tools,
                                               lang=options.lang))
            out.append(block)
        out.extend(d.files_block(turn, t, options.all_files,
                                 lang=options.lang))
        # bug18: автор последнего напечатанного текста хода — модель
        # последнего ответа, реплика модели (если напечатана) или автор
        # запроса; S1 (2.23b): отменённый ход на правило повтора автора
        # не влияет — автор, бывший до него, сохраняется
        if getattr(turn, "reverted", False):
            pass
        elif turn.answers:
            prev_author = last_source
        elif printed_narration:
            prev_author = model_source(turn, t, options.lang)
        else:
            prev_author = speaker


# ------------------------------------------------------------- паки (D4)

def pack_json(items: list, app_version: str,
              warnings: list[str] | None = None) -> str:
    """Текст пака single-file в json (ER-2) — общий вид обоих движков.

    Алгоритм: объект «exported_at» (местное время с зоной, до секунд) +
    «sessions» — payload-объекты чатов (их собирает session_payload
    движка); задана версия — поле «exporter» (р60); json.dumps с
    отступом 2, без ascii-замены, перевод строки в конце. Пустые чаты
    входят списком с одной шапкой (р64, E4) — это решает движок.
    warnings (S1, 2.22b): непустой список — поле «warnings» в конце
    записи верхнего уровня; None/пустой — записи нет."""
    payload = {
        "exported_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "sessions": items,
    }
    if app_version:  # р60 (я1)
        payload["exporter"] = headerkit.exporter_info(app_version)
    if warnings:  # S1 (2.22b): предупреждения «тихих мест» — в конце
        payload["warnings"] = list(warnings)
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def pack_text(chunks: list, fmt: str, pack_label: str,
              app_version: str,
              warnings: list[str] | None = None) -> str:
    """Текст пака single-file в txt/md (ER-2, раунд 20) — общий вид
    обоих движков.

    Алгоритм: куски-чаты (каждый уже с меткой «Новый диалог …» перед
    шапкой) разделяются: txt — два ряда «=»×60 на соседних строках;
    md — «---» на соседних строках и заголовок «# <pack_label> (N)»,
    где N — число чатов; в конце — футер экспортёра (р60).
    warnings (S1, 2.22b; готовые строки «⚠ …»): md — после заголовка
    пака, txt — в начале файла; None/пустой — ничего (нормальная база:
    файл байт-в-байт прежний)."""
    warn_block = ("".join(line + "\n" for line in warnings) + "\n"
                  if warnings else "")
    if fmt == "txt":
        body = warn_block + (
            "\n\n" + "=" * 60 + "\n" + "=" * 60 + "\n\n").join(chunks) + "\n"
    else:
        body = (f"# {pack_label} ({len(chunks)})\n\n" + warn_block
                + "\n\n---\n---\n\n".join(chunks)) + "\n"
    return body + headerkit.exporter_footer(fmt, app_version)  # р60 (я1)

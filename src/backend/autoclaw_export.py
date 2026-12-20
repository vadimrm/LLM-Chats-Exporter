#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Адаптер AutoClaw: чтение runtime.sqlite (только mode=ro) и экспорт
диалогов в Markdown, TXT и JSON (AGREEMENTS_ARCHIVE.md, раунд 19).

Было CLI-движком с /api-контрактом; после слияния в один exe — модуль
с классом AutoClawAdapter (интерфейс — backend/adapter.py). Ядро
(загрузка сессий/артефактов, сборка ходов, рендеры, имена AC-*, суффиксы
« (1)») не менялось. Репозиторий (GUI): github.com/vadimrm/LLM-Chats-Exporter; материнский
CLI-проект: github.com/vadimrm/AutoClaw.Z.ai-ExportChat
"""

from __future__ import annotations

import copy
import functools
import json
import re
import sqlite3
import threading
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Callable
from urllib.parse import quote

from adapter import (AdapterError, BaseAdapter, ExportOptions,
                     schema_warnings)  # S1 (2.22b): сверка «тихих мест»
import adapter  # раунд 2.06b, фаза F: pick_session — с именем модуля:
                # импорт имени оставил бы в движке старый адрес (план, §3.0)
import textfmt  # раунд 2.01b, фаза A: общее форматирование текста (язык — параметром)
import langfmt  # 2.28b (WT20, этап 2): оформление чисел и слов — один модуль
import filekit  # раунд 2.03b, фаза B: имена и запись файлов экспорта
import headerkit  # раунд 2.03b, фаза B: подпись экспортёра (шапка, футер, JSON)
import labels  # раунд 2.06b, фаза F: надписи экспортируемых файлов
import renderkit  # раунд 2.07b, фаза D: общий каркас рендеров (json_text и далее)
import html_export  # WT4 этап 2 (2.24b): формат HTML — из готового Markdown
import turns  # п.1.3 плана (2.16b): записи хода — объекты вместо словарей
# Классы ходов — прямыми именами: параметр «turns» функций движка и
# локальные списки ходов затеняют модуль (правило фаз A-H: отложенный
# импорт после докстринга; имена — только данные records)
from turns import AcUnfolded, Attachment, Answer, CreatedFile, ToolCall, Turn

# Надписи экспортируемых файлов: {язык: {ключ: текст}} — все три языка
# сразу, неизменяемая по смыслу константа модуля (п.1.4-б плана). Общий
# источник на два движка — labels.py (раунд 2.06b); читает их t; порядок
# ключей — какой был у движка до перевода. Скрытого языка у модуля нет:
# язык приходит параметром lang от адаптера (options.lang) — п.1.4-а/д.
LABELS = labels.for_engine("autoclaw")

# WT20 (2.27b): ключи надписей в коде — прежние (короткие); в lang.N и в
# таблицах — ключи файла (exp_…/exp_ac_…/warn_…). Отображение — в одном
# месте, здесь; движку приходит ключ файла.
_FILE_KEY = {key: labels.file_key("autoclaw", key)
             for key in labels.ORDER["autoclaw"]}

# S1 (2.22b), «тихие места»: привычные записи neutral_session_entries
# (снимки db-2.00 и db-pre-2026-11-28; часть обрабатывается, часть —
# пропускается как прежде). Незнакомая запись — предупреждение
# warn_unknown_kind, пропуск как прежде.
KNOWN_ENTRY_TYPES = frozenset({
    "request", "tool_call", "tool_result", "assistant", "answer",
    "reasoning", "resource", "attachment", "compaction"})


def t(key: str, *, lang: str,
      **kwargs: str | int) -> str:
    """Надпись экспортируемого файла по ключу — на языке lang — НОМЕРЕ
    языкового файла («1»/«2»/«3», WT20); язык приходит параметром, без
    умолчания: забытый язык — ошибка сразу (п.1.4-в плана).

    Алгоритм:
    1) ключ переводится в ключ языкового файла (_FILE_KEY);
    2) строки языка — оперативная таблица из lang.N (labels.set_runtime_
       tables, её задаёт окно), если задана, иначе встроенная таблица
       LABELS; номера нет — строки номера 1 (запасной);
    3) надпись ищется в строках языка; ключа нет (или текст пустой) — в
       строках запасного номера; нет и там — само имя ключа: опечатка в
       коде видна в экспорте буквально, а не падением. Тот же запасной
       путь работает, когда надпись есть не на всех языках (bug12);
    4) переданы подстановки — value.format(**kwargs): поля в тексте нет —
       KeyError. Без подстановок текст возвращается как есть.

    Надписи окна — в том же файле lang.N под другими ключами; встроенные
    тексты тех и других не смешиваются.

    Тело — labels.text (общий источник надписей): здесь передаются таблица
    и язык. Это постоянная обёртка (REFACTOR_PLAN.md, §3.0).
    """
    return labels.text(LABELS, lang, _FILE_KEY.get(key, key), **kwargs)



def build_filename(session: sqlite3.Row, fmt: str, used: set[str] | None = None) -> str:
    """Имя файла чата AutoClaw: «AC-2026-09-03 название чата.md» (р36:
    между датой и названием — пробел вместо тире, решение владельца).
    Алгоритм — в filekit.build_filename; префикс, поле даты и разбор
    даты (строка ISO) — этого движка."""
    return filekit.build_filename(session, fmt, used, prefix="AC-",
                                  date_key="created_at",
                                  date_of=filekit.file_date_iso)


def connect(db: Path) -> sqlite3.Connection:
    """Соединение с базой AutoClaw только на чтение.

    Алгоритм: открыть файл по URI с mode=ro (запись невозможна даже случайным
    запросом), при блокировке ждать до 10 секунд; строки выборок —
    sqlite3.Row, доступ к колонкам по имени. Принадлежность файла к базе
    AutoClaw проверяет не здесь, а в адаптере (open).
    """
    uri = "file:" + db.as_posix() + "?mode=ro"
    con = sqlite3.connect(uri, uri=True, timeout=10)
    con.row_factory = sqlite3.Row
    return con


def local_time(iso: str | None) -> str:
    """Момент чата AutoClaw (строка ISO) в местном времени — «ДД.ММ.ГГГГ ЧЧ:ММ».

    Алгоритм:
    1) значения нет — пустая строка (в старых схемах даты может не быть);
    2) «Z» заменить на «+00:00» и разобрать (fromisoformat понимает смещение);
       не разбирается (битые данные) — вернуть как есть, не падая;
    3) перевести в пояс машины и записать «ДД.ММ.ГГГГ ЧЧ:ММ»; дата вне
       диапазона системной функции времени Windows (раньше 1970, позже
       3000-го) — по UTC, формат тот же (to_local_or_utc, KNOWN_BUGS bug6,
       исправлено в 2.13b: раньше необработанный OSError ронял экспорт).
    """
    if not iso:
        return ""
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return iso
    return textfmt.to_local_or_utc(dt).strftime("%d.%m.%Y %H:%M")


def load_sessions(con: sqlite3.Connection) -> list[sqlite3.Row]:
    """р48/р49: archived_at — архивные чаты скрыты за чекбоксом (как
    ZCode, р37); р49 — удалённые (deleted_at) ТОЖЕ включаются: скрыты,
    метка «del» (на базе владельца их 2). В старых схемах (нет
    workspace_id/archived_at/deleted_at) вместо колонки NULL —
    проекты/архив/удалённые просто недоступны, список живёт как прежде."""
    try:
        cols = {r[1] for r in con.execute("pragma table_info(work_sessions)")}
    except sqlite3.Error:
        cols = set()
    ws = "workspace_id" if "workspace_id" in cols else "NULL as workspace_id"
    arch = "archived_at" if "archived_at" in cols else "NULL as archived_at"
    delc = "deleted_at" if "deleted_at" in cols else "NULL as deleted_at"
    return list(
        con.execute(
            f"select session_id, title, created_at, updated_at, {ws}, {arch}, "
            f"{delc} from work_sessions "
            "order by updated_at desc"
        )
    )


def workspace_names(con: sqlite3.Connection) -> dict[str, str]:
    """Имена проектов AutoClaw (work_workspaces.display_name); нет таблицы
    или пустое имя — проект не показывается (раунд 24)."""
    names: dict[str, str] = {}
    try:
        for workspace_id, display_name, is_default in con.execute(
            "select workspace_id, display_name, is_default from work_workspaces"
        ):
            name = (display_name or "").strip()
            # раунд 26: воркспейс по умолчанию (is_default=1, «默认项目»)
            # НЕ проект — его чаты считаются одиночными (владелец подтвердил)
            if workspace_id and name and not is_default:
                names[workspace_id] = name
    except sqlite3.Error:
        pass
    return names


def parse_payload(raw: str) -> dict:
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {}


def text_of_request(data: dict) -> str:
    return (
        data.get("text")
        or strip_attachment_block(data.get("effectivePrompt") or "")
        or data.get("prompt")
        or ""
    ).strip()


ATTACH_MARKER = "Attached workspace files"

ATTACH_ITEM_RE = re.compile(
    r"^- (?P<name>.+?): (?P<path>.+?) \((?P<mime>[^,()]+), (?P<size>\d+) bytes\)\s*$"
)

DIRECTIVE_RE = re.compile(r":zwork-[a-z0-9\-]+\{([^{}]*)\}")
ATTR_RE = re.compile(r"(\w+)\s*=\s*\"([^\"]*)\"")


def extract_citations(text: str) -> tuple[str, list[dict]]:
    """Превращает :zwork-file-citation{...} в кавычки с именем файла."""
    if not text or ":zwork-" not in text:
        return text, []

    citations: list[dict] = []

    def replace(match: re.Match) -> str:
        attrs = dict(ATTR_RE.findall(match.group(1)))
        path = (attrs.get("path") or attrs.get("file") or "").strip()
        if not path:
            return ""
        citations.append(
            {
                "path": path,
                "purpose": attrs.get("purpose") or "",
                "kind": attrs.get("artifact_kind") or "",
            }
        )
        return f'"{path}"'

    lines: list[str] = []
    for line in text.split("\n"):
        if ":zwork-" in line:
            line = DIRECTIVE_RE.sub(replace, line)
            line = re.sub(r"[ \t]{2,}", " ", line).rstrip()
        lines.append(line)
    return "\n".join(lines), citations


def strip_attachment_block(prompt: str) -> str:
    index = prompt.find(ATTACH_MARKER)
    if index < 0:
        return prompt
    return prompt[:index].rstrip()


def parse_attachments(prompt: str) -> list[dict]:
    index = prompt.find(ATTACH_MARKER)
    if index < 0:
        return []
    attachments = []
    for line in prompt[index:].splitlines()[1:]:
        line = line.strip()
        if not line.startswith("- "):
            if attachments:
                break
            continue
        match = ATTACH_ITEM_RE.match(line)
        if not match:
            continue
        attachments.append(
            Attachment(
                name=match.group("name").strip(),
                path=match.group("path").strip(),
                media=match.group("mime").strip(),
                size=int(match.group("size")),
            )
        )
    return attachments


def format_size(size: int | None, *, lang: str) -> str:
    """Размер файла человекочитаемо: «700 Б», «1,5 КБ», «12,3 МБ» — тип
    и размер файла в строке вложения. Алгоритм — в langfmt.format_size
    (2.28b: оформление собрано в одном модуле)."""
    return langfmt.format_size(size, lang)


def file_kind(name: str, *, lang: str) -> str:
    """Тип файла для строки вложения: расширение имени без точки, в нижнем
    регистре («pdf»); расширения нет — надпись file («файл»/«file»/
    «文件» — bug13, исправлено в 2.14b: прежде слово было вшито по-русски
    на всех языках). Язык — параметр lang (п.1.4-в).
    """
    suffix = Path(name).suffix.lower().lstrip(".")
    return suffix or t("file", lang=lang)


def dedupe_files(items: list, key: str = "path") -> list:
    """Первое вхождение каждого значения (по умолчанию по пути файла) в
    исходном порядке. Элементы — записи хода (п.1.3): CreatedFile и
    Attachment; в золотых синтетических случаях — их словари, поэтому
    чтение поля — getattr с запасным «name» (как прежние .get)."""
    seen: dict[str, object] = {}
    order: list[str] = []
    for item in items:
        value = (getattr(item, key, None) if not isinstance(item, dict)
                 else item.get(key))
        value = value or (item.get("name") if isinstance(item, dict)
                          else getattr(item, "name", None)) or ""
        if value not in seen:
            order.append(value)
        seen[value] = item
    return [seen[value] for value in order]


def load_artifacts(con: sqlite3.Connection, session_id: str, *,
                   lang: str) -> list:
    rows = con.execute(
        """
        select artifact_id, tool_call_id, tool_id, display_name, source_path,
               media_type, byte_length, created_at
        from governed_tool_artifacts
        where session_id = ? and artifact_presentation = 'card'
        order by created_at
        """,
        (session_id,),
    )
    artifacts = []
    for row in rows:
        artifacts.append(
            CreatedFile(
                id=row["artifact_id"],
                call_id=row["tool_call_id"],
                tool=row["tool_id"] or "",
                name=(row["display_name"] or row["source_path"]
                      or t("file", lang=lang)).strip(),
                path=(row["source_path"] or row["display_name"] or "").strip(),
                media=row["media_type"] or "",
                size=row["byte_length"] or 0,
                at=row["created_at"],
                delivered=(row["tool_id"] or "").endswith("deliver"),
            )
        )
    return artifacts


def workspace_root(con: sqlite3.Connection, session_id: str) -> str:
    """Корень воркспейса сессии (2.31b, bug50) — откуда считать
    workspacePath вложения: work_sessions.workspace_id →
    work_workspaces.root_path (факты шага 4: у «Испытание по заданию»
    это папка accounts/…/projects/Default в %APPDATA% AutoClaw).
    Таблицы нет (старая база) или строки нет — пустая строка: файл
    вложения не найдётся, развёртывание напечатает примечание о
    неудаче."""
    try:
        row = con.execute(
            "select w.root_path as root_path "
            "from work_sessions s "
            "join work_workspaces w on w.workspace_id = s.workspace_id "
            "where s.session_id = ?", (session_id,)).fetchone()
    except sqlite3.Error:
        return ""
    if row is None:
        return ""
    return (row["root_path"] or "").strip()


def _is_paste_text(att: Attachment) -> bool:
    """Свёрнутый промпт AutoClaw (2.31b, bug50)? Правило то же, что у
    ZCode (Р3.WT31): пустой текст промпта проверяет build_turns; здесь —
    вложение-текстовый файл (MIME text/*: text/plain у вставок,
    text/markdown у текстовых файлов). Прочие вложения (odt, pdf,
    картинки) — обычные: промпт с текстом и вложенным файлом не
    разворачивается."""
    return (att.media or "").lower().startswith("text/")


def _unfold_paste_text(att: Attachment,
                       root: str) -> tuple[str, str, bool, str]:
    """Текст свёрнутого промпта AutoClaw из вложения (2.31b, bug50) —
    решение владельца Р3.WT31: файл на диске. Путь вложения из маркера —
    workspacePath (относительный корню воркспейса root; абсолютный — как
    есть); UTF-8 с заменой нечитаемых знаков, BOM убирается; пустой файл
    — не текст. В базе AutoClaw превью вложения НЕ хранится (факты шага
    4 раунда 2.31b: поля preview у записей attachment нет — у всех 23
    вложений живой базы), поэтому ветки «текст из базы» у движка нет:
    файла нет — текста нет (примечание о неудаче, вложение остаётся
    блоком «Прикреплено»). Возврат — (текст, источник, признак
    неполноты, причина): источник «file» или пустой (не развёрнуто);
    неполный текст даёт только превью — у AutoClaw его нет, partial
    всегда False. 2.32b (bug61, Р6.1.18.): чтение — через long_path;
    причина неудачи чтения файла — file_reason (запас read_error) для
    предупреждения шапки «файл вложения не прочитан», пусто, если файл
    прочитан или чтения не было (путь пустой либо корня воркспейса нет
    — относительный путь не собрать)."""
    path = (att.path or "").strip()
    if path and not Path(path).is_absolute():
        if not root:
            return "", "", False, ""   # корня воркспейса нет — путь не собрать
        path = str(Path(root) / path)
    if path:
        try:
            raw = Path(filekit.long_path(path)).read_bytes()
        except OSError as exc:
            return "", "", False, (filekit.file_reason(path)
                                   or filekit.read_error(exc))
        if raw:
            text = raw.decode("utf-8", "replace")
            if text.startswith("\ufeff"):
                text = text[1:]
            text = text.strip()
            if text:
                return text, "file", False, ""
    return "", "", False, ""


def _ac_unfold_note(rec: AcUnfolded, t: Callable[..., str]) -> str:
    """Строка-примечание развёртывания свёрнутого промпта (2.31b, bug50)
    — те же ключи и тексты, что у ZCode (Р3.WT31): файл есть; файла нет
    — текст из базы; файла нет — в базе только начало; развернуть не
    удалось. {name} — имя вложения; t — надписи языка с подставленным
    языком (functools.partial, как у прочих делегатов). В базе AutoClaw
    превью не хранится, ветки «из базы» сейчас не возникают (факты шага
    4) — оставлены, если превью появится в будущих версиях."""
    if rec.source == "file":
        return t("unfolded", name=rec.name)
    if rec.source == "preview":
        if rec.partial:
            return t("unfolded_part", name=rec.name)
        return t("unfolded_db", name=rec.name)
    return t("unfold_fail", name=rec.name)


# ------------------------------------------------- копия файлов чата
# (WT24, 2.31b: флажок «Копировать файлы чата» — вложения пользователя
# в папку «<имя файла чата>.files»; решения владельца — раздел 6 плана.
# Вложения — записи маркера «Attached workspace files» в промпте
# (parse_attachments); созданные файлы (artifacts) НЕ копируются —
# решение владельца: только то, что человек прикрепил)

def _att_field(item, field: str):
    """Поле вложения: запись хода (п.1.3) или словарь синтетического
    золотого случая — как есть (через .get), как в dedupe_files."""
    value = (getattr(item, field, None) if not isinstance(item, dict)
             else item.get(field))
    return value or ""


def _copy_source(item, root: str) -> "Path | None":
    """Источник копии вложения: путь на диске. Путь из маркера —
    workspacePath (относительный корню воркспейса root — как в
    _unfold_paste_text) либо абсолютный; пути нет или корня не собрать —
    None («файл недоступен»)."""
    path = (_att_field(item, "path") or "").strip()
    if not path:
        return None
    source = Path(path)
    if not source.is_absolute():
        if not root:
            return None
        source = Path(root) / source
    return source


def copy_attachments(session: sqlite3.Row, turns: list,
                     root: str, folder: Path, *,
                     viewer: "Callable[[str, str], str] | None" = None,
                     rel_prefix: str = "", subfolder: str = "",
                     warnings=None, series_key: str = "") -> dict:
    """Скопировать вложения пользователя чата (WT24) — filekit.
    copy_chat_files; ключ в таблице решений — путь файла (как в
    маркере), повтор пути — одна копия. 2.32b (bug62, «а»): вместе с
    вложениями копируются доставленные созданные файлы («Готово к
    скачиванию»); «Прочие» — нет. viewer — сборщик страницы-
    просмотрщика (только html); rel_prefix/subfolder — для пака (папка
    копий одна — «<имя пака>.files», в ней подпапка чата). 2.32b:
    warnings — список предупреждений шапки (неудача чтения источника —
    кортеж «file»/путь/причина, Р6.1.18.); series_key — ключ серии
    форматов («ac:<id сессии>»: копии делает первый формат, bug63)."""
    items = []
    for turn in turns:
        names = _unfolded_names(turn)
        for item in turn.attachments:
            if _att_field(item, "name") in names:
                continue    # 2.32b (bug64 «г»): развёрнутое не копируется
            items.append((_att_field(item, "path"),
                          _att_field(item, "name") or "file",
                          _att_field(item, "media"),
                          _copy_source(item, root)))
        # 2.32b (bug62, решение владельца «а»): доставленные созданные
        # файлы («Готово к скачиванию») копируются как вложения, путь —
        # тоже от корня воркспейса; «Прочие» не копируются
        for f in turn.created:
            if f.delivered:
                items.append((_att_field(f, "path"),
                              _att_field(f, "name") or "file",
                              _att_field(f, "media"),
                              _copy_source(f, root)))
    return filekit.copy_chat_files(items, folder, rel_prefix,
                                   viewer_builder=viewer,
                                   subfolder=subfolder,
                                   warnings=warnings,
                                   series_key=series_key)


def copy_totals(copies: dict) -> tuple[int, int]:
    """Итог шапки «Файлы чата: скопировано N, недоступно M» — обёртка
    filekit.copy_totals (WT24, решение владельца)."""
    return filekit.copy_totals(copies)


def _unfolded_names(turn: Turn) -> set:
    """Имена вложений, из которых промпт развёрнут (запись unfolded с
    непустым источником): такое вложение не печатается строкой блока
    вложений и не копируется — примечание «Промпт развёрнут из
    вложения: …» остаётся (2.32b, bug64, решение владельца «г»).
    Неудачное развёртывание (источник пуст) — вложение остаётся и в
    блоке, и в копировании."""
    return {rec.name for rec in getattr(turn, "unfolded", None) or []
            if rec.source}


def _copy_mark(copies: "dict | None", item, t_: Callable[..., str]) -> str:
    """Пометка строки вложения при копировании (WT24): файла нет —
    «файл недоступен», больше 10МБ — «файл пропущен: он больше 10МБ»;
    флажок выключен (copies None) — пометок нет, строки как прежде."""
    if copies is None:
        return ""
    note = copies.get(_att_field(item, "path"))
    if note is None or note.status == "missing":
        return t_("file_missing")
    if note.status == "large":
        return t_("file_too_large")
    return ""


def _copy_href(copies: "dict | None", item) -> str:
    """Относительный путь копии для строки md (в ссылке) —
    процентно закодированный; у текстового файла в html-экспорте —
    страница-просмотрщик рядом с копией (вариант показа владельца;
    viewer заполняется только в html-экспорте). Копии нет — пусто."""
    if copies is None:
        return ""
    note = copies.get(_att_field(item, "path"))
    if note is None or note.status != "ok":
        return ""
    return quote(note.viewer or note.rel, safe="/")


def _copy_rel(copies: "dict | None", item) -> str:
    """Относительный путь копии для строки txt (текстом) — без
    кодировки; копии нет — пустая строка."""
    if copies is None:
        return ""
    note = copies.get(_att_field(item, "path"))
    return note.rel if note is not None and note.status == "ok" else ""


def build_turns(
    con: sqlite3.Connection, session_id: str, artifacts: list[dict],
    warnings: list | None = None, *, lang: str
) -> list[dict]:
    """Ходы чата из neutral_session_entries. S1 (2.22b): запись
    незнакомого типа (нет в KNOWN_ENTRY_TYPES) — предупреждение
    («kind», тип) в warnings (если список передан), пропуск как
    прежде. 2.29b (bug29): язык — параметр lang (подпись модели без
    данных — надпись llm_unknown текстов номера: ac_model_label).
    2.31b (bug50): ход с пустым промптом не выбрасывается, если у него
    есть вложения (блок «Прикреплено» печатается как у прочих —
    bug47-правило ZCode); вложение-свёрнутый промпт (пустой текст
    промпта и вложение — текстовый файл) разворачивается: текст из
    файла на диске (workspacePath от корня воркспейса —
    work_workspaces.root_path), в базе AutoClaw превью вложения не
    хранится (факты шага 4 раунда 2.31b) — нет файла, примечание о
    неудаче; у хода — записи AcUnfolded (по одной на вложение-кандидат,
    включая неудачные), примечания при запросе печатают рендеры.
    Развёртывание здесь — чтобы действовало во всех форматах и в паках.
    Доправка 2.38rc: ход помнит окно контекста своей работы (run_windows;
    model_limits — (окно, None): максимума вывода в базе AutoClaw нет)."""
    query = ("select session_seq, entry_type, payload, committed_at{extra} "
             "from neutral_session_entries where session_id = ? "
             "order by session_seq")
    try:
        rows = con.execute(query.format(extra=", run_id"), (session_id,))
    except sqlite3.OperationalError:    # старая база без колонки run_id
        rows = con.execute(query.format(extra=""), (session_id,))
    windows = run_windows(con, session_id)

    turns: list[Turn] = []
    current: Turn | None = None

    for row in rows:
        entry_type = row["entry_type"]
        payload = parse_payload(row["payload"])
        data = payload.get("data") or {}
        run_id = row["run_id"] if "run_id" in row.keys() else None

        if entry_type == "request":
            prompt = data.get("effectivePrompt") or ""
            request_text, request_citations = extract_citations(text_of_request(data))
            current = Turn(
                request=request_text,
                citations=request_citations,
                request_at=row["committed_at"],
                attachments=parse_attachments(prompt),
            )
            turns.append(current)
            continue

        if current is None:
            continue

        if entry_type == "tool_call":
            call_id = data.get("toolCallId") or ""
            if call_id:
                current.call_ids.append(call_id)
            current.tools.append(
                ToolCall(
                    name=data.get("toolName") or "tool",
                    input=data.get("input"),
                )
            )
        elif entry_type == "tool_result":
            content = data.get("content")
            if current.tools and current.tools[-1].output is None:
                current.tools[-1].output = content
        elif entry_type == "assistant":
            blocks = data.get("content")
            if not isinstance(blocks, list):
                continue
            for block in blocks:
                text = ""
                if isinstance(block, str):
                    text = block
                elif isinstance(block, dict) and block.get("type") in (None, "text"):
                    text = block.get("text") or ""
                if text.strip():
                    clean, _ = extract_citations(text.strip())
                    current.narration.append(clean)
        elif entry_type == "answer":
            text, citations = extract_citations((data.get("text") or "").strip())
            if text:
                current.answers.append(
                    Answer(text=text, at=row["committed_at"],
                                 citations=citations)
                )
                # р50: автор ответа — data.model («zai_auto» → «Auto»,
                # «zai_glm-5.3-flash» → «GLM-5.3-Flash»); effort AutoClaw
                # в данных не пишет — не подписываем (решение владельца)
                current.model = ac_model_label(data.get("model"), lang=lang)
                # доправка 2.38rc: окно контекста — работы этого ответа
                window = windows.get(run_id, 0)
                current.model_limits = (window, None) if window else None
        elif warnings is not None and entry_type not in KNOWN_ENTRY_TYPES:
            # S1 (2.22b): незнакомая запись — не молчать, пропуск как
            # прежде (привычные пропускаемые — reasoning, resource,
            # attachment, compaction — молчат, как и всегда)
            warnings.append(("kind", str(entry_type)))

    # 2.31b (bug50): ход с пустым промптом и вложениями остаётся —
    # иначе вложение теряется целиком (заголовок хода, блок «Прикреплено»);
    # правило bug47 ZCode (2.30b)
    turns = [t for t in turns if t.request or t.answers or t.attachments]
    # 2.31b (bug50): свёрнутый промпт — пустой запрос с текстовым
    # вложением; текст вложения становится запросом (нескольких —
    # соединённых пустой строкой), у хода — примечания-записи AcUnfolded
    root = workspace_root(con, session_id)
    for turn in turns:
        if turn.request.strip() or not turn.attachments:
            continue
        texts: list[str] = []
        for att in turn.attachments:
            if not _is_paste_text(att):
                continue
            text, source, partial, reason = _unfold_paste_text(att, root)
            turn.unfolded.append(AcUnfolded(name=att.name, source=source,
                                            partial=partial))
            # 2.33b (bug66, решение владельца): подробных предупреждений о
            # непрочитанном файле в шапке больше нет — неудача развёртывания
            # видна примечанием под промптом («Промпт развёрнут из
            # вложения: …»); reason больше никуда не идёт
            if text:
                texts.append(text)
        if texts:
            turn.request = "\n\n".join(texts)
    assign_artifacts(turns, artifacts)
    return turns


def token_stats_ac(con: sqlite3.Connection,
                   session_id: str | None = None) -> dict[str, dict]:
    """р62 (я2): токен-статистика сессий AutoClaw из work_runs.usage_json
    (ход = run со статусом completed). Все три числа тултипа AC у промптом:
    context/window/compact — ПОСЛЕДНЕГО хода (contextTokens/windowTokens/
    compactAtTokens; напр. 16161/1048576/811622), total_spent — СУММА
    totalTokens по всем ходам («всего израсходовано»; totalTokens одного
    хода = «за этот ход» тултипа). Базы без work_runs → {}."""
    stats: dict[str, dict] = {}
    query = ("select session_id, usage_json from work_runs "
             "where status='completed' and usage_json is not null")
    params: tuple = ()
    if session_id:
        query += " and session_id=?"
        params = (session_id,)
    try:
        rows = con.execute(query + " order by created_at", params)
    except sqlite3.Error:
        return stats
    for sid, raw in rows:
        try:
            usage = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            continue
        st = stats.setdefault(sid, {"context": None, "window": None,
                                    "compact": None, "total_spent": 0})
        for key, src in (("context", "contextTokens"),
                         ("window", "windowTokens"),
                         ("compact", "compactAtTokens")):
            value = usage.get(src)
            if isinstance(value, int) and value >= 0:
                st[key] = value
        total = usage.get("totalTokens")
        if isinstance(total, int) and total >= 0:
            st["total_spent"] += total
    return stats


def run_windows(con: sqlite3.Connection, session_id: str) -> dict[str, int]:
    """Доправка 2.38rc: {run_id: окно контекста} работ чата — work_runs.usage_json
    → windowTokens (то же число, что у строки контекста шапки, token_stats_ac),
    по каждой работе отдельно: окно зависит от тарифа и меняется со временем
    (в базе владельца одна модель встречается с окнами 1 048 576, 300 000 и
    600 000); запись хода ссылается на свою работу полем run_id. Таблицы
    нет, не читается — {}."""
    out: dict[str, int] = {}
    try:
        rows = con.execute(
            "select run_id, json_extract(usage_json, '$.windowTokens') "
            "from work_runs where session_id=? and usage_json is not null",
            (session_id,)).fetchall()
    except sqlite3.Error:
        return out
    for run_id, window in rows:
        if isinstance(run_id, str) and isinstance(window, int) \
                and not isinstance(window, bool) and window > 0:
            out[run_id] = window
    return out


def usage_tokens_ac(con: sqlite3.Connection) -> dict[str, int]:
    """р62 (я2): графа «Ток» AutoClaw = contextTokens последнего
    completed-хода — размер контекста чата. Прежде (р61) ошибочно брали
    totalTokens последнего answer — это расход за ход, а не контекст
    (у тяжёлых чатов 2-30М; владелец указал). Чаты без ходов — пусто."""
    return {sid: st["context"]
            for sid, st in token_stats_ac(con).items()
            if st["context"] is not None}


def ac_answer_secs(turn: Turn, answer: Answer) -> int | None:
    """р60 (я3): время работы ИИ по answer-данным AutoClaw — от запроса
    хода до ответа (в answer.usage времени нет; проверено на базе).
    ISO-строки; нет/битое → None."""
    try:
        start = datetime.fromisoformat(
            (turn.request_at or "").replace("Z", "+00:00"))
        end = datetime.fromisoformat(
            (answer.at or "").replace("Z", "+00:00"))
        return (end - start).total_seconds()
    except (ValueError, TypeError):
        return None


# Карточка 7 копилки (2.19b): обозначение модели в базе → имя для
# подписи ответа. В каталоге моделей самого AutoClaw это обозначение
# называется «GLM-5.4»; правило разбора сегментов дало бы «Glm-X-Preview».
# Ключ — обозначение целиком (с префиксом аккаунта), как в answer-данных.
MODEL_NAMES = {
    "zai_glm-x-preview": "GLM-5.4",
}


def ac_model_label(model: dict | str, *, lang: str) -> str:
    """р50: имя модели из answer-данных AutoClaw для подписи — как в его
    GUI: «Auto» (роутер zai_auto, бывает Auto-Fast), «GLM-5.3-Flash».
    model приходит словарём {"model": "zai_auto"} или строкой; префикс
    аккаунта до "_" снимается, сегменты капитализируются (glm → GLM);
    пусто/нет поля → «LLM» (решение владельца).
    Карточка 7 копилки (2.19b): обозначения, чьё имя в каталоге моделей
    самого AutoClaw не собирается из сегментов, — по таблице
    соответствий «обозначение в базе → имя» (zai_glm-x-preview — это
    «GLM-5.4»); остальные — по прежнему правилу. 2.29b (bug29): нет
    данных → надпись llm_unknown текстов номера lang (на встроенных
    языках — «LLM», как прежде)."""
    if isinstance(model, dict):
        model = model.get("model")
    text = str(model or "").strip()
    if not text:
        return t("llm_unknown", lang=lang)
    # карточка 7: имя из каталога моделей AutoClaw — до разбора сегментов
    if text in MODEL_NAMES:
        return MODEL_NAMES[text]
    if "_" in text:
        text = text.split("_", 1)[1]
    parts = []
    for seg in text.split("-"):
        parts.append({"glm": "GLM"}.get(seg.lower())
                     or (seg[:1].upper() + seg[1:] if seg else seg))
    return "-".join(parts)


def assign_artifacts(turns: list[Turn], artifacts: list) -> None:
    """Разложить созданные файлы по ходам: сначала по id вызова
    инструмента (call_ids хода), остаток — в ход по времени файла
    (между запросом этого и следующего хода); затем дедупликация
    created и attachments хода (п.1.3: поля записей изменяемые)."""
    if not turns or not artifacts:
        return

    by_call: dict[str, list] = {}
    for artifact in artifacts:
        by_call.setdefault(artifact.call_id, []).append(artifact)

    used: set[str] = set()
    for turn in turns:
        for call_id in turn.call_ids:
            for artifact in by_call.get(call_id, []):
                if artifact.id in used:
                    continue
                used.add(artifact.id)
                turn.created.append(artifact)

    for artifact in artifacts:
        if artifact.id in used:
            continue
        for index, turn in enumerate(turns):
            start = turn.request_at
            end = (
                turns[index + 1].request_at
                if index + 1 < len(turns)
                else "9999"
            )
            if start <= artifact.at < end:
                turn.created.append(artifact)
                used.add(artifact.id)
                break

    for turn in turns:
        turn.created = dedupe_files(turn.created)
        turn.attachments = dedupe_files(turn.attachments)


def plural(n: int, one: str, few: str, many: str) -> str:
    """Русская форма слова по числу: 1 запрос, 2 запроса, 5 запросов. Алгоритм — в textfmt.plural; от языка не зависит."""
    return textfmt.plural(n, one, few, many)


def messages_line(requests: int, answers: int, *, lang: str) -> str:
    """Строка «Сообщений» шапки: «1 запрос, 2 ответа» (номер 1),
    «N 个请求，M 个回答» (номер 3), «1 request, 2 answers» (номер 2).
    Алгоритм — в langfmt.messages_line (2.28b)."""
    return langfmt.messages_line(requests, answers, lang)


def files_line(attached: int, ready: int, other: int | None = None, *,
               lang: str) -> str:
    """Строка «Файлов» шапки; р51 (владелец): файлов нет вовсе — «нет».
    Алгоритм — в langfmt.files_line (2.28b)."""
    return langfmt.files_line(attached, ready, other, lang)


def fmt_pct(part: int, whole: int) -> str:
    """Доля в процентах: «1.5%» меньше 10 %, иначе целый — «77%» (р62).
    Алгоритм — в textfmt.fmt_pct; от языка не зависит (язык не берёт —
    единственная из бывших обёрток, оставленная в движке: у ZCode её не
    было, порядок ключей золота 2.00 — её)."""
    return textfmt.fmt_pct(part, whole)


def token_header_lines(st: dict | None, *, lang: str) -> list[str]:
    """р62 (я2): строки токенов шапки — формат владельца:
    «Контекст чата: 16 161 из 1М (1.5%)» / «Автосжатие при: 812 К (77%)» /
    «Всего израсходовано: 32 362 токена». Строка без данных опускается;
    st=None/пусто — нет строк. Алгоритм — в langfmt.ac_token_header_lines
    (2.28b; у ZCode своя zc_token_header_lines)."""
    return langfmt.ac_token_header_lines(st, lang)


def render_tool(tool: ToolCall, limit: int, *, lang: str) -> str:
    """Блок одного инструмента для md (сворачиваемый details).

    Алгоритм: заголовок «🔧 имя»; непустой вызов (input) — json с
    отступом, обрезанный тем же лимитом, что и результат (р63), в блоке
    ```json``` с надписью «Вызов»; результат (output): непустая строка —
    как есть, прочее не-None — json, None — пусто; непустой результат —
    обрезанный текст в блоке ```text``` с надписью «Результат»;
    закрывающий details. Обрезка и надписи — на языке lang."""
    head = f"<details><summary>🔧 {tool.name}</summary>\n"
    parts = [head]
    if tool.input not in (None, {}, []):
        # р63 (я4): вызов обрезается тем же лимитом, что и результат
        payload = textfmt.clip(json.dumps(tool.input, ensure_ascii=False,
                                           indent=2), limit, lang)
        parts.append("\n**" + t("call", lang=lang) + "**\n\n```json\n"
                     + payload + "\n```\n")
    output = tool.output
    if isinstance(output, str) and output.strip():
        body = output.strip()
    elif output is not None:
        body = json.dumps(output, ensure_ascii=False, indent=2)
    else:
        body = ""
    if body:
        parts.append("\n**" + t("result", lang=lang) + "**\n\n```text\n"
                     + textfmt.clip(body, limit, lang) + "\n```\n")
    parts.append("</details>\n")
    return "".join(parts)


def session_meta(session: sqlite3.Row, turns: list[dict],
                 header: dict | None = None, *, lang: str) -> dict:
    """Метаданные чата для всех форматов (шапка, json).

    Алгоритм: header (от адаптера) даёт harness/version/project (р51);
    модели — порядок появления среди ответов, без повторов; вложения и
    созданные файлы — по всем ходам без повторов (dedupe_files); тип
    чата — «del»/«arch»/«» по меткам строки сессии (р63, как в графе
    «Тип» GUI); время — строки местного времени; счётчики — ходы и
    ответы; files_attached — число вложений (р60, для json-шапки)."""
    header = header or {}
    version = (header.get("version") or "").strip()
    harness = header.get("harness") or ""
    models: list[str] = []
    captions: list[str] = []
    for turn in turns:
        label = turn.model
        if turn.answers and label and label not in models:
            models.append(label)
        if turn.answers and label:
            # доправка 2.38rc: строка «Модели:» — те же подписи, что у
            # ответов (с окном контекста); json (models) — имена, как прежде
            caption = renderkit.model_source(turn, t, lang)
            if caption not in captions:
                captions.append(caption)
    attached = dedupe_files([a for t in turns for a in t.attachments])
    files = dedupe_files([f for t in turns for f in t.created])
    # р63 (я3): тип чата — как в графе «Тип» GUI (del/arch; обычный — "")
    chat_type = ("del" if session["deleted_at"] is not None
                 else "arch" if session["archived_at"] is not None else "")
    return {
        "id": session["session_id"],
        # 2.29b (bug29): название без имени — надпись fallback_title
        # текстов номера (на встроенных языках — «AutoClaw», как прежде)
        "title": (session["title"] or "").strip()
        or t("fallback_title", lang=lang),
        "harness": (f"{harness} {version}".strip() if harness else ""),
        "project": header.get("project") or "",
        "chat_type": chat_type,
        "models": models,
        "model_captions": captions,
        "created_at": session["created_at"],
        "updated_at": session["updated_at"],
        "created_local": local_time(session["created_at"]),
        "updated_local": local_time(session["updated_at"]),
        "requests": len(turns),
        "answers": sum(len(t.answers) for t in turns),
        "attachments": attached,
        "files": files,
        "delivered": [f for f in files if f.delivered],
        # р60: для JSON-шапки (паритет с ZCode)
        "files_attached": len(attached),
    }


def text_file_row(item, *, lang: str) -> str:
    """Строка одного файла для txt: «  - "имя" (тип, размер)».
    item — CreatedFile или Attachment (п.1.3); словарь — синтетический
    случай золота (вложение с лишними ключами идёт в JSON дословно).
    Тип и размер — на языке lang."""
    name = item["name"] if isinstance(item, dict) else item.name
    size = item["size"] if isinstance(item, dict) else item.size
    return (
        f'  - "{name}" ({file_kind(name, lang=lang)}, '
        f"{format_size(size, lang=lang)})\n"
    )


def md_file_row(item, *, lang: str) -> str:
    """Строка одного файла для md: «- "имя" — тип, размер»; пустые
    части сведений выбрасываются. item — как в text_file_row."""
    name = item["name"] if isinstance(item, dict) else item.name
    size = item["size"] if isinstance(item, dict) else item.size
    meta = ", ".join(
        part
        for part in (file_kind(name, lang=lang),
                     format_size(size, lang=lang))
        if part
    )
    return f'- "{name}" — {meta}' + "\n"
def _tool_body(tool: ToolCall, limit: int, *, lang: str) -> str:
    """Текст результата инструмента с обрезкой (для txt/json, ER-4) —
    приписка обрезки на языке lang."""
    output = tool.output
    if isinstance(output, str) and output.strip():
        body = output.strip()
    elif output is not None:
        body = json.dumps(output, ensure_ascii=False, indent=2)
    else:
        return ""
    return textfmt.clip(body, limit, lang)


# ------------------------------------------------- делегаты txt (фаза D)

def _txt_turn_head(turn: Turn, index: int, t: Callable[..., str]) -> tuple:
    """Заголовок хода txt «[N] ВЫ — время» с чертой (р62); у AutoClaw
    запросивший — всегда «Вы», блоков перед запросом нет."""
    head = f"[{index}] {t('you').upper()} — {local_time(turn.request_at)}"
    return [f"\n{head}\n", textfmt.underline(head)], False


def _txt_file_line(item, copies: "dict | None",
                   t: Callable[..., str], *, lang: str) -> str:
    """Строка файла txt с пометкой копии (WT24): «  - "имя" (тип,
    размер)» + «, пометка» / « — "путь копии"» (путь в кавычках —
    2.33b bug68). Общая для вложений и доставленных созданных файлов
    (2.32b, bug62 «а» — теми же правилами)."""
    line = text_file_row(item, lang=lang).rstrip("\n")
    mark = _copy_mark(copies, item, t)
    rel = _copy_rel(copies, item)
    if mark:
        line = line[:-1] + f", {mark})" if line.endswith(")") \
            else line + f" ({mark})"
    if rel:
        # 2.33b (bug68, решение владельца): путь копии в кавычках —
        # видно, где он начинается (в имени чата бывают пробелы)
        line += f' — "{rel}"'
    return line + "\n"


def _txt_attach_block(turn: Turn, t: Callable[..., str], *,
                      lang: str, copies: "dict | None" = None) -> list:
    """Блок вложений txt: «Прикреплено» и строки text_file_row (р81).
    2.31b (bug50): перед блоком — примечания развёртывания свёрнутого
    промпта (каркас печатает их сразу после строки запроса, без пустой
    строки — блок вложений начинается со своей пустой строки), как у
    ZCode (WT31). WT24 (2.31b): при copies (флажок «Копировать файлы
    чата») у строки с копией — относительный путь к ней
    («  - "имя" (тип, размер) — путь»), без копии — пометка «файл
    недоступен» / «файл пропущен: он больше 10МБ» (решение владельца);
    созданные файлы (блок «Готово»/«Прочие») не копируются — их строки
    как прежде. 2.32b (bug64 «г»): вложение, из которого промпт
    развёрнут, строки не имеет (примечание развёртывания печатается
    перед блоком); иных вложений нет — блока нет вовсе."""
    out = [_ac_unfold_note(rec, t) + "\n"
           for rec in getattr(turn, "unfolded", None) or []]
    shown = [a for a in turn.attachments
             if _att_field(a, "name") not in _unfolded_names(turn)]
    if not shown:
        return out
    out.append("\n" + t("attached_txt") + "\n")
    for item in shown:
        out.append(_txt_file_line(item, copies, t, lang=lang))
    return out


def _txt_tools_block(turn: Turn, tool_limit: int,
                     t: Callable[..., str], *, lang: str) -> list:
    """Блок инструментов txt: имя, вызов json с обрезкой тем же лимитом
    (р63), результат с обрезкой (_tool_body); отступ «  » у всех строк."""
    out = ["\n" + t("tools") + f": {len(turn.tools)}\n"]
    for tool in turn.tools:
        out.append(f"  🔧 {tool.name}\n")
        if tool.input not in (None, {}, []):
            payload = textfmt.clip(json.dumps(tool.input,
                                               ensure_ascii=False,
                                               indent=2), tool_limit, lang)
            out.append("  " + payload.replace("\n", "\n  ") + "\n")
        body = _tool_body(tool, tool_limit, lang=lang)
        if body:
            out.append("  " + body.replace("\n", "\n  ") + "\n")
    return out


def _txt_narration_block(turn: Turn, t: Callable[..., str],
                         *, brief: bool, lang: str) -> list:
    """Блок реплик txt: каждая строка-piece с «  › », переносы внутри
    тоже с «  › » (р60/р62); надпись — на языке lang. 2.30b (bug45):
    каждая реплика — textfmt.service_txt с флажком brief (= сброшен
    флажок «Добавлять вызов инструментов»: вместо вставки ZCode краткая
    строка; поднят — дословно), как у ответа; примеры вставок внутри
    блоков кода остаются как были."""
    out = ["\n" + t("narration", lang=lang) + ":\n"]
    for piece in turn.narration:
        text = textfmt.service_txt(piece, brief=brief, lang=lang)
        out.append("  › " + text.replace("\n", "\n  › ") + "\n")
    return out


def _work_note(turn: Turn, answer: Answer, *, lang: str) -> str:
    """Приписка времени работы у ответа (р60, р62) — ac_answer_secs;
    делегат общий для txt и md; время — textfmt.fmt_duration с языком
    (п.1.4-г: обёртка fmt_duration удалена)."""
    secs = ac_answer_secs(turn, answer)
    return f" ({textfmt.fmt_duration(secs, lang)})" if secs else ""


def _txt_files_block(turn: Turn, t: Callable[..., str],
                     all_files: bool, *, lang: str,
                     copies: "dict | None" = None) -> list:
    """Блок созданных файлов txt: «Готово» и «Прочие» при all_files
    (р81); строки text_file_row. 2.32b (bug62 «а»): при copies у строки
    доставленного файла («Готово к скачиванию») — путь копии текстом
    или пометка, как у вложений; «Прочие» не копируются — как прежде."""
    if not turn.created:
        return []
    delivered = [f for f in turn.created if f.delivered]
    other = [f for f in turn.created if not f.delivered]
    out = []
    if delivered:
        out.append("\n" + t("ready_txt", lang=lang) + "\n")
        for item in delivered:
            out.append(_txt_file_line(item, copies, t, lang=lang))
    if all_files and other:
        out.append("\n" + t("other_txt", lang=lang) + "\n")
        for item in other:
            out.append(text_file_row(item, lang=lang))
    return out


TXT = renderkit.TxtDelegates(
    turn_head=_txt_turn_head,
    attach_block=_txt_attach_block,
    tools_block=_txt_tools_block,
    narration_block=_txt_narration_block,
    stamp=local_time,
    work_note=_work_note,
    files_block=_txt_files_block)


# ------------------------------------------------- делегаты md (фаза D)

def _md_turn_head(turn: Turn, index: int, t: Callable[..., str],
                  prev_author: str | None = None) -> tuple:
    """Заголовок хода md «### N. Вы — время» (р63); у AutoClaw
    запрашивавший — всегда «Вы», блоков перед запросом нет. bug18
    (2.19b, правило единое): повтор того же автора — мелкой строкой
    с номером «**N. Вы — время**». Возвращает (строки, ход_заменён,
    спикер)."""
    speaker = t("you")
    if prev_author == speaker:
        return ([f"\n**{index}. {speaker} — "
                 f"{local_time(turn.request_at)}**\n\n"], False, speaker)
    return ([f"\n### {index}. {speaker} — "
             f"{local_time(turn.request_at)}\n\n"], False, speaker)


def _md_file_line(item, copies: "dict | None",
                  t: Callable[..., str], *, lang: str) -> str:
    """Строка файла md с пометкой копии (WT24): «- "имя" — тип, размер»,
    при копии имя — ссылка на копию (путь процентно закодирован), при
    неудаче — пометка. Общая для вложений и доставленных созданных
    файлов (2.32b, bug62 «а» — теми же правилами)."""
    name = item["name"] if isinstance(item, dict) else item.name
    size = item["size"] if isinstance(item, dict) else item.size
    meta = ", ".join(
        part
        for part in (file_kind(name, lang=lang),
                     format_size(size, lang=lang),
                     _copy_mark(copies, item, t))
        if part
    )
    href = _copy_href(copies, item)
    shown = f'[{name}]({href})' if href else name
    return f'- "{shown}" — {meta}' + "\n"


def _md_attach_block(turn: Turn, t: Callable[..., str], *,
                     lang: str, copies: "dict | None" = None) -> list:
    """Блок вложений md: «Прикреплено» и строки md_file_row (р81).
    2.31b (bug50): перед блоком — примечания развёртывания свёрнутого
    промпта, каждое отдельным абзацем курсивом («_…_», как у ZCode —
    WT31: конвертер HTML знает курсив только в подчёркиваниях);
    первое примечание начинает абзац после текста запроса.
    2.32b (bug54): примечание — обычный абзац, БЕЗ подчёркиваний: в HTML
    они выходили литералами (в имени файла свои подчёркивания — курсив
    не получался), а владелец ждёт в MD и HTML вид как в TXT.
    WT24 (2.31b): при copies (флажок «Копировать файлы чата») имя в
    строке — ссылка на копию («- ["имя"](имя.files/файл) — тип, размер»
    — относительный путь, пробелы процентно закодированы); без копии —
    пометка «файл недоступен» / «файл пропущен: он больше 10МБ»
    (решение владельца); созданные файлы не копируются — их строки
    как прежде. 2.32b (bug64 «г»): вложение, из которого промпт
    развёрнут, строки не имеет (примечание печатается абзацем перед
    блоком); иных вложений нет — блока нет вовсе."""
    out = [f"\n{_ac_unfold_note(rec, t)}\n"
           for rec in getattr(turn, "unfolded", None) or []]
    shown = [a for a in turn.attachments
             if _att_field(a, "name") not in _unfolded_names(turn)]
    if not shown:
        return out
    out.append(f"\n**{t('attached', lang=lang)}**\n")
    for item in shown:
        out.append(_md_file_line(item, copies, t, lang=lang))
    return out


def _md_tools_block(turn: Turn, tool_limit: int,
                    t: Callable[..., str], *, lang: str) -> list:
    """Блок инструментов md: «Инструменты: N» и свёрнутые блоки
    render_tool (пустая строка после каждого)."""
    out = [f"\n**{t('tools', lang=lang)}: {len(turn.tools)}**\n\n"]
    for tool in turn.tools:
        out.append(render_tool(tool, tool_limit, lang=lang) + "\n")
    return out


def _md_narration_label(t: Callable[..., str]) -> str:
    """Надпись блока реплик md — «Промежуточные реплики» (р62)."""
    return t("narration")


def _md_files_block(turn: Turn, t: Callable[..., str],
                    all_files: bool, *, lang: str,
                    copies: "dict | None" = None) -> list:
    """Блок созданных файлов md: «Готово» и «Прочие» при all_files
    (р81); строки md_file_row. 2.32b (bug62 «а»): при copies у строки
    доставленного файла имя — ссылка на копию или пометка, как у
    вложений; «Прочие» не копируются — как прежде."""
    if not turn.created:
        return []
    delivered = [f for f in turn.created if f.delivered]
    other = [f for f in turn.created if not f.delivered]
    out = []
    if delivered:
        out.append(f"\n**{t('ready', lang=lang)}**\n")
        for item in delivered:
            out.append(_md_file_line(item, copies, t, lang=lang))
    if all_files and other:
        out.append(f"\n**{t('other', lang=lang)}**\n")
        for item in other:
            out.append(md_file_row(item, lang=lang))
    return out


MD = renderkit.MdDelegates(
    turn_head=_md_turn_head,
    attach_block=_md_attach_block,
    tools_block=_md_tools_block,
    narration_label=_md_narration_label,
    stamp=local_time,
    work_note=_work_note,
    files_block=_md_files_block)


def render_text(
    session: sqlite3.Row,
    turns: list[Turn],
    *,
    options: ExportOptions,
    header: dict | None = None,
    stats: dict | None = None,
    copies: "dict | None" = None,
) -> str:
    """Текст чата AutoClaw в txt.

    Опции — один объект ExportOptions, только по ключевому слову
    (п.1.2-б плана): tools, narration, tool_limit, all_files, app_version.
    Алгоритм: шапка (headerkit: заголовок, поля, строки «Сообщений» и
    «Файлов» движка, токены, подпись); по ходам: строка «[N] ВЫ — время»
    с чертой (underline), запрос текстом (md_to_text; пустой — надпись
    «пустой запрос»), вложения («Прикреплено» + строки text_file_row),
    инструменты (по options.tools: «  🔧 имя», вызов json с обрезкой,
    результат с обрезкой — _tool_body; каждая строка с отступом «  »),
    промежуточные реплики (по options.narration: «  › реплика», переносы
    внутри тоже с «  › »), ответы («модель — время (работа)» с чертой,
    текст), созданные файлы («Готово» и «Прочие» при options.all_files;
    текстовые строки text_file_row). Блоки файлов — всегда (р81).
    Ходы — общий каркас renderkit.txt_turns (фаза D), детали — делегаты
    TXT."""
    meta = session_meta(session, turns, header, lang=options.lang)
    # язык — параметр (п.1.4-д/е): t с подставленным языком уходит вниз
    # по цепочке (headerkit, каркас renderkit, делегаты)
    t_ = functools.partial(t, lang=options.lang)
    out: list[str] = []
    # р62 (я4): название и черта под ним; р60 (я2): шапка — обычные
    # строки, БЕЗ списка «- **…:**»; р63 (я1/я3): без пустой строки
    # после «Чат:», тип чата. Сборка шапки — общая (headerkit, 2.04b)
    rows = [
        f"{t_('messages')}: "
        f"{messages_line(meta['requests'], meta['answers'],
                         lang=options.lang)}\n",
        f"{t_('files')}: "
        f"{files_line(len(meta['attachments']), len(meta['delivered']),
                      lang=options.lang)}\n",
    ]
    if copies and (meta["files_attached"] or meta["delivered"]):
        # WT24 (2.31b): итог копирования — следующий строкой за «Файлы»;
        # 2.32b (bug62): строка печатается и когда копировались только
        # созданные файлы; 2.33b (bug66, решение владельца): во всех
        # форматах серии — одни и те же числа первого копирования (итог
        # хранится в таблице серии)
        totals = getattr(copies, "totals", None)
        copied, missing = totals if totals is not None \
            else copy_totals(copies)
        rows.append(f"{t_('chat_files_line')}: "
                    f"{langfmt.chat_files_line(copied, missing, lang=options.lang)}\n")
    out.extend(headerkit.header_lines(
        "txt", meta["title"],
        headerkit.header_rows(meta, t_, rows),
        token_header_lines(stats, lang=options.lang),  # р62 (я2)
        t_("exported"), options.app_version,
        warnings=_warn_lines((header or {}).get("warnings"),
                             lang=options.lang)))  # S1 (2.22b)
    delegates = TXT
    if copies:
        delegates = copy.copy(TXT)
        delegates.attach_block = functools.partial(_txt_attach_block,
                                                   copies=copies)
        delegates.files_block = functools.partial(_txt_files_block,
                                                  copies=copies)
    renderkit.txt_turns(out, turns, t_, delegates, options=options)
    return "".join(out)


def _warn_lines(items: list | None, *, lang: str) -> list[str]:
    """Строки предупреждений шапки md/txt (S1, 2.22b): «⚠ текст» по
    надписям warn_* на языке экспорта, без повторов (одно на таблицу,
    колонку или тип). Пустой/None список — пустой список (нормальная
    база: файлы байт-в-байт прежние)."""
    translate = lambda key, **kw: t(key, lang=lang, **kw)  # noqa: E731
    return labels.warning_lines(items, translate)


def _payload_attachment(item, copies: "dict | None") -> dict:
    """Вложение в JSON: словарь синтетического золотого случая — как
    есть, запись — asdict (п.1.3); при copies (WT24) у скопированного
    вложения — «copy_path» последним ключом (решение владельца: имя
    поля — «copy_path»)."""
    entry = dict(item) if isinstance(item, dict) else asdict(item)
    if copies is not None:
        note = copies.get(_att_field(item, "path"))
        if note is not None and note.status == "ok":
            entry["copy_path"] = note.rel
    return entry


def session_payload(
    session: sqlite3.Row,
    turns: list[dict],
    *,
    options: ExportOptions,
    header: dict | None = None,
    stats: dict | None = None,
    copies: "dict | None" = None,
) -> dict:
    """Структура одного диалога для JSON (и упаковки /single-file, ER-2).

    Опции — один объект ExportOptions, только по ключевому слову
    (п.1.2-б плана): tools, narration, tool_limit, all_files.
    copies — таблица решений копирования файлов чата (WT24, 2.31b):
    у скопированного вложения — поле «copy_path» (относительный путь
    копии, последним ключом; содержимое файлов в JSON не встраивается —
    решение владельца).
    Алгоритм: «session» — выбранные ключи meta в фиксированном порядке
    (р51/р60: блок шапки как в md/txt) плюс токены статистики (р62:
    четыре именованных поля, если заданы); 2.34b (замечание 3): в
    конце — числа копирования files_chat_copied/files_chat_unavailable
    (те же, что в строке «Файлы чата» шапки; без копирования их нет);
    «turns» — по ходам: index;
    request (текст, время, местное время, цитаты; 2.31b (bug50):
    развёрнутый свёрнутый промпт — unfolded_from и unfolded_partial,
    как у ZCode — WT31); модель-автор ответов
    (р50: нет поля — «LLM» при ответах, иначе None); вложения как есть
    (р81: всегда); answers (текст, время, местное, цитаты); files —
    созданные файлы (только доставленные либо все — по options.all_files),
    с типом и временем; tools (по options.tools): имя, вызов, результат
    с обрезкой (_tool_body по options.tool_limit); narration — по
    options.narration."""
    meta = session_meta(session, turns, header, lang=options.lang)
    payload = {
        "session": {
            key: meta[key]
            for key in (
                "id",
                "title",
                # р51/р60: блок шапки — как в md/txt (прежде не попадал)
                "harness",
                "project",
                "chat_type",
                "models",
                "created_at",
                "updated_at",
                "created_local",
                "updated_local",
                "requests",
                "answers",
                "files_attached",
            )
            if key in meta
        },
        "turns": [],
    }
    # р62 (я2): токены шапки — те же данные, что в строках md/txt
    if stats:
        for key, src in (("context_tokens", "context"),
                         ("context_window", "window"),
                         ("compact_at_tokens", "compact"),
                         ("total_spent_tokens", "total_spent")):
            value = stats.get(src)
            if value is not None:
                payload["session"][key] = value
    # 2.34b (замечание 3): итог копирования — те же числа, что в строке
    # «Файлы чата» шапки, последними ключами; без копирования ключей нет
    # — экспорт байт-в-байт прежний
    if copies and (meta["files_attached"] or meta["delivered"]):
        totals = getattr(copies, "totals", None)
        copied, missing = totals if totals is not None \
            else copy_totals(copies)
        payload["session"]["files_chat_copied"] = copied
        payload["session"]["files_chat_unavailable"] = missing
    for index, turn in enumerate(turns, 1):
        # р81 (п.4): вложения/созданные файлы — всегда (no_files удалён);
        # в json «Прочие» — только при all_files (как в md/txt)
        created = ([f for f in turn.created if f.delivered]
                   if not options.all_files else turn.created)
        # 2.31b (bug50): развёрнутый свёрнутый промпт — имена вложений и
        # признак неполного текста в объекте request (как у ZCode, WT31;
        # у неудачных записей текста нет — в unfolded_from они не
        # попадают); у неразвёрнутого полей нет
        unfolded = [rec for rec in getattr(turn, "unfolded", None) or []
                    if rec.source]
        request = {
            "text": turn.request,
            "at": turn.request_at,
            "at_local": local_time(turn.request_at),
            "citations": turn.citations,
        }
        if unfolded:
            request["unfolded_from"] = ", ".join(rec.name for rec in unfolded)
            if any(rec.partial for rec in unfolded):
                request["unfolded_partial"] = True
        payload["turns"].append(
            {
                "index": index,
                "request": request,
                # р50: модель-автор ответа («Auto», «GLM-5.3-Flash», «LLM»)
                "model": turn.model or (t("llm_unknown", lang=options.lang)
                                    if turn.answers else None),
                # доправка 2.38rc: окно контекста работы хода — числом
                # (context_window), только когда известно
                **renderkit.limits_fields(turn.model_limits),
                # вложения — дословно (запись → словарь в порядке полей;
                # словарь синтетического золотого случая — как есть)
                # WT24 (2.31b): у скопированного вложения — «copy_path»
                "attachments": [_payload_attachment(a, copies)
                                for a in turn.attachments],
                "answers": [
                    {
                        "text": a.text,
                        "at": a.at,
                        "at_local": local_time(a.at),
                        "citations": a.citations,
                    }
                    for a in turn.answers
                ],
                "files": [
                    {
                        "name": f.name,
                        "path": f.path,
                        "kind": file_kind(f.name, lang=options.lang),
                        "size": f.size,
                        "delivered": f.delivered,
                        "at": f.at,
                        # WT24/2.32b (bug62 «а»): у скопированного
                        # доставленного файла — «copy_path» последним
                        # ключом, как у вложений
                        **({"copy_path": copies[f.path].rel}
                           if copies is not None and copies.get(f.path)
                           is not None and copies[f.path].status == "ok"
                           else {}),
                    }
                    for f in created
                ],
                "tools": [
                    {
                        "name": tool.name,
                        "input": tool.input,
                        "output": _tool_body(tool, options.tool_limit,
                                             lang=options.lang),
                    }
                    for tool in (turn.tools if options.tools else [])
                ],
                "narration": turn.narration if options.narration else [],
            }
        )
    return payload


def render_json(
    session: sqlite3.Row,
    turns: list[dict],
    *,
    options: ExportOptions,
    header: dict | None = None,
    stats: dict | None = None,
    copies: "dict | None" = None,
) -> str:
    """Текст JSON чата: payload (session_payload) + время экспорта и
    подпись экспортёра (options.app_version) — общий финал в
    renderkit.json_text (фаза D). Опции — один объект ExportOptions,
    только по ключевому слову (п.1.2-б плана). copies — таблица решений
    копирования файлов чата (WT24), как в session_payload. S1 (2.22b):
    предупреждения
    шапки (header["warnings"]) — поле «warnings» (список строк без
    «⚠») в конце записи верхнего уровня, только когда есть."""
    translate = lambda key, **kw: t(key, lang=options.lang, **kw)  # noqa: E731
    warns = [labels.warning_text(item, translate)
             for item in labels.dedupe_warnings(
                 (header or {}).get("warnings") or ())]
    return renderkit.json_text(
        session_payload(session, turns, options=options, header=header,
                        stats=stats, copies=copies),
        options.app_version, warnings=warns or None)


def render_markdown(
    session: sqlite3.Row,
    turns: list[Turn],
    *,
    options: ExportOptions,
    header: dict | None = None,
    stats: dict | None = None,
    copies: "dict | None" = None,
) -> str:
    """Текст чата AutoClaw в md.

    Опции — один объект ExportOptions, только по ключевому слову
    (п.1.2-б плана): tools, narration, tool_limit, all_files, app_version.
    copies — таблица решений копирования файлов чата (WT24, 2.31b):
    передаёт export_one при включённом флажке «Копировать файлы чата»;
    None — флажок выключен, файл байт-в-байт прежний. При copies в
    шапке после строки «Файлы» — итог «Файлы чата: скопировано N,
    недоступно M» (решение владельца), у строк вложений — путь копии
    (в ссылке) или пометка «файл недоступен» / «файл пропущен: он
    больше 10МБ».
    Алгоритм: шапка (headerkit; строка «Файлов» — с «Прочими» при
    options.all_files); по ходам: «### N. Вы — время», запрос (пустой —
    курсивом «пустой запрос»), вложения (md_file_row), инструменты
    (render_tool), реплики (каждая строка с «> », пустые — «>»), ответы
    («### источник», повтор того же источника подряд — жирной строкой;
    время и работа — припиской), созданные файлы («Готово» и «Прочие»
    при options.all_files; строки md_file_row). Смена источника
    сбрасывается на каждом ходе (р64). Ходы — общий каркас
    renderkit.md_turns (фаза D), детали — делегаты MD."""
    title = (session["title"] or "").strip() \
        or t("fallback_title", lang=options.lang)  # 2.29b (bug29)
    meta51 = session_meta(session, turns, header, lang=options.lang)
    answers = sum(len(turn.answers) for turn in turns)
    attached_all = dedupe_files([a for turn in turns for a in turn.attachments])
    created_all = dedupe_files([f for turn in turns for f in turn.created])
    delivered_all = [f for f in created_all if f.delivered]
    other_all = [f for f in created_all if not f.delivered]

    files_text = files_line(
        len(attached_all),
        len(delivered_all),
        len(other_all) if options.all_files else None,
        lang=options.lang,
    )
    # язык — параметр (п.1.4-д/е): t с подставленным языком уходит вниз
    t_ = functools.partial(t, lang=options.lang)
    # р60 (я2): шапка — обычные строки, БЕЗ списка «- **…:**»;
    # р63 (я1): без пустой строки после «Чат:»; р63 (я3): тип чата.
    # Сборка шапки — общая (headerkit, 2.04b)
    rows = [
        f"{t_('messages')}: "
        f"{messages_line(len(turns), answers, lang=options.lang)}\n",
        f"{t_('files')}: {files_text}\n",
    ]
    if copies and (meta51["files_attached"] or meta51["delivered"]):
        # WT24 (2.31b): итог копирования — следующий строкой за «Файлы»;
        # 2.32b (bug62): строка печатается и когда копировались только
        # созданные файлы; 2.33b (bug66, решение владельца): во всех
        # форматах серии — одни и те же числа первого копирования (итог
        # хранится в таблице серии)
        totals = getattr(copies, "totals", None)
        copied, missing = totals if totals is not None \
            else copy_totals(copies)
        rows.append(f"{t_('chat_files_line')}: "
                    f"{langfmt.chat_files_line(copied, missing, lang=options.lang)}\n")
    out = headerkit.header_lines(
        "md", title,
        headerkit.header_rows(meta51, t_, rows),
        token_header_lines(stats, lang=options.lang),  # р62 (я2)
        t_("exported"), options.app_version,
        warnings=_warn_lines((header or {}).get("warnings"),
                             lang=options.lang))  # S1 (2.22b)

    # р63 (я6): промпты человека — «###»; ответ: сменился источник —
    # «###», повтор того же (модель/effort) — жирной строкой.
    # р64 (E1): ЛЮБОЙ ход-промпт меняет источник (человек → ИИ) —
    # после каждого промпта ответ снова «###»; жирным — только
    # повтор БЕЗ промежуточного сообщения (несколько ответов подряд)
    delegates = MD
    if copies:
        delegates = copy.copy(MD)
        delegates.attach_block = functools.partial(_md_attach_block,
                                                   copies=copies)
        delegates.files_block = functools.partial(_md_files_block,
                                                  copies=copies)
    renderkit.md_turns(out, turns, t_, delegates, options=options)
    return "".join(out)


def export_one(
    con: sqlite3.Connection,
    session: sqlite3.Row,
    out_path: Path,
    *,
    options: ExportOptions,
    header: dict | None = None,
    stop: "threading.Event | None" = None,
) -> tuple[Path, int]:
    """Один чат AutoClaw — в один файл (md, txt, json; 2.24b — и html).

    Опции — один объект ExportOptions, только по ключевому слову
    (п.1.2-б плана): fmt, tools, narration, tool_limit, all_files, bom,
    app_version.
    Алгоритм:
    1) прочитать данные чата: служебные файлы (load_artifacts), ходы
       (build_turns) и токены шапки (token_stats_ac, р62);
    2) WT24 (2.31b): флажок copy_files — вложения пользователя чата
       копируются в папку «<имя файла>.files» рядом (copy_attachments;
       путь вложения — workspacePath от корня воркспейса; пустая папка
       не создаётся); 2.32b (bug62 «а»): вместе с ними — доставленные
       созданные файлы («Готово к скачиванию»); таблица решений уходит
       в рендер;
    3) собрать текст по формату: json — render_json, txt — render_text,
       md — render_markdown;
    4) txt и md — добавить футер экспортёра (р60, я1); json его не получает:
       подпись там — объект «exporter»;
    5) записать файл (filekit.write_export: BOM по формату и флажку, при
       занятом имени — суффикс « (1)», ER-5); 2.30b (WT28): перед записью —
       проверка остановки (adapter.check_stop, ступень 1): событие stop
       поднято — ExportStopped, файл не начат.
    Пустой чат (нет ходов) — не ошибка: файл с одной шапкой (р60, я7).
    Возвращает фактический путь и число ходов. S1 (2.22b): предупреждения
    чтения этого чата — в живой список header["warnings"] (заведён в
    _pick_chat со схемой). stop — событие остановки от job_runner (адаптер
    передаёт self._stop_event); None — остановки нет, как у всех
    вызывающих вне job_runner."""
    artifacts = load_artifacts(con, session["session_id"],
                               lang=options.lang)
    turns = build_turns(con, session["session_id"], artifacts,
                        warnings=(header or {}).get("warnings"),
                        lang=options.lang)
    # WT24 (2.31b): копирование — ДО рендера (строкам вложений нужны
    # пути копий); имя файла освобождается заранее — папка копий по
    # ИТОГОВОМУ имени файла. Флажок выключен — ни папки, ни отличий.
    copies = None
    if options.copy_files:
        out_path = filekit.unique_path(out_path)
        copies = copy_attachments(
            session, turns,
            workspace_root(con, session["session_id"]),
            out_path.parent / (out_path.stem + ".files"),
            viewer=html_export.viewer_page if options.fmt == "html"
            else None,
            warnings=(header or {}).get("warnings"),
            series_key=f"ac:{session['session_id']}")
    stats = token_stats_ac(con, session["session_id"]).get(  # р62 (я2)
        session["session_id"])
    # р60 (я7): пустой чат — файл с одной шапкой, БЕЗ ошибки
    # р81 (п.4): параметр with_files убран — файловые блоки всегда
    if options.fmt == "json":
        body = render_json(session, turns, options=options, header=header,
                           stats=stats, copies=copies)
    elif options.fmt == "txt":
        body = render_text(session, turns, options=options, header=header,
                           stats=stats, copies=copies)
        body += headerkit.exporter_footer(options.fmt,  # р60 (я1)
                                          options.app_version)
    else:
        # html (2.24b) строится из готового Markdown: тело и футер — «md»
        body = render_markdown(session, turns, options=options,
                               header=header, stats=stats, copies=copies)
        body += headerkit.exporter_footer("md", options.app_version)
    if options.fmt == "html":
        # WT4 этап 2 (2.24b): конвертация готового Markdown в HTML;
        # title — ИТОГОВОЕ имя файла без расширения (заголовок вкладки;
        # браузер так же называет PDF), поэтому занятое имя освобождается
        # ДО конвертации (суффикс « (1)» попадает и в title; повторный
        # вызов в write_export имя не меняет — оно уже свободно)
        out_path = filekit.unique_path(out_path)
        body = html_export.convert(body, title=out_path.stem,
                                   lang=options.lang)
    # 2.30b (WT28): ступень 1 остановки — до записи файла; файл не начат
    adapter.check_stop(stop)
    # ER-5: не перезаписывать существующее (суффикс « (1)» — в filekit)
    out_path = filekit.write_export(out_path, body, options.fmt, options.bom)
    return out_path, len(turns)


class AutoClawAdapter(BaseAdapter):
    """Режим «AutoClaw Chats»: runtime.sqlite (work_sessions + neutral_session_entries).

    Язык подписей приходит параметром (ExportOptions.lang — п.1.4,
    2.16b): общего языка у модуля нет. Вызовы идут только
    из рабочего потока job_runner.
    Всё, что у движков одинаково, — в adapter.BaseAdapter (фаза E):
    открытие и закрытие базы, каркас экспорта чата, выборка чатов пака.
    Движок даёт своё: чтение базы (list_chats, _connect), поиск чата и его
    шапку (_pick_chat), запись файла (_export_one) и сборку пака
    (_pack_source, _export_pack).
    """

    # Надписи движка: общий код базы (adapter.BaseAdapter) зовёт их через self.t
    t = staticmethod(t)

    def _connect(self, db: Path, *, lang: str = "1") -> sqlite3.Connection:
        """Соединение с базой AutoClaw и проверка, что это она: в файле есть
        таблица work_sessions.

        Алгоритм: открыть файл только на чтение (connect); ошибки sqlite
        при первом запросе (файл не база, сломан) — закрыть соединение и
        поднять AdapterError «не база AutoClaw» на языке lang (bug15);
        (KNOWN_BUGS bug10, исправлено в 2.12b: раньше наружу выходил
        системный «DatabaseError: file is not a database», а соединение
        оставалось открытым); таблицы нет — закрыть соединение и поднять
        ту же AdapterError: чужой или сломанный файл — понятная ошибка
        вместо traceback «no such table». S1 (2.22b): сразу — одна
        сверка «тихих мест» (schema_warnings): таблицы work_workspaces
        и work_runs с их колонками — предупреждения в self.warnings
        (паспорт, раздел 6)."""
        con = connect(db)
        try:
            has_work_sessions = con.execute(
                "select 1 from sqlite_master where type = 'table' and name = 'work_sessions'"
            ).fetchone() is not None
        except sqlite3.Error:
            con.close()      # файл не база sqlite: соединение не бросаем
            raise AdapterError(t("err_db_invalid", lang=lang, p=db)) from None
        if not has_work_sessions:
            con.close()
            raise AdapterError(t("err_db_invalid", lang=lang, p=db))
        self.warnings.extend(schema_warnings(con, {
            "work_workspaces": ["workspace_id", "display_name",
                                "is_default"],
            "work_runs": ["session_id", "status", "created_at",
                          "usage_json"],
        }))
        return con

    def list_chats(self, con: sqlite3.Connection,
                   index_db: str | None = None, *,
                   lang: str = "1") -> list[dict]:
        """Список чатов AutoClaw для таблицы GUI.

        Алгоритм:
        1) прочитать имена проектов (workspace_names) и контекст каждого чата
           в токенах (usage_tokens_ac — графа «Ток», р61);
        2) для каждой сессии (load_sessions — вместе с архивом и удалёнными)
           сосчитать запросы: записи с entry_type='request';
        3) собрать строку таблицы: id, название, токены, проект (пусто — вне
           проекта или проект по умолчанию, раунд 26), скрытость и метка «Тип»
           («del» важнее «arch», раунды 48/49), даты создания и обновления —
           исходные и местные, число запросов.
        Второй параметр (index_db) у AutoClaw не используется — он в общем
        интерфейсе адаптеров ради ZCode.
        """
        names = workspace_names(con)
        ctx = usage_tokens_ac(con)  # р61: «Ток» — totalTokens ответов
        rows = []
        for s in load_sessions(con):
            turns = con.execute(
                "select count(*) from neutral_session_entries "
                "where session_id=? and entry_type='request'",
                (s["session_id"],),
            ).fetchone()[0]
            rows.append({
                "id": s["session_id"],
                "title": s["title"],
                # р61: контекст чата = usage.totalTokens последнего
                # answer (GUI AC: «Контекст 7.5%/1М»)
                "tokens": ctx.get(s["session_id"]),
                # раунд 24/26: проект = display_name НЕ-дефолтного
                # workspace; вне проекта — пустая строка; субагентов
                # в списке AutoClaw нет; р48/49: archived_at/deleted_at —
                # скрытый чат, метка «arch»/«del» (чекбокс «Показывать
                # скрытые»); иных типов у AutoClaw нет (visibility всегда
                # private, external_chat_type/draft пусты — р49)
                "project": names.get(s["workspace_id"], ""),
                "hidden": s["deleted_at"] is not None
                          or s["archived_at"] is not None,
                "type": ("del" if s["deleted_at"] is not None
                         else "arch" if s["archived_at"] is not None else ""),
                "created_at": s["created_at"],
                "updated_at": s["updated_at"],
                "created_local": local_time(s["created_at"]),
                "updated_local": local_time(s["updated_at"]),
                "requests": turns,
            })
        return rows

    # Имя файла чата движка: база собирает из него путь (sub/имя)
    build_filename = staticmethod(build_filename)

    def _pick_chat(self, con: sqlite3.Connection, chat_id: str,
                   index_db: str | None, *, lang: str) -> tuple:
        """Найти чат AutoClaw и то, что нужно для его файла.

        Алгоритм:
        1) имена проектов (workspace_names) и все сессии (load_sessions);
        2) сессия — pick_session по запросу (id, начало id, часть названия);
           нет или подходит несколько — AdapterError;
        3) проект чата — имя НЕ-дефолтного workspace, вне проекта — пустая
           строка (раунды 24/26);
        4) шапка чата: харнесс AutoClaw, версии в данных нет (None), проект
           (р51).
        Возвращает (сессия, проект, шапка). index_db (2-я база ZCode)
        движку не нужен — параметр общего интерфейса. S1 (2.22b): шапка
        несёт «warnings» — живой список предупреждений этого экспорта
        (снимок схемы адаптера; найденное при чтении чата допишет
        build_turns)."""
        names = workspace_names(con)
        sessions = load_sessions(con)
        session = adapter.pick_session(sessions, chat_id, t, "session_id",
                                       False, lang=lang)
        raw_sub = names.get(session["workspace_id"], "")
        header = {"harness": "AutoClaw", "version": None, "project": raw_sub,
                  "warnings": list(self.warnings)}
        return session, raw_sub, header

    def _export_one(self, con: sqlite3.Connection, session: sqlite3.Row,
                    out_path: Path, options: ExportOptions,
                    header: dict) -> tuple:
        """Рендер и запись файла чата — export_one движка: объект опций
        передаётся целиком (п.1.2 плана). 2.30b (WT28): вниз уходит и
        событие остановки адаптера (self._stop_event) — им движок
        проверяет остановку перед записью файла."""
        return export_one(
            con,
            session,
            out_path,
            options=options,
            header=header,
            stop=self._stop_event,
        )

    _id_key = "session_id"  # ключ id сессии в строках load_sessions

    def _pack_source(self, con: sqlite3.Connection, index_db: str | None,
                     include_hidden: bool) -> tuple:
        """Сессии пака и имена проектов (контекст сборки).

        Алгоритм: прочитать имена проектов (workspace_names) и все сессии
        (load_sessions — с архивом и удалёнными); без include_hidden убрать
        архивные и удалённые (р49: как у ZCode — скрытые исключены, пока
        не попросили «включая скрытые»). index_db движку не нужен."""
        names = workspace_names(con)
        sessions = load_sessions(con)
        if not include_hidden:
            sessions = [s for s in sessions
                        if s["deleted_at"] is None
                        and s["archived_at"] is None]
        return sessions, names

    def _export_pack(self, con: sqlite3.Connection, sessions: list,
                     out_dir: Path, options: ExportOptions, selected: bool,
                     names: dict) -> dict:
        """Собрать и записать пак AutoClaw: все чаты списка — в ОДИН файл
        формата (ER-2; раунд 20 — чекбокс «Экспорт в один файл»).

        Алгоритм:
        1) файл «AC-ALL-<дата создания первого чата>.<формат>» — в папке
           экспорта (создаётся); занятое имя — суффикс « (1)» (filekit);
        2) каждый чат списка: служебные файлы, ходы (build_turns), токены
           шапки; счётчики — ходы и чаты; р64 (E4): пустой чат тоже входит
           в пак — с одной шапкой, как в отдельном экспорте;
        3) json — объекты чатов (session_payload) списком «sessions» и
           время экспорта — общая сборка renderkit.pack_json (фаза D);
           задана версия — поле «exporter» (подпись);
        4) txt и md — перед чатом метка «Новый диалог <проект\\файл>»
           (без папки, если проекта нет; раунд 25/29), затем текст чата
           (render_text / render_markdown); чаты разделяются и
           подписываются общей сборкой renderkit.pack_text (фаза D):
           txt — два ряда по 60 знаков «=», md — «---» на соседних
           строках под заголовком «# <Все диалоги|Выбранные диалоги> (N)»,
           в конце — футер экспортёра (р60, я1);
        5) запись filekit.write_export: свободное имя (ER-5) и BOM —
           по формату и флажку;
        6) 2.30b (WT28): проверка остановки (adapter.check_stop, ступень 1)
           — после каждого чата и перед каждой записью (файл чата и
           супероглавление HTML-пака, итоговый пак): событие остановки
           адаптера поднято — ExportStopped, файл не начат.
        Возвращает путь файла, число чатов и число ходов. S1 (2.22b):
        предупреждения схемы адаптера и найденное при чтении чатов —
        в пак целиком (json — поле «warnings»; md — «⚠ …» после
        заголовка пака; txt — в начале файла); шапки чатов внутри пака
        предупреждений не повторяют."""
        pack_label = (t("selected_chats", lang=options.lang)
                      if selected else t("all_chats", lang=options.lang))
        out_dir.mkdir(parents=True, exist_ok=True)
        day = filekit.file_date_iso(sessions[0]["created_at"])
        # WT24 (2.31b): папка копий одна на пак — «<имя пака>.files»
        # рядом с файлом пака (решение владельца, вариант 1), в ней
        # подпапка каждого чата (имя — как у файла чата); имя пака
        # освобождается заранее (ER-5), чтобы ствол совпадал с папкой
        path = filekit.unique_path(out_dir / f"AC-ALL-{day}.{options.fmt}")
        pack_copies: Path | None = (out_dir / (path.stem + ".files")
                                    if options.copy_files else None)
        total = 0
        packed = 0
        # S1 (2.22b): предупреждения пака — схема + всё при чтении чатов
        local: list = list(self.warnings)
        if options.fmt == "html":
            # WT4 этап 2 (2.24b): «все чаты в один файл» для HTML — папка
            # с файлами чатов пака (без подпапок проектов) и рядом файл
            # «<имя папки>.html» — супероглавление (решение владельца).
            # Файл чата — тот же текст, что экспорт MD с теми же
            # опциями, затем конвертация; предупреждения пака
            # собираются, но шапки файлов их не повторяют — как в паке
            folder = filekit.unique_path(out_dir / f"AC-ALL-{day}")
            folder.mkdir(parents=True, exist_ok=True)
            if pack_copies is None:  # WT24: папка копий — «<имя пака>.files»
                pack_copies = out_dir / (folder.name + ".files")
            used: set[str] = set()
            chats: list[tuple[str, str, list]] = []
            for s in sessions:
                adapter.check_stop(self._stop_event)  # 2.30b (WT28): чат сделан
                artifacts = load_artifacts(con, s["session_id"],
                                           lang=options.lang)
                turns = build_turns(con, s["session_id"], artifacts,
                                    warnings=local, lang=options.lang)
                # р64 (E4): пустой чат — файл с одной шапкой, как в паке
                total += len(turns)
                packed += 1
                adapter.report_pack(packed, len(sessions))
                chat_header = {"harness": "AutoClaw", "version": None,
                               "project": names.get(s["workspace_id"], "")}
                chat_stats = token_stats_ac(con, s["session_id"]).get(  # р62 (я2)
                    s["session_id"])
                name = build_filename(s, "html", used)
                # WT24 (2.31b): копии чата — подпапка по имени его файла
                # в папке пака; путь к копии решается из файла чата — «../»
                copies = None
                chat_path = folder / name
                if options.copy_files:
                    chat_path = filekit.unique_path(chat_path)
                    copies = copy_attachments(
                        s, turns,
                        workspace_root(con, s["session_id"]),
                        pack_copies, viewer=html_export.viewer_page,
                        rel_prefix="..", subfolder=chat_path.stem,
                        warnings=local,
                        series_key=f"ac:{s['session_id']}")
                body = render_markdown(s, turns, options=options,
                                       header=chat_header, stats=chat_stats,
                                       copies=copies)
                body += headerkit.exporter_footer("md", options.app_version)
                adapter.check_stop(self._stop_event)  # 2.30b (WT28): до записи
                file_path = filekit.write_export(
                    chat_path,
                    html_export.convert(body, title=Path(name).stem,
                                        lang=options.lang),
                    "html", options.bom)
                chats.append((file_path.name, s["title"] or "",
                              html_export.turn_entries(body,
                                                       lang=options.lang)))
            translate = lambda key, **kw: t(key, lang=options.lang, **kw)  # noqa: E731
            warns = [labels.warning_text(item, translate)
                     for item in labels.dedupe_warnings(local)]
            # имя супероглавления освобождается ДО конвертации: title —
            # итоговое имя файла (как у файлов чатов)
            super_path = filekit.unique_path(out_dir / f"{folder.name}.html")
            super_doc = html_export.convert_pack(
                super_path.stem, pack_label=f"{pack_label} ({packed})",
                warns=warns, chats=chats, lang=options.lang,
                folder_name=folder.name)
            adapter.check_stop(self._stop_event)  # 2.30b (WT28): до записи
            path = filekit.write_export(super_path, super_doc, "html",
                                        options.bom)
            return {"path": str(path.resolve()), "sessions": packed,
                    "requests": total}
        if options.fmt == "json":
            items = []
            for s in sessions:
                adapter.check_stop(self._stop_event)  # 2.30b (WT28): чат сделан
                artifacts = load_artifacts(con, s["session_id"],
                                           lang=options.lang)
                turns = build_turns(con, s["session_id"], artifacts,
                                    warnings=local, lang=options.lang)
                # р64 (E4): пустые чаты тоже попадают в пак (шапка),
                # как в отдельном экспорте
                total += len(turns)
                packed += 1
                adapter.report_pack(packed, len(sessions))
                # WT24 (2.31b): копии чата — подпапка по имени его файла
                copies = None
                if options.copy_files:
                    copies = copy_attachments(
                        s, turns,
                        workspace_root(con, s["session_id"]),
                        pack_copies,
                        subfolder=Path(build_filename(
                            s, options.fmt)).stem,
                        warnings=local,
                        series_key=f"ac:{s['session_id']}")
                items.append(session_payload(
                    s, turns, options=options,
                    header={"harness": "AutoClaw", "version": None,
                            "project": names.get(s["workspace_id"], "")},
                    stats=token_stats_ac(con, s["session_id"]).get(  # р62 (я2)
                        s["session_id"]),
                    copies=copies))
            translate = lambda key, **kw: t(key, lang=options.lang, **kw)  # noqa: E731
            warns = [labels.warning_text(item, translate)
                     for item in labels.dedupe_warnings(local)]
            body = renderkit.pack_json(items, options.app_version,
                                       warnings=warns or None)  # фаза D
        else:
            chunks = []
            for s in sessions:
                adapter.check_stop(self._stop_event)  # 2.30b (WT28): чат сделан
                artifacts = load_artifacts(con, s["session_id"],
                                           lang=options.lang)
                turns = build_turns(con, s["session_id"], artifacts,
                                    warnings=local, lang=options.lang)
                # р64 (E4): пустые чаты тоже попадают в пак (шапка),
                # как в отдельном экспорте
                total += len(turns)
                packed += 1
                adapter.report_pack(packed, len(sessions))
                # раунд 25/29: в метке — проект\\файл (паритет с ZCode,
                # Я5/Я6); пустое имя проекта — без префикса
                name = build_filename(s, options.fmt)
                raw_sub = names.get(s["workspace_id"], "")
                sub = filekit.safe_filename(raw_sub) if raw_sub else ""
                rel = f"{sub}\\{name}" if sub else name
                label = t("new_dialog", lang=options.lang, path=rel)
                chat_header = {"harness": "AutoClaw", "version": None,
                               "project": raw_sub}
                chat_stats = token_stats_ac(con, s["session_id"]).get(  # р62 (я2)
                    s["session_id"])
                # WT24 (2.31b): копии чата — подпапка по имени его файла
                copies = None
                if options.copy_files:
                    copies = copy_attachments(
                        s, turns,
                        workspace_root(con, s["session_id"]),
                        pack_copies, subfolder=Path(name).stem,
                        warnings=local,
                        series_key=f"ac:{s['session_id']}")
                if options.fmt == "txt":
                    chunks.append(label + "\n\n" + render_text(
                        s, turns, options=options, header=chat_header,
                        stats=chat_stats, copies=copies))
                else:
                    chunks.append(label + "\n\n" + render_markdown(
                        s, turns, options=options, header=chat_header,
                        stats=chat_stats, copies=copies))
            # pack_label, а не label: внутри цикла label — метка чата
            body = renderkit.pack_text(chunks, options.fmt, pack_label,
                                       options.app_version,
                                       warnings=_warn_lines(
                                           local,
                                           lang=options.lang))  # S1 (2.22b)
        # ER-5: не перезаписывать существующее (суффикс « (1)» — в filekit)
        adapter.check_stop(self._stop_event)  # 2.30b (WT28): до записи пака
        path = filekit.write_export(path, body, options.fmt, options.bom)
        return {"path": str(path.resolve()), "sessions": packed, "requests": total}

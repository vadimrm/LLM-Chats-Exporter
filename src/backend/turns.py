# -*- coding: utf-8 -*-
"""Записи хода чата — описанные объекты вместо словарей (п.1.3 плана
work_docs/work_plan.txt).

Зачем: ход чата был словарём со строковыми ключами — опечатка в ключе
не ловилась до экспорта у пользователя. Теперь каждое место работы с
ходом проверяется атрибутами: несуществующее поле — AttributeError уже
на прогоне тестов. Список полей виден здесь — это пригодится новым
возможностям пункта 2 плана.

Модуль только с данными: обычные dataclass без slots и методов (п.1.3-а).
slots нет, потому что поля ходов меняются по ходу экспорта
(assign_artifacts дописывает created/attachments ходам, build_turns —
tools/answers/narration/call_ids, модель подписывается последним
ответом). Необязательные поля получают умолчание, равное тому, что
раньше возвращал .get("ключ"): None или явное значение; поля-списки —
свежий список (field(default_factory=list), общий список нельзя).

Формы записей у движков разные, поэтому у каждого движка свои классы.
Записи AutoClaw — 2.16b, записи ZCode — 2.17b (задача B); имена ZCode-
классов с префиксом Zc — чтобы не путать с автоклавскими (поля и формы
записей у движков разные). Имена полей — те же ключи, что были у
словарей; порядок полей = сегодняшний порядок ключей (вложения ходов
идут в JSON-экспорт дословно — порядок ключей часть байтов результата).

Классы AutoClaw:
- Turn        — ход: запрос, цитаты, время, вложения, ответы, вызовы
                инструментов, реплики, id вызовов, созданные файлы,
                подпись модели последнего ответа (р50), развёрнутые
                вложения свёрнутого промпта (2.31b, bug50);
- Answer      — ответ: текст, время, цитаты;
- ToolCall    — вызов инструмента: имя, вызов (JSON-объект или строка),
                результат (None до tool_result);
- Attachment  — вложение запроса: имя, путь, MIME, размер;
- CreatedFile — созданный файл (governed_tool_artifacts): id, id вызова,
                id инструмента, имя, путь, MIME, размер, время, признак
                «готов к скачиванию» (deliver);
- AcUnfolded  — развёрнутое вложение свёрнутого промпта (2.31b, bug50):
                имя, источник текста, признак неполноты — форма
                ZcUnfolded, у движков свои классы.

Классы ZCode (поля и порядок — по инвентаризации 2.17b, словарь хода
в build_turns и ключи, досыпаемые по ходу разбора базы):
- ZcTurn       — ход: запрос, время, вложения, ответы, вызовы инструментов,
                 реплики, номер сообщения (_seq), флаги «система»/«копия
                 контекста», заметка форка, модель и время работы последнего
                 ответа (р50/р60), ход-сводка уплотнения (summary_history)
                 и его граница (compaction_before, compaction_tokens, р43);
- ZcAnswer     — ответ: текст, время (миллисекунды эпохи);
- ZcToolCall   — вызов инструмента: имя, статус, вызов, результат;
- ZcAttachment — вложение запроса: имя, путь, MIME, размер (может не
                 прийти — None). Порядок полей = порядок ключей словаря в
                 build_turns: вложения идут в JSON дословно.

Цитаты (citations) записью не стали: в JSON-экспорт они идут дословно,
по полям их не читает ни один сборщик (инвентаризация 2.16b) — остались
словарями (п.1.3-а: классы на каждый вид записи, который читается по
полям).
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Turn:
    """Ход чата AutoClaw: порядок полей = порядок ключей словаря в
    build_turns (п.1.3-г); model добавлялась после создания словаря —
    поле в конце с умолчанием None (как .get("model")); unfolded —
    2.31b (bug50): развёрнутые вложения свёрнутого промпта, записи
    AcUnfolded по одной на вложение-кандидат, включая неудачные;
    model_limits — доправка 2.38rc: пределы модели хода (окно контекста,
    максимум вывода)."""

    request: str = ""
    citations: list = field(default_factory=list)
    request_at: str | None = None
    attachments: list = field(default_factory=list)
    answers: list = field(default_factory=list)
    tools: list = field(default_factory=list)
    narration: list = field(default_factory=list)
    call_ids: list = field(default_factory=list)
    created: list = field(default_factory=list)
    model: str | None = None
    unfolded: list = field(default_factory=list)
    # доправка 2.38rc: пределы модели хода — (окно контекста или None,
    # максимум вывода или None); у AutoClaw окно лежит в записи работы
    # хода (work_runs.usage_json → windowTokens), максимума вывода в базе
    # нет — None; данных нет — None (подпись без скобок, как прежде)
    model_limits: tuple | None = None


@dataclass
class Answer:
    """Ответ AutoClaw: текст, время (строка ISO), цитаты."""

    text: str = ""
    at: str | None = None
    citations: list = field(default_factory=list)


@dataclass
class ToolCall:
    """Вызов инструмента AutoClaw: имя (без данных — «tool»), вызов,
    результат (None, пока не пришёл tool_result)."""

    name: str = ""
    input: object = None
    output: object = None


@dataclass
class Attachment:
    """Вложение запроса AutoClaw: имя, путь, MIME, размер в байтах."""

    name: str = ""
    path: str = ""
    media: str = ""
    size: int = 0


@dataclass
class CreatedFile:
    """Созданный файл AutoClaw (артефакт «card»): порядок полей = порядок
    ключей словаря в load_artifacts."""

    id: object = None
    call_id: str = ""
    tool: str = ""
    name: str = ""
    path: str = ""
    media: str = ""
    size: int = 0
    at: str | None = None
    delivered: bool = False


@dataclass
class ZcTurn:
    """Ход чата ZCode: порядок полей = порядок ключей словаря в
    build_turns (литерал) и ключей, досыпаемых по ходу разбора базы:
    fork_note (уведомление форка, раунд 40), model и work_secs (р50/р60),
    summary_history/compaction_tokens (ход-сводка, р43), compaction_before
    (маркер границы), reverted (S1 2.23b: ход отменён откатом — запрос
    этого хода не входит в живую ветку session.revert), unfolded
    (2.30b, WT31: развёрнутые вложения свёрнутого промпта — записи
    ZcUnfolded, по одной на вложение, включая неудачные); model_limits —
    доправка 2.38rc: пределы модели ответа. _seq — номер
    сообщения базы (срез ctx-режима, р43); у хода-сводки его нет.
    fork_note остаётся словарём — запись сервиса fork_map, в экспорт
    идёт только её строка line."""

    request: str = ""
    request_at: int | None = None
    attachments: list = field(default_factory=list)
    answers: list = field(default_factory=list)
    tools: list = field(default_factory=list)
    narration: list = field(default_factory=list)
    _seq: int | None = None
    system: bool = False
    context_copy: bool = False
    fork_note: dict | None = None
    model: str | None = None
    work_secs: float | None = None
    summary_history: bool = False
    compaction_before: bool = False
    compaction_tokens: int | None = None
    reverted: bool = False
    unfolded: list = field(default_factory=list)
    # 2.33b (пункт Е): созданные моделью файлы хода — вызовы Write/Edit
    created: list = field(default_factory=list)
    # доправка 2.38rc: пределы модели ответа — (окно контекста или None,
    # максимум вывода или None) по паре «тариф, модель» строки model_usage
    # ответившего (zcode_export.model_limits); данных нет — None
    model_limits: tuple | None = None


@dataclass
class ZcAnswer:
    """Ответ ZCode: текст, время (миллисекунды эпохи, как в базе)."""

    text: str = ""
    at: int | None = None


@dataclass
class ZcToolCall:
    """Вызов инструмента ZCode: имя, статус, вызов, результат (строка —
    build_turns приводит не-строку к json)."""

    name: str = ""
    status: str = "?"
    input: object = None
    output: str = ""


@dataclass
class ZcAttachment:
    """Вложение запроса ZCode: порядок полей = порядок ключей словаря в
    build_turns — вложения идут в JSON-экспорт дословно (порядок ключей
    часть байтов результата); превью (2.30b, WT31) и признак его
    обрезки в JSON не попадают — в экспорте вложение как прежде
    четырьмя полями, превью нужно только развёртыванию свёрнутого
    промпта. Размера и превью может не быть (None/пусто)."""

    name: str = ""
    path: str = ""
    media: str = ""
    size: int | None = None
    preview: str | None = None
    preview_truncated: bool = False


@dataclass
class ZcCreatedFile:
    """Файл, созданный моделью ZCode (2.33b, пункт Е — решение
    владельца «Да», вариант Б): вызов инструмента Write или Edit; путь
    — state.input.file_path (файл на диске — источник копии). Копируется
    теми же правилами, что вложения (filekit.copy_chat_files: имя по
    содержимому, предел 10 МБ, long_path, страница-просмотрщик); ключ в
    таблице решений — путь (повтор пути — одна копия). media — по
    расширению (mimetypes); size — размер файла на диске на момент
    сбора."""

    path: str = ""
    name: str = ""
    media: str = ""
    size: int | None = None
    tool: str = ""


@dataclass
class ZcUnfolded:
    """Развёрнутое вложение свёрнутого промпта (2.30b, WT31): по записи
    на каждое вложение-кандидат хода, в порядке вложений. source —
    откуда взят текст («file» — файл на диске, «preview» — превью
    базы); пустой source — развернуть не удалось (файла и превью нет),
    текста от записи нет, печатается примечание о неудаче. partial —
    текст неполный (в базе было только начало свёрнутого промпта)."""

    name: str = ""
    source: str = ""
    partial: bool = False


@dataclass
class AcUnfolded:
    """Развёрнутое вложение свёрнутого промпта AutoClaw (2.31b, bug50):
    та же форма, что у ZcUnfolded, — по записи на каждое вложение-кандидат
    хода, в порядке вложений. source — откуда взят текст («file» — файл
    на диске, путь вложения от корня воркспейса work_workspaces);
    пустой source — развернуть не удалось. В базе AutoClaw превью
    вложения не хранится (факты шага 4 раунда 2.31b: поле preview у
    записей attachment нет), поэтому «preview» у этого движка не
    возникает; partial и «preview» оставлены — отображение примечаний
    держит все ветки ZCode (если превью появится в будущих версиях).
    partial — текст неполный (в базе было только начало)."""

    name: str = ""
    source: str = ""
    partial: bool = False

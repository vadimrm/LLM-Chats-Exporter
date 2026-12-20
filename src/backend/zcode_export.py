#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Адаптер ZCode: чтение db.sqlite (только на чтение) и экспорт чатов
в Markdown, TXT и JSON (AGREEMENTS_ARCHIVE.md, раунд 19).

Было CLI-движком с /api-контрактом; после слияния в один exe — модуль
с классом ZCodeAdapter (интерфейс — backend/adapter.py). Отличия от
AutoClaw-адаптера: таблицы session/message/part, имена ZC-*, папки
проектов (последний компонент session.directory), опция служебных
файлов не поддерживается (игнорируется). База открывается только на
чтение; если она занята приложением ZCode, копируется (db+wal+shm) во
временный каталог и читается копия (каталог убирает close()).
Репозиторий (GUI): github.com/vadimrm/LLM-Chats-Exporter; материнский
CLI-проект: github.com/vadimrm/AutoClaw.Z.ai-ExportChat
"""

from __future__ import annotations

import functools
import json
import os
import re
import shutil
import sqlite3
import base64
import copy
import tempfile
import threading
from datetime import datetime
from pathlib import Path
from typing import Callable
from urllib.parse import quote, urlsplit

from adapter import (AdapterError, BaseAdapter, ExportOptions,
                     schema_warnings)  # S1 (2.22b): сверка «тихих мест»
import adapter  # раунд 2.06b, фаза F: pick_session — с именем модуля:
                # импорт имени оставил бы в движке старый адрес (план, §3.0)
import textfmt  # раунд 2.01b, фаза A: общее форматирование текста (язык — параметром)
import langfmt  # 2.28b (WT20, этап 2): оформление чисел и слов — один модуль
import filekit  # раунд 2.03b, фаза B: имена и запись файлов экспорта
import mimetypes  # 2.33b (пункт Е): тип носителя созданного файла
import headerkit  # раунд 2.03b, фаза B: подпись экспортёра (шапка, футер, JSON)
import labels  # раунд 2.06b, фаза F: надписи экспортируемых файлов
import renderkit  # раунд 2.07b, фаза D: общий каркас рендеров (json_text и далее)
import html_export  # WT4 этап 2 (2.24b): формат HTML — из готового Markdown
import turns  # п.1.3 плана (2.17b): записи хода — объекты вместо словарей
# Классы ходов — прямыми именами: параметр «turns» функций движка и
# локальные списки ходов затеняют модуль (как в AutoClaw с 2.16b)
from turns import (ZcAttachment, ZcAnswer, ZcCreatedFile, ZcToolCall,
                   ZcTurn,  # 2.30b (WT31)
                   ZcUnfolded)

# р63 (я4): TOOL_IN_MAX (фикс 1200 для входа инструмента) убран — вызов
# обрезается тем же полем «Максимальная длина, литер», что и результат

# S1 (2.22b), «тихие места»: привычные значения, которых достаточно
# нормальным базам (снимки db-2.00 и db-pre-2026-11-28; task_type —
# SESSION_TASK_TYPES исходников ZCode 4.0). Чего в наборах нет —
# предупреждение warn_unknown_kind, пропуск как прежде.
# 2.33b (пункт Е): инструменты записи — созданные моделью файлы
_CREATING_TOOLS = frozenset({"Write", "Edit"})

KNOWN_PART_TYPES = frozenset({
    "text", "reasoning", "tool", "file", "compaction",
    "step-start", "step-finish", "timeline"})
KNOWN_TASK_TYPES = frozenset({
    "", "interactive", "fork", "selection_side_chat", "workflow_parent",
    "workflow_child", "subagent_child", "nested_workflow_child"})

# Надписи экспортируемых файлов: {язык: {ключ: текст}} — все три языка
# сразу, неизменяемая по смыслу константа модуля. Общий источник на два
# движка — labels.py (раунд 2.06b); читает их t; порядок ключей — какой
# был у движка до перевода. Скрытого языка у модуля больше нет (п.1.4,
# 2.17b): язык приходит параметром lang от адаптера (options.lang).
LABELS = labels.for_engine("zcode")

# WT20 (2.27b): ключи надписей в коде — прежние (короткие); в lang.N и в
# таблицах — ключи файла (exp_…/exp_zc_…/warn_…). Отображение — здесь.
_FILE_KEY = {key: labels.file_key("zcode", key)
             for key in labels.ORDER["zcode"]}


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
    и язык движка. Это постоянная обёртка (REFACTOR_PLAN.md, §3.0).
    """
    return labels.text(LABELS, lang, _FILE_KEY.get(key, key), **kwargs)


# ------------------------------------------------------------- база данных


def connect_ro(db: Path, *, lang: str = "1"
                ) -> tuple[sqlite3.Connection, Path | None]:
    """Открытие только на чтение; при настоящей блокировке — временная копия.

    Файл обязательно проверяется на принадлежность к базе ZCode (таблица
    session): чужой/сломанный файл -> понятная ошибка, а не traceback.
    Копия делается ТОЛЬКО при настоящей блокировке базы («database is
    locked», либо файл не открывается, пока он есть на диске); отсутствие
    таблицы session проверяется без копии (KNOWN_BUGS bug11, исправлено
    в 2.12b: раньше любая ошибка sqlite увозила файл в %TEMP% целиком).
    На пути ошибки соединение закрывается и папка копии убирается —
    в %TEMP% ничего не остаётся. Возвращает (соединение, временная папка
    или None — её удаляет close() адаптера).
    """
    def open_ro() -> sqlite3.Connection:
        """Соединение только на чтение; таймаут 5 с — как было."""
        con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True, timeout=5)
        con.row_factory = sqlite3.Row
        return con

    def has_session(con: sqlite3.Connection) -> bool:
        """Есть ли таблица session. Запрос наружу исключений не прячет:
        по ним отличают блокировку от чужого файла."""
        return con.execute(
            "select 1 from sqlite_master where type = 'table' and name = 'session'"
        ).fetchone() is not None

    def locked(exc: sqlite3.Error) -> bool:
        """Настоящая блокировка: база занята приложением либо файл есть,
        но не открывается (занят целиком). Чужой файл и отсутствующий —
        не блокировка: копии им не нужны."""
        message = str(exc).lower()
        if "database is locked" in message:
            return True
        return "unable to open" in message and db.is_file()

    con = None
    try:
        con = open_ro()
        if has_session(con):
            return con, None
        con.close()      # чужая база sqlite: таблицы нет — копия не нужна
        raise AdapterError(t("err_db_invalid", lang=lang, p=db))
    except sqlite3.Error as exc:
        if con is not None:
            con.close()  # неудавшееся соединение не держит файл
            con = None
        if not locked(exc):
            raise AdapterError(t("err_db_invalid", lang=lang, p=db)) from None

    tmp = Path(tempfile.mkdtemp(prefix="zcode-export-"))
    con = None
    try:
        for ext in ("", "-wal", "-shm"):
            src = Path(str(db) + ext)
            if src.is_file():
                shutil.copy2(src, tmp / ("db.sqlite" + ext))
        con = sqlite3.connect(tmp / "db.sqlite")
        con.row_factory = sqlite3.Row
        if not has_session(con):
            raise AdapterError(t("err_db_invalid", lang=lang, p=db))
        return con, tmp
    except AdapterError:
        if con is not None:
            con.close()
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    except sqlite3.Error:
        if con is not None:
            con.close()
        shutil.rmtree(tmp, ignore_errors=True)
        raise AdapterError(t("err_db_invalid", lang=lang, p=db)) from None


# ------------------------------------------------------------- время/имена

def ms_to_dt(ms: int) -> datetime | None:
    """Момент времени в местном поясе из миллисекунд эпохи (так
    хранит время ZCode). Алгоритм — в textfmt.ms_to_dt."""
    return textfmt.ms_to_dt(ms)


def local_time(ms: int) -> str:
    """Момент ZCode (миллисекунды эпохи) в местном времени — «ДД.ММ.ГГГГ ЧЧ:ММ»; даты нет или она вне диапазона системы — пустая строка."""
    dt = ms_to_dt(ms)
    return dt.strftime("%d.%m.%Y %H:%M") if dt else ""


def iso_time(ms: int) -> str:
    """Момент ZCode (миллисекунды эпохи) в местном времени — ISO с точностью до секунды; даты нет или она вне диапазона системы — пустая строка."""
    dt = ms_to_dt(ms)
    return dt.isoformat(timespec="seconds") if dt else ""


def _plural(n: int, one: str, few: str, many: str) -> str:
    """Русская форма слова по числу: 1 запрос, 2 запроса, 5 запросов. Алгоритм — в textfmt.plural; от языка не зависит."""
    return textfmt.plural(n, one, few, many)


# обёртки fmt_num/n_tokens/fmt_duration удалены (п.1.4-г, 2.17b): textfmt
# зовётся напрямую с языком; адреса — в реестре MOVED (test_structure)


# 2.38rc (bug82): карта — ПОСЛЕДНИЙ запас: прежде окно самого чата ищет
# context_window (глава «окно контекста чата» ниже).
# р81 (п.3): карта моделей → окно контекста (токенов). В базе ZCode окна
# нет (р62); 1М = 1 000 000 — как в примере владельца (28 019 → 2.8%).
# Модель не из карты → «(X%/1М)» не выводится вовсе.
# Карточка 9 копилки (2.19b): glm-5.4 (в базе model_id «GLM-5.4», ключ —
# в нижнем регистре) — окно как у GLM-5.3 (решение владельца 28.11).
# Источник (28.11.2026): docs.bigmodel.cn — официальные страницы моделей
# Zhipu/BigModel: GLM-5.3 — «支持 1M 上下文窗口，最大输出 Tokens 为 128K»;
# GLM-5.3-Flash — «上下文窗口 1M» и «文本参数与 GLM-5.3 保持一致，支持
# 1M 上下文»; GLM-5.4 — «上下文窗口 1M». Числа окна в документации не
# названо (только обозначение «1M»), поэтому 1 000 000 оставлено для
# всех трёх (предположение владельца «1М = 2^20 = 1 048 576» официально
# не подтверждено; надпись «1М»/«1M» не зависит от этого числа).
MODEL_WINDOWS = {
    "glm-5.3": 1_000_000,
    "glm-5.3-flash": 1_000_000,
    "glm-5.4": 1_000_000,
}


# ------------------------------------------ 2.38rc (bug82): окно контекста чата
#
# В базе ZCode самого окна нет, но каждая часть уплотнения (type='compaction')
# несёт compactBoundary.autoCompactThreshold — порог автосжатия, по которому
# работал этот чат. Порог ZCode считает от окна модели (исходники — папка
# z5_zcode_src, apps/zcode-cli/packages/core/src/compact/policy.ts; та же
# формула — frontend/tests/ctx_size.py, compaction_threshold):
#     порог = окно − min(макс. вывод, max(21 000, 8 % окна)) − 13 000.
# Обратный ход (window_from_threshold): известным окнам соответствуют
# непересекающиеся диапазоны порогов (при любом максимуме вывода от 1 000
# до 8 % окна и больше) — окно находится однозначно; чужой порог — окно
# неизвестно. Личный файл правил провайдера ZCode (provider_config.json —
# переопределения моделей тарифа) читается отдельно, как вторая база
# (SIDECAR_DB): путь — переменная среды ZCODE_PERSONAL_PROVIDER_CONFIG_FILE
# или ~/.zcode/v2/provider_config.json; файла нет — источник пропускается.

AUTOCOMPACT_BUFFER = 13_000      # AUTOCOMPACT_BUFFER_TOKENS
RESERVE_MIN = 21_000             # PREFLIGHT_AUTOCOMPACT_OUTPUT_RESERVE_TOKENS
RESERVE_RATIO = (8, 100)         # AUTOCOMPACT_OUTPUT_RESERVE_CONTEXT_WINDOW_RATIO
DEFAULT_MAX_OUTPUT = 32_000      # DEFAULT_AUTOCOMPACT_OUTPUT_RESERVE_TOKENS
MIN_OUTPUT = 1_000               # ниже — модели нереальны: граница диапазона порогов
# Окна моделей, как их называет ZCode и владелец (токенов, десятичные:
# «500К», «1М»)
KNOWN_WINDOWS = (128_000, 200_000, 262_500, 500_000, 1_000_000)
# Контекст последнего хода больше окна на 10 % и больше — окно чужое:
# посреди хода контекст успевает перешагнуть порог, но не окно
OVERSHOOT_PCT = 110
PROVIDER_CONFIG_ENV = "ZCODE_PERSONAL_PROVIDER_CONFIG_FILE"
# Сколько уплотнений пары «провайдер, модель» нужно, чтобы по ним узнавать
# окно для других чатов этой пары
LEARN_MIN = 2


def compaction_threshold(window: int, max_output: int | None = None) -> int:
    """Порог автосжатия ZCode (токенов) — как в ядре: окно − резерв на
    вывод − буфер; резерв — минимум из максимума вывода модели (не задан —
    32 000) и max(21 000, 8 % окна). Примеры: 500 000 и вывод 128 000 →
    447 000; 1 000 000 и 128 000 → 907 000; 200 000 и 30 000 → 166 000."""
    window = int(window)
    window_reserve = max(RESERVE_MIN, window * RESERVE_RATIO[0] // RESERVE_RATIO[1])
    reserve = min(DEFAULT_MAX_OUTPUT if max_output is None else int(max_output),
                  window_reserve)
    return max(0, window - min(reserve, window) - AUTOCOMPACT_BUFFER)


def window_from_threshold(threshold: object,
                          max_output: int | None = None) -> int | None:
    """Обратный ход формулы: порог автосжатия из части уплотнения → окно
    модели, или None (порог чужой — окно не из известных). Максимум вывода
    известен (правило провайдера) — порог сверяется точно; иначе порог
    должен попадать в диапазон окна: от порога при максимуме «8 % окна»
    до порога при минимуме MIN_OUTPUT."""
    if not isinstance(threshold, int) or isinstance(threshold, bool) or threshold <= 0:
        return None
    for window in KNOWN_WINDOWS:
        if max_output is not None:
            if compaction_threshold(window, max_output) == threshold:
                return window
            continue
        low = compaction_threshold(window, RESERVE_MIN * 100)
        high = compaction_threshold(window, MIN_OUTPUT)
        if low <= threshold <= high:
            return window
    return None


def _ints_of(value: object) -> list[int]:
    if isinstance(value, bool):
        return []
    if isinstance(value, int):
        return [value]
    if isinstance(value, dict):
        return [x for v in value.values() for x in _ints_of(v)]
    if isinstance(value, list):
        return [x for v in value for x in _ints_of(v)]
    return []


def provider_config_path() -> Path | None:
    """Личный файл правил провайдера ZCode: переменная среды (её задаёт
    ZCode своим процессам) или стандартный путь в домашней папке; нет —
    None. Секретов в файле нет: только правила моделей."""
    env = os.environ.get(PROVIDER_CONFIG_ENV)
    if env:
        return Path(env)
    default = Path.home() / ".zcode" / "v2" / "provider_config.json"
    return default if default.is_file() else None


_PROVIDER_RULES: dict[str, tuple[int, dict[tuple[str, str], tuple[int, int | None]]]] = {}


def provider_config_windows() -> dict[tuple[str, str], tuple[int, int | None]]:
    """{(provider_id, model_id): (окно, макс. вывод или None)} из личных
    правил провайдера ZCode — свойства contextWindow и maxOutputTokens.max
    правил с providerId и modelId. Файла нет, не читается или другой
    схемы — {} (источник просто пропускается). Читается один раз на файл
    (кэш по пути и времени изменения)."""
    path = provider_config_path()
    if path is None:
        return {}
    try:
        stat = path.stat()
    except OSError:
        return {}
    cached = _PROVIDER_RULES.get(str(path))
    if cached and cached[0] == stat.st_mtime_ns:
        return cached[1]
    rules: dict[tuple[str, str], tuple[int, int | None]] = {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))

        def walk(node: object) -> None:
            if isinstance(node, dict):
                config = node.get("config")
                props = config.get("properties") if isinstance(config, dict) else None
                window = props.get("contextWindow") if isinstance(props, dict) else None
                provider, model = node.get("providerId"), node.get("modelId")
                if (isinstance(window, int) and not isinstance(window, bool) and window > 0
                        and isinstance(provider, str) and isinstance(model, str)):
                    specs = config.get("optionSpecs") if isinstance(config, dict) else None
                    outputs = (_ints_of(specs.get("maxOutputTokens"))
                               if isinstance(specs, dict) else [])
                    rules[(provider, model)] = (window, max(outputs) if outputs else None)
                for value in node.values():
                    walk(value)
            elif isinstance(node, list):
                for value in node:
                    walk(value)

        walk(data)
    except (OSError, ValueError, AttributeError, TypeError, RecursionError):
        return {}
    _PROVIDER_RULES[str(path)] = (stat.st_mtime_ns, rules)
    return rules


# --------------------------------------------- каталог провайдеров ZCode (bug82)
#
# Настоящее окно модели ZCode знает его каталог провайдеров — файл
# zcode-builtin.json (скачивается с сервера ZCode и кэшируется в
# ~/.zcode/v2/runtime/provider/<платформа>/<версия>/endpoint-…/; путь
# приходит процессам ZCode переменной среды ZCODE_BUILTIN_PROVIDER_CONFIG_FILE)
# плюс личные переопределения provider_config.json. Окно модели получается
# цепочкой правил — как в ядре (packages/provider/src/config/model-config.ts,
# ModelConfigRules.resolve): правила идут по слоям — по имени модели
# (регулярное выражение на всё имя, без учёта регистра), по имени и типу API,
# по имени, типу API и адресу тарифа, по шаблону провайдера и модели, точные
# правила тарифа, — поверх них личные точные правила «тариф, модель»;
# каждое совпавшее правило накрывает прежнее (побеждает последнее, где окно
# задано). Совпадение — как в ядре: RegExp ^(?:шаблон)$.
CATALOG_ENV = "ZCODE_BUILTIN_PROVIDER_CONFIG_FILE"
CATALOG_NAME = "zcode-builtin.json"
CATALOG_RULES = (("modelRules", "model"), ("modelApiRules", "model-api"),
                 ("providerSiteRules", "provider-site"),
                 ("templateModelRules", "template-model"),
                 ("builtinProviderModelRules", "provider-model"))
_CATALOG: dict[str, tuple[int, list]] = {}   # {файл: (время изменения, правила)}


def catalog_path() -> Path | None:
    """Файл каталога провайдеров ZCode: переменная среды (её задаёт ZCode
    своим процессам) или самый свежий zcode-builtin.json в домашней папке
    (~/.zcode/v2/runtime/provider/…); нет — None."""
    env = os.environ.get(CATALOG_ENV)
    if env:
        return Path(env) if Path(env).is_file() else None
    try:
        files = [p for p in (Path.home() / ".zcode" / "v2" / "runtime" / "provider")
                 .rglob(CATALOG_NAME) if p.is_file()]
    except OSError:
        files = []
    if not files:
        return None
    return max(files, key=lambda p: p.stat().st_mtime)


def _rule_match(pattern: object, value: str, ignore_case: bool = False) -> bool:
    """Совпадение по шаблону правила — как matchesRule в ядре: регулярное
    выражение на ВСЁ значение; битый шаблон — не совпадает."""
    if not isinstance(pattern, str):
        return False
    try:
        return re.fullmatch("(?:" + pattern + ")", value,
                            re.I if ignore_case else 0) is not None
    except re.error:
        return False


def _catalog_rules() -> list[tuple]:
    """Правила каталога и личного файла одним списком, в порядке слоёв;
    провайдеры (шаблон, тип API, адрес) — последним элементом. Пусто, когда
    каталога нет. Читается один раз на файл (кэш по времени изменения)."""
    path = catalog_path()
    if path is None:
        return []
    try:
        stamps = (path.stat().st_mtime_ns,
                  provider_config_path().stat().st_mtime_ns
                  if provider_config_path() else 0)
    except OSError:
        return []
    cached = _CATALOG.get(str(path))
    if cached and cached[0] == stamps:
        return cached[1]
    try:
        builtin = json.loads(path.read_text(encoding="utf-8-sig"))["config"]
    except (OSError, ValueError, KeyError, TypeError):
        return []
    own_path = provider_config_path()
    try:
        own = (json.loads(own_path.read_text(encoding="utf-8-sig")).get("config") or {})
        if not isinstance(own, dict):
            own = {}
    except (OSError, ValueError, AttributeError):
        own = {}
    rules: list[tuple] = []
    model_rules = builtin.get("modelConfigRules") or {}
    for layer, kind in CATALOG_RULES:
        for rule in (model_rules.get(layer) or []) if isinstance(model_rules, dict) else []:
            if isinstance(rule, dict):
                rules.append((kind, rule))
    own_rules = own.get("modelConfigRules") or {}
    for layer, kind in (("providerModelRules", "provider-model"),
                        ("manualProviderModelRules", "manual-provider-model")):
        for rule in (own_rules.get(layer) or []) if isinstance(own_rules, dict) else []:
            if isinstance(rule, dict):
                rules.append((kind, rule))
    providers: dict[str, dict] = {}
    for source in (builtin.get("providerConfigRules") or {}, own.get("providerConfigRules") or {}):
        for rule in (source.get("providerRules") or []) if isinstance(source, dict) else []:
            if not isinstance(rule, dict) or not isinstance(rule.get("providerId"), str):
                continue
            api = rule.get("config").get("api") if isinstance(rule.get("config"), dict) else None
            api = api if isinstance(api, dict) else {}
            info = providers.setdefault(rule["providerId"], {})
            for name, value in (("templateId", rule.get("templateId")),
                                ("apiType", api.get("type")), ("baseUrl", api.get("baseUrl"))):
                if value is not None:
                    info[name] = value
    rules.append(("providers", providers))
    _CATALOG[str(path)] = (stamps, rules)
    return rules


def _catalog_url(value: str) -> str | None:
    """Адрес тарифа к виду для сверки с шаблоном адреса (как
    normalizeBaseURLForRuleMatch в ядре: адрес разбором URL, хост в нижнем
    регистре, без косой черты в конце пути; query и fragment сохраняются)."""
    try:
        parts = urlsplit(value)
        if not parts.scheme or not parts.netloc:
            return None
    except ValueError:
        return None
    path = parts.path.rstrip("/")
    return (f"{parts.scheme}://{parts.netloc.lower()}{path}"
            + (f"?{parts.query}" if parts.query else "")
            + (f"#{parts.fragment}" if parts.fragment else ""))


def catalog_window(provider: str, model: str) -> tuple[int, int | None] | None:
    """Окно и максимум вывода модели по каталогу ZCode — цепочкой правил
    (см. выше): (окно, максимум вывода или None); окна каталог не называет —
    None."""
    rules = _catalog_rules()
    if not rules:
        return None
    info = rules[-1][1].get(provider) or {}
    api_type = info.get("apiType") if isinstance(info.get("apiType"), str) else None
    base_url = (_catalog_url(info["baseUrl"])
                if isinstance(info.get("baseUrl"), str) else None)
    window: int | None = None
    max_output: int | None = None
    for kind, rule in rules[:-1]:
        config = rule.get("config") if isinstance(rule.get("config"), dict) else {}
        if kind in ("provider-model", "manual-provider-model"):
            if rule.get("providerId") != provider or rule.get("modelId") != model:
                continue
            if kind == "manual-provider-model":
                window = max_output = None     # ручное правило начинает заново
        elif kind == "template-model":
            if rule.get("templateId") != info.get("templateId") or rule.get("modelId") != model:
                continue
        else:
            if not _rule_match(rule.get("modelMatch"), model, True):
                continue
            if kind in ("model-api", "provider-site") and rule.get("apiTypeMatch") is not None:
                if api_type is None or not _rule_match(rule["apiTypeMatch"], api_type):
                    continue
            if kind == "provider-site":
                if base_url is None or not _rule_match(rule.get("baseUrlMatch"), base_url):
                    continue
        props = config.get("properties") if isinstance(config.get("properties"), dict) else {}
        value = props.get("contextWindow")
        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            window = value
        outputs = _ints_of((config.get("optionSpecs") or {}).get("maxOutputTokens")
                           if isinstance(config.get("optionSpecs"), dict) else None)
        if outputs:
            max_output = max(outputs)
    return (window, max_output) if window else None


_LIMITS: dict[tuple[str, str], tuple[tuple, tuple | None]] = {}


def _limits_stamp() -> tuple:
    """Метка свежести кэша model_limits — время изменения каталога и личного
    файла правил (файла нет — None)."""
    stamp: list = []
    for path in (catalog_path(), provider_config_path()):
        try:
            stamp.append(path.stat().st_mtime_ns if path is not None else None)
        except OSError:
            stamp.append(None)
    return tuple(stamp)


def _key_text(value: object) -> str:
    """Часть ключа пары «тариф, модель»: без крайних пробелов; не строка (в
    учебных базах бывает число) — как str; пусто — «»."""
    return "" if value is None else str(value).strip()


def model_limits(provider: str | None,
                 model: str | None) -> tuple[int | None, int | None] | None:
    """Пределы модели по паре «тариф, модель» строки model_usage (доправка
    2.38rc: рядом с именем модели ответа — окно контекста и максимум
    вывода, «при каждой смене модели внутри одного чата»): (окно,
    максимум вывода), неизвестное — None на своём месте; окна не нашлось —
    None (подпись без скобок).

    Источники по порядку — те же, что у окна чата (context_window), но без
    уплотнений (у отдельного хода своего порога нет):
    1) каталог провайдеров ZCode вместе с личными переопределениями
       (catalog_window) — окно и максимум вывода, как их задаёт ZCode
       настройками «Контекстное окно» и «Макс. токенов вывода»;
    2) личное правило провайдера отдельно (provider_config_windows) —
       когда каталога на машине нет;
    3) карта MODEL_WINDOWS — только окно, запас.
    Кэш по паре до изменения каталога или личного файла (считается на
    каждый ответ — на большой базе это заметно)."""
    key = (_key_text(provider), _key_text(model))
    if not key[1]:
        return None
    stamp = _limits_stamp()
    done = _LIMITS.get(key)
    if done and done[0] == stamp:
        return done[1]
    catalog = catalog_window(*key)
    window = catalog[0] if catalog else None
    max_output = catalog[1] if catalog else None
    if not window:
        rule = provider_config_windows().get(key)
        if rule:
            window, max_output = rule
    if not window:
        window = MODEL_WINDOWS.get(key[1].lower())
    result = (window, max_output) if window else None
    _LIMITS[key] = (stamp, result)
    return result




_EVIDENCE: dict[str, dict] = {}   # {база: {"own": {чат: [...]}, "learned": {...}}}


def _db_key(con: sqlite3.Connection) -> str:
    try:
        row = con.execute("pragma database_list").fetchone()
        return str(row[2] or "") if row else ""
    except sqlite3.Error:
        return ""


def _model_at(con: sqlite3.Connection, session_id: str, stamp: int) -> tuple[str, str]:
    """(провайдер, модель), под которыми сработало уплотнение: первый
    основной ход ПОСЛЕ него — уплотнение идёт перед следующим запросом
    модели (при смене модели посреди чата — уже под новой); такого нет —
    последний до него; таблицы/колонок нет — пустая пара."""
    for desc, sign in ((False, ">="), (True, "<=")):
        try:
            row = con.execute(
                "select provider_id, model_id from model_usage "
                f"where session_id = ? and query_source = 'main_turn' "
                f"and started_at {sign} ? "
                f"order by started_at {'desc' if desc else 'asc'} limit 1",
                (session_id, stamp)).fetchone()
        except sqlite3.OperationalError:
            return ("", "")
        if row:
            return (_key_text(row[0]), _key_text(row[1]))
    return ("", "")


def _evidence(con: sqlite3.Connection) -> dict:
    """Уплотнения базы с порогом: own — по чатам, список по времени
    [(время, порог, провайдер, модель)]; learned — по парам (провайдер,
    модель) самый поздний (время, порог). Базы без таких частей — пустые
    словари. Один скан таблицы part на базу за работу процесса (на большой
    базе — около 2 секунд), дальше — из кэша."""
    key = _db_key(con) or f"id:{id(con)}"
    done = _EVIDENCE.get(key)
    if done is not None:
        return done
    own: dict[str, list] = {}
    learned: dict[tuple[str, str], tuple[int, int, int]] = {}
    try:
        rows = con.execute(
            "select session_id, time_created, "
            "json_extract(data, '$.compactBoundary.autoCompactThreshold') "
            "from part where json_extract(data, '$.type') = 'compaction' "
            "and json_extract(data, '$.compactBoundary.autoCompactThreshold') "
            "is not null order by time_created").fetchall()
    except sqlite3.OperationalError:
        rows = []
    for sid, stamp, threshold in rows:
        if not isinstance(sid, str) or not isinstance(threshold, int) \
                or isinstance(threshold, bool):
            continue
        when = stamp if isinstance(stamp, int) and not isinstance(stamp, bool) else 0
        pair = _model_at(con, sid, when)
        own.setdefault(sid, []).append((when, threshold, pair[0], pair[1]))
        if pair != ("", ""):
            learned[pair] = (when, threshold, learned.get(pair, (0, 0, 0))[2] + 1)
    _EVIDENCE[key] = {"own": own, "learned": learned}
    return _EVIDENCE[key]


_OWN: dict[str, dict] = {}   # {база: {("own", чат): [(порог, провайдер, модель)]}}


def _own_thresholds(con: sqlite3.Connection, session_id: str) -> list[tuple]:
    """Уплотнения ОДНОГО чата с порогом — [(порог, провайдер, модель)] от
    поздних к ранним. Запрос по чату, без скана всей базы (полный скан —
    только для чужих уплотнений, _evidence); таблицы или колонки нет —
    пусто."""
    cache = _OWN.setdefault(_db_key(con) or f"id:{id(con)}", {})
    done = cache.get(session_id)
    if done is not None:
        return done
    try:
        rows = con.execute(
            "select time_created, json_extract(data, "
            "'$.compactBoundary.autoCompactThreshold') from part "
            "where session_id = ? and json_extract(data, '$.type') = 'compaction' "
            "and json_extract(data, '$.compactBoundary.autoCompactThreshold') "
            "is not null order by time_created", (session_id,)).fetchall()
    except sqlite3.OperationalError:
        rows = []
    out: list[tuple] = []
    for when, threshold in rows:
        if not isinstance(threshold, int) or isinstance(threshold, bool):
            continue
        pair = _model_at(con, session_id, when if isinstance(when, int) else 0)
        out.append((threshold, pair[0], pair[1]))
    out.reverse()
    cache[session_id] = out
    return out


def context_window(con: sqlite3.Connection, session_id: str,
                   provider: str | None, model: str | None,
                   context: int | None) -> int | None:
    """Настоящее окно модели этого чата (2.38rc, bug82) — токенов, или
    None (окна не нашлось: доля не печатается).

    Алгоритм (источники по порядку; каждый принимается, только если
    контекст последнего хода в него укладывается — больше окна на 10 %
    значит окно чужое):
    1) уплотнения САМОГО чата под тем же провайдером и моделью, что у
       последнего основного хода, — от поздних к ранним
       (window_from_threshold): окно, по которому этот чат реально сжимался;
    2) каталог провайдеров ZCode вместе с личными переопределениями
       (catalog_window) — окно, которое ZCode даёт этой модели на этом
       тарифе сейчас; у всякого чата, ещё не сжимавшегося, окно находится
       здесь — в базе его нет;
    3) личное правило провайдера отдельно (provider_config_windows) —
       когда каталога на машине нет;
    4) самое позднее уплотнение любой сессии той же пары «провайдер,
       модель» в этой базе, но уплотнений не меньше LEARN_MIN (одно может
       быть случайностью) — тоже для машины без каталога;
    5) карта MODEL_WINDOWS по имени модели — запас, как прежде.
    context None (основных ходов нет) — строка контекста всё равно не
    печатается; окно тогда считается без проверки."""
    key = (_key_text(provider), _key_text(model))

    def fits(window: int | None) -> bool:
        return bool(window) and (context is None
                                 or context * 100 <= window * OVERSHOOT_PCT)

    catalog = catalog_window(*key)
    rule = provider_config_windows().get(key)
    max_output = (catalog[1] if catalog and catalog[1]
                  else rule[1] if rule else None)
    for threshold, prov, mdl in _own_thresholds(con, session_id):
        if (prov, mdl) == key:
            window = window_from_threshold(threshold, max_output)
            if fits(window):
                return window
            break
    for candidate in (catalog[0] if catalog else None, rule[0] if rule else None):
        if fits(candidate):
            return candidate
    learned = _evidence(con)["learned"].get(key)
    if learned and learned[2] >= LEARN_MIN:
        window = window_from_threshold(learned[1], max_output)
        if fits(window):
            return window
    window = MODEL_WINDOWS.get(key[1].lower())
    return window if fits(window) else None


def token_header_lines(st: dict | None, *, lang: str) -> list[str]:
    """р62 (я2): строки токенов шапки — формат владельца (порт из AC).
    У ZCode в базе есть контекст (вход + выход последнего основного
    хода, bug17 — как графа «Ток») и расход всего (Σ provider_total_tokens);
    порога автосжатия в строках нет — эта часть опускается.
    р81 (п.3): «Контекст чата: 28 019 токенов (2.8%/1М)» — слово «токенов»
    всегда; доля — от окна модели. 2.38rc (bug82): окно чат приносит сам
    (st["window"] — настоящее, из token_stats_zc; None — окна нет, доля
    не печатается); словарь без ключа «window» (прочие вызовы) — окно по
    карте MODEL_WINDOWS, как прежде. Алгоритм — в
    langfmt.zc_token_header_lines (2.28b)."""
    if not st:
        window = None
    elif "window" in st:
        window = st.get("window")
    else:
        window = MODEL_WINDOWS.get((st.get("model") or "").strip().lower())
    return langfmt.zc_token_header_lines(st, lang, window)


def fmt_size(n: int, *, lang: str) -> str:
    """р49: размер вложения для человека — «61 КБ», «76917 Б» (ru);
    нет/битое — пусто (в экспорте строка без размера). Язык — параметр
    lang (п.1.4, 2.17b)."""
    if not isinstance(n, int) or n < 0:
        return ""
    if n >= 1024:
        return f"{round(n / 1024)} {t('unit_kb', lang=lang)}"
    return f"{n} {t('unit_b', lang=lang)}"


def project_subdir(session: sqlite3.Row) -> str:
    """Я6: подпапка проекта — последний компонент session.directory.

    Раунд 25/26: Tasks ZCode (directory внутри .../.zcode/workspace,
    машинно-независимая проверка маркера в самой строке пути — на чужой
    машине с чужим профилем маркер тот же) — БЕЗ проекта: пустая строка
    → экспорт в корень папки вывода и пустая графа «Проект»."""
    directory = (session["directory"] or "").strip()
    if not directory or _is_task_directory(directory):
        return ""
    return filekit.safe_filename(Path(directory).name)


def _is_task_directory(directory: str) -> bool:
    marker = chr(92) + ".zcode" + chr(92) + "workspace" + chr(92)
    norm = directory.replace("/", chr(92)).lower()
    return (marker in norm) or norm.endswith(marker.rstrip(chr(92)))


# ------------------------------------------------- имена проектов ZCode

SIDECAR_DB = Path.home() / ".zcode" / "v2" / "tasks-index.sqlite"


def load_project_index(sidecar_path: str | None = None,
                       warnings: list | None = None) -> dict:
    """Данные о проектах из 2-й базы (tasks-index настольного приложения;
    путь — «SQL база 2», раунд 31; нет файла → {"missing": True}).
    Возвращает {"missing", "session_project": {task_id: имя} (р39: прямая
    связь tasks.task_id = id сессии → проект, ровно как назначено в UI),
    "root_order": [(normcase-корень, имя)] в приоритете is_primary →
    position → длина (р39), "auto_sessions" (р37)}.
    Пропускаются: projects.deleted=1 — переименованные старые имена
    (подтверждено владельцем), tasks.deleted/archived=1 — имя удалённой/
    архивной задачи не выдаётся (раунд 39, решение владельца).
    S1 (2.22b): «тихие места» индекса — не молчать. warnings (список
    кортежей, если передан) получает («index»,) — индекс не читается
    целиком (нет файла, чужой файл, ошибка sqlite); («table», имя) —
    нет привычной таблицы tasks/project_roots/планировщиков;
    («column», таблица, имя) — нет position/is_primary у project_roots.
    Пропуск данных — как прежде, поведение не меняется."""
    path = Path(sidecar_path) if sidecar_path else SIDECAR_DB
    if not path.is_file():
        if warnings is not None:
            warnings.append(("index",))
        return {"missing": True}
    con = None
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=3)
        con.row_factory = sqlite3.Row
        if warnings is not None:
            # S1: привычные таблицы и колонки индекса — одним обходом схемы
            have = {r[0].lower() for r in con.execute(
                "select name from sqlite_master where type = 'table'")}
            for table in ("tasks", "project_roots", "automations",
                          "automation_runs", "off_peak_tasks"):
                if table not in have:
                    warnings.append(("table", table))
            if "project_roots" in have:
                cols = {r[1].lower() for r in con.execute(
                    "pragma table_info(project_roots)")}
                for column in ("position", "is_primary"):
                    if column not in cols:
                        warnings.append(("column", "project_roots", column))
        names, session_project, roots = {}, {}, []
        for r in con.execute(
            "select project_id, name from projects where coalesce(deleted, 0) = 0"
        ):
            name = (r["name"] or "").strip()
            if name and r["project_id"]:
                names[r["project_id"]] = name
        # р39: прямая связь сессия→проект; PK у tasks составной
        # (workspace_key, task_id) — при дубле task_id побеждает запись
        # со свежим updated_at (order by desc + первое заполнение)
        try:
            for r in con.execute(
                "select task_id, project_id from tasks "
                "where coalesce(deleted, 0) = 0 and coalesce(archived, 0) = 0 "
                "and task_id is not null and project_id is not null "
                "order by coalesce(updated_at, 0) desc"
            ):
                tid = (r["task_id"] or "").strip()
                pid = (r["project_id"] or "").strip()
                if tid and pid in names and tid not in session_project:
                    session_project[tid] = names[pid]
        except sqlite3.Error:
            pass  # старый индекс без таблицы tasks — только корни
        try:
            raw_roots = list(con.execute(
                "select project_id, root_path, position, is_primary "
                "from project_roots"
            ))
        except sqlite3.Error:
            # колонок position/is_primary нет (старый индекс) — нули
            raw_roots = [
                {"project_id": r["project_id"], "root_path": r["root_path"],
                 "position": 0, "is_primary": 0}
                for r in con.execute(
                    "select project_id, root_path from project_roots")
            ]
        for r in raw_roots:
            project_id = (r["project_id"] or "").strip()
            root_path = (r["root_path"] or "").strip()
            if project_id in names and root_path:
                try:
                    key = os.path.normcase(os.path.realpath(root_path))
                except OSError:
                    key = os.path.normcase(root_path)
                roots.append((key, names[project_id],
                              int(r["is_primary"] or 0),
                              int(r["position"] or 0)))
        # р39 (решение владельца): главный корень бьёт позицию, позиция —
        # длину; прежняя эвристика «самый длинный» — последний критерий
        roots.sort(key=lambda x: (-x[2], x[3], -len(x[0])))
        # раунд 37/bug16 (2.19b): сессии планировщиков (automations/
        # automation_runs/off_peak) — метка «auto»; метка не прячет чат
        # (idle-задача создаётся в обычном чате владельца); в старом
        # индексе таблиц нет — метки просто нет
        auto_sessions: set[str] = set()
        for table in ("automations", "automation_runs", "off_peak_tasks"):
            try:
                for r in con.execute(
                    f"select session_id from {table} where session_id is not null"
                ):
                    sid = (r["session_id"] or "").strip()
                    if sid:
                        auto_sessions.add(sid)
            except sqlite3.Error:
                pass
        # раунд 41: архив UI ZCode живёт здесь — tasks.archived=1
        # (session.time_archived не пишется); такие чаты скрыты (arch)
        archived_ids: set[str] = set()
        # р48: deletion через UI тоже виден здесь раньше/вместо чатовой
        # колонки session.time_deleted (на базе владельца у удалённого
        # чата tasks.deleted=1 И tasks.archived=1, а time_deleted мог ещё
        # не доехать) — такие чаты получают метку «del» ПРЕЖНЕ архива
        deleted_ids: set[str] = set()
        try:
            for r in con.execute(
                "select task_id, coalesce(deleted, 0), coalesce(archived, 0) "
                "from tasks where task_id is not null"
            ):
                tid = (r["task_id"] or "").strip()
                if not tid:
                    continue
                if r[1]:
                    deleted_ids.add(tid)
                elif r[2]:
                    archived_ids.add(tid)
        except sqlite3.Error:
            pass  # старый индекс без tasks — архива/удаления не видно
        return {"missing": False,
                "session_project": session_project,
                "root_order": [(key, name) for key, name, _p, _i in roots],
                "auto_sessions": auto_sessions,
                "archived_ids": archived_ids,
                "deleted_ids": deleted_ids}
    except (sqlite3.Error, OSError):
        if warnings is not None:  # S1: не читается целиком — не молчать
            warnings.append(("index",))
        return {"missing": True}
    finally:
        if con is not None:  # bug40: закрыть на всех путях, не только удачных
            try:
                con.close()
            except sqlite3.Error:
                pass


def project_for(session: sqlite3.Row, info: dict) -> str:
    """Имя проекта чата (раунды 29/39) — для графы «Проект» и папок
    экспорта:
    1) прямая связь из 2-й базы: tasks.task_id (= id сессии) → проект
       (раунд 39: ровно то, что назначено в UI ZCode; чинит чаты в
       worktree и папках запуска, где корень проекта не виден);
    2) корневые директории проектов в порядке is_primary → position →
       длина (раунд 39; прежде — просто самый длинный корень);
    Tasks (directory внутри .../.zcode/workspace) — без проекта;
    индекс отсутствует (старый ZCode / машина без индекса) — лист
    директории, как прежде."""
    directory = (session["directory"] or "").strip()
    if not info.get("missing"):
        direct = info.get("session_project", {}).get(session["id"])
        if direct:
            return direct
        if directory:
            try:
                norm = os.path.normcase(os.path.realpath(directory))
            except OSError:
                norm = os.path.normcase(directory)
            for root, project_name in info.get("root_order") or []:
                if norm == root or norm.startswith(root + os.sep):
                    return project_name  # р39: первый в приоритете корней
            return ""  # индекс есть, сопоставления нет — имени не выдаём
    if _is_task_directory(directory):
        return ""
    return filekit.safe_filename(Path(directory).name) if directory else ""


# ------------------------------------------------------- форки (раунд 40)

def fork_line(note: dict, lang: str) -> str:
    """Строка форка из сведений заметки — на языке-номере lang (2.29b,
    bug29: три части — ключи языкового файла exp_zc_fork_of,
    exp_zc_fork_diverge_msg, exp_zc_fork_diverge; на встроенном русском
    — дословно прежняя строка). note: parent (имя родителя с его
    суффиксом), snippet, when."""
    line = t("fork_of", lang=lang, chat=note["parent"])
    if note["snippet"]:
        line += t("fork_diverge_msg", lang=lang, snippet=note["snippet"],
                  when=note["when"])
    elif note["when"]:
        line += t("fork_diverge", lang=lang, when=note["when"])
    return line


def fork_map(con: sqlite3.Connection, sessions: list, *, lang: str) -> dict:
    """Раунд 40 (бета C, решение владельца): номера и точки расхождения
    форков. Номер среди «братьев» (форков одного parent_id) — по позиции
    boundary-сообщения в родителе (targetMessageId берётся из
    синтетического уведомления форка, расследовано в исходниках ZCode,
    см. zcode_github.md); границы нет — по времени создания форка
    («первый — ближе всего к началу чата»). Цепочка вложенности —
    подъёмом по parent_id (« frk1 frk1»). Возвращает {id: info} ТОЛЬКО
    для task_type='fork'; info: tag (« frk1»), num, parent_id,
    line («Форк от «…»: точка расхождения — сообщение «…» (дата)»).
    Язык строки — параметр lang (2.29b, bug29: строка собирается из
    надписей номера — fork_line); в заметке лежат и сведения строки
    (parent), чтобы пак пересобрал её на своём языке (у _pack_source
    языка нет — export_single_file перекладывает line по options.lang)."""
    by_id = {s["id"]: s for s in sessions}
    forks = [s for s in sessions if (s["task_type"] or "").strip() == "fork"]
    if not forks:
        return {}
    info: dict[str, dict] = {}
    for s in forks:
        rec: dict = {"parent_id": (s["parent_id"] or "").strip(),
                     "target": "", "seq": None, "when": None, "snippet": None}
        note = con.execute(
            "select id, data from message where session_id = ? "
            "and json_extract(data, '$.source') = 'fork' "
            "order by sequence limit 1", (s["id"],)
        ).fetchone()
        if note:
            d = parse_payload(note[1])
            md = d.get("metadata")
            fc = md.get("forkContext") if isinstance(md, dict) else None
            parent_note, target = "", ""
            if isinstance(fc, dict):
                parent_note = str(fc.get("parentSessionId") or "").strip()
                target = str(fc.get("targetMessageId") or "").strip()
            if not target:
                # fallback: строки уведомления в тексте частей
                blob = "\n".join(
                    (parse_payload(praw).get("text") or "")
                    for (praw,) in con.execute(
                        "select data from part where message_id = ? "
                        "order by sequence", (note[0],)))
                m_parent = re.search(r"parentSessionId:\s*(\S+)", blob)
                m_target = re.search(r"targetMessageId:\s*(\S+)", blob)
                if m_parent:
                    parent_note = m_parent.group(1)
                if m_target:
                    target = m_target.group(1)
            if parent_note and not rec["parent_id"]:
                rec["parent_id"] = parent_note
            rec["target"] = target
        info[s["id"]] = rec
    for rec in info.values():
        if not rec["target"]:
            continue
        boundary = con.execute(
            "select session_id, sequence, time_created from message "
            "where id = ?", (rec["target"],)
        ).fetchone()
        if boundary is None or (rec["parent_id"]
                                and boundary[0] != rec["parent_id"]):
            continue  # граница не в родителе (удалена/уплотнена) — fallback
        rec["seq"] = boundary[1] or 0
        rec["when"] = local_time(boundary[2])
        for (praw,) in con.execute(
            "select data from part where message_id = ? order by sequence",
            (rec["target"],)
        ):
            part = parse_payload(praw)
            if part.get("type") == "text" and (part.get("text") or "").strip():
                rec["snippet"] = " ".join(part["text"].split())[:60]
                break
    brothers: dict[str, list[str]] = {}
    for fid, rec in info.items():
        brothers.setdefault(rec["parent_id"], []).append(fid)

    def brother_key(fid: str) -> tuple:
        rec = info[fid]
        created = by_id[fid]["time_created"] or 0
        if rec["seq"] is not None:
            return (0, rec["seq"], created)
        return (1, 0, created)

    for fids in brothers.values():
        for num, fid in enumerate(sorted(fids, key=brother_key), 1):
            info[fid]["num"] = num
    for fid in info:
        nums, cur, seen = [], fid, set()
        while cur in info and cur not in seen:
            seen.add(cur)
            nums.append(info[cur]["num"])
            cur = info[cur]["parent_id"]
        info[fid]["tag"] = "".join(f" frk{n}" for n in reversed(nums))
    for fid, rec in info.items():
        parent_id = rec["parent_id"]
        parent_row = by_id.get(parent_id)
        parent_tag = info.get(parent_id, {}).get("tag", "") if parent_id else ""
        if parent_row is not None:
            parent_disp = (parent_row["title"] or "") + parent_tag
        else:
            parent_disp = parent_id or "?"
        rec["parent"] = parent_disp
        rec["line"] = fork_line(rec, lang)
    return info


def with_fork_tag(session: sqlite3.Row, fmap: dict) -> dict:
    """Раунд 40 (решение владельца: суффикс форка ВЕЗДЕ): копия строки
    сессии с « frkN…» в названии — попадает в имя файла, заголовок внутри
    файла и графу «Чат»; в info кладётся fork_note_info для рендеров."""
    row = dict(session)
    note = fmap.get(row["id"])
    if note:
        row["title"] = (row["title"] or "") + note["tag"]
        row["fork_note_info"] = note
    return row


def build_filename(session: sqlite3.Row, fmt: str, used: set[str] | None = None) -> str:
    """Имя файла чата ZCode: «ZC-2026-09-03 название чата.md» (р36:
    между датой и названием — пробел вместо тире, как у AC-,
    решение владельца). Алгоритм — в filekit.build_filename; префикс,
    поле даты и разбор даты (миллисекунды эпохи) — этого движка."""
    return filekit.build_filename(session, fmt, used, prefix="ZC-",
                                  date_key="time_created",
                                  date_of=filekit.file_date_ms)

# ------------------------------------------------------------- данные


def load_sessions(con: sqlite3.Connection) -> list[sqlite3.Row]:
    """Все пользовательские сессии, КРОМЕ внутренних subagent_child
    (раунды 26/37: их не показываем никогда). Удалённые (time_deleted /
    session_purge) и архивные (time_archived) ВКЛЮЧАЮТСЯ — их видимость
    управляет чекбокс «Показывать скрытые чаты» GUI (раунд 37). Для
    старых баз без новых колонок — упрощённый запрос (метки только по
    task_type). S1 (2.23b): колонка revert (метки отката, WT5) — в
    выборке; базы без неё, но с метками del/arch — средний запрос
    (revert null); древние без time_deleted — минимальный. Пометка
    считается в build_turns отдельным защищённым запросом."""
    sql = """
        select s.id, s.title, s.directory, s.time_created, s.time_updated,
               s.task_type, s.time_deleted, s.time_archived, s.parent_id,
               exists(select 1 from session_purge p
                      where p.session_id = s.id) as purge_flag,
               s.revert
        from session s
        where coalesce(s.task_type, '') <> 'subagent_child'
        order by s.time_updated desc
    """
    sql_no_revert = """
        select s.id, s.title, s.directory, s.time_created, s.time_updated,
               s.task_type, s.time_deleted, s.time_archived, s.parent_id,
               exists(select 1 from session_purge p
                      where p.session_id = s.id) as purge_flag,
               null as revert
        from session s
        where coalesce(s.task_type, '') <> 'subagent_child'
        order by s.time_updated desc
    """
    try:
        return list(con.execute(sql))
    except sqlite3.OperationalError:
        try:  # база с del/arch, но без колонки revert (S1, 2.23b)
            return list(con.execute(sql_no_revert))
        except sqlite3.OperationalError:
            return list(
                con.execute(
                    """
                    select id, title, directory, time_created, time_updated,
                           task_type, null as time_deleted,
                           null as time_archived, parent_id, 0 as purge_flag,
                           null as revert
                    from session
                    where coalesce(task_type, '') <> 'subagent_child'
                    order by time_updated desc
                    """
                )
            )


# S1 (2.23b), «мёртвые» ходы (WT5): откат считается только по колонке
# session.revert (JSON-метки редактирования сообщения и перезапуска
# ответа). Алгоритм живой ветки — канонический selectActiveConversationBranch
# самого ZCode (packages/contracts/src/rewind/index.ts; правила и разбор —
# owner_docs/DEAD_TURNS_REPORT.md, паспорт DATA_CONTRACT.md, раздел 3).
# Граф ссылок parentID НЕ используется (у настоящих запросов пользователя
# его нет — отчёт WT3). Пробник по снимку db-2.00 (29.11.2026): 8 чатов,
# 39 отменённых сообщений (25 настоящих); отменённых ответов ЖИВОГО хода
# нет — единица пометки «ход» достаточна.
REVERT_KIND = "conversation_rewind"


def cancelled_message_ids(con: sqlite3.Connection, session_id: str,
                          warnings: list | None = None) -> set[str]:
    """Множество id ОТМЕНЁННЫХ сообщений чата по колонке session.revert
    (S1 2.23b, WT5); ход отменён, если отменён запрос этого хода
    (build_turns помечает ZcTurn.reverted).

    Колонки нет (старые базы), JSON пуст или не читается, kind не
    «conversation_rewind» (предупреждение («kind», значение) — как
    «тихие места» 2.22b), targetMessageID нет или его нет в журнале —
    пустое множество: все ходы живые, экспорт байт-в-байт прежний.

    Алгоритм живой ветки (selectActiveConversationBranch) — по журналу
    сообщений в порядке sequence:
    а) нет targetMessageID — обреза не было, живы все сообщения;
    б) есть keptMessageIDs (в т.ч. ПУСТЫЙ список) — живое = эти сообщения
       (те, что есть в журнале, в порядке списка); нет списка — живое =
       всё ДО targetMessageID;
    в) есть branchCutAfterMessageID — к живому добавляется всё ПОСЛЕ него
       (границы нет в журнале — живое = только б));
    г) границы нет: список б) был — живое = б) плюс, когда есть
       createdMessageID в журнале, всё от него до конца; списка не было и
       target не найден — живы все (вернулось в а)); иначе живое = б)
       плюс всё от createdMessageID (если оно в журнале) до конца.
    Отменённые = журнал минус живое. Прочие поля меток (branchGeneration,
    messageID, scope) не читаются."""
    try:
        row = con.execute("select revert from session where id = ?",
                          (session_id,)).fetchone()
    except sqlite3.OperationalError:
        return set()  # старая база без колонки — все ходы живые
    raw = row[0] if row else None
    if not raw or not str(raw).strip():
        return set()
    try:
        marks = json.loads(raw)
    except (json.JSONDecodeError, TypeError, ValueError):
        return set()
    if not isinstance(marks, dict):
        return set()
    kind = str(marks.get("kind") or "").strip()
    if kind != REVERT_KIND:
        if warnings is not None:  # «тихое место»: не молчать
            warnings.append(("kind", kind))
        return set()
    target = str(marks.get("targetMessageID") or "").strip()
    if not target:
        return set()
    journal = [r[0] for r in con.execute(
        "select id from message where session_id = ? order by sequence",
        (session_id,))]
    ids = set(journal)
    if target not in ids:
        return set()
    kept = marks.get("keptMessageIDs")
    kept = kept if isinstance(kept, list) else None
    cut = str(marks.get("branchCutAfterMessageID") or "").strip()
    created = str(marks.get("createdMessageID") or "").strip()
    ti = journal.index(target)
    alive = ([i for i in kept if i in ids] if kept is not None
             else journal[:ti])  # б)
    if cut:  # в): граница есть — б) плюс всё после неё (нет её — только б))
        if cut in ids:
            alive = alive + journal[journal.index(cut) + 1:]
    elif kept is not None:  # г): список был — б) плюс от created до конца
        if created and created in ids:
            alive = alive + journal[journal.index(created):]
    else:  # г): списка не было — б) плюс от created до конца
        alive = journal[:ti]
        if created and created in ids:
            alive = journal[:ti] + journal[journal.index(created):]
    return ids - set(alive)


def session_version(con: sqlite3.Connection,
                    session_id: str, warnings: list | None = None
                    ) -> str | None:
    """р51: версия харнесса ZCode (session.version, «0.17.1») отдельным
    защищённым запросом — старые копии без колонки/таблиц дают None,
    не ломая основной выборке (fallback по session_purge ни при чём).
    S1 (2.22b): колонки нет — предупреждение («column», «session»,
    «version»), значение как прежде None."""
    try:
        row = con.execute("select version from session where id = ?",
                          (session_id,)).fetchone()
        return (row[0] or "").strip() if row and row[0] else None
    except sqlite3.OperationalError:
        if warnings is not None:
            warnings.append(("column", "session", "version"))
        return None


# Метки графы «Тип» (раунд 37, решение владельца: сокращения из
# документации, не переводятся; fork/workflow_parent — ОБЫЧНЫЕ чаты,
# не скрываются — прежний is_subagent прятал их ошибочно).
_TYPE_LABELS = {
    "workflow_child": "wfchld",
    "selection_side_chat": "selchat",
    "workflow_parent": "wfprnt",
    "fork": "fork",
}


# р49 (замена префиксной эвристики р48): автор каждой порции текста
# определяется ТОЧНО — флагом synthetic в самих данных message:
#   synthetic=true  → вставка харнесса ZCode (среда, систем-промпт,
#                     листинги инструментов, todo-напоминания) — «Система»;
#   synthetic=false/нет у role=user → человек — «Вы» (в т.ч. 6
#                     model-only реплик владельца в базе);
#   role=assistant  → агент — «ZCode» (уже подписано).
# Префиксы текста больше не нужны: [4]/[5] владельца имели флаг, но не
# мой список фраз; человеческий текст может НАЧИНАТЬСЯ с любой фразы.


def session_state(session: sqlite3.Row,
                  auto_ids: frozenset | set = frozenset(),
                  archived_ids: frozenset | set = frozenset(),
                  deleted_ids: frozenset | set = frozenset(),
                  warnings: list | None = None) -> tuple[str, bool]:
    """(метка графы «Тип», скрытый?) — раунды 37/41/48; приоритет
    del > arch > тип > auto. Скрытые видны только с чекбоксом
    «Показывать скрытые чаты» и рисуются светло-серым фоном.
    bug16 (2.19b): «auto» (чат, в котором работала задача без владельца —
    idle-задача создаётся в обычном чате и выполняется в нём же) — НЕ
    скрытый: виден без чекбокса и входит в пак «все чаты», как в самом
    ZCode; метка «auto» остаётся в графе «Тип» и в шапке. Отменяет часть
    решения раунда 37 (ошибка bug16, владелец 27.11.2026).
    Два источника «arch» (р41, найдено на базе владельца): UI ZCode
    ставит архив в tasks-index (tasks.archived=1), чатовую колонку
    session.time_archived не трогает — поэтому вторая база здесь
    главный источник; без неё архив невидим (старое поведение).
    р48: у «del» третий источник — tasks.deleted=1 из tasks-index (UI
    удаляет задачу в индексе, time_deleted в чатовой базе доезжает
    позже; на базе владельца удалённый чат имел tasks.deleted=1 И
    tasks.archived=1 — прежде показывался как «arch»).
    S1 (2.22b): незнакомое непустое task_type (нет в KNOWN_TASK_TYPES) —
    предупреждение («kind», значение) в warnings, если список передан;
    пропуск как прежде (метка пустая)."""
    if (session["time_deleted"] is not None or session["purge_flag"]
            or session["id"] in deleted_ids):
        return "del", True
    if session["time_archived"] is not None or session["id"] in archived_ids:
        return "arch", True
    task_type = (session["task_type"] or "").strip()
    if warnings is not None and task_type and task_type not in KNOWN_TASK_TYPES:
        warnings.append(("kind", task_type))
    label = _TYPE_LABELS.get(task_type, "")
    if label:
        return label, label in ("wfchld", "selchat")
    if session["id"] in auto_ids:
        return "auto", False
    return "", False


def _is_context_copy(session: sqlite3.Row) -> bool:
    """р64 (E5b): user-ходы этих чатов — копия контекста от главного
    агента/харнесса, не человек: selchat (р60 я7) и workflow_child —
    субагент-акторы (dwf-actor), им стартовый промпт передаёт харнесс."""
    return (session["task_type"] or "").strip() in (
        "selection_side_chat", "workflow_child")


def chat_type_of(session: sqlite3.Row,
                 info: dict | None = None,
                 warnings: list | None = None) -> str:
    """р63 (я3): тип чата для шапки — та же метка, что в графе «Тип»
    GUI (session_state); info (tasks-index) — если есть. warnings —
    для незнакомого task_type (S1, 2.22b)."""
    info = info or {}
    label, _hidden = session_state(
        session,
        info.get("auto_sessions") or frozenset(),
        info.get("archived_ids") or frozenset(),
        info.get("deleted_ids") or frozenset(), warnings)
    return label


def is_hidden(session: sqlite3.Row,
              auto_ids: frozenset | set = frozenset(),
              archived_ids: frozenset | set = frozenset(),
              deleted_ids: frozenset | set = frozenset(),
              warnings: list | None = None) -> bool:
    """Скрыт ли чат (фильтры list_chats и сборщика пака). bug16 (2.19b):
    скрытые — del/arch/wfchld/selchat; «auto» (чат idle-задачи) — не
    скрытый. warnings — для незнакомого task_type (S1, 2.22b)."""
    return session_state(session, auto_ids, archived_ids, deleted_ids,
                         warnings)[1]


def count_requests(con: sqlite3.Connection, session_id: str) -> int:
    # р40: синтетические уведомления (форк/rewind) запросами не считаются
    """Число запросов пользователя в чате — для графы таблицы GUI.

    Алгоритм: сосчитать сообщения role='user' без флага synthetic — уведомления
    харнесса (форк, откат) запросами не считаются (р40).
    """
    return con.execute(
        "select count(*) from message where session_id = ? "
        "and json_extract(data, '$.role') = 'user' "
        "and coalesce(json_extract(data, '$.synthetic'), 0) = 0",
        (session_id,),
    ).fetchone()[0]


def parse_payload(raw: str) -> dict:
    try:
        value = json.loads(raw)
        return value if isinstance(value, dict) else {}
    except (json.JSONDecodeError, TypeError):
        return {}


def _is_paste_text(att: ZcAttachment) -> bool:
    """Свёрнутый промпт (2.30b, WT31)? По исходникам ZCode
    (tempTextAttachment.ts) длинная вставка текста уходит во временный
    файл: mime text/plain, имя «pasted-text-….txt» (имя могло прийти и
    готовое — с тем же суффиксом) и путь через tmp/paste-attachments;
    признак — имя или путь, mime обязателен. Прочие текстовые вложения
    (проведённые в чат файлы) — обычные: промпт с текстом и вложенным
    файлом не разворачивается."""
    if att.media != "text/plain":
        return False
    name_ok = att.name.startswith("pasted-text-") and att.name.endswith(".txt")
    return name_ok or "paste-attachments" in att.path


def _unfold_paste_text(att: ZcAttachment) -> tuple[str, str, bool, str]:
    """Текст свёрнутого промпта из вложения (2.30b, WT31) — решение
    владельца: сначала файл на диске (путь вложения; UTF-8 с заменой
    нечитаемых знаков, BOM убирается — временные файлы ZCode пишутся
    без него, но читающий мог пересохранить), пустой файл — не текст;
    файла нет (или текста из него нет) — превью из базы (у свежих чатов
    там копия текста с признаком обрезки); нет и превью — пустая строка
    (не развёрнуто: вложение останется блоком «Вложено:»). Возврат —
    (текст, источник, признак неполноты, причина): источник
    «file»/«preview», пустой — не развёрнуто; неполный текст даёт
    только превью. 2.32b (bug61, Р6.1.18.): чтение — через long_path;
    причина неудачи чтения файла — file_reason (запас read_error) —
    всегда, когда файл на диске не прочитан, в том числе когда текст
    взят из базы (превью); путь пустой — чтения не было, причина
    пустая."""
    reason = ""
    if att.path:
        try:
            raw = Path(filekit.long_path(
                str(Path(att.path).expanduser()))).read_bytes()
        except OSError as exc:
            raw = b""
            reason = (filekit.file_reason(str(Path(att.path).expanduser()))
                      or filekit.read_error(exc))
        if raw:
            text = raw.decode("utf-8", "replace")
            if text.startswith("\ufeff"):
                text = text[1:]
            text = text.strip()
            if text:
                return text, "file", False, ""
    preview = (att.preview or "").strip()
    if preview:
        return preview, "preview", bool(att.preview_truncated), reason
    return "", "", False, reason


def build_turns(con: sqlite3.Connection, session_id: str,
                fork_note: dict | None = None,
                ctx_mode: bool = False,
                context_copy: bool = False, *,
                lang: str, warnings: list | None = None) -> list[ZcTurn]:
    """Ходы: запрос пользователя -> ответы/инструменты/реплики до следующего.
    Записи — backend/turns.py (п.1.3 плана, 2.17b); список полей и их
    порядок — в классе ZcTurn. Язык — параметр lang (п.1.4, 2.17b:
    подпись модели-автора model_label).
    Раунд 40: синтетические сообщения (форк/rewind-уведомления,
    model-only) НЕ попадают в текст экспорта (прежде протекали как
    фейковые запросы); на месте форк-уведомления запоминается точка
    расхождения — она прикрепляется к первому НОВОМУ ходу форка, а если
    новых ходов нет — к последнему (граница копии).
    Раунд 43 (ctx_mode — «как видит модель»): срез после последнего
    уплотнения (part.type='compaction': tail_start_id — начало живого
    хвоста, summaryMessageId — сообщение-сводка, preCompactTokenCount),
    сводка уплотнённой истории — отдельным блоком в начале, model-only
    сообщения ВКЛЮЧАЮТСЯ (они в контексте), маркер границы. Без ctx_mode
    граница только помечается (маркер «уплотнение»), ничего не режется.
    р60 (я7): context_copy=True — чат-копия контекста (selection_side_chat:
    user-сообщения перенесены харнессом из главного чата) — ходы
    помечаются флагом context_copy, в рендерах подписываются
    «Контекст», а не «Вы».
    S1 (2.22b): часть незнакомого типа (нет в KNOWN_PART_TYPES) —
    предупреждение («kind», тип) в warnings (если список передан),
    пропуск как прежде.
    S1 (2.23b), WT5: «мёртвые» ходы — отменённые по session.revert
    (cancelled_message_ids) помечаются ZcTurn.reverted и печатаются
    на своём месте с пометкой; в ctx-режиме («актуальный контекст»)
    отменённых ходов нет — модель их не видит. Служебные сообщения
    обрабатываются как прежде (их пометка не касается).
    2.30b (bug47, WT31): ход с пустым промптом больше не выбрасывается,
    если у него есть вложения (блок «Вложено:» печатается как у прочих);
    вложение-«свёрнутый промпт» (вставка текста ушла во временный файл)
    разворачивается: текст файла (нет файла — превью базы, обрезанное
    — начало) становится запросом хода, у хода — записи ZcUnfolded
    (по одной на вложение-кандидат, включая неудачные); примечания при
    запросе печатают рендеры. Развёртывание здесь — чтобы действовало
    во всех форматах, в паках и в режиме «только актуальный контекст»."""
    messages = con.execute(
        "select id, sequence, data, time_created from message "
        "where session_id = ? order by sequence",
        (session_id,),
    )
    # р50: модель каждого ответа — model_usage по assistant_message_id
    umodels = usage_models(con)
    # S1 (2.23b): множество id отменённых сообщений (пустое — все живые)
    cancelled = cancelled_message_ids(con, session_id, warnings)
    turns: list[ZcTurn] = []
    current: ZcTurn | None = None
    pending = fork_note
    # р43: compaction-границы — пре-скан частей (нужны ДО основного цикла,
    # чтобы ctx-режим пропустил сообщение-сводку без дублирования)
    boundaries: list[tuple[int, dict]] = []  # (seq сообщения, part)
    sum_ids: set[str] = set()
    for prow in con.execute(
        "select m.sequence as bseq, p.data from part p "
        "join message m on m.id = p.message_id "
        "where m.session_id = ? and json_extract(p.data, '$.type') = 'compaction' "
        "order by m.sequence", (session_id,)):
        part = parse_payload(prow["data"])
        boundaries.append((prow["bseq"], part))
        sid_ = (part.get("summaryMessageId") or "").strip()
        if sid_:
            sum_ids.add(sid_)
    for mid, seq, raw, created in messages:
        data = parse_payload(raw)
        is_service = (bool(data.get("synthetic")) or data.get("source")
                      or data.get("visibility") == "model-only")
        if is_service:
            if not (ctx_mode and data.get("visibility") == "model-only"):
                if fork_note and data.get("source") == "fork":
                    pending = fork_note
                continue
        if ctx_mode and mid in sum_ids:
            continue  # сводка рендерится отдельным блоком, не как ход
        role = data.get("role")
        parts = con.execute(
            "select data from part where message_id = ? order by sequence", (mid,)
        )
        if role == "user":
            # п.1.3 (2.17b): записи вместо словарей; списки полей — свежие
            current = ZcTurn(request_at=created, _seq=seq,
                             # р49: автор — точный флаг synthetic из данных
                             system=bool(data.get("synthetic")),
                             # р60 (я7): чат-копия контекста (selchat) — не «Вы»
                             context_copy=context_copy,
                             # S1 (2.23b): ход отменён, если отменён
                             # запрос этого хода (единица пометки — ход)
                             reverted=mid in cancelled)
            if pending:
                current.fork_note = pending
                pending = None
            turns.append(current)
        if current is None:
            continue
        for (praw,) in parts:
            part = parse_payload(praw)
            ptype = part.get("type")
            if ptype == "text":
                text = (part.get("text") or "").strip()
                if text:
                    if role == "user":
                        current.request = (current.request + "\n\n" + text).strip()
                    else:
                        current.answers.append(ZcAnswer(text=text, at=created))
                        # р50: автор ответа — последний ответивший в ходе;
                        # р60 (я3): + время работы (duration_ms); доправка
                        # 2.38rc: + тариф и пределы модели ответа
                        model, variant, agent, dur, prov = umodels.get(
                            mid, (None, None, None, None, None))
                        current.model = model_label(model, variant, agent,
                                                    lang=lang)
                        current.model_limits = model_limits(prov, model)
                        if isinstance(dur, (int, float)) and dur >= 0:
                            current.work_secs = dur / 1000.0
            elif ptype == "reasoning":
                text = (part.get("text") or "").strip()
                if text:
                    current.narration.append(text)
            elif ptype == "tool":
                state = part.get("state") or {}
                output = state.get("output")
                if not isinstance(output, str):
                    output = json.dumps(output, ensure_ascii=False) if output is not None else ""
                current.tools.append(ZcToolCall(
                    name=part.get("tool") or "tool",
                    status=state.get("status", "?"),
                    input=state.get("input"),
                    output=output))
                # 2.33b (пункт Е): созданные моделью файлы — вызовы
                # инструментов записи Write/Edit (ответа владельца на
                # Р6.1.29. не было; решение по правилу шага 7 — журнал
                # шагов). Bash, TodoWrite и MCP-инструменты созданными
                # файлами не считаются; источник — файл на диске по пути
                # state.input.file_path; повтор пути — одна копия
                inp = state.get("input")
                fpath = (inp or {}).get("file_path") \
                    if isinstance(inp, dict) else None
                if (part.get("tool") in _CREATING_TOOLS
                        and isinstance(fpath, str) and fpath.strip()
                        and fpath.strip() not in
                        {f.path for f in current.created}):
                    fpath = fpath.strip()
                    media = mimetypes.guess_type(fpath)[0] or ""
                    try:
                        size = os.stat(filekit.long_path(fpath)).st_size
                    except OSError:
                        size = None
                    current.created.append(ZcCreatedFile(
                        path=fpath,
                        name=os.path.basename(fpath),
                        media=media, size=size,
                        tool=part.get("tool") or ""))
            elif ptype == "file":
                # р49: размер вложения — metadata.sizeBytes (у картинок
                # transformedSizeBytes после ресайза); нет — пусто
                meta = part.get("metadata") or {}
                size = meta.get("sizeBytes")
                if not isinstance(size, int):
                    size = meta.get("transformedSizeBytes")
                # 2.30b (WT31): копия текста у вложений-вставок хранится
                # в metadata.preview (признак truncated — обрезано до
                # начала); годится только развёртыванию, в JSON не идёт
                preview = meta.get("preview")
                ptext = (preview.get("text") or "") \
                    if isinstance(preview, dict) else ""
                current.attachments.append(ZcAttachment(
                    # 2.29b (bug29): из текстов языка; в этой функции имя
                    # t занято локальной переменной цикла — общий labels.text
                    name=part.get("filename") or part.get("url")
                    or labels.text(LABELS, lang, _FILE_KEY["file"]),
                    path=part.get("url") or "",
                    media=part.get("mime") or "",
                    size=size if isinstance(size, int) else None,
                    preview=ptext if isinstance(ptext, str) else "",
                    preview_truncated=bool(
                        isinstance(preview, dict)
                        and preview.get("truncated"))))
            elif warnings is not None and ptype not in KNOWN_PART_TYPES:
                # S1 (2.22b): незнакомый тип части — не молчать (привычные
                # пропускаемые — step-start/step-finish/timeline, compaction —
                # молчат, как и всегда)
                warnings.append(("kind", str(ptype)))
    if pending and turns:
        turns[-1].fork_note = pending  # новых ходов нет — метка на границе
    # ---- р43: границы уплотнения (compaction) ----
    tail_pairs: list[tuple[int, dict]] = []  # (seq хвоста, part)
    summary_turns: list[ZcTurn] = []
    for _bseq, part in boundaries:
        tail_seq = None
        tail_id = (part.get("tail_start_id") or "").strip()
        if tail_id:
            r = con.execute(
                "select sequence, session_id from message where id = ?",
                (tail_id,)).fetchone()
            if r and r["session_id"] == session_id:
                tail_seq = r["sequence"]
        if tail_seq is not None:
            tail_pairs.append((tail_seq, part))
        sum_id = (part.get("summaryMessageId") or "").strip()
        if ctx_mode and sum_id:
            srow = con.execute(
                "select data, time_created from message where id = ? "
                "and session_id = ?", (sum_id, session_id)).fetchone()
            if srow:
                texts = []
                for (praw,) in con.execute(
                    "select data from part where message_id = ? "
                    "order by sequence", (sum_id,)):
                    pd = parse_payload(praw)
                    if pd.get("type") == "text" and (pd.get("text") or "").strip():
                        texts.append(pd["text"].strip())
                if texts:
                    summary_turns.append(ZcTurn(
                        request="\n\n".join(texts),
                        request_at=srow["time_created"],
                        summary_history=True,
                        compaction_tokens=part.get("preCompactTokenCount")))
    if ctx_mode and tail_pairs:
        tail = max(tail for tail, _part in tail_pairs)
        turns = [t for t in turns
                 if t._seq is None or t._seq >= tail]
        turns = sorted(summary_turns,
                       key=lambda t: t.request_at or 0) + turns
        for t in turns:  # маркер на первом реальном ходе
            if not t.summary_history:
                t.compaction_before = True
                break
    else:
        for tail, part in tail_pairs:  # обычный экспорт — маркеры (C)
            for t in turns:
                if t._seq is not None and t._seq >= tail:
                    t.compaction_before = True
                    if t.compaction_tokens is None:
                        t.compaction_tokens = part.get("preCompactTokenCount")
                    break
    if ctx_mode:
        # S1 (2.23b): в «актуальном контексте» отменённых ходов нет —
        # модель их не видит; сводка и граница — как прежде
        turns = [t for t in turns if not t.reverted]
    # 2.30b (bug47): ход с пустым промптом и вложениями остаётся —
    # иначе вложение теряется целиком (заголовок хода, блок «Вложено:»)
    turns = [t for t in turns if t.request or t.answers or t.attachments]
    # 2.30b (WT31): свёрнутый промпт — пустой запрос с текстовым
    # вложением-вставкой; текст вложения становится запросом (нескольких
    # — соединённых пустой строкой), у хода — примечания-записи ZcUnfolded
    for turn in turns:
        if turn.request.strip() or not turn.attachments:
            continue
        texts: list[str] = []
        for att in turn.attachments:
            if not _is_paste_text(att):
                continue
            text, source, partial, reason = _unfold_paste_text(att)
            turn.unfolded.append(ZcUnfolded(name=att.name, source=source,
                                            partial=partial))
            # 2.33b (bug66, решение владельца): предупреждений о
            # непрочитанном файле в шапку больше нет — неудача видна
            # примечанием под промптом; reason больше никуда не идёт
            if text:
                texts.append(text)
        if texts:
            turn.request = "\n\n".join(texts)
    return turns


def usage_tokens(con: sqlite3.Connection) -> dict[str, int]:
    """Раунд 43 (A): размер контекста сессии из model_usage.
    bug17 (2.19b): берётся ПОСЛЕДНЯЯ строка ОСНОВНОГО хода (query_source =
    'main_turn', порядок по started_at) и считается вход + выход этой
    строки — так считает индикатор ZCode; служебные запросы (название
    чата, сжатие и т.п.) контекст не меняют. Основных ходов нет (сессии
    субагентов) — сессии в словаре нет: строка контекста и графа «Ток»
    пусты. {session_id: tokens}; базы без model_usage/колонок → {}."""
    try:
        rows = con.execute(
            "select session_id, input_tokens, output_tokens, started_at "
            "from model_usage "
            "where query_source = 'main_turn' and input_tokens is not null "
            "order by started_at")
    except sqlite3.OperationalError:
        return {}
    last: dict[str, int] = {}
    for sid, inp, out, _ts in rows:
        last[sid] = inp + (out or 0)  # по started_at — последний выигрывает
    return last


def token_stats_zc(con: sqlite3.Connection,
                   session_id: str | None = None) -> dict[str, dict]:
    """р62 (я2): токен-статистика сессий ZCode из model_usage.
    bug17 (2.19b): context = вход + выход ПОСЛЕДНЕГО основного хода
    (query_source = 'main_turn', по started_at) — семантика графы «Ток»
    (usage_tokens) и индикатора ZCode; модель той же строки — в model.
    total_spent = Σ provider_total_tokens по ВСЕМ запросам (служебные
    тоже стоят токенов), при null — computed_total_tokens («всего
    израсходовано»). 2.38rc (bug82): window — настоящее окно модели этого
    чата (context_window: порог автосжатия из частей уплотнения, правило
    провайдера, карта MODEL_WINDOWS — запас; None — окна не нашлось,
    доля «(X%/окно)» не выводится). Самого окна в базе ZCode нет —
    только порог в частях уплотнения. {session_id: {context, total_spent,
    model, window}}. Основных ходов нет — context None (строки контекста
    не будет). Базы без model_usage/колонок → {}."""
    stats: dict[str, dict] = {}
    query = ("select session_id, query_source, input_tokens, output_tokens, "
             "provider_total_tokens, computed_total_tokens, model_id "
             "from model_usage")
    params: tuple = ()
    if session_id:
        query += " where session_id=?"
        params = (session_id,)
    try:
        rows = con.execute(query + " order by started_at", params)
    except sqlite3.OperationalError:
        return stats
    for sid, qsrc, inp, out, prov, comp, model_id in rows:
        st = stats.setdefault(sid, {"context": None, "total_spent": 0})
        # bug17: основной ход — вход + выход; порядок по started_at,
        # последний main_turn выигрывает; служебные запросы не трогают
        if qsrc == "main_turn" and isinstance(inp, int) and inp >= 0:
            st["context"] = inp + (out or 0)
            st["model"] = model_id
        total = prov if prov is not None else comp
        if isinstance(total, int) and total >= 0:
            st["total_spent"] += total
    # 2.38rc (bug82): настоящее окно модели этого чата — по провайдеру и
    # модели последнего основного хода (None — окна не нашлось, доля не
    # печатается). Колонки provider_id в базе нет — берётся None.
    for sid, st in stats.items():
        if st["context"] is None:
            continue
        try:
            row = con.execute(
                "select provider_id from model_usage where session_id=? "
                "and query_source='main_turn' and input_tokens is not null "
                "order by started_at desc limit 1", (sid,)).fetchone()
        except sqlite3.OperationalError:
            row = None
        st["window"] = context_window(con, sid, row[0] if row else None,
                                      st.get("model"), st["context"])
    return stats


def usage_models(con: sqlite3.Connection) -> dict[str, tuple]:
    """р50: автор каждого ответа — из model_usage по assistant_message_id:
    {message_id: (model_id, variant, agent, duration_ms, provider_id)} —
    р60 (я3) добавлено время работы; доправка 2.38rc — тариф (provider_id:
    окно и максимум вывода зависят от тарифа, model_limits). Ретраи
    (attempt_index>0) дают несколько строк на сообщение — побеждает
    последняя по started_at (финальная попытка). В старых базах колонки
    provider_id нет — запрос без неё, тариф None. Базы без
    model_usage/колонок → {}."""
    rows = None
    with_tariff = True
    for with_tariff in (True, False):
        columns = "provider_id, " if with_tariff else ""
        try:
            rows = con.execute(
                "select assistant_message_id, model_id, variant, agent, "
                f"duration_ms, {columns}started_at "
                "from model_usage where assistant_message_id is not null "
                "order by started_at")
            break
        except sqlite3.OperationalError:
            continue
    if rows is None:
        return {}
    last: dict[str, tuple] = {}
    for row in rows:
        mid, model, variant, agent, duration_ms = row[:5]
        last[mid] = (model, variant, agent, duration_ms,
                     row[5] if with_tariff else None)
    return last


def model_label(model: str, variant: str, agent: str, *,
                lang: str) -> str:
    """р50: подпись автора ответа, как в GUI ZCode: «GLM-5.3-Flash Max»
    (model_id + вариант с заглавной); субагент — суффикс « · Explore»
    (zcode- префикс агента снимается, главный агент не подписывается);
    нет данных → «LLM» (решение владельца). Язык — параметр lang
    (п.1.4, 2.17b: слово-пояснение субагента). 2.29b (bug29): нет
    данных → надпись llm_unknown текстов номера (на встроенных языках
    — «LLM», как прежде)."""
    if not model:
        return t("llm_unknown", lang=lang)
    label = str(model)
    if variant:
        label += f" {str(variant).capitalize()}"
    agent = (agent or "").strip()
    if agent and agent != "zcode-agent":
        short = agent[len("zcode-"):] if agent.startswith("zcode-") else agent
        if short and short.lower() != "agent":
            if short.lower() == "workflow":
                # р64 (E5a): dwf-актор — безымянный субагент, «Workflow»
                # выглядел как имя модели; слово-пояснение по языку (номер)
                short = langfmt.subagent_word(lang)
            else:
                short = short.capitalize()
            label += f" · {short}"
    return label


def _directory_rows(meta: dict, t: Callable[..., str]) -> list[str]:
    """Строка «Каталог: …» шапки — только если у чата есть каталог
    (Tasks ZCode без проекта её не получают). Алгоритм: пустой каталог —
    пустой список; иначе одна строка «Надпись: значение» с переводом
    строки. Ставится в общую шапку сразу после «Сессия:»."""
    if not meta["directory"]:
        return []
    return [f"{t('directory')}: {meta['directory']}\n"]


def session_meta(session: sqlite3.Row, turns: list[ZcTurn],
                 header: dict | None = None, *, lang: str) -> dict:
    """Метаданные чата для всех форматов (шапка, json).

    Алгоритм: header (от адаптера) даёт harness/version/project (р51) и
    chat_type (р63: тип считает адаптер по tasks-index, обычный чат —
    ""); directory — из строки сессии; время — ISO (iso_time) и строки
    местного времени; счётчики — ходы, ответы и вложения
    (files_attached); модели — порядок появления среди ответов, без
    повторов (доправка 2.38rc: model_captions — те же подписи с пределами
    модели, для строки «Модели:»; models — имена, для json). 2.29b (bug29):
    название чата без имени — надпись
    fallback_title текстов номера lang (на встроенных языках — «ZCode
    chat», как прежде)."""
    answers = sum(len(x.answers) for x in turns)
    header = header or {}
    version = (header.get("version") or "").strip()
    harness = header.get("harness") or ""
    models: list[str] = []
    captions: list[str] = []
    for turn in turns:  # порядок появления, без повторов
        label = turn.model
        if turn.answers and label and label not in models:
            models.append(label)
        if turn.answers and label:
            # доправка 2.38rc: строка «Модели:» — те же подписи, что у
            # ответов (с пределами); одно имя с разными пределами — две
            # подписи; json (models) — имена без пределов, как прежде
            caption = renderkit.model_source(turn, t, lang)
            if caption not in captions:
                captions.append(caption)
    return {
        "id": session["id"],
        "title": (session["title"] or "").strip()
        or t("fallback_title", lang=lang),
        "directory": session["directory"] or "",
        "harness": (f"{harness} {version}".strip() if harness else ""),
        "project": header.get("project") or "",
        # р63 (я3): тип чата — считает адаптер (session_state с данными
        # tasks-index); обычный чат — ""
        "chat_type": header.get("chat_type") or "",
        "created_at": iso_time(session["time_created"]),
        "updated_at": iso_time(session["time_updated"]),
        "created_local": local_time(session["time_created"]),
        "updated_local": local_time(session["time_updated"]),
        "requests": len(turns),
        "answers": answers,
        "files_attached": sum(len(t.attachments) for t in turns),
        "models": models,
        "model_captions": captions,
    }


# ------------------------------------------------------------- рендеры

def render_tool_md(tool: ZcToolCall, limit: int, *, lang: str) -> str:
    """Блок одного инструмента для md (сворачиваемый details).

    Алгоритм: заголовок «🔧 имя — статус»; непустой вызов (input) — json
    с отступом, обрезанный тем же лимитом (р63), в блоке ```json``` с
    надписью «Вызов»; непустая строка результата — обрезанный текст в
    блоке ```text``` с надписью «Результат»; закрывающий details."""
    head = f"<details><summary>🔧 {tool.name} — {tool.status}</summary>\n"
    parts = [head]
    if tool.input not in (None, {}, []):
        # р63 (я4): вызов обрезается тем же лимитом, что и результат
        payload = json.dumps(tool.input, ensure_ascii=False, indent=2)
        parts.append("\n**" + t("call", lang=lang) + "**\n\n```json\n"
                     + textfmt.clip(payload, limit, lang) + "\n```\n")
    body = (tool.output or "").strip()
    if body:
        parts.append("\n**" + t("result", lang=lang) + "**\n\n```text\n"
                     + textfmt.clip(body, limit, lang) + "\n```\n")
    parts.append("</details>\n")
    return "".join(parts)


def _warn_lines(items: list | None, *, lang: str) -> list[str]:
    """Строки предупреждений шапки md/txt (S1, 2.22b): «⚠ текст» по
    надписям warn_* на языке экспорта, без повторов (одно на таблицу,
    колонку или тип). Пустой/None список — пустой список (нормальная
    база: файлы байт-в-байт прежние)."""
    translate = lambda key, **kw: t(key, lang=lang, **kw)  # noqa: E731
    return labels.warning_lines(items, translate)


# ------------------------------------------------- копия файлов чата
# (WT24, 2.31b: флажок «Копировать файлы чата» — вложения пользователя
# в папку «<имя файла чата>.files»; решения владельца — раздел 6 плана)

# Вставленная картинка: url «zcode-artifact://<сессия>/tool-result-<uuid>»;
# физически ~/.zcode/cli/artifacts/<сессия>/attachment-N-tool-result-<uuid>.txt,
# внутри data-URL с base64 (факты WT24, раздел 1а)
_ARTIFACT_PREFIX = "zcode-artifact://"

# Расширение по типу носителя для вставленных картинок без имени (имя —
# из чата, решение владельца): известные типы — по таблице, прочие — без
# расширения
_MIME_EXT = {
    "image/jpeg": ".jpg", "image/png": ".png", "image/gif": ".gif",
    "image/webp": ".webp", "image/bmp": ".bmp", "image/svg+xml": ".svg",
    "image/tiff": ".tif", "text/plain": ".txt", "text/markdown": ".md",
    "text/html": ".html", "application/pdf": ".pdf",
}


def _att_field(item, field: str):
    """Поле вложения: запись хода (п.1.3) или словарь синтетического
    золотого случая — как есть (через .get), как в прочих делегатах."""
    return (item[field] if isinstance(item, dict) else getattr(item, field))


def _artifact_blob(url: str) -> "bytes | None":
    """Байты вставленной картинки из артефакта ZCode (WT24): файл по
    url «zcode-artifact://<сессия>/<id>» ищется в ~/.zcode/cli/artifacts/
    <сессия>/ как «*-<id>.txt», внутри — data-URL «data:<тип>;base64,…».
    Файла/разбора нет — None (вложение останется с пометкой «файл
    недоступен»)."""
    sess, sep, item = url[len(_ARTIFACT_PREFIX):].partition("/")
    if not (sep and sess and item):
        return None
    root = Path.home() / ".zcode" / "cli" / "artifacts"
    try:
        matches = sorted(root.glob(f"{sess}/*-{item}.txt"))
        raw = (matches[0].read_text(encoding="utf-8", errors="replace").strip()
               if matches else "")
    except OSError:
        return None
    head, sep, payload = raw.partition(";base64,")
    if not sep or not head.startswith("data:"):
        return None
    try:
        return base64.b64decode(payload.strip())
    except ValueError:
        return None


def _att_preview(item) -> tuple[str, bool]:
    """(превью, признак обрезки): запись ZcAttachment или словарь
    синтетического золотого случая — как есть."""
    if isinstance(item, dict):
        return (item.get("preview") or "",
                bool(item.get("preview_truncated")))
    return (item.preview or "", bool(item.preview_truncated))


def _disk_file_exists(path: str) -> bool:
    """Файл по пути вложения есть на диске? — через long_path (bug61);
    OSError (недоступный путь) — «нет», источник разберётся
    copy_chat_files (решение missing и предупреждение)."""
    try:
        return Path(filekit.long_path(
            str(Path(path).expanduser()))).is_file()
    except OSError:
        return False


def _copy_source(item) -> "Path | bytes | None":
    """Источник копии вложения: путь на диске или байты артефакта
    (вставленная картинка); пути нет — None («файл недоступен»)."""
    path = _att_field(item, "path") or ""
    if not path:
        return None
    if path.startswith(_ARTIFACT_PREFIX):
        return _artifact_blob(path)
    return Path(path)


def _has_own_name(item) -> bool:
    """У вложения своё имя файла (не заглушка): имя есть и не равно пути.
    Вставленная картинка без имени (WT24) хранит заглушку — путь
    («zcode-artifact://…») либо надпись из текстов языка."""
    name = _att_field(item, "name") or ""
    return bool(name) and name != (_att_field(item, "path") or "")


def _copy_name(item, title: str) -> str:
    """Имя копии: как у оригинала (решение владельца); вставленная
    картинка без имени (заглушка — путь или надпись) получает имя из
    чата — безопасное название чата и расширение по типу носителя."""
    if _has_own_name(item):
        return _att_field(item, "name") or ""
    media = (_att_field(item, "media") or "").lower()
    return (filekit.safe_filename(title)
            + _MIME_EXT.get(media, ""))


def copy_attachments(session: sqlite3.Row, turns: list[ZcTurn],
                     folder: Path, *,
                     viewer: Callable[[str, str], str] | None = None,
                     rel_prefix: str = "", subfolder: str = "",
                     warnings=None, series_key: str = "") -> dict:
    """Скопировать вложения пользователя чата (WT24) — filekit.
    copy_chat_files; ключ в таблице решений — путь вложения (url),
    повтор пути — одна копия. viewer — сборщик страницы-просмотрщика
    (только html); rel_prefix/subfolder — для пака (папка копий одна —
    «<имя пака>.files», в ней подпапка чата). У скопированного вложения
    без своего имени (вставленная картинка) решение получает alias —
    имя файла копии (с суффиксом, если имя было занято): копия названа
    иначе, чем отображаемое имя, и её имя печатается в строке вложения
    в скобках (решение владельца 11.12.2026). 2.32b: warnings — список
    предупреждений шапки (неудача чтения источника — кортеж
    «file»/путь/причина, Р6.1.18.); series_key — ключ серии форматов
    («zc:<id сессии>»: копии делает первый формат, bug63); файла на
    диске нет, превью в базе полное — копия создаётся из текста превью
    (UTF-8), с предупреждением о непрочитанном файле (Р6.1.20., «д»)."""
    items = []
    for turn in turns:
        names = _unfolded_names(turn)
        for item in turn.attachments:
            if _att_name(item) in names:
                continue    # 2.32b (bug64 «г»): развёрнутое не копируется
            path = _att_field(item, "path")
            source = _copy_source(item)
            # 2.32b (Р6.1.20., решение владельца «д»): файла на диске нет,
            # превью в базе непустое и не обрезано — источник: текст
            # превью в UTF-8 (копия из базы); обрезанное или пустое —
            # как прежде («файл недоступен»). Файл не прочитан —
            # предупреждение в шапку и здесь; развёрнутая из базы вставка
            # сюда не доходит (отфильтрована по bug64)
            if (source is not None and not isinstance(source, bytes)
                    and not _disk_file_exists(path)):
                preview, truncated = _att_preview(item)
                if preview.strip() and not truncated:
                    # 2.33b (bug66, решение владельца): копия из базы —
                    # без предупреждения в шапку (подробных строк о
                    # непрочитанных файлах больше нет)
                    source = preview.encode("utf-8")
            items.append((path,
                          _copy_name(item, session["title"] or ""),
                          _att_field(item, "media") or "",
                          source))
    # 2.33b (пункт Е): созданные моделью файлы — теми же правилами
    # (filekit.copy_chat_files: имя по содержимому, предел 10 МБ,
    # long_path, страница-просмотрщик, серия форматов); ключ — путь
    # (повтор пути — одна копия); файла нет — «missing», пометка в
    # строке, предупреждения в шапку нет (шаг 5 раунда)
    for turn in turns:
        for f in turn.created:
            items.append((f.path, f.name, f.media, Path(f.path)))
    copies = filekit.copy_chat_files(items, folder, rel_prefix,
                                     viewer_builder=viewer,
                                     subfolder=subfolder,
                                     warnings=warnings,
                                     series_key=series_key)
    for turn in turns:
        for item in turn.attachments:
            note = copies.get(_att_field(item, "path"))
            if (note is not None and note.status == "ok"
                    and not _has_own_name(item)):
                note.alias = note.rel.rsplit("/", 1)[-1]
    return copies


def copy_totals(copies: dict) -> tuple[int, int]:
    """Итог шапки «Файлы чата: скопировано N, недоступно M» — обёртка
    filekit.copy_totals (WT24, решение владельца)."""
    return filekit.copy_totals(copies)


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
    процентно закодированный (пробелы и прочее — как в обычных ссылках);
    у текстового файла в html-экспорте — страница-просмотрщик рядом с
    копией (вариант показа владельца: текстовый файл — готовой
    страницей; viewer заполняется только в html-экспорте). Копии нет —
    пустая строка."""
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


def _copy_alias(copies: "dict | None", item) -> str:
    """Имя копии в скобках для строки вложения (решение владельца
    11.12.2026): у вложения без своего имени (вставленная картинка —
    отображаемое имя заглушка) копия названа из названия чата, поэтому
    после отображаемого имени в скобках стоит имя копии; у вложений со
    своим именем и без копии — пустая строка."""
    if copies is None:
        return ""
    note = copies.get(_att_field(item, "path"))
    return note.alias if note is not None else ""


def render_markdown(session: sqlite3.Row, turns: list[ZcTurn], *,
                    options: ExportOptions,
                    header: dict | None = None,
                    stats: dict | None = None,
                    copies: "dict | None" = None) -> str:
    """Текст чата ZCode в md.

    Опции — один объект ExportOptions, только по ключевому слову
    (п.1.2-б плана): tools, narration, tool_limit, app_version
    (all_files движок игнорирует — созданных файлов у ZCode нет).
    copies — таблица решений копирования файлов чата (WT24, 2.31b):
    передаёт export_one при включённом флажке «Копировать файлы чата»;
    None — флажок выключен, файл байт-в-байт прежний. При copies в
    шапке после строки «Файлы» — итог «Файлы чата: скопировано N,
    недоступно M» (решение владельца), у строк вложений — путь копии
    (в ссылке) или пометка «файл недоступен» / «файл пропущен: он
    больше 10МБ».
    Алгоритм: шапка (headerkit; «Сообщений» — «N / M (вопросы/ответы)»,
    «Файлов» — «вложено N, создано моделью M» (2.34b, замечание 3:
    числа всегда), «Каталог» — сразу после «Сессия»);
    по ходам: ход-сводка (summary_history) — «### ⟪Сводка контекста⟫» и
    текст, остальное пропускается; обычный ход — «### N. Вы|Контекст|
    Система — время» (копия контекста selchat и системные — не «Вы»,
    р60), перед запросом — граница контекста (цитата «⟪…⟫», с токенами,
    если известны) и пометка форка («✂ строка»), запрос (пустой —
    курсивом), вложения (имя с заметкой о медиа и размере), инструменты
    (render_tool_md), рассуждения (каждая строка с «> »), ответы
    («### источник», повтор подряд — жирной строкой; время и работа —
    припиской). Смена источника сбрасывается на каждом ходе (р64).
    Ходы — общий каркас renderkit.md_turns (фаза D), детали — делегаты
    MD. S1 (2.22b): предупреждения шапки (header["warnings"]) — строки
    «⚠ …» после обычных строк шапки."""
    meta = session_meta(session, turns, header, lang=options.lang)
    # язык — параметр (п.1.4-д/е, 2.17b): t с подставленным языком уходит
    # вниз по цепочке (headerkit, каркас renderkit, делегаты)
    t_ = functools.partial(t, lang=options.lang)
    # р60 (я2): шапка — обычные строки, БЕЗ списка «- **…:**»;
    # р63 (я1): без пустой строки после «Чат:»; р63 (я3): тип чата.
    # Сборка шапки — общая (headerkit, 2.04b)
    files_line = ", ".join([
        t_("files_attached", n=meta["files_attached"]),
        # 2.34b (замечание 3): числа всегда, второе — создано моделью
        # (turn.created, как в блоке «Создано моделью:»)
        t_("files_created", n=sum(len(t.created) for t in turns)),
    ])
    rows = [
        f"{t_('messages')}: {meta['requests']} / "
        f"{meta['answers']}{t_('messages_qa')}\n",
        f"{t_('files_line')}: {files_line}\n",
    ]
    if copies and (meta["files_attached"]
                   or any(turn.created for turn in turns)):
        # WT24 (2.31b): итог копирования — следующий строкой за «Файлы»;
        # 2.33b (bug66, решение владельца): во всех форматах серии — одни
        # и те же числа первого копирования (итог хранится в таблице
        # серии); строка печатается и когда копировались только
        # созданные моделью файлы (пункт Е, как у AutoClaw — bug62); html строится из md)
        totals = getattr(copies, "totals", None)
        copied, missing = totals if totals is not None \
            else copy_totals(copies)
        rows.append(f"{t_('chat_files_line')}: "
                    f"{langfmt.chat_files_line(copied, missing, lang=options.lang)}\n")
    out = headerkit.header_lines(
        "md", meta["title"],
        headerkit.header_rows(meta, t_, rows,
                              after_session=_directory_rows(meta, t_)),
        token_header_lines(stats, lang=options.lang),  # р62 (я2)
        t_("exported"), options.app_version,
        warnings=_warn_lines((header or {}).get("warnings"),
                             lang=options.lang))  # S1 (2.22b)

    # р63 (я6): ходы — «###» (самый мелкий заголовок); ответ: сменился
    # источник — «###», повтор того же — жирной строкой.
    # р64 (E1): любой ход-промпт меняет источник (человек/харнесс/копия
    # контекста → ИИ) — после каждого хода ответ снова «###»;
    # жирным — только повтор без промежуточного сообщения
    delegates = MD
    if copies:
        delegates = copy.copy(MD)
        delegates.attach_block = functools.partial(_md_attach_block,
                                                   copies=copies)
        delegates.files_block = functools.partial(_md_created_block,
                                                  copies=copies)
    renderkit.md_turns(out, turns, t_, delegates, options=options)
    return "".join(out)


# ------------------------------------------------- делегаты txt (фаза D)

def _txt_turn_head(turn: ZcTurn, index: int | None,
                   t: Callable[..., str]) -> tuple:
    """Заголовок хода txt «[N] СПИКЕР — время» с чертой: спикер —
    «Вы»/«Контекст»/«Система» верхним регистром (копия контекста selchat
    и системные — не «Вы», р60/р81); index — номер настоящего хода,
    ход-сводке каркас передаёт None (2.21b); ход-сводка (summary_history)
    заменяет ход целиком — «⟪Сводка⟫» с чертой и текст; перед запросом —
    граница контекста («  ⟪…⟫», с токенами, если известны) и пометка
    форка («  ✂ строка»).
    S1 (2.23b), WT5: у отменённого хода (reverted; каркас передаёт None)
    перед заголовком строка «⟪Ход отменён: …⟫», заголовок без номера и
    скобок («ВЫ — время»), черта — под ним."""
    if turn.summary_history:
        return [f"\n⟪{t('ctx_summary')}⟫\n",
                textfmt.underline(f"⟪{t('ctx_summary')}⟫"),  # р62 (я3)
                textfmt.md_to_text(turn.request) + "\n"], True
    speaker = (t("context_copy") if turn.context_copy
               else t("system") if turn.system
               else t("you")).upper()
    if getattr(turn, "reverted", False):  # S1 (2.23b)
        head = f"{speaker} — {local_time(turn.request_at)}"
        out = [f"\n⟪{t('turn_cancelled')}⟫\n", f"{head}\n",
               textfmt.underline(head)]
    else:
        head = f"[{index}] {speaker} — {local_time(turn.request_at)}"
        out = [f"\n{head}\n", textfmt.underline(head)]  # р62 (я3)
    if turn.compaction_before:
        line = t("ctx_boundary") + (
            t("ctx_boundary_tokens", n=turn.compaction_tokens)
            if turn.compaction_tokens else "")
        out.append(f"  ⟪{line}⟫\n")
    if turn.fork_note:
        out.append(f"  ✂ {turn.fork_note['line']}\n")
    return out, False


def _unfold_note(rec: ZcUnfolded, t: Callable[..., str]) -> str:
    """Строка-примечание развёртывания свёрнутого промпта (2.30b, WT31)
    — по источнику текста записи: файл есть; файла нет — текст из базы;
    файла нет — в базе только начало; развернуть не удалось. Ключи —
    из текстов языка (тексты утверждены владельцем); {name} — имя
    вложения."""
    if rec.source == "file":
        return t("unfolded", name=rec.name)
    if rec.source == "preview":
        if rec.partial:
            return t("unfolded_part", name=rec.name)
        return t("unfolded_db", name=rec.name)
    return t("unfold_fail", name=rec.name)


def _att_name(item) -> str:
    """Имя вложения: запись ZcAttachment или словарь синтетического
    золотого случая — как есть."""
    return item["name"] if isinstance(item, dict) else item.name


def _unfolded_names(turn: ZcTurn) -> set:
    """Имена вложений, из которых промпт развёрнут (запись unfolded с
    непустым источником): такое вложение не печатается строкой блока
    вложений и не копируется — примечание «Промпт развёрнут из
    вложения: …» остаётся (2.32b, bug64, решение владельца «г»).
    Неудачное развёртывание (источник пуст) — вложение остаётся и в
    блоке, и в копировании."""
    return {rec.name for rec in getattr(turn, "unfolded", None) or []
            if rec.source}


def _txt_attach_block(turn: ZcTurn, t: Callable[..., str],
                      *, lang: str, copies: "dict | None" = None) -> list:
    """Блок вложений txt: «Прикреплено» и строки «  - "имя" (размер)»
    (р81: всегда; размера может не быть). Вложение — запись ZcAttachment;
    словарь синтетического золотого случая — как есть (через .get).
    2.30b (WT31): перед блоком — примечания развёртывания свёрнутого
    промпта (каркас печатает их сразу после строки запроса, без пустой
    строки — блок вложений начинается со своей пустой строки).
    WT24 (2.31b): при copies (флажок «Копировать файлы чата») у строки
    с копией — относительный путь к ней («  - "имя" (размер) — "путь"»,
    путь в кавычках — 2.33b bug68), без копии — пометка «файл
    недоступен» / «файл пропущен: он больше 10МБ» (решение владельца). У вложения без своего имени (вставленная
    картинка — отображаемое имя заглушка) после имени в скобках — имя
    копии: «  - "заглушка (Мой чат.jpg)" (размер) — путь» (решение
    владельца 11.12.2026). 2.32b (bug64 «г»): вложение, из которого
    промпт развёрнут, строки не имеет (примечание печатается перед
    блоком); иных вложений нет — блока нет вовсе."""
    out = [_unfold_note(rec, t) + "\n"
           for rec in getattr(turn, "unfolded", None) or []]
    shown = [a for a in turn.attachments
             if _att_name(a) not in _unfolded_names(turn)]
    if not shown:
        return out
    out.append(f"\n{t('attached')}\n")
    for item in shown:
        size = item.get("size") if isinstance(item, dict) else item.size
        size_note = fmt_size(size, lang=lang)
        name = item["name"] if isinstance(item, dict) else item.name
        mark = _copy_mark(copies, item, t)
        rel = _copy_rel(copies, item)
        alias = _copy_alias(copies, item)
        line = f'  - "{name}' + (f" ({alias})" if alias else "") + '"'
        notes = [x for x in (size_note, mark) if x]
        if notes:
            line += f" ({', '.join(notes)})"
        if rel:
            # 2.33b (bug68, решение владельца): путь копии в кавычках —
            # видно, где он начинается (в имени чата бывают пробелы)
            line += f' — "{rel}"'
        out.append(line + "\n")
    return out


def _txt_tools_block(turn: ZcTurn, tool_limit: int,
                     t: Callable[..., str], *, lang: str) -> list:
    """Блок инструментов txt: «имя — статус», вызов json с обрезкой тем
    же лимитом (р63), непустая строка результата с обрезкой; отступ «  »."""
    out = [f"\n{t('tools')}: {len(turn.tools)}\n"]
    for tool in turn.tools:
        out.append(f"  🔧 {tool.name} — {tool.status}\n")
        if tool.input not in (None, {}, []):
            payload = json.dumps(tool.input, ensure_ascii=False, indent=2)
            out.append("  " + textfmt.clip(payload, tool_limit, lang).replace("\n", "\n  ") + "\n")
        if (tool.output or "").strip():
            out.append("  " + textfmt.clip(tool.output, tool_limit, lang).replace("\n", "\n  ") + "\n")
    return out


def _txt_narration_block(turn: ZcTurn, t: Callable[..., str],
                         *, brief: bool, lang: str) -> list:
    """Блок рассуждений txt: метка и pieces текстом списком «  › »
    (р62: метка как в txt AutoClaw). 2.30b (bug45): каждая реплика —
    textfmt.service_txt с флажком brief (= сброшен флажок «Добавлять
    вызов инструментов»: вместо вставки ZCode краткая строка; поднят —
    дословно), как у ответа; примеры вставок внутри блоков кода
    остаются как были."""
    out = ["\n" + t("reasoning") + ":\n"]
    narration = [textfmt.service_txt(piece, brief=brief, lang=lang)
                 for piece in turn.narration]
    out.append("  › " + "\n  › ".join(narration) + "\n")
    return out


def _txt_work_note(turn: ZcTurn, answer: ZcAnswer, *, lang: str) -> str:
    """Приписка времени работы у ответа (р60, р62) — work_secs хода;
    делегат общий для txt и md; время — textfmt.fmt_duration с языком
    (п.1.4, 2.17b)."""
    secs = turn.work_secs
    return f" ({textfmt.fmt_duration(secs, lang)})" if secs else ""


def _txt_created_block(turn: ZcTurn, t: Callable[..., str],
                       all_files: bool, *, lang: str,
                       copies: "dict | None" = None) -> list:
    """Блок созданных моделью файлов txt (2.33b, пункт Е — решение
    владельца «Да», вариант Б): строки как у вложений («  - "имя"
    (размер) — "путь"», путь в кавычках — bug68); без копии — пометка
    «файл недоступен» / «файл пропущен: он больше 10МБ». all_files у
    ZCode значения не имеет — копируются все созданные файлы («Прочих»
    в ZCode нет)."""
    if not turn.created:
        return []
    out = ["\n" + t("created_txt", lang=lang) + "\n"]
    for item in turn.created:
        mark = _copy_mark(copies, item, t)
        rel = _copy_rel(copies, item)
        size = (fmt_size(item.size, lang=lang)
                if item.size is not None else "")
        line = f'  - "{item.name}"'
        notes = [x for x in (size, mark) if x]
        if notes:
            line += f" ({', '.join(notes)})"
        if rel:
            line += f' — "{rel}"'
        out.append(line + "\n")
    return out


def _md_created_block(turn: ZcTurn, t: Callable[..., str],
                      all_files: bool, *, lang: str,
                      copies: "dict | None" = None) -> list:
    """Блок созданных моделью файлов md (2.33b, пункт Е): «- "имя"
    (размер)», при копии имя — ссылка на копию (путь процентно
    закодирован), при неудаче — пометка; html строится из md."""
    if not turn.created:
        return []
    out = [f"\n**{t('created_txt', lang=lang)}**\n"]
    for item in turn.created:
        mark = _copy_mark(copies, item, t)
        href = _copy_href(copies, item)
        note = ", ".join(x for x in (fmt_size(item.size, lang=lang)
                                     if item.size is not None else "",
                                     mark) if x)
        shown = f'[{item.name}]({href})' if href else item.name
        out.append(f'- "{shown}"' + (f" ({note})" if note else "") + "\n")
    return out


TXT = renderkit.TxtDelegates(
    turn_head=_txt_turn_head,
    attach_block=_txt_attach_block,
    tools_block=_txt_tools_block,
    narration_block=_txt_narration_block,
    stamp=local_time,
    work_note=_txt_work_note,
    files_block=_txt_created_block)


# ------------------------------------------------- делегаты md (фаза D)

def _md_turn_head(turn: ZcTurn, index: int | None, t: Callable[..., str],
                  prev_author: str | None = None) -> tuple:
    """Заголовок хода md «### N. Спикер — время» (р63): спикер —
    «Вы»/«Контекст»/«Система» (копия контекста selchat и системные — не
    «Вы», р60); index — номер настоящего хода, ход-сводке каркас
    передаёт None (2.21b); bug18 (2.19b, правило единое): повтор того же
    автора — мелкой строкой с номером «**N. Спикер — время**»;
    ход-сводка (summary_history) заменяет ход целиком — «### ⟪Сводка⟫»
    и текст;
    перед запросом — граница контекста (цитата «> ⟪…⟫», с токенами,
    если известны) и пометка форка («> ✂ строка»).
    S1 (2.23b), WT5: у отменённого хода (reverted; каркас передаёт None)
    перед заголовком строка-цитата «> ⟪Ход отменён: …⟫», заголовок без
    номера («### Спикер — время»; повтор автора — мелкий «**Спикер —
    время**», тоже без номера). Возвращает (строки, ход_заменён,
    спикер)."""
    if turn.summary_history:
        return [f"\n### ⟪{t('ctx_summary')}⟫\n\n",
                turn.request + "\n"], True, None
    speaker = (t("context_copy") if turn.context_copy
               else t("system") if turn.system else t("you"))
    if getattr(turn, "reverted", False):  # S1 (2.23b)
        out = [f"\n> ⟪{t('turn_cancelled')}⟫\n\n"]
        if prev_author == speaker:
            out.append(f"**{speaker} — "
                       f"{local_time(turn.request_at)}**\n\n")
        else:
            out.append(f"### {speaker} — "
                       f"{local_time(turn.request_at)}\n\n")
    elif prev_author == speaker:
        out = [f"\n**{index}. {speaker} — "
               f"{local_time(turn.request_at)}**\n\n"]
    else:
        out = [f"\n### {index}. {speaker} — "
               f"{local_time(turn.request_at)}\n\n"]
    if turn.compaction_before:
        line = t("ctx_boundary") + (
            t("ctx_boundary_tokens", n=turn.compaction_tokens)
            if turn.compaction_tokens else "")
        out.append(f"> ⟪{line}⟫\n\n")
    if turn.fork_note:
        out.append(f"> ✂ {turn.fork_note['line']}\n\n")
    return out, False, speaker


def _md_attach_block(turn: ZcTurn, t: Callable[..., str],
                     *, lang: str, copies: "dict | None" = None) -> list:
    """Блок вложений md: «Прикреплено» и строки «- "имя" (медиа, размер)»
    (р81: всегда; части сведений без значения выбрасываются). Вложение —
    запись ZcAttachment; словарь синтетического золотого случая — как
    есть (через .get). 2.30b (WT31): перед блоком — примечания
    развёртывания свёрнутого промпта, каждое отдельным абзацем курсивом
    («_…_», как надпись пустого запроса: конвертер HTML знает курсив только
    в подчёркиваниях — «*…*» вышло бы в HTML буквальными звёздочками).
    2.32b (bug54): примечание — обычный абзац, БЕЗ подчёркиваний: в HTML
    они выходили литералами (в имени файла свои подчёркивания — курсив
    не получался), а владелец ждёт в MD и HTML вид как в TXT.
    WT24 (2.31b): при copies (флажок «Копировать файлы чата») имя в
    строке — ссылка на копию («- ["имя"](имя.files/файл) (медиа,
    размер)» — относительный путь, пробелы процентно закодированы); без
    копии — пометка «файл недоступен» / «файл пропущен: он больше 10МБ»
    (решение владельца). У вложения без своего имени (вставленная
    картинка — отображаемое имя заглушка) имя в скобках стоит внутри
    ссылки: «- "[заглушка (Мой чат.jpg)](имя.files/Мой чат.jpg)" (медиа,
    размер)» — html собирается из md (решение владельца 11.12.2026).
    2.32b (bug64 «г»): вложение, из которого промпт развёрнут, строки
    не имеет (примечание печатается абзацем перед блоком); иных
    вложений нет — блока нет вовсе."""
    out = [f"\n{_unfold_note(rec, t)}\n"
           for rec in getattr(turn, "unfolded", None) or []]
    shown = [a for a in turn.attachments
             if _att_name(a) not in _unfolded_names(turn)]
    if not shown:
        return out
    out.append(f"\n**{t('attached')}**\n")
    for item in shown:
        name = item["name"] if isinstance(item, dict) else item.name
        media = item["media"] if isinstance(item, dict) else item.media
        size = item.get("size") if isinstance(item, dict) else item.size
        mark = _copy_mark(copies, item, t)
        href = _copy_href(copies, item)
        alias = _copy_alias(copies, item)
        note = ", ".join(x for x in (media, fmt_size(size, lang=lang), mark)
                         if x)
        shown_name = f"{name} ({alias})" if alias else name
        shown = f'[{shown_name}]({href})' if href else shown_name
        out.append(f'- "{shown}"'
                   + (f" ({note})" if note else "") + "\n")
    return out


def _md_tools_block(turn: ZcTurn, tool_limit: int,
                    t: Callable[..., str], *, lang: str) -> list:
    """Блок инструментов md: «Инструменты: N» и свёрнутые блоки
    render_tool_md (пустая строка после каждого)."""
    out = [f"\n**{t('tools')}: {len(turn.tools)}**\n\n"]
    for tool in turn.tools:
        out.append(render_tool_md(tool, tool_limit, lang=lang) + "\n")
    return out


def _md_narration_label(t: Callable[..., str]) -> str:
    """Надпись блока рассуждений md — «Рассуждения» (р62: заголовок как
    в txt, цитаты «> » общие)."""
    return t("reasoning")


MD = renderkit.MdDelegates(
    turn_head=_md_turn_head,
    attach_block=_md_attach_block,
    tools_block=_md_tools_block,
    narration_label=_md_narration_label,
    stamp=local_time,
    work_note=_txt_work_note,
    files_block=_md_created_block)


def render_text(session: sqlite3.Row, turns: list[ZcTurn], *,
                options: ExportOptions,
                header: dict | None = None,
                stats: dict | None = None,
                copies: "dict | None" = None) -> str:
    """Текст чата ZCode в txt.

    Опции — один объект ExportOptions, только по ключевому слову
    (п.1.2-б плана): tools, narration, tool_limit, app_version
    (all_files движок игнорирует). copies — таблица решений копирования
    файлов чата (WT24, 2.31b), как в render_markdown: итог «Файлы
    чата: …» в шапке и путь копии/пометка у строк вложений.
    Алгоритм: шапка — те же строки,
    что в md; по ходам: ход-сводка — «⟪Сводка контекста⟫» с чертой и
    текст, остальное пропускается; обычный ход — «[N] ВЫ|КОНТЕКСТ|
    СИСТЕМА — время» с чертой (спикер — верхним регистром), перед
    запросом — граница контекста («  ⟪…⟫») и форк («  ✂ …»), запрос
    текстом (md_to_text; пустой — надпись), вложения («  - "имя"
    (размер)»), инструменты (по options.tools: «  🔧 имя — статус»,
    вызов json с обрезкой, результат с обрезкой; отступ «  »),
    рассуждения (по options.narration: «  › реплика»), ответы
    («модель — время (работа)» с чертой, текст). Блоков созданных
    файлов нет (у ZCode только вложения в шапке).
    Ходы — общий каркас renderkit.txt_turns (фаза D), детали —
    делегаты TXT."""
    meta = session_meta(session, turns, header, lang=options.lang)
    # язык — параметр (п.1.4-д/е, 2.17b): t с подставленным языком уходит
    # вниз по цепочке (headerkit, каркас renderkit, делегаты)
    t_ = functools.partial(t, lang=options.lang)
    # р62 (я4): название и черта под ним; р60 (я2): шапка — обычные
    # строки, БЕЗ списка «- **…:**»; р63 (я1/я3): без пустой строки
    # после «Чат:», тип чата. Сборка шапки — общая (headerkit, 2.04b)
    files_line = ", ".join([
        t_("files_attached", n=meta["files_attached"]),
        # 2.34b (замечание 3): числа всегда, второе — создано моделью
        # (turn.created, как в блоке «Создано моделью:»)
        t_("files_created", n=sum(len(t.created) for t in turns)),
    ])
    rows = [
        f"{t_('messages')}: {meta['requests']} / "
        f"{meta['answers']}{t_('messages_qa')}\n",
        f"{t_('files_line')}: {files_line}\n",
    ]
    if copies and (meta["files_attached"]
                   or any(turn.created for turn in turns)):
        # WT24 (2.31b): итог копирования — следующий строкой за «Файлы»;
        # 2.33b (bug66, решение владельца): во всех форматах серии — одни
        # и те же числа первого копирования (итог хранится в таблице
        # серии); строка печатается и когда копировались только
        # созданные моделью файлы (пункт Е, как у AutoClaw — bug62))
        totals = getattr(copies, "totals", None)
        copied, missing = totals if totals is not None \
            else copy_totals(copies)
        rows.append(f"{t_('chat_files_line')}: "
                    f"{langfmt.chat_files_line(copied, missing, lang=options.lang)}\n")
    out = headerkit.header_lines(
        "txt", meta["title"],
        headerkit.header_rows(meta, t_, rows,
                              after_session=_directory_rows(meta, t_)),
        token_header_lines(stats, lang=options.lang),
        t_("exported"), options.app_version,
        warnings=_warn_lines((header or {}).get("warnings"),
                             lang=options.lang))  # S1 (2.22b)
    delegates = TXT
    if copies:
        delegates = copy.copy(TXT)
        delegates.attach_block = functools.partial(_txt_attach_block,
                                                   copies=copies)
        delegates.files_block = functools.partial(_txt_created_block,
                                                  copies=copies)
    renderkit.txt_turns(out, turns, t_, delegates, options=options)
    return "".join(out)


def _payload_attachment(item, copies: "dict | None") -> dict:
    """Вложение в JSON: словарь синтетического золотого случая — как
    есть, запись — прежними четырьмя полями (превью в json не идёт);
    при copies (WT24) у скопированного вложения — «copy_path»
    последним ключом (решение владельца: имя поля — «copy_path»)."""
    entry = (dict(item) if isinstance(item, dict) else
             {"name": item.name, "path": item.path, "media": item.media,
              "size": item.size})
    if copies is not None:
        note = copies.get(_att_field(item, "path"))
        if note is not None and note.status == "ok":
            entry["copy_path"] = note.rel
    return entry


def session_payload(session: sqlite3.Row, turns: list[ZcTurn], *,
                    options: ExportOptions,
                    header: dict | None = None,
                    stats: dict | None = None,
                    copies: "dict | None" = None) -> dict:
    """Структура одного диалога для JSON (и упаковки /single-file, ER-2).

    Опции — один объект ExportOptions, только по ключевому слову
    (п.1.2-б плана): tools, narration, tool_limit (all_files движок
    игнорирует). copies — таблица решений копирования файлов чата
    (WT24, 2.31b): у скопированного вложения — поле «copy_path»
    (относительный путь копии, последним ключом; содержимое файлов в
    JSON не встраивается — решение владельца); у вложения без копии
    поля нет.
    Алгоритм: «session» — meta целиком (порядок ключей
    session_meta) плюс токены статистики (р62: context_tokens,
    total_spent_tokens); 2.34b (замечание 3): в конце — числа файлов
    files_chat_copied/files_chat_unavailable (копирование включено, те
    же, что в строке «Файлы чата» шапки) и files_created (только когда
    создано моделью больше нуля); «turns» — по ходам: index (2.21b, замечание
    bug18: номера только у настоящих ходов — 1, 2, 3…; у ход-сводки null,
    ключ остаётся на своём месте; S1 2.23b: и у отменённого хода null —
    он не нумеруется и не считается); request (текст,
    ISO-время, местное время); author («system» для системных ходов,
    иначе «user»); модель-автор ответов (р50: нет поля — «LLM» при
    ответах, иначе None); признаки summary_history и compaction_before,
    строка форка; вложения как есть (р81: всегда; запись → словарь в
    порядке полей класса, словарь синтетического золотого случая — как
    есть; 2.30b (WT31): поля превью записи в JSON не идут — вложение
    как прежде четырьмя ключами); answers (текст, ISO-время, местное);
    tools (по options.tools): имя, статус, вызов, результат с обрезкой
    (options.tool_limit); narration — по options.narration; S1 (2.23b):
    у отменённого хода — «reverted»: true ПОСЛЕДНИМ ключом записи (и
    только у отменённых). 2.30b (WT31): развёрнутый свёрнутый промпт —
    в request поля unfolded_from (имена вложений, несколько — через
    запятую с пробелом) и unfolded_partial: true (в базе было только
    начало); у неразвёрнутого полей нет."""
    meta = session_meta(session, turns, header, lang=options.lang)
    # доправка 2.38rc: подписи с пределами — только для строки «Модели:»
    # md/txt (headerkit); в json их нет — модели перечислены именами
    # (models), пределы — числами у ходов
    meta.pop("model_captions", None)
    # р62 (я2): токены шапки — те же данные, что в строках md/txt
    if stats:
        for key, src in (("context_tokens", "context"),
                         ("total_spent_tokens", "total_spent")):
            value = stats.get(src)
            if value is not None:
                meta[key] = value
    # 2.34b (замечание 3): числа файлов шапки — последними ключами;
    # без копирования и созданных файлов новых ключей нет — экспорт
    # байт-в-байт прежний. files_chat_* — те же числа, что в строке
    # «Файлы чата» шапки; files_created — только когда больше нуля.
    created_n = sum(len(t.created) for t in turns)
    if copies and (meta["files_attached"] or created_n):
        totals = getattr(copies, "totals", None)
        copied, missing = totals if totals is not None \
            else copy_totals(copies)
        meta["files_chat_copied"] = copied
        meta["files_chat_unavailable"] = missing
    if created_n:
        meta["files_created"] = created_n
    payload_turns = []
    # номера только у настоящих ходов (2.21b, замечание bug18; S1 2.23b:
    # отменённые ходы не нумеруются и не считаются)
    number = 0
    for turn in turns:
        is_summary = bool(turn.summary_history)
        reverted = bool(getattr(turn, "reverted", False))  # S1 (2.23b)
        if not is_summary and not reverted:
            number += 1
        tools = []
        if options.tools:
            for tool in turn.tools:
                tools.append({
                    "name": tool.name,
                    "status": tool.status,
                    "input": tool.input,
                    "output": textfmt.clip(tool.output, options.tool_limit,
                                           options.lang),
                })
        # 2.30b (WT31): развёрнутый свёрнутый промпт — имена вложений и
        # признак неполного текста в объекте request (у неудачных записей
        # текста нет — в unfolded_from они не попадают)
        unfolded = [rec for rec in getattr(turn, "unfolded", None) or []
                    if rec.source]
        request = {
            "text": turn.request,
            "at": iso_time(turn.request_at),
            "at_local": local_time(turn.request_at),
        }
        if unfolded:
            request["unfolded_from"] = ", ".join(rec.name for rec in unfolded)
            if any(rec.partial for rec in unfolded):
                request["unfolded_partial"] = True
        item = {
            "index": None if (is_summary or reverted) else number,
            "request": request,
            # р50: автор запроса (человек/харнесс) и модели ответов
            "author": "system" if turn.system else "user",
            # 2.29b (bug29): без имени модели — надпись llm_unknown
            "model": turn.model or (t("llm_unknown", lang=options.lang)
                                    if turn.answers else None),
            # доправка 2.38rc: пределы модели ответа — числами (context_window,
            # max_output_tokens), только когда известны
            **renderkit.limits_fields(turn.model_limits),
            "summary_history": bool(turn.summary_history),
            "compaction_before": bool(turn.compaction_before),
            "fork": turn.fork_note["line"] if turn.fork_note else "",
            # р81 (п.4): вложения в json — всегда (no_files удалён);
            # 2.30b (WT31): словарь по прежним четырём полям записи —
            # превью в json не идёт (порядок ключей — часть байтов);
            # 2.31b (WT24): у скопированного вложения — «copy_path»
            # последним ключом
            "attachments": [_payload_attachment(a, copies)
                            for a in turn.attachments],
            # 2.33b (пункт Е): созданные моделью файлы — ключ только у
            # ходов с файлами (правило раздела 0 задания)
            **({"files": [
                {"name": f.name, "path": f.path,
                 "size": f.size, "tool": f.tool,
                 **({"copy_path": copies[f.path].rel}
                    if copies and f.path in copies
                    and copies[f.path].status == "ok" else {})}
                for f in turn.created]}
               if turn.created else {}),
            "answers": [
                {"text": a.text, "at": iso_time(a.at),
                 "at_local": local_time(a.at)}
                for a in turn.answers
            ],
            "tools": tools,
            "narration": turn.narration if options.narration else [],
        }
        if reverted:
            # S1 (2.23b): признак отменённого хода — последним ключом
            item["reverted"] = True
        payload_turns.append(item)
    return {"session": meta, "turns": payload_turns}


def render_json(session: sqlite3.Row, turns: list[ZcTurn], *,
                options: ExportOptions,
                header: dict | None = None,
                stats: dict | None = None,
                copies: "dict | None" = None) -> str:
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


# ------------------------------------------------------------- экспорт

def render_body(session: sqlite3.Row, turns: list[ZcTurn],
                options: ExportOptions,
                header: dict | None = None,
                stats: dict | None = None,
                copies: "dict | None" = None) -> str:
    # р81 (п.4): параметр with_files убран — файловые блоки всегда
    """Текст одного чата по формату из options — без подписи экспортёра внизу.

    Алгоритм: json — render_json, txt — render_text, остальное (md) —
    render_markdown; объект опций уходит в рендер целиком (п.1.2).
    copies — таблица решений копирования файлов чата (WT24, 2.31b).
    Параметр файловых блоков (with_files) убран в р81 (п.4):
    блоки файлов есть всегда.
    """
    if options.fmt == "json":
        return render_json(session, turns, options=options, header=header,
                           stats=stats, copies=copies)
    if options.fmt == "txt":
        return render_text(session, turns, options=options, header=header,
                           stats=stats, copies=copies)
    return render_markdown(session, turns, options=options, header=header,
                           stats=stats, copies=copies)


def export_one(con: sqlite3.Connection, session: sqlite3.Row,
               out_path: Path, *,
               options: ExportOptions, header: dict | None = None,
               stop: "threading.Event | None" = None
               ) -> tuple[Path, int]:
    """Один чат ZCode — в один файл (md, txt, json; 2.24b — и html).

    Опции — один объект ExportOptions, только по ключевому слову
    (п.1.2-б плана).

    Алгоритм:
    1) заметка о форке (fork_note_info — приходит в строке сессии после
       with_fork_tag) и признак «копия контекста» (_is_context_copy: selchat
       и workflow_child — р60 я7, р64 E5b);
    2) ходы чата (build_turns): «актуальный контекст» — из options
       (context_view, р43), копия контекста — из признака шага 1;
    3) WT24 (2.31b): флажок copy_files — вложения пользователя чата
       копируются в папку «<имя файла>.files» рядом (copy_attachments;
       пустая папка не создаётся), таблица решений уходит в рендер;
    4) токены шапки (token_stats_zc, р62);
    5) текст по формату — render_body; для txt и md — футер экспортёра
       (р60, я1), json — без него (подпись там — объект «exporter»);
    6) записать файл (filekit.write_export: BOM по формату и флажку, при
       занятом имени — суффикс « (1)», ER-5); 2.30b (WT28): перед записью —
       проверка остановки (adapter.check_stop, ступень 1): событие stop
       поднято — ExportStopped, файл не начат.
    Пустой чат (все ходы отфильтрованы) — не ошибка: файл с одной шапкой
    (р60, я7). Возвращает фактический путь и число ходов. stop — событие
    остановки от job_runner (адаптер передаёт self._stop_event); None —
    остановки нет, как у всех вызывающих вне job_runner.
    """
    note = None
    if "fork_note_info" in session.keys():
        note = session["fork_note_info"]
    # р60 (я7): selchat — копия контекста главного чата (не «Вы»)
    is_copy = _is_context_copy(session)  # р60 я7 + р64 E5b (wfchld)
    # S1 (2.22b): предупреждения чтения этого чата — в живой список
    # header["warnings"] (заведён в _pick_chat со схемой/индексом)
    turns = build_turns(con, session["id"], note,
                        ctx_mode=options.context_view,
                        context_copy=is_copy, lang=options.lang,
                        warnings=(header or {}).get("warnings"))
    # WT24 (2.31b): копирование файлов чата — ДО рендера (строкам
    # вложений нужны пути копий). Имя файла освобождается заранее:
    # папка копий — по ИТОГОВОМУ имени файла («<stem>.files»), у html
    # имя и так освобождается до конвертации. Флажок выключен — ни
    # папки, ни отличий в файле (дефолтный вывод не меняется).
    copies = None
    if options.copy_files:
        out_path = filekit.unique_path(out_path)
        copies = copy_attachments(
            session, turns,
            out_path.parent / (out_path.stem + ".files"),
            viewer=html_export.viewer_page if options.fmt == "html"
            else None,
            warnings=(header or {}).get("warnings"),
            series_key=f"zc:{session['id']}")
    # р60 (я7): пустой чат (все ходы отфильтрованы чекбоксами) — файл
    # с одной шапкой, БЕЗ ошибки; р60 (я1): футер экспортёра;
    # р62 (я2): токены шапки
    stats = token_stats_zc(con, session["id"]).get(session["id"])
    body = render_body(session, turns, options, header, stats, copies)
    if options.fmt == "html":
        # WT4 этап 2 (2.24b): HTML из готового Markdown — тот же текст,
        # что экспорт MD с теми же опциями (футер «md»-стиля), затем
        # конвертация; title — ИТОГОВОЕ имя файла без расширения
        # (заголовок вкладки; браузер так же называет PDF), поэтому
        # занятое имя освобождается ДО конвертации (суффикс « (1)»
        # попадает и в title; повторный вызов в write_export имя не
        # меняет — оно уже свободно)
        body += headerkit.exporter_footer("md", options.app_version)
        out_path = filekit.unique_path(out_path)
        body = html_export.convert(body, title=out_path.stem,
                                   lang=options.lang)
    elif options.fmt != "json":
        body += headerkit.exporter_footer(options.fmt, options.app_version)
    # 2.30b (WT28): ступень 1 остановки — до записи файла; файл не начат
    adapter.check_stop(stop)
    path = filekit.write_export(out_path, body, options.fmt, options.bom)
    return path, len(turns)


def export_single_file(con: sqlite3.Connection, sessions: list,
                       out_dir: Path, options: ExportOptions,
                       selected: bool = False,
                       project_of: Callable[[sqlite3.Row], str]
                       | None = None,
                       warnings_src: list | None = None,
                       stop: "threading.Event | None" = None) -> dict:
    """ER-2: диалоги в ОДИН файл данного формата (пустые чаты попадают
    в пак с шапкой — р64; прежде пропускались).

    Я5: между диалогами — двойной разделитель на соседних строках; перед
    каждым диалогом — строка «Новый диалог <проект\\файл>» (Я6).
    selected=True — в файле заголовок «Выбранные диалоги» (раунд 20).
    project_of(session) — резолвер имени проекта (раунд 29); None —
    по директории (project_subdir).
    S1 (2.22b): warnings_src — предупреждения схемы/индекса этой базы
    (адаптер отдаёт свой список); найденное при чтении пака дописывается
    в локальный список и попадает в пак целиком: json — поле «warnings»
    в конце записи верхнего уровня; md — строки «⚠ …» после заголовка
    пака; txt — в начале файла. Шапки чатов внутри пака предупреждений
    не повторяют («найденное — в шапку того экспорта, где встретилось»:
    экспорт здесь — пак).
    2.30b (WT28): stop — событие остановки от job_runner (адаптер
    передаёт self._stop_event); None — остановки нет. Проверка
    (adapter.check_stop, ступень 1) стоит после каждого чата и перед
    каждой записью (файл чата и супероглавление HTML-пака, итоговый пак):
    событие поднято — ExportStopped, файл не начат.

    Алгоритм: имя «ZC-ALL-<дата обновления первого чата>.<формат>»
    (unique_path); json: по чату — ходы и payload (session_payload с
    шапкой от движка: harness/version/project/chat_type), объект
    «exported_at» + «sessions» + «exporter»; txt/md: перед каждым
    чатом метка «Новый диалог <проект\\файл>» (проект через
    safe_filename), затем render_text / render_markdown чата; чаты
    разделяются (txt — два ряда «=»×60, md — «---» на соседних
    строках) под заголовком «# Все|Выбранные диалоги (N)» — общая
    сборка renderkit.pack_json / pack_text (фаза D); в конце —
    футер экспортёра; запись filekit.write_export (свободное имя ER-5,
    BOM по формату — filekit.use_bom).
    """
    # 2.29b (bug29): строка форка — на языке пака: источник пака
    # (_pack_source) языка не знает, заметка несёт сведения строки
    for s in sessions:
        note = s.get("fork_note_info") if isinstance(s, dict) else None
        if note and "parent" in note:
            note["line"] = fork_line(note, options.lang)
    out_dir.mkdir(parents=True, exist_ok=True)
    day = filekit.file_date_ms(sessions[0]["time_updated"]) if sessions else "0000-00-00"
    # WT24 (2.31b): папка копий одна на пак — «<имя пака>.files» рядом
    # с файлом пака (решение владельца, вариант 1), в ней подпапка
    # каждого чата (имя — как у файла чата); имя пака освобождается
    # заранее (ER-5), чтобы ствол совпадал с папкой копий
    path = filekit.unique_path(out_dir / f"ZC-ALL-{day}.{options.fmt}")
    pack_copies: Path | None = (out_dir / (path.stem + ".files")
                                if options.copy_files else None)
    total = 0
    packed = 0
    # S1 (2.22b): предупреждения пака — схема/индекс + всё, что встретится
    # при чтении чатов пака; шапки чатов внутри пака их не повторяют
    local: list = list(warnings_src or ())
    if options.fmt == "html":
        # WT4 этап 2 (2.24b): «все чаты в один файл» для HTML — папка с
        # файлами чатов пака (без подпапок проектов) и рядом файл
        # «<имя папки>.html» — супероглавление (решение владельца).
        # Файл чата — тот же текст, что экспорт MD с теми же опциями,
        # затем конвертация; предупреждения пака собираются, но шапки
        # файлов их не повторяют — как в паке
        folder = filekit.unique_path(out_dir / f"ZC-ALL-{day}")
        folder.mkdir(parents=True, exist_ok=True)
        if pack_copies is None:  # WT24: папка копий — «<имя пака>.files»
            pack_copies = out_dir / (folder.name + ".files")
        used: set[str] = set()
        chats: list[tuple[str, str, list]] = []
        for session in sessions:
            adapter.check_stop(stop)  # 2.30b (WT28): чат сделан
            note = session.get("fork_note_info") if isinstance(session, dict) else None
            turns = build_turns(con, session["id"], note,
                                ctx_mode=options.context_view,
                                context_copy=_is_context_copy(session),
                                lang=options.lang, warnings=local)
            # р64 (E4): пустые чаты тоже попадают в папку (файл с шапкой)
            total += len(turns)
            packed += 1
            adapter.report_pack(packed, len(sessions))
            raw_sub = (project_of(session) if project_of
                       else project_subdir(session))
            chat_header = {"harness": "ZCode",
                           "version": session_version(con, session["id"],
                                                      warnings=local),
                           "project": raw_sub,
                           "chat_type": chat_type_of(session,
                                                     warnings=local)}
            chat_stats = token_stats_zc(con, session["id"]).get(session["id"])
            name = build_filename(session, "html", used)
            # WT24 (2.31b): копии чата — подпапка по имени его файла в
            # папке пака; путь к копии решается из файла чата — «../»
            copies = None
            chat_path = folder / name
            if options.copy_files:
                chat_path = filekit.unique_path(chat_path)
                copies = copy_attachments(
                    session, turns, pack_copies,
                    viewer=html_export.viewer_page,
                    rel_prefix="..", subfolder=chat_path.stem,
                    warnings=local, series_key=f"zc:{session['id']}")
            body = render_body(session, turns, options, chat_header,
                               chat_stats, copies)
            body += headerkit.exporter_footer("md", options.app_version)
            adapter.check_stop(stop)  # 2.30b (WT28): до записи
            file_path = filekit.write_export(
                chat_path,
                html_export.convert(body, title=Path(name).stem,
                                    lang=options.lang),
                "html", options.bom)
            chats.append((file_path.name, session["title"] or "",
                          html_export.turn_entries(body,
                                                   lang=options.lang)))
        translate = lambda key, **kw: t(key, lang=options.lang, **kw)  # noqa: E731
        warns = [labels.warning_text(item, translate)
                 for item in labels.dedupe_warnings(local)]
        pack_label = (t("selected_chats", lang=options.lang) if selected
                      else t("all_chats", lang=options.lang))
        # имя супероглавления освобождается ДО конвертации: title —
        # итоговое имя файла (как у файлов чатов)
        super_path = filekit.unique_path(out_dir / f"{folder.name}.html")
        super_doc = html_export.convert_pack(
            super_path.stem, pack_label=f"{pack_label} ({packed})",
            warns=warns, chats=chats, lang=options.lang,
            folder_name=folder.name)
        adapter.check_stop(stop)  # 2.30b (WT28): до записи
        path = filekit.write_export(super_path, super_doc, "html",
                                    options.bom)
        return {"path": str(path.resolve()), "sessions": packed,
                "requests": total}
    if options.fmt == "json":
        items = []
        for session in sessions:
            adapter.check_stop(stop)  # 2.30b (WT28): чат сделан
            note = session.get("fork_note_info") if isinstance(session, dict) else None
            turns = build_turns(con, session["id"], note,
                                ctx_mode=options.context_view,
                                context_copy=_is_context_copy(session),
                                lang=options.lang, warnings=local)
            # р64 (E4): пустые чаты тоже попадают в пак (шапка)
            total += len(turns)
            packed += 1
            adapter.report_pack(packed, len(sessions))
            header = {"harness": "ZCode",
                      "version": session_version(con, session["id"],
                                                 warnings=local),
                      "project": (project_of(session) if project_of
                                  else project_subdir(session)),
                      "chat_type": chat_type_of(session,
                                                warnings=local)}  # р63 (я3)
            # WT24 (2.31b): копии чата — подпапка по имени его файла
            copies = None
            if options.copy_files:
                copies = copy_attachments(
                    session, turns, pack_copies,
                    subfolder=Path(build_filename(
                        session, options.fmt)).stem,
                    warnings=local, series_key=f"zc:{session['id']}")
            items.append(session_payload(session, turns, options=options,
                                         header=header,
                                         stats=token_stats_zc(con, session["id"]).get(  # р62
                                             session["id"]),
                                         copies=copies))
        translate = lambda key, **kw: t(key, lang=options.lang, **kw)  # noqa: E731
        warns = [labels.warning_text(item, translate)
                 for item in labels.dedupe_warnings(local)]
        body = renderkit.pack_json(items, options.app_version,
                                   warnings=warns or None)  # фаза D
    else:
        chunks = []
        for session in sessions:
            adapter.check_stop(stop)  # 2.30b (WT28): чат сделан
            note = session.get("fork_note_info") if isinstance(session, dict) else None
            turns = build_turns(con, session["id"], note,
                                ctx_mode=options.context_view,
                                context_copy=_is_context_copy(session),
                                lang=options.lang, warnings=local)
            # р64 (E4): пустые чаты тоже попадают в пак (шапка)
            total += len(turns)
            packed += 1
            adapter.report_pack(packed, len(sessions))
            name = build_filename(session, options.fmt)
            # раунд 29: имя проекта — из tasks-index (если резолвер передан)
            raw_sub = (project_of(session) if project_of
                       else project_subdir(session))
            sub = filekit.safe_filename(raw_sub) if raw_sub else ""
            rel = f"{sub}\\{name}" if sub else name
            header = t("new_dialog", lang=options.lang, path=rel) + "\n\n"
            chat_header = {"harness": "ZCode",
                           "version": session_version(con, session["id"],
                                                      warnings=local),
                           "project": raw_sub,
                           "chat_type": chat_type_of(session,
                                                     warnings=local)}  # р63 (я3)
            chat_stats = token_stats_zc(con, session["id"]).get(  # р62 (я2)
                session["id"])
            # WT24 (2.31b): копии чата — подпапка по имени его файла
            copies = None
            if options.copy_files:
                copies = copy_attachments(
                    session, turns, pack_copies,
                    subfolder=Path(name).stem,
                    warnings=local, series_key=f"zc:{session['id']}")
            if options.fmt == "txt":
                chunks.append(header + render_text(session, turns,
                                                   options=options,
                                                   header=chat_header,
                                                   stats=chat_stats,
                                                   copies=copies))
            else:
                chunks.append(header + render_markdown(session, turns,
                                                       options=options,
                                                       header=chat_header,
                                                       stats=chat_stats,
                                                       copies=copies))
        # сборка и подпись набора — общие (renderkit.pack_text, фаза D)
        label = (t("selected_chats", lang=options.lang) if selected
                 else t("all_chats", lang=options.lang))
        body = renderkit.pack_text(chunks, options.fmt, label,
                                   options.app_version,
                                   warnings=_warn_lines(
                                       local, lang=options.lang))  # S1
    # ER-5: свободное имя и BOM по формату и флажку — filekit.write_export
    adapter.check_stop(stop)  # 2.30b (WT28): до записи пака
    path = filekit.write_export(path, body, options.fmt, options.bom)
    return {"path": str(path.resolve()), "sessions": packed, "requests": total}


# ------------------------------------------------------------- адаптер

class ZCodeAdapter(BaseAdapter):
    """Режим «Zcode Chats»: db.sqlite (таблицы session/message/part).

    Временная копия заблокированной базы (если создавалась) удаляется
    в close(). Язык подписей задаётся на вызов (ExportOptions.lang).
    Всё, что у движков одинаково, — в adapter.BaseAdapter (фаза E):
    открытие и закрытие базы, каркас экспорта чата, выборка чатов пака.
    Движок даёт своё: чтение базы (list_chats, _connect), поиск чата и его
    шапку (_pick_chat), запись файла (_export_one) и сборку пака
    (_pack_source, _export_pack).
    """

    # Надписи движка: общий код базы (adapter.BaseAdapter) зовёт их через self.t
    t = staticmethod(t)

    def _connect(self, db: Path, *, lang: str = "1") -> sqlite3.Connection:
        """Соединение с базой ZCode: connect_ro — только чтение, проверка
        таблицы session; если база занята приложением — чтение временной
        копии.

        Алгоритм: получить от connect_ro соединение и папку копии (None —
        читаем сам файл); папка есть — запомнить её в _tmp_dirs: уберёт
        close() базы. S1 (2.22b): сразу — одна сверка «тихих мест»
        (schema_warnings): таблица model_usage и её колонки, колонки
        time_deleted/time_archived/version сессии — предупреждения в
        self.warnings (паспорт, раздел 6). Таблицы session_purge в
        сверке нет: её нет даже в нормальных базах обеих проверенных
        версий (снимки db-2.00 и db-pre-2026-11-28) — отсутствие
        обычное дело, предупреждало бы ложно (пурж-флаг и так даёт
        запасной запрос)."""
        con, tmp = connect_ro(db, lang=lang)
        if tmp is not None:
            self._tmp_dirs.append(tmp)
        self.warnings.extend(schema_warnings(con, {
            "model_usage": ["session_id", "query_source", "input_tokens",
                            "output_tokens", "started_at",
                            "provider_total_tokens", "computed_total_tokens",
                            "model_id", "assistant_message_id", "variant",
                            "agent", "duration_ms"],
            "session": ["time_deleted", "time_archived", "version"],
        }))
        return con

    def list_chats(self, con: sqlite3.Connection,
                   index_db: str | None = None, *,
                   lang: str = "1") -> list[dict]:
        # раунд 29/31: имена проектов — из индекса (путь — «SQL база 2»);
        # раунд 37: скрытость/метка «Тип»; раунд 40: суффиксы форков;
        # раунд 41: архив UI ZCode — tasks.archived из 2-й базы
        """Список чатов ZCode для таблицы GUI.

        Алгоритм:
        1) индекс проектов (load_project_index по 2-й базе tasks-index): сессии-
           автоматы, архивные и удалённые id (раунды 29/31, 37, 41, 48);
        2) сессии (load_sessions — без внутренних subagent_child), карта форков
           (fork_map — суффиксы « frk1») и контекст в токенах (usage_tokens —
           model_usage, р43);
        3) для каждой сессии: метка «Тип» и скрытость (session_state), проект
           (project_for), даты — ISO и местные, число запросов (count_requests),
           токен-контекст последнего основного хода (bug17 — то же число, что
           в строке «Контекст чата» шапки);
        4) форк: к названию добавляется суффикс, в строку попадает fork_note_info
           (раунд 40 — суффикс везде, решение владельца).
        Ключ directory (каталог сессии) есть только у ZCode.
        S1 (2.22b): предупреждения базы и индекса собираются в
        self.warnings (показ в строке состояния списка)."""
        info = load_project_index(index_db, warnings=self.warnings)
        auto_ids = info.get("auto_sessions") or frozenset()
        archived_ids = info.get("archived_ids") or frozenset()
        deleted_ids = info.get("deleted_ids") or frozenset()  # р48
        session_rows = load_sessions(con)
        fmap = fork_map(con, session_rows, lang=lang)
        usage = usage_tokens(con)  # р43/bug17: контекст последнего main_turn
        rows = []
        for s in session_rows:
            label, hidden = session_state(s, auto_ids, archived_ids,
                                          deleted_ids,
                                          warnings=self.warnings)
            row = {
                "id": s["id"],
                "title": s["title"] or "",
                "directory": s["directory"] or "",
                # раунд 24/29/39: проект — прямая связь/корни/tasks-index
                "project": project_for(s, info),
                # раунд 37: скрытые чаты (видны только с чекбоксом) и метка
                "hidden": hidden,
                "type": label,
                "created_at": iso_time(s["time_created"]),
                "updated_at": iso_time(s["time_updated"]),
                "created_local": local_time(s["time_created"]),
                "updated_local": local_time(s["time_updated"]),
                "requests": count_requests(con, s["id"]),
                # р43 (A)/bug17: вход + выход последнего основного хода
                "tokens": usage.get(s["id"]),
            }
            note = fmap.get(s["id"])
            if note:
                # раунд 40: суффикс форка ВЕЗДЕ (решение владельца)
                row["title"] = row["title"] + note["tag"]
                row["fork_note_info"] = note
            rows.append(row)
        return rows

    # Имя файла чата движка: база собирает из него путь (sub/имя)
    build_filename = staticmethod(build_filename)

    def _pick_chat(self, con: sqlite3.Connection, chat_id: str,
                   index_db: str | None, *, lang: str) -> tuple:
        """Найти чат ZCode и то, что нужно для его файла.

        Алгоритм:
        1) индекс проектов (load_project_index по 2-й базе tasks-index) и
           все сессии (load_sessions);
        2) сессия — pick_session по запросу (нет или подходит несколько —
           AdapterError), затем заметка о форке: with_fork_tag + fork_map —
           суффикс названия и fork_note_info (раунд 40);
        3) проект чата — project_for: прямая связь, корни каталога,
           tasks-index (раунды 24/29/39);
        4) шапка чата: харнесс ZCode, версия сессии (session_version —
           отдельный защищённый запрос, р51), проект, тип чата
           (chat_type_of, р63 я3).
        Возвращает (сессия, проект, шапка). S1 (2.22b): шапка несёт
        «warnings» — живой список предупреждений этого экспорта (снимок
        схемы/индекса адаптера; найденное при чтении чата допишут
        build_turns/session_version/chat_type_of)."""
        local: list = list(self.warnings)
        info = load_project_index(index_db, warnings=local)
        session_rows = load_sessions(con)
        session = with_fork_tag(
            adapter.pick_session(session_rows, chat_id, t, "id", True,
                                 lang=lang),
            fork_map(con, session_rows, lang=lang))
        raw_sub = project_for(session, info)
        header = {"harness": "ZCode",
                  "version": session_version(con, session["id"],
                                             warnings=local),
                  "project": raw_sub,
                  "chat_type": chat_type_of(session, info, warnings=local),
                  "warnings": local}
        return session, raw_sub, header

    def _export_one(self, con: sqlite3.Connection, session: sqlite3.Row,
                    out_path: Path, options: ExportOptions,
                    header: dict) -> tuple:
        """Рендер и запись файла чата — export_one движка (объект опций
        передаётся целиком, п.1.2 плана). 2.30b (WT28): вниз уходит и
        событие остановки адаптера (self._stop_event) — им движок
        проверяет остановку перед записью файла."""
        return export_one(con, session, out_path, options=options,
                          header=header, stop=self._stop_event)

    _id_key = "id"  # ключ id сессии в строках load_sessions

    def _pack_source(self, con: sqlite3.Connection, index_db: str | None,
                     include_hidden: bool) -> tuple:
        """Сессии пака и индекс проектов (контекст сборки).

        Алгоритм:
        1) индекс (load_project_index по 2-й базе): сессии-автоматы,
           архивные и удалённые id (раунды 29/31, 37, 41, 48);
        2) все сессии (load_sessions) с заметками о форках (with_fork_tag
           по fork_map);
        3) без include_hidden убрать скрытые — del/arch/wfchld/selchat
           (is_hidden; bug16, 2.19b: «auto» — не скрытый, входит в пак):
           по умолчанию они исключены, как в таблице GUI.
        S1 (2.22b): предупреждения индекса и task_type — в self.warnings
        (пак соберёт их через warnings_src)."""
        info = load_project_index(index_db, warnings=self.warnings)
        auto_ids = info.get("auto_sessions") or frozenset()
        archived_ids = info.get("archived_ids") or frozenset()
        deleted_ids = info.get("deleted_ids") or frozenset()  # р48
        sessions = load_sessions(con)
        # 2.29b (bug29): языка у источника пака нет — строка форка
        # кладётся запасного номера, export_single_file перекладывает
        # её на языке пака (options.lang) по сведениям заметки
        fmap = fork_map(con, sessions, lang=labels.FALLBACK_LANG)
        sessions = [with_fork_tag(s, fmap) for s in sessions]
        if not include_hidden:
            sessions = [s for s in sessions
                        if not is_hidden(s, auto_ids, archived_ids,
                                         deleted_ids,
                                         warnings=self.warnings)]
        return sessions, info

    def _export_pack(self, con: sqlite3.Connection, sessions: list,
                     out_dir: Path, options: ExportOptions, selected: bool,
                     info: dict) -> dict:
        """Собрать и записать пак ZCode — export_single_file движка
        (алгоритм — в её докстринге); имя проекта каждого чата — по
        индексу (project_for). S1 (2.22b): предупреждения базы —
        warnings_src пака. 2.30b (WT28): вниз уходит и событие остановки
        адаптера (self._stop_event) — сборка пака проверяет его после
        каждого чата и перед записью."""
        return export_single_file(con, sessions, out_dir, options, selected,
                                  project_of=lambda s: project_for(s, info),
                                  warnings_src=self.warnings,
                                  stop=self._stop_event)

"""Надписи экспортируемых файлов — общий источник для двух движков (раунд
2.06b, фаза F; REFACTOR_PLAN.md, §3).

Надписи внутри файлов экспорта — шапка чата, подписи ходов и
инструментов, заголовки паков, ошибки адаптеров — лежат здесь в одном
месте. Движок собирает из них свою таблицу LABELS, {язык: {ключ: текст}},
и читает её функцией t своего модуля — обёрткой к text.

Как разложено (по коду 2.05b; это и есть таблица различий движков):
- COMMON — общие ключи: оба движка пишут одно и то же (33 ключа;
  2.24b: + toc_title для формата HTML — ключ в конце порядка ключей
  обоих движков, его печатает конвертер backend/html_export.py;
  2.29b: + toc_new_tab — подпись флажка ссылок супер-оглавления, там же);
- OWN — своё для движка (namespace по имени движка): специфичные ключи и
  общие с разными текстами — у AutoClaw 15, у ZCode 22
  (2.23b: + turn_cancelled; 2.29b: + флажок/запасные названия, строка
  форка и «файл» у ZCode — bug29);
- ORDER — порядок ключей в таблице каждого движка. Для кода порядок
  ничего не значит (text ищет по ключу), но он оставлен прежним: так
  таблицы движков сравнимы с golden_206b.json целиком.

Язык здесь — параметр text, а не состояние модуля: глобальной LANG у
движков нет с 2.17b — язык передаётся обязательным параметром (lang=…)
во все надписи и функции движков. С 2.27b (WT20) язык — НОМЕР языкового
файла («1»/«2»/«3»); незнакомый номер даёт номер 1. Оперативные таблицы
(заданы окном после чтения lang.N) имеют приоритет над встроенными.
С надписями окна (frontend/i18n) этот модуль не смешивается — решение
владельца (план, §8, п.2; действует до WT20 — теперь хранилища по-прежнему
раздельны, но файл один: ключи exp_* в lang.N). Единицы размера файла
(unit_b/unit_kb/unit_mb) переехали сюда в 2.21b — прежде они были вшиты
в format_size AutoClaw и лежали в OWN["zcode"].

Доказательство неизменности: golden_206b.json (снят с кода 2.05b, до
этого модуля; переснимать нельзя) и проверки test_structure.py —
check_labels_golden, check_labels_common, check_label_keys.
"""

from __future__ import annotations

# Языки экспорта — НОМЕРА языковых файлов lang.N (WT20, 2.27b): движкам
# язык передаётся номером, имена ru/en/zh в логике не участвуют. Номер 1 —
# запасной ТОЛЬКО для случая «номер языка неизвестен» (не файл и не 1–3);
# недостающую в загруженном файле надпись заменяет встроенный английский
# (номер 2): таблицы номера с английским запасом недостающих ключей
# собирает окно (frontend/i18n.py, _set_engine_tables) — 2.30b (языковые
# файлы), решение владельца 09.12.2026, правило постоянное.
LANGS = ("1", "2", "3")
FALLBACK_LANG = "1"

# Внутренние таблицы COMMON/OWN хранят тексты по именам ru/en/zh —
# при сборке таблиц номера переводятся в номера файлов (1/2/3).
_NUM_OF_NAME = {"ru": "1", "en": "2", "zh": "3"}

# Оперативные таблицы номера (5.4): их задаёт окно после чтения языковых
# файлов (labels.set_runtime_tables в i18n.refresh); без них движки читают
# встроенные таблицы (LABELS движка — for_engine). Подмена одной ссылки —
# атомарна: экспорт идёт в рабочем потоке.
_RUNTIME: dict[str, dict[str, str]] | None = None


def set_runtime_tables(tables: dict[str, dict[str, str]] | None) -> None:
    """Задать оперативные таблицы надписей по номерам языка: {номер:
    {ключ: текст}} — окна (frontend/i18n.py, refresh) после чтения
    файлов lang.N; None — вернуться к встроенному запасу."""
    global _RUNTIME
    _RUNTIME = tables


def _rows_of(table: dict[str, dict[str, str]] | None,
             lang: str) -> dict[str, str]:
    """Таблица строк номера: оперативная, если задана, иначе переданная
    (встроенная); номера нет (или пусто) — запасной номер 1."""
    source = _RUNTIME if _RUNTIME is not None else table
    return source.get(lang) or source[FALLBACK_LANG]


COMMON = {

# --- шапка чата: поля «Надпись: значение» (сборка — headerkit.header_rows)
    "session": {"ru": "Сессия", "en": "Session", "zh": "会话"},
    "created": {"ru": "Создана", "en": "Created", "zh": "创建时间"},
    "updated": {"ru": "Обновлена", "en": "Updated", "zh": "更新时间"},
    "messages": {"ru": "Сообщений", "en": "Messages", "zh": "消息"},
    "project": {"ru": "Проект", "en": "Project", "zh": "项目"},
    "chat": {"ru": "Чат", "en": "Chat", "zh": "对话"},
    "models": {"ru": "Модели", "en": "Models", "zh": "模型"},

# «—» на месте отсутствующих данных (р63, я3); «Экспорт:» — дата в шапке
    "none": {"ru": "—", "en": "—", "zh": "—"},
    "exported": {"ru": "Экспорт", "en": "Exported", "zh": "导出时间"},

# --- подписи автора хода; «LLM» — модель ответа неизвестна (р50, п.2)
    "you": {"ru": "Вы", "en": "You", "zh": "你"},
    "llm_unknown": {"ru": "LLM", "en": "LLM", "zh": "LLM"},

# --- вложения и инструменты. {size} в truncated — размер текста:
# у AutoClaw human_size, у ZCode clip; размер — надпись chars_size
# (bug13, 2.14b). empty_request — ход без текста запроса.
    "attached": {"ru": "📎 Вложено:", "en": "📎 Attached:", "zh": "📎 附件："},
    "tools": {"ru": "Инструменты", "en": "Tools", "zh": "工具调用"},
    "call": {"ru": "Вызов", "en": "Call", "zh": "调用"},
    "result": {"ru": "Результат", "en": "Result", "zh": "结果"},
    "truncated": {
        "ru": "… (обрезано, всего {size})",
        "en": "… (truncated, {size} total)",
        "zh": "…（已截断，共 {size}）",
    },
    "chars_size": {
        "ru": "{n} симв.",
        "en": "{n} chars",
        "zh": "{n} 个字符",
    },
# --- единицы размера файла: unit_b и unit_kb переехали из OWN["zcode"],
# unit_mb добавлен (2.21b) — раньше у AutoClaw они были вшиты в format_size
    "unit_b": {"ru": "Б", "en": "B", "zh": "B"},
    "unit_kb": {"ru": "КБ", "en": "KB", "zh": "KB"},
    "unit_mb": {"ru": "МБ", "en": "MB", "zh": "MB"},
    "empty_request": {"ru": "[пустой запрос]", "en": "[empty request]", "zh": "[空请求]"},

# --- служебные вставки ZCode в ответе (карточка 2 копилки, 2.19b):
# краткие строки вместо дословных вставок, когда флажок «Добавлять
# вызов инструментов» сброшен; {n} — число вставок в серии, {p} — путь
    "code_comments": {
        "ru": "Комментарии к коду ({n}):",
        "en": "Code comments ({n}):",
        "zh": "代码注释（{n}）：",
    },
    "file_ref": {"ru": "Файл: {p}", "en": "File: {p}", "zh": "文件：{p}"},
    "visual_block": {
        "ru": "Интерактивный блок: {p}",
        "en": "Interactive block: {p}",
        "zh": "交互式块：{p}",
    },

# --- заголовки строк токенов; сами строки считают движки — форматы
# разные по решениям владельца (р62 — AutoClaw, р81 — ZCode)
    "h_context": {"ru": "Контекст чата", "en": "Chat context", "zh": "聊天上下文"},
    "h_compact": {"ru": "Автосжатие при", "en": "Auto-compact at", "zh": "自动压缩于"},
    "h_spent": {"ru": "Всего израсходовано", "en": "Total spent", "zh": "总消耗"},

# --- пак «в один файл» и ошибки адаптеров (подстановки — в фигурных
# скобках); err_no_sessions, err_ambiguous и err_not_found — и в выборе чата
    "new_dialog": {
        "ru": "Новый диалог {path}",
        "en": "New conversation {path}",
        "zh": "新对话 {path}",
    },
    "err_db_missing": {
        "ru": "Файл базы не найден: {p}",
        "en": "Database file not found: {p}",
        "zh": "找不到数据库文件：{p}",
    },
    "err_no_sessions": {
        "ru": "В базе нет ни одного диалога.",
        "en": "No conversations found in the database.",
        "zh": "数据库中没有对话。",
    },
    "err_ambiguous": {
        "ru": "Подходит несколько диалогов, уточните:\n{lines}",
        "en": "Several conversations match, please specify:\n{lines}",
        "zh": "匹配到多个对话，请明确指定：\n{lines}",
    },
    "err_not_found": {
        "ru": "Диалог не найден: {needle}",
        "en": "Conversation not found: {needle}",
        "zh": "找不到对话：{needle}",
    },

# --- «тихие места» паспорта данных (S1, 2.22b): предупреждение вместо
# молчания; тексты утверждены владельцем 29.11.2026 (оба движка);
# {name} — таблица или колонка, {table} — таблица колонки, {kind} —
# незнакомый тип части / значение task_type / запись neutral_session_entries
    "warn_no_table": {
        "ru": "В базе нет таблицы “{name}” — возможно, приложение обновилось",
        "en": "Table “{name}” is missing from the database — the application may have been updated",
        "zh": "数据库里没有表“{name}”——应用可能已更新",
    },
    "warn_no_column": {
        "ru": "В таблице “{table}” нет колонки “{name}” — возможно, приложение обновилось",
        "en": "Column “{name}” is missing from table “{table}” — the application may have been updated",
        "zh": "表“{table}”里没有列“{name}”——应用可能已更新",
    },
    "warn_unknown_kind": {
        "ru": "В базе встретился незнакомый тип “{kind}” — возможно, приложение обновилось",
        "en": "Unknown type “{kind}” found in the database — the application may have been updated",
        "zh": "数据库里遇到不认识的类型“{kind}”——应用可能已更新",
    },
    "warn_index_unreadable": {
        "ru": "Индекс задач ZCode не читается — имена проектов взяты из пути к папке; возможно, приложение обновилось",
        "en": "The ZCode task index cannot be read — project names are taken from the folder path; the application may have been updated",
        "zh": "ZCode 任务索引读不了——项目名取自文件夹路径；应用可能已更新",
    },
    # 2.33b (bug66, решение владельца 12.12.2026 — «Я6»): подробные строки
    # о непрочитанных файлах из шапки убраны («в шапке будем писать только
    # то, что файл недоступен… все экспорты будут выглядеть совершенно
    # одинаково»); надпись warn_file_unread удалена. О недоступности
    # говорит пометка «файл недоступен» у строки вложения.

# --- формат HTML (WT4, 2.24b): заголовок оглавления в файле .html;
# конвертер берёт её common(key, lang) — язык экспорта, запасной —
# номер 1 (2.30b, bug30: с 2.27b запасной — номер 1, не «ru»)
    "toc_title": {"ru": "Содержание", "en": "Contents", "zh": "目录"},

# --- супер-оглавление пака HTML (WT25, 2.29b): подпись флажка
# «Открывать ссылки в новой вкладке»; текст утверждён владельцем
# 04.12.2026; печатает конвертер (common(key, lang))
    "toc_new_tab": {
        "ru": "Открывать ссылки в новой вкладке",
        "en": "Open links in a new tab",
        "zh": "在新标签页中打开链接",
    },

# --- копирование файлов чата в папку chat_name.files (WT24, 2.31b):
# пометки у строки вложения, когда копии нет, и поле шапки с итогом;
# русские тексты — слова владельца из плана шага 6 дословно
    "chat_files_line": {"ru": "Файлы чата", "en": "Chat files", "zh": "对话文件"},
    # 2.33b (bug66): строки «скопировано ранее — {folder}» больше нет —
    # во всех форматах серии печатаются числа первого копирования
    "file_missing": {"ru": "файл недоступен", "en": "file unavailable",
                     "zh": "文件不可用"},
    "file_too_large": {
        "ru": "файл пропущен: он больше 10МБ",
        "en": "file skipped: it is larger than 10 MB",
        "zh": "文件已跳过：大于 10MB",
    },

}


# Своё для движка. Пять ключей общие с другим движком, но тексты разные —
# harness, all_chats, selected_chats, err_no_db, err_db_invalid; остальные
# специфичные. У AutoClaw и у ZCode здесь порядок русской таблицы движка.
OWN = {
    "autoclaw": {
        # поле «Файлы» шапки; у ZCode те же тексты — под ключом files_line
    "files": {"ru": "Файлы", "en": "Files", "zh": "文件"},
    "harness": {"ru": "Харнесс", "en": "Harness", "zh": "框架"},
    "chat_type": {"ru": "Тип", "en": "Type", "zh": "类型"},
        # тип вложения без расширения и запасное имя файла (bug13, 2.14b):
    "file": {"ru": "файл", "en": "file", "zh": "文件"},
        # блоки файлов в md и txt: надписи с эмодзи и без
    "ready": {"ru": "📄 Готово к скачиванию:", "en": "📄 Ready to download:", "zh": "📄 可下载："},
    "other": {"ru": "🗂 Прочие файлы:", "en": "🗂 Other files:", "zh": "🗂 其他文件："},
    "attached_txt": {"ru": "Вложено:", "en": "Attached:", "zh": "附件："},
    "ready_txt": {"ru": "Готово к скачиванию:", "en": "Ready to download:", "zh": "可下载："},
    "other_txt": {"ru": "Прочие файлы:", "en": "Other files:", "zh": "其他文件："},
        # у ZCode та же надпись — под ключом reasoning
    "narration": {"ru": "Промежуточные реплики", "en": "Intermediate replies", "zh": "中间回复"},
        # заголовки пака — с именем движка (вторая строка — выборка)
    "all_chats": {
        "ru": "Все диалоги AutoClaw",
        "en": "All AutoClaw chats",
        "zh": "全部 AutoClaw 对话",
    },
    "selected_chats": {
        "ru": "Выбранные диалоги AutoClaw",
        "en": "Selected AutoClaw chats",
        "zh": "所选 AutoClaw 对话",
    },
        # в ошибки базы вшиты имя движка и имя его файла
    "err_no_db": {
        "ru": "Не найдена база AutoClaw. Укажите файл runtime.sqlite в поле «SQL база».",
        "en": "AutoClaw database not found. Set the runtime.sqlite file in the \"SQL database\" field.",
        "zh": "未找到 AutoClaw 数据库。请在“SQL 数据库”字段中指定 runtime.sqlite 文件。",
    },
    "err_db_invalid": {
        "ru": "В файле нет таблиц диалогов — это не база AutoClaw: {p}",
        "en": "No conversation tables in the file — this is not an AutoClaw database: {p}",
        "zh": "文件中没有对话表——这不是 AutoClaw 数据库：{p}",
    },
        # запасное название чата без имени (bug29, 2.29b; тексты те же,
        # что были вшиты в код) — тексты утверждены владельцем 04.12.2026
    "fallback_title": {"ru": "AutoClaw", "en": "AutoClaw", "zh": "AutoClaw"},
    # 2.31b (bug50): развёртывание свёрнутого промпта — примечание у
    # запроса; {name} — имя вложения. Тексты утверждены владельцем
    # 09.12.2026 (четыре случая) — те же, что у ZCode (WT31); в базе
    # AutoClaw превью вложения не хранится (факты шага 4 раунда 2.31b),
    # ветки «из базы» сейчас не возникают — ключи на месте, если превью
    # появится в будущих версиях
    "unfolded": {
        "ru": "Промпт развёрнут из вложения: \"{name}\"",
        "en": "Prompt unfolded from attachment: \"{name}\"",
        "zh": "提示词由附件展开：“{name}”",
    },
    "unfolded_db": {
        "ru": "Промпт развёрнут из вложения: \"{name}\" — файл не найден, текст взят из базы",
        "en": "Prompt unfolded from attachment: \"{name}\" — file not found, text taken from the database",
        "zh": "提示词由附件展开：“{name}”——未找到文件，文本取自数据库",
    },
    "unfolded_part": {
        "ru": "Промпт развёрнут из вложения: \"{name}\" — файл не найден, текст неполный: в базе только начало",
        "en": "Prompt unfolded from attachment: \"{name}\" — file not found, the text is incomplete: the database holds only the beginning",
        "zh": "提示词由附件展开：“{name}”——未找到文件，文本不完整：数据库中只有开头",
    },
    "unfold_fail": {
        "ru": "Вложение не развёрнуто: \"{name}\" — файл не найден",
        "en": "Attachment not unfolded: \"{name}\" — file not found",
        "zh": "附件未展开：“{name}”——未找到文件",
    },
    },
    "zcode": {
        # строка «Каталог» после «Сессия» — только у ZCode
    "directory": {"ru": "Каталог", "en": "Directory", "zh": "目录"},
        # 2.33b (пункт Е): блок созданных моделью файлов ZCode (текст
        # составляет агент — Р4.4.4., на утверждении владельца)
    "created_txt": {"ru": "Создано моделью:", "en": "Created by the model:",
                    "zh": "模型已创建："},
        # « (вопросы/ответы)» к строке сообщений (р81, п.2)
    "messages_qa": {"ru": " (вопросы/ответы)", "en": " (prompts/answers)", "zh": "（问题/回答）"},
        # подпись вставок харнесса — «ZCode» (р50, п.4)
    "system": {"ru": "ZCode", "en": "ZCode", "zh": "ZCode"},
        # ход — копия из главного чата: «Контекст», а не «Вы» (р60, р64)
    "context_copy": {"ru": "Контекст", "en": "Context", "zh": "上下文"},
        # у AutoClaw «Харнесс» — версии в его данных нет; у ZCode «Харнесс-ядро»
        # (р81, п.1)
    "harness": {"ru": "Харнесс-ядро", "en": "Harness core", "zh": "框架核心"},
        # поле «Файлы» шапки (у AutoClaw — ключ files)
    "files_line": {"ru": "Файлы", "en": "Files", "zh": "文件"},
    "files_attached": {"ru": "вложено {n}", "en": "attached {n}", "zh": "已附上 {n}"},
        # у AutoClaw этот ключ неполный (KNOWN_BUGS.md, bug12)
    "chat_type": {"ru": "Тип", "en": "Type", "zh": "类型"},
        # у AutoClaw та же надпись — под ключом narration
    "reasoning": {"ru": "Промежуточные реплики", "en": "Intermediate replies", "zh": "中间回复"},
        # заголовки пака — с именем движка (вторая строка — выборка)
    "all_chats": {"ru": "Все диалоги ZCode", "en": "All ZCode chats", "zh": "全部 ZCode 对话"},
    "selected_chats": {
        "ru": "Выбранные диалоги ZCode",
        "en": "Selected ZCode chats",
        "zh": "所选 ZCode 对话",
    },
        # в ошибки базы вшиты имя движка и имя его файла
    "err_no_db": {
        "ru": "Не найдена база ZCode. Укажите файл db.sqlite в поле «SQL база».",
        "en": "ZCode database not found. Set the db.sqlite file in the \"SQL database\" field.",
        "zh": "未找到 ZCode 数据库。请在“SQL 数据库”字段中指定 db.sqlite 文件。",
    },
    "err_db_invalid": {
        "ru": "В файле нет таблиц диалогов — это не база ZCode: {p}",
        "en": "No conversation tables in the file — this is not a ZCode database: {p}",
        "zh": "文件中没有对话表——这不是 ZCode 数据库：{p}",
    },
        # режим «актуальный контекст»: сводка и границы уплотнения (р43)
    "ctx_summary": {
        "ru": "Сводка уплотнённой истории",
        "en": "Compacted-history summary",
        "zh": "压缩历史的摘要",
    },
    "ctx_boundary": {
        "ru": "Уплотнение: выше — история свернута в сводку",
        "en": "Compaction: history above is folded into the summary",
        "zh": "压缩：以上历史已折叠进摘要",
    },
    "ctx_boundary_tokens": {
        "ru": " (до {n} ток)",
        "en": " (up to {n} tokens)",
        # 2.28b (решение владельца 03.12): слово после числа токенов в
        # китайском — «token», как в строке контекста
        "zh": " (最多 {n} token)",
    },
    # S1 (2.23b): пометка «мёртвого» хода (WT5) — ход с отменённым
    # запросом (метки отката session.revert); в файлах печатается
    # внутри «⟪ ⟫» (md — строкой-цитатой «> ⟪…⟫» перед заголовком хода)
    "turn_cancelled": {
        "ru": "Ход отменён: сообщение было изменено, модель этого текста не видит",
        "en": "Turn cancelled: the message was edited, the model does not see this text",
        "zh": "回合已取消：消息已被编辑，模型看不到这段文字",
    },
    # bug29 (2.29b): вложение ZCode без имени — запасное «файл» (у
    # AutoClaw то же слово — под ключом file); строка форка — три части
    # (первая — с именем родительского чата, ещё две — точка
    # расхождения с сообщением и без); запасное название чата без
    # имени. Тексты утверждены владельцем 04.12.2026; значения — те
    # же, что были вшиты в код
    "file": {"ru": "файл", "en": "file", "zh": "文件"},
    "fork_of": {"ru": "Форк от «{chat}»", "en": "Fork of “{chat}”",
                "zh": "分支自“{chat}”"},
    "fork_diverge_msg": {
        "ru": ": точка расхождения — сообщение «{snippet}» ({when})",
        "en": ": divergence point — message “{snippet}” ({when})",
        "zh": "：分叉点——消息“{snippet}”（{when}）",
    },
    "fork_diverge": {"ru": ": точка расхождения ({when})",
                     "en": ": divergence point ({when})",
                     "zh": "：分叉点（{when}）"},
    "fallback_title": {"ru": "ZCode chat", "en": "ZCode chat",
                       "zh": "ZCode chat"},
    # 2.30b (WT31): развёртывание свёрнутого промпта — примечание у
    # запроса; {name} — имя вложения. Тексты утверждены владельцем
    # 09.12.2026 (четыре случая: файл есть; файла нет — текст из базы
    # целиком; файла нет — в базе только начало; развернуть не удалось)
    "unfolded": {
        "ru": "Промпт развёрнут из вложения: \"{name}\"",
        "en": "Prompt unfolded from attachment: \"{name}\"",
        "zh": "提示词由附件展开：“{name}”",
    },
    "unfolded_db": {
        "ru": "Промпт развёрнут из вложения: \"{name}\" — файл не найден, текст взят из базы",
        "en": "Prompt unfolded from attachment: \"{name}\" — file not found, text taken from the database",
        "zh": "提示词由附件展开：“{name}”——未找到文件，文本取自数据库",
    },
    "unfolded_part": {
        "ru": "Промпт развёрнут из вложения: \"{name}\" — файл не найден, текст неполный: в базе только начало",
        "en": "Prompt unfolded from attachment: \"{name}\" — file not found, the text is incomplete: the database holds only the beginning",
        "zh": "提示词由附件展开：“{name}”——未找到文件，文本不完整：数据库中只有开头",
    },
    "unfold_fail": {
        "ru": "Вложение не развёрнуто: \"{name}\" — файл не найден",
        "en": "Attachment not unfolded: \"{name}\" — file not found",
        "zh": "附件未展开：“{name}”——未找到文件",
    },
    # 2.34b (замечание 3 владельца): второе число строки «Файлы» ZCode —
    # файлы, созданные моделью (turn.created), во всех случаях, и на
    # нуле тоже («Файлы: вложено 0, создано моделью 0»)
    "files_created": {
        "ru": "создано моделью {n}",
        "en": "created by model {n}",
        "zh": "模型创建 {n}",
    },
    },
}


# Оформление чисел и слов (WT20, этап 2 — 2.28b): ключи fmt_* языкового
# файла. Значения — ровно то, что вшито в код 2.27b (ветвления собраны в
# backend/langfmt.py): разделители тысяч и дроби, буквы К/М, единицы
# времени, формы слов (по три на слово) и правило их выбора
# (fmt_plural_rule: one_few_many — русский алгоритм plural; one_other —
# как в английском; none — форм нет, всегда первая форма), целые строки —
# шаблоны с полями в фигурных скобках (как у надписей), слово субагента и
# код «<html lang>». Пустая форма слова или пустой разделитель — норма
# (решение владельца 30.11.2026): печатаются пустыми, без подстановки.
FMT = {

# --- числа
    "fmt_thousands": {"ru": " ", "en": ",", "zh": " "},
    "fmt_decimal": {"ru": ",", "en": ".", "zh": "."},
    "fmt_unit_k": {"ru": "К", "en": "K", "zh": "K"},
    "fmt_unit_m": {"ru": "М", "en": "M", "zh": "M"},

# --- время (строки-шаблоны; fmt_duration_sep — между «мин» и «сек»)
    "fmt_duration_s": {"ru": "{n} сек", "en": "{n} sec", "zh": "{n}秒"},
    "fmt_duration_m": {"ru": "{n} мин", "en": "{n} min", "zh": "{n}分"},
    "fmt_duration_h": {"ru": "{n} час", "en": "{n} hour", "zh": "{n}小时"},
    "fmt_duration_sep": {"ru": " ", "en": " ", "zh": ""},

# --- строки шапки (шаблоны с полями)
    "fmt_colon": {"ru": ": ", "en": ": ", "zh": "："},
    "fmt_messages": {
        "ru": "{req}, {ans}",
        "en": "{req}, {ans}",
        "zh": "{req} 个请求，{ans} 个回答",
    },
    "fmt_files_attached": {
        "ru": "вложено {n}",
        "en": "{n} attached",
        "zh": "附件 {n}",
    },
    "fmt_files_ready": {
        "ru": "готово к скачиванию {n}",
        "en": "{n} ready to download",
        "zh": "可下载 {n}",
    },
    "fmt_files_other": {
        "ru": "прочих созданных {n}",
        "en": "{n} other files",
        "zh": "其他文件 {n}",
    },
    # итог копирования файлов чата (WT24, 2.31b): {n} — скопировано,
    # {m} — недоступно; пропущенные (больше 10МБ) в итог не входят
    "fmt_chat_files_copied": {
        "ru": "скопировано {n}, недоступно {m}",
        "en": "copied {n}, unavailable {m}",
        "zh": "已复制 {n}，不可用 {m}",
    },
    "fmt_ctx_of_window": {
        "ru": "{n} из {w} ({p})",
        "en": "{n} of {w} ({p})",
        "zh": "{n} / {w}（{p}）",
    },
    # строка контекста ZCode: {v} — «число + слово» (n_tokens), {n} —
    # число без слова, {p} — доля от окна, {w} — окно кратно (2.38rc, bug82:
    # настоящее окно чата; прежде в шаблон было вшито «1М»); в китайском
    # слово «token» стоит в шаблоне (так было вшито в код 2.27b: формы
    # слов у номера 3 пустые, а слово в строке контекста есть)
    "fmt_ctx_zc_plain": {"ru": "{v}", "en": "{v}", "zh": "{n} token"},
    "fmt_ctx_zc_window": {
        "ru": "{v} ({p}%/{w})",
        "en": "{v} ({p}%/{w})",
        "zh": "{n} token（{p}%/{w}）",
    },

# --- формы слов (по три на слово) и правило выбора формы
    "fmt_plural_rule": {"ru": "one_few_many", "en": "one_other", "zh": "none"},
    "fmt_token_one": {"ru": "токен", "en": "token", "zh": "token"},
    "fmt_token_few": {"ru": "токена", "en": "tokens", "zh": ""},
    "fmt_token_many": {"ru": "токенов", "en": "tokens", "zh": ""},
    "fmt_requests_one": {"ru": "запрос", "en": "request", "zh": ""},
    "fmt_requests_few": {"ru": "запроса", "en": "requests", "zh": ""},
    "fmt_requests_many": {"ru": "запросов", "en": "requests", "zh": ""},
    "fmt_answers_one": {"ru": "ответ", "en": "answer", "zh": ""},
    "fmt_answers_few": {"ru": "ответа", "en": "answers", "zh": ""},
    "fmt_answers_many": {"ru": "ответов", "en": "answers", "zh": ""},

# --- одиночные слова и коды
    "fmt_subagent": {"ru": "Субагент", "en": "Subagent", "zh": "子代理"},
    "fmt_html_lang": {"ru": "ru", "en": "en", "zh": "zh"},
    # подпись пределов модели рядом с её именем (2.38rc, доправка:
    # «при каждой смене модели … ещё 2 параметра»): {w} — число кратко
    # (fmt_window_dec: «500К», «128К»); fmt_model_limits — скобки и
    # разделитель двух параметров ({a} — окно, {b} — максимум вывода; с
    # одним параметром скобки берутся из него же)
    "fmt_model_ctx": {
        "ru": "контекст {w}",
        "en": "context {w}",
        "zh": "上下文 {w}",
    },
    "fmt_model_out": {
        "ru": "лимит вывода {w}",
        "en": "output limit {w}",
        "zh": "输出上限 {w}",
    },
    "fmt_model_limits": {
        "ru": "({a}, {b})",
        "en": "({a}, {b})",
        "zh": "（{a}，{b}）",
    },

}


# Порядок ключей в таблице движка — какой был у него до раунда 2.06b (здесь
# по русской таблице; в остальных языках те же ключи в том же порядке, кроме
# надписей, которых в языке нет).
ORDER = {
    "autoclaw": ["session", "created", "updated", "messages", "files", "harness", "project",
        "chat", "models", "chat_type", "none", "exported", "you", "llm_unknown", "attached",
        "ready", "other", "attached_txt", "ready_txt", "other_txt", "tools", "call", "result",
        "narration", "h_context", "h_compact", "h_spent", "truncated", "empty_request",
        "all_chats", "selected_chats", "new_dialog", "err_db_missing",
        "err_no_db", "err_db_invalid", "err_no_sessions", "err_ambiguous", "err_not_found",
        "file",
        "chars_size", "code_comments", "file_ref", "visual_block",
        "unit_b", "unit_kb", "unit_mb",
        # S1 (2.22b): четыре ключа «тихих мест» — в конец (решение задания)
        "warn_no_table", "warn_no_column", "warn_unknown_kind",
        "warn_index_unreadable",
        # формат HTML (WT4, 2.24b): надпись оглавления — в конец (задание)
        "toc_title",
        # 2.29b: подпись флажка ссылок супер-оглавления (WT25) и запасное
        # название чата (bug29) — в конец
        "toc_new_tab", "fallback_title",
        # 2.31b (bug50): примечания развёртывания свёрнутого промпта —
        # в конец (те же ключи и тексты, что у ZCode — WT31)
        "unfolded", "unfolded_db", "unfolded_part", "unfold_fail",
        # 2.31b (WT24): копирование файлов чата — итог шапки и пометки
        # у строки вложения — в конец
        "chat_files_line", "file_missing", "file_too_large",
        # 2.33b (bug66): «скопировано ранее» и «файл не прочитан» убраны
        # — надписи удалены
        ],
    "zcode": ["session", "directory", "created", "updated", "messages", "messages_qa", "you",
        "system", "llm_unknown", "context_copy", "harness", "project", "chat", "files_line",
        "files_attached", "models", "chat_type", "none", "attached", "unit_kb",
        "unit_b", "tools", "call", "result", "reasoning", "h_context", "h_compact", "h_spent",
        "exported", "truncated", "empty_request", "all_chats",
        "selected_chats", "new_dialog", "err_db_missing", "err_no_db", "err_db_invalid",
        "err_no_sessions", "err_ambiguous", "err_not_found", "ctx_summary", "ctx_boundary", "ctx_boundary_tokens",
        "chars_size", "code_comments", "file_ref", "visual_block",
        # S1 (2.22b): четыре ключа «тихих мест» — в конец (решение задания)
        "warn_no_table", "warn_no_column", "warn_unknown_kind",
        "warn_index_unreadable",
        # S1 (2.23b): пометка «мёртвого» хода (WT5) — в конец
        "turn_cancelled",
        # формат HTML (WT4, 2.24b): надпись оглавления — в конец (задание)
        "toc_title",
        # 2.29b: флажок ссылок супер-оглавления (WT25), «файл» без имени,
        # строка форка (три части) и запасное название чата (bug29) — в конец
        "toc_new_tab", "file", "fork_of", "fork_diverge_msg",
        "fork_diverge", "fallback_title",
        # 2.30b (WT31): примечания развёртывания свёрнутого промпта — в конец
        "unfolded", "unfolded_db", "unfolded_part", "unfold_fail",
        # 2.31b (WT24): копирование файлов чата — итог шапки и пометки
        # у строки вложения — в конец
        "chat_files_line", "file_missing", "file_too_large",
        # 2.33b (bug66): «скопировано ранее» и «файл не прочитан» убраны
        # — надписи удалены
        # 2.33b (пункт Е): блок созданных моделью файлов ZCode — в конец
        "created_txt",
        # 2.34b (замечание 3): второе число строки «Файлы» — в конец
        "files_created"],
}


# ---------------------------------------------------- ключи файла и запас

# Приставки «своих» ключей движков в языковом файле (5.1, WT20)
_ENGINE_PREFIX = {"autoclaw": "exp_ac_", "zcode": "exp_zc_"}


def file_key(engine: str, key: str) -> str:
    """Имя ключа в lang.N для надписи движка engine: четыре warn_* — без
    приставки (окно и файлы экспорта читают один и тот же ключ); своё для
    движка (OWN) — «exp_ac_»/«exp_zc_» + прежнее имя; общее (COMMON) —
    «exp_» + прежнее имя. Прежний порядок ключей ORDER не меняется —
    отображение в ключ файла делается здесь, в одном месте."""
    if key.startswith("warn_"):
        return key
    if key in OWN.get(engine, {}):
        return _ENGINE_PREFIX[engine] + key
    return "exp_" + key


# Встроенный запас — по НОМЕРУ (5.3): {номер: {ключ файла: текст}} — те же
# тексты из COMMON и OWN под ключами языкового файла. Тексты warn_* живут
# только здесь: окно берёт их отсюда (frontend/i18n.py, BUILTIN).
BUILTIN: dict[str, dict[str, str]] = {num: {} for num in LANGS}
for _engine, _own in OWN.items():
    for _key, _texts in _own.items():
        for _name, _value in _texts.items():
            BUILTIN[_NUM_OF_NAME[_name]][file_key(_engine, _key)] = _value
for _key, _texts in COMMON.items():
    for _name, _value in _texts.items():
        BUILTIN[_NUM_OF_NAME[_name]][file_key("autoclaw", _key)] = _value
# оформление fmt_* — под своими именами (2.28b)
for _key, _texts in FMT.items():
    for _name, _value in _texts.items():
        BUILTIN[_NUM_OF_NAME[_name]][_key] = _value


def for_engine(engine: str) -> dict[str, dict[str, str]]:
    """Таблица надписей движка: {номер: {ключ: текст}} — её движок кладёт в
    свой LABELS. engine — "autoclaw" или "zcode". Ключи — имена ключей
    языкового файла (file_key: exp_…/exp_ac_…/exp_zc_…/warn_…), так что
    встроенная таблица и оперативная (из lang.N) читаются одними вызовами.

    Алгоритм: для каждого ключа из ORDER[engine] (порядок движка) взять
    тексты по именам ru/en/zh — сначала в OWN[engine], иначе в COMMON —
    и разнести по таблицам номеров (_NUM_OF_NAME: ru → 1, en → 2, zh → 3).
    Текста на каком-то имени нет — ключа в таблице этого номера не будет
    (запасной путь t берёт надпись номера 1; неполных ключей больше нет —
    bug12 исправлено в 2.14b). На каждый вызов — новые словари: движки не
    делят таблицы. Ключа нет ни в OWN, ни в COMMON — KeyError: данные
    разошлись."""
    own = OWN[engine]
    table = {num: {} for num in LANGS}
    for key in ORDER[engine]:
        texts = own.get(key) or COMMON.get(key)
        if texts is None:
            raise KeyError(f"надпись {engine}.{key} нет ни в OWN, ни в COMMON")
        fkey = file_key(engine, key)
        for name, value in texts.items():
            table[_NUM_OF_NAME[name]][fkey] = value
    return table


def text(labels_table: dict[str, dict[str, str]], lang: str, key: str,
         **kwargs: str | int) -> str:
    """Надпись из таблицы по ключу — на языке-номере lang («1»/«2»/«3»).
    Так работала t движков до раунда 2.06b (дословно тот же алгоритм),
    с 2.27b (WT20) — по номеру и с приоритетом оперативных таблиц.

    Первый параметр — labels_table (имя раньше было «table», 2.22b:
    переименовано — у предупреждения warn_no_column поле подстановки
    {table}, имя параметра не должно его перекрывать; все вызывающие
    передают таблицу позиционно).

    Алгоритм:
    1) строки номера — оперативная таблица (set_runtime_tables), если
       окно её задало, иначе встроенная таблица движка; номера нет в них —
       запасной (FALLBACK_LANG, номер 1 — случай «номер неизвестен»);
    2) надпись ищется в строках номера; ключа в них нет (или текст
       пустой) — в строках запасного номера; нет и там — само имя ключа:
       опечатка в коде видна в экспорте буквально, а не падением. Тот же
       запасной путь работает, когда надпись есть не на всех языках
       (KNOWN_BUGS.md, bug12). Недостающие в файле ключи до этого места
       не доходят: строки номера окно собирает с английским запасом
       (i18n._set_engine_tables; 2.30b, языковые файлы), поэтому в
       таблицах всегда все ключи;
    3) переданы подстановки — value.format(**kwargs): поля в тексте нет —
       KeyError. Без подстановок текст возвращается как есть."""
    rows = _rows_of(labels_table, lang)
    value = rows.get(key) or _rows_of(labels_table, FALLBACK_LANG).get(key, key)
    return value.format(**kwargs) if kwargs else value


# Общие ключи (COMMON) в ключах файла — для common(); warn_* — как есть
_COMMON_FILE_KEY = {key: file_key("autoclaw", key) for key in COMMON}


def common(key: str, lang: str, **kwargs: str | int) -> str:
    """Надпись общего ключа (COMMON) на языке-номере — для общих модулей,
    у которых нет таблицы движка (так пользуется textfmt.clip).

    Алгоритм — как в text, но таблица одна: ключ переводится в ключ файла
    (file_key), строки номера — из оперативной таблицы (если окно её
    задало) или из встроенного запаса BUILTIN; с подстановками —
    value.format(**kwargs)."""
    fkey = _COMMON_FILE_KEY[key]
    rows = _rows_of(BUILTIN, lang)
    value = rows.get(fkey) or _rows_of(BUILTIN, FALLBACK_LANG)[fkey]
    return value.format(**kwargs) if kwargs else value


def rows(lang: str) -> dict[str, str]:
    """ВСЕ строки номера языка — надписи и оформление fmt_*: оперативная
    таблица (запас номера + ключи файла), если окно её задало, иначе
    встроенный запас BUILTIN; номера нет в них — запасной номер 1.
    Для langfmt (2.28b): оформление читается из текстов языка, файл
    перекрывает запас — в том числе пустым значением (пустая форма слова
    или разделитель печатается пустыми), поэтому в отличие от common/text
    пустая строка значения подменяется запасом."""
    return _rows_of(BUILTIN, lang)


# --------------------------------------------------- «тихие места» (S1, 2.22b)

def dedupe_warnings(items) -> list[tuple]:
    """Предупреждения «тихих мест» без повторов — одно на таблицу,
    колонку или тип (решение владельца в задании S1). items — кортежи
    («table», имя) / («column», таблица, имя) / («kind», значение) /
    («index»,); («file», путь, причина) — одно на
    путь (2.32b, Р6.1.18.); порядок первого появления сохраняется."""
    seen: set[tuple] = set()
    out: list[tuple] = []
    for item in items or ():
        key = item[:2] if item and item[0] == "file" else item
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out


def warning_text(item: tuple, translate) -> str:
    """Предупреждение «тихого места» (кортеж) строкой по ключам warn_*.

    translate(key, **fields) — функция надписей: t движка (язык уже
    подставлен) или i18n.tr (строка состояния). Виды кортежей:
    («table», имя) → warn_no_table; («column», таблица, имя) →
    warn_no_column; («kind», значение) → warn_unknown_kind;
    («index»,) → warn_index_unreadable. Вид «file» (вложение не
    прочитано, 2.32b) убран — 2.33b (bug66): подробных строк о
    непрочитанных файлах в шапке больше нет. Незнакомый вид — пустая
    строка (не падать)."""
    kind = item[0] if item else None
    if kind == "table":
        return translate("warn_no_table", name=item[1])
    if kind == "column":
        return translate("warn_no_column", table=item[1], name=item[2])
    if kind == "kind":
        return translate("warn_unknown_kind", kind=item[1])
    if kind == "index":
        return translate("warn_index_unreadable")
    return ""


def warning_lines(items, translate) -> list[str]:
    """Строки предупреждений для шапки md/txt и строки состояния:
    «⚠ текст» по каждому кортежу, без повторов (dedupe_warnings —
    одно на таблицу, колонку или тип; S1, 2.22b). translate —
    функция надписей (t движка или i18n.tr). Пустой/None список —
    пустой список: нормальная база ничего не добавляет."""
    return [f"⚠ {warning_text(item, translate)}"
            for item in dedupe_warnings(items or ())]

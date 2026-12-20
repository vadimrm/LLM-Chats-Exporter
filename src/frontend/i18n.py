# -*- coding: utf-8 -*-
"""Локализация интерфейса: языковые файлы lang.1, lang.2, lang.3 —
единый JSON со ВСЕМИ текстами программы (WT20, 2.27b) + встроенный
запас по номеру.

ФОРМАТ ЯЗЫКОВОГО ФАЙЛА (решения владельца 30.11.2026, 03.12.2026 и
04.12.2026): UTF-8 с BOM, JSON, комментарии «// …» допустимы
(config.strip_json_comments), как у прочих конфигов. Первый ключ —
«_version»: 3 (номер формата; 2.29b); второй — «lang_name»: краткое имя
для поля «Язык», любое. Дальше — все тексты программы: окно (83
ключа; 2.30b, bug38: добавлен lang_file_duplicate, WT26 — row_copy_files),
предупреждения
«тихих мест» (warn_*), надписи файлов экспорта
(«exp_» + имя, своё у движка — «exp_ac_»/«exp_zc_» + имя; среди них
новые 2.29b: подпись флажка ссылок супер-оглавления, строка форка —
три части, запасные названия чатов, «файл» у ZCode) и оформление
чисел и слов (ключи «fmt_*» — backend/langfmt.py и backend/labels.py,
FMT). Итого ключей полного файла — 215 (доделка 2.38rc, 18.12.2026:
было 214 — +status_batch_pack, прогресс пака «в один файл»; доправка
2.38rc: было 211 — +fmt_model_ctx, fmt_model_out, fmt_model_limits,
подпись пределов модели у имени; 2.31b, WT24: было 199 —
добавлены exp_chat_files_line, exp_file_missing, exp_file_too_large,
fmt_chat_files_copied; 2.31b, bug50: было 195 — +4 примечания
развёртывания для AutoClaw; 2.30b, WT28: было 192 — добавлены
btn_stop_export, status_batch_stopped, status_stop_failed; 2.30b, языковые
файлы: не
«обязательных» — файла без части этих ключей это не ломает, недостающие
надписи заменяет встроенный английский, см. ЧТЕНИЕ). Значение любого ключа — строка,
ЛЮБАЯ, пустая тоже (решение владельца: «если ключ есть — любое значение
— норма, хоть пустота»; пустая форма слова или разделитель печатается
пустыми). В файле может быть ЛЮБОЙ язык — программа не знает, какой
язык она показывает (номер файла — вот весь «язык»). Файлы лежат рядом
с программой (config.config_dir()): lang.1, lang.2, lang.3.

ЧТЕНИЕ (read_slot): состояние слота — «нет» / «битый» / «новее» / «новый»
(2.32b, bug59 — решение владельца 11.12.2026, «начнём с нуля, без всяких
старых версий языковых файлов»: состояния «старый» больше нет; «новее» —
2.32b, Р6.1.25., п. «г»: версия больше 3 — файл новее программы).
- «новый» (целый): JSON-объект; «_version» есть и равен 3; каждое
  значение — строка (пустая — тоже значение, решение 30.11.2026). Лишние
  ключи не мешают — программа их не читает. Текстовых ключей «все на
  месте» в проверке нет — 2.30b (языковые файлы): файл без части ключей
  (в том числе без всех новых) целый, недостающие надписи берутся из
  встроенного английского (номер 2), каким бы ни был номер загруженного
  файла: «в общем случае мы не знаем какой язык содержатся в каждом
  файле, поэтому недостающие ключи надо брать из внутреннего английского
  языка - не зависимо какой номер языкового файла загружен - если там
  нет нужного ключа - текст всегда берётся из внутреннего английского»
  (владелец, 09.12.2026; правило постоянное, и для релиза тоже: наши три
  заводских файла полные и совпадают со встроенным запасом текст в
  текст). «lang_name» — имя в поле «Язык»: не из одних пробелов — оно;
  пустое или из одних пробелов — номер файла («1», «2», «3»), это НЕ
  ошибка (2.32b, п. 3 списка владельца);
- «битый»: не читается или не UTF-8; не JSON-объект; «_version» нет;
  «_version» не 3; значение не строка.
- «новее» (2.32b, Р6.1.25., п. «г»): «_version» — число больше 3: файл
  от более новой программы; не применяется, как битый, но это не
  поломка — отдельное сообщение lang_file_newer без слова «битый».
Битый, «новее» и отсутствующий для правил старта — одно и то же:
язык файла не применяется.

СТАРТ (refresh; решение владельца 04.12.2026 — правило старта, bug36):
слоты 1–3 читаются НЕЗАВИСИМО. Тексты — из файла текущего номера, пока
он цел; файл текущего номера битый, новее программы или отсутствует —
2.35rc (bug76): берётся ПЕРВЫЙ доступный целый файл (по порядку
номеров); целых файлов нет вовсе — окно и ВСЕ сообщения на встроенном
АНГЛИЙСКОМ, пока пользователь сам не выберет язык в поле «Язык»;
сообщение о битом файле — тоже на встроенном английском и показывается
там же, где прежде. О КАЖДОМ битом файле
(файл есть, но не читается) — сообщение в заметках старта (ключ
lang_file_error, поля {num} — номер, {file} — имя файла и {reason} —
причина: нет версии, версия не 3, не JSON, значение не строка, файл
не прочитан; 2.32b, Р6.1.25., «все да» 12.12.2026); о файле новее
программы — lang_file_newer ({num}, {file}); отсутствующий файл — не
ошибка. ПОЛЕ «ЯЗЫК» (2.35rc, bug76): только языки с целым файлом рядом
с программой — встроенный текст номера без файла не предлагается;
целых файлов нет — три встроенных имени (ru, en, zh). Ручной выбор в
поле возможен только из предложенных, его номер пишется в настройки;
номер в настройках при старте сам не меняется (починит свой файл —
вернётся его язык при следующем старте).

ДВА ФАЙЛА ПОД ОДНИМ НОМЕРОМ (2.30b, bug38): под номер подходит больше
одного файла «lang*.N» — читается первый по алфавиту (как прежде),
каждый прочий не читается, и о нём — сообщение (ключ lang_file_duplicate,
поля {num}, {used} — имя читаемого, {skipped} — имя нечитаемого; тексты
утверждены владельцем). Все сообщения собирает file_notes() — на
текущем языке, по одному на каждый файл: окно показывает их сразу при
старте (жёлтой стартовой заметкой — 2.30b, bug37) и заново при смене
языка (set_lang пересчитывает файлы).

ПРЕЖНИЕ ИМЕНА: lang_ru.cfg и прочие переименовываются в lang_ru.1
(os.replace) при старте — ТОЛЬКО когда файла с таким именем ещё нет и
файл читается ТЕМ ЖЕ ЧИТАТЕЛЕМ, что и слот (read_slot: любой «старый»
формат — JSON-объект версий 1–2 или без «_version», две служебные
строки, — и «новый»; 2.30b, bug39 — прежде две служебные строки не
переносились: перенос проверял только JSON-объект); байты файла не
меняются (решение владельца 4: программа никогда не переписывает
содержимое языковых файлов; комментарии «// …» остаются). Битый старый
файл не переименовывается. Если lang_ru.1 уже есть — прежний файл не
трогается. Никакой другой файл программа не создаёт и не
перезаписывает: заводские файлы кладёт только сборка (build/factory:
lang_russian.1, lang_english.2, lang_chinese.3).

ДВЕ ПАМЯТИ:
- ПОСТОЯННАЯ — BUILTIN (окно: 96 ключей, lang_name и четыре warn_* из
  labels.BUILTIN номера; 2.32b, Р6.1.25.: +6 ключей сообщений о
  языковом файле — lang_file_newer и пять причин lang_file_r_*) и
  labels.BUILTIN (экспорт) — встроенный запас
  по НОМЕРУ (1 — русский, 2 — английский, 3 — китайский);
- ОПЕРАТИВНАЯ — _runtime (таблица ТЕКУЩЕГО номера для окна: файла нет —
  встроенный запас номера; файл загружен — встроенный АНГЛИЙСКИЙ
  (номер 2) + строки файла, 2.30b — языковые файлы) и таблицы движков
  (labels.set_runtime_tables: тот же принцип для надписей экспорта;
  задаётся здесь, в refresh, после чтения файлов; без вызова —
  встроенный запас).

Язык в файле настроек хранится НОМЕРОМ («1»/«2»/«3»); прежние значения
ru/en/zh переносит миграция настроек (config.migrate_v6, v8 → v9).
Движкам экспорта идёт НОМЕР (current_lang); имён ru/en/zh в логике нет
нигде — только надпись в поле языка: имена целых файлов (у одинаковых
— с номером файла: «ru 1», «ru 2», решение владельца 03.12.2026), без
целых файлов — встроенные ru, en, zh (решение владельца 6, bug25);
2.35rc (bug76): в поле только слоты с целым файлом (offered_slots).

Заводские файлы (FACTORY_NAMES: lang_russian.1, lang_english.2,
lang_chinese.3) — JSON нового формата с комментариями-
разделами (лежат в build/factory, генерируются write_factory, копируются
build.bat в поставку); их можно править текстом — новые тексты
подхватываются при переключении языка, без перезапуска программы.

Брендинг «Z.ai Chats Exporter by Vadim R.M.» — константа в app.py, не
переводится (AGREEMENTS_ARCHIVE.md №10); пояснение в заголовке после
дефиса — ключ title_explain, переводится. Ключ row_bom — технический
термин, одинаков во всех языках.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import config
import labels  # WT20 (2.27b): запас warn_* — из labels.BUILTIN номера

# WT19: слоты языковых файлов lang.N; заводское краткое имя каждого
# слота (1 — русский, 2 — английский, 3 — китайский)
LANG_SLOTS = ("1", "2", "3")
SLOT_SHORT = {"1": "ru", "2": "en", "3": "zh"}
FILE_FORMAT = 3                     # номер формата файла («_version», 2.29b)
OLD_NAMES = {"1": "lang_ru.cfg", "2": "lang_en.cfg", "3": "lang_zh.cfg"}
# Заводские имена файлов по номерам (решение владельца 03.12.2026 —
# «сам сделай»); их кладёт рядом сборка (build.bat копирует из
# build/factory, test_release сверяет файлы поставки с factory_text)
FACTORY_NAMES = {"1": "lang_russian.1", "2": "lang_english.2",
                 "3": "lang_chinese.3"}

# Встроенные тексты окна по именам — исходные данные запаса (83 ключа
# интерфейса + четыре warn_*; тексты дословно прежние — 2.26b, плюс
# четыре новых 2.29b, утверждены владельцем 04.12.2026, и два новых
# 2.30b — lang_file_duplicate, bug38, и row_copy_files, WT26: ряд
# «Копировать файлы чата» четвёртого столбца HTML, тексты утверждены
# владельцем, менять ни на букву нельзя).
_WINDOW_TEXTS = {
    "ru": {
        "title_explain": "экспорт диалогов AutoClaw и ZCode",
        "lang_label": "Язык:",
        "search": "Поиск чата:",
        "refresh": "Обновить SQL базу",
        "col_project": "Проект",
        "col_title": "Чат",
        "col_updated": "Обновлён",
        "col_created": "Создан",
        "col_requests": "Число",
        "col_tokens": "Ток",
        "row_ctx": "Только актуальный контекст",
        "btn_as_model": "Пресет: актуальный контекст модели",
        "status_preset_applied": "Пресет «актуальный контекст модели» применен: контекстный срез, инструменты вкл., реплики выкл.",
        "col_type": "Тип",
        "col_project_more": "•",
        "group_options": "Параметры экспорта",
        "lbl_format": "Формат:",
        # 2.30b (WT26): первый ряд матрицы опций — только столбец HTML
        # (экспорт файлов чата; обработка — WT24); текст утверждён владельцем
        "row_copy_files": "Копировать файлы чата",
        "row_tools": "Добавлять вызов инструментов",
        "row_narration": "Промежуточные реплики",
        "row_all_files": "Показать служебные файлы",
        "row_bom": "UTF-8 Byte Order Mark",
        "lbl_tool_limit": "Максимальная длина, литер",
        "btn_browse": "Обзор…",
        "btn_donate": "Vadim R.M. - Donate",  # статично на всех языках (раунд 8)
        "btn_output_folder": "Папка экспорта",
        "btn_db": "Путь к SQL базе",
        "msg_import_ask": "Отсутствует копия данных {mode}, импортировать их?",
        "msg_import_missing": "Отсутствует копия данных {mode} — не могу импортировать, нужен „Путь к SQL базе“!",
        "msg_master_missing": "Мастер-база {mode} не найдена — укажите „Путь к SQL базе“; чаты работают из локальной копии",
        "msg_bad_outdir": "Некорректная папка экспорта",
        "msg_long_strings": "Слишком длинные строки в файле: {files}",
        "m_copy": "Копировать",
        "m_paste": "Вставить",
        "m_cut": "Вырезать",
        "m_select_all": "Выделить всё",
        "dlg_ok": "ОК",
        "dlg_yes": "Да",
        "dlg_no": "Нет",
        "m_copy_item": "Копировать текст: {text}",
        "m_copy_title": "Копировать текст заголовка окна: {text}",
        "m_copy_chatlist": "Копировать заголовок и список чатов",
        "msg_only_main": "Найдена только одна (основная) база чатов ZCode",
        "msg_cfg_reset": "Конфигурация сброшена к начальной — укажите „Путь к SQL базе“",
        "msg_last_mode_err": "Настройка режима в конфиге повреждена — открыт режим AutoClaw",
        "msg_cfg_corrupt": "ExportChat.cfg повреждён — сохранён как .err, настройки созданы заново",
        "status_copy_of": "копия от {when}",
        "status_import_done": "Копия импортирована",
        "status_import_self": "Не могу копировать базу саму в себя",
        "status_import_minimal": "Копия импортирована; дополнительные файлы базы не найдены — прежние убраны в бэкапы, функционал будет неполным",
        "err_not_main_file": "Выбран не главный файл базы — нужен {name}",
        "err_import": "Импорт базы не удался: {msg}",
        "btn_close": "Закрыть",
        "btn_select_all": "Выбрать всё",
        "btn_clear_all": "Снять выбор",
        "btn_export_selected": "Экспортировать выбранные чаты",
        # 2.30b (WT28): кнопка остановки экспорта (тексты владельца, 09.12.2026)
        "btn_stop_export": "Прервать экспорт",
        "chk_single": "Записать в один файл",
        "chk_hidden": "Показывать скрытые чаты",
        "btn_open_folder": "Открыть папку экспорта",
        "btn_site": "Vadim R.M. - vmgames.com",
        "status_select_row": "Отметьте хотя бы один чат и один формат.",
        "status_loading": "Загрузка списка диалогов…",
        # 2.21b (шаг 8, вариант «а» владельца): запрос при занятости
        "status_busy_wait": "Программа занята — дождитесь окончания, список обновится сам",
        "status_batch": "Экспорт: {done} из {total}…",
        "status_batch_done": "Готово: {ok} файл(ов), ошибок: {err}",
        # 2.30b (WT28): остановка по кнопке «Прервать экспорт» — сколько
        # файлов готово из всего списка задания; поток остановить не
        # удалось (ступень 3) — предупреждение (тексты владельца, 09.12.2026)
        "status_batch_stopped": "Экспорт прерван: готово {ok} файл(ов) из {total}, ошибок: {err}",
        "status_stop_failed": "Экспорт прерван, но остановить сбойный поток не удалось — перезапустите программу",
        "status_loaded": "Диалогов: {n}",
        "status_mode_unsupported": "Режим «Zcode Chats» пока не поддерживается.",
        "err_batch": "Ошибки экспорта ({n}):",
        "err_db_none": "База не найдена — укажите путь в поле «SQL база:».",
        "err_db_missing": "Файл базы не найден: {path}",
        "dbp_missing": "db_profiles.cfg не найден — рядом с программой записан заводской файл путей баз.",
        "dbp_corrupt": "db_profiles.cfg повреждён — битый файл сохранён как db_profiles.cfg.err, записан заводской.",
        "status_db2_exported": "SQL базы экспортированы (2 шт.): {path}",
        # WT19 (2.25b): ошибка языкового файла в строке состояния;
        # текст утверждён владельцем 30.11.2026 — одной строкой
        # (2.29b: поле {num} — номер битого файла, bug36)
        "lang_file_error": "Языковой файл {file} повреждён: {reason} — используются встроенные языки",
        # 2.30b (bug38): под одним номером два файла — читается первый по
        # алфавиту, второй не читается; текст утверждён владельцем, поля
        # {num} — номер, {used} — имя читаемого файла, {skipped} — нечитаемого
        "lang_file_duplicate": "Языковых файлов с номером {num} два: читается {used}, {skipped} не читается",
        "confirm_exit_title": "Экспорт выполняется",
        "confirm_exit_msg": "Экспорт ещё выполняется. Прервать и выйти?",
        "dlg_pick_folder": "Выберите папку для экспорта",
        "dlg_pick_db": "Укажите файл runtime.sqlite",
        # S1 (2.22b): предупреждения «тихих мест» в строке состояния;
        # тексты утверждены владельцем 29.11.2026 — те же, что в надписях
        # экспорта (backend/labels.py, ключи warn_*)
        "warn_no_table": "В базе нет таблицы “{name}” — возможно, приложение обновилось",
        "warn_no_column": "В таблице “{table}” нет колонки “{name}” — возможно, приложение обновилось",
        "warn_unknown_kind": "В базе встретился незнакомый тип “{kind}” — возможно, приложение обновилось",
        "warn_index_unreadable": "Индекс задач ZCode не читается — имена проектов взяты из пути к папке; возможно, приложение обновилось",
        # 2.29b (bug28): заголовок «всё в один файл» в окне ошибок серии
        # и два сообщения редких путей (задание, база не читается);
        # тексты утверждены владельцем 04.12.2026
        "job_all_in_one": "всё в один файл",
        "err_unknown_job": "неизвестный тип задания: {kind}",
        "err_unknown_mode": "неизвестный режим: {mode}",
        "err_db_read": "не удалось прочитать файл как базу SQLite ({exc}): {master}",
        # 2.32b (Р6.1.25., ответ владельца «все да» 12.12.2026): сообщение
        # о языковом файле называет файл и причину; номер версии больше 3 —
        # файл новее программы. Новые ключи — в конец реестра
        "lang_file_newer": "Языковой файл {file} новее программы — он не применяется",
        "lang_file_r_read": "файл не прочитан",
        "lang_file_r_json": "файл не JSON",
        "lang_file_r_no_version": "нет версии",
        "lang_file_r_version": "версия не 3",
        "lang_file_r_value": "значение «{name}» не строка",
        # 2.38rc (доделка 18.12.2026): пак «Записать в один файл» — в скобках
        # прогресс по чатам пака (сделано из всего числа)
        "status_batch_pack": "Экспорт: {done} из {total} ({pdone} из {ptotal})…",
    },
    "en": {
        "title_explain": "AutoClaw and ZCode chat export",
        "lang_label": "Language:",
        "search": "Search chat:",
        "refresh": "Update SQL database",
        "col_project": "Project",
        "col_title": "Chat",
        "col_updated": "Updated",
        "col_created": "Created",
        "col_requests": "Num.",
        "col_tokens": "Tok",
        "row_ctx": "Current context only",
        "btn_as_model": "Preset: model's current context",
        "status_preset_applied": "“Current context” preset applied: context slice, tools on, replies off.",
        "col_type": "Type",
        "col_project_more": "•",
        "group_options": "Export options",
        "lbl_format": "Format:",
        "row_copy_files": "Copy chat files",
        "row_tools": "Include tool calls",
        "row_narration": "Intermediate replies",
        "row_all_files": "Show service files",
        "row_bom": "UTF-8 Byte Order Mark",
        "lbl_tool_limit": "Max result length, chars",
        "btn_browse": "Browse…",
        "btn_donate": "Vadim R.M. - Donate",
        "btn_output_folder": "Export folder",
        "btn_db": "Master database path",
        "msg_import_ask": "No local copy of {mode} data — import it?",
        "msg_import_missing": "No local copy of {mode} data — cannot import, the „Master database path“ is needed!",
        "msg_master_missing": "Master database {mode} not found — set the „Master database path“; chats still work from the local copy",
        "msg_bad_outdir": "Invalid export folder",
        "msg_long_strings": "Too long strings in file: {files}",
        "m_copy": "Copy",
        "m_paste": "Paste",
        "m_cut": "Cut",
        "m_select_all": "Select all",
        "dlg_ok": "OK",
        "dlg_yes": "Yes",
        "dlg_no": "No",
        "m_copy_item": "Copy text: {text}",
        "m_copy_title": "Copy window title text: {text}",
        "m_copy_chatlist": "Copy header and chat list",
        "msg_only_main": "Only one (main) ZCode chat database was found",
        "msg_cfg_reset": "Configuration has been reset — set the „Master database path“",
        "msg_last_mode_err": "The mode setting in the config is corrupt — AutoClaw mode is opened",
        "msg_cfg_corrupt": "ExportChat.cfg is corrupt — saved as .err, settings recreated",
        "status_copy_of": "copy of {when}",
        "status_import_done": "Copy imported",
        "status_import_self": "Cannot copy the database into itself",
        "status_import_minimal": "Copy imported; companion files not found — old ones moved to backups, functionality will be limited",
        "err_not_main_file": "Not the main database file — {name} is required",
        "err_import": "Database import failed: {msg}",
        "btn_close": "Close",
        "btn_select_all": "Select all",
        "btn_clear_all": "Clear selection",
        "btn_export_selected": "Export selected chats",
        "btn_stop_export": "Stop export",
        "chk_single": "Write to one file",
        "chk_hidden": "Show hidden chats",
        "btn_open_folder": "Open export folder",
        "btn_site": "Vadim R.M. - vmgames.com",
        "status_select_row": "Tick at least one chat and one format.",
        "status_loading": "Loading conversation list…",
        "status_busy_wait": "The program is busy — wait until it finishes; the list will refresh by itself",
        "status_batch": "Exporting: {done} of {total}…",
        "status_batch_done": "Done: {ok} file(s), {err} failed",
        "status_batch_stopped": "Export stopped: {ok} file(s) of {total}, {err} failed",
        "status_stop_failed": "Export stopped, but the stuck worker thread could not be stopped — restart the program",
        "status_loaded": "Conversations: {n}",
        "status_mode_unsupported": "The «Zcode Chats» mode is not supported yet.",
        "err_batch": "Export errors ({n}):",
        "err_db_none": "Database not found — set the path in the \"SQL database\" field.",
        "err_db_missing": "Database file not found: {path}",
        "dbp_missing": "db_profiles.cfg not found — the factory database-paths file has been written next to the program.",
        "dbp_corrupt": "db_profiles.cfg is corrupt — the broken file was saved as db_profiles.cfg.err and the factory file has been written.",
        "status_db2_exported": "SQL databases exported (2 files): {path}",
        # WT19 (2.25b): the language file error in the status line;
        # owner-approved text, 2026-11-30 — a single line
        # (2.29b: the {num} field — the broken file number, bug36)
        "lang_file_error": "Language file {file} is damaged: {reason} — built-in languages are used",
        # 2.30b (bug38): two files under one number — the first by alphabet
        # is read, the second is not; owner-approved text, fields {num} —
        # the number, {used} — the file read, {skipped} — the file not read
        "lang_file_duplicate": "Two language files have number {num}: {used} is read, {skipped} is skipped",
        "confirm_exit_title": "Export in progress",
        "confirm_exit_msg": "An export is still running. Interrupt and exit?",
        "dlg_pick_folder": "Choose export folder",
        "dlg_pick_db": "Locate runtime.sqlite",
        # S1 (2.22b): the “quiet places” status-line warnings; owner-approved
        # texts, same as the export labels (backend/labels.py, warn_* keys)
        "warn_no_table": "Table “{name}” is missing from the database — the application may have been updated",
        "warn_no_column": "Column “{name}” is missing from table “{table}” — the application may have been updated",
        "warn_unknown_kind": "Unknown type “{kind}” found in the database — the application may have been updated",
        "warn_index_unreadable": "The ZCode task index cannot be read — project names are taken from the folder path; the application may have been updated",
        # 2.29b (bug28): see the Russian block comment above
        "job_all_in_one": "all in one file",
        "err_unknown_job": "unknown job type: {kind}",
        "err_unknown_mode": "unknown mode: {mode}",
        "err_db_read": "failed to read the file as an SQLite database ({exc}): {master}",
        # 2.32b (plan Р6.1.25., owner's "all yes" 12.12.2026): the message
        # about a language file names the file and the reason; a version
        # number above 3 means the file is newer than the program.
        # New keys — at the end of the registry
        "lang_file_newer": "Language file {file} is newer than the program — it is not used",
        "lang_file_r_read": "file cannot be read",
        "lang_file_r_json": "file is not JSON",
        "lang_file_r_no_version": "no version",
        "lang_file_r_version": "version is not 3",
        "lang_file_r_value": "value of \"{name}\" is not a string",
        "status_batch_pack": "Exporting: {done} of {total} ({pdone} of {ptotal})…",
    },
    "zh": {
        "title_explain": "导出 AutoClaw 和 ZCode 对话",
        "lang_label": "语言：",
        "search": "搜索对话：",
        "refresh": "更新SQL数据库",
        "col_project": "项目",
        "col_title": "对话",
        "col_updated": "更新时间",
        "col_created": "创建时间",
        "col_requests": "数",
        "col_tokens": "令牌",
        "row_ctx": "仅当前上下文",
        "btn_as_model": "预设：模型的当前上下文",
        "status_preset_applied": "已应用「模型的当前上下文」预设：上下文切片，工具开，回复关。",
        "col_type": "类型",
        "col_project_more": "•",
        "group_options": "导出选项",
        "lbl_format": "格式：",
        "row_copy_files": "复制对话文件",
        "row_tools": "添加工具调用",
        "row_narration": "中间回复",
        "row_all_files": "显示服务文件",
        "row_bom": "UTF-8 Byte Order Mark",
        "lbl_tool_limit": "结果最大长度（字符）",
        "btn_browse": "选择…",
        "btn_donate": "Vadim R.M. - Donate",  # статично на всех языках (раунд 8)
        "btn_output_folder": "导出文件夹",
        "btn_db": "SQL数据库路径",
        "msg_import_ask": "没有 {mode} 数据的本地副本，要导入吗？",
        "msg_import_missing": "没有 {mode} 数据的本地副本——无法导入，需要「SQL数据库路径」！",
        "msg_master_missing": "未找到 {mode} 主数据库——请指定「SQL数据库路径」；聊天仍可从本地副本使用",
        "msg_bad_outdir": "导出文件夹无效",
        "msg_long_strings": "文件中的字符串过长：{files}",
        "m_copy": "复制",
        "m_paste": "粘贴",
        "m_cut": "剪切",
        "m_select_all": "全选",
        "dlg_ok": "确定",
        "dlg_yes": "是",
        "dlg_no": "否",
        "m_copy_item": "复制文本：{text}",
        "m_copy_title": "复制窗口标题文本：{text}",
        "m_copy_chatlist": "复制标题和聊天列表",
        "msg_only_main": "仅找到一台（主）ZCode 聊天数据库",
        "msg_cfg_reset": "配置已重置为初始状态——请设置「SQL数据库路径」",
        "msg_last_mode_err": "配置中的模式设置已损坏——已打开 AutoClaw 模式",
        "msg_cfg_corrupt": "ExportChat.cfg 已损坏——已存为 .err，设置已重新创建",
        "status_copy_of": "副本来自 {when}",
        "status_import_done": "副本已导入",
        "status_import_self": "不能将数据库复制到自身",
        "status_import_minimal": "副本已导入；未找到附属文件——旧文件已移入备份，功能将受限",
        "err_not_main_file": "所选文件不是主数据库文件——需要 {name}",
        "err_import": "数据库导入失败：{msg}",
        "btn_close": "关闭",
        "btn_select_all": "全选",
        "btn_clear_all": "取消选择",
        "btn_export_selected": "导出所选对话",
        "btn_stop_export": "中止导出",
        "chk_single": "导出为一个文件",
        "chk_hidden": "显示隐藏对话",
        "btn_open_folder": "打开导出文件夹",
        "btn_site": "Vadim R.M. - vmgames.com",
        "status_select_row": "请至少勾选一个对话和一个格式。",
        "status_loading": "正在加载对话列表…",
        "status_busy_wait": "程序忙 — 请稍候，结束后列表会自动刷新",
        "status_batch": "导出：{done}/{total}…",
        "status_batch_done": "完成：{ok} 个文件，{err} 个错误",
        "status_batch_stopped": "导出已中止：共 {total} 个文件，已完成 {ok} 个，{err} 个错误",
        "status_stop_failed": "导出已中止，但无法终止卡住的工作线程——请重启程序",
        "status_loaded": "对话数：{n}",
        "status_mode_unsupported": "「Zcode Chats」模式暂不支持。",
        "err_batch": "导出错误（{n}）：",
        "err_db_none": "未找到数据库——请在“SQL 数据库”字段中指定路径。",
        "err_db_missing": "未找到数据库文件：{path}",
        "dbp_missing": "未找到 db_profiles.cfg——已在程序旁写入出厂的数据库路径文件。",
        "dbp_corrupt": "db_profiles.cfg 已损坏——损坏文件已存为 db_profiles.cfg.err，并写入了出厂文件。",
        "status_db2_exported": "SQL 数据库已导出（2 个文件）：{path}",
        # WT19 (2.25b)：状态栏中的语言文件错误；业主批准的文本，
        # 2026-11-30 —— 单行（2.29b：{num} 字段——损坏文件的编号，bug36）
        "lang_file_error": "语言文件 {file} 已损坏：{reason}——使用内置语言",
        # 2.30b (bug38)：同一编号下有两个文件——按字母顺序读取第一个，
        # 不读取第二个；业主批准的文本，字段 {num}——编号，{used}——读取的
        # 文件，{skipped}——不读取的文件
        "lang_file_duplicate": "编号 {num} 有两个语言文件：读取 {used}，不读取 {skipped}",
        "confirm_exit_title": "导出正在进行",
        "confirm_exit_msg": "导出仍在进行。中断并退出？",
        "dlg_pick_folder": "选择导出文件夹",
        "dlg_pick_db": "选择 runtime.sqlite",
        # S1 (2.22b)：状态栏中的“安静位置”警告；业主批准的文本，
        # 与导出标签一致（backend/labels.py，warn_* 键）
        "warn_no_table": "数据库里没有表“{name}”——应用可能已更新",
        "warn_no_column": "表“{table}”里没有列“{name}”——应用可能已更新",
        "warn_unknown_kind": "数据库里遇到不认识的类型“{kind}”——应用可能已更新",
        "warn_index_unreadable": "ZCode 任务索引读不了——项目名取自文件夹路径；应用可能已更新",
        # 2.29b (bug28)：见上方俄语注释
        "job_all_in_one": "全部写入一个文件",
        "err_unknown_job": "未知任务类型：{kind}",
        "err_unknown_mode": "未知模式：{mode}",
        "err_db_read": "无法将文件读取为 SQLite 数据库（{exc}）：{master}",
        # 2.32b（计划 Р6.1.25.，所有者 2026-12-12 回答“全部同意”）：关于语言
        # 文件的消息指出文件名和原因；版本号大于 3——文件比程序新。
        # 新键放在注册表末尾
        "lang_file_newer": "语言文件 {file} 比程序新——不使用它",
        "lang_file_r_read": "文件无法读取",
        "lang_file_r_json": "文件不是 JSON",
        "lang_file_r_no_version": "没有版本号",
        "lang_file_r_version": "版本不是 3",
        "lang_file_r_value": "“{name}”的值不是字符串",
        "status_batch_pack": "导出：{done}/{total}（{pdone}/{ptotal}）…",
    },
}

# Встроенный запас окна — по НОМЕРУ (5.3): 96 ключей интерфейса
# (2.32b, Р6.1.25.: было 90 — +6 ключей сообщений о языковом файле:
# lang_file_newer и пять причин lang_file_r_*; 2.30b, bug38:
# + lang_file_duplicate; WT26: + row_copy_files), ключ
# имени lang_name («ru»/«en»/«zh») и пять warn_* из labels.BUILTIN
# номера (тексты warn_* живут только там; здесь — тот же запас).
BUILTIN: dict[str, dict[str, str]] = {}
for _num, _name in (("1", "ru"), ("2", "en"), ("3", "zh")):
    _table = dict(_WINDOW_TEXTS[_name])
    _table["lang_name"] = _name
    for _key, _value in labels.BUILTIN[_num].items():
        if _key.startswith("warn_"):
            _table[_key] = _value
    BUILTIN[_num] = _table

# Текущий слот, его таблица строк, доступные слоты (номер → краткое имя),
# словари файлов (номер → «ключ: строка»), номера битых файлов (сообщение
# окну) и их подробности (2.32b, Р6.1.25.: номер → (имя файла, код
# причины, ключ значения) — сообщение называет файл и причину), файлы, не
# читаемые из-за повторного номера (2.30b, bug38: (номер, имя читаемого,
# имя нечитаемого) — сообщение окну), файлы новее программы (2.32b,
# Р6.1.25., п. «г»: (номер, имя файла) — сообщение без слова «битый»),
# и номер из настроек (меняется только ручным выбором); заполняются
# refresh(), до него — русский встроенный запас.
_current = "1"
_runtime: dict[str, str] | None = None
_available: dict[str, str] = {}
_files: dict[str, dict[str, str]] = {}
_broken: tuple[str, ...] = ()
_broken_info: dict[str, tuple[str, str, str]] = {}
_duplicates: tuple[tuple[str, str, str], ...] = ()
_newer: tuple[tuple[str, str], ...] = ()
_settings_num = "1"
_available_paths: dict[str, str] = {}   # слот → имя читанного файла (2.35rc)

# Коды причин битого языкового файла (2.32b, Р6.1.25.) → ключи надписей
# окна; текст причины подставляется в lang_file_error полем {reason}
_FILE_REASONS = {
    "read": "lang_file_r_read",          # не открывается / не текст UTF-8
    "json": "lang_file_r_json",          # не JSON (и не JSON-объект)
    "no_version": "lang_file_r_no_version",  # «_version» нет
    "version": "lang_file_r_version",    # «_version» не 3
    "value": "lang_file_r_value",        # значение не строка ({name})
}


def external_matches(num: str) -> list[Path]:
    """Все файлы слота num по правилу имён «lang*.N» — по алфавиту имён
    (простое сравнение строк): первый читается (external_path), каждый
    прочий не читается — и о нём окну сообщается (2.30b, bug38; refresh
    собирает их в duplicate_skips)."""
    return sorted(config.config_dir().glob(f"lang*.{num}"),
                  key=lambda p: p.name)


def external_path(num: str) -> Path:
    """Файл слота по правилу имён «lang*.N» (решение владельца
    03.12.2026): рядом с программой (config.config_dir()) имя начинается
    с «lang», дальше — любые буквы, знаки и пробелы, расширение — .N
    (номер языка — расширение). Файл — «lang_russian.1», «lang.1»,
    «lang old chinesse.3» — годятся. Под один номер подходят два файла —
    берётся тот, чьё имя идёт первым по алфавиту (простое сравнение
    строк), второй не читается (2.30b, bug38: не молча — о каждом
    нечитаемом сообщается, duplicate_skips). Такого файла нет — путь
    «lang.N» (несуществующий: read_slot даст «нет»)."""
    matches = external_matches(num)
    return matches[0] if matches else config.config_dir() / f"lang.{num}"


def required_file_keys(num: str) -> set[str]:
    """Полный набор ключей языкового файла номера (215; 2.38rc, доделка 18.12.2026: было 214 —
    +status_batch_pack — прогресс пака «в один файл»;
    2.34b: было
    209 — +exp_zc_files_created («создано моделью {n}» в строке
    «Файлы» шапки ZCode); 2.33b, bug66:
    было 211 — −exp_chat_files_earlier («скопировано ранее» убрано),
    −warn_file_unread («файл не прочитан» убрано);
    2.32b, Р6.1.25.:
    было 205 — +6 ключей окна: lang_file_newer и пять причин
    lang_file_r_*; 2.32b, bug63 «б»: было 204 — +exp_chat_files_earlier;
    2.31b, WT24:
    было 199 — добавлены exp_chat_files_line, exp_file_missing,
    exp_file_too_large, fmt_chat_files_copied; 2.31b, bug50: было
    195 — +4 примечания развёртывания для AutoClaw; 2.30b, WT28: было
    192 — три ключа кнопки «Прервать экспорт»: btn_stop_export,
    status_batch_stopped, status_stop_failed; 2.30b, bug38: было 186 —
    добавлен ключ окна lang_file_duplicate;
    WT31: + 4 примечания развёртывания свёрнутого промпта; WT26: +
    row_copy_files): служебные «_version» и «lang_name», 98 ключей окна
    (включая warn_*), 117 ключей экспорта (labels.BUILTIN, включая
    warn_* — они в обоих запасах) и 32 ключа оформления fmt_*
    (labels.FMT — тоже в запасе).
    2.30b (языковые файлы): набор опорный, НЕ «обязательный» — файла без
    части этих ключей это не ломает: недостающие надписи берутся из
    встроенного английского (решение владельца 09.12.2026). Набор нужен
    для сборки заводского файла и проверок равенства «запас = файл»."""
    return {"_version"} | set(BUILTIN[num]) | set(labels.BUILTIN[num])


def migrate_old_files() -> None:
    """Прежние файлы пользователей — в имена по правилу «lang*.N»
    (2.28b): lang_ru.cfg → lang_ru.1, lang_en.cfg → lang_en.2,
    lang_zh.cfg → lang_zh.3 — имя сохраняется, расширение становится
    номером. ТОЛЬКО когда файла с таким именем ещё нет и старый файл
    ЦЕЛЫЙ — тем же читателем, что и слот (_read_lang_file: состояние
    «новый»; 2.30b, bug39 — прежде переносясь, файл двухстрочного
    формата оставался под прежним именем, его никто не читал; 2.32b,
    bug59 — старых форматов больше нет, прежний файл старого формата
    битый и не переименовывается). Переименование os.replace,
    БАЙТЫ файла не меняются (комментарии «// …» и прочее содержимое
    остаются): дальше файл читается по общим правилам. Битый старый
    файл не переименовывается вовсе. Если lang_ru.1 (и прочие цели)
    уже есть — прежний файл не трогается."""
    for num, old in OLD_NAMES.items():
        old_path = config.config_dir() / old
        new_path = config.config_dir() / f"{Path(old).stem}.{num}"
        if not old_path.is_file() or new_path.exists():
            continue
        if _read_lang_file(old_path, num)[0] != "новый":
            continue  # битый или «новее» старый файл остаётся как есть
        os.replace(old_path, new_path)
        # читатель мог записать прежнее имя в реестр длинных строк
        # (clip_long) — файла с таким именем больше нет
        if old in config.LONG_STRING_FILES:
            config.LONG_STRING_FILES.remove(old)


def read_slot(num: str) -> tuple[str, str, dict[str, str] | None]:
    """Прочитать слот lang.N: файл слота (external_path — первый по
    алфавиту из «lang*.N») — читателем _read_lang_file; файла нет —
    («нет», "", None). Возвращает (состояние, краткое имя, словарь
    «ключ: строка») — первые три элемента ответа читателя (четвёртый —
    причина — попадает в сообщения через refresh; состояния «битый» и
    «новее»)."""
    path = external_path(num)
    if not path.is_file():
        return "нет", "", None
    state, name, data, _reason = _read_lang_file(path, num)
    return state, name, data


def _read_lang_file(path: Path, num: str) -> tuple[
        str, str, dict[str, str] | None, tuple[str, str]]:
    """Прочитать языковой файл path слота num; возвращает (состояние,
    краткое имя, словарь «ключ: строка», причина); имя и словарь — только у
    целого файла (у «битого» и «новее» — пустая строка и None). Причина —
    кортеж (код, ключ значения): («read» — не читается/не UTF-8; «json» —
    не JSON и не JSON-объект; «no_version» — нет «_version»; «version» —
    версия не 3; «value» — значение не строка, второй элемент — имя
    ключа); у целого файла — («», «») (2.32b, Р6.1.25. — «все да»
    12.12.2026: сообщение называет файл и причину; ключи надписей причин —
    lang_file_r_*).

    2.32b (bug59, решение владельца 11.12.2026 — план Р6.2.30., «с нуля»):
    старых форматов языкового файла больше НЕТ — файл без «_version»
    и файл с другим номером версии битые. Прежде они читались как «старый
    формат» без сообщения (голый JSON, версии 1–2, две служебные строки).
    2.32b (Р6.1.25., п. «г»): номер версии БОЛЬШЕ 3 — файл от более новой
    программы, состояние «новее»: язык файла не применяется, как битый,
    но слово «битый» в сообщении не звучит (ключ lang_file_newer).

    Состояния: «нет» (файла нет — read_slot), «битый», «новее», «новый»
    (целый). Порядок разбора (владелец):
    шаг 1 — открыть и прочитать: файл не открывается или это не текст
    UTF-8 — битый (причина «read»);
    шаг 2 — разобрать как JSON-объект (комментарии «// …» разрешены) и
    посмотреть «_version»: номера версии нет — битый (п. 1); номер
    больше FILE_FORMAT — «новее» (п. «г»); номер не равен FILE_FORMAT —
    битый (п. 2); иначе целостность — _check_new (пп. 3–4);
    не JSON-объект — битый (причина «json»)."""
    try:
        text = path.read_text(encoding="utf-8-sig")     # шаг 1
    except (OSError, UnicodeDecodeError):
        return "битый", "", None, ("read", "")
    try:
        raw = json.loads(config.strip_json_comments(text))   # шаг 2
    except json.JSONDecodeError:
        return "битый", "", None, ("json", "")
    if not isinstance(raw, dict):
        return "битый", "", None, ("json", "")
    ver = raw.get("_version")
    if ver is None or isinstance(ver, bool) or not isinstance(ver, int):
        return "битый", "", None, ("no_version", "")     # п. 1: версии нет
    if ver > FILE_FORMAT:
        return "новее", "", None, ("", "")   # п. «г»: файл новее программы
    if ver != FILE_FORMAT:
        return "битый", "", None, ("version", "")        # п. 2: не 3
    return _check_new(raw, num, path)    # пп. 3–4


def _check_new(raw: dict, num: str,
               path: Path) -> tuple[str, str, dict[str, str] | None,
                                    tuple[str, str]]:
    """Целостность файла формата FILE_FORMAT (2.29b; 2.32b, bug59 — по
    списку владельца, план Р6.2.30.): каждое значение — строка, ЛЮБАЯ:
    пустая строка — тоже значение (решение владельца 30.11.2026: «если
    ключ есть — любое значение — норма, хоть пустота»; пустая форма слова
    или разделитель печатается пустыми). Лишние ключи не мешают.
    2.30b (языковые файлы): проверки «все ключи на месте» нет — файл без
    части текстовых ключей (в том числе без всех новых) целый: язык файла
    программе неизвестен, и недостающую надпись всегда заменяет
    встроенный английский (номер 2), каким бы ни был номер файла, —
    таблицы собирают set_runtime и _set_engine_tables (решение владельца
    09.12.2026: «если там нет нужного ключа - текст всегда берётся из
    внутреннего английского»; правило постоянное, и для релиза тоже).
    «lang_name» — имя для поля «Язык»: строки не из одних пробелов —
    оно и есть; пустая строка или одни пробелы — НЕ ошибка (2.32b, п. 3
    владельца): на её месте номер файла («1», «2», «3»). Прежде пустое
    имя делало файл битым.
    Битым файл делает: значение не строка (п. 4) — причина («value», имя
    ключа).
    Целый — («новый», имя, словарь всех строк файла, значения обрезаны
    clip_long, причина («», «»))."""
    name = raw.get("lang_name")
    if not isinstance(name, str) or not name.strip():
        name = num
    for key, value in raw.items():
        if key == "_version":
            continue
        if not isinstance(value, str):
            return "битый", "", None, ("value", key)
    data = {k: config.clip_long(v, path.name) for k, v in raw.items()
            if isinstance(v, str)}
    return "новый", name, data, ("", "")
def refresh(num: str = "1", chosen: bool = False) -> bool:
    """Пересчитать языковые файлы и установить язык (WT19; WT20 — формат;
    2.29b — правило старта, bug36). num — номер из настроек; chosen —
    ручной выбор в поле «Язык» (set_lang).

    Алгоритм (решение владельца 04.12.2026):
    0) прежние файлы переименовываются в lang.N (migrate_old_files —
       байты файлов не меняются);
    1) слоты 1–3 читаются НЕЗАВИСИМО: целые — в доступные (их таблицы
       задаются движкам; файл без части текстовых ключей тоже целый —
       2.30b, языковые файлы, недостающие надписи его таблиц —
       встроенный английский), битые (файл есть, не читается) —
       в _broken, отсутствующие — ни туда ни туда;
    2) текущий номер: файл num целый — номер num; иначе:
       - ручной выбор (chosen) — встроенный запас выбранного номера
         (set_runtime(num) — таблица без файла; в поле 2.35rc только
         целые файлы, поэтому выбор «мимо файла» — не из окна);
       - старт из настроек — 2.35rc (bug76): ПЕРВЫЙ доступный целый
         файл по порядку номеров (set_runtime этого номера — файл, не
         встроенный запас); целых файлов нет вовсе — встроенный
         АНГЛИЙСКИЙ: номер «2» (окно и все сообщения — на встроенном
         английском, пока пользователь сам не выберет язык);
    3) номер в настройках (_settings_num, его пишет persist) — num при
       каждом refresh; меняется фактически только ручным выбором
       (старт передаёт номер из настроек);
    4) битые файлы — сообщение окну (broken_slots, ключ lang_file_error
       с полями {num}, {file} — имя файла, {reason} — причина, 2.32b
       Р6.1.25.); отсутствующий файл — не ошибка;
    5) 2.30b (bug38): под одним номером несколько файлов «lang*.N» —
       читается первый по алфавиту (как прежде), каждый прочий — в
       _duplicates (duplicate_skips: номер, имя читаемого, имя
       нечитаемого) — сообщение окну, ключ lang_file_duplicate;
    6) 2.32b (Р6.1.25., п. «г»): файл с «_version» больше FILE_FORMAT —
       в _newer (newer_slots: номер, имя файла) — отдельное сообщение
       lang_file_newer, слова «битый» в нём нет; язык файла не
       применяется.
    Сообщения всех видов собирает file_notes(). Возвращает True, если
    есть хотя бы один битый файл или файл новее программы (файл, не
    читаемый из-за повторного номера, в счёт не входит — его не читали)."""
    global _available, _files, _broken, _broken_info, _duplicates, \
        _newer, _settings_num, _available_paths
    migrate_old_files()
    available: dict[str, str] = {}
    files: dict[str, dict[str, str]] = {}
    broken: list[str] = []
    broken_info: dict[str, tuple[str, str, str]] = {}
    duplicates: list[tuple[str, str, str]] = []
    newer: list[tuple[str, str]] = []
    for slot in LANG_SLOTS:
        matches = external_matches(slot)
        duplicates.extend((slot, matches[0].name, skipped.name)
                          for skipped in matches[1:])
        if matches and matches[0].is_file():
            state, name, data, reason = _read_lang_file(matches[0], slot)
        else:
            state, name, data, reason = "нет", "", None, ("", "")
        if state == "битый":
            broken.append(slot)
            broken_info[slot] = (matches[0].name, reason[0], reason[1])
        elif state == "новее":
            newer.append((slot, matches[0].name))
        elif state != "нет":
            available[slot] = name
            files[slot] = data or {}
    _available, _files, _broken = available, files, tuple(broken)
    _broken_info = broken_info
    _duplicates = tuple(duplicates)
    _newer = tuple(newer)
    _available_paths = {slot: external_path(slot).name for slot in available}
    _settings_num = num if num in LANG_SLOTS else "1"
    _set_engine_tables()
    num = _settings_num
    if num in files:
        set_runtime(num)
    elif chosen:
        set_runtime(num)      # встроенный запас выбранного номера
    elif available:
        # 2.35rc (bug76): язык из настроек недоступен — первый целый
        # файл по порядку номеров
        set_runtime(next(slot for slot in LANG_SLOTS if slot in files))
    else:
        set_runtime("2")      # старт без целых файлов — встроенный английский
    return bool(broken or newer)


def broken_slots() -> tuple[str, ...]:
    """Номера БИТЫХ языковых файлов (файл есть, но не читается) после
    последнего refresh — окно показывает по ним сообщение lang_file_error;
    отсутствующие файлы сюда не попадают (2.29b, bug36)."""
    return _broken


def duplicate_skips() -> tuple[tuple[str, str, str], ...]:
    """Файлы, НЕ читаемые из-за повторного номера, после последнего
    refresh (2.30b, bug38): по кортежу (номер, имя читаемого файла, имя
    нечитаемого) на каждый нечитаемый файл — первый по алфавиту читается,
    прочие под этим номером молча пропускались прежде. Окно показывает по
    ним сообщение lang_file_duplicate (file_notes)."""
    return _duplicates


def file_notes() -> list[str]:
    """Сообщения о языковых файлах после последнего refresh — на ТЕКУЩЕМ
    языке (tr: язык окна; при старте с битым файлом текущего номера —
    встроенный английский, как правило 2.29b), по одному на каждый файл,
    по порядку номеров (2.30b, bug37/bug38; 2.32b, Р6.1.25.): битый —
    lang_file_error (поля num, file — имя файла, reason — причина,
    тексты lang_file_r_*); не читаемый из-за повторного номера —
    lang_file_duplicate (поля num, used, skipped); новее программы —
    lang_file_newer (поля num, file; слова «битый» нет). Пусто — файлов
    без замечаний нет. Окно показывает список сразу при старте (жёлтой
    стартовой заметкой), он переживает первую загрузку списка, и заново —
    при смене языка."""
    out: list[str] = []
    for slot in LANG_SLOTS:
        if slot in _broken:
            fname, code, vkey = _broken_info.get(slot, ("", "", ""))
            reason = tr(_FILE_REASONS[code], name=vkey) \
                if code in _FILE_REASONS else ""
            out.append(tr("lang_file_error", num=slot, file=fname,
                          reason=reason))
        out.extend(tr("lang_file_duplicate", num=slot, used=used,
                      skipped=skipped)
                   for num, used, skipped in _duplicates if num == slot)
        out.extend(tr("lang_file_newer", num=new_num, file=new_file)
                   for new_num, new_file in _newer if new_num == slot)
    return out


def newer_slots() -> tuple[tuple[str, str], ...]:
    """Файлы НОВЕЕ программы («_version» больше FILE_FORMAT) после
    последнего refresh (2.32b, Р6.1.25., п. «г»): по кортежу (номер,
    имя файла) на каждый. Язык файла не применяется, как у битого, но
    это не поломка: файл от более новой программы — сообщение
    lang_file_newer (file_notes), слова «битый» в нём нет."""
    return _newer


def settings_lang() -> str:
    """Номер языка в НАСТРОЙКАХ: при старте — номер, переданный refresh,
    дальше меняется только ручным выбором (set_lang); persist пишет его,
    поэтому битый файл текущего номера не переписывает выбор (2.29b,
    bug36)."""
    return _settings_num


def _set_engine_tables() -> None:
    """Таблицы надписей движков (5.4): файла номера нет — встроенный
    запас номера; файл загружен — встроенный АНГЛИЙСКИЙ (номер 2) +
    ключи экспорта и оформления из файла (exp_*/warn_*/fmt_*): язык
    файла программе неизвестен, поэтому недостающая надпись всегда
    английская, каким бы ни был номер файла (2.30b, языковые файлы;
    решение владельца 09.12.2026 — правило постоянное, и для релиза
    тоже). Таблица задаётся одной ссылкой (set_runtime_tables) —
    подмена атомарна: экспорт идёт в рабочем потоке."""
    tables = {}
    for num in LANG_SLOTS:
        data = _files.get(num)
        if data is None:                  # файла нет — запас номера
            tables[num] = dict(labels.BUILTIN[num])
        else:
            merged = dict(labels.BUILTIN["2"])   # недостающие — английский
            merged.update({k: v for k, v in data.items()
                           if k.startswith(("exp_", "warn_", "fmt_"))})
            tables[num] = merged
    labels.set_runtime_tables(tables)


def set_runtime(num: str) -> None:
    """Установить текущий слот num и пересобрать оперативную таблицу
    строк окна: файла номера нет — встроенный запас номера; файл
    загружен — встроенный АНГЛИЙСКИЙ (номер 2) + все строки файла:
    недостающий ключ файла всегда английский, каким бы ни был номер
    файла (2.30b, языковые файлы; решение владельца 09.12.2026).
    Пустая строка файла остаётся в таблице значением — подмену пустой
    надписи запасом делает tr, как прежде. Номер всегда из 1/2/3."""
    global _current, _runtime
    _current = num
    data = _files.get(num)
    if data is None:                      # файла нет — запас номера
        table = dict(BUILTIN[num])
    else:
        table = dict(BUILTIN["2"])        # недостающие ключи — английский
        table.update(data)                # строки файла — поверх запаса
    _runtime = table


def set_lang(num: str = "1") -> bool:
    """Сменить язык интерфейса РУЧНЫМ выбором (поле «Язык»): пересчёт
    файлов внутри refresh; номер пишется в настройки (persist читает
    settings_lang). Целого файла выбранного номера нет — встроенный
    запас выбранного номера (2.29b: выбор «ru» при битом lang.1 —
    русский интерфейс). Возвращает True, если есть битые файлы или
    файлы новее программы (refresh).
    2.30b (bug37): файлы читаются заново при каждом выборе — окно
    показывает результат (битые — file_notes) и сообщения о файлах на
    новом языке: файл мог испортиться при работающей программе."""
    return refresh(num, chosen=True)


def current_lang() -> str:
    """Текущий язык интерфейса — НОМЕР файла («1»/«2»/«3»; до первого
    refresh — «1»)."""
    return _current


def offered_slots() -> tuple[str, ...]:
    """Слоты, которые предлагает поле «Язык» (2.35rc, bug76): только
    слоты с ЦЕЛЫМ языковым файлом рядом с программой, по порядку
    номеров; встроенный текст номера без файла не предлагается
    (замечание владельца 17.12.2026: при одном файле lang.1 остальные
    два языка не должны быть доступны). Целых файлов нет вовсе — все
    три слота (встроенные запасы: иначе переключаться не на что —
    решение чата планирования 17.12.2026). Битый файл и файл новее
    программы не предлагаются — как и отсутствующий. До первого
    refresh — все три."""
    slots = tuple(slot for slot in LANG_SLOTS if slot in _available)
    return slots or LANG_SLOTS


def scan_available() -> dict[str, str]:
    """Целые языковые файлы по слотам — как на диску СЕЙЧАС (2.35rc,
    bug76): чтение без смены языка и таблиц (состояние модуля не
    меняется). Файл, прочитанный последним refresh с того же пути, не
    перечитывается. Нужно полю «Язык»: файл могли добавить или починить
    при работающей программе — прежде такое имя всегда было в поле
    (встроенное), теперь его берут с диска при открытии списка
    (scan_lang_names)."""
    out: dict[str, str] = {}
    for slot in LANG_SLOTS:
        path = external_path(slot)
        if not path.is_file():
            continue
        if slot in _available and _available_paths.get(slot) == path.name:
            out[slot] = _available[slot]
            continue
        state, name, data = read_slot(slot)
        if state not in ("нет", "битый", "новее"):
            out[slot] = name
    return out


def _names_for(available: dict[str, str]) -> dict[str, str]:
    """Имена слотов с целым файлом (available: слот → «lang_name»), по
    порядку номеров; пусто — все три встроенных. Целый файл — его имя,
    без целых файлов — встроенное имя номера (SLOT_SHORT: ru/en/zh);
    одинаковые имена — с номером файла: «ru 1», «ru 2» (решение
    владельца 03.12.2026). Имена файлов не сравниваются с образцом —
    любые."""
    slots = tuple(slot for slot in LANG_SLOTS if slot in available)
    names = {slot: (available.get(slot) or SLOT_SHORT[slot])
             for slot in (slots or LANG_SLOTS)}
    counts: dict[str, int] = {}
    for name in names.values():
        counts[name] = counts.get(name, 0) + 1
    return {slot: (f"{name} {slot}" if counts[name] > 1 else name)
            for slot, name in names.items()}


def scan_lang_names() -> tuple[str, ...]:
    """Имена для списка поля «Язык» по файлам на диску СЕЙЧАС (2.35rc,
    bug76) — окно обновляет список при открытии поля; без перечитывания
    только что читанного файла (scan_available)."""
    display = _names_for(scan_available())
    return tuple(display[slot] for slot in display)


def _display_names() -> dict[str, str]:
    """Имена offered_slots для поля «Язык» (2.29b — правило старта,
    bug36; 2.35rc — только слоты с целым файлом, кроме случая «целых
    файлов нет вообще») — по последнему refresh; правила имён —
    _names_for."""
    return _names_for(_available)


def current_name() -> str:
    """Имя текущего номера для поля «Язык»: lang_name его целого файла
    или встроенное имя номера, если файла нет или он битый (у одинаковых
    имён — с номером файла: «ru 2»)."""
    return _display_names().get(_current, SLOT_SHORT.get(_current, ""))


def lang_names() -> tuple[str, ...]:
    """Имена для списка поля «Язык» — только offered_slots (2.35rc,
    bug76): целые файлы — их имена; одинаковые — с номером файла («ru
    1», «ru 2»). Целых файлов нет вообще — три встроенных имени (ru,
    en, zh), как прежде (2.29b)."""
    display = _display_names()
    return tuple(display[slot] for slot in offered_slots())


def num_of_name(short: str) -> str:
    """Номер слота по имени из поля — точное совпадение текста, включая
    номер файла («ru 2»); первый совпавший среди предложенных. Не найдено
    — 2.35rc (bug76): имя ищется среди файлов на диске сейчас (файл
    могли добавить при работающей программе — список поля обновляется
    при открытии, scan_lang_names); и там нет — «1»."""
    display = _display_names()
    for slot in offered_slots():
        if display.get(slot) == short:
            return slot
    display = _names_for(scan_available())
    for slot in display:
        if display[slot] == short:
            return slot
    return "1"


def tr(key: str, **kwargs: str | int) -> str:
    """Строка интерфейса по ключу на текущем языке, с подстановкой аргументов.

    Алгоритм:
    1) взять строку из оперативной таблицы (запас номера или встроенный
       английский + строки файла — см. set_runtime); нет такого ключа
       (или значение пустое) — из встроенного английского (номер 2):
       запас недостающих ключей не зависит от номера файла, язык файла
       программе неизвестен (2.30b, языковые файлы; решение владельца
       09.12.2026); нет и там — сам ключ: ошибка в имени ключа видна
       сразу, программа не падает;
    2) переданы аргументы — подставить их в фигурные скобки (format);
    3) ошибка подстановки (в правленом внешнем файле «срезаны» скобки или
       не хватает имени) — вернуть строку как есть: правленый файл не
       должен ронять программу.
    """
    value = (_runtime or {}).get(key) or BUILTIN["2"].get(key, key)
    try:
        return value.format(**kwargs) if kwargs else value
    except (KeyError, IndexError, ValueError):
        # правленый внешний файл со «срезанными» скобками не должен
        # ронять программу — возвращаем строку как есть
        return value


def tr_for(num: str, key: str, **kwargs: str | int) -> str:
    """Текст по ключу на языке-НОМЕРЕ — для РАБОЧЕГО потока (2.29b,
    bug28: ошибки заданий и импорта переводятся в потоке, язык — номер
    из задания). Алгоритм — как у tr, только таблица не текущего номера,
    а заданного: файла номера нет — встроенный запас номера — окно
    (BUILTIN) и экспорт (labels.BUILTIN, ключи exp_*/fmt_*, как у
    движков); файл загружен — его строки, а недостающий (или пустой)
    ключ — из встроенного английского (номер 2), каким бы ни был номер
    файла (2.30b, языковые файлы; решение владельца 09.12.2026); нет
    и там — сам ключ. Словари refresh заменяет одной ссылкой — чтение
    из потока безопасно."""
    data = _files.get(num)
    if data is None:                      # файла нет — запас номера
        value = (BUILTIN[num].get(key)
                 or labels.BUILTIN[num].get(key, key))
    elif data.get(key):                   # непустая строка файла
        value = data[key]
    else:                                 # нет/пусто в файле — английский
        value = (BUILTIN["2"].get(key)
                 or labels.BUILTIN["2"].get(key, key))
    try:
        return value.format(**kwargs) if kwargs else value
    except (KeyError, IndexError, ValueError):
        return value


def factory_text(num: str) -> str:
    """Заводской текст lang.N (WT20; формат 3 — 2.29b): JSON нового
    формата с комментариями-разделами — «_version» (номер формата),
    «lang_name» (заводское краткое имя: ru/en/zh), дальше все тексты
    программы: окно (98 надписей, включая 5 предупреждений warn_*;
    2.38rc, доделка 18.12.2026: +status_batch_pack — прогресс пака
    «в один файл»;
    2.32b, Р6.1.25.: +6 ключей сообщений о языковом файле —
    lang_file_newer и пять причин lang_file_r_*; с 2.30b, WT28 —
    надписи кнопки «Прервать экспорт»: btn_stop_export,
    status_batch_stopped, status_stop_failed), оформление
    чисел и слов (32 ключа fmt_* — доправка 2.38rc: +3 ключа подписи
    пределов модели; с 2.31b итог копирования файлов
    чата WT24), файлы экспорта общее (37 exp_ — с 2.31b: строка «Файлы
    чата» шапки и пометки недоступного/крупного файла, WT24),
    AutoClaw (19 exp_ac_ — с 2.31b примечания развёртывания свёрнутого
    промпта bug50, тексты ZCode), ZCode (26 exp_zc_ — с 2.30b примечания
    развёртывания свёрнутого промпта). Тексты — дословно
    встроенного запаса номера.

    Тот же текст генерируется в lang.N в build/factory; test_release
    сверяет файлы поставки с этой функцией: изменился заводской текст —
    перегенерируй файлы.
    """
    window = {k: v for k, v in BUILTIN[num].items() if k != "lang_name"}
    export = labels.BUILTIN[num]
    fmt = {k: v for k, v in export.items() if k.startswith("fmt_")}
    common = {k: v for k, v in export.items()
              if k.startswith("exp_")
              and not k.startswith(("exp_ac_", "exp_zc_"))}
    groups = (
        ("// --- окно --- (надписи окна и предупреждения warn_* — "
         "окно и файлы экспорта читают одни и те же ключи)", window),
        ("// --- оформление чисел и слов --- (32 ключа fmt_*: "
         "разделители тысяч и дроби, буквы К/М, единицы времени, формы "
         "слов и правило их выбора fmt_plural_rule, шаблоны строк шапки "
         "с полями в фигурных скобках; пустое значение — норма: печатается "
         "пустым; непонятное правило — всегда первая форма)", fmt),
        ("// --- файлы экспорта, общее ---", common),
        ("// --- файлы экспорта AutoClaw ---",
         {k: v for k, v in export.items() if k.startswith("exp_ac_")}),
        ("// --- файлы экспорта ZCode ---",
         {k: v for k, v in export.items() if k.startswith("exp_zc_")}),
    )

    def lines_of(items: dict[str, str]) -> list[str]:
        return [f'  {json.dumps(k, ensure_ascii=False)}: '
                f'{json.dumps(v, ensure_ascii=False)},'
                for k, v in items.items()]

    out = ["{",
           f'  "_version": {FILE_FORMAT},',
           f'  "lang_name": {json.dumps(SLOT_SHORT[num], ensure_ascii=False)},']
    for title, items in groups:
        out.append("")
        out.append(title)
        out.extend(lines_of(items))
    for i in range(len(out) - 1, -1, -1):     # запятой после последнего нет
        if out[i].rstrip().endswith(","):
            out[i] = out[i].rstrip()[:-1]
            break
    out.append("}")
    return "\n".join(out) + "\n"


def write_factory(num: str, path: Path) -> None:
    """Записывает заводской языковый файл слота (UTF-8 с BOM).

    Алгоритм: создать папку при необходимости; записать factory_text(num).
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(factory_text(num), encoding="utf-8-sig")


# Оперативная память до первого refresh — встроенные строки русского
# (языковые файлы читаются в refresh, при старте и переключении).
_runtime = dict(BUILTIN["1"])

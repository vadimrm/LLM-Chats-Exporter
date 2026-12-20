# -*- coding: utf-8 -*-
"""Импорт мастер-базы в локальную копию (раунды 46, 65-74).

Вынесен из job_runner.py в раунде 2.01b: очередь заданий и алгоритм
импорта — два разных смысла, теперь в двух файлах. Тела функций
перенесены без изменений.

Алгоритм import_master (безопасный импорт, решение владельца р65):
1) имена файлов — из db_profiles.cfg;
2) мастер копируется во временный файл через backup-API SQLite (целостно
   даже при работающем AutoClaw/ZCode); для ZCode так же — 2-я база;
3) временный файл проверяется локально: есть ли таблица чатов. Мусор —
   временный файл удаляется, локальные файлы не тронуты;
4) ротация бэкапов (не старше трёх поколений, .bak1 — свежий) и
   атомарная замена; сбой замены — свежий бэкап возвращается на место.

Вызывает JobRunner._import_master_job (задание kind=import).
"""
from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path

import config  # р46: локальные папки/имена копий
import db_profiles  # р65: имена/пути мастер-баз
import i18n  # 2.29b (bug28): тексты ошибок импорта — из текстов языка задания

# Исходники: адаптеры лежат в backend/ рядом с frontend/. В замороженном exe
# модули даёт PyInstaller (hiddenimports) — вставка пути тогда безвредна.
_BACKEND = str(Path(__file__).resolve().parents[1] / "backend")
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)

from adapter import AdapterError  # noqa: E402


def import_master(mode: str, master: Path,
                  profiles: dict | None = None, *,
                  lang: str = "1") -> tuple[Path, bool]:
    """Импорт мастер-базы в локальную копию — безопасный (раунд 65: алгоритм владельца + tmp).

    lang — НОМЕР языкового файла из задания (2.29b, bug28, только по
    ключевому слову): тексты ошибок — из текстов этого номера.

    Возвращает (путь локальной главной базы, minimal). minimal = True — 2-ю
    базу ZCode не нашли или не скопировали: функционал будет неполным, но
    импорт не блокирует. У AutoClaw 2-й базы нет, там всегда False (раунд 71).

    Алгоритм:
    1) имена файлов — из db_profiles.cfg (_profile_names); неизвестный режим
       — ошибка ValueError; создать папку локальной копии;
    2) мастер -> временный файл <база>.tmp через backup-API SQLite (мастер
       читается только на чтение — целостно даже при работающем
       AutoClaw/ZCode). Не читается как база — ошибка AdapterError, tmp
       удалён, локальные файлы не тронуты;
    3) для ZCode так же скопировать 2-ю базу в свой tmp (_copy_index_tmp); не
       нашли — minimal;
    4) проверка tmp ЛОКАЛЬНО: есть ли таблица чатов (work_sessions / session).
       Мусор — например, выбран tasks-index вместо db.sqlite — tmp
       удаляется, ошибка AdapterError «В файле нет таблиц диалогов»
       (ключи exp_*_err_db_invalid текстов номера), локальные файлы не
       тронуты: ни бэкапов, ни отката не требуется;
    5) ротация бэкапов обеих групп — главного комплекта и 2-й базы (раунд 68,
       владелец: бэкапится весь комплект всегда, в том числе когда 2-ю базу
       не нашли, чтобы старые файлы не остались рядом с новой базой без
       бэкапа); каждое имя — в свои .bak1…bak3, .bak1 — самый свежий;
    6) заменить рабочие файлы временными (os.replace). Сбой замены главной
       базы — вернуть свежие бэкапы на место, tmp удалить, ошибку пробросить;
       сбой замены 2-й базы — вернуть её .bak1.
    """
    if mode not in config.DATA_DIR_NAMES:
        raise ValueError(i18n.tr_for(lang, "err_unknown_mode", mode=mode))
    names = _profile_names(mode, profiles)
    chat_table = CHAT_TABLES[mode]
    dst_dir = config.data_dir(mode)
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst = dst_dir / config.DATA_FILE[mode]
    tmp = dst.with_suffix(".tmp")

    # --- 2) мастер → tmp (не трогаем локальные файлы) ---
    try:
        src_con = sqlite3.connect(f"file:{master.as_posix()}?mode=ro",
                                  uri=True, timeout=5)
        try:
            out = sqlite3.connect(tmp)
            try:
                src_con.backup(out)
            finally:
                out.close()
        finally:
            src_con.close()
    except sqlite3.DatabaseError as exc:
        tmp.unlink(missing_ok=True)
        raise AdapterError(
            i18n.tr_for(lang, "err_db_read", exc=exc, master=master)
        ) from exc

    # --- 3) проверка tmp: таблица чатов есть? локальные не тронуты ---
    index_tmp = (_copy_index_tmp(mode, master, names, profiles)
                 if mode == "zcode" else None)
    try:
        con = sqlite3.connect(tmp)
        try:
            row = con.execute(
                "select 1 from sqlite_master where type='table' and name=?",
                (chat_table,)).fetchone()
        finally:
            con.close()
    except sqlite3.DatabaseError:
        row = None
    if row is None:
        tmp.unlink(missing_ok=True)
        if index_tmp is not None:
            index_tmp.unlink(missing_ok=True)
        # 2.29b (bug28): существующие ключи exp_*_err_db_invalid — в них
        # вшиты имя движка и имя его файла
        raise AdapterError(i18n.tr_for(
            lang,
            "exp_ac_err_db_invalid" if mode == "autoclaw"
            else "exp_zc_err_db_invalid",
            p=master))

    # --- 4) ротация бэкапов и атомарная замена ---
    # р68 (владелец): бэкапится ВЕСЬ комплект из конфига — ОБЕ группы
    # (main и second с их wal/shm) ВСЕГДА, в том числе когда 2-ю базу не
    # нашли/не скопировали (minimal): старые локальные файлы 2-й группы
    # не должны оставаться рядом с новой базой без бэкапа
    # р71 (владелец): minimal — только про 2-ю базу ZCode; у AutoClaw
    #     её не бывает — р65-баг: всегда True → жёлтый статус-ложь
    minimal = mode == "zcode" and index_tmp is None
    index_dst = config.local_index_path()
    _rotate_backup(dst, names, "main")
    _rotate_backup(index_dst, names, "second")
    try:
        os.replace(tmp, dst)
    except OSError:
        # сбой на последнем шаге: вернуть свежие бэкапы на место
        for target in (dst, index_dst):
            bak1 = target.with_name(target.name + ".bak1")
            if bak1.is_file() and not target.exists():
                os.replace(bak1, target)
        tmp.unlink(missing_ok=True)
        if index_tmp is not None:
            index_tmp.unlink(missing_ok=True)
        raise
    if index_tmp is not None:
        try:
            os.replace(index_tmp, index_dst)
        except OSError:
            bak1 = index_dst.with_name(index_dst.name + ".bak1")
            if bak1.is_file() and not index_dst.exists():
                os.replace(bak1, index_dst)
            index_tmp.unlink(missing_ok=True)
    return dst, minimal


BACKUP_KEEP = 3  # р65: сколько бэкапов каждого файла держим (владелец)
CHAT_TABLES = {"autoclaw": "work_sessions", "zcode": "session"}
# 2.29b: имя движка вшито в ключи exp_*_err_db_invalid — надпись
# MODE_LABELS_IMPORT больше не печатается; константа оставлена — адрес
# закреплён реестром MOVED (test_structure)
MODE_LABELS_IMPORT = {"autoclaw": "AutoClaw", "zcode": "ZCode"}


def _profile_names(mode: str, profiles: dict | None) -> dict:
    """Имена файлов комплекта по db_profiles.cfg (раунд 67), с запасным заводским вариантом.

    Алгоритм: взять секцию режима из переданных профилей (их нет — пустая);
    main — main_file секции или заводской; second — second_file секции или
    заводской (у AutoClaw его нет — None); files — копия комплекта секции
    или заводского.
    """
    section = (profiles or {}).get(mode) or {}
    factory = db_profiles.FACTORY_DOC[mode]
    return {
        "main": section.get("main_file") or factory["main_file"],
        "second": section.get("second_file")
                   or factory.get("second_file"),
        "files": dict(section.get("files") or factory.get("files") or {}),
    }


def _copy_index_tmp(mode: str, master: Path, names: dict,
                    profiles: dict | None = None) -> Path | None:
    """Копирует 2-ю базу ZCode в свой временный файл; None — не нашли (minimal).

    Алгоритм (раунд 67 + раунд 74, владелец):
    1) second_file в профиле не задан — None;
    2) кандидаты по порядку: папка мастера + относительная папка из files
       (конфиг задаёт «../../v2»), затем — просто рядом с мастером (фолбэк
       раунда 74: комплект в одной папке — грузим молча, без ошибки и
       предупреждения);
    3) первый существующий кандидат скопировать через backup-API в
       <индекс>.tmp и вернуть путь; кандидат не читается как база — удалить
       tmp и пробовать следующий;
    4) не подошёл ни один — None.
    """
    second = names.get("second")
    if not second:
        return None
    candidates = [
        master.parent / (names["files"].get(second) or ".") / second,
        master.parent / second,                      # р74: фолбэк рядом
    ]
    tmp_i = config.local_index_path().with_suffix(".tmp")
    for candidate in candidates:
        if not candidate.is_file():
            continue
        try:
            src_i = sqlite3.connect(f"file:{candidate.as_posix()}?mode=ro",
                                    uri=True, timeout=5)
            try:
                out_i = sqlite3.connect(tmp_i)
                try:
                    src_i.backup(out_i)
                finally:
                    out_i.close()
            finally:
                src_i.close()
            return tmp_i
        except sqlite3.DatabaseError:
            tmp_i.unlink(missing_ok=True)
            continue
    return None


def _rotate_backup(path: Path, names: dict | None = None,
                   group: str = "main") -> None:
    """Ротация бэкапов группы файлов: main — главный комплект, second — 2-я база.

    Алгоритм (раунды 65-67; владелец: бэкапится весь комплект):
    1) комплект files в конфиге есть: якорь группы — main_file или
       second_file; якоря нет — ничего не делать; для каждого имени
       комплекта, которое равно якорю или начинается с «якорь-» (спутники
       -wal/-shm), вызвать _rotate_one в папке пути path;
    2) конфига нет — прежнее семейство по суффиксам: сам файл и его
       -wal/-shm (совместимость со старым форматом).
    """
    if names and names.get("files"):
        anchor = names.get("second" if group == "second" else "main")
        if not anchor:
            return
        for name in names["files"]:
            if name == anchor or name.startswith(anchor + "-"):
                _rotate_one(path.parent / name)
        return
    # без конфига — прежнее семейство по суффиксам (совместимость)
    for member in (path,
                   path.with_name(path.name + "-wal"),
                   path.with_name(path.name + "-shm")):
        _rotate_one(member)


def _rotate_one(path: Path) -> None:
    """Ротация одного файла: .bak3 стирается, .bak2 -> .bak3, .bak1 -> .bak2, рабочий -> .bak1.

    Алгоритм: файла нет — ничего не делать (нечего бэкапить); иначе сдвинуть
    цепочку на одно поколение: стереть .bak3, переименовать .bak2 в .bak3 и
    .bak1 в .bak2 (если есть), затем рабочий файл — в .bak1. Итого не больше
    BACKUP_KEEP бэкапов; .bak1 — самый свежий.
    """
    if not path.exists():
        return
    bak3 = path.with_name(path.name + ".bak3")
    bak2 = path.with_name(path.name + ".bak2")
    bak1 = path.with_name(path.name + ".bak1")
    bak3.unlink(missing_ok=True)
    if bak2.exists():
        os.replace(bak2, bak3)
    if bak1.exists():
        os.replace(bak1, bak2)
    os.replace(path, bak1)

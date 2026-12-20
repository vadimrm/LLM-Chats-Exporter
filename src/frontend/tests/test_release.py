# -*- coding: utf-8 -*-
"""Тесты поставки (раунд 19): ОДИН ExportChat.exe (GUI + адаптеры в одном
процессе), без CLI-режима, GUI без PATH, single-instance.

CLI-проверки движков (engine exe, /ver, /list /api, кодировка пайпов,
байт-в-байт идентичность) удалены вместе с самим CLI — API_CONTRACT.md
помечен архивным (AGREEMENTS_ARCHIVE.md, раунд 19).

Запуск: python frontend\\tests\\test_release.py  (перед этим build\\build.bat)
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RELEASE = ROOT / "release"
EXE = RELEASE / "ExportChat.exe"
FOR_TESTS = ROOT / "exe for test"  # р70: папка проверки переименована
FACTORY_CFG = ROOT / "build" / "factory" / "ExportChat.factory.cfg"

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

PASS_COUNT = 0
FAIL_COUNT = 0
FAILURES: list[str] = []
OWN_PIDS: set[int] = set()    # экземпляры ExportChat.exe, запущенные тестом
MEI_BEFORE: set[Path] = set()  # папки _MEI*, бывшие в %TEMP% до теста


def check(name: str, cond: bool, detail: str = "") -> None:
    """Зачёт одной проверки: PASS/FAIL в счётчики и вывод
    (detail — пояснение при провале)."""
    global PASS_COUNT, FAIL_COUNT
    if cond:
        PASS_COUNT += 1
        print(f"  PASS  {name}")
    else:
        FAIL_COUNT += 1
        FAILURES.append(f"{name}: {detail}")
        print(f"  FAIL  {name}" + (f" — {detail}" if detail else ""))


def run_arg(args: list[str], env: dict, timeout: int = 60) -> tuple[int, str, str]:
    """Передать аргументы exe при живом первом экземпляре.

    Ожидание: мьютекс занят — процесс сразу выходит rc 0, вывода нет
    (noconsole-сборка). Если первый экземпляр внезапно умер, аргументы
    НЕ станут «CLI-командой»: экземпляр откроет окно и зависнет до
    таймаута — фиксируем как провал, а не падение теста.
    """
    p = subprocess.Popen([str(EXE)] + args, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, encoding="utf-8",
                         errors="replace", env=env,
                         creationflags=CREATE_NO_WINDOW)
    OWN_PIDS.update(process_tree(p.pid))
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        OWN_PIDS.update(process_tree(p.pid))
        p.kill()
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)],
                       capture_output=True, creationflags=CREATE_NO_WINDOW)
        p.communicate()
        clean_mei()  # bug43: снятый по таймауту exe не убрал свою _MEI*
        return -1, "", "timeout: экземпляр не завершился (мьютекс свободен?)"
    return p.returncode, out or "", err or ""


def check_bundle_modules() -> None:
    """Адаптеры обязаны быть в бандле: их импорт ленивый, «живое окно»
    не доказывает включение. Проверяем TOC PYZ через PyInstaller из
    build-venv; нет venv (сторонняя машина) — проверка пропускается."""
    venv_python = ROOT / "build" / "venv" / "Scripts" / "python.exe"
    if not venv_python.is_file():
        print("      (build-venv не найден — проверка бандла пропущена)")
        return
    script = (
        "import io, os, tempfile\n"
        "from PyInstaller.archive.readers import CArchiveReader, ZlibArchiveReader\n"
        f"ar = CArchiveReader(r'{EXE}')\n"
        "pyz = [n for n, v in ar.toc.items() if v[4] == 'z'][0]\n"
        "tmp = tempfile.NamedTemporaryFile(suffix='.pyz', delete=False)\n"
        "tmp.write(ar.extract(pyz)); tmp.close()\n"
        "z = ZlibArchiveReader(tmp.name, check_pymagic=False)\n"
        "names = set(z.toc); os.unlink(tmp.name)\n"
        # раунд 2.04b (решение владельца): перечень дополнен общими модулями
        # рефакторинга — без них движки не работают, а «живое окно» этого
        # не видит (модули подгружаются при первой загрузке списка)
        # раунд 2.06b, фаза F: + labels — общий источник надписей движков
        # раунд 2.07b, фаза D: + renderkit — общий каркас рендеров
        # раунд 2.08b, фаза G: + gui (пакет миксинов GUI)
        # раунд 2.09b, фаза G: + gui.options_matrix, gui.table
        "targets = ['adapter', 'autoclaw_export', 'zcode_export', 'job_runner',\n"
        "           'db_profiles', 'textfmt', 'filekit', 'headerkit', 'db_import',\n"
        "           'labels', 'renderkit', 'gui.common', 'gui.dialogs',\n"
        "           'gui.copy_menus', 'gui.status', 'gui.browser',\n"
        "           'gui.import_flow', 'gui.options_matrix', 'gui.table']\n"
        "missing = [t for t in targets if t not in names]\n"
        "print('OK' if not missing else 'MISSING: ' + ', '.join(missing))\n"
    )
    try:
        res = subprocess.run([str(venv_python), "-c", script], capture_output=True,
                             text=True, encoding="utf-8", errors="replace",
                             timeout=120, creationflags=CREATE_NO_WINDOW)
        out = (res.stdout or "").strip()
    except (OSError, subprocess.TimeoutExpired) as exc:
        out = f"сбой проверки: {exc}"
    check("адаптеры/job_runner/db_profiles в бандле exe",
          out == "OK", out[:200])


def check_lang_files() -> None:
    """Раунды 33/37, WT19 (2.25b), WT20 (2.27b; 2.28b — имена lang*.N):
    заводские файлы в build/factory (те же попадают в поставку; имена —
    i18n.FACTORY_NAMES: lang_russian.1, lang_english.2, lang_chinese.3)
    обязаны совпадать с заводским текстом i18n.factory_text — рассинхрон
    значит, что встроенные тексты менялись, а файлы не перегенерированы
    (пропуск р36: «++» не доехал до GUI, потому что внешний файл
    перекрывает внутренние). Прежних имён (lang_ru.cfg и прочих, включая
    lang.N) ни в factory, ни в поставке быть не должно."""
    sys.path.insert(0, str(ROOT / "frontend"))
    try:
        import i18n
    except Exception as exc:
        check("lang-файлы читаемы", False, f"import i18n: {exc}")
        return
    factory = ROOT / "build" / "factory"
    for num in i18n.LANG_SLOTS:
        name = i18n.FACTORY_NAMES[num]
        path = factory / name
        ok = (path.is_file()
              and path.read_text(encoding="utf-8-sig") == i18n.factory_text(num))
        check(f"{name} = заводским строкам i18n", ok, str(path))
    old = [name for name in (*i18n.OLD_NAMES.values(), "lang.1", "lang.2",
                             "lang.3")
           if (factory / name).is_file()
           or (RELEASE / name).is_file()
           or (FOR_TESTS / name).is_file()]
    check("прежних имён (lang_*.cfg и lang.N) нет ни в factory, "
          "ни в поставке", not old, str(old))


def cleanup_runtime_files() -> None:
    """Настройки, созданные экзе при запуске рядом с собой (release/ —
    рабочая папка теста): мусор (cfg.tmp, config.json) убирается до и
    после прогона. ExportChat.cfg — заводской и входит в поставку (p70;
    bug4 исправлено в 2.13b: прежде тест удалял и его, расходясь с
    build.bat): если exe перезаписал файл или его нет — восстанавливается
    заводской из build/factory."""
    for name in ("ExportChat.cfg.tmp", "config.json"):
        p = RELEASE / name
        if p.exists():
            try:
                p.unlink()
            except OSError:
                pass
    if FACTORY_CFG.is_file():
        cfg = RELEASE / "ExportChat.cfg"
        try:
            if not cfg.is_file() or cfg.read_bytes() != FACTORY_CFG.read_bytes():
                shutil.copy2(FACTORY_CFG, cfg)
        except OSError:
            pass


def expected_title() -> str:
    """Начало заголовка окна — «<BRAND> ver. <APP_VERSION> - » — из
    исходников. Берётся разбором файлов, без импорта: импорт тянет
    за собой tkinter. Алгоритм: собрать строковые константы верхнего
    уровня app.py и сложить начало заголовка, как это делает app.py.
    фаза G (2.08b): BRAND переехал в gui/common.py (адрес при переезде),
    APP_VERSION остался в app.py."""
    import ast

    def constants(path) -> dict:
        """Константы модуля (присваивания верхнего уровня) — по ним
        проверяется перечень бандла."""
        source = path.read_text(encoding="utf-8-sig")
        values = {}
        for node in ast.parse(source).body:
            if (isinstance(node, ast.Assign) and len(node.targets) == 1
                    and isinstance(node.targets[0], ast.Name)
                    and isinstance(node.value, ast.Constant)):
                values[node.targets[0].id] = node.value.value
        return values

    app_values = constants(ROOT / "frontend" / "app.py")
    common_values = constants(ROOT / "frontend" / "gui" / "common.py")
    return (f"{common_values.get('BRAND', '')} "
            f"ver. {app_values.get('APP_VERSION', '')} - ")


def process_tree(pid: int) -> set[int]:
    """Номера самого процесса и всех его потомков. Зачем: exe собран в один
    файл — PyInstaller сначала распаковывает программу, а саму её запускает
    дочерним процессом, и окно принадлежит потомку.

    Алгоритм: снять список процессов системы (Toolhelp); начиная с pid
    собирать детей, пока находятся новые."""
    import ctypes
    from ctypes import wintypes

    class Entry(ctypes.Structure):
        """PROCESSENTRY32W: запись снимка процессов (перечень PID
        запущенного экспортёра)."""
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                    ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t),
                    ("th32ModuleID", wintypes.DWORD),
                    ("cntThreads", wintypes.DWORD),
                    ("th32ParentProcessID", wintypes.DWORD),
                    ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD),
                    ("szExeFile", wintypes.WCHAR * 260)]

    kernel32 = ctypes.windll.kernel32
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entry)]
    kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entry)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    parents: dict[int, int] = {}
    snapshot = kernel32.CreateToolhelp32Snapshot(0x00000002, 0)  # SNAPPROCESS
    try:
        entry = Entry()
        entry.dwSize = ctypes.sizeof(Entry)
        more = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            parents[entry.th32ProcessID] = entry.th32ParentProcessID
            more = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snapshot)
    tree, frontier = {pid}, [pid]
    while frontier:
        node = frontier.pop()
        for child, parent in parents.items():
            if parent == node and child not in tree:
                tree.add(child)
                frontier.append(child)
    return tree


def window_titles(pids: set[int]) -> list[str]:
    """Заголовки видимых окон верхнего уровня, принадлежащих процессам pids.

    Алгоритм: через WinAPI обойти все окна верхнего уровня; для каждого
    спросить номер процесса-владельца; он есть в pids и окно видимо —
    прочитать заголовок. Вне Windows — пустой список (проверка титулов
    пропускается)."""
    if os.name != "nt":
        return []
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND,
                                                ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    titles: list[str] = []

    @callback_type
    def visit(hwnd, _lparam):
        """Коллбэк EnumWindows: видимое окно процесса экспортёра —
        запомнить дескриптор и остановить перебор."""
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value in pids and user32.IsWindowVisible(hwnd):
            length = user32.GetWindowTextLengthW(hwnd)
            buffer = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buffer, length + 1)
            if buffer.value:
                titles.append(buffer.value)
        return True

    user32.EnumWindows(visit, 0)
    return titles


def wait_for_title(proc, prefix: str, timeout: float = 30.0) -> list[str]:
    """Ждать окно процесса с заголовком на prefix; вернуть заголовки на
    момент выхода.

    Алгоритм: до истечения timeout (шаг полсекунды), пока процесс жив,
    собирать заголовки окон дерева процессов; появился нужный — сразу
    остановиться, не дожидаясь срока. Иначе выход по сроку или смерти
    процесса — вызывающий код видит заголовки без нужного и фиксирует
    провал. Зачем ожидание: свежесобранный exe в один файл при первом
    запуске распаковывается дольше шести секунд, и один взгляд «сразу»
    даёт пусто."""
    titles: list[str] = []
    deadline = time.time() + timeout
    while time.time() < deadline and proc.poll() is None:
        titles = window_titles(process_tree(proc.pid))
        if any(title.startswith(prefix) for title in titles):
            break
        time.sleep(0.5)
    return titles


def send_wm_close(pids: set[int]) -> int:
    """Послать WM_CLOSE видимым окнам верхнего уровня процессов pids
    (ctypes, user32.PostMessageW) — мягкое закрытие, как клик по крестику
    окна, которое находит wait_for_title. Возврат — число окон."""
    if os.name != "nt":
        return 0
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND,
                                       wintypes.LPARAM)
    user32.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND,
                                                ctypes.POINTER(wintypes.DWORD)]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    sent = 0

    @callback_type
    def visit(hwnd, _lparam):
        """Окно дерева процессов — послать WM_CLOSE, перебор продолжить."""
        nonlocal sent
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value in pids and user32.IsWindowVisible(hwnd):
            user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
            sent += 1
        return True

    user32.EnumWindows(visit, 0)
    return sent


def close_softly(proc) -> None:
    """Закрыть exe мягко: WM_CLOSE окну из дерева процессов, ждать выхода
    до 10 секунд; не вышел — taskkill /F /T (запасной путь; bug43)."""
    tree = process_tree(proc.pid)
    OWN_PIDS.update(tree)
    send_wm_close(tree)
    try:
        proc.wait(timeout=10)
        return
    except subprocess.TimeoutExpired:
        pass
    subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                   capture_output=True, creationflags=CREATE_NO_WINDOW)
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass


def exporter_pids() -> set[int]:
    """PID всех процессов ExportChat.exe в системе (tasklist)."""
    if os.name != "nt":
        return set()
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq ExportChat.exe",
                          "/FO", "CSV", "/NH"], capture_output=True,
                         text=True, encoding="utf-8", errors="replace",
                         creationflags=CREATE_NO_WINDOW).stdout or ""
    pids: set[int] = set()
    for line in out.splitlines():
        cells = [x.strip().strip('"') for x in line.split(",")]
        if len(cells) >= 2 and cells[0].lower() == "exportchat.exe":
            try:
                pids.add(int(cells[1]))
            except ValueError:
                pass
    return pids


def clean_mei() -> None:
    """Убрать папки _MEI* в %TEMP%, появившиеся за время теста (bug43).

    Сборка в один файл распаковывается в %TEMP%\\_MEIxxxxxx (около 28 МБ);
    жёсткое снятие процесса (taskkill /F, таймаут) не даёт exe убрать её
    самому. Правило: удалять только появившиеся за тест и только пока в
    системе нет ЧУЖИХ процессов ExportChat.exe (не запущенных тестом);
    чужие есть — папки не трогать, печатать предупреждение."""
    fresh = [p for p in Path(tempfile.gettempdir()).glob("_MEI*")
             if p not in MEI_BEFORE]
    if not fresh:
        return
    foreign = exporter_pids() - OWN_PIDS
    if foreign:
        print(f"  предупреждение: в системе чужие ExportChat.exe "
              f"{sorted(foreign)} — папки _MEI* ({len(fresh)} шт.) не убраны")
        return
    left = 0
    for p in fresh:
        shutil.rmtree(p, ignore_errors=True)
        if p.exists():
            left += 1
    print(f"  уборка _MEI*: появилось за тест {len(fresh)}"
          + (f", не убрано (занято): {left}" if left else ""))


def main() -> int:
    cleanup_runtime_files()
    MEI_BEFORE.update(Path(tempfile.gettempdir()).glob("_MEI*"))
    check_lang_files()
    check("ExportChat.exe существует в release/", EXE.is_file(), str(EXE))
    check("db_profiles.cfg лежит в поставке рядом с exe (раунд 19)",
          (RELEASE / "db_profiles.cfg").is_file(), str(RELEASE / "db_profiles.cfg"))
    check("«exe for test»: exe, README.txt и db_profiles.cfg на месте",
          (FOR_TESTS / "ExportChat.exe").is_file()
          and (FOR_TESTS / "README.txt").is_file()
          and (FOR_TESTS / "db_profiles.cfg").is_file(), str(FOR_TESTS))
    check("заводской ExportChat.cfg в поставке (p70; №4, 2.13b)",
          (RELEASE / "ExportChat.cfg").is_file(), str(RELEASE))
    check_bundle_modules()

    # --- GUI живёт без PATH (чистая машина). --second-instance: тест не
    # конфликтует с возможно запущенным приложением владельца ---
    env = os.environ.copy()
    env["PATH"] = ""
    proc = subprocess.Popen([str(EXE), "--second-instance"], env=env)
    time.sleep(6)
    alive = proc.poll() is None
    OWN_PIDS.update(process_tree(proc.pid))
    check("exe жив через 6 с без PATH", alive, f"код выхода={proc.poll()}")

    if alive:
        # раунд 2.04b: титул собранного exe сверяется с исходником (BRAND и
        # APP_VERSION) — ловит и «забыли поднять версию», и «exe собран из
        # старого кода»; прежде это смотрел владелец глазами.
        # Свежесобранный exe в один файл при первом запуске ещё распаковывается
        # (и его проверяет антивирус): окно появляется позже шести секунд —
        # ждать его до 30 с, а не смотреть один раз.
        prefix = expected_title()
        titles = wait_for_title(proc, prefix)
        check("титул окна exe начинается с «BRAND ver. APP_VERSION - »",
              any(title.startswith(prefix) for title in titles),
              f"надо начало {prefix!r}; окна: {titles[:3]!r}")
        # --- CLI-режима нет: аргументы не дают консольного вывода и не
        # «выполняются» — процесс ведёт себя как обычный запуск GUI
        # (мьютекс занят, мгновенный выход rc 0) ---
        rc, out, err = run_arg(["/ver"], env)
        check("аргумент /ver: rc 0 (не CLI-команда)", rc == 0, f"rc={rc}")
        check("аргумент /ver: вывода нет (окно, не CLI)",
              out.strip() == "" and err.strip() == "",
              f"out={out[:120]!r}, err={err[:120]!r}")
        rc, out, err = run_arg(["/zzz-неизвестный", "/api"], env)
        check("неизвестные ключи: rc 0 и без вывода (нет CLI-ошибок)",
              rc == 0 and out.strip() == "" and err.strip() == "",
              f"rc={rc}, out={out[:120]!r}")

        # --- единственный экземпляр: второй запуск сразу выходит (rc 0) ---
        second = subprocess.Popen([str(EXE)], env=env)
        OWN_PIDS.add(second.pid)
        try:
            rc_second = second.wait(timeout=15)
            check("второй экземпляр сразу завершился", rc_second == 0,
                  f"rc={rc_second}")
        except subprocess.TimeoutExpired:
            check("второй экземпляр сразу завершился", False,
                  "не вышел за 15 с — копия не детектируется")
            send_wm_close(process_tree(second.pid))
            try:
                second.wait(timeout=10)
            except subprocess.TimeoutExpired:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(second.pid)],
                               capture_output=True, creationflags=CREATE_NO_WINDOW)
            clean_mei()
        check("первый экземпляр всё ещё жив", proc.poll() is None)

    close_softly(proc)  # bug43: мягко (WM_CLOSE, до 10 с); taskkill — запасной
    clean_mei()  # после жёсткого снятия exe не убирает свою папку _MEI*
    # bug4 (2.13b): exe перезаписывает cfg за время прогона — уборка
    # возвращает заводской файл (перезаписанное убрано), затем проверка:
    # после прогона в поставке заводской ExportChat.cfg
    cleanup_runtime_files()
    check("после прогона release/ExportChat.cfg равен заводскому",
          (RELEASE / "ExportChat.cfg").read_bytes() == FACTORY_CFG.read_bytes(),
          str(RELEASE))

    print("-" * 60)
    print(f"Итого: PASS={PASS_COUNT}, FAIL={FAIL_COUNT}")
    for line in FAILURES:
        print(f"  провал: {line}")
    return 1 if FAIL_COUNT else 0


if __name__ == "__main__":
    sys.exit(main())

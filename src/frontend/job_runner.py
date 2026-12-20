# -*- coding: utf-8 -*-
"""Фоновые задания экспорта в одном рабочем потоке (AGREEMENTS_ARCHIVE.md, раунд 19).

Замена subprocess-обёртки engine_client: движки работают в самом процессе
GUI (один exe). Серия «чаты × форматы» — ОДНО задание в ОДНОМ потоке:
не по процессу на каждый чат (30 000 запусков = часы на большой базе).

Правила:
- одно задание за раз (busy); UI-поток никогда не блокируется — результаты
  кладутся в очередь, App забирает их drain() из _poll();
- try/except на каждый элемент серии: неудачный чат пишется в ошибки,
  серия продолжается (устойчивость не ниже изоляции процессами);
- отмена кооперативная (cancel() — флаг, проверяется между элементами;
  закрытие окна — демон-поток умирает вместе с процессом);
- события-кортежи: ("list", rows, mode, warnings) / ("list_error", msg) /
  ("progress", done, total) / ("item_done", id, fmt, result) /
  ("item_error", id, fmt, msg) / ("batch_done", ok, errors, cancelled) /
  ("job_error", msg).

С раунда 2.01b импорт мастер-базы (import_master и его помощники) живёт
в отдельном модуле db_import.py: очередь заданий и алгоритм импорта —
два разных смысла. Тела перенесены без изменений.

2.30b (WT28) — кнопка «Прервать экспорт»: stop() останавливает задание
экспорта (batch, single) тремя ступенями. 1 «попросить»: тот же флаг, что
у cancel(), — серия остановится между элементами, движок проверяет его
внутри элемента (adapter.check_stop: перед записью файла, при сборке
пака — после каждого чата) и бросает ExportStopped. 2 «оборвать»: через
stop_grace секунд поток жив — в него внедряется ExportStopped (ctypes),
файл, который он писал, стирается (место записи сообщает filekit.
write_export через крючок write_hook). 3 «не вышло»: ещё через
force_grace поток жив (застрял в системном вызове) — задание бросается:
очередь освобождается, события брошенного потока drain() выбрасывает
(у каждого задания свой номер), окно получает batch_done с признаком
отмены и событие ("stop_failed",) — предупреждение. cancel() остался
кооперативным: закрытие окна и смена режима работают как прежде.
"""
from __future__ import annotations

import ctypes
import queue
import sqlite3
import sys
import threading
from pathlib import Path
from typing import Callable

# Исходники: адаптеры лежат в backend/ рядом с frontend/. В замороженном exe
# модули даёт PyInstaller (hiddenimports) — вставка пути тогда безвредна.
_BACKEND = str(Path(__file__).resolve().parents[1] / "backend")
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)

import filekit  # noqa: E402  2.30b (WT28): крючок места записи (write_hook)
import adapter  # noqa: E402  2.38rc: hook прогресса пака (pack_hook)
from adapter import (AdapterError, BaseAdapter, ExportOptions,
                     ExportStopped, adapter_for)  # noqa: E402
import db_import  # noqa: E402
import i18n  # noqa: E402  2.29b (bug28): «неизвестный тип задания» — на языке задания

# 2.30b (WT28): ожидания ступеней остановки, секунды. Ступень 2 — через
# STOP_GRACE после нажатия рабочий поток ещё жив: в него внедряется
# ExportStopped; ступень 3 — ещё через FORCE_GRACE поток жив: задание
# бросается. Параметрами конструктора их меняют тесты (прогон не должен
# длиться лишнего).
STOP_GRACE = 2.0
FORCE_GRACE = 2.0


def _unlink(path: "Path | None") -> None:
    """Стереть недописанный файл (2.30b, WT28); пути нет или стереть не
    вышло (файл ещё открыт зависшим потоком) — молча: остановка не должна
    падать из-за уборки."""
    if path is None:
        return
    try:
        path.unlink()
    except OSError:
        pass


class JobRunner:
    """Один рабочий поток на всё приложение; задания — словари:

    {"kind": "list",   "mode": "autoclaw|zcode", "db": "<путь>"}
    {"kind": "batch",  "mode", "db", "items": [(chat_id, fmt), …],
     "out_dir": "<путь>", "options": {fmt: {поля ExportOptions}}}
    {"kind": "single", "mode", "db", "formats": [fmt, …],
     "out_dir": "<путь>", "options": {fmt: {…}},
     "chat_ids": [id, …] | None}   # None — все диалоги; список — выбранные (р20)

    2.30b (WT28): задания экспорта (batch, single) можно остановить —
    stop(), три ступени (см. докстринг модуля); у каждого задания свой
    номер, события брошенного задания drain() выбрасывает.
    """

    def __init__(self,
                 adapter_factory: Callable[[str], BaseAdapter] = adapter_for,
                 *, stop_grace: float = STOP_GRACE,
                 force_grace: float = FORCE_GRACE) -> None:
        """Создаёт очередь событий и хранит конструктор адаптеров.

        adapter_factory можно подменить в тестах; очередь пуста, флаги «занят»
        и «отмена» сняты. 2.30b (WT28): stop_grace и force_grace — ожидания
        ступеней 2 и 3 остановки (секунды; в тестах их уменьшают, чтобы прогон
        не длился лишнего); номер последнего задания — 0, поля остановки
        (текущий поток, пометка пишущегося файла, счёт серии) пусты.
        """
        self._queue: "queue.Queue[tuple]" = queue.Queue()
        self._busy = False
        self._cancel = threading.Event()
        self._factory = adapter_factory
        self._stop_grace = stop_grace
        self._force_grace = force_grace
        # 2.30b (WT28): номер последнего принятого задания (события в
        # очереди лежат с номером), тип задания и его рабочий поток
        self._job_seq = 0
        self._job_kind = ""
        self._thread: "threading.Thread | None" = None
        self._stop_requested = False
        self._lock = threading.Lock()
        self._abandoned: set[int] = set()   # брошенные задания (ступень 3)
        self._writing: "Path | None" = None  # файл, который рабочий поток пишет
        self._ok = 0                        # счёт серии: готово, ошибки,
        self._errors: list[tuple] = []      # финал серии послан или нет
        self._series_closed = True
        self._final_sent = False            # batch_done серии уже послан

    def busy(self) -> bool:
        """True, пока в рабочем потоке выполняется задание: GUI в это время не принимает новое."""
        return self._busy

    def cancel(self) -> None:
        """Кооперативная отмена: поднять флаг текущего задания (у каждого задания своё событие, 2.30b, WT28). Следующие элементы серии не начнутся; 2.30b (WT28): текущий элемент тоже может не дойти до записи — движок проверяет тот же флаг перед записью файла и при сборке пака (adapter.check_stop) и бросает ExportStopped, серия закрывается как отменённая. Принудительного обрыва нет — как прежде (закрытие окна, смена режима)."""
        self._cancel.set()

    def stop(self) -> None:
        """Остановка задания экспорта по кнопке «Прервать экспорт» — три
        ступени (2.30b, WT28).

        Алгоритм:
        1) занятости нет или остановка уже запрошена — ничего не делать;
        2) ступень 1 «попросить»: поднять тот же флаг, что и cancel(), —
           серия остановится между элементами, движок — перед записью файла
           (adapter.check_stop), недописанных файлов не остаётся;
        3) задание не экспортного типа (список, импорт) — только флаг, как
           у cancel(): кнопки остановки у этих заданий нет;
        4) ступени 2 и 3 — в отдельном потоке-наблюдателе (_watch_stop):
           он ждёт stop_grace и, если рабочий поток жив, внедряет в него
           ExportStopped; если ещё через force_grace поток жив — бросает
           задание. Окна вызов не ждёт: кнопке сразу возвращается прежний
           вид, статус покажет финал серии (batch_done)."""
        if not self._busy or self._stop_requested:
            return
        thread = self._thread
        self._stop_requested = True
        self._cancel.set()
        if self._job_kind not in ("batch", "single") or thread is None:
            return
        threading.Thread(target=self._watch_stop, args=(self._job_seq, thread),
                         daemon=True).start()

    def submit(self, job: dict) -> None:
        """Принять задание и запустить его в единственном рабочем потоке.

        Алгоритм: если уже занят — молча игнорировать (одно задание за раз);
        иначе пометить занятость, завести новое событие отмены, запустить
        поток-демон (он умрёт вместе с процессом при закрытии окна).
        2.30b (WT28): задание получает свой номер (события в очереди лежат
        с ним) и СВОЁ событие отмены (cancel/stop поднимают флаг текущего
        задания; событие брошенного задания остаётся поднятым навсегда —
        отвязавшийся сбойный поток не увидит снятого флага и не продолжит
        серию рядом с новым заданием); сбрасываются флаг «остановка
        запрошена» и счёт серии; для задания экспорта ставится крючок места
        записи (filekit.write_hook) — по нему после принудительного обрыва
        стирается недописанный файл.
        """
        if self._busy:
            return
        self._busy = True
        self._cancel = threading.Event()
        self._stop_requested = False
        self._job_seq += 1
        job_id = self._job_seq
        self._job_kind = job.get("kind", "?")
        self._ok = 0
        self._errors = []
        self._series_closed = True
        self._final_sent = False
        self._writing = None
        if self._job_kind in ("batch", "single"):
            filekit.write_hook = self._note_write
        thread = threading.Thread(target=self._worker,
                                  args=(job, job_id, self._cancel),
                                  daemon=True)
        self._thread = thread
        thread.start()

    def drain(self) -> list[tuple]:
        """Все накопившиеся события — список кортежей; их забирает GUI из _poll().

        Алгоритм: забирать из очереди по одному, пока не опустеет; вернуть
        список (возможно, пустой). 2.30b (WT28): событие брошенного задания
        (ступень 3) выбрасывается — когда бы сбойный поток его ни положил;
        события самого runner-а (финал брошенного задания) проходят всегда.
        События просто завершившегося задания остаются действительными,
        как прежде: окно обязано узнать о конце серии, даже если следующее
        задание подали до опроса очереди."""
        items: list[tuple] = []
        while True:
            try:
                job_id, event = self._queue.get_nowait()
            except queue.Empty:
                return items
            if job_id is not None and job_id in self._abandoned:
                continue  # событие брошенного задания — чужого номера
            items.append(event)

    # ------------------------------------------------------------- internals

    def _worker(self, job: dict, job_id: int, cancel: threading.Event) -> None:
        """Тело рабочего потока: выполнить задание и в любом случае снять флаг занятости (cancel — событие отмены ЭТОГО задания).

        Алгоритм: вызвать _run; в блоке finally сбросить busy — иначе любая
        ошибка оставила бы GUI навсегда заблокированным.
        2.30b (WT28): принудительная остановка (ступень 2) может вырваться
        из любой точки задания — ExportStopped вне серии ловится здесь, и
        серия закрывается как отменённая (batch_done); занятость и крючок
        записи снимаются, только если задание всё ещё текущее: брошенное на
        ступени 3 задание потом умирает само и не должно трогать новое.
        После остановки стирается недописанный файл (_discard_writing).
        Событие отмены — своё у задания (не поле runner): у брошенного
        задания оно остаётся поднятым и после submit следующего."""
        try:
            self._run(job, job_id, cancel)
        except ExportStopped:
            self._series_done(job_id, True)
        finally:
            if cancel.is_set():
                self._discard_writing(job_id)
            with self._lock:
                if job_id == self._job_seq:
                    self._busy = False
                    self._thread = None
                    filekit.write_hook = None

    def _put(self, job_id: "int | None", *event: object) -> None:
        """Положить событие в очередь — его получит поток GUI (Tk из рабочего потока не трогается).

        2.30b (WT28): событие лежит с номером задания job_id — drain()
        выбрасывает события брошенных номеров; None — событие самого runner
        (финал брошенного задания), проходит всегда."""
        self._queue.put((job_id, event))

    def _run(self, job: dict, job_id: int, cancel: threading.Event) -> None:
        """Исполнение одного задания по его типу (job_id — номер задания и cancel — его событие отмены, 2.30b, WT28: с номером события уходят в очередь, событие уходит адаптеру).

        Алгоритм:
        1) import — отдельный путь: мастер не открывается адаптером, читается
           только снимок (_import_master_job), затем возврат;
        2) создать адаптер режима; ошибка создания — событие job_error;
           2.30b (WT28): адаптеру передаётся событие остановки (поле
           _stop_event базового класса) — по нему движок прерывает элемент;
        3) открыть базу; понятная ошибка адаптера — событие «<тип>_error» с её
           текстом, любая иная — то же с именем исключения;
        4) list — список чатов (со 2-й базой из задания; событие помечено
           режимом — раунд 31) либо list_error;
        5) batch — серия по парам «чат, формат» из задания;
        6) single — серия из псевдоэлементов «__single__» по форматам;
        7) неизвестный тип — job_error;
        8) в конце соединение закрыть (ошибка закрытия глушится).
        """
        kind = job.get("kind", "?")
        if kind == "import":
            # р46: импорт не открывает адаптер/мастер через ad.open —
            # только снапшот; ДО общего блока, иначе ad.open(None) падает
            self._import_master_job(job, job_id)
            return
        try:
            ad = self._factory(job.get("mode", "autoclaw"))
        except Exception as exc:  # импорт адаптера сломан — редкий, но честный случай
            self._put(job_id, "job_error", f"{type(exc).__name__}: {exc}")
            return
        # 2.30b (WT28): событие остановки — адаптеру: движки проверяют его
        # перед записью файла и при сборке пака (adapter.check_stop)
        ad._stop_event = cancel
        con = None
        try:
            try:
                # bug15: ошибки открытия — на языке интерфейса (из задания;
                # «ru» по умолчанию — как до первого экспорта раньше)
                con = ad.open(job.get("db"), lang=job.get("lang", "1"))
            except AdapterError as exc:
                self._put(job_id, f"{kind}_error", exc.message)
                return
            except Exception as exc:  # неожиданное (битый файл на уровне sqlite)
                self._put(job_id, f"{kind}_error", f"{type(exc).__name__}: {exc}")
                return
            if kind == "list":
                # раунд 31: событие помечается режимом задания — результат,
                # пришедший после переключения режима, отбрасывается GUI
                try:
                    self._put(job_id, "list", ad.list_chats(
                        con, index_db=job.get("index_db") or None,
                        lang=job.get("lang", "1")),
                        job.get("mode"),
                        # S1 (2.22b): предупреждения «тихих мест» — в
                        # строку состояния окна (кортежи, язык берёт GUI)
                        list(ad.warnings))
                except AdapterError as exc:
                    self._put(job_id, "list_error", exc.message, job.get("mode"))
            elif kind == "batch":
                self._series(ad, con, job,
                             [(chat_id, fmt) for chat_id, fmt in job["items"]],
                             job_id, cancel)
            elif kind == "single":
                self._series(ad, con, job,
                             [("__single__", fmt) for fmt in job["formats"]],
                             job_id, cancel)
            else:
                # 2.29b (bug28): текст — на языке задания (рабочий поток)
                self._put(job_id, "job_error", i18n.tr_for(
                    job.get("lang", "1"), "err_unknown_job", kind=kind))
        finally:
            if con is not None:
                try:
                    ad.close(con)
                except Exception:
                    pass

    def _import_master_job(self, job: dict, job_id: int) -> None:
        """Фоновый импорт мастер-базы в локальную копию (раунд 46).

        Задание: {"kind": "import", "mode": …, "master": "<путь>",
        "profiles": {db_profiles}}. Сам алгоритм импорта (tmp-проверка до
        бэкапов, minimal) — db_import.import_master, раунд 65.

        Алгоритм: вызвать db_import.import_master с режимом, путем мастера и
        профилями из задания. Успех — событие import_done (режим, путь локальной
        базы, minimal); любая ошибка — import_error (режим, текст исключения).
        Рабочий поток не падает. job_id — номер задания (2.30b, WT28: с ним
        событие уходит в очередь).
        """
        mode = job.get("mode", "")
        try:
            local, minimal = db_import.import_master(mode, Path(job["master"]),
                                           job.get("profiles"))
        except Exception as exc:
            self._put(job_id, "import_error", mode, f"{type(exc).__name__}: {exc}")
            return
        self._put(job_id, "import_done", mode, str(local), minimal)

    def _series(self, ad: BaseAdapter, con: sqlite3.Connection,
                job: dict, items: list[tuple], job_id: int,
                cancel: threading.Event) -> None:
        """Серия экспорта: пройти элементы, сообщая прогресс (job_id — номер
        задания, cancel — его событие отмены; 2.30b, WT28).

        Алгоритм — для каждого элемента:
        1) поднят флаг отмены — остановиться;
        2) событие progress (сколько сделано из скольких);
        3) псевдоэлемент «__single__» — экспорт в один файл (выбранные чаты,
           флаг «включая скрытые», 2-я база); иначе — один чат в одном формате;
        4) успех — item_done и счётчик успешных; ошибка адаптера и любая иная —
           item_error (чат попадает в ошибки, серия продолжается);
        5) 2.30b (WT28): ExportStopped — остановка элемента движком (ступень
           1: перед записью файла) либо принудительная (ступень 2) — не
           ошибка чата: серия сразу закрывается как отменённая.
        В конце — batch_done: число успешных, список ошибок, была ли отмена
        (закрывает серию _series_done; счёт серии лежит в полях _ok/_errors —
        по нему же рабочую нить закрывает _worker, если остановка вырвалась
        из другой точки задания)."""
        self._ok = 0
        self._errors = []
        self._series_closed = False
        total = len(items)
        done = 0
        out_dir = job["out_dir"]
        chat_ids = job.get("chat_ids")  # раунд 20: single — только выбранные
        # 2.32b (bug63 «б»): копии файлов чата — один раз за серию
        # (делает первый формат с флажком «Копировать файлы чата»);
        # модульный объект по образцу write_hook, вне runner он None
        filekit.copy_series = {}
        try:
            self._series_loop(ad, con, job, items, job_id, cancel,
                              total, out_dir, chat_ids)
        finally:
            filekit.copy_series = None
        self._series_done(job_id, cancel.is_set())

    def _series_loop(self, ad: BaseAdapter, con: sqlite3.Connection,
                     job: dict, items: list[tuple], job_id: int,
                     cancel: threading.Event, total: int, out_dir,
                     chat_ids) -> None:
        """Тело серии — цикл по элементам (2.32b: вынесен из _series,
        чтобы вокруг него ставить и снимать filekit.copy_series)."""
        done = 0
        for chat_id, fmt in items:
            if cancel.is_set():
                break
            self._put(job_id, "progress", done, total)
            index_db = job.get("index_db") or None  # 2-я база ZCode (р31)
            try:
                if chat_id == "__single__":
                    # 2.38rc (доделка 18.12.2026): прогресс пака — после
                    # каждого чата движок зовёт adapter.report_pack, hook
                    # кладёт событие «pack» (сделано чатов, всего) в очередь
                    def _pack_progress(done: int, total: int) -> None:
                        """Событие «pack» задания job_id — чаты пака."""
                        self._put(job_id, "pack", done, total)
                    adapter.pack_hook = _pack_progress
                    try:
                        result = ad.export_single_file(con, out_dir,
                                                   self._options(job, fmt),
                                                   chat_ids,
                                                   job.get("include_subagents",
                                                           False),
                                                   index_db)
                    finally:
                        adapter.pack_hook = None
                else:
                    result = ad.export_chat(con, chat_id, out_dir,
                                            self._options(job, fmt), index_db)
                if job_id != self._job_seq:
                    break   # очнулся брошенный поток посреди чужой серии
                self._ok += 1
                self._put(job_id, "item_done", chat_id, fmt, result)
            except ExportStopped:  # 2.30b (WT28): остановка — не ошибка чата
                break
            except AdapterError as exc:
                if job_id != self._job_seq:
                    break   # очнулся брошенный поток посреди чужой серии
                self._errors.append((chat_id, fmt, exc.message))
                self._put(job_id, "item_error", chat_id, fmt, exc.message)
            except Exception as exc:  # баг/сбой — чат в ошибки, серия жива
                if job_id != self._job_seq:
                    break   # очнулся брошенный поток посреди чужой серии
                message = f"{type(exc).__name__}: {exc}"
                self._errors.append((chat_id, fmt, message))
                self._put(job_id, "item_error", chat_id, fmt, message)
            done += 1
        # Счёт серии (_ok, _errors) — общие поля runner-а: их трогает только
        # текущее задание. Брошенное на ступени 3 могло очнуться от
        # системного вызова, когда после него уже подали новое (job_id уже
        # не текущий): очнувшийся поток выходит из серии молча, не тронув
        # чужой счёт (закрытие серии — в _series, после снятия
        # copy_series)

    def _series_done(self, job_id: int, cancelled: bool) -> None:
        """Закрыть серию задания job_id: batch_done — готово, ошибки, была
        ли отмена (2.30b, WT28 — один раз: серию закрывает либо _series,
        либо _worker, если принудительная остановка вырвалась из другой
        точки задания). Признак «финал послан» ставится под замком: так
        _abandon (ступень 3) не бросит задание, серия которого только что
        закрылась сама, — не будет ложного предупреждения «поток не
        остановлен».

        Чужую серию не закрывает никто: задание, которое уже не текущее
        (брошено на ступени 3, после него подано новое), выходит сразу —
        иначе очнувшийся брошенный поток поставил бы «финал послан» серии
        нового задания, и окно не узнало бы о её конце. Событие кладётся в
        очередь под тем же замком, что и признаки: принудительная остановка
        (исключение внедряется в любую точку потока) не может упасть между
        «серия закрыта» и «событие послано»."""
        with self._lock:
            if job_id != self._job_seq or self._series_closed:
                return
            self._series_closed = True
            self._final_sent = True
            self._put(job_id, "batch_done", self._ok, list(self._errors),
                      cancelled)

    def _watch_stop(self, job_id: int, thread: threading.Thread) -> None:
        """Ступени 2 и 3 остановки задания job_id — тело потока-наблюдателя
        (2.30b, WT28; его запускает stop, поток — демон).

        Алгоритм: ждать рабочий поток stop_grace секунд — закончился (хватило
        ступени 1) — выйти; жив — ступень 2: внедрить в него ExportStopped
        (_force_stop) и ждать ещё force_grace; закончился — выйти; жив —
        ступень 3: задание бросается (_abandon)."""
        thread.join(self._stop_grace)
        if not thread.is_alive():
            return
        self._force_stop(thread)
        thread.join(self._force_grace)
        if not thread.is_alive():
            return
        self._abandon(job_id)

    def _force_stop(self, thread: threading.Thread) -> None:
        """Ступень 2 — оборвать: внедрить в рабочий поток ExportStopped
        (2.30b, WT28; способ — опыт 09.12.2026, _tmp/probe_230b_stop.py:
        ctypes.pythonapi.PyThreadState_SetAsyncExc). Обычный код Python
        обрывается на ближайшем шаге интерпретатора; код внутри системного
        вызова — нет (тогда вступает ступень 3). Ошибка самого вызова не
        мешает: ступень 3 наступит по таймеру."""
        try:
            ctypes.pythonapi.PyThreadState_SetAsyncExc(
                ctypes.c_ulong(thread.ident),
                ctypes.py_object(ExportStopped))
        except (AttributeError, ValueError, OSError):
            pass

    def _abandon(self, job_id: int) -> None:
        """Ступень 3 — «не вышло»: рабочий поток пережил принудительную
        остановку (застрял в системном вызове) — задание job_id бросается
        (2.30b, WT28).

        Алгоритм (первый шаг — под замком, одним действием: иначе наперегонки
        с finally рабочего потока, если тот всё же закончился):
        1) задание уже не занято — выйти; серия только что закрылась сама
           (_final_sent: её batch_done уже уходит в очередь) — тоже выйти:
           предупреждение было бы ложным; иначе — пометить номер брошенным
           (его события drain() выбрасывает), снять занятость и крючок
           записи, взять пометку недописанного файла, закрыть счёт серии;
        2) стереть недописанный файл (если поток не держит его открытым);
        3) положить финал — события самого runner-а: тот же batch_done с
           признаком отмены (окно покажет «Экспорт прерван: …») и
           ("stop_failed",) — предупреждение. Поток остаётся демоном:
           умрёт вместе с процессом, его поздние события выбрасываются."""
        with self._lock:
            if (not self._busy or job_id != self._job_seq
                    or self._final_sent):
                return
            self._abandoned.add(job_id)
            self._busy = False
            self._thread = None
            filekit.write_hook = None
            filekit.copy_series = None   # 2.32b (bug63): серия брошена
            self._series_closed = True
            path, self._writing = self._writing, None
        _unlink(path)
        self._put(None, "batch_done", self._ok, list(self._errors), True)
        self._put(None, "stop_failed")

    def _note_write(self, path: "Path | None") -> None:
        """Крючок места записи (2.30b, WT28): submit ставит его в
        filekit.write_hook на время задания экспорта.

        Зачем: после принудительного обрыва (ступень 2) надо знать, какой
        файл поток писал, — filekit.write_export зовёт крючок с фактическим
        путём до открытия файла и с None после записи (недописанный файл
        остаётся помеченным). Алгоритм: пишет не рабочий поток текущего
        задания — выйти (крючок его не касается); иначе запомнить путь
        (None — сейчас ничего не пишется)."""
        thread = self._thread
        if thread is None or thread.ident != threading.get_ident():
            return
        with self._lock:
            self._writing = path

    def _discard_writing(self, job_id: int) -> None:
        """Стереть файл, который рабочий поток задания job_id не дописал
        (2.30b, WT28): пометку ставит крючок места записи (_note_write),
        снимает она же после целой записи — осталась, значит запись
        оборвалась (принудительная остановка). Задание уже не текущее
        (после него успели подать новое) — ничего не трогать: пометка и
        файл принадлежат другому заданию."""
        with self._lock:
            if job_id != self._job_seq:
                return
            path, self._writing = self._writing, None
        _unlink(path)

    def _options(self, job: dict, fmt: str) -> ExportOptions:
        """Собрать ExportOptions формата: словарь опций этого формата из задания плюс поле fmt.

        Поле fmt добавляет сам runner: GUI передаёт опции без него (app.py,
        _options_for).
        """
        raw = dict(job["options"][fmt])
        raw["fmt"] = fmt
        return ExportOptions(**raw)

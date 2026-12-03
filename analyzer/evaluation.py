"""Evaluasi model (soundness + 4 metrik PM4Py) di proses anak `multiprocessing`, tanpa GUI.

- DEFAULT_METRICS : registri metrik dalam urutan eksekusi (soundness terakhir); DISPLAY_ORDER terpisah.
- read_*          : pembaca hasil mentah PM4Py -> field MetricResult (fungsi murni).
- run_evaluation  : satu proses anak (spawn) per evaluasi, hasil dikirim per fungsi, batas waktu
                    per fungsi, bisa dihentikan dari luar, spawn ulang setelah timeout/crash.

Fungsi PM4Py dipanggil dengan parameter default. Modul ini TIDAK meng-import pm4py (juga tidak
lewat modul analyzer lain) di level modul: proses anak harus memasang env tqdm lebih dulu.
"""

from __future__ import annotations

import math
import multiprocessing as mp
import os
import pickle
import threading
import time
import warnings
from collections import deque
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from multiprocessing.connection import wait
from typing import Callable

PROGRESS_ENV = "PM4PY_SHOW_PROGRESS_BAR"
DEFAULT_TIMEOUT_S = 120
STARTUP_TIMEOUT_S = 120
POLL_S = 0.1
ERROR_LIMIT = 300
DISPLAY_ORDER = ("soundness", "fitness", "precision", "generalization", "simplicity")

PENDING, RUNNING, OK, NA = "pending", "running", "ok", "na"

MSG_STOPPED = "dihentikan pengguna"
MSG_STARTUP = "proses evaluasi gagal dimulai"
MSG_NAN = "PM4Py mengembalikan NaN"


# ==================================================================== objek hasil
@dataclass(frozen=True)
class MetricResult:
    key: str
    function: str
    status: str = PENDING             # pending/running hanya internal; hasil akhir ok/na
    value: object = None              # float, atau bool untuk soundness; None bila N/A
    label: str | None = None          # soundness: Sound / Not Sound
    details: dict | None = None       # fitness: dict utuh
    diagnostics: list | None = None   # soundness: list pesan asli
    warnings: list = field(default_factory=list)    # [{category, message}]
    seconds: float | None = None      # hanya panggilan fungsi PM4Py (diukur di anak)
    error: str | None = None
    error_kind: str | None = None     # timeout/stopped/crashed/startup/exception/nan/format

    def to_dict(self) -> dict:
        return {"function": self.function, "status": self.status, "value": self.value,
                "label": self.label, "details": self.details, "diagnostics": self.diagnostics,
                "warnings": list(self.warnings), "seconds": self.seconds, "error": self.error,
                "error_kind": self.error_kind}


def _iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"


@dataclass
class EvaluationResult:
    started_at: datetime
    finished_at: datetime
    total_wall_seconds: float         # seluruh evaluasi termasuk spawn
    timeout_s: float | None           # None = tanpa batas
    execution_order: tuple
    metrics: dict                     # key -> MetricResult
    stopped_by_user: bool = False

    @property
    def complete(self) -> bool:
        """Semua metrik berstatus akhir tanpa dihentikan pengguna (timeout/crash tetap selesai)."""
        return not self.stopped_by_user and all(m.status in (OK, NA) for m in self.metrics.values())

    def ordered(self) -> list:
        """MetricResult dalam urutan tampilan."""
        keys = [k for k in DISPLAY_ORDER if k in self.metrics]
        keys += [k for k in self.metrics if k not in keys]
        return [self.metrics[k] for k in keys]

    def to_dict(self) -> dict:
        """Field `evaluation` di ProcessMiningAnalyzer.run_summary v1."""
        limit = self.timeout_s
        if limit is not None and float(limit).is_integer():
            limit = int(limit)
        return {"started_at": _iso(self.started_at), "finished_at": _iso(self.finished_at),
                "total_wall_seconds": self.total_wall_seconds,
                "settings": {"timeout_seconds_per_metric": limit,
                             "execution_order": list(self.execution_order),
                             "pm4py_progress_bar": False},
                "complete": self.complete, "stopped_by_user": self.stopped_by_user,
                "metrics": {m.key: m.to_dict() for m in self.ordered()}}


# ==================================================================== pembaca hasil
def _na(kind: str, error: str, **extra) -> dict:
    return {"status": NA, "value": None, "error": error, "error_kind": kind, **extra}


def _is_bool(x) -> bool:
    return isinstance(x, bool) or type(x).__name__ in ("bool_", "bool")


def read_soundness(raw) -> dict:
    """(bool, diagnostik) atau bool. Status Boolean diambil eksplisit (tuple tidak pernah = Sound)."""
    diagnostics = None
    if isinstance(raw, tuple) and len(raw) == 2 and _is_bool(raw[0]):
        status, diag = raw
        if isinstance(diag, dict):
            # kunci PM4Py berupa Enum (Outputs.DIAGNOSTIC_MESSAGES); string diterima juga
            for key, messages in diag.items():
                if getattr(key, "value", key) == "diagnostic_messages":
                    diagnostics = [str(m) for m in messages]
                    break
    elif _is_bool(raw):
        status = raw
    else:
        return _na("format", f"format hasil check_soundness tidak dikenal: {type(raw).__name__}")
    status = bool(status)
    return {"status": OK, "value": status, "label": "Sound" if status else "Not Sound",
            "diagnostics": diagnostics}


def _number(x) -> float | None:
    """float, atau None bila bukan angka."""
    if _is_bool(x):
        return None
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def read_float(raw) -> dict:
    value = _number(raw)
    if value is None:
        return _na("format", f"format hasil tidak dikenal: {type(raw).__name__}")
    if not math.isfinite(value):
        return _na("nan", MSG_NAN)
    return {"status": OK, "value": value}


def read_fitness(raw) -> dict:
    """Nilai utama log_fitness; dict utuh disimpan di details."""
    if not isinstance(raw, dict):
        return _na("format", f"format hasil fitness tidak dikenal: {type(raw).__name__}")
    details = {}
    for key, v in raw.items():
        n = _number(v)
        details[str(key)] = str(v) if n is None else (n if math.isfinite(n) else None)
    if "log_fitness" not in raw:
        return _na("format", "hasil fitness tidak memuat kunci log_fitness", details=details)
    return {**read_float(raw["log_fitness"]), "details": details}


# ==================================================================== terjemahan diagnostik woflan
# Kalimat persis dari source woflan PM4Py (termasuk typo aslinya); test memeriksa setiap kunci masih
# ada di modul yang terpasang. Pesan di luar kamus ditampilkan apa adanya.
SOUNDNESS_TRANSLATIONS = {
    "Input is ok.": "Input valid.",
    "There is more than one initial or final marking.": "Ada lebih dari satu initial atau final marking.",
    "The Petri Net is not PM4Py Petri Net represenatation.": "Petri net bukan representasi Petri net PM4Py.",
    "There is no sink place.": "Tidak ada sink place.",
    "There is no source place.": "Tidak ada source place.",
    "There is more than one source place.": "Ada lebih dari satu source place.",
    "There is more than one sink place.": "Ada lebih dari satu sink place.",
    "Petri Net is a not a worflow net.": (
        "Petri net bukan workflow net (WF-net): WF-net harus punya tepat satu source place dan satu sink "
        "place, dan setiap place/transition berada di jalur dari source ke sink."),
    "Petri Net is a workflow net.": "Petri net adalah workflow net.",
    "Every place is covered by s-components.": "Setiap place tercakup S-component.",
    "Petri Net is unsound.": (
        "Petri net tidak sound: ada kemungkinan proses macet (deadlock), menyisakan token, atau punya task "
        "yang tidak pernah bisa dijalankan."),
    "There are no uncovered places in uniform invariants.": "Tidak ada place yang tak tercakup uniform invariant.",
    "There are no uncovered places in weighted invariants.": "Tidak ada place yang tak tercakup weighted invariant.",
    "No improper coditions.": "Tidak ada kondisi improper.",
    "There are no dead tasks.": "Tidak ada task mati (dead).",
    "All tasks are live.": "Semua task live.",
    "There are non-live tasks.": "Ada task yang tidak live.",
}
# kalimat yang diikuti daftar: dicocokkan lewat prefiks persis, daftarnya ditempel apa adanya
SOUNDNESS_PREFIX_TRANSLATIONS = {
    "The following places are not covered by an s-component: ": "Place berikut tidak tercakup S-component: ",
    "Not well-handled pairs are: ": "Pasangan yang tidak well-handled: ",
    "The following places are uncovered in uniform invariants: ": "Place berikut tidak tercakup uniform invariant: ",
    "The following places are uncovered in weighted invariants: ": "Place berikut tidak tercakup weighted invariant: ",
    "Improper WPD. The following are the improper conditions: ": "WPD improper. Kondisi improper: ",
    "The following sequences are unbounded: ": "Urutan berikut unbounded: ",
    "The following tasks are dead: ": "Task berikut mati (dead): ",
    "The following sequences lead to deadlocks: ": "Urutan berikut berujung deadlock: ",
}


def translate_soundness(message: str) -> str | None:
    """Terjemahan satu pesan diagnostik, atau None bila tidak dikenal."""
    if message in SOUNDNESS_TRANSLATIONS:
        return SOUNDNESS_TRANSLATIONS[message]
    for prefix, translated in SOUNDNESS_PREFIX_TRANSLATIONS.items():
        if message.startswith(prefix):
            return translated + message[len(prefix):]
    return None


# ==================================================================== registri
def _simplicity(log, net, im, fm):
    import pm4py
    return pm4py.simplicity_petri_net(net, im, fm)


def _fitness(log, net, im, fm):
    import pm4py
    return pm4py.fitness_token_based_replay(log, net, im, fm)


def _generalization(log, net, im, fm):
    import pm4py
    return pm4py.generalization_tbr(log, net, im, fm)


def _soundness(log, net, im, fm):
    import pm4py
    return pm4py.check_soundness(net, im, fm)


def _precision(log, net, im, fm):
    import pm4py
    return pm4py.precision_token_based_replay(log, net, im, fm)


@dataclass(frozen=True)
class MetricSpec:
    key: str
    dimension: str
    function: str
    call: Callable          # fungsi top-level (harus bisa di-pickle) (log, net, im, fm)
    reader: Callable
    needs_pm4py: bool = True    # anak meng-import PM4Py di fase start, di luar batas waktu metrik


# urutan eksekusi: soundness terakhir (selesai instan atau tidak sama sekali), jadi timeout/Hentikan
# soundness tidak menahan atau membatalkan metrik lain
DEFAULT_METRICS = (
    MetricSpec("simplicity", "Simplicity", "pm4py.simplicity_petri_net", _simplicity, read_float),
    MetricSpec("fitness", "Fitness", "pm4py.fitness_token_based_replay", _fitness, read_fitness),
    MetricSpec("generalization", "Generalization", "pm4py.generalization_tbr", _generalization, read_float),
    MetricSpec("precision", "Precision", "pm4py.precision_token_based_replay", _precision, read_float),
    MetricSpec("soundness", "Soundness", "pm4py.check_soundness", _soundness, read_soundness),
)


# ==================================================================== proses anak
def _watch_parent() -> None:
    """Induk mati keras (mis. di-kill) -> anak ikut keluar."""
    parent = mp.parent_process()
    if parent is None:
        return
    wait([parent.sentinel])
    os._exit(70)


def _run_metric(spec: MetricSpec, args: tuple) -> dict:
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        t0 = time.perf_counter()
        try:
            raw = spec.call(*args)
            seconds = time.perf_counter() - t0
            out = spec.reader(raw)
        except Exception as exc:
            seconds = time.perf_counter() - t0
            out = _na("exception", f"{type(exc).__name__}: {exc}"[:ERROR_LIMIT])
    seen = dict.fromkeys((w.category.__name__, str(w.message)) for w in caught)
    out["warnings"] = [{"category": c, "message": m} for c, m in seen]
    out["seconds"] = seconds
    return out


def _child_main(conn) -> None:
    os.environ[PROGRESS_ENV] = "False"      # sebelum PM4Py ter-import (lewat unpickle payload)
    threading.Thread(target=_watch_parent, daemon=True).start()
    conn.send(("hello",))
    specs = pickle.loads(conn.recv_bytes())
    args = pickle.loads(conn.recv_bytes())
    if any(s.needs_pm4py for s in specs):
        import pm4py  # noqa: F401
        from pm4py.util import constants
        constants.SHOW_PROGRESS_BAR = False
    conn.send(("ready",))
    for spec in specs:
        conn.send(("start", spec.key))
        conn.send(("done", spec.key, _run_metric(spec, args)))
    conn.send(("finished",))


# ==================================================================== induk
def _kill(proc) -> None:
    if proc.is_alive():
        proc.terminate()
        proc.join(5)
    if proc.is_alive():
        proc.kill()
    proc.join()


def _pending(conn) -> bool:
    """Ada pesan (atau EOF) yang menunggu. Windows melempar OSError bila anak sudah mati."""
    try:
        return conn.poll(0)
    except OSError:
        return False


class _Run:
    """State satu evaluasi di induk."""

    def __init__(self, specs, args_blob, timeout_s, startup_timeout_s, stop_event, on_event):
        self.todo = deque(specs)
        self.args_blob = args_blob
        self.timeout_s = timeout_s
        self.startup_timeout_s = startup_timeout_s
        self.stop_event = stop_event
        self.on_event = on_event
        self.results = {s.key: MetricResult(s.key, s.function) for s in specs}
        self.stopped = False

    def finish(self, **fields) -> None:
        """Catat hasil akhir metrik terdepan."""
        spec = self.todo.popleft()
        result = replace(self.results[spec.key], **fields)
        self.results[spec.key] = result
        if self.on_event:
            self.on_event("done", spec.key, result)

    def fail(self, kind: str, error: str) -> None:
        self.finish(status=NA, error=error, error_kind=kind)

    def fail_all(self, kind: str, error: str) -> None:
        while self.todo:
            self.fail(kind, error)

    def should_stop(self) -> bool:
        return self.stop_event is not None and self.stop_event.is_set()

    def stop(self) -> None:
        self.stopped = True
        self.fail_all("stopped", MSG_STOPPED)

    def one_process(self) -> None:
        """Jalankan metrik tersisa di satu proses anak; kembali saat proses itu tidak dipakai lagi."""
        ctx = mp.get_context("spawn")
        conn, child_conn = ctx.Pipe()
        proc = ctx.Process(target=_child_main, args=(child_conn,), daemon=True, name="evaluation")
        try:
            try:
                proc.start()
            except OSError as exc:
                self.fail_all("startup", f"{MSG_STARTUP} ({exc})"[:ERROR_LIMIT])
                return
            finally:
                child_conn.close()
            self._monitor(proc, conn)
        finally:
            if proc.pid is not None:
                _kill(proc)
            conn.close()

    def _monitor(self, proc, conn) -> None:
        ready, running = False, None
        deadline = time.monotonic() + self.startup_timeout_s
        while True:
            # pesan yang sudah ada diproses dulu: nilai yang selesai tidak boleh hilang
            while _pending(conn):
                try:
                    msg = conn.recv()
                except (EOFError, OSError):
                    return self._died(proc, ready)
                if msg[0] == "hello":
                    try:
                        conn.send_bytes(pickle.dumps(tuple(self.todo), protocol=5))
                        conn.send_bytes(self.args_blob)
                    except OSError:
                        return self._died(proc, ready)
                elif msg[0] == "ready":
                    ready, deadline = True, None
                elif msg[0] == "start":
                    running = msg[1]
                    deadline = None if self.timeout_s is None else time.monotonic() + self.timeout_s
                    self.results[running] = replace(self.results[running], status=RUNNING)
                    if self.on_event:
                        self.on_event("start", running, self.results[running])
                elif msg[0] == "done":
                    running, deadline = None, None
                    self.finish(**msg[2])
                else:   # finished
                    proc.join(5)
                    return
            if not self.todo:
                proc.join(5)
                return
            if self.should_stop():
                return self.stop()
            if deadline is not None and time.monotonic() >= deadline:
                if not ready:
                    return self.fail_all("startup", MSG_STARTUP)
                return self.fail("timeout", f"melebihi batas waktu {self.timeout_s:g} detik")
            if not proc.is_alive() and not _pending(conn):
                return self._died(proc, ready)
            wait([conn, proc.sentinel], timeout=POLL_S)

    def _died(self, proc, ready: bool) -> None:
        proc.join(5)
        if not ready:
            self.fail_all("startup", MSG_STARTUP)
        elif self.todo:
            self.fail("crashed", f"proses evaluasi berhenti tak terduga (exit code {proc.exitcode})")


def run_evaluation(df, net, im, fm, *, timeout_s: float | None = DEFAULT_TIMEOUT_S,
                   stop_event: threading.Event | None = None, on_event: Callable | None = None,
                   metrics: tuple = DEFAULT_METRICS,
                   startup_timeout_s: float = STARTUP_TIMEOUT_S) -> EvaluationResult:
    """Evaluasi model (net, im, fm) pada log aktif `df`. Memblokir; panggil dari background.

    on_event(kind, key, MetricResult) dipanggil di thread pemanggil: kind 'start' atau 'done'.
    Log aktif tidak diubah: anak menerima salinan pm4py_input(df). 0 case -> EmptyLogError.
    """
    from .discovery import EmptyLogError, pm4py_input
    from .loader import CASE_COL

    started, t0 = datetime.now(timezone.utc), time.perf_counter()
    log = pm4py_input(df)
    if log[CASE_COL].nunique() == 0:
        raise EmptyLogError("Log aktif berisi 0 case; evaluasi tidak dijalankan.")
    # permanen: diwarisi proses anak. Induk sudah meng-import PM4Py sehingga tidak terpengaruh.
    os.environ[PROGRESS_ENV] = "False"
    args_blob = pickle.dumps((log, net, im, fm), protocol=5)
    run = _Run(metrics, args_blob, timeout_s, startup_timeout_s, stop_event, on_event)
    while run.todo:
        if run.should_stop():
            run.stop()
            break
        run.one_process()
    return EvaluationResult(
        started_at=started, finished_at=datetime.now(timezone.utc),
        total_wall_seconds=time.perf_counter() - t0, timeout_s=timeout_s,
        execution_order=tuple(s.key for s in metrics), metrics=run.results, stopped_by_user=run.stopped)

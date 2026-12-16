"""State evaluasi model aktif + jembatan Qt ke analyzer.evaluation (proses anak).

`SessionController.evaluation` memegang SATU hasil evaluasi, milik model aktif. Job berjalan lewat
`SessionController.start_job` (busy_kind "evaluation") sehingga gerbang busy/closing sama dengan job
lain. `on_event` runner dipanggil di thread worker dan hanya meng-emit sinyal `_event`; Qt
mengantrekannya ke GUI thread.

Hasil terikat pada token (revision log aktif, model_serial): token berubah -> hasil dikosongkan
dengan pesan, dan kiriman dari run lama dibuang (CLAUDE.md §2.7).

Sinyal:
    changed()             state keseluruhan berubah (mulai, Hentikan, selesai, gagal, dikosongkan)
    metric_changed(str)   satu metrik mulai / selesai (argumen = key)
"""

from __future__ import annotations

import threading
import time

from PySide6.QtCore import QObject, Signal

from analyzer.evaluation import DEFAULT_METRICS, DEFAULT_TIMEOUT_S, OK, MetricResult, run_evaluation

BUSY_KIND = "evaluation"
BUSY_MSG = "Evaluasi model…"
EVAL_CLEARED = "Hasil evaluasi dihapus karena model/log aktif berubah. Jalankan ulang evaluasi."


def summary_text(result) -> str:
    """Ringkasan satu baris tanpa durasi: 'Evaluasi selesai: …' atau 'Evaluasi dihentikan …'."""
    total = len(result.metrics)
    ok = sum(m.status == OK for m in result.metrics.values())
    head = "Evaluasi dihentikan (hasil sebagian)" if result.stopped_by_user else "Evaluasi selesai"
    if ok == total:
        return f"{head}: {ok} dari {total} berhasil"
    return f"{head}: {ok} berhasil, {total - ok} N/A"


class EvaluationController(QObject):
    changed = Signal()
    metric_changed = Signal(str)
    _event = Signal(int, str, str, object)      # run_id, kind, key, MetricResult

    def __init__(self, controller):
        super().__init__(controller)
        self.controller = controller
        self.metrics = DEFAULT_METRICS          # test menggantinya dengan fungsi tiruan
        self.rows: dict = {}                    # key -> MetricResult (juga selama berjalan)
        self.started: dict = {}                 # key -> time.monotonic() saat metrik mulai
        self.result = None                      # EvaluationResult setelah run selesai
        self.running = False
        self.stopping = False
        self.message = ""                       # status bila hasil dikosongkan / gagal
        self.failed = False
        self.timeout_s: float | None = DEFAULT_TIMEOUT_S
        self._token = None
        self._run_id = 0
        self._stop: threading.Event | None = None
        self._event.connect(self._on_event)
        controller.model_changed.connect(self._check_token)
        controller.active_log_changed.connect(self._check_token)

    # ---------------------------------------------------------------- state
    def _current_token(self) -> tuple:
        return self.controller.session.revision, self.controller.model_serial

    def can_start(self) -> bool:
        c = self.controller
        return (c.session.has_log and c.model is not None and not c.busy and not c.closing
                and c.active_case_count() > 0)

    # ---------------------------------------------------------------- jalankan / hentikan
    def start(self, timeout_s: float | None = DEFAULT_TIMEOUT_S) -> bool:
        """Evaluasi model aktif pada log aktif. Hasil lama dikosongkan di awal."""
        if not self.can_start():
            return False
        c = self.controller
        df, model, specs = c.session.active, c.model, tuple(self.metrics)
        net, im, fm = model.net, model.im, model.fm
        run_no = c.model_run_no
        self._run_id += 1
        run_id, token, stop = self._run_id, self._current_token(), threading.Event()
        self._token, self._stop, self.timeout_s = token, stop, timeout_s
        self.rows = {s.key: MetricResult(s.key, s.function) for s in specs}
        self.started, self.result, self.message, self.failed = {}, None, "", False
        self.running, self.stopping = True, False
        emit = self._event.emit

        def job(_progress):
            return run_evaluation(df, net, im, fm, timeout_s=timeout_s, stop_event=stop, metrics=specs,
                                  on_event=lambda kind, key, r: emit(run_id, kind, key, r))

        def stale() -> bool:
            return run_id != self._run_id or token != self._current_token()

        def done(result):
            self.running = self.stopping = False
            if stale():
                c._set_busy(False, "Hasil evaluasi dibuang karena model/log aktif berubah.")
            else:
                self.result, self.rows = result, dict(result.metrics)
                c._set_busy(False, summary_text(result) + ".")
                c.set_run_evaluation(run_no, result.to_dict())
            self.changed.emit()

        def error(m):
            self.running = self.stopping = False
            if not stale():
                self.rows, self.message, self.failed = {}, f"Evaluasi gagal:\n{m}", True
            c._set_busy(False, "Evaluasi gagal.")
            self.changed.emit()

        c.start_job(BUSY_MSG, job, done, error, BUSY_KIND)
        self.changed.emit()
        return True

    def stop(self) -> bool:
        """Minta runner membunuh proses anak; hasil akhir datang lewat jalur biasa."""
        if not self.running or self._stop is None:
            return False
        self.stopping = True
        self._stop.set()
        self.changed.emit()
        return True

    # ---------------------------------------------------------------- kiriman dari worker
    def _on_event(self, run_id: int, kind: str, key: str, result) -> None:
        if (run_id != self._run_id or self.controller.closing or not self.running
                or self._token != self._current_token()):
            return
        self.rows[key] = result
        if kind == "start":
            self.started[key] = time.monotonic()
        self.metric_changed.emit(key)

    # ---------------------------------------------------------------- pengosongan
    def _check_token(self) -> None:
        if self._token is None or self._token == self._current_token():
            return
        had_result = bool(self.rows)
        self._token = None
        self._run_id += 1               # kiriman run lama tidak dipakai lagi
        if self._stop is not None:
            self._stop.set()
        self.rows, self.started, self.result, self.failed = {}, {}, None, False
        self.message = EVAL_CLEARED if had_result else ""
        self.changed.emit()

"""Lapisan Qt tipis di atas analyzer.session.LogSession.

Semua view membaca log dari `controller.session` dan mendengarkan sinyal di sini;
tidak ada view yang menyimpan salinan log sendiri.

Parse dan normalisasi berjalan di background thread (QThreadPool via gui.worker).
LogSession hanya diubah di main thread (di slot penyelesaian worker).

Sinyal:
    busy_changed(bool, str)   mulai/selesai proses berat + teks status
    progress(str)             pesan progres dari background thread
    raw_parsed(object)        RawLog baru siap dipetakan (log aktif BELUM berubah)
    parse_failed(str)         parse gagal; log aktif & file di panel mapping tidak berubah
    mapping_failed(str)       mapping ditolak; log aktif tidak berubah
    log_loaded()              mapping berhasil, log baru terpasang
    active_log_changed()      log aktif berubah (setelah log_loaded dan setiap Apply filter berhasil)
    filters_applied(object)   Apply berhasil; argumen = StackResult (rincian per langkah)
    filters_failed(object, str)  Apply gagal/dibuang; argumen = stack yang dicoba + pesan.
                              Log aktif TIDAK berubah.
    model_changed()           model aktif / pesan status model berubah (lihat run_discovery)

Satu model aktif (CLAUDE.md §2.7, §6 Discovery): `model` (DiscoveryResult atau None) +
`model_message` (teks status bila tidak ada model). Model dikosongkan di AWAL setiap run dan
setiap kali log aktif berubah; hasil run dengan revision lama dibuang.

Evaluasi model aktif ada di `controller.evaluation` (gui/evaluation_controller.py); token hasilnya
memakai `revision` log aktif + `model_serial` (naik setiap kali model/status model diganti).

Status sibuk (`busy`, `busy_kind`): satu pekerjaan berat sekaligus ("import", "mapping",
"export", "apply", "discovery", "evaluation"). Selama sibuk, semua aksi yang mengubah log atau menulis file
(Buka file XES, Gunakan mapping, ekspor, Filter…) nonaktif (CLAUDE.md §6).
"""

from __future__ import annotations

import time

from PySide6.QtCore import QObject, Signal

from analyzer.discovery import ALGORITHMS, discover
from analyzer.filters import FilterError, apply_stack, stack_problems
from analyzer.formatting import fmt_seconds
from analyzer.loader import LogValidationError, RawLog, read_xes_raw
from analyzer.mapping import ColumnMapping, MappingError, normalize
from analyzer.petri_render import render_dot, render_model
from analyzer.run_history import RunHistory
from analyzer.session import LogSession

from . import worker
from .evaluation_controller import EvaluationController

CLOSING_MSG = "Menunggu proses selesai sebelum menutup…"
MODEL_NONE = "Belum ada model. Jalankan Alpha, Heuristics, atau Inductive Miner pada log aktif."
MODEL_CLEARED = ("Model dihapus karena log aktif berubah (filter diterapkan atau log baru dimuat). "
                 "Jalankan ulang discovery.")
MODEL_DISCARDED = "Hasil discovery dibuang karena log aktif berubah selama run. Jalankan ulang discovery."


def svg_is_valid(svg: bytes | None) -> bool:
    """True bila QtSvg bisa membaca SVG ini (aman dipanggil di background thread)."""
    if not svg:
        return False
    from PySide6.QtSvg import QSvgRenderer
    return QSvgRenderer(svg).isValid()


def discovery_job(df, algorithm: str, source_name, filters, revision):
    """Isi job discovery (background): discover -> render DOT/SVG -> PNG fallback bila SVG tidak
    valid di QtSvg. Return (DiscoveryResult, png_fallback | None)."""
    def job(progress):
        label = ALGORITHMS[algorithm].label
        progress(f"Discovery {label}: menjalankan fungsi PM4Py ...")
        result = discover(df, algorithm, source_name=source_name, filters=filters, revision=revision)
        progress(f"Discovery {label} selesai; render Petri net (Graphviz) ...")
        png = None
        if render_model(result) and not svg_is_valid(result.svg):
            try:
                png = render_dot(result.dot, "png")
            except Exception:  # noqa: BLE001 - fallback opsional; pesan ditampilkan di viewer
                png = None
        return result, png
    return job


class SessionController(QObject):
    busy_changed = Signal(bool, str)
    progress = Signal(str)
    raw_parsed = Signal(object)
    parse_failed = Signal(str)
    mapping_failed = Signal(str)
    log_loaded = Signal()
    active_log_changed = Signal()
    filters_applied = Signal(object)
    filters_failed = Signal(object, str)
    model_changed = Signal()
    history_changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.session = LogSession()
        self.pending: RawLog | None = None   # file yang tampil di panel mapping
        self.busy_since: float | None = None
        self.busy_kind: str | None = None
        self.busy_msg: str = ""
        self.closing: bool = False              # aplikasi menunggu ditutup (lihat begin_closing)
        self.model = None                       # DiscoveryResult model aktif, atau None
        self.model_png: bytes | None = None     # PNG fallback bila SVG tidak valid di QtSvg
        self.model_message: str = MODEL_NONE    # status bila tidak ada model (atau catatan run)
        self.model_failed: bool = False         # model_message berisi kegagalan run
        self.model_serial: int = 0              # naik setiap model diganti/dikosongkan
        self.history = RunHistory()             # arsip catatan run; tidak ikut dikosongkan
        self.model_run_no: int | None = None    # nomor run model aktif di riwayat
        self.active_log_changed.connect(self._on_active_log_changed)
        # dibuat setelah koneksi di atas: model dikosongkan dulu, baru token evaluasi diperiksa
        self.evaluation = EvaluationController(self)

    @property
    def busy(self) -> bool:
        return self.busy_since is not None

    def pending_is_active(self) -> bool:
        return self.pending is not None and self.pending is self.session.raw

    def _set_busy(self, busy: bool, msg: str, kind: str | None = None) -> None:
        self.busy_since = time.monotonic() if busy else None
        self.busy_kind = kind if busy else None
        self.busy_msg = msg if busy else ""
        self.busy_changed.emit(busy, msg)

    # ---------------------------------------------------------------- parse
    def parse(self, path: str) -> bool:
        if self.busy or self.closing:
            return False
        self._set_busy(True, f"Mengimpor {path} ...", "import")

        def job(progress):
            try:
                return True, read_xes_raw(path, progress)
            except LogValidationError as exc:
                return False, str(exc)

        self._launch(job, self._on_parsed, lambda m: self._on_crash(m, self.parse_failed))
        return True

    def _on_parsed(self, payload) -> None:
        ok, value = payload
        if ok:
            self.pending = value
            self._set_busy(False, f"Parse selesai: {value.filename} ({fmt_seconds(value.parse_seconds)}). "
                                  "Periksa mapping lalu klik 'Gunakan mapping'.")
            self.raw_parsed.emit(value)
        else:
            self._set_busy(False, "Impor gagal.")
            self.parse_failed.emit(value)

    # ---------------------------------------------------------------- mapping
    def apply_mapping(self, mapping: ColumnMapping) -> bool:
        if self.busy or self.closing or self.pending is None:
            return False
        raw = self.pending
        self._set_busy(True, f"Menerapkan mapping pada {raw.filename} ...", "mapping")

        def job(progress):
            progress("Normalisasi log (mapping, validasi, pengurutan event)...")
            try:
                return True, normalize(raw.df, mapping)
            except MappingError as exc:
                return False, str(exc)

        def done(payload):
            ok, value = payload
            if ok:
                self.session.commit(raw, value)
                self._set_busy(False, f"Log aktif: {raw.filename}.")
                self.log_loaded.emit()
                self.active_log_changed.emit()
            else:
                self._set_busy(False, "Mapping ditolak.")
                self.mapping_failed.emit(value)

        self._launch(job, done, lambda m: self._on_crash(m, self.mapping_failed))
        return True

    # ---------------------------------------------------------------- filter stack (Apply)
    def apply_filters(self, filters) -> bool:
        """Terapkan filter stack di background atas log ternormalisasi.

        Validasi (problems) dulu di main thread; stack tidak valid -> filters_failed, tanpa
        background job. Hasil dipasang lewat commit_filters(..., base_revision): bila revision
        sudah berganti selama hitungan, hasil DIBUANG (CLAUDE.md §2.7). Gagal -> filters_failed,
        log aktif tidak berubah. Mengembalikan False bila tidak dijalankan (belum ada log/sibuk).
        """
        s = self.session
        if self.busy or self.closing or not s.has_log:
            return False
        filters = list(filters)
        df, base = s.normalized.df, s.revision
        problems = stack_problems(df, filters)
        if problems:
            self.filters_failed.emit(filters, "Filter belum lengkap:\n" + "\n".join(problems))
            return False
        n = len(filters)
        self._set_busy(True, f"Menerapkan filter ({n} filter) ..." if n else "Menghapus semua filter ...", "apply")

        def job(progress):
            try:
                return True, apply_stack(df, filters, progress)
            except FilterError as exc:
                return False, str(exc)

        def done(payload):
            ok, value = payload
            if not ok:
                self._set_busy(False, "Filter gagal diterapkan. Log aktif tidak berubah.")
                self.filters_failed.emit(filters, value)
                return
            if not s.commit_filters(filters, value, base):
                self._set_busy(False, "Hasil filter dibuang karena log aktif berubah selama penerapan.")
                self.filters_failed.emit(filters, "Log aktif berubah selama filter diterapkan; hasil lama dibuang. "
                                                  "Terapkan ulang filter.")
                return
            self._set_busy(False, f"Filter diterapkan: {s.filter_status().text()} ({fmt_seconds(value.seconds)}).")
            self.filters_applied.emit(value)
            self.active_log_changed.emit()

        def error(m):
            self._set_busy(False, "Filter gagal diterapkan. Log aktif tidak berubah.")
            self.filters_failed.emit(filters, "Kesalahan tak terduga:\n" + m)

        self._launch(job, done, error)
        return True

    # ---------------------------------------------------------------- discovery (satu model aktif)
    def active_case_count(self) -> int:
        s = self.session
        return s.filter_status().active_cases if s.has_log else 0

    def set_run_evaluation(self, number: int | None, evaluation: dict) -> None:
        if self.history.set_evaluation(number, evaluation):
            self.history_changed.emit()

    def remove_runs(self, numbers) -> None:
        if not self.busy and self.history.remove(numbers):
            self.history_changed.emit()

    def clear_history(self) -> None:
        if not self.busy and len(self.history):
            self.history.clear()
            self.history_changed.emit()

    def _set_model(self, model, message: str, png: bytes | None = None, failed: bool = False,
                   run_no: int | None = None) -> None:
        self.model_run_no = run_no
        self.model, self.model_png, self.model_message, self.model_failed = model, png, message, failed
        self.model_serial += 1
        self.model_changed.emit()

    def _on_active_log_changed(self) -> None:
        """Log aktif berubah -> model dikosongkan (dengan pesan bila memang ada model)."""
        if self.model is not None:
            self._set_model(None, MODEL_CLEARED)
        elif self.model_message != MODEL_NONE:     # pesan run gagal/dibuang lama tidak relevan lagi
            self._set_model(None, MODEL_NONE)

    def run_discovery(self, algorithm: str) -> bool:
        """Jalankan discovery + render di background (busy_kind 'discovery').

        Model lama DIKOSONGKAN di awal run (run gagal tidak menyisakan model lama). Hasil dengan
        revision yang sudah berganti dibuang. False bila tidak dijalankan (sibuk / belum ada log /
        log aktif 0 case / algoritma tidak dikenal).
        """
        s = self.session
        if self.busy or self.closing or not s.has_log or algorithm not in ALGORITHMS or self.active_case_count() == 0:
            return False
        alg = ALGORITHMS[algorithm]
        rev, df, filters, source = s.revision, s.active, list(s.filters), s.raw.filename
        self._set_model(None, f"Menjalankan {alg.label} ... Model lama sudah dihapus.")
        job = discovery_job(df, algorithm, source, filters, rev)

        def done(payload):
            result, png = payload
            if rev != s.revision:
                self._set_busy(False, "Hasil discovery dibuang karena log aktif berubah.")
                self._set_model(None, MODEL_DISCARDED)
                return
            rec = result.record
            note = f"{alg.label} selesai: discovery {fmt_seconds(rec.discovery_s, 2)}"
            note += (f", render {fmt_seconds(rec.render_s, 2)}." if result.render_error is None
                     else "; render gagal.")
            self._set_busy(False, note)
            run_no = self.history.add(rec)
            self._set_model(result, note, png, run_no=run_no)
            self.history_changed.emit()

        def error(m):
            self._set_busy(False, f"Discovery {alg.label} gagal.")
            if rev == s.revision:
                self._set_model(None, f"Discovery {alg.label} gagal:\n{m}", failed=True)

        return self._start_job(f"Discovery {alg.label}…", job, done, error, "discovery")

    def start_job(self, msg, job, done, error, kind) -> bool:
        """Seperti run_job, tetapi `done`/`error` sendiri yang melepas status sibuk (_set_busy).
        False bila sedang sibuk / aplikasi menunggu ditutup."""
        if self.busy or self.closing:
            return False
        return self._start_job(msg, job, done, error, kind)

    def _start_job(self, msg, job, done, error, kind) -> bool:
        self._set_busy(True, msg, kind)
        self._launch(job, done, error)
        return True

    # ---------------------------------------------------------------- penutupan aplikasi
    def begin_closing(self) -> None:
        """Aplikasi menunggu ditutup: tidak ada job baru; hasil job yang masih berjalan tidak
        ditampilkan/dipasang (file ekspor tetap diselesaikan oleh job itu sendiri)."""
        self.closing = True
        worker.stop_accepting()

    def _launch(self, job, done, error) -> None:
        """worker.start + gerbang `closing` di callback (main thread)."""
        def guard(fn):
            def wrapped(arg):
                if self.closing:
                    self._set_busy(False, CLOSING_MSG)
                    return
                fn(arg)
            return wrapped
        if worker.start(job, guard(done), guard(error), self.progress.emit) is None:
            self._set_busy(False, CLOSING_MSG)

    # ---------------------------------------------------------------- pekerjaan berat lain (mis. ekspor)
    def run_job(self, msg: str, job, on_done, on_error, kind: str = "export") -> bool:
        """Jalankan job(progress) di background dengan status sibuk (Import nonaktif selama berjalan).

        on_done(hasil) / on_error(pesan) dipanggil di main thread setelah status sibuk dilepas.
        """
        if self.busy or self.closing:
            return False
        self._set_busy(True, msg, kind)

        def done(result):
            self._set_busy(False, "")
            on_done(result)

        def error(m):
            self._set_busy(False, "Terjadi kesalahan.")
            on_error(m)

        self._launch(job, done, error)
        return True

    # ---------------------------------------------------------------- error tak terduga
    def _on_crash(self, msg: str, signal) -> None:
        self._set_busy(False, "Terjadi kesalahan tak terduga.")
        signal.emit("Kesalahan tak terduga:\n" + msg)

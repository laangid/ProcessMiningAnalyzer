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
    active_log_changed()      log aktif berubah (setelah log_loaded; nanti juga setiap Apply filter)
"""

from __future__ import annotations

import time

from PySide6.QtCore import QObject, Signal

from analyzer.formatting import fmt_seconds
from analyzer.loader import LogValidationError, RawLog, read_xes_raw
from analyzer.mapping import ColumnMapping, MappingError, normalize
from analyzer.session import LogSession

from . import worker


class SessionController(QObject):
    busy_changed = Signal(bool, str)
    progress = Signal(str)
    raw_parsed = Signal(object)
    parse_failed = Signal(str)
    mapping_failed = Signal(str)
    log_loaded = Signal()
    active_log_changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.session = LogSession()
        self.pending: RawLog | None = None   # file yang tampil di panel mapping
        self.busy_since: float | None = None

    @property
    def busy(self) -> bool:
        return self.busy_since is not None

    def pending_is_active(self) -> bool:
        return self.pending is not None and self.pending is self.session.raw

    def _set_busy(self, busy: bool, msg: str) -> None:
        self.busy_since = time.monotonic() if busy else None
        self.busy_changed.emit(busy, msg)

    # ---------------------------------------------------------------- parse
    def parse(self, path: str) -> bool:
        if self.busy:
            return False
        self._set_busy(True, f"Mengimpor {path} ...")

        def job(progress):
            try:
                return True, read_xes_raw(path, progress)
            except LogValidationError as exc:
                return False, str(exc)

        worker.start(job, self._on_parsed, lambda m: self._on_crash(m, self.parse_failed), self.progress.emit)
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
        if self.busy or self.pending is None:
            return False
        raw = self.pending
        self._set_busy(True, f"Menerapkan mapping pada {raw.filename} ...")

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

        worker.start(job, done, lambda m: self._on_crash(m, self.mapping_failed), self.progress.emit)
        return True

    # ---------------------------------------------------------------- pekerjaan berat lain (mis. ekspor)
    def run_job(self, msg: str, job, on_done, on_error) -> bool:
        """Jalankan job(progress) di background dengan status sibuk (Import nonaktif selama berjalan).

        on_done(hasil) / on_error(pesan) dipanggil di main thread setelah status sibuk dilepas.
        """
        if self.busy:
            return False
        self._set_busy(True, msg)

        def done(result):
            self._set_busy(False, "")
            on_done(result)

        def error(m):
            self._set_busy(False, "Terjadi kesalahan.")
            on_error(m)

        worker.start(job, done, error, self.progress.emit)
        return True

    # ---------------------------------------------------------------- error tak terduga
    def _on_crash(self, msg: str, signal) -> None:
        self._set_busy(False, "Terjadi kesalahan tak terduga.")
        signal.emit("Kesalahan tak terduga:\n" + msg)

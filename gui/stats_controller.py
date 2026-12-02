"""Statistik log aktif yang dibagi Statistics view dan Cases view.

Satu StatsController per jendela. Setiap kali log aktif berubah (revision naik):
1. `pending(revision)` dipancarkan LANGSUNG, sehingga view menampilkan "Menghitung…"
   sebelum ada kesempatan menampilkan angka revision lama;
2. statistik inti (Global, Activity, Resource, varian, daftar case) dihitung sekali
   di background (analyzer.stats.compute_log_stats);
3. hasil diterima lewat RevisionCache: hasil dengan revision lama (log sudah berganti
   saat hitungan berjalan) DIBUANG, tidak dipancarkan.
Statistik atribut dihitung lazy per atribut dan di-cache per (revision, atribut).

Sinyal:
    pending(int)                  revision baru, statistik inti sedang dihitung
    ready(int)                    statistik inti revision ini siap (lihat .stats)
    failed(int, str)              hitungan revision ini gagal
    attribute_ready(int, str)     statistik atribut siap (lihat .attribute(col))
    attribute_failed(int, str, str)
"""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from analyzer.stats import LogStats, RevisionCache, attribute_stats, compute_log_stats

from . import worker
from .session import SessionController

ZERO_CASE_TEXT = "Tidak ada case yang lolos filter. Ubah filter lewat tombol Filter…"


def apply_notes(session) -> list:
    """Catatan per langkah dari penerapan filter stack terakhir ("Filter i: ...")."""
    res = session.last_apply
    if res is None:
        return []
    return [f"Filter {st.index}: {n}" for st in res.steps for n in st.notes]


def zero_case_text(session) -> str:
    """Pesan informatif untuk log aktif 0 case, beserta catatan filter yang menjelaskan sebabnya."""
    notes = apply_notes(session)
    return ZERO_CASE_TEXT + ("\n\nCatatan filter:\n" + "\n".join(notes) if notes else "")


class StatsController(QObject):
    pending = Signal(int)
    ready = Signal(int)
    failed = Signal(int, str)
    attribute_ready = Signal(int, str)
    attribute_failed = Signal(int, str, str)

    def __init__(self, controller: SessionController, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.cache = RevisionCache()
        self._attr_running: set = set()     # (revision, kolom) yang sedang dihitung
        self.last_error: str | None = None
        controller.active_log_changed.connect(self.recompute)

    # ---------------------------------------------------------------- status
    @property
    def session(self):
        return self.controller.session

    @property
    def revision(self) -> int:
        return self.session.revision

    @property
    def stats(self) -> LogStats | None:
        """Statistik revision SAAT INI, atau None (belum ada log / masih menghitung / gagal)."""
        return self.cache.get(self.revision) if self.session.has_log else None

    def is_computing(self) -> bool:
        return self.session.has_log and self.stats is None and self.last_error is None

    # ---------------------------------------------------------------- statistik inti
    def recompute(self) -> None:
        s = self.session
        if not s.has_log:
            return
        rev, df = s.revision, s.active
        mapped = s.mapping is not None and s.mapping.resource is not None
        self.last_error = None
        self.pending.emit(rev)

        def job(_progress):
            return compute_log_stats(df, resource_mapped=mapped, revision=rev)

        def done(stats):
            if self.cache.offer(stats, self.revision):
                self.ready.emit(rev)
            # else: log aktif sudah berganti -> hasil basi dibuang

        def error(msg):
            if rev == self.revision:
                self.last_error = msg
                self.failed.emit(rev, msg)

        worker.start(job, done, error)

    # ---------------------------------------------------------------- atribut (lazy)
    def attribute(self, column: str):
        return self.cache.get_attribute(column, self.revision) if self.session.has_log else None

    def request_attribute(self, column: str) -> None:
        s = self.session
        if not s.has_log or not column:
            return
        rev, df = s.revision, s.active
        if self.cache.get_attribute(column, rev) is not None:
            self.attribute_ready.emit(rev, column)
            return
        if (rev, column) in self._attr_running:
            return
        self._attr_running.add((rev, column))

        def job(_progress):
            return attribute_stats(df, column)

        def done(result):
            self._attr_running.discard((rev, column))
            if self.cache.offer_attribute(rev, column, result, self.revision):
                self.attribute_ready.emit(rev, column)

        def error(msg):
            self._attr_running.discard((rev, column))
            if rev == self.revision:
                self.attribute_failed.emit(rev, column, msg)

        worker.start(job, done, error)

"""Menjalankan komputasi berat di background thread agar GUI tidak membeku.

Pelacak job (untuk penutupan aplikasi yang bersih, CLAUDE.md §6):
- active_count()   : jumlah job yang belum selesai (termasuk job ringan: statistik, profil, nilai).
- tracker.idle     : di-emit (main thread) setiap kali job terakhir selesai, SESUDAH callback
                     on_done/on_error job itu dijalankan.
- stop_accepting() : setelah dipanggil, start() tidak memulai job baru (return None). Dipakai
                     saat aplikasi menunggu ditutup: job yang sedang berjalan tetap selesai,
                     tidak ada job baru (mis. statistik yang dipicu Apply yang baru selesai).
"""

from __future__ import annotations

import traceback

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal


class _Signals(QObject):
    progress = Signal(str)
    finished = Signal(object)
    error = Signal(str)


class Task(QRunnable):
    """Membungkus fungsi fn(progress_callback) -> hasil."""

    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.signals = _Signals()
        self.setAutoDelete(True)

    def run(self):
        try:
            result = self.fn(self.signals.progress.emit)
        except Exception as exc:  # tampilkan pesan error yang jelas ke pengguna
            msg = f"{type(exc).__name__}: {exc}"
            self.signals.error.emit(msg + "\n\n" + traceback.format_exc(limit=3))
        else:
            self.signals.finished.emit(result)


class _Tracker(QObject):
    idle = Signal()


tracker = _Tracker()
_ACTIVE = set()  # simpan referensi agar objek sinyal tidak terhapus garbage collector
_accepting = True


def active_count() -> int:
    return len(_ACTIVE)


def is_idle() -> bool:
    return not _ACTIVE


def accepting() -> bool:
    return _accepting


def stop_accepting() -> None:
    global _accepting
    _accepting = False


def resume_accepting() -> None:
    """Hanya untuk test (satu proses pytest membuat banyak MainWindow)."""
    global _accepting
    _accepting = True


def start(fn, on_done, on_error, on_progress=None) -> Task | None:
    if not _accepting:
        return None
    task = Task(fn)
    task.setAutoDelete(False)
    _ACTIVE.add(task)

    def _cleanup(*_):
        _ACTIVE.discard(task)
        if not _ACTIVE:
            tracker.idle.emit()

    task.signals.finished.connect(on_done)
    task.signals.error.connect(on_error)
    task.signals.finished.connect(_cleanup)
    task.signals.error.connect(_cleanup)
    if on_progress is not None:
        task.signals.progress.connect(on_progress)
    QThreadPool.globalInstance().start(task)
    return task

"""LogProfileStore: info log untuk editor filter (rentang waktu, min/maks durasi & event per
case, varian), dihitung di background dan di-cache per log TERNORMALISASI.

Pola sama dengan ValueCatalogStore: ready() / failed(msg) hanya dipancarkan untuk log yang
masih sama; hasil untuk log lama (log/mapping berganti selama hitungan) dibuang.
`synchronous=True` menghitung langsung di thread pemanggil (dipakai test).
`compute` (default log_profile) bisa diganti fungsi lain atas DataFrame log ternormalisasi,
mis. filters.numeric_column_ranges untuk editor Attribute rentang (sesi F-2).
"""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from analyzer.stats import log_profile

from . import worker


class LogProfileStore(QObject):
    ready = Signal()
    failed = Signal(str)

    def __init__(self, session, parent=None, synchronous: bool = False, compute=log_profile):
        super().__init__(parent)
        self.session = session
        self.compute = compute
        self.synchronous = synchronous
        self._norm = None
        self._profile = None      # LogProfile (default) atau hasil `compute`
        self._running = False
        self.error: str | None = None

    def _check_log(self) -> None:
        if self._norm is not self.session.normalized:
            self._norm = self.session.normalized
            self._profile = None
            self._running = False
            self.error = None

    def get(self):
        self._check_log()
        return self._profile

    def is_running(self) -> bool:
        self._check_log()
        return self._running

    def request(self) -> None:
        """Mulai hitung bila belum ada (no-op bila sudah ada / sedang dihitung)."""
        self._check_log()
        norm = self._norm
        if norm is None:
            return
        if self._profile is not None:
            self.ready.emit()
            return
        if self._running:
            return
        if self.synchronous:
            try:
                self._profile = self.compute(norm.df)
            except Exception as exc:  # noqa: BLE001 - pesan ke pengguna
                self.error = f"{type(exc).__name__}: {exc}"
                self.failed.emit(self.error)
                return
            self.ready.emit()
            return
        self._running = True
        df = norm.df

        def done(profile):
            if self._norm is not norm:
                return                  # log sudah berganti: hasil basi dibuang
            self._running = False
            self._profile = profile
            self.ready.emit()

        def error(msg):
            if self._norm is not norm:
                return
            self._running = False
            self.error = msg
            self.failed.emit(msg)

        compute = self.compute
        worker.start(lambda _p: compute(df), done, error)

"""Objek state pusat (LogSession), logika murni tanpa Qt.

Menyimpan satu log yang sedang dipakai aplikasi:
    raw         : RawLog hasil parse (dipakai lagi untuk mapping ulang tanpa parse ulang)
    mapping     : ColumnMapping aktif
    normalized  : NormalizedLog (hasil mapping + normalisasi)
    filters     : filter stack (list analyzer.filters.LogFilter), diterapkan berurutan
    active      : log aktif = hasil filter stack atas normalized.df
    revision    : naik setiap kali log aktif berubah (dipakai untuk mendeteksi hasil basi)

Aturan penting: load() hanya mengganti state bila normalisasi SUKSES. Impor atau
mapping yang gagal tidak menyentuh log yang sedang aktif. Filter stack yang tidak
valid (FilterError) juga tidak menyentuh log aktif.

Penerapan filter di background: ambil `revision` + `normalized.df`, jalankan
filters.apply_stack() di thread lain, lalu `commit_filters(..., base_revision)`.
Hasil yang revision dasarnya sudah tidak berlaku (log/mapping/stack berganti
selama hitungan) DITOLAK (CLAUDE.md §2.7).
"""

from __future__ import annotations

from dataclasses import dataclass, field
import pandas as pd

from .filters import LogFilter, StackResult, apply_stack  # noqa: F401  (LogFilter: kontrak filter stack)
from .formatting import fmt_int, fmt_pct, fmt_ts
from .loader import ACT_COL, CASE_COL, TIME_COL, RawLog
from .mapping import ColumnMapping, NormalizedLog, normalize, user_columns


@dataclass(frozen=True)
class FilterStatus:
    active_cases: int
    total_cases: int
    active_events: int
    total_events: int

    @property
    def case_pct(self) -> float:
        return 100.0 * self.active_cases / self.total_cases if self.total_cases else 0.0

    def text(self) -> str:
        return (f"{fmt_int(self.active_cases)} dari {fmt_int(self.total_cases)} case ({fmt_pct(self.case_pct)}) "
                f"· {fmt_int(self.active_events)} event")


@dataclass(frozen=True)
class LogSummary:
    path: str
    filename: str
    n_cases: int
    n_events: int
    n_activities: int
    attributes: list
    start: pd.Timestamp
    end: pd.Timestamp
    resource_source: str | None
    parse_seconds: float
    warnings: list = field(default_factory=list)

    @property
    def time_range_text(self) -> str:
        return f"{fmt_ts(self.start)} – {fmt_ts(self.end)} (UTC)"

    @property
    def resource_text(self) -> str:
        return f"dipetakan dari '{self.resource_source}'" if self.resource_source else "tidak dipetakan"

    def lines(self) -> list:
        """Ringkasan sebagai baris teks (dipakai panel Import dan scripts/inspect_log.py)."""
        out = [
            f"File          : {self.path}",
            f"Case          : {fmt_int(self.n_cases)}",
            f"Event         : {fmt_int(self.n_events)}",
            f"Aktivitas     : {fmt_int(self.n_activities)}",
            f"{f'Atribut ({len(self.attributes)})':<14}: {', '.join(self.attributes)}",
            f"Rentang waktu : {self.time_range_text}",
            f"Resource      : {self.resource_text}",
        ]
        out += [f"PERINGATAN    : {w}" for w in self.warnings] or ["Peringatan    : tidak ada"]
        return out


class LogSession:
    def __init__(self):
        self.raw: RawLog | None = None
        self.mapping: ColumnMapping | None = None
        self.normalized: NormalizedLog | None = None
        self.filters: list = []
        self.active: pd.DataFrame | None = None
        self.last_apply: StackResult | None = None    # rincian penerapan stack terakhir
        self.revision: int = 0

    # ---------------------------------------------------------------- muat log
    @property
    def has_log(self) -> bool:
        return self.normalized is not None

    def load(self, raw: RawLog, mapping: ColumnMapping) -> NormalizedLog:
        """Normalisasi lalu commit. Bila normalize() gagal (MappingError), state lama tetap utuh."""
        norm = normalize(raw.df, mapping)
        self.commit(raw, norm)
        return norm

    def commit(self, raw: RawLog, norm: NormalizedLog) -> None:
        """Pasang log yang sudah dinormalisasi (mis. di background thread). Filter stack di-reset."""
        self.raw, self.mapping, self.normalized = raw, norm.mapping, norm
        self.filters = []
        self._recompute()

    # ---------------------------------------------------------------- filter stack
    def set_filters(self, filters: list) -> StackResult:
        """Terapkan stack secara sinkron. FilterError -> log aktif & stack lama tidak berubah."""
        if not self.has_log:
            raise RuntimeError("Belum ada log.")
        filters = list(filters)
        result = apply_stack(self.normalized.df, filters)
        self._install(filters, result)
        return result

    def commit_filters(self, filters: list, result: StackResult, base_revision: int) -> bool:
        """Pasang hasil apply_stack yang dihitung di background atas revision `base_revision`.

        Ditolak (False, state tidak berubah) bila revision sudah berganti sejak hitungan dimulai.
        """
        if not self.has_log or base_revision != self.revision:
            return False
        self._install(list(filters), result)
        return True

    def _install(self, filters: list, result: StackResult) -> None:
        self.filters = filters
        self.active = result.df
        self.last_apply = result
        self.revision += 1

    def _recompute(self) -> None:
        self._install(list(self.filters), apply_stack(self.normalized.df, self.filters))

    def filter_description(self) -> list:
        """Deskripsi singkat per filter + label level, urutan penerapan."""
        return [f.label() for f in self.filters]

    def filter_status(self) -> FilterStatus | None:
        if not self.has_log:
            return None
        full, act = self.normalized.df, self.active
        return FilterStatus(active_cases=int(act[CASE_COL].nunique()), total_cases=int(full[CASE_COL].nunique()),
                            active_events=int(len(act)), total_events=int(len(full)))

    # ---------------------------------------------------------------- ringkasan
    def summary(self) -> LogSummary | None:
        """Ringkasan log hasil impor (log ternormalisasi, sebelum filter)."""
        if not self.has_log:
            return None
        df = self.normalized.df
        return LogSummary(
            path=self.raw.path, filename=self.raw.filename,
            n_cases=int(df[CASE_COL].nunique()), n_events=int(len(df)), n_activities=int(df[ACT_COL].nunique()),
            attributes=user_columns(df), start=df[TIME_COL].min(), end=df[TIME_COL].max(),
            resource_source=self.mapping.resource, parse_seconds=self.raw.parse_seconds,
            warnings=list(self.normalized.warnings),
        )

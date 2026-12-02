"""Ekspor CSV log aktif: daftar case, daftar varian, dan log aktif (tanpa Qt).

Format mesin (CLAUDE.md §6), BUKAN format tampilan:
- pemisah kolom koma, titik desimal, tanpa pemisah ribuan;
- encoding UTF-8 dengan BOM (utf-8-sig) supaya Excel membaca huruf non-ASCII dengan benar;
- timestamp ISO 8601 UTC dengan mikrodetik (2016-01-01T09:51:15.304000+00:00);
- akhir baris "\\n";
- log aktif: hanya kolom user_columns() (tanpa kolom bantu _orig_pos/_event_idx).
Daftar varian menulis urutan aktivitas sebagai satu string dipisah " → ".

Dipakai GUI (File → Ekspor, tombol di Cases) dan scripts/inspect_log.py --export.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field

import pandas as pd

from .formatting import fmt_int
from .mapping import user_columns
from .stats import CASE_COLS, VARIANT_COLS, VARIANT_SEP, LogStats

ENCODING = "utf-8-sig"
LINE_END = "\n"
ISO_FORMAT = "%Y-%m-%dT%H:%M:%S.%f+00:00"
CHUNK_ROWS = 100_000

EXPORT_KINDS = {
    "cases": ("daftar_case", "Daftar case"),
    "variants": ("daftar_varian", "Daftar varian"),
    "log": ("log_aktif", "Log aktif"),
}


EMPTY_LOG_MESSAGE = ("Log aktif berisi 0 case (tidak ada case yang lolos filter), jadi tidak ada yang "
                     "diekspor. File tidak ditulis. Ubah filter lalu coba lagi.")


class EmptyLogError(ValueError):
    """Log aktif 0 case: ekspor ditolak, tidak ada file yang ditulis (CLAUDE.md §6)."""


@dataclass
class ExportResult:
    kind: str
    path: str
    n_rows: int
    seconds: float
    warnings: list = field(default_factory=list)


def default_filename(log_filename: str, kind: str) -> str:
    """'sepsis_cases.xes.gz' + 'cases' -> 'sepsis_cases_daftar_case.csv'."""
    stem = os.path.basename(log_filename or "log")
    for ext in (".gz", ".xes"):
        if stem.lower().endswith(ext):
            stem = stem[: -len(ext)]
    return f"{stem}_{EXPORT_KINDS[kind][0]}.csv"


def _iso(s: pd.Series) -> pd.Series:
    s = s if s.dt.tz is not None else s.dt.tz_localize("UTC")
    return s.dt.tz_convert("UTC").dt.strftime(ISO_FORMAT)


def to_machine_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Salinan dangkal dengan kolom datetime diganti teks ISO 8601 UTC."""
    out = df.copy(deep=False)
    for c in out.columns:
        if pd.api.types.is_datetime64_any_dtype(out[c]):
            out[c] = _iso(out[c])
    return out


def _write(df: pd.DataFrame, path: str, header: bool = True, append: bool = False) -> None:
    to_machine_frame(df).to_csv(path, index=False, header=header, mode="a" if append else "w",
                                encoding="utf-8" if append else ENCODING, lineterminator=LINE_END)


def export_cases(stats: LogStats, path: str) -> ExportResult:
    t0 = time.perf_counter()
    df = stats.cases[CASE_COLS]
    _write(df, path)
    return ExportResult("cases", path, len(df), time.perf_counter() - t0)


def export_variants(stats: LogStats, path: str) -> ExportResult:
    t0 = time.perf_counter()
    df = stats.variants[VARIANT_COLS].copy()
    df["activities"] = df["activities"].map(lambda t: VARIANT_SEP.join(map(str, t)))
    warnings = []
    clash = sorted({a for t in stats.variants["activities"] for a in t if VARIANT_SEP.strip() in str(a)})
    if clash:
        warnings.append(f"{len(clash)} nama aktivitas memuat karakter pemisah '{VARIANT_SEP.strip()}' "
                        f"(mis. {clash[0]!r}); kolom activities tidak bisa dipecah otomatis dengan aman.")
    _write(df, path)
    return ExportResult("variants", path, len(df), time.perf_counter() - t0, warnings)


def export_active_log(df: pd.DataFrame, path: str, progress=None, chunk_rows: int = CHUNK_ROWS) -> ExportResult:
    """Tulis log aktif per chunk (BOM hanya di awal file). `progress(str)` dipanggil per chunk."""
    t0 = time.perf_counter()
    cols = user_columns(df)
    n = len(df)
    if n == 0:
        _write(df[cols], path)
    for start in range(0, n, chunk_rows):
        part = df.iloc[start:start + chunk_rows][cols]
        _write(part, path, header=start == 0, append=start > 0)
        if progress is not None:
            progress(f"Ekspor log aktif: {fmt_int(min(start + chunk_rows, n))} / {fmt_int(n)} baris")
    return ExportResult("log", path, n, time.perf_counter() - t0)


def export_kind(kind: str, path: str, df: pd.DataFrame, stats: LogStats | None, progress=None) -> ExportResult:
    """Satu pintu untuk GUI dan scripts/inspect_log.py. Log aktif 0 case -> EmptyLogError (tanpa file)."""
    if not len(df):
        raise EmptyLogError(EMPTY_LOG_MESSAGE)
    if kind == "log":
        return export_active_log(df, path, progress)
    if stats is None:
        raise ValueError("Statistik log aktif belum tersedia.")
    return export_cases(stats, path) if kind == "cases" else export_variants(stats, path)

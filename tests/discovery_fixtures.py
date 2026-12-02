"""Fixture kecil untuk test discovery (log sintetis data/ tidak diubah).

Semua log dibuat lewat normalize() supaya bentuknya sama dengan log aktif aplikasi
(kolom standar + kolom bantu, stable sort per timestamp).
"""

from __future__ import annotations

import pandas as pd

from analyzer.loader import ACT_COL, CASE_COL, TIME_COL
from analyzer.mapping import auto_mapping, normalize

T0 = pd.Timestamp("2020-01-01 08:00:00", tz="UTC")
H = pd.Timedelta(hours=1)


def log_from_rows(rows, extra: dict | None = None) -> pd.DataFrame:
    """rows: (case, activity, timestamp). Urutan baris = urutan file."""
    raw = pd.DataFrame(rows, columns=[CASE_COL, ACT_COL, TIME_COL])
    for col, values in (extra or {}).items():
        raw[col] = values
    return normalize(raw, auto_mapping(raw.columns)).df


def log_from_traces(traces: dict) -> pd.DataFrame:
    """{case: 'abc'} atau {case: ['a', 'b']}: satu event per jam."""
    rows = [(c, act, T0 + i * H) for c, acts in traces.items() for i, act in enumerate(acts)]
    return log_from_rows(rows)


def parallel_bc_log() -> pd.DataFrame:
    """a,b,c / a,c,b: b dan c paralel setelah a."""
    return log_from_traces({"c1": "abc", "c2": "acb"})


def tied_order_log() -> pd.DataFrame:
    """Timestamp kembar dengan urutan baris berbeda dari urutan alfabet.

    c1: z, m, a (ketiganya timestamp sama); c2: b, a (sama) lalu c (1 jam kemudian).
    Urutan log aktif (stable sort): c1 = z→m→a, c2 = b→a→c.
    """
    rows = [("c1", "z", T0), ("c2", "b", T0), ("c1", "m", T0), ("c2", "a", T0),
            ("c1", "a", T0), ("c2", "c", T0 + H)]
    return log_from_rows(rows)

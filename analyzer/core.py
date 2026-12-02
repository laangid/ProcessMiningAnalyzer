"""Fungsi primitif bersama untuk statistik log aktif.

Durasi case = timestamp event terakhir - event pertama case itu di DataFrame yang
diberikan (log aktif), dalam hari (definisi Tahap 1). Filter level case
mempertahankan trace utuh, jadi durasinya = durasi trace utuh; filter level event
(Attribute keep selected) memangkas trace, sehingga durasi ikut berubah (seperti Disco).

Primitif filter Tahap 1 (contains, endpoint, eventually follows, same resource) sudah
diganti filter generik di analyzer.filters (versi lama ada di tag tahap1-final).
"""

from __future__ import annotations

import pandas as pd

from .loader import CASE_COL, TIME_COL

SECONDS_PER_DAY = 86400.0


# ---------------------------------------------------------------- durasi
def case_durations(df: pd.DataFrame) -> pd.DataFrame:
    """Per case: start, end, n_events, duration_days (event terakhir - pertama, dalam hari)."""
    g = df.groupby(CASE_COL, sort=True)[TIME_COL]
    out = pd.DataFrame({"start": g.min(), "end": g.max(), "n_events": g.size()})
    out["duration_days"] = (out["end"] - out["start"]).dt.total_seconds() / SECONDS_PER_DAY
    out.index.name = CASE_COL
    return out

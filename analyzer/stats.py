"""Statistik log aktif ala Disco (Global · Activity · Resource · Attribute), varian, dan daftar case.

Logika murni tanpa Qt. Dipakai Statistics view, Cases view, ekspor CSV, dan
scripts/inspect_log.py, sehingga semua tempat memakai angka yang sama.

DEFINISI
- Semua angka dihitung dari event di log aktif (seperti Disco). Durasi case =
  timestamp event terakhir - pertama case itu di log aktif, dalam hari
  (core.case_durations).
- Urutan event di dalam case = urutan baris log aktif (stable sort per timestamp
  dari normalize()).
- Frekuensi nilai (Activity/Resource/Attribute): frekuensi event, % event dari
  seluruh event, jumlah case unik yang memuat nilai itu, % case dari seluruh
  case. Satu case bisa memuat beberapa nilai, jadi total % case bisa > 100%.
  Nilai kosong (NaN/None/""/spasi) digabung jadi satu baris "(kosong)".
- Varian = urutan aktivitas per case. Nomor varian: jumlah case menurun, lalu
  urutan aktivitas leksikografis naik (per elemen). Tidak bergantung pada urutan
  file atau case ID, jadi deterministik.
"""

from __future__ import annotations

import heapq
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from . import core
from .loader import ACT_COL, CASE_COL, RES_COL, TIME_COL
from .mapping import HELPER_COLS, STANDARD_COLS, user_columns

EMPTY_LABEL = "(kosong)"
MAX_ATTRIBUTE_VALUES = 10_000
VARIANT_SEP = " → "
CASE_PREFIX = "case:"

FREQ_COLS = ["value", "is_empty", "n_events", "pct_events", "n_cases", "pct_cases"]
VARIANT_COLS = ["variant", "n_cases", "pct_cases", "n_events", "activities"]
CASE_COLS = ["case_id", "variant", "n_events", "start", "end", "duration_days"]

RESOURCE_UNMAPPED = ("Resource tidak dipetakan untuk log ini. Petakan kolom resource di tab Import "
                     "(mis. org:group), lalu klik 'Gunakan mapping'.")


@dataclass(frozen=True)
class Unavailable:
    """Statistik tidak bisa dihitung; `reason` ditampilkan apa adanya ke pengguna."""
    reason: str


# ================================================================ frekuensi nilai
@dataclass
class ValueStats:
    column: str
    table: pd.DataFrame        # FREQ_COLS, sudah terurut; mungkin dipotong (lihat truncated)
    n_unique: int              # jumlah nilai unik tidak kosong (sebelum dipotong)
    n_empty_events: int
    case_level: bool           # atribut level case (prefix "case:")
    truncated: bool = False

    @property
    def n_shown_values(self) -> int:
        return int((~self.table["is_empty"]).sum())


def _factorize(s: pd.Series):
    """(kode per baris, nilai unik). NaN/None -> kode -1. Nilai tak hashable dibandingkan sebagai teks."""
    try:
        return pd.factorize(s, use_na_sentinel=True)
    except TypeError:
        return pd.factorize(s.map(lambda v: v if not isinstance(v, (list, dict, set)) else str(v)),
                            use_na_sentinel=True)


UNICODE_SORT_MIN = 1_000                 # di bawah ini argsort object sudah instan
UNICODE_SORT_MAX_BYTES = 256 * 2 ** 20   # batas memori salinan <U (lebar = string terpanjang)


def _unicode_order(values: np.ndarray) -> np.ndarray | None:
    """argsort teks murni lewat array unicode NumPy (<U), atau None bila tidak berlaku.

    Urutannya identik dengan perbandingan str Python (codepoint), tetapi sort <U berjalan
    TANPA memegang GIL, sedangkan argsort array object memegang GIL sepanjang sort
    (BPIC17 EventID, 1,2 juta nilai acak: jeda thread GUI ±2,5 detik). Tidak dipakai bila
    ada nilai bukan str, string berakhiran NUL (dibuang NumPy), atau salinan terlalu besar.
    """
    if len(values) < UNICODE_SORT_MIN or not all(type(v) is str for v in values):
        return None
    width = max(map(len, values))
    if width == 0 or width * 4 * len(values) > UNICODE_SORT_MAX_BYTES or any(v.endswith("\x00") for v in values):
        return None
    return np.argsort(values.astype(f"<U{width}"), kind="stable")


def _natural_order(values: np.ndarray) -> np.ndarray:
    """Indeks yang mengurutkan `values` secara alami (angka numerik, teks alfabetis); campuran -> teks."""
    if values.dtype == object:
        order = _unicode_order(values)
        if order is not None:
            return order
    try:
        return np.argsort(values, kind="stable")
    except TypeError:
        return np.argsort(values.astype(str), kind="stable")


def _smallest(values: np.ndarray, k: int) -> np.ndarray:
    """Posisi k nilai terkecil (urutan alami), sudah terurut."""
    if k >= len(values):
        return _natural_order(values)
    try:
        pos = heapq.nsmallest(k, range(len(values)), key=values.__getitem__)
    except TypeError:
        txt = values.astype(str)
        pos = heapq.nsmallest(k, range(len(values)), key=txt.__getitem__)
    return np.asarray(pos, dtype=np.int64)


def _top_ids(ev: np.ndarray, ids: np.ndarray, uniques, limit: int | None) -> np.ndarray:
    """Urutkan `ids` per frekuensi menurun lalu nilai naik; ambil maksimal `limit`.

    Urutan alami nilai hanya dihitung untuk kandidat yang mungkin masuk hasil
    (penting untuk atribut ber-ID unik dengan jutaan nilai).
    """
    if len(ids) == 0:
        return ids
    if limit is not None and len(ids) > limit:
        cutoff = np.sort(ev[ids])[::-1][limit - 1]
        above = ids[ev[ids] > cutoff]
        ties = ids[ev[ids] == cutoff]
        tie_vals = uniques[ties]
        k = limit - len(above)
        if tie_vals.dtype == object or pd.api.types.is_string_dtype(tie_vals.dtype):
            ties = ties[_smallest(np.asarray(tie_vals, dtype=object), k)]
        else:   # angka / datetime: urutan native, cepat
            ties = ties[np.asarray(pd.Index(tie_vals).argsort())[:k]]
        ids = np.concatenate([above, ties])
    vals = np.asarray(uniques[ids], dtype=object)
    by_value = ids[_natural_order(vals)]
    return by_value[np.argsort(-ev[by_value], kind="stable")]


def value_frequency(df: pd.DataFrame, column: str, limit: int | None = None) -> ValueStats:
    """Frekuensi per nilai `column`. Urut frekuensi event menurun, lalu nilai naik (urutan alami).

    `limit`: maksimal nilai tidak kosong yang disimpan (baris "(kosong)" selalu disimpan).
    Dihitung lewat kode integer (factorize) supaya cepat pada log besar: pemeriksaan
    nilai kosong hanya dilakukan pada nilai unik.
    """
    n_events = len(df)
    case_codes, case_uniques = pd.factorize(df[CASE_COL])
    n_cases_total = len(case_uniques)
    codes, uniques = _factorize(df[column])
    n_u = len(uniques)

    uniq_empty = np.zeros(n_u, dtype=bool)
    if n_u and (uniques.dtype == object or pd.api.types.is_string_dtype(uniques.dtype)):
        # hanya teks yang bisa "kosong" selain NaN (string kosong / spasi saja)
        uniq_empty = np.array([isinstance(v, str) and not v.strip() for v in uniques.tolist()], dtype=bool)
    valid = codes >= 0
    empty_rows = ~valid
    empty_rows[valid] = uniq_empty[codes[valid]]

    keep = ~uniq_empty                       # nilai unik yang tidak kosong
    ev = np.bincount(codes[valid], minlength=n_u)
    pairs = np.unique(codes[valid].astype(np.int64) * max(n_cases_total, 1) + case_codes[valid])
    cs = np.bincount(pairs // max(n_cases_total, 1), minlength=n_u)

    ids = np.flatnonzero(keep & (ev > 0))
    n_unique = len(ids)
    truncated = limit is not None and n_unique > limit
    ids = _top_ids(ev, ids, uniques, limit)

    vals = np.asarray(uniques[ids], dtype=object) if len(ids) else np.array([], dtype=object)
    g = pd.DataFrame({"value": pd.Series(vals, dtype=object), "is_empty": False,
                      "n_events": ev[ids].astype("int64"), "n_cases": cs[ids].astype("int64")})
    n_empty = int(empty_rows.sum())
    if n_empty:
        e = pd.DataFrame({"value": pd.Series([None], dtype=object), "is_empty": [True],
                          "n_events": [n_empty], "n_cases": [len(np.unique(case_codes[empty_rows]))]})
        g = pd.concat([g, e], ignore_index=True)
        g = g.sort_values("n_events", ascending=False, kind="mergesort")   # stabil: (kosong) setelah seri
    g["n_events"] = g["n_events"].astype("int64")
    g["n_cases"] = g["n_cases"].astype("int64")
    g["pct_events"] = 100.0 * g["n_events"] / n_events if n_events else np.nan
    g["pct_cases"] = 100.0 * g["n_cases"] / n_cases_total if n_cases_total else np.nan
    g = g[FREQ_COLS].reset_index(drop=True)
    return ValueStats(column=column, table=g, n_unique=n_unique, n_empty_events=n_empty,
                      case_level=column.startswith(CASE_PREFIX), truncated=truncated)


def attribute_stats(df: pd.DataFrame, column: str, limit: int = MAX_ATTRIBUTE_VALUES) -> ValueStats:
    if column not in user_columns(df):
        raise KeyError(f"Atribut '{column}' tidak ada di log aktif.")
    return value_frequency(df, column, limit=limit)


# ================================================================ global
@dataclass
class GlobalStats:
    n_cases: int
    n_events: int
    n_activities: int
    n_attributes: int
    n_variants: int
    start: pd.Timestamp
    end: pd.Timestamp
    dur_mean: float
    dur_median: float
    dur_min: float
    dur_max: float
    ev_mean: float
    ev_min: float
    ev_max: float


# ================================================================ hasil gabungan
@dataclass
class LogStats:
    revision: int
    df: pd.DataFrame                 # log aktif yang dihitung (referensi, bukan salinan)
    glob: GlobalStats
    activities: ValueStats
    resources: ValueStats | Unavailable
    variants: pd.DataFrame           # VARIANT_COLS; activities = tuple nama aktivitas
    cases: pd.DataFrame              # CASE_COLS + _row_start/_row_stop (posisi di row_order/df)
    row_order: np.ndarray | None = None   # None: baris tiap case kontigu di df
    seconds: float = 0.0
    _case_pos: dict = field(default_factory=dict, repr=False)

    def case_position(self, case_id) -> int | None:
        if not self._case_pos:
            self._case_pos.update({c: i for i, c in enumerate(self.cases["case_id"].tolist())})
        return self._case_pos.get(case_id)

    def trace(self, case_id) -> pd.DataFrame:
        """Event satu case (urutan trace) dari log aktif yang dipakai saat menghitung."""
        pos = self.case_position(case_id)
        if pos is None:
            return self.df.iloc[0:0]
        a = int(self.cases["_row_start"].iat[pos])
        b = int(self.cases["_row_stop"].iat[pos])
        return self.df.iloc[a:b] if self.row_order is None else self.df.iloc[self.row_order[a:b]]

    def cases_of_variant(self, variant: int | None) -> pd.DataFrame:
        if variant is None:
            return self.cases
        return self.cases[self.cases["variant"] == variant]


def case_segments(case_values: np.ndarray):
    """Batas baris per case. Kalau tidak kontigu, baris diurutkan stabil per case lebih dulu."""
    n = len(case_values)
    if n == 0:
        return np.array([], dtype=np.int64), np.array([], dtype=np.int64), None
    change = np.flatnonzero(case_values[1:] != case_values[:-1]) + 1
    starts = np.r_[0, change]
    n_unique = len(pd.unique(case_values))
    order = None
    if len(starts) != n_unique:
        codes, _ = pd.factorize(case_values)
        order = np.argsort(codes, kind="stable")
        cv = case_values[order]
        change = np.flatnonzero(cv[1:] != cv[:-1]) + 1
        starts = np.r_[0, change]
    stops = np.r_[starts[1:], n]
    return starts.astype(np.int64), stops.astype(np.int64), order


def variant_keys(df: pd.DataFrame, starts, stops, order):
    """Definisi varian (satu-satunya; dipakai Cases/Statistics dan filter Variation):
    urutan aktivitas per segmen case, urutan event = urutan baris log.
    Hasil: (kode varian per segmen, kunci unik per kode, nama aktivitas per kode aktivitas)."""
    act_codes, act_names = pd.factorize(df[ACT_COL].to_numpy())
    act_codes = act_codes.astype(np.int32)
    if order is not None:
        act_codes = act_codes[order]
    keys = [act_codes[a:b].tobytes() for a, b in zip(starts, stops)]
    key_codes, uniq_keys = pd.factorize(pd.Series(keys, dtype=object))
    return key_codes, uniq_keys, act_names


def compute_variants(df: pd.DataFrame, starts, stops, order):
    """Varian per segmen case. Hasil: (tabel varian, nomor varian per segmen)."""
    key_codes, uniq_keys, act_names = variant_keys(df, starts, stops, order)
    n_cases = len(key_codes)
    counts = np.bincount(key_codes, minlength=len(uniq_keys)) if n_cases else np.array([], dtype=np.int64)
    names = list(act_names)
    seqs = [tuple(names[c] for c in np.frombuffer(k, dtype=np.int32)) for k in uniq_keys]
    rank = sorted(range(len(seqs)), key=lambda i: (-int(counts[i]), seqs[i]))
    number = np.empty(len(seqs), dtype=np.int64)
    number[rank] = np.arange(1, len(seqs) + 1)
    variants = pd.DataFrame({
        "variant": np.arange(1, len(seqs) + 1, dtype=np.int64),
        "n_cases": np.array([int(counts[i]) for i in rank], dtype=np.int64),
        "n_events": np.array([len(seqs[i]) for i in rank], dtype=np.int64),
        "activities": [seqs[i] for i in rank],
    })
    variants["pct_cases"] = 100.0 * variants["n_cases"] / n_cases if n_cases else np.nan
    return variants[VARIANT_COLS], number[key_codes] if n_cases else np.array([], dtype=np.int64)


def compute_log_stats(df: pd.DataFrame, resource_mapped: bool, revision: int = 0) -> LogStats:
    """Hitung semua statistik inti log aktif sekaligus (Global, Activity, Resource, varian, case)."""
    import time
    t0 = time.perf_counter()

    case_values = df[CASE_COL].to_numpy()
    starts, stops, order = case_segments(case_values)
    seg_case = (case_values if order is None else case_values[order])[starts] if len(starts) else case_values[:0]
    variants, seg_variant = compute_variants(df, starts, stops, order)

    dur = core.case_durations(df)   # index = case ID (terurut), kolom start/end/n_events/duration_days
    seg = pd.DataFrame({"variant": seg_variant, "_row_start": starts, "_row_stop": stops},
                       index=pd.Index(seg_case, name=CASE_COL))
    cases = dur.join(seg, how="left").reset_index().rename(columns={CASE_COL: "case_id"})
    cases = cases[CASE_COLS + ["_row_start", "_row_stop"]]
    cases["n_events"] = cases["n_events"].astype("int64")

    activities = value_frequency(df, ACT_COL)
    if resource_mapped and RES_COL in df.columns:
        resources: ValueStats | Unavailable = value_frequency(df, RES_COL)
    else:
        resources = Unavailable(RESOURCE_UNMAPPED)

    d, ev = dur["duration_days"], dur["n_events"]
    glob = GlobalStats(
        n_cases=len(dur), n_events=len(df), n_activities=int(df[ACT_COL].nunique()),
        n_attributes=len(user_columns(df)), n_variants=len(variants),
        start=df[TIME_COL].min() if len(df) else pd.NaT, end=df[TIME_COL].max() if len(df) else pd.NaT,
        dur_mean=float(d.mean()), dur_median=float(d.median()), dur_min=float(d.min()), dur_max=float(d.max()),
        ev_mean=float(ev.mean()), ev_min=float(ev.min()), ev_max=float(ev.max()),
    )
    return LogStats(revision=revision, df=df, glob=glob, activities=activities, resources=resources,
                    variants=variants, cases=cases, row_order=order, seconds=time.perf_counter() - t0)


# ================================================================ detail case
def case_attribute_columns(df: pd.DataFrame) -> list:
    """Atribut level case (prefix 'case:'), tanpa case ID."""
    return [c for c in user_columns(df) if c.startswith(CASE_PREFIX) and c != CASE_COL]


def event_columns(df: pd.DataFrame) -> list:
    """Kolom tabel event: activity, timestamp, resource (bila ada), lalu atribut event lain."""
    first = [c for c in (ACT_COL, TIME_COL, RES_COL) if c in df.columns]
    skip = set(first) | {CASE_COL} | set(HELPER_COLS) | set(STANDARD_COLS.values())
    rest = [c for c in user_columns(df) if c not in skip and not c.startswith(CASE_PREFIX)]
    return first + rest


def case_attributes(trace: pd.DataFrame) -> pd.DataFrame:
    """Tabel (attribute, value) atribut case dari event pertama trace."""
    cols = case_attribute_columns(trace)
    if trace.empty or not cols:
        return pd.DataFrame({"attribute": pd.Series(dtype=object), "value": pd.Series(dtype=object)})
    row = trace.iloc[0]
    return pd.DataFrame({"attribute": cols, "value": [row[c] for c in cols]})


def variant_text(activities) -> str:
    return VARIANT_SEP.join(str(a) for a in activities)


# ================================================================ cache per revision
class RevisionCache:
    """Menyimpan hasil statistik untuk SATU revision log aktif.

    Hasil yang revision-nya berbeda dari revision log aktif saat ini ditolak
    (CLAUDE.md §2.7: hasil basi dibuang, tidak ditampilkan).
    """

    def __init__(self):
        self.revision: int | None = None
        self.stats: LogStats | None = None
        self.attributes: dict = {}

    def _move_to(self, revision: int) -> None:
        if revision != self.revision:
            self.revision, self.stats, self.attributes = revision, None, {}

    def offer(self, stats: LogStats, current_revision: int) -> bool:
        if stats.revision != current_revision:
            return False
        self._move_to(current_revision)
        self.stats = stats
        return True

    def offer_attribute(self, revision: int, column: str, result, current_revision: int) -> bool:
        if revision != current_revision:
            return False
        self._move_to(current_revision)
        self.attributes[column] = result
        return True

    def get(self, current_revision: int) -> LogStats | None:
        return self.stats if self.revision == current_revision else None

    def get_attribute(self, column: str, current_revision: int):
        return self.attributes.get(column) if self.revision == current_revision else None


# ================================================================ profil log (editor filter)
@dataclass(frozen=True)
class LogProfile:
    """Info log untuk editor filter (dihitung atas log TERNORMALISASI, seperti Disco).

    Definisi sama dengan filter: durasi case = event terakhir - pertama (detik, seperti
    PerformanceFilter), jumlah event per case, varian = definisi Cases (variant_keys).
    """
    n_cases: int
    n_events: int
    start: pd.Timestamp | None
    end: pd.Timestamp | None
    dur_min: float | None          # detik
    dur_max: float | None
    ev_min: int | None
    ev_max: int | None
    n_variants: int
    max_cases_per_variant: int | None


def log_profile(df: pd.DataFrame) -> LogProfile:
    """Rentang waktu, min/maks durasi case, min/maks event per case, jumlah varian, dan
    case terbanyak per varian. Memakai helper yang sama dengan filter Timeframe/Performance
    (filters.case_time_bounds) dan Variation (case_segments + variant_keys)."""
    from .filters import case_time_bounds
    if df is None or not len(df):
        return LogProfile(0, 0, None, None, None, None, None, None, 0, None)
    codes, s, e = case_time_bounds(df)
    dur = (e - s) / 1e9
    ev = np.bincount(codes)
    starts, stops, order = case_segments(df[CASE_COL].to_numpy())
    key_codes, uniq, _names = variant_keys(df, starts, stops, order)
    counts = np.bincount(key_codes)
    return LogProfile(
        n_cases=len(s), n_events=len(df),
        start=pd.Timestamp(int(s.min()), tz="UTC"), end=pd.Timestamp(int(e.max()), tz="UTC"),
        dur_min=float(dur.min()), dur_max=float(dur.max()),
        ev_min=int(ev.min()), ev_max=int(ev.max()),
        n_variants=len(uniq), max_cases_per_variant=int(counts.max()))


# ================================================================ teks tampilan
def global_rows(g: GlobalStats) -> list:
    """Baris (label, teks) halaman Global; dipakai Statistics view dan scripts/inspect_log.py."""
    from .formatting import fmt_dec, fmt_days, fmt_int, fmt_ts_utc
    return [
        ("Case", fmt_int(g.n_cases)),
        ("Event", fmt_int(g.n_events)),
        ("Aktivitas", fmt_int(g.n_activities)),
        ("Atribut", fmt_int(g.n_attributes)),
        ("Varian", fmt_int(g.n_variants)),
        ("Mulai", fmt_ts_utc(g.start)),
        ("Selesai", fmt_ts_utc(g.end)),
        ("Durasi case: rata-rata", fmt_days(g.dur_mean)),
        ("Durasi case: median", fmt_days(g.dur_median)),
        ("Durasi case: minimum", fmt_days(g.dur_min)),
        ("Durasi case: maksimum", fmt_days(g.dur_max)),
        ("Event per case: rata-rata", fmt_dec(g.ev_mean)),
        ("Event per case: minimum", fmt_int(g.ev_min)),
        ("Event per case: maksimum", fmt_int(g.ev_max)),
    ]

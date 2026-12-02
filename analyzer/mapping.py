"""F08 - Mapping kolom dan normalisasi event log (logika tanpa GUI).

Alur: DataFrame mentah hasil parse  --(ColumnMapping)-->  NormalizedLog.

ATURAN NORMALISASI
- Peran wajib: Case ID, Activity, Timestamp. Resource opsional.
- Satu kolom tidak boleh dipakai untuk dua peran (termasuk Resource).
- Log ternormalisasi memakai nama kolom standar PM4Py/XES:
  case:concept:name, concept:name, time:timestamp, org:resource.
  Kolom sumber yang dipetakan DISALIN ke nama standar; kolom sumber tetap ada
  sebagai atribut (mis. org:group dipetakan sebagai resource -> org:resource
  dibuat, org:group tetap tersedia).
- Kalau nama standar (atau nama kolom bantu) sudah dipakai kolom lain yang TIDAK
  dipetakan ke peran itu, kolom asli diganti nama menjadi "<nama> (asli)" supaya
  tidak ada data hilang dan tidak ambigu. Contoh: resource tidak dipetakan
  padahal org:resource ada -> kolom itu menjadi "org:resource (asli)".
- Baris dengan Case ID / Activity / Timestamp KOSONG (NaN, None, string kosong
  atau spasi saja) dibuang SEBELUM konversi ke str, dan jumlahnya dilaporkan.
- Timestamp yang tidak kosong tetapi gagal dibaca sebagai datetime -> mapping
  DITOLAK (biasanya salah pilih kolom). Kolom numerik/boolean tidak pernah
  dianggap timestamp (mencegah angka dibaca diam-diam sebagai epoch).
- Semua timestamp dikonversi ke UTC (timestamp tanpa zona waktu dianggap UTC).
- Resource kosong ("" / spasi / NaN) dinormalisasi menjadi NA.
- Urutan event: per case, timestamp ascending; tie -> urutan asli di file
  (stable sort memakai _orig_pos). _event_idx = posisi event di dalam trace.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .formatting import fmt_int
from .loader import ACT_COL, CASE_COL, RES_COL, TIME_COL

ORIG_POS_COL = "_orig_pos"
EVENT_IDX_COL = "_event_idx"
HELPER_COLS = (ORIG_POS_COL, EVENT_IDX_COL)

REQUIRED_ROLES = ("case", "activity", "timestamp")
ALL_ROLES = REQUIRED_ROLES + ("resource",)
ROLE_LABELS = {"case": "Case ID", "activity": "Activity", "timestamp": "Timestamp", "resource": "Resource"}
STANDARD_COLS = {"case": CASE_COL, "activity": ACT_COL, "timestamp": TIME_COL, "resource": RES_COL}
RENAME_SUFFIX = " (asli)"


class MappingError(Exception):
    """Mapping tidak bisa diterapkan. Pesan ditujukan langsung ke pengguna."""


def user_columns(df: pd.DataFrame) -> list:
    """Kolom yang boleh dipilih/ditampilkan sebagai atribut (tanpa kolom bantu)."""
    return [c for c in df.columns if c not in HELPER_COLS]


@dataclass(frozen=True)
class ColumnMapping:
    case: str | None = None
    activity: str | None = None
    timestamp: str | None = None
    resource: str | None = None

    def get(self, role: str) -> str | None:
        return getattr(self, role)

    def describe(self) -> str:
        parts = [f"{ROLE_LABELS[r]} = {self.get(r)!r}" for r in ALL_ROLES if self.get(r) is not None]
        if self.resource is None:
            parts.append("Resource = (tidak ada)")
        return ", ".join(parts)


def auto_mapping(columns) -> ColumnMapping:
    """Isi otomatis HANYA dari nama atribut standar XES. Tidak menebak atribut lain."""
    cols = set(columns)
    return ColumnMapping(**{r: (STANDARD_COLS[r] if STANDARD_COLS[r] in cols else None) for r in ALL_ROLES})


def role_header_labels(columns, mapping: ColumnMapping) -> dict:
    """Label header preview Import: nama kolom ASLI + penanda peran bila dipetakan, mis.
    'concept:name (Activity)'; satu kolom untuk dua peran -> 'x (Activity, Resource)'.
    Kolom yang tidak dipetakan memakai nama aslinya saja (Resource '(tidak ada)' -> tanpa label)."""
    roles: dict = {}
    for r in ALL_ROLES:
        col = mapping.get(r)
        if col is not None:
            roles.setdefault(col, []).append(ROLE_LABELS[r])
    return {c: (f"{c} ({', '.join(roles[c])})" if c in roles else str(c)) for c in columns}


def missing_roles(mapping: ColumnMapping) -> list:
    """Label peran wajib yang belum diisi."""
    return [ROLE_LABELS[r] for r in REQUIRED_ROLES if not mapping.get(r)]


def duplicate_roles(mapping: ColumnMapping) -> list:
    """Pesan untuk setiap kolom yang dipakai lebih dari satu peran (termasuk Resource)."""
    used: dict = {}
    for r in ALL_ROLES:
        col = mapping.get(r)
        if col:
            used.setdefault(col, []).append(ROLE_LABELS[r])
    return [f"Kolom '{c}' dipakai untuk lebih dari satu peran: {', '.join(roles)}."
            for c, roles in used.items() if len(roles) > 1]


def mapping_problems(mapping: ColumnMapping, columns) -> list:
    """Semua masalah yang bisa dicek tanpa membaca isi data (dipakai juga oleh tombol GUI)."""
    problems = []
    miss = missing_roles(mapping)
    if miss:
        problems.append("Kolom wajib belum dipilih: " + ", ".join(miss) + ".")
    problems += duplicate_roles(mapping)
    cols = set(columns)
    for r in ALL_ROLES:
        c = mapping.get(r)
        if c and (c not in cols or c in HELPER_COLS):
            problems.append(f"Kolom '{c}' ({ROLE_LABELS[r]}) tidak ada di log.")
    return problems


@dataclass
class NormalizedLog:
    df: pd.DataFrame
    mapping: ColumnMapping
    n_input_rows: int = 0
    dropped_by_role: dict = field(default_factory=dict)  # label peran -> jumlah baris dengan nilai kosong
    n_dropped: int = 0                                   # total baris dibuang (satu baris dihitung sekali)
    renamed: dict = field(default_factory=dict)          # nama kolom asli -> nama baru
    warnings: list = field(default_factory=list)

    @property
    def attributes(self) -> list:
        return user_columns(self.df)


# ---------------------------------------------------------------- helper
def empty_mask(s: pd.Series) -> pd.Series:
    """NaN/None/NaT, atau string kosong/spasi saja."""
    mask = s.isna()
    if pd.api.types.is_string_dtype(s) or s.dtype == object:
        txt = s.astype("string").str.strip()
        mask = mask | txt.eq("").fillna(False)
    return mask.astype(bool)


def _parse_timestamp(s: pd.Series, col: str, empty: pd.Series) -> pd.Series:
    if pd.api.types.is_datetime64_any_dtype(s):
        return pd.to_datetime(s, utc=True)
    if pd.api.types.is_bool_dtype(s) or pd.api.types.is_numeric_dtype(s):
        raise MappingError(f"Kolom '{col}' bertipe {s.dtype} (angka/boolean) sehingga tidak bisa dipakai "
                           "sebagai Timestamp. Pilih kolom berisi tanggal/waktu.")
    values = s[~empty]
    try:
        parsed_values = pd.to_datetime(values, utc=True, errors="coerce", format="mixed")
    except (TypeError, ValueError):
        parsed_values = pd.to_datetime(values.astype(str), utc=True, errors="coerce", format="mixed")
    failed = parsed_values.isna()
    if failed.any():
        examples = ", ".join(repr(v) for v in values[failed].astype(str).unique()[:3])
        raise MappingError(f"Kolom '{col}' tidak bisa dibaca sebagai Timestamp: {fmt_int(int(failed.sum()))} dari "
                           f"{fmt_int(len(values))} nilai yang tidak kosong gagal dibaca sebagai datetime "
                           f"(contoh: {examples}).")
    out = pd.Series(pd.NaT, index=s.index, dtype=parsed_values.dtype)
    out[~empty] = parsed_values
    return out


def _free_name(base: str, taken: set) -> str:
    name = base + RENAME_SUFFIX
    i = 2
    while name in taken:
        name = f"{base}{RENAME_SUFFIX[:-1]} {i})"
        i += 1
    return name


# ---------------------------------------------------------------- normalisasi
def normalize(raw: pd.DataFrame, mapping: ColumnMapping) -> NormalizedLog:
    """Terapkan mapping ke DataFrame mentah. Tidak mengubah `raw`. Melempar MappingError bila ditolak."""
    problems = mapping_problems(mapping, raw.columns)
    if problems:
        raise MappingError("\n".join(problems))
    if len(raw) == 0:
        raise MappingError("Log kosong (tidak ada event).")

    n_in = len(raw)
    c_col, a_col, t_col, r_col = mapping.case, mapping.activity, mapping.timestamp, mapping.resource

    # 1) Nilai wajib kosong -> dibuang (sebelum cast ke str) dan dilaporkan
    empty = {"case": empty_mask(raw[c_col]), "activity": empty_mask(raw[a_col]),
             "timestamp": empty_mask(raw[t_col])}
    # 2) Timestamp tidak kosong yang gagal dibaca -> ditolak
    ts = _parse_timestamp(raw[t_col], t_col, empty["timestamp"])

    drop = empty["case"] | empty["activity"] | empty["timestamp"]
    keep = ~drop.to_numpy()
    n_dropped = int(drop.sum())
    if n_dropped == n_in:
        raise MappingError("Semua baris punya Case ID, Activity, atau Timestamp kosong; tidak ada event tersisa.")
    dropped_by_role = {ROLE_LABELS[r]: int(m.sum()) for r, m in empty.items() if m.any()}

    # 3) Nama standar/bantu yang sudah dipakai kolom lain -> kolom asli diganti nama
    reserved = {STANDARD_COLS[r]: mapping.get(r) for r in ALL_ROLES}
    reserved.update({h: None for h in HELPER_COLS})
    taken = set(raw.columns) | set(reserved)
    renamed = {}
    for target, source in reserved.items():
        if target in raw.columns and source != target:
            new = _free_name(target, taken)
            taken.add(new)
            renamed[target] = new

    out = raw.rename(columns=renamed) if renamed else raw
    out = out.loc[keep].copy()
    orig_pos = np.arange(n_in)[keep]

    # 4) Kolom standar (salinan kolom sumber; kolom sumber tetap ada)
    out[CASE_COL] = raw[c_col].loc[keep].astype(str).to_numpy()
    out[ACT_COL] = raw[a_col].loc[keep].astype(str).to_numpy()
    out[TIME_COL] = ts.loc[keep].to_numpy()
    if r_col is not None:
        res = raw[r_col].loc[keep].astype("string").str.strip()
        out[RES_COL] = res.mask(res == "", pd.NA).to_numpy()
    out[ORIG_POS_COL] = orig_pos

    # 5) Urutan event: stable sort per case, timestamp, posisi asli
    out = out.sort_values([CASE_COL, TIME_COL, ORIG_POS_COL], kind="mergesort").reset_index(drop=True)
    out[EVENT_IDX_COL] = out.groupby(CASE_COL, sort=False).cumcount()

    # 6) Peringatan
    warnings = []
    if n_dropped:
        detail = ", ".join(f"{k} kosong: {fmt_int(v)}" for k, v in dropped_by_role.items())
        warnings.append(f"{fmt_int(n_dropped)} dari {fmt_int(n_in)} baris dibuang karena nilai wajib kosong ({detail}).")
    for old, new in renamed.items():
        warnings.append(f"Kolom asli '{old}' diganti nama menjadi '{new}' karena '{old}' dipakai "
                        "untuk kolom standar hasil mapping.")
    if r_col is not None:
        n_res_empty = int(out[RES_COL].isna().sum())
        if n_res_empty:
            warnings.append(f"{fmt_int(n_res_empty)} event tidak punya resource (kosong). Event ini tidak pernah "
                            "dianggap dikerjakan resource yang sama.")
    tie_cases = int(out.loc[out.duplicated([CASE_COL, TIME_COL], keep=False), CASE_COL].nunique())
    if tie_cases:
        warnings.append(f"{fmt_int(tie_cases)} case punya beberapa event dengan timestamp sama; "
                        "urutannya mengikuti urutan di file (stable sort).")

    return NormalizedLog(df=out, mapping=mapping, n_input_rows=n_in, dropped_by_role=dropped_by_role,
                         n_dropped=n_dropped, renamed=renamed, warnings=warnings)

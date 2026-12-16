"""Filter generik ala Disco + filter stack + serialisasi JSON (logika murni tanpa Qt).

MODEL
- Setiap filter adalah dataclass frozen turunan `LogFilter` dengan `TYPE`, `mode`,
  dan parameter. Level (case/event) ditentukan oleh mode (CLAUDE.md §6).
- `problems(df)`: masalah yang MEMBLOKIR penerapan (kolom tidak ada, belum ada nilai
  terpilih, ...). `notes(df)`: info untuk pengguna (mis. nilai tidak ada di log).
- `apply(df)`: DataFrame log (terurut per case, stable sort per timestamp) ->
  DataFrame hasil. Urutan baris selalu dipertahankan, jadi baris tiap case tetap
  kontigu dan "posisi" event = urutan baris di log input filter itu.

NILAI
- Nilai dicocokkan PERSIS (case-sensitive, tipe ikut menentukan: "20" != 20).
- Nilai kosong (NaN/None/NaT/string kosong/spasi) diwakili sentinel `EMPTY`
  dan tampil sebagai "(kosong)", konsisten dengan Statistics › Attribute.

SERIALISASI (format umum, tanpa nama soal)
    {"schema": "ProcessMiningAnalyzer.filter_stack", "version": 1,
     "filters": [{"type": ..., "mode": ..., "params": {...}}, ...]}
Nilai: skalar JSON apa adanya (string, angka, boolean); `null` = "(kosong)";
datetime = {"$datetime": "<ISO 8601>"}. Round-trip lossless (int tetap int,
float tetap float).
"""

from __future__ import annotations

import datetime as _dt
import json
import math
import time
from dataclasses import dataclass, field
from typing import Callable, ClassVar

import numpy as np
import pandas as pd

from .formatting import fmt_dec, fmt_int, fmt_value
from .loader import ACT_COL, CASE_COL, TIME_COL
from .mapping import empty_mask, user_columns

SCHEMA = "ProcessMiningAnalyzer.filter_stack"
SCHEMA_VERSION = 1
EMPTY_LABEL = "(kosong)"
LEVEL_CASE = "case"
LEVEL_EVENT = "event"
LEVEL_LABELS = {LEVEL_CASE: "[level case]", LEVEL_EVENT: "[level event]"}
MAX_DESC_VALUES = 3


class FilterError(Exception):
    """Filter/stack tidak valid. Pesan ditujukan langsung ke pengguna."""


# ================================================================ nilai
class _Empty:
    """Sentinel nilai kosong ("(kosong)"). Satu-satunya instance: EMPTY."""
    _inst = None

    def __new__(cls):
        if cls._inst is None:
            cls._inst = super().__new__(cls)
        return cls._inst

    def __repr__(self) -> str:
        return "EMPTY"

    def __reduce__(self):
        return (_Empty, ())


EMPTY = _Empty()


def clean_value(v):
    """Nilai log/JSON -> nilai filter: tipe Python biasa, pd.Timestamp, atau EMPTY."""
    if v is EMPTY or v is None:
        return EMPTY
    if isinstance(v, np.generic):
        v = pd.Timestamp(v) if isinstance(v, np.datetime64) else v.item()
    if isinstance(v, _dt.datetime) and not isinstance(v, pd.Timestamp):
        v = pd.Timestamp(v)
    if isinstance(v, pd.Timestamp):
        return EMPTY if pd.isna(v) else v
    if isinstance(v, bool) or isinstance(v, int):
        return v
    if isinstance(v, float):
        return EMPTY if math.isnan(v) else v
    if isinstance(v, str):
        return EMPTY if not v.strip() else v
    try:
        if pd.isna(v):
            return EMPTY
    except (TypeError, ValueError):
        pass
    raise FilterError(f"Tipe nilai {type(v).__name__} ({v!r}) tidak didukung oleh filter.")


def clean_values(values) -> tuple:
    """Bersihkan + buang duplikat (urutan pertama dipertahankan)."""
    out, seen = [], set()
    for v in values:
        c = clean_value(v)
        key = (type(c).__name__, c)
        if key not in seen:
            seen.add(key)
            out.append(c)
    return tuple(out)


def encode_value(v):
    v = clean_value(v)
    if v is EMPTY:
        return None
    if isinstance(v, pd.Timestamp):
        return {"$datetime": v.isoformat()}
    if isinstance(v, float) and math.isinf(v):
        raise FilterError("Nilai tak hingga tidak bisa disimpan ke JSON.")
    return v


def decode_value(x):
    if x is None:
        return EMPTY
    if isinstance(x, dict):
        if set(x) == {"$datetime"} and isinstance(x["$datetime"], str):
            try:
                return pd.Timestamp(x["$datetime"])
            except ValueError as exc:
                raise FilterError(f"Datetime tidak valid: {x['$datetime']!r}") from exc
        raise FilterError(f"Nilai tidak dikenal di JSON: {x!r}")
    if isinstance(x, (bool, int, float, str)):
        return clean_value(x)
    raise FilterError(f"Nilai tidak dikenal di JSON: {x!r}")


def value_text(v) -> str:
    return EMPTY_LABEL if v is EMPTY else fmt_value(v) if not isinstance(v, str) else v


def values_text(values, limit: int = MAX_DESC_VALUES) -> str:
    shown = ", ".join(value_text(v) for v in values[:limit])
    rest = len(values) - limit
    return shown + (f" (+{fmt_int(rest)} nilai)" if rest > 0 else "")


def value_mask(s: pd.Series, values) -> np.ndarray:
    """Baris yang nilainya ∈ values (EMPTY = nilai kosong). Hasil array boolean."""
    concrete = [v for v in values if v is not EMPTY]
    mask = np.zeros(len(s), dtype=bool)
    if concrete:
        mask |= s.isin(concrete).to_numpy(dtype=bool)
    if any(v is EMPTY for v in values):
        mask |= empty_mask(s).to_numpy(dtype=bool)
    return mask


def missing_values(s: pd.Series, values) -> list:
    """Nilai terpilih yang tidak muncul sama sekali di kolom `s`."""
    out = []
    concrete = [v for v in values if v is not EMPTY]
    if concrete:
        present = pd.Series(concrete, dtype=object).isin(s).to_numpy(dtype=bool)
        out += [v for v, p in zip(concrete, present) if not p]
    if any(v is EMPTY for v in values) and not empty_mask(s).any():
        out.append(EMPTY)
    return out


# ================================================================ helper case
def case_codes(df: pd.DataFrame) -> np.ndarray:
    """Kode integer case per baris (urutan kemunculan)."""
    codes, _ = pd.factorize(df[CASE_COL])
    return codes


def rows_of_cases(codes: np.ndarray, case_keep: np.ndarray) -> np.ndarray:
    """Mask baris dari mask per kode case."""
    return case_keep[codes] if len(codes) else np.zeros(0, dtype=bool)


def cases_with(codes: np.ndarray, row_mask: np.ndarray, n_cases: int) -> np.ndarray:
    """Mask per kode case: case punya >= 1 baris dengan row_mask True."""
    out = np.zeros(n_cases, dtype=bool)
    out[codes[row_mask]] = True
    return out


def filterable_columns(df: pd.DataFrame) -> list:
    """Kolom yang bisa dipakai filter nilai: semua atribut kecuali timestamp."""
    return [c for c in user_columns(df) if c != TIME_COL]


def column_problem(df: pd.DataFrame, column, role: str = "Kolom") -> list:
    if not column:
        return [f"{role} belum dipilih."]
    if column == TIME_COL:
        return [f"{role} '{column}' adalah timestamp; filter waktu ditangani filter Timeframe."]
    if column not in user_columns(df):
        return [f"{role} '{column}' tidak ada di log."]
    return []


# ================================================================ kelas dasar
FILTER_TYPES: dict = {}


def register(cls):
    FILTER_TYPES[cls.TYPE] = cls
    return cls


@dataclass(frozen=True)
class LogFilter:
    """Kelas dasar filter. Turunan wajib mengisi TYPE, TITLE, MODES, dan method di bawah."""
    TYPE: ClassVar[str] = ""
    TITLE: ClassVar[str] = ""
    MODES: ClassVar[dict] = {}          # mode -> label tampilan
    EVENT_MODES: ClassVar[tuple] = ()   # mode yang bekerja di level event

    mode: str = ""

    @property
    def level(self) -> str:
        return LEVEL_EVENT if self.mode in self.EVENT_MODES else LEVEL_CASE

    @property
    def level_label(self) -> str:
        return LEVEL_LABELS[self.level]

    @property
    def mode_label(self) -> str:
        return self.MODES.get(self.mode, self.mode)

    def describe(self) -> str:
        raise NotImplementedError

    def label(self) -> str:
        """Deskripsi singkat + label level (dipakai bar filter dan inspect_log)."""
        return f"{self.describe()} {self.level_label}"

    def problems(self, df: pd.DataFrame) -> list:
        out = []
        if self.mode not in self.MODES:
            out.append(f"Mode '{self.mode}' tidak dikenal untuk filter {self.TITLE}.")
        return out

    def notes(self, df: pd.DataFrame) -> list:
        return []

    def apply(self, df: pd.DataFrame) -> pd.DataFrame:
        raise NotImplementedError

    # ---- serialisasi
    def params(self) -> dict:
        raise NotImplementedError

    @classmethod
    def from_params(cls, mode: str, params: dict) -> "LogFilter":
        raise NotImplementedError

    def to_dict(self) -> dict:
        return {"type": self.TYPE, "mode": self.mode, "params": self.params()}


def _check_keys(params: dict, required: set, optional: set = frozenset(), where: str = "") -> None:
    if not isinstance(params, dict):
        raise FilterError(f"{where}: 'params' harus objek JSON.")
    missing = required - set(params)
    extra = set(params) - required - set(optional)
    if missing:
        raise FilterError(f"{where}: parameter wajib tidak ada: {', '.join(sorted(missing))}.")
    if extra:
        raise FilterError(f"{where}: parameter tidak dikenal: {', '.join(sorted(extra))}.")


def _decode_list(x, where: str) -> tuple:
    if not isinstance(x, list):
        raise FilterError(f"{where}: daftar nilai harus list JSON.")
    return clean_values(decode_value(v) for v in x)


def filter_from_dict(d: dict) -> LogFilter:
    if not isinstance(d, dict):
        raise FilterError("Setiap filter harus objek JSON.")
    extra = set(d) - {"type", "mode", "params"}
    if extra:
        raise FilterError(f"Field filter tidak dikenal: {', '.join(sorted(extra))}.")
    cls = FILTER_TYPES.get(d.get("type"))
    if cls is None:
        raise FilterError(f"Tipe filter tidak dikenal: {d.get('type')!r}.")
    mode = d.get("mode")
    if mode not in cls.MODES:
        raise FilterError(f"Mode '{mode}' tidak dikenal untuk filter {cls.TITLE}.")
    return cls.from_params(mode, d.get("params"))


# ================================================================ stack
def stack_to_dict(filters) -> dict:
    return {"schema": SCHEMA, "version": SCHEMA_VERSION, "filters": [f.to_dict() for f in filters]}


def stack_from_dict(d) -> list:
    if not isinstance(d, dict):
        raise FilterError("File filter stack harus berisi objek JSON.")
    if d.get("schema") != SCHEMA:
        raise FilterError(f"Bukan file filter stack {SCHEMA} (schema = {d.get('schema')!r}).")
    if d.get("version") != SCHEMA_VERSION:
        raise FilterError(f"Versi skema {d.get('version')!r} tidak didukung (didukung: {SCHEMA_VERSION}).")
    extra = set(d) - {"schema", "version", "filters"}
    if extra:
        raise FilterError(f"Field tidak dikenal: {', '.join(sorted(extra))}.")
    items = d.get("filters")
    if not isinstance(items, list):
        raise FilterError("'filters' harus list.")
    out = []
    for i, item in enumerate(items, 1):
        try:
            out.append(filter_from_dict(item))
        except FilterError as exc:
            raise FilterError(f"Filter {i}: {exc}") from exc
    return out


def stack_to_json(filters, indent: int = 2) -> str:
    return json.dumps(stack_to_dict(filters), ensure_ascii=False, indent=indent)


def stack_from_json(text: str) -> list:
    try:
        d = json.loads(text)
    except json.JSONDecodeError as exc:
        raise FilterError(f"JSON tidak valid: {exc}") from exc
    return stack_from_dict(d)


def load_stack(path: str) -> list:
    with open(path, encoding="utf-8") as fh:
        return stack_from_json(fh.read())


def stack_problems(df: pd.DataFrame, filters) -> list:
    """Masalah yang memblokir penerapan, diberi nomor filter."""
    out = []
    for i, f in enumerate(filters, 1):
        out += [f"Filter {i} ({f.TITLE}): {p}" for p in f.problems(df)]
    return out


@dataclass
class StepResult:
    index: int
    label: str
    n_cases: int
    n_events: int
    seconds: float
    notes: list = field(default_factory=list)


@dataclass
class StackResult:
    df: pd.DataFrame
    steps: list = field(default_factory=list)
    seconds: float = 0.0


def apply_stack(df: pd.DataFrame, filters, progress: Callable[[str], None] | None = None) -> StackResult:
    """Terapkan filter berurutan (atas -> bawah). Melempar FilterError bila ada filter tidak valid.

    Validasi kolom dilakukan terhadap `df` (log ternormalisasi); semua filter memakai kolom yang
    sama karena filter tidak menambah/menghapus kolom. Hasil 0 case valid (bukan error).
    """
    filters = list(filters)
    problems = stack_problems(df, filters)
    if problems:
        raise FilterError("\n".join(problems))
    t_all = time.perf_counter()
    steps = []
    for i, f in enumerate(filters, 1):
        if progress is not None:
            progress(f"Menerapkan filter {i}/{len(filters)}: {f.label()}")
        t0 = time.perf_counter()
        notes = f.notes(df)
        out = f.apply(df)
        secs = time.perf_counter() - t0
        n_cases = int(out[CASE_COL].nunique())
        if n_cases == 0 and len(df):
            notes.append("Tidak ada case yang lolos filter ini.")
        steps.append(StepResult(index=i, label=f.label(), n_cases=n_cases, n_events=int(len(out)),
                                seconds=secs, notes=notes))
        df = out
    return StackResult(df=df, steps=steps, seconds=time.perf_counter() - t_all)


# ================================================================ Attribute
@register
@dataclass(frozen=True)
class AttributeFilter(LogFilter):
    """Filter nilai atribut (kolom apa pun kecuali timestamp).

    keep_selected [level event]: hanya event dengan nilai terpilih dipertahankan; case tanpa
                                 event tersisa ikut hilang.
    mandatory     [level case] : case utuh dipertahankan bila punya >= 1 event bernilai terpilih.
    forbidden     [level case] : case dibuang bila punya >= 1 event bernilai terpilih.
    Jalur: mandatory/forbidden tanpa "(kosong)" memakai PM4Py filter_event_attribute_values
    (identik dan lebih cepat di BPIC17); keep selected dan pilihan "(kosong)" memakai pandas
    (PM4Py lebih lambat untuk keep selected dan tidak bisa memilih nilai kosong). Kedua jalur
    dibandingkan di test.
    """
    TYPE: ClassVar[str] = "attribute"
    TITLE: ClassVar[str] = "Attribute"
    MODES: ClassVar[dict] = {"keep_selected": "keep selected", "mandatory": "mandatory", "forbidden": "forbidden"}
    EVENT_MODES: ClassVar[tuple] = ("keep_selected",)

    column: str = ""
    values: tuple = ()

    def __post_init__(self):
        object.__setattr__(self, "values", clean_values(self.values))

    def describe(self) -> str:
        return f"Attribute {self.mode_label} · {self.column}: {values_text(self.values)}"

    def problems(self, df):
        out = super().problems(df) + column_problem(df, self.column)
        if not self.values:
            out.append("Belum ada nilai terpilih.")
        return out

    def notes(self, df):
        miss = missing_values(df[self.column], self.values)
        return [f"Nilai tidak ada di log input filter ini ({self.column}): {values_text(miss, 10)}."] if miss else []

    @property
    def uses_pm4py(self) -> bool:
        return self.mode in ("mandatory", "forbidden") and EMPTY not in self.values

    def apply(self, df):
        if self.uses_pm4py and len(df):
            import pm4py
            return pm4py.filter_event_attribute_values(df, self.column, list(self.values), level="case",
                                                       retain=self.mode == "mandatory", case_id_key=CASE_COL)
        return self.apply_pandas(df)

    def apply_pandas(self, df):
        m = value_mask(df[self.column], self.values)
        if self.mode == "keep_selected":
            return df[m]
        codes = case_codes(df)
        hit = cases_with(codes, m, int(codes.max()) + 1 if len(codes) else 0)
        keep = rows_of_cases(codes, hit if self.mode == "mandatory" else ~hit)
        return df[keep]

    def params(self):
        return {"column": self.column, "values": [encode_value(v) for v in self.values]}

    @classmethod
    def from_params(cls, mode, params):
        where = cls.TITLE
        _check_keys(params, {"column", "values"}, where=where)
        return cls(mode=mode, column=params["column"], values=_decode_list(params["values"], where))


# ================================================================ Endpoints
def _side_param(x, where: str):
    """{"all": true} -> None (semua nilai); {"values": [...]} -> tuple."""
    if isinstance(x, dict) and x == {"all": True}:
        return None
    if isinstance(x, dict) and set(x) == {"values"}:
        return _decode_list(x["values"], where)
    raise FilterError(f"{where}: harus {{\"all\": true}} atau {{\"values\": [...]}}.")


def _side_json(side):
    return {"all": True} if side is None else {"values": [encode_value(v) for v in side]}


def first_last_rows(codes: np.ndarray):
    """Posisi baris pertama dan terakhir tiap kode case (indeks = kode case)."""
    _, first = np.unique(codes, return_index=True)
    _, rev = np.unique(codes[::-1], return_index=True)
    return first, len(codes) - 1 - rev


@register
@dataclass(frozen=True)
class EndpointsFilter(LogFilter):
    """Endpoints, mode discard cases [level case]: case utuh dipertahankan bila nilai event
    PERTAMA-nya ∈ start dan nilai event TERAKHIR-nya ∈ end. None = semua nilai (tanpa syarat).

    Kolom apa pun kecuali timestamp (default activity). Event pertama/terakhir = baris
    pertama/terakhir case di log input filter (stable sort per timestamp).
    """
    TYPE: ClassVar[str] = "endpoints"
    TITLE: ClassVar[str] = "Endpoints"
    MODES: ClassVar[dict] = {"discard_cases": "discard cases"}

    column: str = "concept:name"
    start: tuple | None = None
    end: tuple | None = None

    def __post_init__(self):
        for side in ("start", "end"):
            v = getattr(self, side)
            if v is not None:
                object.__setattr__(self, side, clean_values(v))

    @staticmethod
    def _side_text(side) -> str:
        return "semua nilai" if side is None else values_text(side)

    def describe(self) -> str:
        return (f"Endpoints {self.mode_label} · {self.column}: start {self._side_text(self.start)}; "
                f"end {self._side_text(self.end)}")

    def problems(self, df):
        out = super().problems(df) + column_problem(df, self.column)
        for name, side in (("start", self.start), ("end", self.end)):
            if side is not None and not side:
                out.append(f"Belum ada nilai {name} terpilih (atau pilih 'Semua nilai').")
        return out

    def notes(self, df):
        out = []
        if self.start is None and self.end is None:
            out.append("Start dan end = semua nilai: filter ini tidak membuang case apa pun.")
        if self.column not in df.columns or not len(df):
            return out
        codes = case_codes(df)
        first, last = first_last_rows(codes)
        s = df[self.column]
        for name, side, pos in (("start", self.start, first), ("end", self.end, last)):
            if side:
                miss = missing_values(s.iloc[pos], side)
                if miss:
                    out.append(f"Nilai {name} tidak pernah menjadi event {('pertama' if name == 'start' else 'terakhir')} "
                               f"case di log input filter ini ({self.column}): {values_text(miss, 10)}.")
        return out

    def apply(self, df):
        if not len(df):
            return df
        codes = case_codes(df)
        first, last = first_last_rows(codes)
        s = df[self.column]
        keep = np.ones(len(first), dtype=bool)
        if self.start is not None:
            keep &= value_mask(s.iloc[first], self.start)
        if self.end is not None:
            keep &= value_mask(s.iloc[last], self.end)
        return df[rows_of_cases(codes, keep)]

    def params(self):
        return {"column": self.column, "start": _side_json(self.start), "end": _side_json(self.end)}

    @classmethod
    def from_params(cls, mode, params):
        where = cls.TITLE
        _check_keys(params, {"column", "start", "end"}, where=where)
        return cls(mode=mode, column=params["column"], start=_side_param(params["start"], f"{where} start"),
                   end=_side_param(params["end"], f"{where} end"))


# ================================================================ Follower
RELATIONS = {"same": "sama", "different": "beda"}


def _first_per_group(keys: np.ndarray, pos: np.ndarray):
    """(kunci unik, posisi pertama per kunci). `pos` harus naik (urutan baris)."""
    uniq, idx = np.unique(keys, return_index=True)
    return uniq, pos[idx]


def follower_case_hits(codes: np.ndarray, n_cases: int, is_a: np.ndarray, is_b: np.ndarray, directly: bool,
                       vcodes: np.ndarray | None = None, relation: str | None = None) -> np.ndarray:
    """Mask per kode case: ada pasangan event A di posisi i dan B di posisi j yang cocok.

    eventually: i < j di case yang sama; directly: j = i + 1 di case yang sama.
    Syarat atribut (vcodes = kode nilai, -1 = kosong; baris kosong harus SUDAH dikeluarkan
    dari is_a/is_b): same -> nilai i == nilai j; different -> nilai i != nilai j.
    Semua langkah tervektorisasi (tanpa enumerasi pasangan); O(n log n).
    """
    n = len(codes)
    hit = np.zeros(n_cases, dtype=bool)
    if n == 0 or not is_a.any() or not is_b.any():
        return hit
    pos = np.arange(n, dtype=np.int64)
    if directly:
        pair = is_a[:-1] & is_b[1:] & (codes[:-1] == codes[1:])
        if relation is not None:
            eq = vcodes[:-1] == vcodes[1:]
            pair &= eq if relation == "same" else ~eq
        hit[codes[:-1][pair]] = True
        return hit

    pa, pb = pos[is_a], pos[is_b]
    ca, cb = codes[is_a], codes[is_b]
    big = np.int64(n)
    if relation is None:
        # A pertama per case; B mana pun sesudahnya
        first = np.full(n_cases, big)
        u, p = _first_per_group(ca, pa)
        first[u] = p
        hit[cb[pb > first[cb]]] = True
        return hit

    va, vb = vcodes[is_a].astype(np.int64), vcodes[is_b].astype(np.int64)
    if relation == "same":
        # A pertama per (case, nilai); B dengan (case, nilai) sama sesudahnya
        nv = np.int64(max(int(vcodes.max()) + 1, 1))
        ka, kb = ca.astype(np.int64) * nv + va, cb.astype(np.int64) * nv + vb
        u, p = _first_per_group(ka, pa)
        loc = np.searchsorted(u, kb)
        found = loc < len(u)
        found[found] = u[loc[found]] == kb[found]
        ok = np.zeros(len(kb), dtype=bool)
        ok[found] = pb[found] > p[loc[found]]
        hit[cb[ok]] = True
        return hit

    # different: per case cukup dua A paling awal yang nilainya berbeda.
    #   p1 = posisi A pertama (nilai u1); p2 = posisi A pertama dengan nilai != u1.
    #   B di j bernilai w lolos bila (p1 < j dan w != u1) atau p2 < j.
    p1 = np.full(n_cases, big)
    u1 = np.full(n_cases, -2, dtype=np.int64)
    u, idx = np.unique(ca, return_index=True)
    p1[u], u1[u] = pa[idx], va[idx]
    other = va != u1[ca]
    p2 = np.full(n_cases, big)
    if other.any():
        u, p = _first_per_group(ca[other], pa[other])
        p2[u] = p
    ok = ((p1[cb] < pb) & (vb != u1[cb])) | (p2[cb] < pb)
    hit[cb[ok]] = True
    return hit


@register
@dataclass(frozen=True)
class FollowerFilter(LogFilter):
    """Follower [level case] atas aktivitas: referensi (A) diikuti follower (B).

    eventually       : ada event A di posisi i dan event B di posisi j > i.
    directly         : j = i + 1 (urutan log input filter ini, mis. sesudah keep selected).
    never_eventually / never_directly: negasi mode biasa dengan syarat atribut yang sama.
    A dan B boleh sama (dua event berbeda, i < j).
    Syarat atribut opsional (condition_column + relation same/different) pada pasangan
    (i, j); pasangan yang salah satu nilainya kosong diabaikan (tidak sama, tidak beda).
    Case utuh dipertahankan/dibuang.
    Implementasi pandas/NumPy (follower_case_hits). PM4Py filter_eventually_follows_relation /
    filter_directly_follows_relation identik untuk mode tanpa syarat tetapi 3-6x lebih lambat di
    BPIC17 dan tidak mendukung syarat sama/beda, jadi hanya dipakai sebagai pembanding di test.
    """
    TYPE: ClassVar[str] = "follower"
    TITLE: ClassVar[str] = "Follower"
    MODES: ClassVar[dict] = {"eventually": "eventually follows", "directly": "directly follows",
                             "never_eventually": "never eventually follows",
                             "never_directly": "never directly follows"}

    reference: tuple = ()
    follower: tuple = ()
    condition_column: str | None = None
    relation: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "reference", clean_values(self.reference))
        object.__setattr__(self, "follower", clean_values(self.follower))

    @property
    def never(self) -> bool:
        return self.mode.startswith("never_")

    @property
    def directly(self) -> bool:
        return self.mode.endswith("directly")

    def describe(self) -> str:
        cond = f"; {self.condition_column} {RELATIONS.get(self.relation, self.relation)}" if self.condition_column else ""
        return f"Follower {self.mode_label} · {values_text(self.reference)} → {values_text(self.follower)}{cond}"

    def problems(self, df):
        out = super().problems(df)
        if not self.reference:
            out.append("Belum ada aktivitas referensi terpilih.")
        if not self.follower:
            out.append("Belum ada aktivitas follower terpilih.")
        if self.condition_column is not None or self.relation is not None:
            out += column_problem(df, self.condition_column, "Kolom syarat atribut")
            if self.condition_column == CASE_COL:
                out.append("Kolom syarat atribut tidak boleh case ID (selalu sama dalam satu case).")
            if self.relation not in RELATIONS:
                out.append("Syarat atribut harus 'sama' atau 'beda'.")
        return out

    def notes(self, df):
        out = []
        for name, vals in (("referensi", self.reference), ("follower", self.follower)):
            miss = missing_values(df[ACT_COL], vals)
            if miss:
                out.append(f"Aktivitas {name} tidak ada di log input filter ini: {values_text(miss, 10)}.")
        return out

    def case_hits(self, df) -> tuple:
        """(kode case per baris, mask per kode case yang punya pasangan cocok; sebelum negasi)."""
        codes = case_codes(df)
        n_cases = int(codes.max()) + 1 if len(codes) else 0
        is_a = value_mask(df[ACT_COL], self.reference)
        is_b = value_mask(df[ACT_COL], self.follower)
        vcodes = None
        if self.condition_column:
            s = df[self.condition_column]
            emp = empty_mask(s).to_numpy(dtype=bool)
            vcodes, _ = pd.factorize(s, use_na_sentinel=True)
            vcodes = np.where(emp, -1, vcodes)
            is_a &= ~emp
            is_b &= ~emp
        hit = follower_case_hits(codes, n_cases, is_a, is_b, self.directly, vcodes,
                                 self.relation if self.condition_column else None)
        return codes, hit

    def apply(self, df):
        if not len(df):
            return df
        codes, hit = self.case_hits(df)
        return df[rows_of_cases(codes, ~hit if self.never else hit)]

    def params(self):
        cond = None
        if self.condition_column is not None:
            cond = {"column": self.condition_column, "relation": self.relation}
        return {"reference": [encode_value(v) for v in self.reference],
                "follower": [encode_value(v) for v in self.follower], "condition": cond}

    @classmethod
    def from_params(cls, mode, params):
        where = cls.TITLE
        _check_keys(params, {"reference", "follower", "condition"}, where=where)
        cond = params["condition"]
        col = rel = None
        if cond is not None:
            if not isinstance(cond, dict) or set(cond) != {"column", "relation"}:
                raise FilterError(f"{where}: 'condition' harus null atau {{\"column\": ..., \"relation\": ...}}.")
            col, rel = cond["column"], cond["relation"]
            if rel not in RELATIONS:
                raise FilterError(f"{where}: relation harus 'same' atau 'different'.")
        return cls(mode=mode, reference=_decode_list(params["reference"], f"{where} reference"),
                   follower=_decode_list(params["follower"], f"{where} follower"),
                   condition_column=col, relation=rel)


# ================================================================ helper waktu per case
_I64_MAX = np.iinfo(np.int64).max
_I64_MIN = np.iinfo(np.int64).min


def to_utc(ts) -> pd.Timestamp | None:
    """Nilai datetime apa pun -> pd.Timestamp UTC (tanpa zona dianggap UTC). None/NaT -> None."""
    if ts is None or ts is EMPTY:
        return None
    try:
        t = pd.Timestamp(ts)
    except (TypeError, ValueError) as exc:
        raise FilterError(f"Nilai {ts!r} bukan datetime.") from exc
    if pd.isna(t):
        return None
    return t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")


def ts_text(ts) -> str:
    """Timestamp UTC untuk deskripsi filter: detik, plus milidetik/mikrodetik bila tidak nol."""
    t = to_utc(ts)
    if t is None:
        return "-"
    base = t.strftime("%Y-%m-%d %H:%M:%S")
    us = t.microsecond
    if t.nanosecond or us % 1000:
        return f"{base}.{us:06d}"
    return f"{base}.{us // 1000:03d}" if us else base


def _ts_ns(ts: pd.Timestamp) -> int:
    return int(ts.as_unit("ns").value)


def times_ns(df: pd.DataFrame) -> np.ndarray:
    """Timestamp per baris sebagai int64 nanodetik UTC."""
    s = pd.to_datetime(df[TIME_COL], utc=True)
    return s.dt.tz_localize(None).dt.as_unit("ns").to_numpy().view(np.int64)


def case_time_bounds(df: pd.DataFrame) -> tuple:
    """(kode case per baris, waktu mulai per kode, waktu selesai per kode), int64 ns UTC.

    Mulai/selesai = timestamp terkecil/terbesar case di DataFrame ini (log input filter).
    """
    codes = case_codes(df)
    n_cases = int(codes.max()) + 1 if len(codes) else 0
    t = times_ns(df)
    start = np.full(n_cases, _I64_MAX, dtype=np.int64)
    end = np.full(n_cases, _I64_MIN, dtype=np.int64)
    np.minimum.at(start, codes, t)
    np.maximum.at(end, codes, t)
    return codes, start, end


def _check_int(x, where: str, name: str) -> int:
    if isinstance(x, bool) or not isinstance(x, int):
        raise FilterError(f"{where}: '{name}' harus bilangan bulat.")
    return x


# ================================================================ Timeframe
@register
@dataclass(frozen=True)
class TimeframeFilter(LogFilter):
    """Timeframe [level case], dihitung atas log input filter. Rentang case [s, e] = timestamp
    event pertama/terakhir case; batas filter [a, b] UTC, INKLUSIF di kedua ujung:

    contained    : a <= s dan e <= b (case seluruhnya di dalam rentang)
    intersecting : s <= b dan e >= a (rentang case beririsan dengan rentang filter)
    started      : a <= s <= b
    completed    : a <= e <= b
    Tanpa mode trim (case utuh dipertahankan/dibuang).
    Implementasi pandas/NumPy. PM4Py filter_time_range 'traces_contained' identik (inklusif)
    dan dipakai sebagai pembanding di test; 'traces_intersecting' PM4Py memakai batas ketat
    (min < b dan max > a), jadi berbeda untuk case yang menyentuh batas persis.
    """
    TYPE: ClassVar[str] = "timeframe"
    TITLE: ClassVar[str] = "Timeframe"
    MODES: ClassVar[dict] = {"contained": "contained", "intersecting": "intersecting",
                             "started": "started", "completed": "completed"}

    start: pd.Timestamp | None = None
    end: pd.Timestamp | None = None

    def __post_init__(self):
        object.__setattr__(self, "start", to_utc(self.start))
        object.__setattr__(self, "end", to_utc(self.end))

    def describe(self) -> str:
        return f"Timeframe {self.mode_label} · {ts_text(self.start)} – {ts_text(self.end)} UTC"

    def problems(self, df):
        out = super().problems(df)
        if self.start is None:
            out.append("Batas awal belum diisi.")
        if self.end is None:
            out.append("Batas akhir belum diisi.")
        if self.start is not None and self.end is not None and self.start > self.end:
            out.append(f"Batas awal ({ts_text(self.start)}) sesudah batas akhir ({ts_text(self.end)}).")
        return out

    def notes(self, df):
        if not len(df) or self.start is None or self.end is None:
            return []
        _codes, s, e = case_time_bounds(df)
        lo, hi = int(s.min()), int(e.max())
        a, b = _ts_ns(self.start), _ts_ns(self.end)
        rng = f"{ts_text(pd.Timestamp(lo, tz='UTC'))} – {ts_text(pd.Timestamp(hi, tz='UTC'))} UTC"
        if b < lo or a > hi:
            return [f"Rentang filter di luar rentang log input filter ini ({rng}): tidak ada case yang lolos."]
        if a <= lo and b >= hi:
            return [f"Rentang filter mencakup seluruh log input filter ini ({rng}): tidak membuang case."]
        return []

    def case_keep(self, df) -> tuple:
        codes, s, e = case_time_bounds(df)
        a, b = _ts_ns(self.start), _ts_ns(self.end)
        if self.mode == "contained":
            keep = (s >= a) & (e <= b)
        elif self.mode == "intersecting":
            keep = (s <= b) & (e >= a)
        elif self.mode == "started":
            keep = (s >= a) & (s <= b)
        else:
            keep = (e >= a) & (e <= b)
        return codes, keep

    def apply(self, df):
        if not len(df):
            return df
        codes, keep = self.case_keep(df)
        return df[rows_of_cases(codes, keep)]

    def params(self):
        return {"start": encode_value(self.start) if self.start is not None else None,
                "end": encode_value(self.end) if self.end is not None else None}

    @classmethod
    def from_params(cls, mode, params):
        where = cls.TITLE
        _check_keys(params, {"start", "end"}, where=where)
        out = {}
        for k in ("start", "end"):
            v = params[k]
            if v is None:
                out[k] = None
                continue
            ts = decode_value(v)
            if not isinstance(ts, pd.Timestamp):
                raise FilterError(f"{where}: '{k}' harus {{\"$datetime\": \"<ISO 8601>\"}} atau null.")
            out[k] = ts
        return cls(mode=mode, **out)


# ================================================================ Case subset
@register
@dataclass(frozen=True)
class CaseSubsetFilter(LogFilter):
    """Case subset [level case]: N case pertama menurut waktu mulai (event pertama di log input
    filter) naik, tie-break case ID (dibandingkan sebagai teks). Deterministik. Bukan filter
    Disco; dipakai untuk subset bila discovery di log penuh gagal.
    """
    TYPE: ClassVar[str] = "case_subset"
    TITLE: ClassVar[str] = "Case subset"
    MODES: ClassVar[dict] = {"first_by_start": "N case pertama menurut waktu mulai"}

    n: int = 0

    def describe(self) -> str:
        return f"Case subset · {fmt_int(self.n)} case pertama menurut waktu mulai (tie-break case ID)"

    def problems(self, df):
        out = super().problems(df)
        if isinstance(self.n, bool) or not isinstance(self.n, (int, np.integer)):
            out.append("N harus bilangan bulat.")
        elif self.n <= 0:
            out.append("N harus lebih dari 0.")
        return out

    def notes(self, df):
        n_cases = int(df[CASE_COL].nunique()) if len(df) else 0
        if isinstance(self.n, (int, np.integer)) and self.n >= n_cases:
            return [f"N ({fmt_int(self.n)}) ≥ jumlah case di log input filter ini ({fmt_int(n_cases)}): "
                    "tidak membuang case."]
        return []

    def apply(self, df):
        if not len(df):
            return df
        codes, s, _e = case_time_bounds(df)
        first, _last = first_last_rows(codes)
        order = pd.DataFrame({"start": s, "case": df[CASE_COL].iloc[first].astype(str).to_numpy()}) \
            .sort_values(["start", "case"], kind="mergesort").index.to_numpy()
        keep = np.zeros(len(s), dtype=bool)
        keep[order[:int(self.n)]] = True
        return df[rows_of_cases(codes, keep)]

    def params(self):
        return {"n": int(self.n)}

    @classmethod
    def from_params(cls, mode, params):
        where = cls.TITLE
        _check_keys(params, {"n"}, where=where)
        return cls(mode=mode, n=_check_int(params["n"], where, "n"))


# ================================================================ helper rentang min–max
def _is_number(x) -> bool:
    return isinstance(x, (int, float, np.integer, np.floating)) and not isinstance(x, (bool, np.bool_))


def _range_problems(lo, hi, integer: bool, what: str) -> list:
    """Validasi rentang [lo, hi] inklusif; hi None = tanpa batas."""
    out = []
    kind = "bilangan bulat" if integer else "angka"
    for name, v, optional in (("Minimum", lo, False), ("Maksimum", hi, True)):
        if v is None:
            if not optional:
                out.append(f"{name} {what} belum diisi.")
            continue
        ok = (_is_number(v) and not isinstance(v, (float, np.floating))) if integer else _is_number(v)
        if not ok:
            out.append(f"{name} {what} harus {kind}.")
        elif not math.isfinite(float(v)):
            out.append(f"{name} {what} harus berhingga (kosongkan maksimum untuk tanpa batas).")
        elif v < 0:
            out.append(f"{name} {what} tidak boleh negatif.")
    if not out and hi is not None and lo > hi:
        out.append(f"Minimum {what} lebih besar dari maksimum.")
    return out


def _range_mask(x: np.ndarray, lo, hi) -> np.ndarray:
    keep = x >= lo
    if hi is not None:
        keep &= x <= hi
    return keep


def _range_param(params: dict, where: str, integer: bool) -> tuple:
    _check_keys(params, {"min", "max"}, where=where)
    out = []
    for k in ("min", "max"):
        v = params[k]
        if v is None and k == "max":
            out.append(None)
            continue
        if isinstance(v, bool) or not isinstance(v, (int, float)) or (integer and not isinstance(v, int)):
            kind = "bilangan bulat" if integer else "angka"
            raise FilterError(f"{where}: '{k}' harus {kind}" + (" atau null." if k == "max" else "."))
        out.append(v)
    return tuple(out)


SECONDS_PER = (("hari", 86400), ("jam", 3600), ("menit", 60))


def duration_text(seconds) -> str:
    """Durasi (detik) dalam satuan terbesar yang pas (hari/jam/menit), selain itu hari 2 desimal."""
    if seconds is None:
        return "tanpa batas"
    s = float(seconds)
    if s == 0:
        return "0 detik"
    for unit, k in SECONDS_PER:
        if s % k == 0:
            return f"{fmt_int(int(s // k))} {unit}"
    if s % 1 == 0:
        return f"{fmt_int(int(s))} detik"
    return f"{fmt_dec(s / 86400)} hari"


def _bound_text(v, fmt) -> str:
    return "tanpa batas" if v is None else fmt(v)


# ================================================================ Variation
def case_variant_sizes(df: pd.DataFrame) -> tuple:
    """(kode case per baris, jumlah case di varian tiap kode case).

    Varian memakai definisi yang sama dengan Cases (stats.variant_keys): urutan aktivitas
    per case menurut urutan baris log input filter.
    """
    from .stats import case_segments, variant_keys
    codes = case_codes(df)
    case_values = df[CASE_COL].to_numpy()
    starts, stops, order = case_segments(case_values)
    key_codes, _uniq, _names = variant_keys(df, starts, stops, order)
    counts = np.bincount(key_codes) if len(key_codes) else np.zeros(0, dtype=np.int64)
    seg_rows = starts if order is None else order[starts]
    sizes = np.zeros(len(starts), dtype=np.int64)
    sizes[codes[seg_rows]] = counts[key_codes]
    return codes, sizes


@register
@dataclass(frozen=True)
class VariationFilter(LogFilter):
    """Variation [level case]: pertahankan case yang variannya punya jumlah case dalam
    [min, max] (inklusif; max None = tanpa batas). Varian dihitung dari log input filter
    dengan definisi yang sama dengan Cases. Bukan memilih varian tertentu (itu Attribute).
    Implementasi NumPy; PM4Py (get_variants) hanya pembanding di test pada log tanpa
    timestamp kembar (urutan event dengan timestamp kembar bisa berbeda di PM4Py).
    """
    TYPE: ClassVar[str] = "variation"
    TITLE: ClassVar[str] = "Variation"
    MODES: ClassVar[dict] = {"cases_per_variant": "jumlah case per varian"}

    min: int | None = 1
    max: int | None = None

    def describe(self) -> str:
        return (f"Variation · jumlah case per varian {_bound_text(self.min, fmt_int)} – "
                f"{_bound_text(self.max, fmt_int)}")

    def problems(self, df):
        return super().problems(df) + _range_problems(self.min, self.max, True, "jumlah case per varian")

    def notes(self, df):
        if not len(df) or self.problems(df):
            return []
        _codes, sizes = case_variant_sizes(df)
        if _range_mask(sizes, self.min, self.max).all():
            return [f"Semua varian di log input filter ini ({fmt_int(len(np.unique(sizes)))} ukuran varian, "
                    f"maks {fmt_int(int(sizes.max()))} case per varian) ada di rentang: tidak membuang case."]
        return []

    def apply(self, df):
        if not len(df):
            return df
        codes, sizes = case_variant_sizes(df)
        return df[rows_of_cases(codes, _range_mask(sizes, self.min, self.max))]

    def params(self):
        return {"min": self.min, "max": self.max}

    @classmethod
    def from_params(cls, mode, params):
        lo, hi = _range_param(params, cls.TITLE, integer=True)
        return cls(mode=mode, min=lo, max=hi)


# ================================================================ Performance
@register
@dataclass(frozen=True)
class PerformanceFilter(LogFilter):
    """Performance [level case] atas log input filter, rentang [min, max] inklusif
    (max None = tanpa batas):
    duration : durasi case = timestamp event terakhir - pertama, dalam DETIK
    events   : jumlah event per case
    Tanpa utilization/active/waiting time. Implementasi NumPy; PM4Py
    (filter_case_performance, filter_case_size) jadi pembanding di test.
    """
    TYPE: ClassVar[str] = "performance"
    TITLE: ClassVar[str] = "Performance"
    MODES: ClassVar[dict] = {"duration": "durasi case", "events": "jumlah event per case"}

    min: float | int | None = 0
    max: float | int | None = None

    def _fmt(self, v) -> str:
        return duration_text(v) if self.mode == "duration" else fmt_int(v)

    def describe(self) -> str:
        return f"Performance · {self.mode_label} {_bound_text(self.min, self._fmt)} – {_bound_text(self.max, self._fmt)}"

    def problems(self, df):
        out = super().problems(df)
        if out:
            return out
        what = "durasi (detik)" if self.mode == "duration" else "jumlah event"
        return _range_problems(self.min, self.max, self.mode == "events", what)

    def case_values(self, df) -> tuple:
        if self.mode == "duration":
            codes, s, e = case_time_bounds(df)
            return codes, (e - s) / 1e9
        codes = case_codes(df)
        return codes, np.bincount(codes)

    def notes(self, df):
        if not len(df) or self.problems(df):
            return []
        _codes, x = self.case_values(df)
        if _range_mask(x, self.min, self.max).all():
            lo, hi = x.min(), x.max()
            return [f"Semua case di log input filter ini ({self._fmt(lo)} – {self._fmt(hi)}) ada di rentang: "
                    "tidak membuang case."]
        return []

    def apply(self, df):
        if not len(df):
            return df
        codes, x = self.case_values(df)
        return df[rows_of_cases(codes, _range_mask(x, self.min, self.max))]

    def params(self):
        return {"min": self.min, "max": self.max}

    @classmethod
    def from_params(cls, mode, params):
        lo, hi = _range_param(params, cls.TITLE, integer=(mode == "events"))
        return cls(mode=mode, min=lo, max=hi)


# ================================================================ Attribute rentang
def _convert_uniques(uniq: list) -> tuple:
    """Nilai unik (tanpa kosong) -> (float array, mask tidak-numerik). Boolean/datetime = tidak numerik."""
    bad = np.fromiter((isinstance(v, (bool, np.bool_, pd.Timestamp, _dt.date)) for v in uniq), dtype=bool,
                      count=len(uniq))
    conv = np.full(len(uniq), np.nan)
    ok_idx = np.flatnonzero(~bad)
    if len(ok_idx):
        vals = pd.Series([uniq[i] for i in ok_idx], dtype=object)
        conv[ok_idx] = pd.to_numeric(vals, errors="coerce").to_numpy(dtype=float, na_value=np.nan)
    bad |= ~np.isfinite(conv)
    conv[bad] = np.nan
    return conv, bad


def numeric_series(s: pd.Series) -> tuple:
    """(nilai float per baris dengan NaN untuk kosong, jumlah nilai tidak-kosong yang TIDAK numerik,
    contoh nilai non-numerik atau None).

    Kolom bertipe string/object dikonversi lewat nilai unik (pd.factorize + pd.to_numeric
    errors="coerce"), jadi murah untuk log besar. Boolean dan datetime dianggap tidak numerik.
    """
    n = len(s)
    if pd.api.types.is_bool_dtype(s) or pd.api.types.is_datetime64_any_dtype(s):
        filled = ~s.isna().to_numpy(dtype=bool)
        return np.full(n, np.nan), int(filled.sum()), (s[filled].iloc[0] if filled.any() else None)
    if pd.api.types.is_numeric_dtype(s):
        x = s.to_numpy(dtype=float, na_value=np.nan)
        inf = np.isinf(x)
        if inf.any():
            return np.where(inf, np.nan, x), int(inf.sum()), float(x[inf][0])
        return x, 0, None
    empty = empty_mask(s).to_numpy(dtype=bool)
    codes, uniq = pd.factorize(s.where(~empty), use_na_sentinel=True)
    conv, bad = _convert_uniques(list(uniq))
    has = codes >= 0
    safe = np.where(has, codes, 0)
    x = np.where(has, conv[safe], np.nan) if len(conv) else np.full(n, np.nan)
    n_bad = int((has & bad[safe]).sum()) if len(bad) else 0
    sample = uniq[int(np.flatnonzero(bad)[0])] if bad.any() else None
    return x.astype(float), n_bad, sample


def _quick_reject(s: pd.Series, probe: int = 200) -> bool:
    """True bila kolom string/object PASTI tidak numerik (cek beberapa nilai pertama yang tidak kosong)."""
    if pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s):
        return False
    if pd.api.types.is_bool_dtype(s) or pd.api.types.is_datetime64_any_dtype(s):
        return True
    head = s.dropna().head(probe * 5)
    head = head[~empty_mask(head)].head(probe)
    if not len(head):
        return False
    _conv, bad = _convert_uniques(list(pd.unique(head)))
    return bool(bad.any())


def numeric_column_ranges(df: pd.DataFrame) -> dict:
    """{kolom: (min, max, semua_bulat)} untuk kolom yang bisa dipakai filter Attribute rentang:
    selain case ID & timestamp, bukan boolean/datetime, punya >= 1 nilai tidak-kosong, dan SEMUA
    nilai tidak-kosongnya bisa dikonversi ke angka (termasuk string berisi angka)."""
    out = {}
    for c in user_columns(df):
        if c in (CASE_COL, TIME_COL):
            continue
        if _quick_reject(df[c]):
            continue
        x, n_bad, _ = numeric_series(df[c])
        if n_bad:
            continue
        ok = x[~np.isnan(x)]
        if not len(ok):
            continue
        out[c] = (float(ok.min()), float(ok.max()), bool(np.all(ok == np.round(ok))))
    return out


def number_text(v) -> str:
    return "tanpa batas" if v is None else fmt_value(v)


@register
@dataclass(frozen=True)
class AttributeRangeFilter(LogFilter):
    """Attribute rentang: syarat = nilai NUMERIK kolom dalam [min, max] inklusif (None = tanpa batas
    di sisi itu; minimal satu batas). Kolom string berisi angka dikonversi (pd.to_numeric);
    perbandingan float. Nilai kosong dianggap di luar rentang (dilaporkan di notes()).

    keep_selected [level event]: hanya event bernilai dalam rentang; case tanpa event tersisa hilang.
    mandatory     [level case] : case utuh bila punya >= 1 event bernilai dalam rentang.
    forbidden     [level case] : case dibuang bila punya >= 1 event bernilai dalam rentang.
    Pandas/NumPy: PM4Py tidak punya filter rentang numerik untuk kolom string berisi angka.
    """
    TYPE: ClassVar[str] = "attribute_range"
    TITLE: ClassVar[str] = "Attribute rentang"
    MODES: ClassVar[dict] = {"keep_selected": "keep selected", "mandatory": "mandatory", "forbidden": "forbidden"}
    EVENT_MODES: ClassVar[tuple] = ("keep_selected",)

    column: str = ""
    min: float | int | None = None
    max: float | int | None = None

    def describe(self) -> str:
        return (f"Attribute rentang {self.mode_label} · {self.column or '(kolom belum dipilih)'} ∈ "
                f"[{number_text(self.min)}; {number_text(self.max)}]")

    def problems(self, df):
        out = super().problems(df)
        col = column_problem(df, self.column)
        if not col and self.column == CASE_COL:
            col = [f"Kolom '{self.column}' adalah case ID; tidak bisa dipakai filter rentang."]
        if not col:
            _x, n_bad, sample = numeric_series(df[self.column])
            if n_bad:
                col = [f"Kolom '{self.column}' tidak numerik: {fmt_int(n_bad)} nilai tidak bisa dikonversi ke angka "
                       f"(mis. {sample!r})."]
        out += col
        bounds_ok = True
        for name, v in (("Minimum", self.min), ("Maksimum", self.max)):
            if v is None:
                continue
            if not _is_number(v):
                out.append(f"{name} harus angka.")
                bounds_ok = False
            elif not math.isfinite(float(v)):
                out.append(f"{name} harus berhingga (centang 'tanpa batas' untuk tanpa batas).")
                bounds_ok = False
        if self.min is None and self.max is None:
            out.append("Minimal satu batas (minimum atau maksimum) harus diisi.")
        elif bounds_ok and self.min is not None and self.max is not None and self.min > self.max:
            out.append("Minimum lebih besar dari maksimum.")
        return out

    def in_range(self, df) -> tuple:
        """(nilai float per baris, mask baris dalam rentang). NaN (kosong) selalu False."""
        x, _n_bad, _ = numeric_series(df[self.column])
        with np.errstate(invalid="ignore"):
            m = ~np.isnan(x)
            if self.min is not None:
                m &= x >= float(self.min)
            if self.max is not None:
                m &= x <= float(self.max)
        return x, m

    def notes(self, df):
        if not len(df) or self.problems(df):
            return []
        x, m = self.in_range(df)
        out = []
        empty = np.isnan(x)
        if empty.any():
            codes = case_codes(df)
            n_cases = int(codes.max()) + 1
            has_value = cases_with(codes, ~empty, n_cases)
            n_case_empty = int((~has_value).sum())
            msg = (f"{fmt_int(int(empty.sum()))} event bernilai kosong pada {self.column} "
                   f"(dianggap di luar rentang)")
            if n_case_empty:
                msg += f"; {fmt_int(n_case_empty)} case tanpa nilai sama sekali"
            out.append(msg + ".")
        ok = x[~empty]
        if len(ok) and not m.any():
            out.append(f"Tidak ada nilai di rentang; rentang {self.column} di log input filter ini: "
                       f"{fmt_value(float(ok.min()))} – {fmt_value(float(ok.max()))}.")
        return out

    def apply(self, df):
        if not len(df):
            return df
        _x, m = self.in_range(df)
        if self.mode == "keep_selected":
            return df[m]
        codes = case_codes(df)
        hit = cases_with(codes, m, int(codes.max()) + 1)
        return df[rows_of_cases(codes, hit if self.mode == "mandatory" else ~hit)]

    def params(self):
        return {"column": self.column, "min": self.min, "max": self.max}

    @classmethod
    def from_params(cls, mode, params):
        where = cls.TITLE
        _check_keys(params, {"column", "min", "max"}, where=where)
        if not isinstance(params["column"], str):
            raise FilterError(f"{where}: 'column' harus string.")
        for k in ("min", "max"):
            v = params[k]
            if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float))):
                raise FilterError(f"{where}: '{k}' harus angka atau null.")
        return cls(mode=mode, column=params["column"], min=params["min"], max=params["max"])

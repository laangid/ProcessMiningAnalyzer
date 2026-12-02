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

from .formatting import fmt_int, fmt_value
from .loader import CASE_COL, TIME_COL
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

"""Ekspor log aktif ke XES (.xes / .xes.gz), deterministik (tanpa Qt).

Dipakai GUI (File → Ekspor → Log aktif (XES)…, A2b-2) dan scripts/inspect_log.py --export-xes.

FORMAT (CLAUDE.md §6)
- Kolom = user_columns() (tanpa kolom bantu _orig_pos/_event_idx).
  * case:concept:name -> atribut trace concept:name.
  * kolom lain berawalan "case:" -> atribut trace (tanpa prefix), nilai dari event pertama
    case itu; kalau nilainya tidak konstan dalam case, dilaporkan sebagai peringatan.
  * kolom lain -> atribut event, nama kolom apa adanya.
- Urutan trace dan event = urutan log aktif. Atribut trace: concept:name lalu atribut case
  lain menurut nama; atribut event menurut nama (urutan tetap).
- Tipe XES dari tipe kolom: datetime -> date (ISO 8601 UTC, milidetik; mikrodetik bila ada
  nilai sub-milidetik di kolom itu), boolean -> boolean, integer -> int, float -> float
  (repr Python, ±inf -> INF/-INF), teks -> string. Kolom object campuran: tipe per nilai;
  tipe lain ditulis sebagai string (dilaporkan). Nilai kosong (NaN/None/NaT) tidak ditulis
  (atribut absen di event itu); string kosong "" tetap ditulis apa adanya.
- Escape XML: & < > " plus \\n \\r \\t sebagai referensi karakter; karakter kontrol yang
  tidak sah di XML 1.0 diganti U+FFFD (dilaporkan).
- Atribut log: pma:filter_stack (JSON filter stack ProcessMiningAnalyzer.filter_stack v1)
  dan pma:source (nama file asal).
- Deterministik: log aktif yang sama -> file byte-identik. Tanpa timestamp ekspor atau ID
  acak; UTF-8, akhir baris "\\n"; .xes.gz memakai gzip dengan mtime=0 dan nama kosong.
- Log 0 case -> EmptyLogError, tidak ada file yang ditulis. File ditulis ke file sementara
  lalu di-rename, jadi kegagalan tidak meninggalkan file setengah jadi.
"""

from __future__ import annotations

import datetime as _dt
import gzip
import json
import math
import os
import re
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

import numpy as np
import pandas as pd

from .export import EMPTY_LOG_MESSAGE, EmptyLogError
from .filters import stack_to_dict
from .formatting import fmt_int
from .loader import CASE_COL
from .mapping import user_columns
from .stats import case_segments

CASE_PREFIX = "case:"
CHUNK_EVENTS = 100_000
GZIP_LEVEL = 6
ATTR_FILTER_STACK = "pma:filter_stack"
ATTR_SOURCE = "pma:source"

HEADER = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<log xes.version="1849-2016" xes.features="" xmlns="http://www.xes-standard.org/">\n'
    '\t<extension name="Concept" prefix="concept" uri="http://www.xes-standard.org/concept.xesext"/>\n'
    '\t<extension name="Time" prefix="time" uri="http://www.xes-standard.org/time.xesext"/>\n'
    '\t<extension name="Lifecycle" prefix="lifecycle" uri="http://www.xes-standard.org/lifecycle.xesext"/>\n'
    '\t<extension name="Organizational" prefix="org" uri="http://www.xes-standard.org/org.xesext"/>\n'
)
FOOTER = "</log>\n"
IND_TRACE, IND_TATTR, IND_EVENT, IND_EATTR = "\t", "\t\t", "\t\t", "\t\t\t"

_INVALID_XML = re.compile("[\\x00-\\x08\\x0b\\x0c\\x0e-\\x1f\\ud800-\\udfff\\ufffe\\uffff]")
REPLACEMENT_CHAR = chr(0xFFFD)
_NEEDS_ESCAPE = re.compile('[&<>"\\x00-\\x1f\\ud800-\\udfff\\ufffe\\uffff]')
# kolom object berisi satu jenis tipe (plus nilai kosong): aman di-factorize (tidak ada True == 1)
_UNIFORM_OBJECT = {"boolean", "integer", "floating", "datetime", "datetime64", "date", "string", "empty",
                   "decimal"}


@dataclass
class XesExportResult:
    path: str
    n_cases: int
    n_events: int
    seconds: float
    size_bytes: int
    warnings: list = field(default_factory=list)


def is_gz_path(path: str) -> bool:
    return path.lower().endswith(".gz")


def default_xes_filename(log_filename: str) -> str:
    """'sepsis_cases.xes.gz' -> 'sepsis_cases_log_aktif.xes.gz' (default GUI: .xes.gz)."""
    stem = os.path.basename(log_filename or "log")
    for ext in (".gz", ".xes"):
        if stem.lower().endswith(ext):
            stem = stem[: -len(ext)]
    return f"{stem}_log_aktif.xes.gz"


# ================================================================ escape + fragmen
class _Counter:
    def __init__(self):
        self.invalid = 0
        self.other_types: dict = {}


def _esc(text: str, cnt: _Counter) -> str:
    if not _NEEDS_ESCAPE.search(text):
        return text
    text, n = _INVALID_XML.subn(REPLACEMENT_CHAR, text)
    cnt.invalid += n
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
            .replace("\n", "&#10;").replace("\r", "&#13;").replace("\t", "&#9;"))


def _frag(indent: str, tag: str, ekey: str, evalue: str) -> str:
    return f'{indent}<{tag} key="{ekey}" value="{evalue}"/>\n'


def _float_text(x: float) -> str:
    if math.isinf(x):
        return "INF" if x > 0 else "-INF"
    return repr(float(x))


def _ts_text(ts: pd.Timestamp, unit: str) -> str:
    t = ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")
    base = t.strftime("%Y-%m-%dT%H:%M:%S")
    frac = f".{t.microsecond:06d}" if unit == "us" else f".{t.microsecond // 1000:03d}"
    return base + frac + "+00:00"


def _value_fragment(v, indent: str, ekey: str, cnt: _Counter) -> str:
    """Fragmen satu nilai Python (jalur kolom object campuran). '' = nilai kosong."""
    if v is None or v is pd.NA or v is pd.NaT:
        return ""
    if isinstance(v, (bool, np.bool_)):
        return _frag(indent, "boolean", ekey, "true" if v else "false")
    if isinstance(v, (int, np.integer)):
        return _frag(indent, "int", ekey, str(int(v)))
    if isinstance(v, (float, np.floating)):
        return "" if math.isnan(v) else _frag(indent, "float", ekey, _float_text(float(v)))
    if isinstance(v, (pd.Timestamp, _dt.datetime, np.datetime64)):
        t = pd.Timestamp(v)
        if pd.isna(t):
            return ""
        return _frag(indent, "date", ekey, _ts_text(t, "us" if t.microsecond % 1000 or t.nanosecond else "ms"))
    if isinstance(v, str):
        return _frag(indent, "string", ekey, _esc(v, cnt))
    name = type(v).__name__
    cnt.other_types[name] = cnt.other_types.get(name, 0) + 1
    return _frag(indent, "string", ekey, _esc(str(v), cnt))


@dataclass
class _ColPlan:
    column: str
    key: str
    ekey: str
    kind: str              # date | boolean | int | float | string | uniform | object
    unit: str = "ms"       # untuk date


def _plan(df: pd.DataFrame, column: str, key: str, cnt: _Counter, warnings: list) -> _ColPlan:
    s = df[column]
    dt = s.dtype
    if pd.api.types.is_datetime64_any_dtype(dt):
        ns = pd.to_datetime(s, utc=True).dt.tz_localize(None).dt.as_unit("ns").to_numpy().view(np.int64)
        ok = ns[~s.isna().to_numpy()]
        unit = "ms" if not len(ok) or not (ok % 1_000_000).any() else "us"
        if len(ok) and (ok % 1000).any():
            warnings.append(f"Kolom '{column}' punya presisi nanodetik; ditulis sampai mikrodetik.")
        kind = "date"
    elif pd.api.types.is_bool_dtype(dt):
        kind, unit = "boolean", ""
    elif pd.api.types.is_integer_dtype(dt):
        kind, unit = "int", ""
    elif pd.api.types.is_float_dtype(dt):
        kind, unit = "float", ""
    else:
        inferred = pd.api.types.infer_dtype(s, skipna=True)
        if inferred in ("string", "empty"):
            kind = "string"
        else:      # satu jenis tipe -> factorize aman; campuran (True == 1 == 1.0) -> per nilai
            kind = "uniform" if inferred in _UNIFORM_OBJECT else "object"
        unit = ""
    return _ColPlan(column, key, _esc(key, cnt), kind, unit)


def _fragments(s: pd.Series, p: _ColPlan, indent: str, cnt: _Counter) -> np.ndarray:
    """Fragmen XML per baris (array object; '' = atribut tidak ditulis)."""
    n = len(s)
    missing = s.isna().to_numpy()
    out = np.empty(n, dtype=object)
    if p.kind == "date":
        arr = pd.to_datetime(s, utc=True).dt.tz_localize(None).to_numpy().astype("datetime64[us]")
        txt = np.datetime_as_string(arr, unit=p.unit)
        head = f'{indent}<date key="{p.ekey}" value="'
        out[:] = np.strings.add(np.strings.add(head, txt), '+00:00"/>\n').astype(object)
    elif p.kind == "boolean":
        vals = s.to_numpy(dtype=bool, na_value=False)
        t, f = _frag(indent, "boolean", p.ekey, "true"), _frag(indent, "boolean", p.ekey, "false")
        out[:] = np.where(vals, t, f).astype(object)
    elif p.kind == "int":
        vals = s.to_numpy(dtype=np.int64, na_value=0).astype(str)
        head = f'{indent}<int key="{p.ekey}" value="'
        out[:] = np.strings.add(np.strings.add(head, vals), '"/>\n').astype(object)
    elif p.kind in ("float", "string", "uniform"):
        codes, uniq = pd.factorize(s, use_na_sentinel=True)
        if p.kind == "float":
            frags = [_frag(indent, "float", p.ekey, _float_text(float(u))) for u in uniq]
        elif p.kind == "string":
            head = f'{indent}<string key="{p.ekey}" value="'
            frags = [f'{head}{_esc(u, cnt)}"/>\n' for u in uniq]
        else:
            frags = [_value_fragment(u, indent, p.ekey, cnt) for u in uniq]
        table = np.array(frags + [""], dtype=object)
        out[:] = table[codes]             # kode -1 (NaN) -> elemen terakhir ''
    else:
        out[:] = [_value_fragment(v, indent, p.ekey, cnt) for v in s.tolist()]
    if p.kind not in ("object", "uniform"):
        out[missing] = ""
    return out


# ================================================================ ekspor
def export_xes(df: pd.DataFrame, path: str, filters=(), source: str = "",
               progress: Optional[Callable[[str], None]] = None) -> XesExportResult:
    """Tulis log aktif `df` ke `path` (.xes atau .xes.gz). Lihat docstring modul untuk format."""
    if df is None or not len(df):
        raise EmptyLogError(EMPTY_LOG_MESSAGE)
    t0 = time.perf_counter()
    cnt = _Counter()
    warnings: list = []

    cols = user_columns(df)
    trace_cols = [c for c in cols if c.startswith(CASE_PREFIX) and c != CASE_COL and len(c) > len(CASE_PREFIX)]
    event_cols = [c for c in cols if c != CASE_COL and c not in trace_cols]
    tplans = sorted((_plan(df, c, c[len(CASE_PREFIX):], cnt, warnings) for c in trace_cols), key=lambda p: p.key)
    eplans = sorted((_plan(df, c, c, cnt, warnings) for c in event_cols), key=lambda p: p.key)

    case_values = df[CASE_COL].to_numpy()
    starts, stops, order = case_segments(case_values)
    if order is not None:
        warnings.append("Baris case di log aktif tidak berurutan; trace disusun menurut kemunculan pertama.")
        df = df.iloc[order]
        case_values = case_values[order]
    n_cases, n_events = len(starts), len(df)

    # nilai atribut trace yang tidak konstan dalam case (ditulis nilai event pertama)
    seg_of_row = np.repeat(np.arange(n_cases), stops - starts)
    for p in tplans:
        codes, _ = pd.factorize(df[p.column], use_na_sentinel=True)
        varies = codes != codes[starts][seg_of_row]
        if varies.any():
            k = len(np.unique(seg_of_row[varies]))
            warnings.append(f"Atribut case '{p.column}' tidak konstan di {fmt_int(k)} case; "
                            "yang ditulis nilai event pertama case.")

    log_attrs = [
        (ATTR_FILTER_STACK, json.dumps(stack_to_dict(list(filters)), ensure_ascii=False, separators=(",", ":"))),
        (ATTR_SOURCE, source or ""),
    ]
    header = HEADER + "".join(_frag("\t", "string", _esc(k, cnt), _esc(v, cnt)) for k, v in log_attrs)

    tmp = path + ".tmp"
    try:
        with open(tmp, "wb") as fh:
            out = gzip.GzipFile(filename="", mode="wb", fileobj=fh, mtime=0, compresslevel=GZIP_LEVEL) \
                if is_gz_path(path) else fh
            try:
                out.write(header.encode("utf-8"))
                seg = 0
                while seg < n_cases:
                    # potongan berisi case utuh, kira-kira CHUNK_EVENTS event
                    end_seg = int(np.searchsorted(starts, starts[seg] + CHUNK_EVENTS, side="left"))
                    end_seg = max(end_seg, seg + 1)
                    a, b = int(starts[seg]), int(stops[end_seg - 1])
                    out.write(_chunk_text(df.iloc[a:b], case_values[a:b], starts[seg:end_seg] - a,
                                          stops[seg:end_seg] - a, tplans, eplans, cnt).encode("utf-8"))
                    if progress is not None:
                        progress(f"Menulis XES: {fmt_int(b)} dari {fmt_int(n_events)} event...")
                    seg = end_seg
                out.write(FOOTER.encode("utf-8"))
            finally:
                if out is not fh:
                    out.close()
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise

    if cnt.invalid:
        warnings.append(f"{fmt_int(cnt.invalid)} karakter kontrol yang tidak sah di XML diganti U+FFFD.")
    for name, k in sorted(cnt.other_types.items()):
        warnings.append(f"{fmt_int(k)} nilai bertipe {name} ditulis sebagai string.")
    return XesExportResult(path=path, n_cases=n_cases, n_events=n_events, seconds=time.perf_counter() - t0,
                           size_bytes=os.path.getsize(path), warnings=warnings)


def _chunk_text(chunk: pd.DataFrame, case_values, starts, stops, tplans, eplans, cnt: _Counter) -> str:
    # matriks fragmen: baris = event, kolom = <event>, atribut terurut, </event>; ravel baris-mayor
    # memberi urutan teks yang benar tanpa string antara per kolom.
    n = len(chunk)
    m = np.empty((n, len(eplans) + 2), dtype=object)
    m[:, 0] = IND_EVENT + "<event>\n"
    for j, p in enumerate(eplans, start=1):
        m[:, j] = _fragments(chunk[p.column], p, IND_EATTR, cnt)
    m[:, -1] = IND_EVENT + "</event>\n"
    first = chunk.iloc[starts]
    t = np.empty((len(starts), len(tplans) + 1), dtype=object)
    t[:, 0] = [_frag(IND_TATTR, "string", "concept:name", _esc(str(case_values[a]), cnt)) for a in starts]
    for j, p in enumerate(tplans, start=1):
        t[:, j] = _fragments(first[p.column], p, IND_TATTR, cnt)
    parts = []
    for i, (a, b) in enumerate(zip(starts, stops)):
        parts.append(IND_TRACE + "<trace>\n")
        parts.extend(t[i].tolist())
        parts.extend(m[a:b].ravel().tolist())
        parts.append(IND_TRACE + "</trace>\n")
    return "".join(parts)

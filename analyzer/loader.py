"""F01 - Membaca event log XES dengan PM4Py (tanpa validasi atribut).

read_xes_raw() menghasilkan RawLog: DataFrame mentah hasil parse, SEBELUM mapping.
Validasi peran (case/activity/timestamp/resource), normalisasi tipe, dan urutan
event (stable sort per timestamp) dilakukan oleh analyzer.mapping.normalize().

Konstanta nama kolom standar XES/PM4Py dipakai seluruh modul.
"""

from __future__ import annotations

import gzip
import os
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Callable, Optional

import pandas as pd

from .formatting import fmt_int, fmt_seconds

CASE_COL = "case:concept:name"
ACT_COL = "concept:name"
TIME_COL = "time:timestamp"
LIFE_COL = "lifecycle:transition"
RES_COL = "org:resource"


class LogValidationError(Exception):
    """Dilempar jika file tidak ada, ekstensinya salah, XES rusak, atau log kosong."""


def _report(cb: Optional[Callable[[str], None]], msg: str) -> None:
    if cb is not None:
        cb(msg)


@dataclass
class RawLog:
    """DataFrame mentah hasil parse XES, SEBELUM mapping. Tidak pernah diubah setelah dibuat."""
    df: pd.DataFrame
    path: str
    parse_seconds: float = 0.0
    # atribut level <log> (mis. pma:filter_stack, pma:source dari ekspor XES aplikasi ini);
    # DataFrame PM4Py tidak membawanya. Gagal dibaca -> kosong + log_attr_warning, impor tetap jalan.
    log_attributes: dict = field(default_factory=dict)
    log_attr_warning: str = ""
    log_attr_seconds: float = 0.0

    @property
    def filename(self) -> str:
        return os.path.basename(self.path)


def _check_path(path: str) -> None:
    if not path or not os.path.isfile(path):
        raise LogValidationError(f"File tidak ditemukan: {path}")
    lower = path.lower()
    if not (lower.endswith(".xes") or lower.endswith(".xes.gz")):
        raise LogValidationError("Format file harus .xes atau .xes.gz")


_XES_TYPES = {"string", "date", "int", "float", "boolean", "id"}


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _typed(tag: str, value: str):
    try:
        if tag == "int":
            return int(value)
        if tag == "float":
            return float(value)
        if tag == "boolean":
            return value.strip().lower() == "true"
        if tag == "date":
            return pd.Timestamp(value)
    except (TypeError, ValueError):
        pass
    return value


def read_log_attributes(path: str) -> dict:
    """Atribut langsung di bawah <log> (string/date/int/float/boolean/id), dibaca dengan
    iterparse dan BERHENTI di <trace>/<event> pertama (file tidak dibaca dua kali).
    Atribut bersarang (anak atribut) dan elemen extension/global/classifier diabaikan.
    Melempar exception bila file tidak bisa dibaca; pemanggil yang menangani."""
    opener = gzip.open if path.lower().endswith(".gz") else open
    out: dict = {}
    depth = 0
    with opener(path, "rb") as fh:
        for event, elem in ET.iterparse(fh, events=("start", "end")):
            if event == "start":
                depth += 1
                if depth == 2 and _local(elem.tag) in ("trace", "event"):
                    break
                continue
            if depth == 2:
                tag = _local(elem.tag)
                key = elem.get("key")
                if tag in _XES_TYPES and key is not None and key not in out:
                    out[key] = _typed(tag, elem.get("value", ""))
                elem.clear()
            depth -= 1
    return out


def read_xes_raw(path: str, progress: Optional[Callable[[str], None]] = None) -> RawLog:
    """Parse .xes/.xes.gz dengan pm4py.read_xes tanpa validasi atribut (itu tugas mapping).

    Melempar LogValidationError untuk file tidak ada, ekstensi salah, XES rusak, atau log kosong.
    """
    _check_path(path)
    import pm4py

    _report(progress, f"Membaca {os.path.basename(path)} dengan PM4Py (log besar bisa memakan beberapa menit)...")
    t0 = time.perf_counter()
    try:
        df = pm4py.read_xes(path)
        if not isinstance(df, pd.DataFrame):
            df = pm4py.convert_to_dataframe(df)
    except Exception as exc:  # file rusak / bukan XES valid
        raise LogValidationError(f"PM4Py gagal membaca file sebagai XES: {exc}") from exc
    if df is None or len(df) == 0 or len(df.columns) == 0:
        raise LogValidationError("Event log kosong (tidak ada event) atau bukan event log XES.")
    raw = RawLog(df=df, path=os.path.abspath(path), parse_seconds=time.perf_counter() - t0)
    t1 = time.perf_counter()
    try:
        raw.log_attributes = read_log_attributes(path)
    except Exception as exc:  # atribut log hanya info tambahan; impor tetap jalan
        raw.log_attr_warning = f"Atribut log tidak bisa dibaca ({type(exc).__name__}: {exc}); diabaikan."
    raw.log_attr_seconds = time.perf_counter() - t1
    _report(progress, f"Parse selesai: {fmt_int(len(df))} baris, {fmt_int(len(df.columns))} kolom "
                      f"({fmt_seconds(raw.parse_seconds)}).")
    return raw

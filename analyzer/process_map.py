"""Process Map (directly-follows graph): angka dari PM4Py, slider Aktivitas & Path. Tanpa Qt.

Peta BUKAN model formal; tidak dipakai discovery/evaluasi. Slider tidak mengubah log aktif.

Alur: compute_map(log aktif, k) -> MapData  (mahal; cache per (revision, k) di GUI)
      apply_paths(MapData, pct)  -> MapView  (murah; slider Path)

- Slider Aktivitas (hibrida): simpan k aktivitas teratas, PROYEKSIKAN log (logika Attribute
  keep selected), lalu hitung ulang semua angka. Path yang melewati aktivitas tersembunyi
  digabung; durasi edge = waktu antar-aktivitas yang tampil.
- Slider Path: PM4Py filter_dfg_on_paths_percentage atas DFG hasil proyeksi.
- Persen di modul ini berupa pecahan 0..1.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

import pandas as pd
import pm4py
from pm4py.algo.discovery.dfg.adapters.pandas import df_statistics
from pm4py.algo.filtering.dfg import dfg_filtering

from .discovery import EmptyLogError, pm4py_input
from .filters import AttributeFilter
from .loader import ACT_COL, CASE_COL

PERF_KEYS = ("mean", "median", "max", "min", "sum")   # detik; "stdev" PM4Py tidak dipakai
EMPTY_MAP_MESSAGE = "Log aktif tidak berisi case, jadi Process Map tidak dibuat."


def _frozen(d: dict) -> Mapping:
    return MappingProxyType(dict(d))


@dataclass(frozen=True)
class MapData:
    """Angka peta untuk k aktivitas teratas (sebelum slider Path)."""
    revision: int | None
    k: int
    n_activities_total: int
    activities: tuple                  # tampil, urutan ranking
    node_freq: Mapping                 # aktivitas -> jumlah event
    node_case_freq: Mapping            # aktivitas -> jumlah case
    edge_freq: Mapping                 # (a, b) -> frekuensi absolut
    edge_case_freq: Mapping            # (a, b) -> jumlah case
    edge_perf: Mapping                 # (a, b) -> {mean, median, max, min, sum} detik
    start: Mapping                     # aktivitas -> jumlah case (absolut = case)
    end: Mapping
    n_cases: int                       # log aktif
    n_events: int
    n_events_projected: int
    cases_without_visible: int         # case yang semua aktivitasnya tersembunyi
    timings: Mapping                   # detik per langkah

    @property
    def n_paths(self) -> int:
        """Edge antar-aktivitas + edge start + edge end (basis persen PM4Py)."""
        return len(self.edge_freq) + len(self.start) + len(self.end)


@dataclass(frozen=True)
class MapView:
    """Peta yang ditampilkan: MapData setelah slider Path."""
    data: MapData
    paths_pct: float
    activities: tuple
    node_freq: Mapping
    node_case_freq: Mapping
    edge_freq: Mapping
    edge_case_freq: Mapping
    edge_perf: Mapping
    start: Mapping
    end: Mapping

    @property
    def n_paths(self) -> int:
        return len(self.edge_freq) + len(self.start) + len(self.end)


def _check_pct(pct: float) -> None:
    if not 0.0 <= pct <= 1.0:
        raise ValueError(f"Persen slider harus 0..1, bukan {pct!r}")


def activity_ranking(df: pd.DataFrame) -> tuple:
    """((aktivitas, jumlah event), ...) dengan urutan PERSIS filter_dfg_on_activities_percentage.

    Frekuensi menurun; karena reverse=True, tie-break nama juga MENURUN (Z sebelum A).
    """
    if not len(df):
        raise EmptyLogError(EMPTY_MAP_MESSAGE)
    counts = pm4py.get_event_attribute_values(pm4py_input(df), ACT_COL)
    return tuple((a, int(c)) for a, c in sorted(counts.items(), key=lambda x: (x[1], x[0]), reverse=True))


def activities_k(n: int, pct: float) -> int:
    """Jumlah aktivitas yang tampil, rumus PM4Py: ceil((n - 1) * p) + 1."""
    _check_pct(pct)
    if n < 1:
        raise ValueError("Tidak ada aktivitas.")
    return math.ceil((n - 1) * pct) + 1


def compute_map(df: pd.DataFrame, k: int, *, revision: int | None = None,
                ranking: tuple | None = None) -> MapData:
    """Hitung angka peta untuk k aktivitas teratas dari log aktif `df` (tidak diubah).

    `ranking` = activity_ranking(df) yang sudah dihitung (opsional). 0 case -> EmptyLogError
    tanpa memanggil PM4Py.
    """
    if not len(df):
        raise EmptyLogError(EMPTY_MAP_MESSAGE)
    timings: dict = {}

    def timed(name, func):
        t0 = time.perf_counter()
        result = func()
        timings[name] = time.perf_counter() - t0
        return result

    if ranking is None:
        ranking = timed("ranking", lambda: activity_ranking(df))
    if not 1 <= k <= len(ranking):
        raise ValueError(f"k harus 1..{len(ranking)}, bukan {k}")
    keep = tuple(a for a, _ in ranking[:k])
    projected = timed("projection", lambda: AttributeFilter(
        mode="keep_selected", column=ACT_COL, values=keep).apply(pm4py_input(df)))

    # setiap fungsi PM4Py menerima proyeksi BARU (beberapa menambah kolom ke inputnya)
    dfg, start, end = timed("dfg", lambda: pm4py.discover_dfg(pm4py_input(projected)))
    perf = timed("performance", lambda: pm4py.discover_performance_dfg(
        pm4py_input(projected), perf_aggregation_key="all"))[0]
    node = timed("node_freq", lambda: pm4py.get_event_attribute_values(pm4py_input(projected), ACT_COL))
    node_case = timed("node_case_freq", lambda: pm4py.get_event_attribute_values(
        pm4py_input(projected), ACT_COL, count_once_per_case=True))
    edge_case = timed("edge_case_freq", lambda: df_statistics.get_dfg_graph(
        pm4py_input(projected), measure="frequency", keep_once_per_case=True))

    def ints(d):
        return _frozen({key: int(v) for key, v in d.items()})

    n_cases = int(df[CASE_COL].nunique())
    return MapData(
        revision=revision, k=k, n_activities_total=len(ranking), activities=keep,
        node_freq=ints(node), node_case_freq=ints(node_case),
        edge_freq=ints(dfg), edge_case_freq=ints(edge_case),
        edge_perf=_frozen({e: _frozen({m: float(v[m]) for m in PERF_KEYS}) for e, v in perf.items()}),
        start=ints(start), end=ints(end),
        n_cases=n_cases, n_events=len(df), n_events_projected=len(projected),
        cases_without_visible=n_cases - int(projected[CASE_COL].nunique()),
        timings=_frozen(timings))


def apply_paths(data: MapData, pct: float) -> MapView:
    """Slider Path: filter_dfg_on_paths_percentage (dasar: frekuensi absolut), tanpa hitung ulang.

    Aktivitas yang kehilangan semua edge boleh ikut hilang (perilaku PM4Py).
    """
    _check_pct(pct)
    dfg, start, end, counts = dfg_filtering.filter_dfg_on_paths_percentage(
        dict(data.edge_freq), dict(data.start), dict(data.end), dict(data.node_freq), pct,
        keep_all_activities=False)
    activities = tuple(a for a in data.activities if a in counts)
    return MapView(
        data=data, paths_pct=pct, activities=activities,
        node_freq=_frozen({a: data.node_freq[a] for a in activities}),
        node_case_freq=_frozen({a: data.node_case_freq[a] for a in activities}),
        edge_freq=_frozen(dfg),
        edge_case_freq=_frozen({e: data.edge_case_freq[e] for e in dfg}),
        edge_perf=_frozen({e: data.edge_perf[e] for e in dfg}),
        start=_frozen(start), end=_frozen(end))

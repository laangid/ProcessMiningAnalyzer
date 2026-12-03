"""Process Map (directly-follows graph): angka dari PM4Py, slider Aktivitas & Path. Tanpa Qt.

Peta BUKAN model formal; tidak dipakai discovery/evaluasi. Slider tidak mengubah log aktif.

Alur: compute_map(log aktif, k) -> MapData  (mahal; cache per (revision, k) di GUI)
      apply_paths(MapData, pct)  -> MapView  (murah; slider Path)

- Slider Aktivitas (hibrida): simpan k aktivitas teratas, PROYEKSIKAN log (logika Attribute
  keep selected), lalu hitung ulang semua angka. Path yang melewati aktivitas tersembunyi
  digabung; durasi edge = waktu antar-aktivitas yang tampil.
- Slider Path: PM4Py filter_dfg_on_paths_percentage atas DFG hasil proyeksi.
- render_map_dot membuat DOT sendiri (bukan visualizer DFG PM4Py); gambar lewat
  petri_render.render_dot.
- Persen di modul ini berupa pecahan 0..1.
"""

from __future__ import annotations

import math
import os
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
from .formatting import fmt_duration_auto, fmt_int
from .loader import ACT_COL, CASE_COL

PERF_KEYS = ("mean", "median", "max", "min", "sum")   # detik; "stdev" PM4Py tidak dipakai
EMPTY_MAP_MESSAGE = "Log aktif tidak berisi case, jadi Process Map tidak dibuat."

# metrik -> (jenis, label tampilan); jenis "perf" memakai kunci PERF_KEYS
METRICS = {
    "frequency": ("freq", "Frekuensi absolut"),
    "case": ("freq", "Frekuensi case"),
    "mean": ("perf", "Durasi mean"),
    "median": ("perf", "Durasi median"),
    "total": ("perf", "Durasi total"),
    "min": ("perf", "Durasi min"),
    "max": ("perf", "Durasi max"),
}
_PERF_FIELD = {"mean": "mean", "median": "median", "total": "sum", "min": "min", "max": "max"}
PERF_NOTE = "log satu timestamp per event → durasi aktivitas tidak tersedia"

# 5 tingkat (skala log); teks selalu ada, warna hanya penguat
NODE_FILLS = ("#E8F1FB", "#C3DAF3", "#8DB9E6", "#3F7FC1", "#1D4F87")
WHITE_TEXT_FROM = 3
PERF_EDGE_COLORS = ("#C9928C", "#D8736A", "#C9564D", "#A93A33", "#7E1F1A")
FREQ_EDGE_COLOR = "#5B6B7F"
ENDPOINT_COLOR = "#7A7A7A"
PEN_MIN, PEN_MAX = 1.0, 6.0
EDGE_LABEL_PAD = "   "           # jarak supaya garis tebal tidak menutupi angka pertama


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


def default_map_filename(log_filename: str | None, metric: str, activities_pct: float,
                         paths_pct: float, ext: str) -> str:
    """'sepsis_cases.xes.gz', 'median', 0.5, 0.2, 'svg' -> 'sepsis_cases_map_median_a50_p20.svg'."""
    stem = os.path.basename(log_filename or "log")
    for suffix in (".gz", ".xes"):
        if stem.lower().endswith(suffix):
            stem = stem[: -len(suffix)]
    return f"{stem}_map_{metric}_a{activities_pct * 100:g}_p{paths_pct * 100:g}.{ext}"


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


# ==================================================================== DOT
def metric_value(view: MapView, edge: tuple, metric: str):
    """Nilai metrik untuk satu edge antar-aktivitas (frekuensi: int; performa: detik)."""
    if metric == "frequency":
        return view.edge_freq[edge]
    if metric == "case":
        return view.edge_case_freq[edge]
    return view.edge_perf[edge][_PERF_FIELD[metric]]


def _fraction(value: float, lo: float, hi: float) -> float:
    """Posisi value di [lo, hi] pada skala log1p, 0..1; semua sama -> 0,5."""
    a, b, x = (math.log1p(max(v, 0.0)) for v in (lo, hi, value))
    return 0.5 if b <= a else min(max((x - a) / (b - a), 0.0), 1.0)


def _level(frac: float) -> int:
    return min(int(frac * len(NODE_FILLS)), len(NODE_FILLS) - 1)


def _dot_str(lines, backslashes: int) -> str:
    """Isi string DOT berkutip dari beberapa baris teks apa adanya.

    Graphviz memproses backslash berbeda untuk label (perlu 2) dan tooltip (perlu 4) supaya
    nama seperti 'a\\N' tampil persis; '&' ditulis '&amp;' agar '&lt;' tidak dibaca entity.
    """
    out = []
    for text in lines:
        for part in str(text).splitlines() or [""]:
            part = "".join(c if c >= " " else " " for c in part)
            part = part.replace("\\", "\\" * backslashes).replace("&", "&amp;").replace('"', '\\"')
            out.append(part)
    return "\\n".join(out)


def _label(*lines) -> str:
    return _dot_str(lines, 2)


def _tip(*lines) -> str:
    return _dot_str(lines, 4)


def _edge_tooltip(view: MapView, edge: tuple) -> str:
    perf = view.edge_perf[edge]
    return _tip(f"{edge[0]} → {edge[1]}",
                f"Frekuensi absolut: {fmt_int(view.edge_freq[edge])}",
                f"Frekuensi case: {fmt_int(view.edge_case_freq[edge])}",
                *(f"{METRICS[m][1]}: {fmt_duration_auto(perf[f])}" for m, f in _PERF_FIELD.items()))


def render_map_dot(view: MapView, metric: str = "frequency") -> str:
    """DOT peta untuk satu metrik. Deterministik: hanya struktur dan angka yang ditampilkan.

    ID node: a<peringkat aktivitas>, 'start', 'end'. Layout atas ke bawah.
    """
    if metric not in METRICS:
        raise ValueError(f"Metrik tidak dikenal: {metric!r}")
    is_perf = METRICS[metric][0] == "perf"
    rank = {a: i for i, a in enumerate(view.data.activities)}
    node_values = view.node_case_freq if metric == "case" else view.node_freq
    n_lo, n_hi = (min(node_values.values()), max(node_values.values())) if node_values else (0, 0)

    lines = ["digraph process_map {",
             '  graph [rankdir=TB, bgcolor="white", nodesep=0.35, ranksep=0.45, fontname="Arial", fontsize=11'
             + (f', label="{_label(PERF_NOTE)}", labelloc=b' if is_perf else "") + "];",
             '  node [shape=box, style="rounded,filled", fontname="Arial", fontsize=12, color="#4A5A70"];',
             '  edge [fontname="Arial", fontsize=10, arrowsize=0.7];']
    for name, text, ends in (("start", "Start", view.start), ("end", "End", view.end)):
        tip = _tip(f"{text}: {fmt_int(sum(ends.values()))} case")
        lines.append(f'  {name} [label="{text}", shape=circle, style="dashed", color="{ENDPOINT_COLOR}", '
                     f'tooltip="{tip}"];')
    for act in sorted(view.activities, key=rank.__getitem__):
        value = node_values[act]
        level = _level(_fraction(value, n_lo, n_hi))
        font = "white" if level >= WHITE_TEXT_FROM else "black"
        tip = [act, f"Frekuensi absolut: {fmt_int(view.node_freq[act])}",
               f"Frekuensi case: {fmt_int(view.node_case_freq[act])}"]
        if is_perf:
            tip.append(PERF_NOTE)
        lines.append(f'  a{rank[act]} [label="{_label(act, fmt_int(value))}", fillcolor="{NODE_FILLS[level]}", '
                     f'fontcolor="{font}", tooltip="{_tip(*tip)}"];')

    values = {e: metric_value(view, e, metric) for e in view.edge_freq}
    # edge start/end ikut skala yang sama hanya pada metrik frekuensi (tidak punya durasi)
    scale = list(values.values()) + ([] if is_perf else list(view.start.values()) + list(view.end.values()))
    lo, hi = (min(scale), max(scale)) if scale else (0, 0)

    for edge in sorted(values, key=lambda e: (rank[e[0]], rank[e[1]])):
        frac = _fraction(values[edge], lo, hi)
        color = PERF_EDGE_COLORS[_level(frac)] if is_perf else FREQ_EDGE_COLOR
        text = fmt_duration_auto(values[edge]) if is_perf else fmt_int(values[edge])
        tip = _edge_tooltip(view, edge)
        lines.append(f'  a{rank[edge[0]]} -> a{rank[edge[1]]} [label="{_label(EDGE_LABEL_PAD + text)}", '
                     f'penwidth={PEN_MIN + (PEN_MAX - PEN_MIN) * frac:.1f}, color="{color}", '
                     f'tooltip="{tip}", labeltooltip="{tip}"];')

    endpoint_edges = ([("start", f"a{rank[a]}", "Start", a, n) for a, n in
                       sorted(view.start.items(), key=lambda x: rank[x[0]])]
                      + [(f"a{rank[a]}", "end", a, "End", n) for a, n in
                         sorted(view.end.items(), key=lambda x: rank[x[0]])])
    for source, target, from_text, to_text, count in endpoint_edges:
        width = PEN_MIN if is_perf else PEN_MIN + (PEN_MAX - PEN_MIN) * _fraction(count, lo, hi)
        label = "" if is_perf else f'label="{_label(EDGE_LABEL_PAD + fmt_int(count))}", '
        tip = _tip(f"{from_text} → {to_text}", f"{fmt_int(count)} case")
        lines.append(f'  {source} -> {target} [{label}style=dashed, penwidth={width:.1f}, '
                     f'color="{ENDPOINT_COLOR}", tooltip="{tip}", labeltooltip="{tip}"];')
    lines.append("}")
    return "\n".join(lines) + "\n"

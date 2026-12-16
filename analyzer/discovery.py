"""Process discovery (Alpha, Heuristics, Inductive Miner) atas log aktif, tanpa GUI.

- pm4py_input(df)   : proyeksi 3 kolom standar log aktif untuk fungsi PM4Py. Beberapa fungsi
                      PM4Py menambah kolom ke DataFrame yang dioper (mis. discover_petri_net_alpha
                      dan discover_dfg menambah `start_timestamp`), jadi PM4Py tidak pernah
                      menerima log aktif itu sendiri. Dipakai juga oleh evaluasi (sesi C).
- discover(...)     : jalankan satu algoritma -> DiscoveryResult (net, im, fm + RunRecord).
- structure_signature(net, im, fm) : tanda tangan struktur untuk test/verifikasi (jumlah,
                      label, token im/fm, hash Weisfeiler-Lehman) tanpa nama place/transition.

Fungsi discovery PM4Py dipanggil dengan parameter default (IM: noise_threshold=0.0 eksplisit).
Hasil (net, im, fm) dipakai apa adanya: tanpa reduksi atau "perbaikan" model.
"""

from __future__ import annotations

import inspect
import json
import os
import time
import warnings
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Callable

import networkx as nx
import pandas as pd
import pm4py

from .filters import stack_to_dict
from .loader import ACT_COL, CASE_COL, TIME_COL

PM4PY_COLS = (CASE_COL, ACT_COL, TIME_COL)
WL_ITERATIONS = 8
WL_WARNING_RE = r"The hashes produced for directed graphs changed"
EMPTY_MARKING_TEXT = "(kosong)"


class EmptyLogError(Exception):
    """Log aktif tidak berisi case: discovery tidak dijalankan (PM4Py tetap menghasilkan 'model')."""


# ==================================================================== input PM4Py
def pm4py_input(df: pd.DataFrame) -> pd.DataFrame:
    """Proyeksi kolom standar (case, activity, timestamp) dari log aktif untuk fungsi PM4Py.

    DataFrame lokal per panggilan: urutan baris dan indeks sama dengan log aktif (yang sudah
    stable-sorted). Dengan Copy-on-Write pandas, kolom yang ditambahkan/diubah PM4Py pada
    proyeksi tidak menyentuh log aktif.
    """
    missing = [c for c in PM4PY_COLS if c not in df.columns]
    if missing:
        raise ValueError("Kolom standar tidak ada di log aktif: " + ", ".join(missing))
    return df[list(PM4PY_COLS)]


# ==================================================================== algoritma
def _alpha(log: pd.DataFrame):
    return pm4py.discover_petri_net_alpha(log)


def _heuristics(log: pd.DataFrame):
    return pm4py.discover_petri_net_heuristics(log)


def _inductive(log: pd.DataFrame):
    return pm4py.discover_petri_net_inductive(log, noise_threshold=0.0)


@dataclass(frozen=True)
class Algorithm:
    key: str
    label: str
    function: str              # nama fungsi PM4Py yang dipanggil
    parameters: dict           # parameter yang ditulis eksplisit (kosong = semua default)
    run: Callable = field(repr=False, compare=False)
    report_defaults: bool = False   # tampilkan nilai default numerik PM4Py di teks parameter

    def pm4py_defaults(self) -> dict:
        """Parameter bernilai default float, dibaca dari signature PM4Py; {} bila tidak terbaca."""
        if not self.report_defaults:
            return {}
        try:
            signature = inspect.signature(getattr(pm4py, self.function.rsplit(".", 1)[-1]))
            return {n: p.default for n, p in signature.parameters.items() if isinstance(p.default, float)}
        except Exception:   # hanya keterangan tampilan: gagal membaca tidak boleh menggagalkan run
            return {}

    def params_text(self) -> str:
        if not self.parameters:
            defaults = self.pm4py_defaults()
            if not defaults:
                return "default"
            return "default (" + ", ".join(f"{k} = {v}" for k, v in defaults.items()) + ")"
        return ", ".join(f"{k} = {v}" for k, v in self.parameters.items())


ALGORITHMS = {
    "alpha": Algorithm("alpha", "Alpha Miner", "pm4py.discover_petri_net_alpha", {}, _alpha),
    "heuristics": Algorithm("heuristics", "Heuristics Miner", "pm4py.discover_petri_net_heuristics",
                            {}, _heuristics, report_defaults=True),
    "inductive": Algorithm("inductive", "Inductive Miner", "pm4py.discover_petri_net_inductive",
                           {"noise_threshold": 0.0}, _inductive),
}


def get_algorithm(key: str) -> Algorithm:
    try:
        return ALGORITHMS[key]
    except KeyError:
        raise ValueError(f"Algoritma tidak dikenal: {key!r} (pilihan: {', '.join(ALGORITHMS)})") from None


# ==================================================================== ringkasan net
@dataclass(frozen=True)
class NetCounts:
    places: int
    transitions: int
    labeled_transitions: int
    silent_transitions: int
    arcs: int
    transitions_without_input: int
    transitions_without_output: int


def net_counts(net) -> NetCounts:
    trans = list(net.transitions)
    silent = sum(1 for t in trans if t.label is None)
    return NetCounts(
        places=len(net.places), transitions=len(trans), labeled_transitions=len(trans) - silent,
        silent_transitions=silent, arcs=len(net.arcs),
        transitions_without_input=sum(1 for t in trans if not t.in_arcs),
        transitions_without_output=sum(1 for t in trans if not t.out_arcs),
    )


def marking_text(marking) -> str:
    """Marking sebagai teks 'nama_place: token', urut nama place, dipisah ', '."""
    if not marking:
        return EMPTY_MARKING_TEXT
    items = sorted((str(p.name), int(n)) for p, n in marking.items())
    return ", ".join(f"{name}: {n}" for name, n in items)


# ==================================================================== tanda tangan struktur
@dataclass(frozen=True)
class StructureSignature:
    places: int
    transitions: int
    arcs: int
    labels: tuple          # label transition berlabel, terurut (dengan duplikat)
    silent: int
    im_tokens: tuple       # token per place bertanda di initial marking, terurut
    fm_tokens: tuple
    wl_hash: str

    def to_dict(self) -> dict:
        return {"places": self.places, "transitions": self.transitions, "arcs": self.arcs,
                "labels": list(self.labels), "silent_transitions": self.silent,
                "initial_marking_tokens": list(self.im_tokens), "final_marking_tokens": list(self.fm_tokens),
                "wl_hash": self.wl_hash}

    def text(self) -> str:
        return (f"places={self.places} transitions={self.transitions} (silent={self.silent}) arcs={self.arcs} "
                f"im={list(self.im_tokens)} fm={list(self.fm_tokens)} wl={self.wl_hash}")


def net_graph(net, im, fm) -> nx.DiGraph:
    """Graf net untuk hash WL. Atribut node dari jenis + label/token, bukan nama place/transition."""
    g = nx.DiGraph()
    key = {}
    for i, p in enumerate(net.places):
        key[p] = ("p", i)
        g.add_node(key[p], wl=f"P|im={int(im.get(p, 0))}|fm={int(fm.get(p, 0))}")
    for i, t in enumerate(net.transitions):
        key[t] = ("t", i)
        # json.dumps: ASCII-aman (hash WL networkx meng-encode ASCII) dan label "tau" tidak bentrok
        g.add_node(key[t], wl="T|<silent>" if t.label is None else "T|" + json.dumps(str(t.label)))
    for a in net.arcs:
        g.add_edge(key[a.source], key[a.target], w=f"w={a.weight}")
    return g


def wl_graph_hash(net, im, fm) -> str:
    """Hash Weisfeiler-Lehman graf net. Hanya peringatan networkx >= 3.5 tentang perubahan hash
    graf berarah yang dibungkam (kosmetik terminal); nilainya tidak berubah."""
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message=WL_WARNING_RE, category=UserWarning)
        return nx.weisfeiler_lehman_graph_hash(net_graph(net, im, fm), node_attr="wl", edge_attr="w",
                                               iterations=WL_ITERATIONS)


def structure_signature(net, im, fm) -> StructureSignature:
    labels = tuple(sorted(str(t.label) for t in net.transitions if t.label is not None))
    return StructureSignature(
        places=len(net.places), transitions=len(net.transitions), arcs=len(net.arcs), labels=labels,
        silent=sum(1 for t in net.transitions if t.label is None),
        im_tokens=tuple(sorted(int(n) for n in im.values())), fm_tokens=tuple(sorted(int(n) for n in fm.values())),
        wl_hash=wl_graph_hash(net, im, fm),
    )


# ==================================================================== hasil run
@dataclass(frozen=True)
class RunRecord:
    algorithm: str
    algorithm_label: str
    pm4py_function: str
    parameters: dict
    pm4py_version: str
    source_name: str | None        # nama file log, tanpa path
    cases: int
    events: int
    filter_stack: dict             # format ProcessMiningAnalyzer.filter_stack v1
    revision: int | None
    started_at: datetime           # waktu run (UTC)
    preparation_s: float
    discovery_s: float             # hanya panggilan fungsi discovery PM4Py
    counts: NetCounts
    initial_marking: str
    final_marking: str
    signature: StructureSignature
    render_s: float | None = None  # diisi setelah render berhasil

    def params_text(self) -> str:
        return get_algorithm(self.algorithm).params_text()

    def started_at_text(self) -> str:
        """ISO 8601 UTC, milidetik (mis. 2026-12-03T10:15:02.123Z)."""
        return self.started_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + \
            f"{self.started_at.microsecond // 1000:03d}Z"


@dataclass
class DiscoveryResult:
    net: object
    im: object
    fm: object
    record: RunRecord
    dot: str | None = None         # DOT source visualizer PM4Py (dasar tampilan & ekspor gambar)
    svg: bytes | None = None
    render_error: str | None = None

    def with_render_time(self, seconds: float | None) -> None:
        self.record = replace(self.record, render_s=seconds)


def discover(df: pd.DataFrame, algorithm: str, *, source_name: str | None = None, filters=(),
             revision: int | None = None) -> DiscoveryResult:
    """Jalankan discovery `algorithm` ('alpha' / 'heuristics' / 'inductive') atas log aktif `df`.

    Log aktif tidak diubah (PM4Py menerima pm4py_input(df)). 0 case -> EmptyLogError,
    PM4Py tidak dipanggil.
    """
    alg = get_algorithm(algorithm)
    started = datetime.now(timezone.utc)
    t0 = time.perf_counter()
    log = pm4py_input(df)
    n_cases = int(log[CASE_COL].nunique())
    if n_cases == 0:
        raise EmptyLogError("Log aktif berisi 0 case; discovery tidak dijalankan.")
    stack = stack_to_dict(filters)
    t1 = time.perf_counter()
    net, im, fm = alg.run(log)
    t2 = time.perf_counter()
    record = RunRecord(
        algorithm=alg.key, algorithm_label=alg.label, pm4py_function=alg.function,
        parameters=dict(alg.parameters), pm4py_version=pm4py.__version__,
        source_name=os.path.basename(source_name) if source_name else None,
        cases=n_cases, events=int(len(log)), filter_stack=stack, revision=revision, started_at=started,
        preparation_s=t1 - t0, discovery_s=t2 - t1, counts=net_counts(net),
        initial_marking=marking_text(im), final_marking=marking_text(fm),
        signature=structure_signature(net, im, fm),
    )
    return DiscoveryResult(net=net, im=im, fm=fm, record=record)

"""Discovery headless: analyzer/discovery.py (Alpha Miner & Inductive Miner)."""

from __future__ import annotations

import warnings
from datetime import timezone

import pandas as pd
import pm4py
import pytest

from analyzer import discovery
from analyzer.discovery import (ALGORITHMS, EmptyLogError, discover, marking_text, pm4py_input,
                                structure_signature)
from analyzer.filters import AttributeFilter, apply_stack, stack_to_dict
from analyzer.loader import ACT_COL, CASE_COL, TIME_COL
from tests.discovery_fixtures import log_from_rows, log_from_traces, parallel_bc_log, tied_order_log, T0, H
from tests.filter_fixtures import fixture_log, random_log

ALGOS = ("alpha", "heuristics", "inductive")
DIRECT = {
    "alpha": lambda log: pm4py.discover_petri_net_alpha(log),
    "heuristics": lambda log: pm4py.discover_petri_net_heuristics(log),
    "inductive": lambda log: pm4py.discover_petri_net_inductive(log, noise_threshold=0.0),
}


@pytest.fixture(autouse=True)
def _quiet():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        yield


def _by_label(net, label):
    return next(t for t in net.transitions if t.label == label)


# ==================================================================== hitungan tangan
def test_alpha_parallel_bc_by_hand():
    r = discover(parallel_bc_log(), "alpha")
    c = r.record.counts
    # start→a, a→p(a,b), a→p(a,c), p(a,b)→b, p(a,c)→c, b→end, c→end
    assert (c.places, c.transitions, c.labeled_transitions, c.silent_transitions, c.arcs) == (4, 3, 3, 0, 7)
    assert (c.transitions_without_input, c.transitions_without_output) == (0, 0)
    assert r.record.initial_marking == "start: 1"
    assert r.record.final_marking == "end: 1"
    a, b, cc = (_by_label(r.net, x) for x in "abc")
    b_in = {arc.source for arc in b.in_arcs}
    c_in = {arc.source for arc in cc.in_arcs}
    a_out = {arc.target for arc in a.out_arcs}
    # b ‖ c: masing-masing punya place masuk sendiri, keduanya diisi oleh a (AND-split)
    assert len(b_in) == 1 and len(c_in) == 1 and b_in != c_in
    assert b_in | c_in == a_out
    # b dan c sama-sama menuju place akhir
    end = next(p for p in r.net.places if p.name == "end")
    assert {arc.source for arc in end.in_arcs} == {b, cc}


def test_inductive_parallel_bc_by_hand():
    r = discover(parallel_bc_log(), "inductive")
    c = r.record.counts
    assert (c.places, c.transitions, c.labeled_transitions, c.silent_transitions, c.arcs) == (6, 4, 3, 1, 10)
    assert r.record.signature.labels == ("a", "b", "c")
    assert r.record.initial_marking == "source: 1"
    assert r.record.final_marking == "sink: 1"
    a, b, cc = (_by_label(r.net, x) for x in "abc")
    assert len(a.out_arcs) == 2                         # a memulai blok paralel b ‖ c
    tau = next(t for t in r.net.transitions if t.label is None)
    assert len(tau.in_arcs) == 2                        # τ menyatukan cabang b dan c
    assert {arc.target.name for arc in tau.out_arcs} == {"sink"}
    assert {arc.source for p in (arc.source for arc in tau.in_arcs) for arc in p.in_arcs} == {b, cc}


def test_same_labels_both_algorithms():
    sig = {a: discover(parallel_bc_log(), a).record.signature for a in ALGOS}
    assert sig["alpha"].labels == sig["inductive"].labels == ("a", "b", "c")


# ==================================================================== urutan event
def test_projection_keeps_order_and_index():
    df = tied_order_log()
    df.index = range(100, 100 + len(df))[::-1]          # indeks tidak monoton, seperti log hasil filter
    proj = pm4py_input(df)
    assert list(proj.columns) == [CASE_COL, ACT_COL, TIME_COL]
    assert proj.index.equals(df.index)
    assert proj[ACT_COL].tolist() == df[ACT_COL].tolist()


@pytest.mark.parametrize("shuffle_index", [False, True])
def test_tied_timestamps_follow_active_log_order(shuffle_index):
    df = tied_order_log()
    if shuffle_index:
        df.index = [7, 3, 11, 0, 5, 2][: len(df)]
    assert df.groupby(CASE_COL, sort=True)[ACT_COL].agg(tuple).to_dict() == {
        "c1": ("z", "m", "a"), "c2": ("b", "a", "c")}
    variants = pm4py.get_variants(pm4py_input(df))
    assert set(variants) == {("z", "m", "a"), ("b", "a", "c")}
    dfg, starts, ends = pm4py.discover_dfg(pm4py_input(df))
    assert set(dfg) == {("z", "m"), ("m", "a"), ("b", "a"), ("a", "c")}
    assert dict(starts) == {"z": 1, "b": 1}
    assert dict(ends) == {"a": 1, "c": 1}


def test_tied_timestamps_reach_discovered_model():
    r = discover(tied_order_log(), "alpha")
    z = _by_label(r.net, "z")
    start = next(p for p in r.net.places if p.name == "start")
    assert {arc.target.label for arc in start.out_arcs} == {"z", "b"}   # bukan "a" (urutan alfabet)
    assert z.out_arcs


# ==================================================================== log aktif tidak berubah
def _fixture_filters():
    # mandatory C [level case] + keep_selected complete [level event]: indeks log aktif berlubang
    return [AttributeFilter(mode="mandatory", column=ACT_COL, values=("C",)),
            AttributeFilter(mode="keep_selected", column="lifecycle:transition", values=("complete",))]


def _filtered_fixture():
    return apply_stack(fixture_log(), _fixture_filters()).df


@pytest.mark.parametrize("algorithm", ALGOS)
@pytest.mark.parametrize("make", [fixture_log, _filtered_fixture, tied_order_log])
def test_active_log_unchanged(algorithm, make):
    df = make()
    before = df.copy(deep=True)
    cols, dtypes, index = list(df.columns), df.dtypes.copy(), df.index.copy()
    discover(df, algorithm)
    assert list(df.columns) == cols
    pd.testing.assert_series_equal(df.dtypes, dtypes)
    assert df.index.equals(index)
    pd.testing.assert_frame_equal(df, before, check_exact=True)


# ==================================================================== pembanding PM4Py langsung
@pytest.mark.parametrize("algorithm", ALGOS)
@pytest.mark.parametrize("make", [fixture_log, parallel_bc_log, tied_order_log,
                                  lambda: random_log(1), lambda: random_log(7, n_cases=60)])
def test_matches_direct_pm4py_call(algorithm, make):
    df = make()
    ours = discover(df, algorithm).record.signature
    net, im, fm = DIRECT[algorithm](pm4py_input(df).copy())
    assert ours == structure_signature(net, im, fm)


# ==================================================================== kasus tepi
def test_empty_log_raises_without_calling_pm4py(monkeypatch):
    called = []
    monkeypatch.setattr(pm4py, "discover_petri_net_alpha", lambda *a, **k: called.append(1))
    monkeypatch.setattr(pm4py, "discover_petri_net_inductive", lambda *a, **k: called.append(1))
    empty = fixture_log().iloc[0:0]
    for algorithm in ALGOS:
        with pytest.raises(EmptyLogError):
            discover(empty, algorithm)
    assert called == []


@pytest.mark.parametrize("algorithm", ALGOS)
@pytest.mark.parametrize("traces", [{"c1": "abc"}, {"c1": "aaa", "c2": "a"}, {"c1": "a"}])
def test_single_case_or_single_activity(algorithm, traces):
    r = discover(log_from_traces(traces), algorithm)
    assert r.record.cases == len(traces)
    assert r.record.counts.transitions >= 1


def test_unknown_algorithm_and_missing_column():
    with pytest.raises(ValueError, match="tidak dikenal"):
        discover(parallel_bc_log(), "split")
    with pytest.raises(ValueError, match="time:timestamp"):
        pm4py_input(parallel_bc_log().drop(columns=[TIME_COL]))


# ==================================================================== catatan run
def test_run_record_fields():
    filters = _fixture_filters()
    active = apply_stack(fixture_log(), filters).df
    assert active[CASE_COL].nunique() == 4
    r = discover(active, "inductive", source_name=r"C:\data\sub\log.xes.gz", filters=filters, revision=5)
    rec = r.record
    assert rec.algorithm == "inductive" and rec.algorithm_label == "Inductive Miner"
    assert rec.pm4py_function == "pm4py.discover_petri_net_inductive"
    assert rec.parameters == {"noise_threshold": 0.0}
    assert rec.params_text() == "noise_threshold = 0.0"
    assert rec.pm4py_version == pm4py.__version__
    assert rec.source_name == "log.xes.gz"
    assert rec.cases == active[CASE_COL].nunique() and rec.events == len(active)
    assert rec.filter_stack == stack_to_dict(filters)
    assert rec.revision == 5
    assert rec.started_at.tzinfo == timezone.utc
    assert rec.started_at_text().endswith("Z") and len(rec.started_at_text()) == 24
    assert rec.preparation_s >= 0 and rec.discovery_s >= 0 and rec.render_s is None
    assert ALGORITHMS["alpha"].params_text() == "default"


def test_record_without_filters():
    rec = discover(parallel_bc_log(), "alpha").record
    assert rec.filter_stack == stack_to_dict([])
    assert rec.source_name is None and rec.revision is None


# ==================================================================== tanda tangan struktur
def test_marking_text_sorted_and_empty():
    r = discover(parallel_bc_log(), "inductive")
    assert marking_text(r.im) == "source: 1"
    assert marking_text(type(r.im)()) == discovery.EMPTY_MARKING_TEXT


def test_signature_ignores_names():
    r = discover(log_from_traces({"c1": "abcd", "c2": "acbd", "c3": "ad"}), "inductive")
    before = structure_signature(r.net, r.im, r.fm)
    for i, p in enumerate(r.net.places):
        p.name = f"renamed_{i}"
    for i, t in enumerate(r.net.transitions):
        t.name = f"tname_{i}"
    assert structure_signature(r.net, r.im, r.fm) == before


def test_signature_detects_structure_change():
    a = discover(log_from_traces({"c1": "abc", "c2": "acb"}), "inductive").record.signature
    b = discover(log_from_traces({"c1": "abc", "c2": "abc"}), "inductive").record.signature
    assert a.labels == b.labels
    assert a.wl_hash != b.wl_hash


def test_signature_non_ascii_and_tau_label():
    rows = [("c1", "Prüfung é", T0), ("c1", "tau", T0 + H), ("c2", "Prüfung é", T0)]
    for algorithm in ALGOS:
        sig = discover(log_from_rows(rows), algorithm).record.signature
        assert "Prüfung é" in sig.labels and "tau" in sig.labels
        assert len(sig.wl_hash) == 32


def test_heuristics_params_text_reads_pm4py_defaults():
    r = discover(parallel_bc_log(), "heuristics")
    assert r.record.parameters == {}
    defaults = ALGORITHMS["heuristics"].pm4py_defaults()
    assert set(defaults) == {"dependency_threshold", "and_threshold", "loop_two_threshold"}
    assert r.record.params_text() == "default (" + ", ".join(f"{k} = {v}" for k, v in defaults.items()) + ")"
    assert ALGORITHMS["alpha"].params_text() == "default"


def test_heuristics_params_text_when_signature_unreadable(monkeypatch):
    import analyzer.discovery as disc

    def boom(_obj):
        raise ValueError("signature tidak terbaca")

    monkeypatch.setattr(disc.inspect, "signature", boom)
    assert ALGORITHMS["heuristics"].pm4py_defaults() == {}
    assert ALGORITHMS["heuristics"].params_text() == "default"

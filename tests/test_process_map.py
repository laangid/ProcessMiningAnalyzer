"""Process Map headless: analyzer/process_map.py."""

from __future__ import annotations

import dataclasses
import html
import os
import re
import warnings

import pandas as pd
import pm4py
import pytest
from pandas.testing import assert_frame_equal
from pm4py.algo.discovery.dfg.adapters.pandas import df_statistics
from pm4py.algo.filtering.dfg import dfg_filtering

from analyzer import process_map as pm
from analyzer.discovery import EmptyLogError, pm4py_input
from analyzer.filters import AttributeFilter
from analyzer.formatting import fmt_duration_auto, fmt_int
from analyzer.loader import ACT_COL, CASE_COL
from analyzer.mapping import auto_mapping, normalize
from analyzer.petri_render import render_dot
from scripts import inspect_log
from tests.discovery_fixtures import H, T0, log_from_rows, log_from_traces, tied_order_log
from tests.filter_fixtures import random_log
from tests.synthetic_log import build_dataframe

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(autouse=True)
def _quiet():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        yield


def synthetic_log() -> pd.DataFrame:
    raw = build_dataframe()
    return normalize(raw, auto_mapping(raw.columns)).df


def skip_log() -> pd.DataFrame:
    """a(0h) b(1h) c(3h) dua case; a(0h) c(5h) satu case. b paling jarang."""
    rows = []
    for case in ("c1", "c2"):
        rows += [(case, "a", T0), (case, "b", T0 + H), (case, "c", T0 + 3 * H)]
    rows += [("c3", "a", T0), ("c3", "c", T0 + 5 * H)]
    return log_from_rows(rows)


def full_map(df, **kwargs) -> pm.MapData:
    return pm.compute_map(df, len(pm.activity_ranking(df)), **kwargs)


def assert_equals_pm4py(data: pm.MapData, log: pd.DataFrame) -> None:
    dfg, start, end = pm4py.discover_dfg(pm4py_input(log))
    assert (dict(data.edge_freq), dict(data.start), dict(data.end)) == (dict(dfg), dict(start), dict(end))
    perf = pm4py.discover_performance_dfg(pm4py_input(log), perf_aggregation_key="all")[0]
    assert set(data.edge_perf) == set(perf)
    for edge, values in data.edge_perf.items():
        assert dict(values) == {k: perf[edge][k] for k in pm.PERF_KEYS}
    assert dict(data.node_freq) == pm4py.get_event_attribute_values(pm4py_input(log), ACT_COL)
    assert dict(data.node_case_freq) == pm4py.get_event_attribute_values(
        pm4py_input(log), ACT_COL, count_once_per_case=True)
    assert dict(data.edge_case_freq) == df_statistics.get_dfg_graph(
        pm4py_input(log), measure="frequency", keep_once_per_case=True)


LOGS = {"synthetic": synthetic_log, "random": lambda: random_log(3), "tied": tied_order_log, "skip": skip_log}


# ==================================================================== angka
@pytest.mark.parametrize("name", LOGS)
def test_full_map_equals_pm4py(name):
    df = LOGS[name]()
    data = full_map(df)
    assert_equals_pm4py(data, df)
    assert data.cases_without_visible == 0
    assert data.n_events_projected == data.n_events == len(df)


@pytest.mark.parametrize("pct", [0.0, 0.25, 0.5, 0.75])
@pytest.mark.parametrize("name", LOGS)
def test_partial_map_equals_pm4py_on_isin_projection(name, pct):
    df = LOGS[name]()
    ranking = pm.activity_ranking(df)
    k = pm.activities_k(len(ranking), pct)
    data = pm.compute_map(df, k, ranking=ranking)
    expected = df[df[ACT_COL].isin([a for a, _ in ranking[:k]])]
    assert_equals_pm4py(data, expected)
    assert data.n_events_projected == len(expected)
    assert data.cases_without_visible == df[CASE_COL].nunique() - expected[CASE_COL].nunique()


def test_projection_filter_is_isin():
    for df in (synthetic_log(), tied_order_log()):
        keep = tuple(a for a, _ in pm.activity_ranking(df)[:2])
        got = AttributeFilter(mode="keep_selected", column=ACT_COL, values=keep).apply(pm4py_input(df))
        assert_frame_equal(got, pm4py_input(df)[df[ACT_COL].isin(keep)])


def test_hidden_activity_merges_path():
    df = skip_log()
    assert [a for a, _ in pm.activity_ranking(df)] == ["c", "a", "b"]
    data = pm.compute_map(df, 2)
    assert dict(data.edge_freq) == {("a", "c"): 3}
    assert data.edge_perf[("a", "c")]["mean"] == pytest.approx((3 + 3 + 5) / 3 * 3600)
    assert data.edge_perf[("a", "c")]["sum"] == 11 * 3600
    assert dict(data.edge_case_freq) == {("a", "c"): 3}
    assert data.cases_without_visible == 0


def test_cases_without_visible_activity():
    df = log_from_traces({"c1": "aab", "c2": "ab", "c3": "xy", "c4": "z"})
    data = pm.compute_map(df, 2)
    assert set(data.activities) == {"a", "b"}
    assert (data.n_cases, data.cases_without_visible) == (4, 2)


# ==================================================================== ranking
RANK_COUNTS = {"alpha": 5, "Zulu": 3, "beta": 3, "Alfa": 3, "delta": 1, "echo": 1}


def _ranking_log():
    rows = [(f"c{a}{i}", a, T0) for a, n in RANK_COUNTS.items() for i in range(n)]
    return log_from_rows(rows)


def test_ranking_locked_order():
    # frekuensi menurun, tie-break nama MENURUN (huruf kecil > huruf besar)
    assert [a for a, _ in pm.activity_ranking(_ranking_log())] == ["alpha", "beta", "Zulu", "Alfa", "echo", "delta"]


@pytest.mark.parametrize("pct", [i / 20 for i in range(21)])
def test_top_k_equals_pm4py_activity_filter(pct):
    # "bintang": semua aktivitas start & end, jadi cek konektivitas PM4Py tidak menahan apa pun
    ranking = pm.activity_ranking(_ranking_log())
    names = list(RANK_COUNTS)
    dfg = {(names[0], b): 1 for b in names[1:]}
    ends = {a: 1 for a in names}
    kept = dfg_filtering.filter_dfg_on_activities_percentage(dfg, dict(ends), dict(ends), dict(RANK_COUNTS), pct)[3]
    k = pm.activities_k(len(ranking), pct)
    assert set(kept) == {a for a, _ in ranking[:k]}


def test_activities_k_bounds():
    assert pm.activities_k(16, 0) == 1
    assert pm.activities_k(16, 0.5) == 9
    assert pm.activities_k(26, 0.25) == 8
    assert pm.activities_k(16, 1) == 16
    assert pm.activities_k(1, 0) == pm.activities_k(1, 1) == 1
    with pytest.raises(ValueError):
        pm.activities_k(5, 1.01)
    with pytest.raises(ValueError):
        pm.compute_map(skip_log(), 4)


# ==================================================================== slider Path
@pytest.mark.parametrize("pct", [0.0, 0.2, 0.25, 0.5, 0.75, 1.0])
@pytest.mark.parametrize("name", LOGS)
def test_paths_equals_pm4py(name, pct):
    data = full_map(LOGS[name]())
    view = pm.apply_paths(data, pct)
    dfg, start, end, counts = dfg_filtering.filter_dfg_on_paths_percentage(
        dict(data.edge_freq), dict(data.start), dict(data.end), dict(data.node_freq), pct,
        keep_all_activities=True)
    assert (dict(view.edge_freq), dict(view.start), dict(view.end)) == (dfg, start, end)
    assert set(view.activities) == set(counts)
    assert set(view.edge_case_freq) == set(view.edge_perf) == set(dfg)
    assert set(view.node_freq) == set(view.node_case_freq) == set(counts)
    assert all(a in counts and b in counts for a, b in dfg)
    assert set(start) <= set(counts) and set(end) <= set(counts)


@pytest.mark.parametrize("pct", [0.0, 0.2, 0.5, 1.0])
@pytest.mark.parametrize("name", LOGS)
def test_paths_keeps_all_activities(name, pct):
    """Slider Path hanya membuang edge; tiap aktivitas tetap terhubung start → end."""
    data = full_map(LOGS[name]())
    view = pm.apply_paths(data, pct)
    assert view.activities == data.activities
    assert dict(view.node_freq) == dict(data.node_freq)
    edges = list(view.edge_freq)
    for seeds, step in ((view.start, edges), (view.end, [(b, a) for a, b in edges])):
        seen = set(seeds)
        while True:
            new = {b for a, b in step if a in seen} - seen
            if not new:
                break
            seen |= new
        assert seen == set(data.activities)


def test_paths_does_not_change_data():
    data = full_map(synthetic_log())
    before = (dict(data.edge_freq), dict(data.start), dict(data.end), dict(data.node_freq))
    pm.apply_paths(data, 0)
    assert before == (dict(data.edge_freq), dict(data.start), dict(data.end), dict(data.node_freq))
    with pytest.raises(TypeError):
        data.edge_freq[("x", "y")] = 1
    with pytest.raises(dataclasses.FrozenInstanceError):
        data.k = 1


@pytest.mark.parametrize("traces, edges", [
    ({"c1": "aab", "c2": "a"}, {("a", "a"): 1}),     # hanya self-loop
    ({"c1": "ab", "c2": "a"}, {}),                   # tanpa edge antar-aktivitas
])
@pytest.mark.parametrize("pct", [0.0, 1.0])
def test_single_activity(traces, edges, pct):
    data = pm.compute_map(log_from_traces(traces), 1)
    assert dict(data.edge_freq) == edges
    view = pm.apply_paths(data, pct)
    assert view.activities == ("a",)
    assert dict(view.edge_freq) == edges
    assert view.start["a"] == 2
    assert view.n_paths == len(edges) + 2


# ==================================================================== log aktif & 0 case
@pytest.mark.parametrize("name", LOGS)
def test_active_log_unchanged(name):
    df = LOGS[name]()
    before = df.copy(deep=True)
    for k in (1, len(pm.activity_ranking(df))):
        pm.apply_paths(pm.compute_map(df, k), 0.5)
    assert_frame_equal(df, before)


def test_tied_timestamps_keep_log_order():
    data = full_map(tied_order_log())
    assert dict(data.edge_freq) == {("z", "m"): 1, ("m", "a"): 1, ("b", "a"): 1, ("a", "c"): 1}
    assert dict(data.start) == {"z": 1, "b": 1}


def test_empty_log_without_pm4py(monkeypatch):
    def boom(*args, **kwargs):
        raise AssertionError("PM4Py tidak boleh dipanggil")
    for name in ("discover_dfg", "discover_performance_dfg", "get_event_attribute_values"):
        monkeypatch.setattr(pm4py, name, boom)
    empty = synthetic_log().iloc[0:0]
    with pytest.raises(EmptyLogError, match="tidak berisi case"):
        pm.compute_map(empty, 1)
    with pytest.raises(EmptyLogError):
        pm.activity_ranking(empty)


def test_revision_and_timings():
    data = full_map(skip_log(), revision=7)
    assert data.revision == 7
    assert {"projection", "dfg", "performance", "node_freq", "node_case_freq", "edge_case_freq"} <= set(data.timings)


# ==================================================================== DOT
NODE_RE = re.compile(r'^  (a\d+) \[label="((?:[^"\\]|\\.)*)"', re.M)
EDGE_RE = re.compile(r'^  (a\d+|start) -> (a\d+|end) \[(?:label="((?:[^"\\]|\\.)*)", )?', re.M)


def parse_dot(dot: str):
    nodes = {i: label.split("\\n") for i, label in NODE_RE.findall(dot)}
    edges = {(s, t): label for s, t, label in EDGE_RE.findall(dot)}
    return nodes, edges


def svg_texts(dot: str) -> list:
    svg = render_dot(dot, "svg").decode("utf-8")
    return [html.unescape(t).replace("\xa0", " ") for t in re.findall(r"<text[^>]*>(.*?)</text>", svg)]


def big_log() -> pd.DataFrame:
    return log_from_traces({f"c{i}": "ab" for i in range(1200)} | {"x": "abc"})


@pytest.mark.parametrize("metric", list(pm.METRICS))
@pytest.mark.parametrize("name", ["synthetic", "random"])
def test_dot_numbers_come_from_view(name, metric):
    df = LOGS[name]()
    view = pm.apply_paths(full_map(df), 0.6)
    dot = pm.render_map_dot(view, metric)
    nodes, edges = parse_dot(dot)
    ids = {a: f"a{i}" for i, a in enumerate(view.data.activities)}
    counts = view.node_case_freq if metric == "case" else view.node_freq
    assert nodes == {ids[a]: [a, fmt_int(counts[a])] for a in view.activities}
    is_perf = pm.METRICS[metric][0] == "perf"
    fmt = fmt_duration_auto if is_perf else fmt_int
    expected = {(ids[a], ids[b]): fmt(pm.metric_value(view, (a, b), metric)) for a, b in view.edge_freq}
    expected |= {("start", ids[a]): "" if is_perf else fmt_int(n) for a, n in view.start.items()}
    expected |= {(ids[a], "end"): "" if is_perf else fmt_int(n) for a, n in view.end.items()}
    assert {k: v.strip() for k, v in edges.items()} == expected
    assert (pm.PERF_NOTE in dot) == is_perf
    assert "rankdir=TB" in dot
    assert render_dot(dot, "svg").startswith(b"<?xml")


def test_dot_metric_values_and_format():
    view = pm.apply_paths(full_map(big_log()), 1.0)
    assert 'label="   1.201"' in pm.render_map_dot(view, "frequency")
    assert 'label="   1,0 jam"' in pm.render_map_dot(view, "mean")
    skip = pm.apply_paths(pm.compute_map(skip_log(), 2), 1.0)
    for metric, text in (("mean", "3,7 jam"), ("median", "3,0 jam"), ("total", "11,0 jam"),
                         ("min", "3,0 jam"), ("max", "5,0 jam")):
        assert f'a1 -> a0 [label="   {text}"' in pm.render_map_dot(skip, metric)
    with pytest.raises(ValueError):
        pm.render_map_dot(skip, "stdev")


@pytest.mark.parametrize("metric", ["frequency", "median"])
def test_dot_byte_identical_across_computations(metric):
    first = pm.compute_map(synthetic_log(), 4, revision=1)
    second = pm.compute_map(synthetic_log(), 4, revision=99)
    assert first is not second
    a = pm.render_map_dot(pm.apply_paths(first, 0.4), metric)
    b = pm.render_map_dot(pm.apply_paths(second, 0.4), metric)
    assert a.encode("utf-8") == b.encode("utf-8")


def test_dot_escapes_strange_names():
    names = ['say "hi"', "a<b>&c", "&lt;tag&gt;", "back\\Nslash\\", "x\\\\y {|}", "two\nlines"]
    df = log_from_rows([("c1", n, T0 + i * H) for i, n in enumerate(names)])
    dot = pm.render_map_dot(pm.apply_paths(full_map(df), 1.0), "frequency")
    texts = svg_texts(dot)
    for name in names:
        for line in name.split("\n"):
            assert line in texts
    svg = render_dot(dot, "svg").decode("utf-8")
    tips = [html.unescape(t).replace("\xa0", " ") for t in re.findall(r'xlink:title="(.*?)"', svg, re.S)]
    for name in names:
        first_line = name.split("\n")[0]
        assert any(t.split("\n")[0] == first_line for t in tips), name


@pytest.mark.parametrize("traces", [{"c1": "aab", "c2": "a"}, {"c1": "ab", "c2": "a"}])
@pytest.mark.parametrize("metric", ["frequency", "mean"])
def test_dot_single_activity(traces, metric):
    view = pm.apply_paths(pm.compute_map(log_from_traces(traces), 1), 0.0)
    dot = pm.render_map_dot(view, metric)
    nodes, edges = parse_dot(dot)
    assert list(nodes) == ["a0"]
    assert {("start", "a0"), ("a0", "end")} <= set(edges)
    assert render_dot(dot, "svg").startswith(b"<?xml")


# ==================================================================== inspect_log --map
def test_default_map_filename():
    assert pm.default_map_filename("sepsis_cases.xes.gz", "median", 0.5, 0.2, "svg") == \
        "sepsis_cases_map_median_a50_p20.svg"
    assert pm.default_map_filename(None, "frequency", 1.0, 1.0, "png") == "log_map_frequency_a100_p100.png"


def test_inspect_log_map(tmp_path, capsys):
    xes = os.path.join(REPO, "data", "synthetic_edge_cases.xes")
    assert inspect_log.main([xes, "--map", "--map-metric", "median", "--map-activities", "50",
                             "--render", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "Process Map: Durasi median (aktivitas 50%, path 100%)" in out
    assert "path (termasuk edge start/end)" in out
    assert "tanpa aktivitas tampil" in out
    stem = "synthetic_edge_cases_map_median_a50_p100"
    assert sorted(p.name for p in tmp_path.iterdir()) == [stem + ".dot", stem + ".svg"]


@pytest.mark.parametrize("argv", [["--map-paths", "50"], ["--map", "--map-activities", "101"],
                                  ["--map", "--map-metric", "stdev"]])
def test_inspect_log_map_bad_arguments(argv):
    with pytest.raises(SystemExit):
        inspect_log.main(["x.xes", *argv])


# ==================================================================== urutan layout
def _declared(dot: str) -> list:
    return re.findall(r"^  (start|end|a\d+) \[", dot, re.M)


def _edge_lines(dot: str) -> list:
    return re.findall(r"^  (\w+) -> (\w+) \[", dot, re.M)


def test_layout_order_is_dfs_along_frequent_edges():
    # c paling sering (ranking: c, s, y, x, u, t) tetapi bukan awal alur; s bercabang ke y dan x
    traces = {f"p{i}": ["s", "x", "w", "c", "c", "c"] for i in range(2)}
    traces |= {f"q{i}": ["s", "y", "c", "c", "c"] for i in range(3)}
    traces |= {"r": ["t", "u"]}
    view = pm.apply_paths(full_map(log_from_traces(traces)), 1.0)
    assert view.data.activities == ("c", "s", "y", "x", "w", "u", "t")
    # cabang s -> y -> c habis dulu, lalu s -> x -> w, baru start berikutnya t -> u
    assert pm.layout_order(view) == ("s", "y", "c", "x", "w", "t", "u")
    dot = pm.render_map_dot(view)
    assert _declared(dot) == ["start", "a1", "a2", "a0", "a3", "a4", "a6", "a5", "end"]
    assert _edge_lines(dot) == [("start", "a1"), ("start", "a6"), ("a1", "a2"), ("a1", "a3"), ("a2", "a0"),
                                ("a0", "a0"), ("a0", "end"), ("a3", "a4"), ("a4", "a0"), ("a6", "a5"),
                                ("a5", "end")]
    assert not any(word in dot for word in ("constraint", "weight", "rank="))


def test_layout_order_ties_and_unreachable():
    view = pm.apply_paths(full_map(log_from_traces({"c1": "ab", "c2": "ac"})), 1.0)
    assert pm.layout_order(view) == ("a", "c", "b")      # seri -> urut ranking (c sebelum b)
    view = pm.apply_paths(full_map(log_from_traces({"c1": "abcd"})), 1.0)
    assert view.data.activities == ("d", "c", "b", "a")
    cut = dataclasses.replace(view, edge_freq={("a", "b"): 1, ("c", "d"): 1})
    assert pm.layout_order(cut) == ("a", "b", "d", "c")  # c, d tak terjangkau: di akhir, urut ranking


def test_layout_order_long_chain_without_recursion():
    names = [f"n{i:04d}" for i in range(3000)]
    chain = {(a, b): 1 for a, b in zip(names, names[1:])}
    view = pm.apply_paths(full_map(skip_log()), 1.0)
    data = dataclasses.replace(view.data, activities=tuple(names))
    view = dataclasses.replace(view, data=data, activities=tuple(names), edge_freq=chain, start={names[0]: 1})
    assert pm.layout_order(view) == tuple(names)


@pytest.mark.parametrize("metric", ["frequency", "median"])
def test_layout_same_order_across_metrics_and_runs(metric):
    first = pm.render_map_dot(pm.apply_paths(full_map(synthetic_log()), 0.7), metric)
    second = pm.render_map_dot(pm.apply_paths(full_map(synthetic_log()), 0.7), metric)
    assert first == second
    assert _declared(first) == _declared(pm.render_map_dot(pm.apply_paths(full_map(synthetic_log()), 0.7)))


@pytest.mark.parametrize("metric", ["frequency", "median"])
def test_dot_declares_start_first_and_all_once(metric):
    view = pm.apply_paths(full_map(synthetic_log()), 0.5)
    declared = _declared(pm.render_map_dot(view, metric))
    assert (declared[0], declared[-1]) == ("start", "end")
    assert sorted(declared[1:-1]) == sorted(f"a{view.data.activities.index(a)}" for a in view.activities)
    assert len(_edge_lines(pm.render_map_dot(view, metric))) == view.n_paths

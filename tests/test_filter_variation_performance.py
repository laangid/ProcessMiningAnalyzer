"""VariationFilter + PerformanceFilter (A2b langkah 3).

Log uji (jam relatif T0, tanpa timestamp kembar di dalam case):

case  trace  event (jam)   varian (jumlah case)  durasi  event
P1    ABC    0, 1, 2       ABC (3)               2 jam   3
P2    ABC    0, 1, 5       ABC (3)               5 jam   3
P3    ABC    0, 2, 24      ABC (3)               1 hari  3
P4    AB     0, 1          AB  (2)               1 jam   2
P5    AB     0, 3          AB  (2)               3 jam   2
P6    AC     0, 48         AC  (1)               2 hari  2
P7    C      0             C   (1)               0       1
"""

import os
import sys
import warnings
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
warnings.filterwarnings("ignore")

import pandas as pd  # noqa: E402
import pytest  # noqa: E402

from analyzer import core  # noqa: E402
from analyzer.filters import (AttributeFilter, FilterError, PerformanceFilter, VariationFilter,  # noqa: E402
                              apply_stack, duration_text, filter_from_dict, stack_from_json, stack_to_json)
from analyzer.mapping import auto_mapping, normalize  # noqa: E402
from analyzer.stats import compute_log_stats  # noqa: E402
from filter_fixtures import ACT, CASE, LIFE, RES, TIME, cases_of, fixture_log, random_log  # noqa: E402

T0 = datetime(2020, 1, 1, tzinfo=timezone.utc)
SPEC = {
    "P1": ("ABC", [0, 1, 2]), "P2": ("ABC", [0, 1, 5]), "P3": ("ABC", [0, 2, 24]),
    "P4": ("AB", [0, 1]), "P5": ("AB", [0, 3]), "P6": ("AC", [0, 48]), "P7": ("C", [0]),
}
HOUR, DAY = 3600, 86400


def perf_log(spec=SPEC) -> pd.DataFrame:
    rows = []
    for c, (acts, hours) in spec.items():
        for a, h in zip(acts, hours):
            rows.append({CASE: c, ACT: a, TIME: T0 + timedelta(hours=h), RES: "r1", LIFE: "complete"})
    raw = pd.DataFrame(rows)
    return normalize(raw, auto_mapping(raw.columns)).df


def V(lo, hi=None):
    return VariationFilter(mode="cases_per_variant", min=lo, max=hi)


def P(mode, lo, hi=None):
    return PerformanceFilter(mode=mode, min=lo, max=hi)


# ================================================================ Variation
@pytest.mark.parametrize("lo,hi,expected", [
    (1, None, {"P1", "P2", "P3", "P4", "P5", "P6", "P7"}),
    (2, None, {"P1", "P2", "P3", "P4", "P5"}),
    (1, 1, {"P6", "P7"}),
    (2, 2, {"P4", "P5"}),
    (3, None, {"P1", "P2", "P3"}),
    (4, None, set()),
    (0, 0, set()),
])
def test_variation_hand_counts(lo, hi, expected):
    out = V(lo, hi).apply(perf_log())
    assert cases_of(out) == expected
    for c in expected:
        assert (out[CASE] == c).sum() == len(SPEC[c][1])


def test_variation_after_keep_selected_uses_input_variants():
    # keep selected A,B: P1-P5 -> AB (5 case), P6 -> A (1), P7 hilang
    df = perf_log()
    keep = AttributeFilter(mode="keep_selected", column=ACT, values=("A", "B"))
    assert cases_of(apply_stack(df, [keep, V(2)]).df) == {"P1", "P2", "P3", "P4", "P5"}
    assert cases_of(apply_stack(df, [keep, V(5, 5)]).df) == {"P1", "P2", "P3", "P4", "P5"}
    assert cases_of(apply_stack(df, [keep, V(1, 1)]).df) == {"P6"}


def test_variation_same_definition_as_cases_view():
    """Ukuran varian per case = n_cases varian di compute_log_stats (definisi Cases)."""
    for df in (perf_log(), fixture_log(), random_log(4, n_cases=60, acts="AB")):
        st = compute_log_stats(df, resource_mapped=True)
        size_of = dict(zip(st.variants["variant"], st.variants["n_cases"]))
        sizes = {cid: size_of[v] for cid, v in zip(st.cases["case_id"], st.cases["variant"])}
        for lo, hi in [(1, 1), (2, None), (2, 3), (5, None)]:
            expected = {c for c, k in sizes.items() if k >= lo and (hi is None or k <= hi)}
            assert cases_of(V(lo, hi).apply(df)) == expected


@pytest.mark.parametrize("seed", range(6))
def test_variation_matches_python_loop_oracle(seed):
    """Oracle loop Python (HANYA test): varian = tuple aktivitas per case menurut urutan baris."""
    df = random_log(seed, n_cases=80, acts="AB")   # banyak varian kembar, timestamp sering sama
    traces = {c: tuple(g[ACT]) for c, g in df.groupby(CASE, sort=False)}
    count = {}
    for t in traces.values():
        count[t] = count.get(t, 0) + 1
    for lo, hi in [(1, 1), (2, None), (3, 4), (1, None), (10, None)]:
        expected = {c for c, t in traces.items() if count[t] >= lo and (hi is None or count[t] <= hi)}
        assert cases_of(V(lo, hi).apply(df)) == expected


def test_variation_matches_pm4py_variants_without_ties():
    """Pembanding PM4Py hanya di log tanpa timestamp kembar di dalam case."""
    import pm4py
    for df in (perf_log(), fixture_log()):
        pv = pm4py.get_variants(df[[CASE, ACT, TIME]].copy(), activity_key=ACT, case_id_key=CASE,
                                timestamp_key=TIME)
        pv = {tuple(k): (v if isinstance(v, int) else len(v)) for k, v in pv.items()}
        traces = {c: tuple(g[ACT]) for c, g in df.groupby(CASE, sort=False)}
        for lo, hi in [(1, 1), (2, None), (3, None)]:
            expected = {c for c, t in traces.items() if lo <= pv[t] and (hi is None or pv[t] <= hi)}
            assert cases_of(V(lo, hi).apply(df)) == expected


def test_variation_problems_notes_json():
    df = perf_log()
    assert V(None).problems(df) and V(2.5).problems(df) and V(True).problems(df)
    assert V(-1).problems(df) and any("lebih besar" in p for p in V(3, 2).problems(df))
    assert V(1).problems(df) == [] and V(0, 0).problems(df) == []
    assert any("tidak membuang" in n for n in V(1).notes(df)) and V(2).notes(df) == []
    f = V(2)
    assert f.to_dict() == {"type": "variation", "mode": "cases_per_variant", "params": {"min": 2, "max": None}}
    assert stack_from_json(stack_to_json([f, V(1, 7)])) == [f, V(1, 7)]
    assert "[level case]" in f.label() and "2 – tanpa batas" in f.label()
    for bad in ({"min": 1.5, "max": None}, {"min": None, "max": None}, {"min": 1}, {"min": 1, "max": "3"}):
        with pytest.raises(FilterError):
            filter_from_dict({"type": "variation", "mode": "cases_per_variant", "params": bad})


# ================================================================ Performance
@pytest.mark.parametrize("mode,lo,hi,expected", [
    ("duration", 0, 0, {"P7"}),
    ("duration", 2 * HOUR, 5 * HOUR, {"P1", "P2", "P5"}),
    ("duration", DAY, None, {"P3", "P6"}),
    ("duration", 0, None, set(SPEC)),
    ("duration", 2.5 * HOUR, 3 * HOUR, {"P5"}),
    ("events", 3, None, {"P1", "P2", "P3"}),
    ("events", 1, 1, {"P7"}),
    ("events", 2, 2, {"P4", "P5", "P6"}),
    ("events", 4, None, set()),
])
def test_performance_hand_counts(mode, lo, hi, expected):
    out = P(mode, lo, hi).apply(perf_log())
    assert cases_of(out) == expected
    for c in expected:
        assert (out[CASE] == c).sum() == len(SPEC[c][1])


def test_performance_after_keep_selected_uses_trimmed_trace():
    # keep selected A,C: P4/P5 jadi [A@0] -> durasi 0 (aslinya 1 dan 3 jam); P1 jadi A@0, C@2
    df = perf_log()
    keep = AttributeFilter(mode="keep_selected", column=ACT, values=("A", "C"))
    assert cases_of(apply_stack(df, [keep, P("duration", 0, 0)]).df) == {"P4", "P5", "P7"}
    assert cases_of(apply_stack(df, [keep, P("events", 2, None)]).df) == {"P1", "P2", "P3", "P6"}
    assert cases_of(apply_stack(df, [keep, P("duration", 2 * HOUR, 2 * HOUR)]).df) == {"P1"}


@pytest.mark.parametrize("seed", range(4))
def test_performance_matches_pm4py_and_core(seed):
    import pm4py
    for df in (perf_log(), random_log(seed, n_cases=50)):
        sub = df[[CASE, ACT, TIME]].copy()
        dur = core.case_durations(df)["duration_days"] * DAY
        for lo, hi in [(0, 0), (HOUR, 2 * HOUR), (2 * HOUR, None), (0, None)]:
            ours = cases_of(P("duration", lo, hi).apply(df))
            theirs = cases_of(pm4py.filter_case_performance(sub, lo, 1e10 if hi is None else hi,
                                                            timestamp_key=TIME, case_id_key=CASE))
            assert ours == theirs == {c for c, d in dur.items() if d >= lo and (hi is None or d <= hi)}
        for lo, hi in [(1, 1), (2, 4), (5, None)]:
            ours = cases_of(P("events", lo, hi).apply(df))
            theirs = cases_of(pm4py.filter_case_size(sub, lo, hi, case_id_key=CASE))
            assert ours == theirs


def test_performance_problems_notes_json_text():
    df = perf_log()
    assert P("events", 1.5).problems(df) and P("events", None).problems(df)
    assert P("duration", -1).problems(df) and P("duration", float("inf")).problems(df)
    assert any("lebih besar" in p for p in P("duration", 10, 5).problems(df))
    assert P("duration", 1.5, 2.5).problems(df) == []
    assert any("tidak dikenal" in p for p in P("active", 0).problems(df))
    assert any("tidak membuang" in n for n in P("events", 1).notes(df))
    f = P("duration", 28 * DAY)
    assert f.to_dict() == {"type": "performance", "mode": "duration", "params": {"min": 28 * DAY, "max": None}}
    assert stack_from_json(stack_to_json([f, P("events", 20)])) == [f, P("events", 20)]
    assert "durasi case 28 hari – tanpa batas" in f.label() and "[level case]" in f.label()
    assert duration_text(90 * 60) == "90 menit" and duration_text(2 * HOUR) == "2 jam"
    assert duration_text(0) == "0 detik" and duration_text(DAY * 1.5) == "36 jam"
    assert duration_text(0.5) == "0,00 hari"
    with pytest.raises(FilterError):
        filter_from_dict({"type": "performance", "mode": "events", "params": {"min": 2.0, "max": None}})
    g = filter_from_dict({"type": "performance", "mode": "duration", "params": {"min": 1.5, "max": 7200}})
    assert g == P("duration", 1.5, 7200)


def test_empty_input_ok():
    df = perf_log().iloc[0:0]
    assert V(2).apply(df).empty and P("duration", 0).apply(df).empty and P("events", 1).apply(df).empty
    assert V(2).notes(df) == [] and P("events", 1).notes(df) == []

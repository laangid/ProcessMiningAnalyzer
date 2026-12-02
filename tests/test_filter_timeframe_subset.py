"""TimeframeFilter + CaseSubsetFilter (A2b langkah 2).

Log uji kecil dihitung tangan (jam relatif T0 = 2020-01-01 00:00 UTC), filter [2 jam, 5 jam]:

case  event (jam)     [s, e]   contained intersecting started completed
T1    0, 2            [0, 2]       -          v          -        v     (e = batas awal persis)
T2    1               [1, 1]       -          -          -        -     (single event)
T3    2, 3, 5         [2, 5]       v          v          v        v     (s, e = batas persis)
T4    3, 3, 4         [3, 4]       v          v          v        v     (timestamp kembar)
T5    6, 8            [6, 8]       -          -          -        -
T6    -1, 9           [-1, 9]      -          v          -        -     (menutupi rentang filter)
T7    4, 7            [4, 7]       -          v          v        -
T10   1, 2            [1, 2]       -          v          -        v     (start kembar dengan T2)
"""

import os
import sys
import warnings
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
warnings.filterwarnings("ignore")

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pytest  # noqa: E402

from analyzer.filters import (AttributeFilter, CaseSubsetFilter, FilterError, TimeframeFilter,  # noqa: E402
                              apply_stack, filter_from_dict, stack_from_json, stack_to_json)
from analyzer.mapping import auto_mapping, normalize  # noqa: E402
from filter_fixtures import ACT, CASE, LIFE, RES, TIME, cases_of, random_log  # noqa: E402

T0 = datetime(2020, 1, 1, tzinfo=timezone.utc)
SPEC = {
    "T1": [0, 2], "T2": [1], "T3": [2, 3, 5], "T4": [3, 3, 4], "T5": [6, 8],
    "T6": [-1, 9], "T7": [4, 7], "T10": [1, 2],
}


def H(h):
    return pd.Timestamp(T0 + timedelta(hours=h))


def time_log(spec=SPEC) -> pd.DataFrame:
    rows = []
    for c, hours in spec.items():
        for i, h in enumerate(hours):
            rows.append({CASE: c, ACT: "A" if i == 0 else "B", TIME: T0 + timedelta(hours=h),
                         RES: "r1", LIFE: "complete" if i % 2 == 0 else "start"})
    raw = pd.DataFrame(rows)
    return normalize(raw, auto_mapping(raw.columns)).df


EXPECTED = {
    "contained": {"T3", "T4"},
    "intersecting": {"T1", "T3", "T4", "T6", "T7", "T10"},
    "started": {"T3", "T4", "T7"},
    "completed": {"T1", "T3", "T4", "T10"},
}


# ================================================================ Timeframe
@pytest.mark.parametrize("mode", list(EXPECTED))
def test_timeframe_hand_counts(mode):
    df = time_log()
    out = TimeframeFilter(mode=mode, start=H(2), end=H(5)).apply(df)
    assert cases_of(out) == EXPECTED[mode]
    # level case: trace utuh
    for c in cases_of(out):
        assert (out[CASE] == c).sum() == len(SPEC[c])


def test_timeframe_single_point_range_inclusive():
    df = time_log()
    f = TimeframeFilter(mode="started", start=H(1), end=H(1))
    assert cases_of(f.apply(df)) == {"T2", "T10"}
    assert cases_of(TimeframeFilter(mode="contained", start=H(1), end=H(1)).apply(df)) == {"T2"}


def test_timeframe_naive_and_offset_bounds_are_utc():
    df = time_log()
    naive = TimeframeFilter(mode="contained", start=pd.Timestamp("2020-01-01 02:00"),
                            end=pd.Timestamp("2020-01-01 05:00"))
    wib = TimeframeFilter(mode="contained", start=pd.Timestamp("2020-01-01 09:00+07:00"),
                          end=pd.Timestamp("2020-01-01 12:00+07:00"))
    assert naive.start == H(2) and str(naive.start.tz) == "UTC" and wib.end == H(5)
    assert cases_of(naive.apply(df)) == cases_of(wib.apply(df)) == EXPECTED["contained"]


def test_timeframe_problems_and_notes():
    df = time_log()
    assert any("awal belum" in p for p in TimeframeFilter(mode="contained", end=H(1)).problems(df))
    assert any("sesudah" in p for p in TimeframeFilter(mode="contained", start=H(5), end=H(1)).problems(df))
    assert any("tidak dikenal" in p for p in TimeframeFilter(mode="trim", start=H(1), end=H(2)).problems(df))
    assert TimeframeFilter(mode="contained", start=H(2), end=H(5)).problems(df) == []
    outside = TimeframeFilter(mode="intersecting", start=H(20), end=H(30))
    assert any("di luar" in n for n in outside.notes(df)) and outside.apply(df).empty
    whole = TimeframeFilter(mode="contained", start=H(-1), end=H(9))
    assert any("seluruh log" in n for n in whole.notes(df)) and len(whole.apply(df)) == len(df)


def test_timeframe_zero_case_via_stack():
    res = apply_stack(time_log(), [TimeframeFilter(mode="contained", start=H(100), end=H(200))])
    assert res.df.empty and any("Tidak ada case" in n for n in res.steps[0].notes)


def test_timeframe_json_round_trip_tagged_datetime():
    f = TimeframeFilter(mode="completed", start=pd.Timestamp("2014-01-01 00:00:00.123", tz="UTC"),
                        end=pd.Timestamp("2014-12-31 23:59:59.999999", tz="UTC"))
    d = f.to_dict()
    assert d["params"]["start"] == {"$datetime": "2014-01-01T00:00:00.123000+00:00"}
    [g] = stack_from_json(stack_to_json([f]))
    assert g == f and g.label() == f.label()
    assert "[level case]" in f.label() and "2014-12-31 23:59:59.999999" in f.describe()
    with pytest.raises(FilterError):
        filter_from_dict({"type": "timeframe", "mode": "contained", "params": {"start": "2014-01-01", "end": None}})
    with pytest.raises(FilterError):
        filter_from_dict({"type": "timeframe", "mode": "contained", "params": {"start": None}})


def test_timeframe_after_keep_selected_uses_input_log():
    # keep selected 'A' memangkas trace -> rentang case = event A saja
    df = time_log()
    stack = [AttributeFilter(mode="keep_selected", column=ACT, values=("A",)),
             TimeframeFilter(mode="contained", start=H(1), end=H(2))]
    assert cases_of(apply_stack(df, stack).df) == {"T2", "T3", "T10"}


# ---------------------------------------------------------------- pembanding PM4Py
def _pm4py_range(df, mode, a, b):
    import pm4py
    out = pm4py.filter_time_range(df[[CASE, ACT, TIME]].copy(), a, b, mode=mode,
                                  case_id_key=CASE, timestamp_key=TIME)
    return set(out[CASE].unique().tolist())


def _bounds(df):
    g = df.groupby(CASE)[TIME]
    return g.min(), g.max()


@pytest.mark.parametrize("seed", [0, 1, 2])
def test_contained_matches_pm4py(seed):
    for df in (time_log(), random_log(seed, n_cases=40)):
        for a, b in [(H(2), H(5)), (H(0), H(2)), (H(1), H(1)), (H(-5), H(50))]:
            ours = cases_of(TimeframeFilter(mode="contained", start=a, end=b).apply(df))
            assert ours == _pm4py_range(df, "traces_contained", a, b)


@pytest.mark.parametrize("seed", [0, 1, 2])
def test_intersecting_matches_pm4py_except_boundary(seed):
    """PM4Py intersecting memakai batas ketat (min < b dan max > a); bedanya hanya case yang
    menyentuh batas persis (e == a atau s == b), yang lolos di semantik inklusif kita."""
    for df in (time_log(), random_log(seed, n_cases=40)):
        lo, hi = _bounds(df)
        for a, b in [(H(2), H(5)), (H(1), H(2)), (H(3), H(3))]:
            ours = cases_of(TimeframeFilter(mode="intersecting", start=a, end=b).apply(df))
            theirs = _pm4py_range(df, "traces_intersecting", a, b)
            assert theirs <= ours
            touching = {c for c in ours - theirs if hi[c] == a or lo[c] == b}
            assert ours - theirs == touching


def test_intersecting_boundary_case_documented():
    df = time_log()
    assert "T1" in cases_of(TimeframeFilter(mode="intersecting", start=H(2), end=H(5)).apply(df))
    assert "T1" not in _pm4py_range(df, "traces_intersecting", H(2), H(5))


# ================================================================ Case subset
def test_case_subset_order_and_tie_break():
    df = time_log()
    # start: T6(-1) T1(0) T10(1) T2(1) T3(2) T4(3) T7(4) T5(6); "T10" < "T2" sebagai teks
    for n, expected in [(1, {"T6"}), (3, {"T6", "T1", "T10"}), (4, {"T6", "T1", "T10", "T2"}),
                        (8, set(SPEC)), (100, set(SPEC))]:
        out = CaseSubsetFilter(mode="first_by_start", n=n).apply(df)
        assert cases_of(out) == expected, n
        for c in expected:
            assert (out[CASE] == c).sum() == len(SPEC[c])


def test_case_subset_deterministic_regardless_of_row_order():
    df = time_log()
    shuffled = df.sample(frac=1.0, random_state=3)
    for n in (2, 3, 5):
        a = CaseSubsetFilter(mode="first_by_start", n=n).apply(df)
        b = CaseSubsetFilter(mode="first_by_start", n=n).apply(shuffled)
        assert cases_of(a) == cases_of(b)


def test_case_subset_tied_start_all_in_fixture():
    # random_log: banyak start kembar -> urutan murni case ID (teks)
    df = random_log(5, n_cases=30)
    starts = df.groupby(CASE)[TIME].min()
    order = sorted(starts.index, key=lambda c: (starts[c], c))
    for n in (1, 7, 15):
        assert cases_of(CaseSubsetFilter(mode="first_by_start", n=n).apply(df)) == set(order[:n])


def test_case_subset_after_keep_selected_uses_input_start():
    df = time_log()
    # keep selected 'B': T2 hilang (single event A); start T6 jadi 9, T1 jadi 2, T10 jadi 2, ...
    stack = [AttributeFilter(mode="keep_selected", column=ACT, values=("B",)),
             CaseSubsetFilter(mode="first_by_start", n=2)]
    assert cases_of(apply_stack(df, stack).df) == {"T1", "T10"}


def test_case_subset_problems_notes_json():
    df = time_log()
    assert CaseSubsetFilter(mode="first_by_start", n=0).problems(df)
    assert CaseSubsetFilter(mode="first_by_start", n=True).problems(df)
    assert any("tidak membuang" in n for n in CaseSubsetFilter(mode="first_by_start", n=8).notes(df))
    f = CaseSubsetFilter(mode="first_by_start", n=500)
    assert f.to_dict() == {"type": "case_subset", "mode": "first_by_start", "params": {"n": 500}}
    assert stack_from_json(stack_to_json([f])) == [f]
    assert "500 case pertama menurut waktu mulai" in f.label() and "[level case]" in f.label()
    for bad in ({"n": 2.5}, {"n": True}, {"n": "5"}, {}):
        with pytest.raises(FilterError):
            filter_from_dict({"type": "case_subset", "mode": "first_by_start", "params": bad})


def test_empty_input_ok():
    df = time_log().iloc[0:0]
    assert TimeframeFilter(mode="contained", start=H(0), end=H(1)).apply(df).empty
    assert CaseSubsetFilter(mode="first_by_start", n=3).apply(df).empty
    assert isinstance(np.asarray([]), np.ndarray)

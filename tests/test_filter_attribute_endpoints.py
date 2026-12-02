"""Test filter Attribute dan Endpoints (analyzer/filters.py) pada fixture in-memory.

PM4Py (filter_event_attribute_values, filter_start/end_activities) dipakai sebagai pembanding.
"""

import json
import os
import sys
import warnings

import pandas as pd
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import filter_fixtures as fx  # noqa: E402
from analyzer import filters as F  # noqa: E402

warnings.filterwarnings("ignore")
ALL = set(fx.CASES)


@pytest.fixture(scope="module")
def log():
    return fx.fixture_log()


def attr(mode, column, *values):
    return F.AttributeFilter(mode=mode, column=column, values=values)


# ---------------------------------------------------------------- Attribute
def test_keep_selected_is_event_level(log):
    f = attr("keep_selected", fx.ACT, "B")
    assert f.level == "event" and f.label().endswith("[level event]")
    out = f.apply(log)
    assert set(out[fx.ACT]) == {"B"}
    assert fx.cases_of(out) == {"F01", "F02", "F03", "F04", "F05", "F06", "F10"}
    assert len(out) == int((log[fx.ACT] == "B").sum())


def test_mandatory_forbidden_keep_whole_traces(log):
    m = attr("mandatory", fx.ACT, "X").apply(log)
    assert fx.cases_of(m) == {"F08"} and len(m) == 3          # trace utuh
    fb = attr("forbidden", fx.ACT, "X").apply(log)
    assert fx.cases_of(fb) == ALL - {"F08"}
    assert len(m) + len(fb) == len(log)
    assert attr("mandatory", fx.ACT, "A").level == "case"


def test_mandatory_multiple_values_is_or(log):
    out = attr("mandatory", fx.ACT, "X", "C").apply(log)
    assert fx.cases_of(out) == {"F01", "F02", "F07", "F08", "F09"}


def test_empty_value_selectable(log):
    # resource kosong: F04 (A) dan F05 (B)
    assert fx.cases_of(attr("mandatory", fx.RES, F.EMPTY).apply(log)) == {"F04", "F05"}
    kept = attr("keep_selected", fx.RES, F.EMPTY).apply(log)
    assert len(kept) == 2 and kept[fx.RES].isna().all()
    # lab: None (F01) dan spasi (F02) sama-sama "(kosong)"
    assert fx.cases_of(attr("mandatory", "lab", F.EMPTY).apply(log)) == {"F01", "F02"}
    assert fx.cases_of(attr("forbidden", "lab", F.EMPTY).apply(log)) == ALL - {"F01", "F02"}


def test_numeric_and_case_and_datetime_attributes(log):
    assert fx.cases_of(attr("mandatory", "Age", 20).apply(log)) == {"F01", "F03", "F07"}
    assert fx.cases_of(attr("mandatory", "Age", 20.0, 85).apply(log)) == {"F01", "F03", "F07", "F06"}
    assert len(attr("mandatory", "Age", "20").apply(log)) == 0       # teks "20" != angka 20
    assert fx.cases_of(attr("mandatory", "case:region", "Utara").apply(log)) == {"F01", "F03", "F05", "F07", "F09"}
    when = pd.Timestamp("2021-06-01", tz="UTC")
    assert fx.cases_of(attr("mandatory", "when", when).apply(log)) == ALL
    assert fx.cases_of(attr("mandatory", fx.CASE, "F09").apply(log)) == {"F09"}


def test_exact_case_sensitive_match_and_notes(log):
    f = attr("mandatory", fx.ACT, "a", "Z")
    assert len(f.apply(log)) == 0
    assert f.notes(log) == ["Nilai tidak ada di log input filter ini (concept:name): a, Z."]
    assert attr("mandatory", fx.ACT, "A").notes(log) == []


def test_attribute_problems(log):
    assert attr("mandatory", fx.ACT).problems(log) == ["Belum ada nilai terpilih."]
    assert attr("mandatory", "tidak_ada", "A").problems(log) == ["Kolom 'tidak_ada' tidak ada di log."]
    assert "timestamp" in attr("mandatory", fx.TIME, "A").problems(log)[0]
    assert attr("mandatory", "_event_idx", 0).problems(log) == ["Kolom '_event_idx' tidak ada di log."]
    assert "Mode" in F.AttributeFilter(mode="trim", column=fx.ACT, values=("A",)).problems(log)[0]
    with pytest.raises(F.FilterError):
        F.apply_stack(log, [attr("mandatory", fx.ACT)])


@pytest.mark.parametrize("mode,level,retain", [("keep_selected", "event", True), ("mandatory", "case", True),
                                               ("forbidden", "case", False)])
@pytest.mark.parametrize("column,values", [(fx.ACT, ["A"]), (fx.ACT, ["X", "C"]), (fx.RES, ["r1"]),
                                           ("case:region", ["Utara"]), ("Age", [20, 85.0]), (fx.ACT, ["Z"])])
def test_attribute_pandas_and_pm4py_paths_identical(log, mode, level, retain, column, values):
    import pm4py
    f = F.AttributeFilter(mode=mode, column=column, values=tuple(values))
    assert f.uses_pm4py == (mode != "keep_selected")
    ref = pm4py.filter_event_attribute_values(log, column, values, level=level, retain=retain, case_id_key=fx.CASE)
    assert f.apply_pandas(log).index.equals(ref.index)
    assert f.apply(log).index.equals(ref.index)


def test_attribute_empty_selection_uses_pandas(log):
    assert not F.AttributeFilter(mode="mandatory", column=fx.RES, values=("r1", F.EMPTY)).uses_pm4py
    out = F.AttributeFilter(mode="forbidden", column=fx.RES, values=(F.EMPTY,)).apply(log.iloc[0:0])
    assert len(out) == 0


# ---------------------------------------------------------------- Endpoints
def ends(column=fx.ACT, start=None, end=None):
    return F.EndpointsFilter(mode="discard_cases", column=column,
                             start=None if start is None else tuple(start), end=None if end is None else tuple(end))


def test_endpoints_end_only_keeps_whole_traces(log):
    out = ends(end=["B"]).apply(log)
    assert fx.cases_of(out) == {"F02", "F03", "F04", "F05", "F10"}
    assert len(out) == sum(len(fx.CASES[c]) for c in ("F02", "F03", "F04", "F05", "F10"))
    assert ends(end=["B"]).level == "case"


def test_endpoints_start_and_end(log):
    assert fx.cases_of(ends(start=["A"], end=["B", "A"]).apply(log)) == {"F02", "F03", "F04", "F05", "F08"}
    assert fx.cases_of(ends(start=["B"]).apply(log)) == {"F06", "F10"}
    assert fx.cases_of(ends().apply(log)) == ALL
    assert ends().notes(log)[0].startswith("Start dan end = semua nilai")


def test_endpoints_middle_occurrence_not_counted(log):
    # F01: A B C -> B di tengah, bukan event terakhir
    assert "F01" not in fx.cases_of(ends(end=["B"]).apply(log))


def test_endpoints_other_column_with_empty(log):
    # lab event terakhir kosong: F01 (None) dan F02 (spasi). groupby.last() akan melewati NaN; kita tidak.
    assert fx.cases_of(ends(column="lab", end=[F.EMPTY]).apply(log)) == {"F01", "F02"}
    assert fx.cases_of(ends(column=fx.RES, start=["r2"]).apply(log)) == {"F10"}


def test_endpoints_problems_and_notes(log):
    assert ends(end=[]).problems(log) == ["Belum ada nilai end terpilih (atau pilih 'Semua nilai')."]
    assert "timestamp" in ends(column=fx.TIME, end=["x"]).problems(log)[0]
    notes = ends(end=["X"]).notes(log)
    assert notes and "tidak pernah menjadi event terakhir" in notes[0]


@pytest.mark.parametrize("start,end", [(None, ["B"]), (["A"], None), (["A", "B"], ["B", "C"])])
def test_endpoints_matches_pm4py(log, start, end):
    import pm4py
    ref = log
    if start is not None:
        ref = pm4py.filter_start_activities(ref, start, case_id_key=fx.CASE)
    if end is not None:
        ref = pm4py.filter_end_activities(ref, end, case_id_key=fx.CASE)
    assert ends(start=start, end=end).apply(log).index.equals(ref.index)


def test_level_event_then_endpoints_uses_pruned_trace(log):
    # setelah keep selected tanpa C, event terakhir F01 menjadi B
    out = F.apply_stack(log, [attr("forbidden", fx.ACT, "Z"), attr("keep_selected", fx.ACT, "A", "B"),
                              ends(end=["B"])]).df
    assert "F01" in fx.cases_of(out)


# ---------------------------------------------------------------- serialisasi
def test_json_roundtrip_attribute_and_endpoints():
    stack = [attr("keep_selected", "lifecycle:transition", "complete"),
             attr("mandatory", "Age", 20, 20.0, F.EMPTY, "(kosong)"),
             attr("forbidden", "when", pd.Timestamp("2021-06-01", tz="UTC")),
             attr("mandatory", "flag", True, False),
             ends(end=["O_Cancelled"]),
             ends(column="lab", start=[F.EMPTY], end=None)]
    text = F.stack_to_json(stack)
    back = F.stack_from_json(text)
    assert back == stack
    for a, b in zip(stack, back):
        for va, vb in zip(getattr(a, "values", ()), getattr(b, "values", ())):
            assert type(va) is type(vb)
    d = json.loads(text)
    assert d["filters"][1]["params"]["values"] == [20, 20.0, None, "(kosong)"]
    assert d["filters"][4]["params"] == {"column": "concept:name", "start": {"all": True},
                                         "end": {"values": ["O_Cancelled"]}}
    assert F.stack_to_json(back) == text


def test_json_param_errors():
    bad = {"schema": F.SCHEMA, "version": 1,
           "filters": [{"type": "attribute", "mode": "mandatory", "params": {"column": "x"}}]}
    with pytest.raises(F.FilterError, match="Filter 1: Attribute: parameter wajib tidak ada: values"):
        F.stack_from_dict(bad)
    bad["filters"][0] = {"type": "endpoints", "mode": "discard_cases",
                         "params": {"column": "x", "start": None, "end": {"all": True}}}
    with pytest.raises(F.FilterError, match="Endpoints start"):
        F.stack_from_dict(bad)

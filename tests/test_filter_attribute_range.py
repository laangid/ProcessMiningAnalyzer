"""AttributeRangeFilter (sesi F-2): filter Attribute rentang numerik.

Log uji (hitungan tangan). `amt` = atribut case (string berisi angka, seperti case:AMOUNT_REQ
BPIC12), `score` = atribut event float, `tag` = string bukan angka, `flag` = boolean.

case  event  amt      score
R1    A, B   "100"    1.0, 5.0
R2    A, B   "200"    2.5, NaN
R3    A      "300"    NaN
R4    A, C   "99999"  10.0, 7.5
R5    A      (kosong) 5.0
"""

import json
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

from analyzer.filters import (AttributeFilter, AttributeRangeFilter, FilterError, apply_stack,  # noqa: E402
                              filter_from_dict, numeric_column_ranges, numeric_series, stack_from_json,
                              stack_to_json)
from analyzer.mapping import auto_mapping, normalize  # noqa: E402
from filter_fixtures import ACT, CASE, RES, TIME, cases_of, random_log  # noqa: E402

T0 = datetime(2020, 1, 1, tzinfo=timezone.utc)
SPEC = {
    "R1": ("AB", "100", [1.0, 5.0]),
    "R2": ("AB", "200", [2.5, np.nan]),
    "R3": ("A", "300", [np.nan]),
    "R4": ("AC", "99999", [10.0, 7.5]),
    "R5": ("A", None, [5.0]),
}


def range_raw() -> pd.DataFrame:
    """DataFrame mentah (sebelum normalize); dipakai juga test GUI."""
    rows, h = [], 0
    for c, (acts, amt, scores) in SPEC.items():
        for a, sc in zip(acts, scores):
            rows.append({CASE: c, ACT: a, TIME: T0 + timedelta(hours=h), RES: "r1",
                         "case:amt": amt, "score": sc, "tag": f"t{h}", "flag": h % 2 == 0})
            h += 1
    raw = pd.DataFrame(rows)
    raw["case:amt"] = raw["case:amt"].astype(object)
    return raw


def range_log() -> pd.DataFrame:
    raw = range_raw()
    return normalize(raw, auto_mapping(raw.columns)).df


def F(mode, column, lo=None, hi=None):
    return AttributeRangeFilter(mode=mode, column=column, min=lo, max=hi)


@pytest.fixture(scope="module")
def log():
    return range_log()


# ================================================================ kolom numerik
def test_numeric_columns(log):
    rng = numeric_column_ranges(log)
    assert rng["case:amt"] == (100.0, 99999.0, True)
    assert rng["score"] == (1.0, 10.0, False)
    for c in ("tag", "flag", CASE, TIME, ACT, RES):
        assert c not in rng


def test_numeric_series_string_and_mixed():
    x, bad, sample = numeric_series(pd.Series(["10", "2.5", None, " ", "x", True], dtype=object))
    assert np.allclose(x[:2], [10.0, 2.5]) and np.isnan(x[2:]).all()
    assert bad == 2 and sample == "x"
    x, bad, _ = numeric_series(pd.Series(["1", "2"], dtype="str"))
    assert list(x) == [1.0, 2.0] and bad == 0
    x, bad, _ = numeric_series(pd.Series([1.0, np.inf]))
    assert bad == 1 and np.isnan(x[1])


# ================================================================ batas inklusif & satu sisi
@pytest.mark.parametrize("lo, hi, expected", [
    (100, 200, {"R1", "R2"}),                 # batas persis = inklusif di kedua ujung
    (100, 100, {"R1"}),
    (200, None, {"R2", "R3", "R4"}),          # tanpa batas atas
    (None, 200, {"R1", "R2"}),                # tanpa batas bawah
    (99999, 99999, {"R4"}),
    (100.5, 199.9, set()),
])
def test_string_column_mandatory(log, lo, hi, expected):
    out = F("mandatory", "case:amt", lo, hi).apply(log)
    assert cases_of(out) == expected
    # level case: trace utuh
    assert len(out) == int(log[CASE].isin(expected).sum())


def test_float_column_modes(log):
    # score ∈ [5; 7.5]: event R1/B(5.0), R4/C(7.5), R5/A(5.0)
    keep = F("keep_selected", "score", 5, 7.5).apply(log)
    assert list(zip(keep[CASE], keep[ACT])) == [("R1", "B"), ("R4", "C"), ("R5", "A")]
    mand = F("mandatory", "score", 5, 7.5).apply(log)
    assert cases_of(mand) == {"R1", "R4", "R5"} and len(mand) == 5
    forb = F("forbidden", "score", 5, 7.5).apply(log)
    assert cases_of(forb) == {"R2", "R3"} and len(forb) == 3
    assert F("keep_selected", "score", 5, 7.5).level == "event"
    assert F("mandatory", "score", 5, 7.5).level == "case"
    assert F("forbidden", "score", 5, 7.5).level == "case"


def test_empty_values_outside_range(log):
    # R3 hanya punya score kosong -> tidak pernah lolos mandatory, selalu lolos forbidden
    big = F("mandatory", "score", None, 1e9).apply(log)
    assert "R3" not in cases_of(big) and cases_of(big) == {"R1", "R2", "R4", "R5"}
    assert "R3" in cases_of(F("forbidden", "score", None, 1e9).apply(log))
    keep = F("keep_selected", "score", -1e9, 1e9).apply(log)
    assert len(keep) == 6 and keep["score"].notna().all()
    notes = F("mandatory", "score", 0, 100).notes(log)
    assert any("2 event bernilai kosong" in n and "1 case tanpa nilai" in n for n in notes)
    notes = F("mandatory", "case:amt", 0, 100).notes(log)
    assert any("1 event bernilai kosong" in n for n in notes)


def test_notes_range_outside_log(log):
    notes = F("mandatory", "case:amt", 200000, None).notes(log)
    assert any("Tidak ada nilai di rentang" in n and "100 – 99.999" in n for n in notes)


def test_order_and_index_preserved(log):
    out = F("keep_selected", "score", 2, None).apply(log)
    assert list(out.index) == sorted(out.index)
    assert out.columns.equals(log.columns)


def test_oracle_random():
    for seed in range(5):
        df = random_log(seed, n_cases=40)
        rng = np.random.default_rng(seed)
        df = df.assign(num=rng.integers(0, 50, len(df)).astype(str).astype(object))
        df.loc[rng.random(len(df)) < 0.1, "num"] = None
        lo, hi = 10, 30
        vals = pd.to_numeric(df["num"], errors="coerce")
        hit = {c for c, v in zip(df[CASE], vals) if pd.notna(v) and lo <= v <= hi}
        assert cases_of(F("mandatory", "num", lo, hi).apply(df)) == hit
        assert cases_of(F("forbidden", "num", lo, hi).apply(df)) == set(df[CASE]) - hit
        keep = F("keep_selected", "num", lo, hi).apply(df)
        assert len(keep) == int(((vals >= lo) & (vals <= hi)).sum())


# ================================================================ problems
@pytest.mark.parametrize("flt, needle", [
    (F("mandatory", "tag", 0, 1), "tidak numerik"),
    (F("mandatory", "flag", 0, 1), "tidak numerik"),
    (F("mandatory", "nope", 0, 1), "tidak ada di log"),
    (F("mandatory", "", 0, 1), "belum dipilih"),
    (F("mandatory", TIME, 0, 1), "timestamp"),
    (F("mandatory", CASE, 0, 1), "case ID"),
    (F("mandatory", "score", None, None), "Minimal satu batas"),
    (F("mandatory", "score", 5, 1), "Minimum lebih besar"),
    (F("mandatory", "score", float("inf"), None), "berhingga"),
    (F("mandatory", "score", True, None), "harus angka"),
    (F("sometimes", "score", 1, 2), "Mode"),
])
def test_problems(log, flt, needle):
    assert any(needle in p for p in flt.problems(log)), flt.problems(log)


def test_no_problems_valid(log):
    assert F("mandatory", "case:amt", 100, 200).problems(log) == []
    assert F("keep_selected", "score", None, 2).problems(log) == []
    assert F("forbidden", "score", 2, 2).problems(log) == []


def test_apply_stack_blocks_problems(log):
    with pytest.raises(FilterError):
        apply_stack(log, [F("mandatory", "tag", 0, 1)])


def test_value_filter_vs_range_on_string_column(log):
    # Attribute nilai persis dengan angka -> 0 case (tipe ikut menentukan); rentang mengonversi.
    assert len(AttributeFilter(mode="mandatory", column="case:amt", values=(100,)).apply(log)) == 0
    assert cases_of(F("mandatory", "case:amt", 100, 100).apply(log)) == {"R1"}


def test_stack_combination(log):
    res = apply_stack(log, [F("mandatory", "case:amt", 100, 300), F("keep_selected", "score", 2, None)])
    assert cases_of(res.df) == {"R1", "R2"} and len(res.df) == 2


# ================================================================ JSON & teks
def test_json_round_trip():
    stack = [F("keep_selected", "case:amt", 10000, 20000), F("mandatory", "score", None, 2.5),
             F("forbidden", "x", -1.5, None)]
    text = stack_to_json(stack)
    d = json.loads(text)
    assert d["filters"][0] == {"type": "attribute_range", "mode": "keep_selected",
                               "params": {"column": "case:amt", "min": 10000, "max": 20000}}
    assert d["filters"][1]["params"]["min"] is None
    back = stack_from_json(text)
    assert back == stack
    assert isinstance(back[0].min, int) and isinstance(back[1].max, float)


@pytest.mark.parametrize("params", [
    {"column": "a", "min": "1", "max": None},
    {"column": "a", "min": True, "max": None},
    {"column": 1, "min": 1, "max": None},
    {"column": "a", "min": 1},
    {"column": "a", "min": 1, "max": 2, "extra": 0},
])
def test_json_invalid(params):
    with pytest.raises(FilterError):
        filter_from_dict({"type": "attribute_range", "mode": "mandatory", "params": params})


def test_describe_label():
    assert (F("mandatory", "case:amt", 10000, 20000).label()
            == "Attribute rentang mandatory · case:amt ∈ [10.000; 20.000] [level case]")
    assert (F("keep_selected", "score", 1.5, None).label()
            == "Attribute rentang keep selected · score ∈ [1,5; tanpa batas] [level event]")
    assert F("keep_selected", "").describe() == ("Attribute rentang keep selected · (kolom belum dipilih) ∈ "
                                                 "[tanpa batas; tanpa batas]")

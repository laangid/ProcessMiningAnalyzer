"""Test statistik log aktif (analyzer/stats.py): Global, Activity, Resource, Attribute, varian, case.

Semua angka yang diharapkan dihitung tangan dari DataFrame kecil dan log sintetis.
"""

import os
import sys
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import synthetic_log as syn  # noqa: E402
from analyzer import stats as S  # noqa: E402
from analyzer.mapping import HELPER_COLS, ColumnMapping, auto_mapping, normalize  # noqa: E402

CASE, ACT, TIME, RES = "case:concept:name", "concept:name", "time:timestamp", "org:resource"
T0 = datetime(2020, 1, 1, tzinfo=timezone.utc)


def ts(days):
    return pd.Timestamp(T0) + pd.Timedelta(days=days)


def mini_raw():
    """c1: A,B (1 hari) · c2: A,C,B (3 hari). Tanpa org:resource; ada org:group, lab, case:region."""
    return pd.DataFrame({
        CASE: ["c1", "c1", "c2", "c2", "c2"],
        ACT: ["A", "B", "A", "C", "B"],
        TIME: [ts(0), ts(1), ts(0), ts(2), ts(3)],
        "org:group": ["G1", "G2", "G1", " ", "G3"],
        "lab": [1.0, 2.0, np.nan, 4.0, 1.0],
        "case:region": ["X", "X", "Y", "Y", "Y"],
    })


def mini(resource=None):
    raw = mini_raw()
    m = ColumnMapping(CASE, ACT, TIME, resource)
    return normalize(raw, m).df


@pytest.fixture(scope="module")
def syn_df():
    raw = syn.build_dataframe()
    return normalize(raw, auto_mapping(raw.columns)).df


@pytest.fixture(scope="module")
def syn_stats(syn_df):
    return S.compute_log_stats(syn_df, resource_mapped=True, revision=7)


def rows(vs):
    """ValueStats -> {nilai atau '(kosong)': (n_events, n_cases)}."""
    t = vs.table
    return {(S.EMPTY_LABEL if e else v): (ne, nc) for v, e, ne, nc in
            zip(t["value"], t["is_empty"], t["n_events"], t["n_cases"])}


# ================================================================ Global
def test_global_mini():
    st = S.compute_log_stats(mini(), resource_mapped=False)
    g = st.glob
    assert (g.n_cases, g.n_events, g.n_activities, g.n_variants) == (2, 5, 3, 2)
    assert g.n_attributes == 6                    # 6 kolom asli, tanpa kolom bantu
    assert g.start == ts(0) and g.end == ts(3)
    assert g.dur_mean == pytest.approx(2.0) and g.dur_median == pytest.approx(2.0)
    assert (g.dur_min, g.dur_max) == (pytest.approx(1.0), pytest.approx(3.0))
    assert (g.ev_mean, g.ev_min, g.ev_max) == (2.5, 2, 3)


def test_global_synthetic(syn_stats):
    g = syn_stats.glob
    assert (g.n_cases, g.n_events, g.n_activities, g.n_variants) == (11, 44, 7, 9)
    exp = syn.expected_durations()
    assert g.dur_mean == pytest.approx(sum(exp.values()) / 11)        # 62 / 11 hari
    assert (g.dur_min, g.dur_max) == (pytest.approx(1), pytest.approx(12))
    assert (g.ev_min, g.ev_max) == (3, 7)


# ================================================================ Activity / Resource
def test_activity_synthetic(syn_stats):
    r = rows(syn_stats.activities)
    assert r["A_Create Application"] == (11, 11)
    assert r[syn.FRAUD] == (16, 4)
    assert r["O_Accepted"] == (6, 5)              # S01 punya 2 event O_Accepted, case dihitung sekali
    t = syn_stats.activities.table
    assert t["n_events"].sum() == 44
    assert t["n_events"].is_monotonic_decreasing
    fraud = t[t["value"] == syn.FRAUD].iloc[0]
    assert fraud["pct_events"] == pytest.approx(100 * 16 / 44)
    assert fraud["pct_cases"] == pytest.approx(100 * 4 / 11)
    assert t["pct_cases"].sum() > 100             # satu case memuat beberapa aktivitas


def test_resource_synthetic_with_empty(syn_stats):
    r = rows(syn_stats.resources)
    assert r["User_1"] == (19, 11)
    assert r[S.EMPTY_LABEL] == (2, 1)             # S09: None dan "" digabung
    assert syn_stats.resources.n_empty_events == 2


def test_resource_unmapped_is_unavailable():
    st = S.compute_log_stats(mini(), resource_mapped=False)
    assert isinstance(st.resources, S.Unavailable)
    assert "tidak dipetakan" in st.resources.reason


def test_resource_mapped_from_group():
    st = S.compute_log_stats(mini("org:group"), resource_mapped=True)
    assert rows(st.resources) == {"G1": (2, 2), "G2": (1, 1), "G3": (1, 1), S.EMPTY_LABEL: (1, 1)}


# ================================================================ Attribute
def test_attribute_with_empty_and_numeric():
    a = S.attribute_stats(mini(), "lab")
    assert rows(a) == {1.0: (2, 2), 2.0: (1, 1), 4.0: (1, 1), S.EMPTY_LABEL: (1, 1)}
    assert a.n_unique == 3 and a.n_empty_events == 1 and not a.case_level
    assert a.table["value"].iloc[0] == 1.0        # frekuensi tertinggi di atas


def test_attribute_case_level():
    a = S.attribute_stats(mini(), "case:region")
    assert a.case_level
    assert rows(a) == {"X": (2, 1), "Y": (3, 1)}  # jumlah case = case unik, bukan jumlah event
    assert list(a.table["pct_cases"]) == [50.0, 50.0]


def test_attribute_rejects_helper_columns():
    for c in HELPER_COLS:
        with pytest.raises(KeyError):
            S.attribute_stats(mini(), c)


def test_attribute_limit_keeps_empty_row():
    df = mini()
    a = S.value_frequency(df, "lab", limit=1)
    assert a.truncated and a.n_unique == 3 and a.n_shown_values == 1
    assert S.EMPTY_LABEL in rows(a)


def test_value_tie_break_deterministic():
    df = mini()
    a = S.attribute_stats(df, "case:region")
    b = S.attribute_stats(df.iloc[::-1].reset_index(drop=True), "case:region")
    assert list(a.table["value"]) == list(b.table["value"])


# ================================================================ Varian
def test_variants_synthetic_numbering(syn_stats):
    v = syn_stats.variants
    assert len(v) == 9 and v["n_cases"].sum() == 11
    assert list(v["variant"]) == list(range(1, 10))
    # dua varian dengan 2 case: tie-break leksikografis -> "O_Accepted" < "W_Assess ..."
    assert v.iloc[0]["activities"] == ("A_Create Application", "O_Accepted", "O_Cancelled")
    assert v.iloc[1]["activities"] == ("A_Create Application",) + (syn.FRAUD,) * 4
    assert list(v["n_cases"][:2]) == [2, 2] and list(v["n_events"][:2]) == [3, 5]
    singles = [tuple(a) for a in v["activities"][2:]]
    assert singles == sorted(singles)
    assert v.iloc[0]["pct_cases"] == pytest.approx(100 * 2 / 11)


def test_variant_order_independent_of_case_order(syn_df):
    a = S.compute_log_stats(syn_df, True).variants
    renamed = syn_df.assign(**{CASE: "z" + syn_df[CASE]})   # urutan case ID berubah
    b = S.compute_log_stats(renamed, True).variants
    pd.testing.assert_frame_equal(a, b)


def test_variant_text():
    assert S.variant_text(("A", "B, C")) == "A → B, C"


# ================================================================ Daftar case & trace
def test_case_list_synthetic(syn_stats):
    c = syn_stats.cases.set_index("case_id")
    assert len(c) == 11
    exp = syn.expected_durations()
    for cid, d in exp.items():
        assert c.loc[cid, "duration_days"] == pytest.approx(d)
    assert c.loc["S04_fraud_scheduled_twice_complete_once", "n_events"] == 7
    assert c.loc["S08_accept_then_cancel_end", "variant"] == 1
    assert c.loc["S11_same_timestamp_tie", "variant"] == 1
    assert set(syn_stats.cases_of_variant(2)["case_id"]) == {"S05_fraud_two_complete_diff_resource",
                                                            "S06_fraud_two_complete_same_resource"}
    assert len(syn_stats.cases_of_variant(None)) == 11


def test_trace_keeps_file_order_on_tie(syn_stats):
    t = syn_stats.trace("S11_same_timestamp_tie")
    assert list(t[ACT]) == ["A_Create Application", "O_Accepted", "O_Cancelled"]
    assert syn_stats.trace("tidak-ada").empty


def test_non_contiguous_rows_still_correct(syn_df):
    shuffled = syn_df.sample(frac=1, random_state=3).sort_values(["_event_idx"], kind="mergesort")
    st = S.compute_log_stats(shuffled.reset_index(drop=True), True)
    assert st.row_order is not None
    ref = S.compute_log_stats(syn_df, True)
    assert st.glob.n_variants != 0
    t = st.trace("S04_fraud_scheduled_twice_complete_once")
    assert list(t["_event_idx"]) == list(range(7))
    # varian sama dengan log terurut (urutan antar case tidak berpengaruh)
    pd.testing.assert_frame_equal(st.variants, ref.variants)


def test_case_detail_columns():
    df = mini("org:group")
    assert S.case_attribute_columns(df) == ["case:region"]
    cols = S.event_columns(df)
    assert cols[:3] == [ACT, TIME, RES]
    assert CASE not in cols and "case:region" not in cols and not set(HELPER_COLS) & set(cols)
    assert "org:group" in cols and "lab" in cols
    st = S.compute_log_stats(df, True)
    attrs = S.case_attributes(st.trace("c2"))
    assert list(attrs["attribute"]) == ["case:region"] and list(attrs["value"]) == ["Y"]


def test_case_attributes_empty_when_only_case_id(syn_stats):
    assert S.case_attributes(syn_stats.trace("S01_accepted_twice")).empty


# ================================================================ cache per revision
def test_revision_cache_rejects_stale(syn_df):
    cache = S.RevisionCache()
    old = S.compute_log_stats(syn_df, True, revision=1)
    new = S.compute_log_stats(syn_df, True, revision=2)
    assert cache.offer(new, current_revision=2)
    assert not cache.offer(old, current_revision=2)           # selesai belakangan, revision lama -> dibuang
    assert cache.get(2) is new and cache.get(1) is None
    assert cache.offer_attribute(2, "org:resource", "hasil", current_revision=2)
    assert not cache.offer_attribute(1, "lifecycle:transition", "basi", current_revision=2)
    assert cache.get_attribute("org:resource", 2) == "hasil"
    assert cache.get_attribute("lifecycle:transition", 2) is None
    # revision naik: hasil lama tidak lagi dikembalikan
    assert cache.get(3) is None and cache.get_attribute("org:resource", 3) is None
    newer = S.compute_log_stats(syn_df, True, revision=3)
    assert cache.offer(newer, current_revision=3) and cache.attributes == {}


def test_limit_on_ties_takes_smallest_values():
    df = pd.DataFrame({CASE: list("abcdef"), "x": ["e", "b", "f", "a", "d", "c"], "n": [5, 30, 2, 100, 7, 1]})
    a = S.value_frequency(df, "x", limit=3)
    assert list(a.table["value"]) == ["a", "b", "c"] and a.truncated and a.n_unique == 6
    b = S.value_frequency(df, "n", limit=3)
    assert list(b.table["value"]) == [1, 2, 5]           # urutan numerik, bukan teks ("100" < "2")
    df2 = pd.DataFrame({CASE: list("abcd"), "x": ["z", "z", "y", "q"]})
    assert list(S.value_frequency(df2, "x", limit=2).table["value"]) == ["z", "q"]


def test_global_rows_formatted():
    st = S.compute_log_stats(mini(), resource_mapped=False)
    r = dict(S.global_rows(st.glob))
    assert r["Case"] == "2" and r["Durasi case: rata-rata"] == "2,00 hari"
    assert r["Event per case: rata-rata"] == "2,50" and r["Mulai"] == "2020-01-01 00:00:00 UTC"


def test_natural_order_unicode_path_matches_object_sort():
    """Jalur sort <U (melepas GIL) harus identik dengan argsort object (perbandingan str Python)."""
    rng = np.random.default_rng(7)
    words = [f"ApplState_{x}" for x in rng.integers(10**9, 2 * 10**9, 5_000)]
    words += ["Äb", "ab", "Ab", "a b", "é", "z", "10", "9", "\U0001F600", "\uffff", "x\x00y", " lead"]
    vals = np.array(words, dtype=object)
    assert S._unicode_order(vals) is not None
    assert np.array_equal(S._natural_order(vals), np.argsort(vals, kind="stable"))


@pytest.mark.parametrize("extra", [[5], ["akhir\x00"], [None]])
def test_natural_order_falls_back_for_non_text(extra):
    vals = np.array([f"v{i}" for i in range(2_000)] + extra, dtype=object)
    assert S._unicode_order(vals) is None
    if extra == ["akhir\x00"]:
        assert np.array_equal(S._natural_order(vals), np.argsort(vals, kind="stable"))


def test_value_frequency_order_same_with_unicode_sort(monkeypatch):
    rng = np.random.default_rng(3)
    ids = [f"E{x}" for x in rng.permutation(3_000)] + ["E1", "E1", "E2"]
    df = pd.DataFrame({CASE: [f"c{i % 40}" for i in range(len(ids))], "eid": ids})
    fast = S.value_frequency(df, "eid").table
    monkeypatch.setattr(S, "_unicode_order", lambda v: None)
    slow = S.value_frequency(df, "eid").table
    pd.testing.assert_frame_equal(fast, slow)

"""Test filter Follower (analyzer/filters.py).

1. Ekspektasi tangan pada fixture in-memory (tests/filter_fixtures.py).
2. Perbandingan dengan oracle brute-force (loop Python, hanya di test) pada ratusan log acak.
3. Perbandingan dengan filter PM4Py untuk mode tanpa syarat atribut.
"""

import json
import os
import sys
import warnings

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import filter_fixtures as fx  # noqa: E402
from analyzer import filters as F  # noqa: E402

warnings.filterwarnings("ignore")
ALL = set(fx.CASES)
MODES = ["eventually", "directly", "never_eventually", "never_directly"]


@pytest.fixture(scope="module")
def log():
    return fx.fixture_log()


def fol(mode, ref, follower, column=None, relation=None):
    return F.FollowerFilter(mode=mode, reference=tuple(ref), follower=tuple(follower),
                            condition_column=column, relation=relation)


def run(log, *args, **kw):
    return fx.cases_of(fol(*args, **kw).apply(log))


# ---------------------------------------------------------------- ekspektasi tangan
EXPECT_AB = {
    ("eventually", None): {"F01", "F02", "F03", "F04", "F05", "F10"},
    ("directly", None): {"F01", "F03", "F04", "F05", "F10"},
    ("eventually", "same"): {"F02", "F03", "F05", "F10"},
    ("eventually", "different"): {"F01", "F03"},
    ("directly", "same"): {"F10"},
    ("directly", "different"): {"F01", "F03"},
}


@pytest.mark.parametrize("mode,relation", list(EXPECT_AB))
def test_a_to_b_by_hand(log, mode, relation):
    col = fx.RES if relation else None
    expect = EXPECT_AB[(mode, relation)]
    assert run(log, mode, ["A"], ["B"], col, relation) == expect
    # never = negasi dengan syarat yang sama
    assert run(log, "never_" + mode, ["A"], ["B"], col, relation) == ALL - expect


def test_different_uses_second_distinct_value(log):
    # F03: A(r1) A(r2) B(r1) -> A pertama bernilai sama dengan B, tetapi A kedua (r2) beda -> lolos
    assert "F03" in run(log, "eventually", ["A"], ["B"], fx.RES, "different")
    # F10: B(r2) A(r1) B(r1) -> B(r2) sebelum A tidak dihitung -> tidak lolos
    assert "F10" not in run(log, "eventually", ["A"], ["B"], fx.RES, "different")


def test_empty_values_ignored_for_same_and_different(log):
    # F04: A tanpa resource -> tidak sama, tidak beda
    for rel in ("same", "different"):
        assert "F04" not in run(log, "eventually", ["A"], ["B"], fx.RES, rel)
        assert "F04" in run(log, "never_eventually", ["A"], ["B"], fx.RES, rel)
    # F05: A(r1) B(kosong) B(r1): pasangan dengan B kosong diabaikan
    assert "F05" in run(log, "eventually", ["A"], ["B"], fx.RES, "same")
    assert "F05" not in run(log, "eventually", ["A"], ["B"], fx.RES, "different")
    assert "F05" not in run(log, "directly", ["A"], ["B"], fx.RES, "same")


def test_same_activity_twice(log):
    assert run(log, "eventually", ["A"], ["A"]) == {"F03", "F08"}        # F01/F07 hanya sekali
    assert run(log, "directly", ["A"], ["A"]) == {"F03"}
    assert run(log, "eventually", ["A"], ["A"], fx.RES, "same") == {"F08"}
    assert run(log, "eventually", ["A"], ["A"], fx.RES, "different") == {"F03"}


def test_directly_after_keep_selected_uses_pruned_order(log):
    keep = F.AttributeFilter(mode="keep_selected", column=fx.LIFE, values=("complete",))
    out = F.apply_stack(log, [keep, fol("directly", ["A"], ["A"])]).df
    assert fx.cases_of(out) == {"F03", "F08"}   # X (start) di F08 sudah dipangkas


def test_multiple_values_and_whole_traces(log):
    out = fol("eventually", ["A", "C"], ["B", "X"]).apply(log)
    assert fx.cases_of(out) == {"F01", "F02", "F03", "F04", "F05", "F08", "F10"}
    assert len(out) == sum(len(fx.CASES[c]) for c in fx.cases_of(out))   # trace utuh
    assert fol("eventually", ["A"], ["B"]).level == "case"


def test_other_condition_column(log):
    # lab: F01 B=L1, A=L0 -> beda; spasi/None di posisi 2 diabaikan
    assert "F01" in run(log, "eventually", ["A"], ["B"], "lab", "different")
    assert run(log, "eventually", ["A"], ["B"], "case:region", "same") == EXPECT_AB[("eventually", None)]
    assert run(log, "eventually", ["A"], ["B"], "case:region", "different") == set()


def test_problems_and_notes(log):
    assert fol("eventually", [], ["B"]).problems(log) == ["Belum ada aktivitas referensi terpilih."]
    assert fol("eventually", ["A"], []).problems(log) == ["Belum ada aktivitas follower terpilih."]
    assert fol("eventually", ["A"], ["B"], "nope", "same").problems(log) == [
        "Kolom syarat atribut 'nope' tidak ada di log."]
    assert fol("eventually", ["A"], ["B"], fx.RES, "kira2").problems(log) == ["Syarat atribut harus 'sama' atau 'beda'."]
    assert "case ID" in fol("eventually", ["A"], ["B"], fx.CASE, "same").problems(log)[0]
    assert fol("eventually", ["a"], ["B"]).notes(log) == ["Aktivitas referensi tidak ada di log input filter ini: a."]
    assert len(fol("eventually", ["a"], ["B"]).apply(log)) == 0


def test_describe(log):
    f = fol("eventually", ["W_Assess potential fraud"], ["W_Assess potential fraud"], fx.RES, "same")
    assert f.label() == ("Follower eventually follows · W_Assess potential fraud → W_Assess potential fraud; "
                         "org:resource sama [level case]")


def test_empty_input(log):
    assert len(fol("never_eventually", ["A"], ["B"]).apply(log.iloc[0:0])) == 0


# ---------------------------------------------------------------- oracle brute-force
@pytest.mark.parametrize("seed", range(40))
def test_matches_bruteforce_oracle(seed):
    df = fx.random_log(seed)
    if seed % 3 == 0:   # posisi setelah keep selected: buang sebagian event lebih dulu
        df = F.AttributeFilter(mode="keep_selected", column=fx.ACT, values=("A", "B", "C")).apply(df)
    combos = [(["A"], ["B"]), (["A"], ["A"]), (["A", "C"], ["B", "A"])]
    for ref, f in combos:
        for mode in MODES:
            for col, rel in [(None, None), (fx.RES, "same"), (fx.RES, "different")]:
                got = run(df, mode, ref, f, col, rel)
                assert got == fx.oracle_follower(df, mode, ref, f, col, rel), (seed, mode, ref, f, rel)


# ---------------------------------------------------------------- pembanding PM4Py
@pytest.mark.parametrize("seed", range(5))
@pytest.mark.parametrize("mode", MODES)
def test_no_condition_matches_pm4py(seed, mode):
    import pm4py
    df = fx.random_log(seed)
    rel = [(a, b) for a in ("A", "C") for b in ("B", "A")]
    fn = pm4py.filter_directly_follows_relation if mode.endswith("directly") else pm4py.filter_eventually_follows_relation
    ref = fn(df, rel, retain=not mode.startswith("never_"), case_id_key=fx.CASE)
    assert fol(mode, ["A", "C"], ["B", "A"]).apply(df).index.equals(ref.index)


# ---------------------------------------------------------------- serialisasi
def test_json_roundtrip_follower():
    stack = [fol("eventually", ["W_Assess potential fraud"], ["W_Assess potential fraud"]),
             fol("never_directly", ["A", "B"], ["C"], fx.RES, "different")]
    text = F.stack_to_json(stack)
    assert F.stack_from_json(text) == stack
    d = json.loads(text)["filters"]
    assert d[0]["params"] == {"reference": ["W_Assess potential fraud"], "follower": ["W_Assess potential fraud"],
                              "condition": None}
    assert d[1]["params"]["condition"] == {"column": fx.RES, "relation": "different"}
    with pytest.raises(F.FilterError, match="relation"):
        F.stack_from_dict({"schema": F.SCHEMA, "version": 1, "filters": [
            {"type": "follower", "mode": "eventually",
             "params": {"reference": ["A"], "follower": ["B"], "condition": {"column": "x", "relation": "sama"}}}]})

"""Test kerangka filter (analyzer/filters.py) dan integrasinya dengan LogSession.

Nilai, serialisasi, penerapan stack, penolakan hasil revision lama, dan log aktif 0 case.
"""

import json
import os
import sys
from dataclasses import dataclass

import numpy as np
import pandas as pd
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import filter_fixtures as fx  # noqa: E402
from analyzer import filters as F  # noqa: E402
from analyzer.export import export_active_log, export_cases, export_variants  # noqa: E402
from analyzer.loader import RawLog  # noqa: E402
from analyzer.mapping import auto_mapping  # noqa: E402
from analyzer.session import LogSession  # noqa: E402
from analyzer.stats import attribute_stats, compute_log_stats, global_rows  # noqa: E402


@dataclass(frozen=True)
class KeepCases(F.LogFilter):
    """Filter uji sederhana (tidak didaftarkan): pertahankan case tertentu."""
    TYPE = "_test_keep"
    TITLE = "Uji"
    MODES = {"keep": "keep"}
    cases: tuple = ()

    def describe(self):
        return f"Uji keep {','.join(self.cases)}"

    def apply(self, df):
        return df[df[fx.CASE].isin(self.cases)]

    def params(self):
        return {"cases": list(self.cases)}


def session():
    raw_df = fx.fixture_raw()
    s = LogSession()
    s.load(RawLog(df=raw_df, path="fixture.xes"), auto_mapping(raw_df.columns))
    return s


# ---------------------------------------------------------------- nilai
def test_clean_value_types():
    assert F.clean_value(np.int64(3)) == 3 and type(F.clean_value(np.int64(3))) is int
    assert type(F.clean_value(np.float64(2.0))) is float
    assert F.clean_value(np.nan) is F.EMPTY
    assert F.clean_value(None) is F.EMPTY
    assert F.clean_value(pd.NaT) is F.EMPTY
    assert F.clean_value("  ") is F.EMPTY
    assert F.clean_value("(kosong)") == "(kosong)"      # teks asli, BUKAN sentinel
    assert F.clean_value(True) is True
    assert isinstance(F.clean_value(np.datetime64("2020-01-01")), pd.Timestamp)
    with pytest.raises(F.FilterError):
        F.clean_value([1, 2])


def test_clean_values_dedup_keeps_order_and_types():
    assert F.clean_values(["b", "a", "b", None, np.nan]) == ("b", "a", F.EMPTY)
    vals = F.clean_values([20, 20.0, "20"])
    assert [type(v) for v in vals] == [int, float, str]


@pytest.mark.parametrize("value", ["complete", "", 20, 20.0, 1.5, True, False, -3,
                                   pd.Timestamp("2021-06-01 10:00:00", tz="UTC"), None, "(kosong)"])
def test_value_json_roundtrip(value):
    enc = F.encode_value(value)
    back = F.decode_value(json.loads(json.dumps(enc)))
    expect = F.clean_value(value)
    assert back is F.EMPTY if expect is F.EMPTY else (back == expect and type(back) is type(expect))


def test_decode_rejects_unknown():
    with pytest.raises(F.FilterError):
        F.decode_value({"x": 1})
    with pytest.raises(F.FilterError):
        F.decode_value([1])


def test_value_mask_and_missing():
    df = fx.fixture_log()
    m = F.value_mask(df["Age"], (20, F.EMPTY))
    assert m.sum() == int(((df["Age"] == 20) | df["Age"].isna()).sum())
    assert F.value_mask(df["Age"], ("20",)).sum() == 0          # tipe ikut menentukan
    lab_empty = F.value_mask(df["lab"], (F.EMPTY,))
    assert lab_empty.sum() == 2                                   # None dan spasi
    assert F.missing_values(df[fx.ACT], ("A", "Z", "a")) == ["Z", "a"]  # case-sensitive
    assert F.missing_values(df[fx.CASE], (F.EMPTY,)) == [F.EMPTY]


def test_values_text():
    assert F.values_text(("a", F.EMPTY)) == "a, (kosong)"
    assert F.values_text(("a", "b", "c", "d", "e")) == "a, b, c (+2 nilai)"


# ---------------------------------------------------------------- stack JSON
def test_stack_json_errors():
    with pytest.raises(F.FilterError, match="JSON tidak valid"):
        F.stack_from_json("{")
    with pytest.raises(F.FilterError, match="Bukan file filter stack"):
        F.stack_from_json(json.dumps({"schema": "lain", "version": 1, "filters": []}))
    with pytest.raises(F.FilterError, match="Versi skema"):
        F.stack_from_json(json.dumps({"schema": F.SCHEMA, "version": 99, "filters": []}))
    with pytest.raises(F.FilterError, match="Tipe filter tidak dikenal"):
        F.stack_from_json(json.dumps({"schema": F.SCHEMA, "version": 1, "filters": [{"type": "x", "mode": "y"}]}))
    assert F.stack_from_json(F.stack_to_json([])) == []


# ---------------------------------------------------------------- session
def test_set_filters_and_zero_cases():
    s = session()
    rev = s.revision
    res = s.set_filters([KeepCases(mode="keep", cases=("F01", "F02"))])
    assert s.revision == rev + 1
    assert fx.cases_of(s.active) == {"F01", "F02"}
    assert s.filter_description() == ["Uji keep F01,F02 [level case]"]
    assert res.steps[0].n_cases == 2 and res.steps[0].n_events == 6
    st = s.filter_status()
    assert (st.active_cases, st.total_cases, st.active_events) == (2, 10, 6)

    res = s.set_filters([KeepCases(mode="keep", cases=("TIDAK_ADA",))])
    assert len(s.active) == 0
    assert res.steps[0].notes == ["Tidak ada case yang lolos filter ini."]
    st = s.filter_status()
    assert st.text() == "0 dari 10 case (0,00%) · 0 event"


def test_invalid_stack_keeps_active_log():
    s = session()
    s.set_filters([KeepCases(mode="keep", cases=("F01",))])
    rev, active = s.revision, s.active
    with pytest.raises(F.FilterError, match="Mode 'salah'"):
        s.set_filters([KeepCases(mode="salah", cases=("F02",))])
    assert s.revision == rev and s.active is active and len(s.filters) == 1


def test_commit_filters_rejects_stale_revision():
    s = session()
    base = s.revision
    stack = [KeepCases(mode="keep", cases=("F03",))]
    result = F.apply_stack(s.normalized.df, stack)
    s.set_filters([KeepCases(mode="keep", cases=("F01",))])   # stack lain terpasang selama "background"
    assert s.commit_filters(stack, result, base) is False
    assert fx.cases_of(s.active) == {"F01"}
    base = s.revision
    assert s.commit_filters(stack, F.apply_stack(s.normalized.df, stack), base) is True
    assert fx.cases_of(s.active) == {"F03"} and s.revision == base + 1


def test_new_log_resets_stack_and_rejects_old_result():
    s = session()
    base = s.revision
    stack = [KeepCases(mode="keep", cases=("F03",))]
    result = F.apply_stack(s.normalized.df, stack)
    s.set_filters(stack)
    raw_df = fx.fixture_raw()
    s.load(RawLog(df=raw_df, path="lain.xes"), auto_mapping(raw_df.columns))   # log/mapping baru
    assert s.filters == [] and s.last_apply.steps == [] and len(fx.cases_of(s.active)) == 10
    assert s.commit_filters(stack, result, base) is False


# ---------------------------------------------------------------- 0 case: statistik & ekspor
def test_stats_and_export_on_empty_active_log(tmp_path):
    df = fx.fixture_log().iloc[0:0]
    st = compute_log_stats(df, resource_mapped=True)
    rows = dict(global_rows(st.glob))
    assert rows["Case"] == "0" and rows["Event"] == "0" and rows["Durasi case: rata-rata"] == "–"
    assert len(st.variants) == 0 and len(st.cases) == 0
    assert len(attribute_stats(df, "Age").table) == 0
    assert export_cases(st, str(tmp_path / "c.csv")).n_rows == 0
    assert export_variants(st, str(tmp_path / "v.csv")).n_rows == 0
    assert export_active_log(df, str(tmp_path / "l.csv")).n_rows == 0

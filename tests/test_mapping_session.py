"""Test logika mapping/normalisasi (analyzer.mapping) dan LogSession (analyzer.session).

Memakai DataFrame kecil buatan + DataFrame log sintetis, tanpa GUI dan tanpa file.
"""

import os
import sys
from dataclasses import dataclass
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import synthetic_log as syn  # noqa: E402
from analyzer import core  # noqa: E402
from analyzer.filters import LogFilter  # noqa: E402
from analyzer.loader import RawLog  # noqa: E402
from analyzer.mapping import (HELPER_COLS, ColumnMapping, MappingError, auto_mapping,  # noqa: E402
                              duplicate_roles, mapping_problems, missing_roles, normalize, user_columns)
from analyzer.session import LogSession  # noqa: E402

CASE, ACT, TIME, RES = "case:concept:name", "concept:name", "time:timestamp", "org:resource"
T0 = datetime(2020, 1, 1, tzinfo=timezone.utc)


def ts(days):
    return pd.Timestamp(T0) + pd.Timedelta(days=days)


def small_df():
    """Log mini tanpa org:resource, dengan org:group (mirip Sepsis)."""
    return pd.DataFrame({
        CASE: ["c1", "c1", "c2", "c2", "c2"],
        ACT: ["A", "B", "A", "C", "B"],
        TIME: [ts(0), ts(1), ts(0), ts(2), ts(3)],
        "org:group": ["G1", "G2", "G1", " ", "G3"],
        "lab": [1.0, 2.0, np.nan, 4.0, 5.0],
    })


def raw(df, path="mem.xes"):
    return RawLog(df=df, path=path)


# ---------------------------------------------------------------- mapping otomatis
def test_auto_mapping_synthetic():
    m = auto_mapping(syn.build_dataframe().columns)
    assert m == ColumnMapping(CASE, ACT, TIME, RES)
    assert missing_roles(m) == [] and duplicate_roles(m) == []


def test_auto_mapping_does_not_guess_resource():
    m = auto_mapping(small_df().columns)
    assert m.resource is None            # org:group TIDAK ditebak
    assert m.case == CASE and m.activity == ACT and m.timestamp == TIME


def test_auto_mapping_missing_required():
    m = auto_mapping(["foo", TIME])
    assert missing_roles(m) == ["Case ID", "Activity"]


# ---------------------------------------------------------------- normalisasi dasar
def test_resource_not_mapped():
    norm = normalize(small_df(), auto_mapping(small_df().columns))
    assert RES not in norm.df.columns
    assert norm.n_dropped == 0
    assert "org:group" in norm.df.columns


def test_manual_resource_from_other_attribute():
    df = small_df()
    norm = normalize(df, ColumnMapping(CASE, ACT, TIME, "org:group"))
    out = norm.df
    assert RES in out.columns and "org:group" in out.columns      # atribut asli tetap ada
    assert out[RES].isna().sum() == 1                              # " " -> NA
    assert out["org:group"].tolist().count(" ") == 1               # nilai asli tidak diubah
    assert any("tidak punya resource" in w for w in norm.warnings)
    assert RES not in df.columns                                   # raw tidak diubah


def test_sorted_and_helper_columns():
    df = small_df().iloc[::-1].reset_index(drop=True)              # urutan file terbalik
    out = normalize(df, auto_mapping(df.columns)).df
    c2 = out[out[CASE] == "c2"]
    assert c2[ACT].tolist() == ["A", "C", "B"]
    assert c2["_event_idx"].tolist() == [0, 1, 2]
    assert out[TIME].dt.tz is not None


def test_tie_keeps_file_order_and_warns():
    df = pd.DataFrame({CASE: ["x", "x", "x"], ACT: ["A", "Z", "B"], TIME: [ts(0), ts(1), ts(1)]})
    norm = normalize(df, auto_mapping(df.columns))
    assert norm.df[ACT].tolist() == ["A", "Z", "B"]
    assert any("timestamp sama" in w for w in norm.warnings)


# ---------------------------------------------------------------- kolom dipakai ganda
@pytest.mark.parametrize("mapping", [
    ColumnMapping(CASE, CASE, TIME),                 # dua peran wajib
    ColumnMapping(CASE, ACT, TIME, ACT),             # Activity & Resource
])
def test_duplicate_column_rejected(mapping):
    assert duplicate_roles(mapping)
    with pytest.raises(MappingError, match="lebih dari satu peran"):
        normalize(small_df(), mapping)


def test_unknown_or_helper_column_rejected():
    assert mapping_problems(ColumnMapping(CASE, ACT, "tidak_ada"), small_df().columns)
    with pytest.raises(MappingError):
        normalize(small_df(), ColumnMapping(CASE, ACT, TIME, "_orig_pos"))


# ---------------------------------------------------------------- timestamp invalid
def test_timestamp_text_unparseable_rejected_with_count():
    df = small_df()
    df["waktu"] = ["2020-01-01 10:00", "bukan tanggal", "2020-01-02", "juga bukan", "2020-01-03"]
    with pytest.raises(MappingError, match="2 dari 5"):
        normalize(df, ColumnMapping(CASE, ACT, "waktu"))


def test_timestamp_text_parseable_accepted_as_utc():
    df = small_df()
    df["waktu"] = ["2020-01-01 10:00", "2020-01-01 11:00", "2020-01-02", "2020-01-02 01:00", "2020-01-03"]
    out = normalize(df, ColumnMapping(CASE, ACT, "waktu")).df
    assert str(out[TIME].dt.tz) == "UTC"
    assert "waktu" in out.columns and f"{TIME} (asli)" in out.columns


@pytest.mark.parametrize("col", ["lab"])
def test_numeric_column_never_timestamp(col):
    with pytest.raises(MappingError, match="angka/boolean"):
        normalize(small_df(), ColumnMapping(CASE, ACT, col))


def test_activity_column_as_timestamp_rejected():
    with pytest.raises(MappingError, match="5 dari 5"):
        normalize(small_df(), ColumnMapping(CASE, "org:group", ACT))


# ---------------------------------------------------------------- nilai wajib kosong
def test_empty_required_values_dropped_and_reported():
    df = pd.DataFrame({
        CASE: ["c1", None, "c1", "  ", "c2", "c2"],
        ACT: ["A", "B", np.nan, "D", "", "F"],
        TIME: [ts(0), ts(1), ts(2), pd.NaT, ts(4), ts(5)],
    })
    norm = normalize(df, auto_mapping(df.columns))
    assert norm.n_dropped == 4
    assert norm.dropped_by_role == {"Case ID": 2, "Activity": 2, "Timestamp": 1}
    assert len(norm.df) == 2
    assert "nan" not in set(norm.df[CASE]) and "None" not in set(norm.df[CASE])
    assert "nan" not in set(norm.df[ACT])
    assert any("4 dari 6 baris dibuang" in w for w in norm.warnings)


def test_all_rows_empty_rejected():
    df = pd.DataFrame({CASE: [None, None], ACT: ["A", "B"], TIME: [ts(0), ts(1)]})
    with pytest.raises(MappingError, match="Semua baris"):
        normalize(df, auto_mapping(df.columns))


# ---------------------------------------------------------------- tabrakan nama standar
def test_standard_name_taken_by_other_column_is_renamed():
    df = small_df()
    df["pasien"] = ["p1", "p1", "p2", "p2", "p2"]
    norm = normalize(df, ColumnMapping("pasien", ACT, TIME))
    out = norm.df
    assert norm.renamed == {CASE: f"{CASE} (asli)"}
    assert set(out[CASE]) == {"p1", "p2"}
    assert set(out[f"{CASE} (asli)"]) == {"c1", "c2"}     # data asli tidak hilang
    assert "pasien" in out.columns


def test_unmapped_resource_column_is_renamed():
    df = syn.build_dataframe()
    norm = normalize(df, ColumnMapping(CASE, ACT, TIME, None))
    assert RES not in norm.df.columns
    assert f"{RES} (asli)" in norm.df.columns


def test_rename_avoids_existing_names():
    df = small_df()
    df["pasien"] = "p"
    df[f"{CASE} (asli)"] = "sudah ada"
    norm = normalize(df, ColumnMapping("pasien", ACT, TIME))
    assert norm.renamed[CASE] == f"{CASE} (asli 2)"
    assert (norm.df[f"{CASE} (asli)"] == "sudah ada").all()


def test_helper_columns_hidden():
    out = normalize(small_df(), auto_mapping(small_df().columns)).df
    assert set(HELPER_COLS) <= set(out.columns)
    assert not set(HELPER_COLS) & set(user_columns(out))


# ---------------------------------------------------------------- LogSession
def test_session_active_equals_normalized_without_filters():
    s = LogSession()
    norm = s.load(raw(syn.build_dataframe()), auto_mapping(syn.build_dataframe().columns))
    assert s.filters == []
    assert s.active is norm.df
    st = s.filter_status()
    assert (st.active_cases, st.total_cases, st.case_pct) == (11, 11, 100.0)
    assert st.active_events == len(syn.build_dataframe())
    assert s.revision == 1


def test_session_remap_without_reparse():
    r = raw(small_df())
    s = LogSession()
    s.load(r, auto_mapping(r.df.columns))
    assert s.summary().resource_source is None
    s.load(r, ColumnMapping(CASE, ACT, TIME, "org:group"))
    assert s.raw is r                         # RawLog yang sama dipakai ulang
    assert s.summary().resource_source == "org:group"
    assert s.summary().n_cases == 2 and RES in s.active.columns
    assert s.revision == 2


def test_session_failed_load_keeps_previous_log():
    s = LogSession()
    good = raw(small_df(), "lama.xes")
    s.load(good, auto_mapping(good.df.columns))
    before = (s.raw, s.normalized, s.active, s.revision)
    bad = raw(small_df(), "baru.xes")
    with pytest.raises(MappingError):
        s.load(bad, ColumnMapping(CASE, ACT, "lab"))
    assert (s.raw, s.normalized, s.active, s.revision) == before
    assert s.summary().filename == "lama.xes"


def test_session_summary_and_durations_match_core():
    s = LogSession()
    s.load(raw(syn.build_dataframe()), auto_mapping(syn.build_dataframe().columns))
    sm = s.summary()
    assert (sm.n_cases, sm.n_activities) == (11, len(set(syn.build_dataframe()[ACT])))
    assert sm.time_range_text.endswith("(UTC)")
    assert "_orig_pos" not in sm.attributes and "_event_idx" not in sm.attributes
    assert any("tidak punya resource" in w for w in sm.warnings)        # S09
    assert any("timestamp sama" in w for w in sm.warnings)              # S11
    dur = core.case_durations(s.active)["duration_days"]
    for case, exp in syn.expected_durations().items():
        assert dur[case] == pytest.approx(exp)


@dataclass(frozen=True)
class _KeepCases(LogFilter):
    TYPE = "_test_keep_cases"
    TITLE = "Uji"
    MODES = {"keep": "keep"}
    ids: tuple = ()

    def apply(self, df):
        return df[df[CASE].isin(self.ids)]

    def describe(self):
        return f"keep {sorted(self.ids)}"


def test_session_filter_stack_reset_on_new_mapping():
    s = LogSession()
    s.load(raw(small_df()), auto_mapping(small_df().columns))
    s.set_filters([_KeepCases(mode="keep", ids=("c1",))])
    st = s.filter_status()
    assert (st.active_cases, st.total_cases, st.active_events) == (1, 2, 2)
    assert s.filter_description() == ["keep ['c1'] [level case]"]
    s.load(s.raw, s.mapping)                  # log/mapping baru -> filter stack di-reset
    assert s.filters == [] and s.filter_status().active_cases == 2

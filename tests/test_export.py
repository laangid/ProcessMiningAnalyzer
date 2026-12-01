"""Test ekspor CSV (analyzer/export.py): round-trip, format mesin, tanpa kolom bantu."""

import os
import sys

import pandas as pd
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import synthetic_log as syn  # noqa: E402
from analyzer import export as E  # noqa: E402
from analyzer import stats as S  # noqa: E402
from analyzer.mapping import HELPER_COLS, auto_mapping, normalize, user_columns  # noqa: E402

TIME = "time:timestamp"


@pytest.fixture(scope="module")
def syn_df():
    raw = syn.build_dataframe()
    df = normalize(raw, auto_mapping(raw.columns)).df
    df["note"] = "a, b; \"c\" é"          # koma, kutip, non-ASCII
    df["amount"] = 1234.5
    return df


@pytest.fixture(scope="module")
def syn_stats(syn_df):
    return S.compute_log_stats(syn_df, True)


def read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def test_default_filename():
    assert E.default_filename("sepsis_cases.xes.gz", "cases") == "sepsis_cases_daftar_case.csv"
    assert E.default_filename("BPI Challenge 2017.xes", "variants") == "BPI Challenge 2017_daftar_varian.csv"
    assert E.default_filename("x.XES", "log") == "x_log_aktif.csv"


def test_cases_round_trip(tmp_path, syn_stats):
    p = tmp_path / "c.csv"
    res = E.export_cases(syn_stats, str(p))
    data = read_bytes(p)
    assert data.startswith(b"\xef\xbb\xbf") and b"\r\n" not in data
    back = pd.read_csv(p, encoding="utf-8-sig")
    assert list(back.columns) == S.CASE_COLS and res.n_rows == len(back) == 11
    ref = syn_stats.cases[S.CASE_COLS]
    assert list(back["case_id"]) == list(ref["case_id"])
    assert list(back["variant"]) == list(ref["variant"])
    assert back["duration_days"].tolist() == pytest.approx(ref["duration_days"].tolist())
    assert back["start"].iloc[0] == "2016-01-01T08:00:00.000000+00:00"
    assert (pd.to_datetime(back["end"], utc=True) == ref["end"].reset_index(drop=True)).all()


def test_variants_round_trip(tmp_path, syn_stats):
    p = tmp_path / "v.csv"
    res = E.export_variants(syn_stats, str(p))
    back = pd.read_csv(p, encoding="utf-8-sig")
    assert list(back.columns) == S.VARIANT_COLS and len(back) == 9 and res.warnings == []
    assert back["activities"].iloc[0] == "A_Create Application → O_Accepted → O_Cancelled"
    split = [tuple(a.split(" → ")) for a in back["activities"]]
    assert split == list(syn_stats.variants["activities"])
    assert back["pct_cases"].iloc[0] == pytest.approx(100 * 2 / 11)


def test_variant_separator_clash_warns(tmp_path):
    df = pd.DataFrame({"case:concept:name": ["c"], "concept:name": ["A → B"],
                       TIME: [pd.Timestamp("2020-01-01", tz="UTC")]})
    st = S.compute_log_stats(normalize(df, auto_mapping(df.columns)).df, False)
    res = E.export_variants(st, str(tmp_path / "v.csv"))
    assert res.warnings and "pemisah" in res.warnings[0]


@pytest.mark.parametrize("chunk", [7, 100_000])
def test_active_log_round_trip(tmp_path, syn_df, chunk):
    p = tmp_path / "log.csv"
    msgs = []
    res = E.export_active_log(syn_df, str(p), msgs.append, chunk_rows=chunk)
    data = read_bytes(p)
    assert data.count(b"\xef\xbb\xbf") == 1 and data.startswith(b"\xef\xbb\xbf")   # BOM sekali saja
    assert msgs and msgs[-1] == "Ekspor log aktif: 44 / 44 baris"
    back = pd.read_csv(p, encoding="utf-8-sig", keep_default_na=False, na_values=[""])
    assert list(back.columns) == user_columns(syn_df)
    assert not set(HELPER_COLS) & set(back.columns)
    assert res.n_rows == len(back) == len(syn_df)
    assert (pd.to_datetime(back[TIME], utc=True) == syn_df[TIME].reset_index(drop=True)).all()
    assert back[TIME].str.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6}\+00:00").all()
    assert back["note"].iloc[0] == "a, b; \"c\" é"
    assert back["amount"].iloc[0] == 1234.5 and "1234.5" in data.decode("utf-8-sig")
    assert list(back["case:concept:name"]) == list(syn_df["case:concept:name"])
    assert back["org:resource"].isna().sum() == 2       # resource kosong S09 tetap kosong


def test_export_kind_requires_stats(tmp_path, syn_df):
    with pytest.raises(ValueError):
        E.export_kind("cases", str(tmp_path / "x.csv"), syn_df, None)

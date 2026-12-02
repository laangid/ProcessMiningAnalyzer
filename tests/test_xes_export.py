"""Ekspor XES deterministik + round-trip (A2b langkah 4).

Round-trip = ekspor -> read_xes_raw -> normalize (jalur impor biasa) -> case ID, jumlah
event, varian, timestamp, dan nilai atribut sama. File ditulis ke tmp_path pytest.
"""

import gzip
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

from analyzer import loader  # noqa: E402
from analyzer.export import EmptyLogError  # noqa: E402
from analyzer.filters import (AttributeFilter, PerformanceFilter, TimeframeFilter, apply_stack,  # noqa: E402
                              load_stack, stack_from_json)
from analyzer.loader import read_log_attributes, read_xes_raw  # noqa: E402
from analyzer.mapping import auto_mapping, normalize, user_columns  # noqa: E402
from analyzer.stats import compute_log_stats  # noqa: E402
from analyzer.xes_export import ATTR_FILTER_STACK, ATTR_SOURCE, default_xes_filename, export_xes  # noqa: E402
from filter_fixtures import ACT, CASE, LIFE, RES, TIME, fixture_log  # noqa: E402

SYNTHETIC = os.path.join(ROOT, "data", "synthetic_edge_cases.xes")
RECIPES = os.path.join(ROOT, "docs", "resep")
T0 = datetime(2020, 1, 1, tzinfo=timezone.utc)


def load(path) -> pd.DataFrame:
    raw = read_xes_raw(path)
    return normalize(raw.df, auto_mapping(raw.df.columns)).df


@pytest.fixture(scope="module")
def synthetic():
    return load(SYNTHETIC)


def tricky_log() -> pd.DataFrame:
    """Nilai sulit: karakter XML khusus, unicode, int, bool, float inf, µs, string kosong."""
    rows = []
    specials = ['a & b', '<tag>', 'kutip "ganda"', "baris\nbaru", "tab\tdi sini", "Ünïcødé → ✓", "", "  "]
    for k in range(8):
        for i in range(3):
            rows.append({
                CASE: f"K&<{k}>" if k == 0 else f"K{k}", ACT: specials[(k + i) % len(specials)] or "kosong",
                TIME: T0 + timedelta(hours=i, microseconds=123 if k == 1 else 0), RES: f"r{i}",
                LIFE: "complete", "txt": specials[(k * 3 + i) % len(specials)],
                "n_int": k * 10 + i, "flag": bool((k + i) % 2), "amount": [1.5, float("inf"), 1e20][i],
                "case:kind": "x" if k % 2 else "y", "case:n": k,
            })
    raw = pd.DataFrame(rows)
    return normalize(raw, auto_mapping(raw.columns)).df


def assert_round_trip(df: pd.DataFrame, path: str, exact_dtypes: bool = True, filters=()):
    export_xes(df, path, filters=filters, source="uji.xes")
    back = load(path)
    a, b = df.reset_index(drop=True), back.reset_index(drop=True)
    assert sorted(user_columns(a)) == sorted(user_columns(b))
    assert a[CASE].tolist() == b[CASE].tolist()                       # urutan case & event sama
    for c in user_columns(a):
        if exact_dtypes:
            assert a[c].dtype == b[c].dtype, c
        assert a[c].equals(b[c]) or ((a[c] == b[c]) | (a[c].isna() & b[c].isna())).all(), c
    va = compute_log_stats(a, resource_mapped=True).variants
    vb = compute_log_stats(b, resource_mapped=True).variants
    assert va["activities"].tolist() == vb["activities"].tolist()
    assert va["n_cases"].tolist() == vb["n_cases"].tolist()
    return back


# ================================================================ round-trip
@pytest.mark.parametrize("ext", [".xes", ".xes.gz"])
def test_round_trip_synthetic_without_filter(synthetic, tmp_path, ext):
    assert_round_trip(synthetic, str(tmp_path / f"syn{ext}"))


@pytest.mark.parametrize("recipe", ["11_15.json", "11_22.json"])
def test_round_trip_synthetic_with_recipe(synthetic, tmp_path, recipe):
    path = os.path.join(RECIPES, recipe)
    if not os.path.exists(path):
        pytest.skip(f"resep {recipe} tidak ada")
    stack = load_stack(path)
    active = apply_stack(synthetic, stack).df
    if not len(active):
        pytest.skip("resep menghasilkan 0 case di log sintetis")
    out = str(tmp_path / "syn_f.xes.gz")
    assert_round_trip(active, out, filters=stack)
    attrs = read_log_attributes(out)
    assert stack_from_json(attrs[ATTR_FILTER_STACK]) == stack


def test_round_trip_fixture_types(tmp_path):
    # Age float + NaN, datetime 'when', case:region, string kosong/spasi, resource kosong
    back = assert_round_trip(fixture_log(), str(tmp_path / "fx.xes"))
    assert back["lab"].tolist() == fixture_log()["lab"].tolist()


def test_round_trip_tricky_values(tmp_path):
    df = tricky_log()
    back = assert_round_trip(df, str(tmp_path / "tricky.xes"))
    assert back.loc[back[CASE] == "K1", TIME].iloc[0].microsecond == 123
    assert back["amount"].tolist()[:3] == [1.5, float("inf"), 1e20]
    assert back["flag"].tolist() == df["flag"].tolist()
    assert "baris\nbaru" in set(back["txt"]) and "" in set(back["txt"]) and "  " in set(back["txt"])


def test_case_attribute_written_at_trace_level(tmp_path):
    path = str(tmp_path / "t.xes")
    export_xes(tricky_log(), path)
    text = open(path, encoding="utf-8").read()
    assert '\t\t<string key="kind" value="y"/>\n' in text and "case:kind" not in text
    assert text.count('<int key="n" ') == 8                          # sekali per trace


def test_case_attribute_not_constant_warns(tmp_path):
    df = tricky_log()
    df.loc[df.index[1], "case:kind"] = "lain"
    res = export_xes(df, str(tmp_path / "t.xes"))
    assert any("tidak konstan di 1 case" in w for w in res.warnings)


# ================================================================ determinisme
@pytest.mark.parametrize("ext", [".xes", ".xes.gz"])
def test_byte_identical_repeat(synthetic, tmp_path, ext):
    stack = [AttributeFilter(mode="keep_selected", column=LIFE, values=("complete",))]
    active = apply_stack(synthetic, stack).df
    p1, p2 = str(tmp_path / f"a{ext}"), str(tmp_path / f"b{ext}")
    export_xes(active, p1, filters=stack, source="synthetic_edge_cases.xes")
    export_xes(active.copy(), p2, filters=stack, source="synthetic_edge_cases.xes")
    b1, b2 = open(p1, "rb").read(), open(p2, "rb").read()
    assert b1 == b2
    if ext == ".xes.gz":
        assert b1[4:8] == b"\x00\x00\x00\x00"                        # gzip mtime = 0
        assert not (b1[3] & 0x08)                                     # tanpa nama file di header
        plain = str(tmp_path / "c.xes")
        export_xes(active, plain, filters=stack, source="synthetic_edge_cases.xes")
        assert gzip.decompress(b1) == open(plain, "rb").read()


def test_file_format_details(tmp_path):
    path = str(tmp_path / "t.xes")
    export_xes(tricky_log(), path, source='a&b "c".xes')
    data = open(path, "rb").read()
    assert b"\r\n" not in data and data.startswith(b'<?xml version="1.0" encoding="UTF-8"?>\n')
    text = data.decode("utf-8")
    assert 'value="K&amp;&lt;0&gt;"' in text and "&#10;" in text and "&#9;" in text and "&quot;" in text
    assert '<float key="amount" value="INF"/>' in text and '<boolean key="flag" value="true"/>' in text
    assert '<int key="n_int" value="0"/>' in text
    assert "_orig_pos" not in text and "_event_idx" not in text
    assert "T00:00:00.000123+00:00" in text and "2020-01-01T00:00:00.000+00:00" not in text  # µs per kolom
    attrs = read_log_attributes(path)
    assert attrs[ATTR_SOURCE] == 'a&b "c".xes'
    assert json.loads(attrs[ATTR_FILTER_STACK])["filters"] == []


def test_control_characters_replaced_and_reported(tmp_path):
    df = tricky_log()
    df.loc[df.index[0], "txt"] = "bel\x07x"
    path = str(tmp_path / "t.xes")
    res = export_xes(df, path)
    assert any("U+FFFD" in w for w in res.warnings)
    assert load(path)["txt"].iloc[0] == "bel�x"


def test_mixed_object_column_types_per_value(tmp_path):
    df = fixture_log()
    df["mix"] = pd.Series([1, "1", True, 2.5, None] * (len(df) // 5) + [None] * (len(df) % 5),
                          dtype=object, index=df.index)
    path = str(tmp_path / "m.xes")
    export_xes(df, path)
    text = open(path, encoding="utf-8").read()
    for frag in ('<int key="mix" value="1"/>', '<string key="mix" value="1"/>',
                 '<boolean key="mix" value="true"/>', '<float key="mix" value="2.5"/>'):
        assert frag in text


def test_uniform_object_column_factorized_with_types(tmp_path):
    """Kolom object satu tipe + kosong (mis. boolean + None dari PM4Py) lewat jalur factorize."""
    df = fixture_log()
    n = len(df)
    df["b"] = pd.Series(([True, None, False] * n)[:n], dtype=object, index=df.index)
    df["i"] = pd.Series(([1, None, 3] * n)[:n], dtype=object, index=df.index)
    path = str(tmp_path / "u.xes")
    export_xes(df, path)
    text = open(path, encoding="utf-8").read()
    assert text.count('<boolean key="b" value="true"/>') == sum(v is True for v in df["b"])
    assert text.count('<boolean key="b" ') == n - df["b"].isna().sum()
    assert text.count('<int key="i" ') == n - df["i"].isna().sum() and 'key="i" value="1.0"' not in text
    back = load(path)
    assert back["b"].tolist()[:3] == [True, None, False] or back["b"].isna().tolist()[:3] == [False, True, False]


def test_filter_stack_attribute_round_trip_with_datetime(synthetic, tmp_path):
    stack = [TimeframeFilter(mode="intersecting", start=pd.Timestamp("2000-01-01", tz="UTC"),
                             end=pd.Timestamp("2100-01-01 00:00:00.5", tz="UTC")),
             PerformanceFilter(mode="duration", min=0, max=None)]
    active = apply_stack(synthetic, stack).df
    path = str(tmp_path / "f.xes.gz")
    export_xes(active, path, filters=stack, source="synthetic_edge_cases.xes")
    raw = read_xes_raw(path)
    assert raw.log_attr_warning == ""
    assert stack_from_json(raw.log_attributes[ATTR_FILTER_STACK]) == stack
    assert raw.log_attributes[ATTR_SOURCE] == "synthetic_edge_cases.xes"


# ================================================================ kasus tepi
def test_empty_log_raises_and_writes_nothing(synthetic, tmp_path):
    path = tmp_path / "kosong.xes"
    with pytest.raises(EmptyLogError):
        export_xes(synthetic.iloc[0:0], str(path))
    assert not path.exists() and list(tmp_path.iterdir()) == []


def test_failure_leaves_no_partial_file(synthetic, tmp_path, monkeypatch):
    import analyzer.xes_export as xx

    def boom(*a, **k):
        raise RuntimeError("gagal di tengah")
    monkeypatch.setattr(xx, "_chunk_text", boom)
    with pytest.raises(RuntimeError):
        export_xes(synthetic, str(tmp_path / "x.xes.gz"))
    assert list(tmp_path.iterdir()) == []


def test_chunking_does_not_change_output(synthetic, tmp_path, monkeypatch):
    import analyzer.xes_export as xx
    a = str(tmp_path / "a.xes")
    export_xes(synthetic, a)
    monkeypatch.setattr(xx, "CHUNK_EVENTS", 7)
    b = str(tmp_path / "b.xes")
    export_xes(synthetic, b)
    assert open(a, "rb").read() == open(b, "rb").read()


def test_log_attributes_failure_does_not_block_import(tmp_path, monkeypatch):
    def boom(path):
        raise ValueError("rusak")
    monkeypatch.setattr(loader, "read_log_attributes", boom)
    raw = read_xes_raw(SYNTHETIC)
    assert raw.log_attributes == {} and "rusak" in raw.log_attr_warning and len(raw.df)


def test_log_attributes_stop_at_first_trace(tmp_path):
    path = tmp_path / "attr.xes"
    path.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<log xes.version="1.0">\n'
        '<extension name="Concept" prefix="concept" uri="x"/>\n'
        '<global scope="event"><string key="g" value="tidak"/></global>\n'
        '<string key="concept:name" value="L"><string key="nested" value="tidak"/></string>\n'
        '<int key="n" value="5"/><boolean key="b" value="true"/><date key="d" value="2020-01-01T00:00:00+00:00"/>\n'
        '<trace><string key="concept:name" value="c1"/></trace>\n'
        '<string key="setelah" value="tidak"/>\n<trace><event>RUSAK', encoding="utf-8")
    attrs = read_log_attributes(str(path))   # file rusak sesudah <trace> pertama tidak dibaca
    assert attrs == {"concept:name": "L", "n": 5, "b": True, "d": pd.Timestamp("2020-01-01", tz="UTC")}


def test_default_filename():
    assert default_xes_filename("sepsis_cases.xes.gz") == "sepsis_cases_log_aktif.xes.gz"
    assert default_xes_filename("Log.XES") == "Log_log_aktif.xes.gz"


def test_inspect_log_export_xes(tmp_path, capsys):
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import inspect_log
    out = str(tmp_path / "s.xes.gz")
    assert inspect_log.main([SYNTHETIC, "--export-xes", out]) == 0
    assert "== Ekspor XES ==" in capsys.readouterr().out and os.path.exists(out)
    assert inspect_log.main([out]) == 0
    assert "pma:source = synthetic_edge_cases.xes" in capsys.readouterr().out
    # 0 case -> pesan, tanpa file
    flt = tmp_path / "nol.json"
    flt.write_text(json.dumps({"schema": "ProcessMiningAnalyzer.filter_stack", "version": 1, "filters": [
        {"type": "case_subset", "mode": "first_by_start", "params": {"n": 1}},
        {"type": "performance", "mode": "events", "params": {"min": 10 ** 6, "max": None}}]}), encoding="utf-8")
    none = str(tmp_path / "nol.xes")
    assert inspect_log.main([SYNTHETIC, "--filters", str(flt), "--export-xes", none]) == 0
    assert "0 case" in capsys.readouterr().out and not os.path.exists(none)
    assert isinstance(np.zeros(1), np.ndarray)

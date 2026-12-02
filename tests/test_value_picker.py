"""ValueCatalog / ValuePickerModel / ValuePicker (A2a-2 langkah 3), tanpa interaksi visual.

Pencarian dan pilihan diuji lewat model dan metode publik (search_now melewati debounce),
catalog dibangun sinkron (ValueCatalogStore(synchronous=True)); hanya satu test memakai
loader background sungguhan, ditunggu lewat kondisi.
"""

import os
import sys
import time
import warnings
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
warnings.filterwarnings("ignore")

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pytest  # noqa: E402

QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import Qt  # noqa: E402

from analyzer.filters import EMPTY  # noqa: E402
from analyzer.loader import CASE_COL  # noqa: E402
from filter_fixtures import fixture_log  # noqa: E402
from gui.value_picker import (MAX_SHOWN, ValueCatalogStore, ValuePicker, ValuePickerModel,  # noqa: E402
                              build_catalog)

SPECIAL = ["?", "a(b", "x+y", "[z]", "Foo", "foo", "Bar.*", "\\d"]


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def special_df():
    vals = SPECIAL + [None, ""]                     # dua bentuk kosong -> satu baris (kosong)
    return pd.DataFrame({CASE_COL: [f"c{i % 3}" for i in range(len(vals))],
                         "grp": pd.Series(vals, dtype=object)})


def big_df(n=12_345):
    # nilai v0 paling sering (3x), sisanya 1x; satu nilai unik di luar 10.000 teratas: "zzz-langka"
    ids = ["v0", "v0"] + [f"v{i}" for i in range(n)] + ["zzz-langka"]
    return pd.DataFrame({CASE_COL: [f"c{i % 50}" for i in range(len(ids))], "id": ids})


def session_of(df):
    return SimpleNamespace(normalized=SimpleNamespace(df=df))


def texts(model):
    return [model.catalog.texts[i] for i in model.rows]


# ================================================================ catalog
def test_catalog_counts_and_empty_sentinel():
    cat = build_catalog(fixture_log(), "org:resource")
    vals = list(cat.values)
    assert EMPTY in vals and "(kosong)" in list(cat.texts)
    assert list(cat.n_events) == sorted(cat.n_events, reverse=True)
    assert cat.n_events.sum() == len(fixture_log())


def test_catalog_keeps_types_age_float():
    cat = build_catalog(fixture_log(), "Age")
    concrete = [v for v in cat.values if v is not EMPTY]
    assert all(isinstance(v, float) for v in concrete) and 20.0 in concrete


@pytest.mark.parametrize("query,expected", [
    ("?", ["?"]), ("(", ["(kosong)", "a(b"]), ("+", ["x+y"]), ("[", ["[z]"]), (".*", ["Bar.*"]), ("\\", ["\\d"]),
    ("FOO", ["Foo", "foo"]), ("kos", ["(kosong)"]), ("tidak-ada", []),
])
def test_search_plain_text_case_insensitive(query, expected):
    cat = build_catalog(special_df(), "grp")
    rows, n = cat.search(query)
    assert sorted(cat.texts[i] for i in rows) == sorted(expected) and n == len(expected)


def test_big_column_truncated_but_search_covers_all():
    cat = build_catalog(big_df(), "id")
    assert cat.truncated and cat.n_values == 12_346
    rows, n = cat.search("")
    assert len(rows) == MAX_SHOWN and n == 12_346 and cat.texts[rows[0]] == "v0"
    assert "zzz-langka" not in set(cat.texts[rows])
    rows, n = cat.search("ZZZ-lang")
    assert n == 1 and cat.texts[rows[0]] == "zzz-langka"
    rows, n = cat.search("v1")                       # > 10.000? tidak; tetap dibatasi MAX_SHOWN
    assert n == len(rows) and n <= MAX_SHOWN
    rows, n = cat.search("v")
    assert n == 12_345 and len(rows) == MAX_SHOWN


# ================================================================ model
def make_model(df, col):
    m = ValuePickerModel()
    m.set_catalog(build_catalog(df, col))
    return m


def test_select_clear_invert_on_search_result(app):
    m = make_model(special_df(), "grp")
    m.apply_search("foo")
    assert texts(m) == ["Foo", "foo"] or sorted(texts(m)) == ["Foo", "foo"]
    m.select_visible()
    assert set(m.selected_values()) == {"Foo", "foo"}
    m.apply_search("?")
    m.select_visible()
    assert m.n_selected == 3 and m.n_selected_hidden == 2          # Foo, foo di luar tampilan
    m.apply_search("o")                                            # Foo, foo, (kosong)
    m.invert_visible()
    assert set(m.selected_values()) == {"?", EMPTY}
    m.apply_search("")
    m.clear_visible()
    assert m.selected_values() == ()


def test_selection_survives_search_and_is_value_based(app):
    m = make_model(special_df(), "grp")
    m.apply_search("x+")
    m.toggle_row(0)
    assert m.selected_values() == ("x+y",)
    m.apply_search("a(")
    assert m.n_selected == 1 and m.n_selected_hidden == 1
    m.apply_search("")
    row = texts(m).index("x+y")
    assert m.data(m.index(row, 0), Qt.CheckStateRole) == Qt.Checked
    # urutan baris berubah (cari lain) tidak mengubah pilihan
    m.setData(m.index(row, 0), Qt.Unchecked, Qt.CheckStateRole)
    assert m.selected_values() == ()


def test_empty_value_selectable_as_sentinel(app):
    m = make_model(special_df(), "grp")
    m.apply_search("(kosong)")
    assert texts(m) == ["(kosong)"]
    m.select_visible()
    assert m.selected_values() == (EMPTY,)


def test_type_sensitive_keys(app):
    df = pd.DataFrame({CASE_COL: ["a", "b", "c"], "x": pd.Series([20, "20", 21], dtype=object)})
    m = make_model(df, "x")
    m.set_selected([20])
    sel = [m.catalog.values[i] for i in m.rows if m.is_selected(m.catalog.values[i])]
    assert sel == [20] and isinstance(sel[0], int)


def test_selection_outside_top_10000_kept(app):
    m = make_model(big_df(), "id")
    m.set_selected(["zzz-langka", "v0"])
    assert m.n_selected == 2 and m.n_selected_hidden == 1
    m.apply_search("zzz")
    assert m.n_selected_hidden == 1                                # v0 kini di luar tampilan
    m.invert_visible()
    assert m.selected_values() == ("v0",)
    m.apply_search("")
    m.select_visible()
    assert m.n_selected == MAX_SHOWN                               # hanya baris tampil (maks 10.000)


# ================================================================ widget
def test_picker_widget_sync_store(app):
    store = ValueCatalogStore(session_of(special_df()), synchronous=True)
    p = ValuePicker(store)
    seen = []
    p.selection_changed.connect(lambda: seen.append(p.selected_values()))
    p.set_column("grp")
    assert not p.is_loading() and p.model.rowCount() == 9
    p.search.setText("?")                                         # debounce: belum berubah
    assert p.model.rowCount() == 9
    p.search_now(p.search.text())
    assert texts(p.model) == ["?"]
    p.btn_all.click()
    assert p.selected_values() == ("?",) and seen
    assert "1 dari 9 nilai dipilih" in p.lbl_info.text()
    p.search_now("foo")
    assert "+1 nilai terpilih di luar daftar" in p.lbl_info.text()
    p.btn_invert.click()
    assert set(p.selected_values()) == {"?", "Foo", "foo"}
    p.btn_none.click()
    assert p.selected_values() == ("?",)


def test_store_cache_per_log_not_per_revision(app):
    df = special_df()
    sess = session_of(df)
    store = ValueCatalogStore(sess, synchronous=True)
    store.request("grp")
    cat = store.get("grp")
    assert cat is not None and store.get("grp") is cat            # cache
    sess.revision = 99                                            # Apply filter tidak membuang cache
    assert store.get("grp") is cat
    sess.normalized = SimpleNamespace(df=df.copy())               # log/mapping baru -> cache dibuang
    assert store.get("grp") is None


def test_store_failure_message(app):
    store = ValueCatalogStore(session_of(special_df()), synchronous=True)
    fails = []
    store.failed.connect(lambda c, m: fails.append((c, m)))
    p = ValuePicker(store)
    p.set_column("tidak_ada")
    assert fails and "gagal dimuat" in p.msg.text()


def test_background_loading_and_search(app):
    store = ValueCatalogStore(session_of(big_df()))
    p = ValuePicker(store)
    p.set_column("id")
    assert p.is_loading() and "Memuat nilai" in p.msg.text()
    end = time.monotonic() + 20
    while p.is_loading() and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.005)
    assert not p.is_loading() and p.model.rowCount() == MAX_SHOWN
    assert "Gunakan Cari" in p.lbl_info.text()
    p.search_now("langka")                                        # kolom besar: cari di background
    end = time.monotonic() + 20
    while p.model.search_text != "langka" and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.005)
    assert texts(p.model) == ["zzz-langka"]
    p.set_column("id")                                            # dibuka lagi: dari cache, tanpa memuat
    assert not p.is_loading()
    assert isinstance(np.asarray(p.model.rows), np.ndarray)


def test_fast_ascii_search_matches_pandas_path(monkeypatch):
    """Kolom besar ASCII memakai np.strings (melepas GIL); hasil cari harus identik dengan jalur pandas."""
    import gui.value_picker as vp
    rng = np.random.default_rng(11)
    vals = [f"Ev{x}_{c}" for x, c in zip(rng.integers(0, 10**6, 3_000), rng.choice(list("AbC?(+[*.\ "), 3_000))]
    vals += ["MiXeD Case", "k-lower", "?", "a(b", "x+y"]
    df = pd.DataFrame({CASE_COL: [f"c{i % 30}" for i in range(len(vals))], "v": vals})
    fast = build_catalog(df, "v")
    assert fast._lower_u is not None
    monkeypatch.setattr(vp, "SEARCH_U_MIN", 10**9)
    slow = build_catalog(df, "v")
    assert slow._lower_u is None and slow._lower is not None
    for q in ["?", "(", "+", "[", "*", ".", "\\", "mixed", "CASE", "ev12", "_a", " ", "\u212a-lower", "é", "x\x00"]:
        r1, n1 = fast.search(q)
        r2, n2 = slow.search(q)
        assert n1 == n2 and np.array_equal(r1, r2), q


def test_non_ascii_column_uses_pandas_path():
    vals = [f"Aktivität {i}" for i in range(1_500)]
    df = pd.DataFrame({CASE_COL: ["c"] * len(vals), "v": vals})
    cat = build_catalog(df, "v")
    assert cat._lower_u is None
    rows, n = cat.search("AKTIVITÄT 149")
    assert n == 11                                                 # 149, 1490..1499

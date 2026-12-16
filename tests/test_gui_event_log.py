"""Tab Event log (sesi F-2 langkah 3). Offscreen; selesainya job background ditunggu lewat kondisi
(tanpa sleep tetap)."""

import os
import sys
import time
import warnings

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
warnings.filterwarnings("ignore")

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pytest  # noqa: E402

QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import Qt  # noqa: E402

from analyzer.filters import AttributeFilter, CaseSubsetFilter  # noqa: E402
from analyzer.formatting import fmt_ts  # noqa: E402
from analyzer.loader import ACT_COL, CASE_COL, TIME_COL, read_xes_raw  # noqa: E402
from analyzer.mapping import HELPER_COLS, auto_mapping, normalize, user_columns  # noqa: E402
from gui.event_log_view import (EMPTY_LOG, NO_LOG, PREPARING, build_event_log_data, event_log_columns,  # noqa: E402
                                sort_permutation)

SYNTHETIC = os.path.join(ROOT, "data", "synthetic_edge_cases.xes")


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture(scope="module")
def raw():
    return read_xes_raw(SYNTHETIC)


def wait_for(app, cond, timeout=30.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.005)
    app.processEvents()
    return cond()


@pytest.fixture
def win(app, raw, monkeypatch):
    import gui.main_window as mw
    monkeypatch.setattr(mw.QMessageBox, "information", lambda *a, **k: None)
    monkeypatch.setattr(mw.QMessageBox, "warning", lambda *a, **k: None)
    w = mw.MainWindow()
    c = w.controller
    c.pending = raw
    c.raw_parsed.emit(raw)
    c.session.commit(raw, normalize(raw.df, auto_mapping(raw.df.columns)))
    c.log_loaded.emit()
    c.active_log_changed.emit()
    yield w
    from gui import worker
    wait_for(app, lambda: not c.busy and worker.is_idle())
    w.close()


def show_tab(w):
    w.tabs.setCurrentIndex(w.stack.indexOf(w.event_log_view))


def apply(app, w, stack):
    c = w.controller
    assert c.apply_filters(stack)
    assert wait_for(app, lambda: not c.busy and c.session.filters == stack)


# ================================================================ data (tanpa Qt)
def test_columns_and_rows_match_active_log(raw):
    df = normalize(raw.df, auto_mapping(raw.df.columns)).df
    data = build_event_log_data(df, True, 7)
    keys = [k for k, _h, _kind in data.columns]
    assert keys[:5] == ["#", CASE_COL, ACT_COL, TIME_COL, "org:resource"]
    assert set(keys[1:]) == set(user_columns(df)) and not set(keys) & set(HELPER_COLS)
    assert data.n_events == len(df) and data.n_cases == df[CASE_COL].nunique() and data.revision == 7
    assert list(data.arrays[0]) == list(range(1, len(df) + 1))
    assert list(data.arrays[1]) == list(df[CASE_COL]) and list(data.arrays[2]) == list(df[ACT_COL])
    no_res = [k for k, _h, _kind in event_log_columns(df, False)]
    assert no_res[:4] == ["#", CASE_COL, ACT_COL, TIME_COL] and "org:resource" in no_res[4:]


def test_sort_permutation():
    arr = np.array([3.0, np.nan, 10.0, 2.0, 10.0])
    assert list(sort_permutation(arr, True)) == [3, 0, 2, 4, 1]       # numerik, stabil, NaN di bawah
    assert list(sort_permutation(arr, False)) == [2, 4, 0, 3, 1]      # NaN tetap di bawah
    obj = np.array(["b", None, "a", 5], dtype=object)                 # tipe campuran -> teks
    assert list(sort_permutation(obj, True)) == [3, 2, 0, 1]


@pytest.mark.parametrize("ascending", [True, False])
def test_sort_permutation_strings_match_pandas(ascending):
    rng = np.random.default_rng(1)
    vals = np.array([None if x == 0 else f"A_{x:02d}" for x in rng.integers(0, 12, 5000)], dtype=object)
    expected = pd.Series(vals).sort_values(ascending=ascending, kind="mergesort", na_position="last").index
    assert list(sort_permutation(vals, ascending)) == list(expected)


# ================================================================ view
def test_lazy_build_on_show(app, win):
    v = win.event_log_view
    assert v.model.data_ is None                                     # tab belum tampil: tidak dibangun
    show_tab(win)
    assert v.message() == PREPARING or v.ready
    assert wait_for(app, lambda: v.ready)
    s = win.controller.session
    assert v.model.rowCount() == len(s.active)
    headers = [v.model.headerData(i, Qt.Horizontal) for i in range(v.model.columnCount())]
    assert headers[:5] == ["#", "Case ID", "Activity", "Timestamp (UTC)", "Resource"]
    assert v.model.index(0, 3).data() == fmt_ts(s.active[TIME_COL].iloc[0])
    assert v.model.index(0, 0).data() == "1"
    n_cases = s.active[CASE_COL].nunique()
    assert f"{len(s.active)} event · {n_cases} case" in v.lbl_title.text()


def test_filter_change_rebuilds_and_cache(app, win):
    v = win.event_log_view
    show_tab(win)
    assert wait_for(app, lambda: v.ready)
    first = v.model.data_
    win.tabs.setCurrentIndex(0)
    show_tab(win)
    assert v.model.data_ is first                                    # cache per revision
    acts = win.controller.session.active[ACT_COL]
    stack = [AttributeFilter(mode="keep_selected", column=ACT_COL, values=(acts.iloc[0],))]
    apply(app, win, stack)
    assert wait_for(app, lambda: v.ready)
    s = win.controller.session
    assert v.model.rowCount() == len(s.active) and v.model.data_.revision == s.revision
    assert list(v.model.data_.arrays[1]) == list(s.active[CASE_COL])


def test_hidden_tab_releases_old_table(app, win):
    v = win.event_log_view
    show_tab(win)
    assert wait_for(app, lambda: v.ready)
    win.tabs.setCurrentIndex(0)
    apply(app, win, [CaseSubsetFilter(mode="first_by_start", n=2)])
    assert v.model.data_ is None                                     # tabel lama dilepas, belum dibangun
    show_tab(win)
    assert wait_for(app, lambda: v.ready)
    assert v.model.data_.n_cases == 2


def test_stale_result_discarded(app, win, monkeypatch):
    import gui.event_log_view as elv
    calls = []
    monkeypatch.setattr(elv.worker, "start", lambda fn, done, err, *a: calls.append((fn, done)) or object())
    v = win.event_log_view
    show_tab(win)
    assert len(calls) == 1
    fn, done = calls[0]
    old = fn(None)
    monkeypatch.undo()
    apply(app, win, [CaseSubsetFilter(mode="first_by_start", n=3)])   # revision naik selama "hitung"
    done(old)                                                          # hasil revision lama
    assert v.model.data_ is None or v.model.data_.revision == win.controller.session.revision
    assert wait_for(app, lambda: v.ready)
    assert v.model.data_.n_cases == 3


def test_zero_cases_message(app, win):
    v = win.event_log_view
    show_tab(win)
    apply(app, win, [AttributeFilter(mode="mandatory", column=ACT_COL, values=("tidak_ada_aktivitas_ini",))])
    assert wait_for(app, lambda: v.message() == EMPTY_LOG)
    assert v.model.data_ is None and "0 event · 0 case" in v.lbl_title.text()


def test_sort_in_background(app, win):
    v = win.event_log_view
    show_tab(win)
    assert wait_for(app, lambda: v.ready)
    s = win.controller.session
    col = 2  # Activity
    v.table.sortByColumn(col, Qt.DescendingOrder)
    assert wait_for(app, lambda: not v.sorting and v.model.order is not None)
    expected = s.active[ACT_COL].reset_index(drop=True).sort_values(ascending=False, kind="mergesort").index
    assert [v.model.source_row(r) for r in range(v.model.rowCount())] == list(expected)
    assert v.model.index(0, col).data() == s.active[ACT_COL].max()
    assert len(s.active) == v.model.rowCount()                       # log aktif tidak berubah
    v.table.sortByColumn(0, Qt.DescendingOrder)                      # kolom #: urutan log aktif terbalik
    assert wait_for(app, lambda: not v.sorting)
    assert v.model.index(0, 0).data() == str(len(s.active)) or v.model.source_row(0) == len(s.active) - 1
    v.table.sortByColumn(0, Qt.AscendingOrder)
    assert wait_for(app, lambda: v.model.order is None)


def test_export_button_and_no_log(app, raw, monkeypatch):
    import gui.main_window as mw
    boxes = []
    monkeypatch.setattr(mw.QMessageBox, "information", lambda *a, **k: boxes.append(a[1:]))
    w = mw.MainWindow()
    try:
        v = w.event_log_view
        show_tab(w)
        assert v.message() == NO_LOG and not v.btn_export.isEnabled()
        got = []
        v.export_requested.connect(got.append)
        v.btn_export.clicked.emit()
        assert got == ["log"] and boxes and "Belum ada log" in boxes[-1][1]   # tanpa file ditulis
    finally:
        w.close()

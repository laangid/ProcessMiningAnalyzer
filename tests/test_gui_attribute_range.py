"""Editor Attribute rentang di dialog Filter… (sesi F-2 langkah 2). Offscreen, tanpa timing:
store kolom numerik sinkron, atau dipicu manual (FakeNumeric) untuk keadaan "Menghitung…".

Log uji = log hitungan tangan dari test_filter_attribute_range (case:amt string angka 100–99.999,
score float 1–10, tag/flag tidak numerik).
"""

import os
import sys
import time
import warnings

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
warnings.filterwarnings("ignore")

import pytest  # noqa: E402

QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QObject, Signal  # noqa: E402

from analyzer.filters import (AttributeRangeFilter, apply_stack, numeric_column_ranges, stack_from_json,  # noqa: E402
                              stack_to_json)
from analyzer.loader import RawLog, read_xes_raw  # noqa: E402
from analyzer.mapping import auto_mapping, normalize  # noqa: E402
from analyzer.session import LogSession  # noqa: E402
from gui.filter_dialog import NUMERIC_PENDING, FilterDialog, needed_decimals  # noqa: E402
from gui.value_picker import ValueCatalogStore  # noqa: E402
from test_filter_attribute_range import range_raw  # noqa: E402

SYNTHETIC = os.path.join(ROOT, "data", "synthetic_edge_cases.xes")


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture(scope="module")
def raw():
    return RawLog(df=range_raw(), path="range.xes")


@pytest.fixture
def session(raw):
    s = LogSession()
    s.load(raw, auto_mapping(raw.df.columns))
    return s


def make_dialog(session, filters=(), numeric=None):
    return FilterDialog(session, ValueCatalogStore(session, synchronous=True), list(filters), numeric=numeric)


def F(mode, column, lo=None, hi=None):
    return AttributeRangeFilter(mode=mode, column=column, min=lo, max=hi)


def add_range(dlg):
    dlg.add_filter("attribute_range")
    ed = dlg.range_editor
    assert dlg.editors.currentWidget() is ed
    ed.numeric.request()
    return ed


def choose(ed, column):
    ed.cb_column.setCurrentIndex(ed.cb_column.findData(column))


class FakeNumeric(QObject):
    """Store kolom numerik yang selesai hanya saat finish() dipanggil."""
    ready = Signal()
    failed = Signal(str)

    def __init__(self, session):
        super().__init__()
        self.session, self._r = session, None

    def get(self):
        return self._r

    def request(self):
        pass

    def finish(self):
        self._r = numeric_column_ranges(self.session.normalized.df)
        self.ready.emit()


# ================================================================ menu & default
def test_menu_has_attribute_range(app, session):
    titles = [a.text() for a in make_dialog(session).btn_add.menu().actions()]
    assert titles[:2] == ["Attribute", "Attribute rentang"] and len(titles) == 8


def test_new_filter_incomplete_until_column(app, session):
    dlg = make_dialog(session)
    ed = add_range(dlg)
    assert dlg.stack == [F("keep_selected", "")]
    assert dlg.list.item(0).text().startswith("⚠") and not dlg.btn_apply.isEnabled()
    cols = [ed.cb_column.itemData(i) for i in range(ed.cb_column.count())]
    assert cols == ["", "case:amt", "score"]           # hanya kolom numerik (+ placeholder)


# ================================================================ spinbox mengikuti kolom
def test_integer_string_column_no_truncation(app, session):
    dlg = make_dialog(session)
    ed = add_range(dlg)
    choose(ed, "case:amt")
    for sb in ed.spins.values():
        assert sb.decimals() == 0 and sb.maximum() >= 99999 and sb.minimum() <= 100
    assert ed.spins["min"].value() == 100 and ed.spins["max"].value() == 99999
    f = dlg.stack[0]
    assert f == F("keep_selected", "case:amt", 100, 99999)
    assert isinstance(f.min, int) and isinstance(f.max, int)
    assert "Rentang di log: 100 – 99.999" in ed.lbl_info.text()
    assert dlg.btn_apply.isEnabled() and not dlg.list.item(0).text().startswith("⚠")


def test_float_column_decimals(app, session):
    dlg = make_dialog(session)
    ed = add_range(dlg)
    choose(ed, "score")
    assert ed.spins["min"].decimals() == 4
    assert dlg.stack[0] == F("keep_selected", "score", 1.0, 10.0)
    ed.spins["max"].setValue(7.25)
    assert dlg.stack[0].max == 7.25


def test_loaded_bounds_keep_precision_and_large_values(app, session):
    big = F("mandatory", "case:amt", 99999, 123456789)
    fine = F("forbidden", "score", 1.234567, None)
    dlg = make_dialog(session, [big, fine])
    ed = dlg.range_editor
    assert ed.spins["max"].value() == 123456789 and ed.build() == big
    dlg.list.setCurrentRow(1)
    assert ed.spins["min"].decimals() >= 6 and ed.build() == fine
    assert ed.chks["max"].isChecked() and not ed.spins["max"].isEnabled()
    assert dlg.stack == [big, fine]                     # memuat tidak mengubah filter
    assert needed_decimals(1.5) == 1 and needed_decimals(2.0) == 0 and needed_decimals(None) == 0


# ================================================================ edit, masalah, apply, batal
def test_edit_mode_and_one_sided(app, session):
    dlg = make_dialog(session)
    ed = add_range(dlg)
    choose(ed, "case:amt")
    ed.mode_buttons["mandatory"].setChecked(True)
    ed.spins["min"].setValue(200)
    ed.chks["max"].setChecked(True)
    f = dlg.stack[0]
    assert f == F("mandatory", "case:amt", 200, None)
    assert f.label() == "Attribute rentang mandatory · case:amt ∈ [200; tanpa batas] [level case]"
    assert dlg.list.item(0).text() == "1. " + f.label()


def test_min_greater_than_max_blocks_apply(app, session):
    dlg = make_dialog(session)
    ed = add_range(dlg)
    choose(ed, "case:amt")
    ed.spins["min"].setValue(500)
    ed.spins["max"].setValue(300)
    assert not dlg.btn_apply.isEnabled() and dlg.list.item(0).text().startswith("⚠")
    assert "Minimum lebih besar" in dlg.lbl_problems.text()
    ed.chks["min"].setChecked(True)
    ed.chks["max"].setChecked(True)
    assert "Minimal satu batas" in dlg.lbl_problems.text() and not dlg.btn_apply.isEnabled()
    ed.chks["min"].setChecked(False)
    assert dlg.btn_apply.isEnabled()


def test_apply_matches_direct(app, session):
    dlg = make_dialog(session)
    ed = add_range(dlg)
    choose(ed, "score")
    ed.mode_buttons["mandatory"].setChecked(True)
    ed.spins["min"].setValue(5)
    ed.spins["max"].setValue(7.5)
    dlg.btn_apply.click()
    assert dlg.result() == QtWidgets.QDialog.Accepted
    res = session.set_filters(dlg.stack)
    direct = apply_stack(session.normalized.df, [F("mandatory", "score", 5.0, 7.5)])
    assert set(res.df["case:concept:name"]) == set(direct.df["case:concept:name"]) == {"R1", "R4", "R5"}


def test_cancel_discards(app, session):
    before = [F("mandatory", "case:amt", 100, 200)]
    session.set_filters(before)
    dlg = make_dialog(session, session.filters)
    choose(dlg.range_editor, "score")
    assert dlg.stack != before
    dlg.btn_cancel.click()
    assert session.filters == before


def test_loaded_non_numeric_column_marked(app, session):
    stack = stack_from_json(stack_to_json([F("mandatory", "tag", 0, 1)]))
    dlg = make_dialog(session, stack)
    ed = dlg.range_editor
    assert ed.column() == "tag" and dlg.list.item(0).text().startswith("⚠")
    assert "tidak numerik" in dlg.lbl_problems.text() and not dlg.btn_apply.isEnabled()


def test_pending_store_then_ready(app, session):
    fake = FakeNumeric(session)
    loaded = F("forbidden", "case:amt", 150, 250)
    dlg = make_dialog(session, [loaded], numeric=fake)
    ed = dlg.range_editor
    assert ed.lbl_info.text() == NUMERIC_PENDING
    assert [ed.cb_column.itemData(i) for i in range(ed.cb_column.count())] == ["", "case:amt"]
    assert ed.build() == loaded and dlg.btn_apply.isEnabled()
    fake.finish()
    assert [ed.cb_column.itemData(i) for i in range(ed.cb_column.count())] == ["", "case:amt", "score"]
    assert ed.build() == loaded and dlg.stack == [loaded]
    assert "Rentang di log" in ed.lbl_info.text()


def test_log_without_numeric_columns(app):
    raw = read_xes_raw(SYNTHETIC)
    s = LogSession()
    s.load(raw, auto_mapping(raw.df.columns))
    dlg = make_dialog(s)
    ed = add_range(dlg)
    ed._refresh_info()
    assert "tidak punya kolom numerik" in ed.lbl_info.text()
    assert ed.cb_column.count() == 1


# ================================================================ Simpan / Muat lewat menu
def wait_for(app, cond, timeout=30.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.005)
    app.processEvents()
    return cond()


def test_menu_load_and_apply(app, raw, tmp_path, monkeypatch):
    import gui.main_window as mw
    monkeypatch.setattr(mw.QMessageBox, "information", lambda *a, **k: None)
    monkeypatch.setattr(mw.QMessageBox, "warning", lambda *a, **k: None)
    stack = [F("mandatory", "case:amt", 100, 200), F("keep_selected", "score", 2, None)]
    p = tmp_path / "range.json"
    p.write_text(stack_to_json(stack), encoding="utf-8")
    monkeypatch.setattr(mw.QFileDialog, "getOpenFileName", lambda *a, **k: (str(p), ""))
    w = mw.MainWindow()
    try:
        c = w.controller
        c.pending = raw
        c.raw_parsed.emit(raw)
        c.session.commit(raw, normalize(raw.df, auto_mapping(raw.df.columns)))
        c.log_loaded.emit()
        c.active_log_changed.emit()
        w.load_filter_stack()
        dlg = w.filter_dialog
        assert dlg is not None and dlg.stack == stack and c.session.filters == []
        assert wait_for(app, lambda: w.numeric_store.get() is not None)
        assert dlg.range_editor.build() == stack[0]
        dlg.btn_apply.click()
        assert wait_for(app, lambda: not c.busy and c.session.filters == stack)
        assert set(c.session.active["case:concept:name"]) == {"R1", "R2"}
        assert "Attribute rentang mandatory · case:amt ∈ [100; 200] [level case]" in w.filter_bar.lbl_filters.full_text()
    finally:
        if w.filter_dialog is not None:
            w.filter_dialog.reject()
        w.close()

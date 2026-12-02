"""Dialog Filter… (A2a-2 langkah 4), offscreen tanpa ketergantungan timing.

Interaksi lewat widget yang sinkron (click, setChecked, setCurrentIndex) dan metode publik
picker (search_now + toggle baris). Catalog nilai dibangun sinkron
(ValueCatalogStore(synchronous=True)), kecuali test integrasi MainWindow yang menunggu
lewat kondisi. Stack hasil dialog dibandingkan dengan stack yang dibangun langsung lewat
analyzer/filters.py (termasuk resep docs/resep/*.json).
"""

import os
import sys
import time
import warnings

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
warnings.filterwarnings("ignore")

import pytest  # noqa: E402

QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from analyzer.filters import AttributeFilter, EndpointsFilter, FollowerFilter, load_stack  # noqa: E402
from analyzer.loader import read_xes_raw  # noqa: E402
from analyzer.mapping import auto_mapping  # noqa: E402
from analyzer.session import LogSession  # noqa: E402
from gui.filter_dialog import FilterDialog  # noqa: E402
from gui.value_picker import ValueCatalogStore  # noqa: E402

SYNTHETIC = os.path.join(ROOT, "data", "synthetic_edge_cases.xes")
RESEP = os.path.join(ROOT, "docs", "resep")
ACT, LIFE, RES = "concept:name", "lifecycle:transition", "org:resource"


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture(scope="module")
def raw():
    return read_xes_raw(SYNTHETIC)


@pytest.fixture
def session(raw):
    s = LogSession()
    s.load(raw, auto_mapping(raw.df.columns))
    return s


def make_dialog(session, filters=None):
    store = ValueCatalogStore(session, synchronous=True)
    return FilterDialog(session, store, session.filters if filters is None else filters)


def pick(picker, value):
    """Cari `value` lalu centang barisnya (seperti user mengetik di Cari… dan klik)."""
    picker.search_now(value)
    m = picker.model
    row = [m.catalog.values[i] for i in m.rows].index(value)
    m.toggle_row(row)
    picker.search_now("")


def set_combo(cb, value):
    cb.setCurrentIndex(cb.findData(value))


def wait_for(app, cond, timeout=20.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.005)
    return cond()


# ================================================================ merakit filter
def test_attribute_mandatory_equals_recipe(app, session):
    d = make_dialog(session)
    assert d.stack == [] and d.btn_apply.isEnabled()                 # tanpa filter = log lengkap
    d.add_filter("attribute")
    ed = d.attr_editor
    assert d.editors.currentWidget() is ed and ed.cb_column.currentData() == ACT
    assert not d.btn_apply.isEnabled() and "Belum ada nilai terpilih" in d.lbl_problems.text()
    assert d.list.item(0).text().startswith("⚠ 1. ")
    ed.mode_buttons["mandatory"].click()
    pick(ed.picker, "O_Accepted")
    assert d.stack == load_stack(os.path.join(RESEP, "11_7_C.json"))
    assert d.btn_apply.isEnabled() and d.list.item(0).text().startswith("1. ")
    assert "[level case]" in d.list.item(0).text()


def test_keep_selected_label_is_event_level(app, session):
    d = make_dialog(session)
    d.add_filter("attribute")
    ed = d.attr_editor
    assert "[level event]" in ed.mode_buttons["keep_selected"].text()
    assert "[level case]" in ed.mode_buttons["mandatory"].text()
    set_combo(ed.cb_column, LIFE)
    pick(ed.picker, "complete")
    assert d.stack == [AttributeFilter("keep_selected", LIFE, ("complete",))]
    assert "[level event]" in d.list.item(0).text()


def test_endpoints_equals_recipe_11_7_E(app, session):
    d = make_dialog(session)
    d.add_filter("endpoints")
    ed = d.endpoints_editor
    chk_start, _ = ed.sides["start"]
    chk_end, p_end = ed.sides["end"]
    assert chk_start.isChecked() and chk_end.isChecked() and not p_end.isEnabled()
    assert d.stack == [EndpointsFilter("discard_cases", ACT, None, None)]
    assert "tidak membuang case" in d.lbl_notes.text()               # notes() dari analyzer
    chk_end.setChecked(False)
    assert p_end.isEnabled() and not d.btn_apply.isEnabled()          # end belum dipilih
    assert "Belum ada nilai end terpilih" in d.lbl_problems.text()
    pick(p_end, "O_Cancelled")
    assert d.stack == load_stack(os.path.join(RESEP, "11_7_E.json"))
    assert d.btn_apply.isEnabled()


def test_follower_stack_equals_recipe_11_18(app, session):
    d = make_dialog(session)
    d.add_filter("attribute")
    set_combo(d.attr_editor.cb_column, LIFE)
    pick(d.attr_editor.picker, "complete")
    d.add_filter("follower")
    ed = d.follower_editor
    assert d.editors.currentWidget() is ed and not d.btn_apply.isEnabled()
    assert "Belum ada aktivitas referensi terpilih" in d.lbl_problems.text()
    pick(ed.pickers["reference"], "W_Assess potential fraud")
    pick(ed.pickers["follower"], "W_Assess potential fraud")
    assert d.stack == load_stack(os.path.join(RESEP, "11_15.json"))
    ed.grp_cond.setChecked(True)
    set_combo(ed.cb_cond, RES)
    assert d.stack == load_stack(os.path.join(RESEP, "11_18.json"))
    ed.rb_diff.setChecked(True)
    assert d.stack[1].relation == "different"
    # kolom syarat: semua kolom kecuali case ID & timestamp
    cond_cols = [ed.cb_cond.itemData(i) for i in range(ed.cb_cond.count())]
    assert "case:concept:name" not in cond_cols and "time:timestamp" not in cond_cols and RES in cond_cols
    # picker follower selalu atas kolom activity
    assert ed.pickers["reference"].column == ACT


def test_follower_mode_and_never(app, session):
    d = make_dialog(session)
    d.add_filter("follower")
    ed = d.follower_editor
    set_combo(ed.cb_mode, "never_directly")
    pick(ed.pickers["reference"], "O_Cancelled")
    pick(ed.pickers["follower"], "O_Accepted")
    assert d.stack == [FollowerFilter("never_directly", ("O_Cancelled",), ("O_Accepted",))]


# ================================================================ edit / urutan / hapus / reset
def test_edit_move_remove_reset(app, session):
    c_stack = load_stack(os.path.join(RESEP, "11_7_C.json"))
    e_stack = load_stack(os.path.join(RESEP, "11_7_E.json"))
    d = make_dialog(session, c_stack + e_stack)
    assert d.stack == c_stack + e_stack and d.has_changes()          # session tanpa filter
    # item 0 terpilih: editor Attribute memuat nilainya
    assert d.attr_editor.picker.selected_values() == ("O_Accepted",)
    # edit: ganti nilai O_Accepted -> O_Refused
    pick(d.attr_editor.picker, "O_Accepted")                         # hapus centang
    pick(d.attr_editor.picker, "O_Refused")
    assert d.stack[0] == AttributeFilter("mandatory", ACT, ("O_Refused",))
    assert d.stack[1] == e_stack[0]
    # turun: urutan berubah, editor mengikuti item terpilih
    d.btn_down.click()
    assert d.stack == [e_stack[0], AttributeFilter("mandatory", ACT, ("O_Refused",))]
    assert d.list.currentRow() == 1 and not d.btn_down.isEnabled()
    d.btn_up.click()
    assert d.stack[0].TYPE == "attribute" and d.list.currentRow() == 0 and not d.btn_up.isEnabled()
    d.list.setCurrentRow(1)
    assert d.editors.currentWidget() is d.endpoints_editor
    # ganti kolom mengosongkan nilai (nilai melekat pada kolom)
    set_combo(d.endpoints_editor.cb_column, LIFE)
    assert d.stack[1] == EndpointsFilter("discard_cases", LIFE, None, ())
    d.btn_remove.click()
    assert len(d.stack) == 1 and d.list.count() == 1
    d.btn_reset.click()
    assert d.stack == [] and d.list.count() == 0 and d.btn_apply.isEnabled()


def test_load_existing_stack_without_changes(app, session):
    stack = load_stack(os.path.join(RESEP, "11_18.json"))
    session.set_filters(stack)
    d = make_dialog(session)
    assert d.stack == stack and not d.has_changes()
    d.list.setCurrentRow(1)
    ed = d.follower_editor
    assert ed.grp_cond.isChecked() and ed.cb_cond.currentData() == RES and ed.rb_same.isChecked()
    assert d.stack == stack                                          # memuat editor tidak mengubah stack
    ed.rb_diff.setChecked(True)
    assert d.has_changes()


def test_cancel_does_not_touch_session(app, session):
    rev, filters = session.revision, list(session.filters)
    d = make_dialog(session)
    d.add_filter("attribute")
    pick(d.attr_editor.picker, "O_Accepted")
    d.btn_cancel.click()
    assert d.result() == QtWidgets.QDialog.Rejected
    assert session.revision == rev and session.filters == filters


# ================================================================ integrasi MainWindow
def test_main_window_dialog_apply_and_cancel(app, raw, monkeypatch):
    from analyzer.mapping import normalize
    from gui.main_window import MainWindow
    w = MainWindow()
    c, s = w.controller, w.controller.session
    c.session.commit(raw, normalize(raw.df, auto_mapping(raw.df.columns)))
    c.active_log_changed.emit()
    assert wait_for(app, lambda: w.stats.stats is not None)

    # Batal: log aktif tidak berubah
    w.filter_bar.btn_filter.click()
    d = w.filter_dialog
    assert d is not None and d.isVisible()
    d.add_filter("attribute")
    assert wait_for(app, lambda: not d.attr_editor.picker.is_loading())   # catalog background
    pick(d.attr_editor.picker, "O_Accepted")
    rev = s.revision
    d.btn_cancel.click()
    app.processEvents()
    assert s.revision == rev and s.filters == [] and not c.busy and w.filter_dialog is None

    # Apply: stack diterapkan di background
    w.filter_bar.btn_filter.click()
    d = w.filter_dialog
    d.add_filter("endpoints")
    chk_end, p_end = d.endpoints_editor.sides["end"]
    chk_end.setChecked(False)
    assert wait_for(app, lambda: not p_end.is_loading())
    pick(p_end, "O_Cancelled")
    d.btn_apply.click()
    assert c.busy and c.busy_kind == "apply"
    assert wait_for(app, lambda: not c.busy)
    assert s.filters == load_stack(os.path.join(RESEP, "11_7_E.json"))
    assert wait_for(app, lambda: w.stats.stats is not None and w.stats.stats.glob.n_cases == 3)

    # cache nilai dipakai lagi (per log, bukan per revision)
    w.filter_bar.btn_filter.click()
    d = w.filter_dialog
    assert d.stack == s.filters and not d.endpoints_editor.sides["end"][1].is_loading()
    d.btn_apply.click()                                              # tanpa perubahan -> tidak Apply
    assert not c.busy and "tidak berubah" in w.statusBar().currentMessage()
    w.close()

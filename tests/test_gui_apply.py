"""Apply filter stack di background lewat SessionController (offscreen, A2a-2 langkah 2).

Tidak bergantung timing: hasil worker hanya masuk lewat queued signal saat event loop
diproses, jadi SEBELUM processEvents status "sedang Apply" pasti aktif dan semua widget
yang harus nonaktif bisa diperiksa deterministik. Selesainya Apply ditunggu lewat
kondisi (wait_for), bukan sleep tetap.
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

from analyzer.export import EMPTY_LOG_MESSAGE, EmptyLogError, export_kind  # noqa: E402
from analyzer.filters import AttributeFilter, FilterError, FollowerFilter, load_stack  # noqa: E402
from analyzer.loader import read_xes_raw  # noqa: E402
from analyzer.mapping import auto_mapping, normalize  # noqa: E402

SYNTHETIC = os.path.join(ROOT, "data", "synthetic_edge_cases.xes")
RESEP = os.path.join(ROOT, "docs", "resep")


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture(scope="module")
def raw():
    return read_xes_raw(SYNTHETIC)


def wait_for(app, cond, timeout=20.0):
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
    boxes = []
    for name in ("information", "warning"):
        monkeypatch.setattr(mw.QMessageBox, name, lambda *a, _n=name, **k: boxes.append((_n, a[1:])))
    w = mw.MainWindow()
    w.boxes = boxes
    c = w.controller
    c.pending = raw
    c.raw_parsed.emit(raw)
    c.session.commit(raw, normalize(raw.df, auto_mapping(raw.df.columns)))
    c.log_loaded.emit()
    c.active_log_changed.emit()
    assert wait_for(app, lambda: w.stats.stats is not None), w.stats.last_error
    yield w
    w.close()


def guarded_widgets(w):
    """Widget yang wajib nonaktif selama Apply (CLAUDE.md §6)."""
    return {"Buka file XES (tombol)": w.import_view.btn_open.isEnabled(),
            "Gunakan mapping": w.import_view.btn_apply.isEnabled(),
            "File → Buka file XES": w.open_action.isEnabled(),
            "File → Ekspor": any(a.isEnabled() for a in w.export_actions),
            "Ekspor CSV ▾": w.cases_view.btn_export.isEnabled(),
            "Filter…": w.filter_bar.btn_filter.isEnabled()}


def test_apply_runs_in_background_and_disables_widgets(app, win):
    c, s = win.controller, win.controller.session
    assert all(guarded_widgets(win).values()), guarded_widgets(win)
    rev0 = s.revision
    applied = []
    c.filters_applied.connect(applied.append)
    stack = load_stack(os.path.join(RESEP, "11_7_E.json"))
    assert c.apply_filters(stack)
    # belum ada processEvents: hasil worker belum mungkin terpasang
    assert c.busy and c.busy_kind == "apply"
    assert not any(guarded_widgets(win).values()), guarded_widgets(win)
    assert s.revision == rev0 and s.filters == []
    assert not c.apply_filters(stack)          # Apply kedua ditolak selama masih berjalan
    assert not c.parse(SYNTHETIC)              # impor ditolak selama Apply

    assert wait_for(app, lambda: not c.busy)
    assert s.revision == rev0 + 1 and s.filters == stack and len(applied) == 1
    assert wait_for(app, lambda: win.stats.stats is not None and win.stats.stats.glob.n_cases == 3)
    assert all(guarded_widgets(win).values()), guarded_widgets(win)
    assert "3 dari 11 case" in win.filter_bar.lbl_status.text()
    assert "[level case]" in win.filter_bar.lbl_filters.full_text()
    assert "Filter diterapkan" in win.statusBar().currentMessage()
    assert win.cases_view.outer.currentIndex() == 1


def test_apply_empty_stack_resets_filters(app, win):
    c, s = win.controller, win.controller.session
    c.apply_filters(load_stack(os.path.join(RESEP, "11_7_C.json")))
    assert wait_for(app, lambda: not c.busy) and len(s.filters) == 1
    c.apply_filters([])
    assert wait_for(app, lambda: not c.busy)
    assert s.filters == [] and s.filter_status().active_cases == 11
    assert win.filter_bar.lbl_filters.full_text() == "Filter: belum ada"


def test_stale_result_is_discarded(app, win, raw):
    c, s = win.controller, win.controller.session
    failed = []
    c.filters_failed.connect(lambda f, m: failed.append((f, m)))
    stack = load_stack(os.path.join(RESEP, "11_7_E.json"))
    assert c.apply_filters(stack)
    s.commit(raw, normalize(raw.df, auto_mapping(raw.df.columns)))   # log berganti selama Apply
    c.active_log_changed.emit()
    rev = s.revision
    assert wait_for(app, lambda: not c.busy)
    assert wait_for(app, lambda: win.stats.stats is not None)
    assert s.revision == rev and s.filters == []                      # hasil basi tidak terpasang
    assert len(failed) == 1 and failed[0][0] == stack and "dibuang" in failed[0][1]
    assert wait_for(app, lambda: win.filter_dialog is not None)
    win.filter_dialog.reject()
    assert all(guarded_widgets(win).values())


def test_invalid_stack_rejected_without_job(app, win):
    c, s = win.controller, win.controller.session
    failed = []
    c.filters_failed.connect(lambda f, m: failed.append((f, m)))
    bad = [FollowerFilter("eventually", reference=("A",))]           # follower belum dipilih
    rev = s.revision
    assert not c.apply_filters(bad)
    assert not c.busy and s.revision == rev
    assert failed and failed[0][0] == bad and "follower" in failed[0][1]
    assert wait_for(app, lambda: win.filter_dialog is not None)
    assert win.filter_dialog.stack == bad and not win.filter_dialog.btn_apply.isEnabled()
    win.filter_dialog.reject()


@pytest.mark.parametrize("exc", [FilterError("rusak"), RuntimeError("meledak")])
def test_apply_failure_keeps_active_log(app, win, monkeypatch, exc):
    import gui.session as gs
    c, s = win.controller, win.controller.session

    def boom(*_a, **_k):
        raise exc
    monkeypatch.setattr(gs, "apply_stack", boom)
    failed = []
    c.filters_failed.connect(lambda f, m: failed.append((f, m)))
    rev, active = s.revision, s.active
    stack = load_stack(os.path.join(RESEP, "11_7_C.json"))
    assert c.apply_filters(stack)
    assert wait_for(app, lambda: not c.busy)
    assert s.revision == rev and s.active is active and s.filters == []
    assert failed and failed[0][0] == stack and str(exc) in failed[0][1]
    assert all(guarded_widgets(win).values())
    # dialog dibuka lagi berisi stack yang GAGAL (bukan stack aktif) + pesan error
    assert wait_for(app, lambda: win.filter_dialog is not None)
    dlg = win.filter_dialog
    assert dlg.stack == stack and dlg.lbl_error.isVisibleTo(dlg) and str(exc) in dlg.lbl_error.text()
    dlg.reject()


def test_zero_cases_everywhere(app, win, monkeypatch, tmp_path):
    import gui.main_window as mw
    from gui.stats_controller import ZERO_CASE_TEXT
    c = win.controller
    stack = [AttributeFilter("mandatory", "concept:name", ("O_Accepted",)),
             AttributeFilter("forbidden", "concept:name", ("O_Accepted",))]
    c.apply_filters(stack)
    assert wait_for(app, lambda: not c.busy)
    assert wait_for(app, lambda: win.stats.stats is not None)
    assert win.stats.stats.glob.n_cases == 0
    assert "0 dari 11 case (0,00%) · 0 event" in win.filter_bar.lbl_status.text()
    for i in range(win.tabs.count()):
        win.tabs.setCurrentIndex(i)
        app.processEvents()
    sv, cv = win.stats_view, win.cases_view
    assert sv.outer.currentIndex() == 0 and sv.msg.text().startswith(ZERO_CASE_TEXT)
    assert cv.outer.currentIndex() == 0 and cv.msg.text().startswith(ZERO_CASE_TEXT)
    assert "Tidak ada case yang lolos filter ini" in sv.msg.text()       # catatan langkah ikut tampil
    assert "1 catatan" in win.filter_bar.lbl_notes.text()

    def no_dialog(*_a, **_k):
        raise AssertionError("dialog simpan tidak boleh dibuka untuk log 0 case")
    monkeypatch.setattr(mw.QFileDialog, "getSaveFileName", no_dialog)
    for kind in ("cases", "variants", "log"):
        win.export_csv(kind)
    assert [b for b in win.boxes if b[1][1] == EMPTY_LOG_MESSAGE].__len__() == 3
    assert not c.busy and not list(tmp_path.iterdir())


def test_export_kind_refuses_empty_log(app, win, tmp_path):
    s = win.controller.session
    s.set_filters([AttributeFilter("mandatory", "concept:name", ("tidak-ada",))])
    path = tmp_path / "x.csv"
    for kind in ("cases", "variants", "log"):
        with pytest.raises(EmptyLogError):
            export_kind(kind, str(path), s.active, None)
    assert not path.exists()


def test_filter_bar_many_filters_single_line_with_tooltip(app, win):
    c = win.controller
    stack = [AttributeFilter("mandatory", "concept:name", (f"X{i}",)) for i in range(6)]
    c.apply_filters(stack)
    assert wait_for(app, lambda: not c.busy)
    bar = win.filter_bar
    full = bar.lbl_filters.full_text()
    assert full.startswith("Filter (6): 1) ") and "6) " in full
    tip = bar.lbl_filters.toolTip()
    assert all(f"{i}) " in tip for i in range(1, 7))
    bar.lbl_filters.resize(200, bar.lbl_filters.height())
    assert len(bar.lbl_filters.text()) < len(full) and bar.lbl_filters.text().endswith("…")

"""Smoke test GUI offscreen: semua modul gui/ ter-import, MainWindow bisa dibuat, log sintetis
termuat lewat SessionController, statistik dihitung di background, filter stack ikut tampil.

Bukan pengganti uji manual (checklist di docs/progress.md); tujuannya menangkap import error
dan crash setelah kode lama dihapus.
"""

import importlib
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

from analyzer.filters import load_stack  # noqa: E402
from analyzer.loader import read_xes_raw  # noqa: E402
from analyzer.mapping import auto_mapping, normalize  # noqa: E402

SYNTHETIC = os.path.join(ROOT, "data", "synthetic_edge_cases.xes")
GUI_MODULES = ["gui.worker", "gui.session", "gui.table_model", "gui.stats_controller", "gui.stats_view",
               "gui.cases_view", "gui.filter_bar", "gui.value_picker", "gui.filter_dialog", "gui.import_view", "gui.placeholder", "gui.main_window"]


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def wait_for(app, cond, timeout=20.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


@pytest.mark.parametrize("name", GUI_MODULES + ["main"])
def test_gui_modules_import(name):
    importlib.import_module(name)


def test_main_window_with_synthetic_log(app, tmp_path):
    from gui.main_window import MainWindow
    w = MainWindow()
    c = w.controller
    raw = read_xes_raw(SYNTHETIC)
    c.session.commit(raw, normalize(raw.df, auto_mapping(raw.df.columns)))
    c.log_loaded.emit()
    c.active_log_changed.emit()
    assert wait_for(app, lambda: w.stats.stats is not None), w.stats.last_error
    assert w.stats.stats.glob.n_cases == 11
    assert "11 dari 11 case (100,00%) · 44 event" in w.filter_bar.lbl_status.text()
    for i in range(w.tabs.count()):           # pindah ke semua tab tanpa crash
        w.tabs.setCurrentIndex(i)
        app.processEvents()

    # filter stack sinkron (Apply di background diuji di test_gui_apply.py)
    c.session.set_filters(load_stack(os.path.join(ROOT, "docs", "resep", "11_7_E.json")))
    c.active_log_changed.emit()
    assert wait_for(app, lambda: w.stats.stats is not None and w.stats.stats.glob.n_cases == 3)
    assert "3 dari 11 case" in w.filter_bar.lbl_status.text()
    assert "[level case]" in w.filter_bar.lbl_filters.full_text()

    # ekspor memakai fungsi yang sama dengan menu File → Ekspor
    from analyzer.export import export_kind
    res = export_kind("cases", str(tmp_path / "c.csv"), c.session.active, w.stats.stats)
    assert res.n_rows == 3
    w.close()

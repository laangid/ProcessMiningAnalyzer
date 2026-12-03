"""Tab Map (sesi D-2), offscreen.

Hasil worker baru masuk saat event loop diproses, jadi keadaan "tepat setelah perubahan"
bisa diperiksa deterministik. Selesainya job ditunggu lewat kondisi, bukan sleep tetap.
"""

import os
import re
import sys
import time
import warnings

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
warnings.filterwarnings("ignore")

import pytest  # noqa: E402

QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from analyzer import process_map as pm  # noqa: E402
from analyzer.filters import AttributeFilter  # noqa: E402
from analyzer.loader import ACT_COL, read_xes_raw  # noqa: E402
from analyzer.mapping import auto_mapping, normalize  # noqa: E402
from analyzer.petri_render import RenderError  # noqa: E402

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


def load(controller, raw):
    controller.session.commit(raw, normalize(raw.df, auto_mapping(raw.df.columns)))
    controller.log_loaded.emit()
    controller.active_log_changed.emit()


@pytest.fixture
def calls(monkeypatch):
    """Penghitung panggilan compute_map / activity_ranking / render_dot dari controller."""
    import gui.map_controller as mc
    counts = {"compute_map": 0, "activity_ranking": 0, "render_dot": 0}
    for name in counts:
        def wrapper(*a, _name=name, _real=getattr(mc, name), **kw):
            counts[_name] += 1
            return _real(*a, **kw)
        monkeypatch.setattr(mc, name, wrapper)
    return counts


@pytest.fixture
def ctl(app, raw, calls):
    from gui import worker
    from gui.map_controller import MapController
    from gui.session import SessionController
    c = SessionController()
    m = MapController(c)
    load(c, raw)
    yield m
    assert wait_for(app, lambda: worker.is_idle() and not c.busy)


def ready(app, m):
    assert wait_for(app, lambda: m.state.kind in ("ready", "error", "empty"))
    assert m.state.kind == "ready", m.state.text
    return m.state.shown


# ==================================================================== lazy + hitung
def test_lazy_until_visible(app, ctl, calls):
    app.processEvents()
    assert calls["compute_map"] == calls["activity_ranking"] == 0
    assert ctl.state.shown is None
    ctl.set_visible(True)
    assert ctl.state.kind == "computing" and ctl.state.shown is None
    r = ready(app, ctl)
    assert (r.k, r.paths_pct, r.metric) == (7, pm.DEFAULT_PATHS_PCT, "frequency")
    data = pm.compute_map(ctl.session.active, 7)
    assert r.dot == pm.render_map_dot(pm.apply_paths(data, pm.DEFAULT_PATHS_PCT / 100), "frequency")
    assert r.svg.lstrip().startswith(b"<?xml")


def test_does_not_use_busy_or_touch_model(app, ctl):
    c = ctl.controller
    busy = []
    assert c.run_discovery("alpha")
    assert wait_for(app, lambda: not c.busy)
    model = c.model
    c.busy_changed.connect(lambda b, _m: busy.append(b))
    ctl.set_visible(True)
    assert not c.busy
    ready(app, ctl)
    assert busy == [] and c.model is model and c.evaluation.result is None


# ==================================================================== slider
def test_paths_and_metric_do_not_recompute(app, ctl, calls):
    ctl.set_visible(True)
    first = ready(app, ctl)
    assert calls["compute_map"] == 1
    ctl.set_paths(100)
    # gambar lama tetap tampil selama render karena (revision, k) sama
    assert ctl.state.kind == "rendering" and ctl.state.shown is first
    assert ready(app, ctl).paths_pct == 100
    ctl.set_metric("median")
    assert ready(app, ctl).metric == "median"
    assert calls["compute_map"] == 1 and calls["activity_ranking"] == 1
    assert calls["render_dot"] == 3


def test_activities_cache_and_full_paths(app, ctl, calls):
    ctl.set_visible(True)
    full = ready(app, ctl)
    assert ctl.full_paths(full.k) is None                 # k = semua: tidak diulang
    ctl.set_activities(0)
    assert ctl.state.kind == "computing" and ctl.state.shown is None
    assert "(1 dari 7 aktivitas)" in ctl.state.text
    one = ready(app, ctl)
    assert one.k == 1 and ctl.full_paths(1) == full.view.data.n_paths
    ctl.set_activities(100)
    assert ctl.state.kind == "rendering" and ctl.state.shown is None    # k lain: gambar dikosongkan
    ready(app, ctl)
    assert calls["compute_map"] == 2 and calls["activity_ranking"] == 1


def test_full_paths_none_without_cached_full_map(app, ctl):
    ctl.activities_pct = 0
    ctl.set_visible(True)
    assert ready(app, ctl).k == 1
    assert ctl.full_paths(1) is None


def test_latest_wins(app, ctl, calls):
    ctl.set_visible(True)                                 # hitung 100% berjalan
    ctl.set_activities(0)
    ctl.set_activities(50)                                # 0% tidak pernah dihitung
    r = ready(app, ctl)
    assert r.k == 4
    assert calls["compute_map"] == 2


def test_cache_limit_keeps_full_map(app, ctl, monkeypatch):
    import gui.map_controller as mc
    monkeypatch.setattr(mc, "CACHE_LIMIT", 2)
    ctl.set_visible(True)
    ready(app, ctl)
    for pct in (0, 50, 80):
        ctl.set_activities(pct)
        ready(app, ctl)
    assert len(ctl._cache) == 2 and 7 in ctl._cache


# ==================================================================== log aktif
def test_apply_while_computing_discards_old_result(app, ctl, calls):
    c = ctl.controller
    ctl.set_visible(True)
    old_rev = c.session.revision
    values = ("A_Create Application",)
    assert c.apply_filters([AttributeFilter(mode="keep_selected", column=ACT_COL, values=values)])
    seen = []
    ctl.state_changed.connect(lambda: seen.append(ctl.state.shown))
    assert wait_for(app, lambda: c.session.revision != old_rev and ctl.state.kind == "ready")
    assert all(s is None or s.revision == c.session.revision for s in seen)
    assert ctl.state.shown.view.activities == values


def test_log_changed_while_hidden(app, ctl, calls):
    ctl.set_visible(True)
    ready(app, ctl)
    ctl.set_visible(False)
    assert ctl.controller.apply_filters([])
    assert wait_for(app, lambda: not ctl.controller.busy)
    app.processEvents()
    assert ctl.state.shown is None and calls["compute_map"] == 1      # lazy, peta lama dibuang
    ctl.set_visible(True)
    assert ready(app, ctl).revision == ctl.session.revision
    assert calls["compute_map"] == 2


def test_zero_cases_without_pm4py(app, ctl, calls):
    c = ctl.controller
    assert c.apply_filters([AttributeFilter(mode="mandatory", column=ACT_COL, values=("tidak ada",))])
    assert wait_for(app, lambda: not c.busy)
    assert len(c.session.active) == 0
    ctl.set_visible(True)
    assert ctl.state.kind == "empty" and pm.EMPTY_MAP_MESSAGE in ctl.state.text
    assert calls["compute_map"] == calls["activity_ranking"] == calls["render_dot"] == 0


# ==================================================================== error
def test_render_error_clears_old_map(app, ctl, monkeypatch):
    import gui.map_controller as mc
    ctl.set_visible(True)
    ready(app, ctl)

    def broken(*_a, **_k):
        raise RenderError("Graphviz 'dot' tidak ditemukan.")
    monkeypatch.setattr(mc, "render_dot", broken)
    ctl.set_paths(100)
    assert wait_for(app, lambda: ctl.state.kind == "error")
    assert ctl.state.shown is None and "tidak ditemukan" in ctl.state.text


def test_compute_error(app, ctl, monkeypatch):
    import gui.map_controller as mc

    def broken(*_a, **_k):
        raise ValueError("rusak")
    monkeypatch.setattr(mc, "compute_map", broken)
    ctl.set_visible(True)
    assert wait_for(app, lambda: ctl.state.kind == "error")
    assert "rusak" in ctl.state.text and "Traceback" not in ctl.state.text


# ==================================================================== discovery
def test_deferred_while_discovery_runs(app, ctl, calls):
    c = ctl.controller
    assert c.run_discovery("alpha")
    ctl.set_visible(True)                                 # busy_kind 'discovery' -> ditunda
    assert ctl.state.kind == "computing" and "Menunggu discovery" in ctl.state.text
    assert calls["activity_ranking"] == 0
    started_while_busy = []
    ctl.state_changed.connect(lambda: started_while_busy.append(c.busy_kind == "discovery"))
    r = ready(app, ctl)
    assert not any(started_while_busy)
    assert r.k == 7 and calls["compute_map"] == 1
    assert c.model is not None and c.model.record.algorithm == "alpha"


def test_render_deferred_while_discovery_runs(app, ctl, calls):
    c = ctl.controller
    ctl.set_visible(True)
    first = ready(app, ctl)
    assert c.run_discovery("alpha")
    ctl.set_paths(100)
    assert ctl.state.kind == "rendering" and "Menunggu discovery" in ctl.state.text
    assert ctl.state.shown is first and calls["render_dot"] == 1
    assert wait_for(app, lambda: not c.busy)
    assert ready(app, ctl).paths_pct == 100
    assert calls["render_dot"] == 2


# ==================================================================== penutupan
def test_close_while_computing(app, raw, monkeypatch):
    import gui.main_window as mw
    from gui import worker
    asked = []
    monkeypatch.setattr(mw.QMessageBox, "question", lambda *a, **k: asked.append(a))
    w = mw.MainWindow()
    load(w.controller, raw)
    w.show()
    assert wait_for(app, worker.is_idle)
    w.tabs.setCurrentIndex(mw.TABS.index("Map"))
    assert not worker.is_idle() and not w.controller.busy
    w.close()
    assert w.isVisible()                                  # menunggu job, tanpa konfirmasi
    assert wait_for(app, lambda: not w.isVisible())
    assert asked == [] and worker.is_idle()


# ==================================================================== view
@pytest.fixture
def win(app, raw, calls):
    import gui.main_window as mw
    from gui import worker
    w = mw.MainWindow()
    load(w.controller, raw)
    w.resize(1366, 768)
    w.show()
    w.tabs.setCurrentIndex(mw.TABS.index("Map"))
    yield w
    assert wait_for(app, lambda: worker.is_idle() and not w.controller.busy)
    w.close()


def view_ready(app, w):
    ready(app, w.map_ctl)
    app.processEvents()
    return w.map_view


def test_view_defaults_and_summary(app, win):
    v = view_ready(app, win)
    assert (v.slider_activities.value(), v.spin_activities.value()) == (100, 100)
    assert v.slider_paths.value() == v.spin_paths.value() == pm.DEFAULT_PATHS_PCT == 30
    assert v.combo_metric.currentText() == "Frekuensi absolut" and v.combo_metric.currentData() == "frequency"
    assert v.lbl_k.text() == "7 dari 7 aktivitas"
    r = win.map_ctl.state.shown
    text = v.lbl_summary.text()
    assert "7 dari 7 aktivitas" in text
    assert f"{r.view.n_paths} dari 18 path (peta proyeksi, termasuk start/end)" in text
    assert "peta penuh" not in text and "tanpa aktivitas" not in text
    s = win.controller.session.active
    assert f"Log aktif: {s['case:concept:name'].nunique()} case · {len(s)} event" in text
    assert re.search(r"Waktu: hitung \d+,\d{2} detik \u00b7 render \d+,\d{2} detik", text)   # desimal koma
    assert v.viewer.has_content and v.viewer.banner == "" and v.lbl_status.isHidden()
    for row, title in ((0, "Frekuensi"), (3, "Performa")):               # judul grup tidak bisa dipilih
        item = v.combo_metric.model().item(row)
        assert item.text() == title and not item.isEnabled()


def test_view_activities_spin_debounced_and_clears_map(app, win, calls):
    v = view_ready(app, win)
    v.spin_activities.setValue(0)
    assert v.slider_activities.value() == 0 and v.lbl_k.text() == "1 dari 7 aktivitas"
    assert v.debounce.isActive() and win.map_ctl.activities_pct == 100 and calls["compute_map"] == 1
    assert wait_for(app, lambda: win.map_ctl.activities_pct == 0)
    v = view_ready(app, win)
    text = v.lbl_summary.text()
    assert "1 dari 7 aktivitas" in text and "7 case tanpa aktivitas tampil" in text
    assert "3 dari 3 path" in text and "18 path di peta penuh" in text


def test_view_slider_drag_computes_on_release(app, win, calls):
    v = view_ready(app, win)
    v.slider_activities.setSliderDown(True)
    v.slider_activities.setValue(60)
    v.slider_activities.setValue(0)
    assert v.lbl_k.text() == "1 dari 7 aktivitas" and v.spin_activities.value() == 0
    assert not v.debounce.isActive() and win.map_ctl.activities_pct == 100
    v.slider_activities.setSliderDown(False)               # memancarkan sliderReleased
    assert win.map_ctl.activities_pct == 0
    assert win.map_ctl.state.kind == "computing" and not v.viewer.has_content
    assert "Menghitung peta (1 dari 7 aktivitas)" in v.viewer.message and not v.lbl_status.isHidden()
    assert v.lbl_summary.text() == ""
    view_ready(app, win)
    assert calls["compute_map"] == 2


def test_view_paths_and_metric_keep_image_with_banner(app, win, calls):
    v = view_ready(app, win)
    v.slider_paths.setValue(100)
    assert v.viewer.has_content and v.viewer.banner == "Merender peta…" and v.spin_paths.value() == 100
    view_ready(app, win)
    assert v.viewer.banner == "" and "18 dari 18 path" in v.lbl_summary.text()
    v.combo_metric.setCurrentText("Durasi median")
    assert v.viewer.banner == "Merender peta…"
    view_ready(app, win)
    assert win.map_ctl.state.shown.metric == "median" and calls["compute_map"] == 1


def test_view_render_error_replaces_image(app, win, monkeypatch):
    import gui.map_controller as mc
    v = view_ready(app, win)

    def broken(*_a, **_k):
        raise RenderError("Graphviz 'dot' tidak ditemukan.")
    monkeypatch.setattr(mc, "render_dot", broken)
    v.slider_paths.setValue(100)
    assert wait_for(app, lambda: win.map_ctl.state.kind == "error")
    assert not v.viewer.has_content and "tidak ditemukan" in v.viewer.message
    assert v.viewer.banner == "" and v.lbl_summary.text() == ""


def test_view_apply_keeps_sliders(app, win):
    v = view_ready(app, win)
    v.slider_paths.setValue(70)
    v.spin_activities.setValue(50)
    assert wait_for(app, lambda: win.map_ctl.activities_pct == 50)
    view_ready(app, win)
    old = win.controller.session.revision
    assert win.controller.apply_filters(
        [AttributeFilter(mode="keep_selected", column=ACT_COL, values=("A_Create Application",))])
    assert wait_for(app, lambda: win.controller.session.revision != old and win.map_ctl.state.kind == "ready")
    app.processEvents()
    assert (v.slider_activities.value(), v.slider_paths.value()) == (50, 70)
    assert v.lbl_k.text() == "1 dari 1 aktivitas" and "1 dari 1 aktivitas" in v.lbl_summary.text()


@pytest.mark.parametrize("size", [(1366, 768), (1920, 1080)])
def test_view_fits_without_scroll(app, win, size):
    v = view_ready(app, win)
    win.resize(*size)
    v.spin_activities.setValue(0)                      # ringkasan terpanjang
    assert wait_for(app, lambda: win.map_ctl.activities_pct == 0)
    view_ready(app, win)
    assert win.height() <= size[1]
    assert not v.scroll.verticalScrollBar().isVisible() and v.scroll.verticalScrollBar().maximum() == 0


# ==================================================================== ekspor
def export_enabled(w):
    states = {a.isEnabled() for a in w.map_actions.values()} | \
             {b.isEnabled() for b in w.map_view.export_buttons.values()}
    assert len(states) == 1                              # menu dan tombol selalu sama
    return states.pop()


@pytest.fixture
def saving(win, monkeypatch, tmp_path):
    import gui.main_window as mw
    asked, boxes = [], []

    def save_name(_parent, _title, start, _filter):
        asked.append(os.path.basename(start))
        return str(tmp_path / os.path.basename(start)), ""
    monkeypatch.setattr(mw.QFileDialog, "getSaveFileName", save_name)
    for name in ("information", "warning"):
        monkeypatch.setattr(mw.QMessageBox, name, lambda *a, _n=name, **k: boxes.append((_n, a[2])))
    return asked, boxes


def test_export_svg_and_png(app, win, saving, tmp_path):
    asked, boxes = saving
    assert not export_enabled(win) or win.map_ctl.state.kind == "ready"
    v = view_ready(app, win)
    assert export_enabled(win)
    shown = win.map_ctl.state.shown
    for fmt in ("svg", "png"):
        v.export_buttons[fmt].click()
        assert win.controller.busy and win.controller.busy_kind == "export" and not export_enabled(win)
        assert wait_for(app, lambda: not win.controller.busy)
        assert export_enabled(win)
    assert asked == ["synthetic_edge_cases_map_frequency_a100_p30.svg",
                     "synthetic_edge_cases_map_frequency_a100_p30.png"]
    assert (tmp_path / asked[0]).read_bytes() == shown.svg
    assert (tmp_path / asked[1]).read_bytes() == pm.render_dot(shown.dot, "png", dpi=150)
    assert sorted(os.listdir(tmp_path)) == sorted(asked)             # tanpa file sementara
    assert [n for n, _ in boxes] == ["information", "information"]


def test_export_disabled_without_matching_map(app, win, saving):
    asked, boxes = saving
    v = view_ready(app, win)
    v.slider_paths.setValue(100)                                      # sedang merender
    assert not export_enabled(win)
    win.export_map("svg")
    assert asked == [] and "Belum ada peta" in boxes[-1][1]
    view_ready(app, win)
    assert export_enabled(win)
    assert win.controller.apply_filters([AttributeFilter(mode="mandatory", column=ACT_COL, values=("tidak ada",))])
    assert wait_for(app, lambda: not win.controller.busy and win.map_ctl.state.kind == "empty")
    assert not export_enabled(win)


def test_export_failure_reports_message(app, win, saving, monkeypatch, tmp_path):
    asked, boxes = saving
    view_ready(app, win)
    import gui.main_window as mw
    monkeypatch.setattr(mw.QFileDialog, "getSaveFileName",
                        lambda *a: (str(tmp_path / "tidak_ada" / "x.svg"), ""))
    win.export_map("svg")
    assert wait_for(app, lambda: not win.controller.busy and bool(boxes))
    assert boxes[-1][0] == "warning" and not os.listdir(tmp_path)

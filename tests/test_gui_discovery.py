"""Halaman Discovery lewat MainWindow (offscreen, B-2 langkah 5).

Hasil worker hanya masuk lewat queued signal saat event loop diproses, jadi kondisi
"tepat setelah klik" (model lama sudah dikosongkan, status busy) bisa diperiksa
deterministik sebelum processEvents. Selesainya run ditunggu lewat kondisi, bukan sleep tetap.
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

from analyzer import petri_render  # noqa: E402
from analyzer.discovery import discover, structure_signature  # noqa: E402
from analyzer.filters import AttributeFilter  # noqa: E402
from analyzer.formatting import fmt_int  # noqa: E402
from analyzer.loader import read_xes_raw  # noqa: E402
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


@pytest.fixture
def win(app, raw, monkeypatch):
    import gui.main_window as mw
    boxes = []
    for name in ("information", "warning"):
        monkeypatch.setattr(mw.QMessageBox, name, lambda *a, _n=name, **k: boxes.append((_n, a[1:])))
    w = mw.MainWindow()
    w.boxes = boxes
    c = w.controller
    c.session.commit(raw, normalize(raw.df, auto_mapping(raw.df.columns)))
    c.log_loaded.emit()
    c.active_log_changed.emit()
    w.tabs.setCurrentIndex(w.stack.indexOf(w.discovery_view))
    w.resize(1366, 768)
    w.show()
    assert wait_for(app, lambda: w.stats.stats is not None)
    yield w
    wait_for(app, lambda: not c.busy)
    w.close()


def run(app, w, alg):
    c = w.controller
    w.discovery_view.run_buttons[alg].click()
    assert c.busy and c.busy_kind == "discovery"
    assert wait_for(app, lambda: not c.busy)
    return c.model


def headless(w, alg):
    s = w.controller.session
    return discover(s.active, alg, source_name=s.raw.filename, filters=s.filters, revision=s.revision)


# ==================================================================== tampilan awal
def test_initial_state(app, win):
    v = win.discovery_view
    assert win.controller.model is None
    assert all(b.isEnabled() for b in v.run_buttons.values())
    assert v.param_labels["alpha"].text() == "default"
    assert v.param_labels["inductive"].text() == "noise_threshold = 0.0"
    assert "Belum ada model" in v.lbl_info.text() and "Belum ada model" in v.viewer.message
    assert not any(b.isEnabled() for b in v.export_buttons.values())
    assert "11 case · 44 event" in v.lbl_log.text() and "tanpa filter" in v.lbl_log.text()


def test_no_log_buttons_disabled(app):
    import gui.main_window as mw
    w = mw.MainWindow()
    v = w.discovery_view
    assert not any(b.isEnabled() for b in v.run_buttons.values())
    assert "Belum ada log" in v.lbl_disabled.text()
    assert w.controller.run_discovery("alpha") is False
    w.close()


# ==================================================================== panel info = RunRecord
@pytest.mark.parametrize("alg, counts, marks", [
    ("alpha", (7, 7, 7, 0, 15, 2, 0), ("start: 1", "end: 1")),
    ("inductive", (14, 20, 7, 13, 42, 0, 0), ("source: 1", "sink: 1")),
])
def test_discovery_via_gui_matches_headless(app, win, alg, counts, marks):
    model = run(app, win, alg)
    ref = headless(win, alg)
    rec, r = model.record, ref.record
    c = rec.counts
    assert (c.places, c.transitions, c.labeled_transitions, c.silent_transitions, c.arcs,
            c.transitions_without_input, c.transitions_without_output) == counts
    assert rec.counts == r.counts and rec.signature == r.signature
    assert (rec.initial_marking, rec.final_marking) == marks == (r.initial_marking, r.final_marking)
    assert (rec.cases, rec.events, rec.filter_stack, rec.revision, rec.source_name) == \
        (r.cases, r.events, r.filter_stack, r.revision, r.source_name)
    assert rec.parameters == r.parameters and rec.render_s is not None
    assert structure_signature(model.net, model.im, model.fm) == r.signature
    v = win.discovery_view
    text = v.lbl_info.text()
    for piece in (rec.algorithm_label, rec.params_text(), f"Initial marking:</b> {marks[0]}",
                  f"Final marking:</b> {marks[1]}", f"Place:</b> {c.places}",
                  f"Transition:</b> {c.transitions} ({c.labeled_transitions} berlabel + {c.silent_transitions} silent)",
                  f"Arc:</b> {c.arcs}", f"tanpa arc masuk:</b> {c.transitions_without_input}",
                  f"tanpa arc keluar:</b> {c.transitions_without_output}", "11 case · 44 event",
                  rec.pm4py_version, "UTC", "tanpa filter"):
        assert piece in text, piece
    assert v.viewer.kind == "svg" and v.viewer.fit_mode and v.viewer.has_content
    assert all(b.isEnabled() for b in v.export_buttons.values())
    assert not v.lbl_export_note.isVisible()


def test_new_run_clears_old_model_at_start(app, win):
    c = win.controller
    first = run(app, win, "alpha")
    assert first is not None
    win.discovery_view.run_buttons["inductive"].click()
    assert c.model is None and "Menjalankan Inductive Miner" in c.model_message      # sebelum event loop
    assert not any(b.isEnabled() for b in win.discovery_view.run_buttons.values())
    assert wait_for(app, lambda: not c.busy)
    assert c.model.record.algorithm == "inductive"


# ==================================================================== log aktif berubah
def test_apply_filter_clears_model_with_message(app, win):
    c = win.controller
    run(app, win, "inductive")
    c.apply_filters([AttributeFilter("mandatory", "concept:name", ("O_Accepted",))])
    assert wait_for(app, lambda: not c.busy)
    v = win.discovery_view
    assert c.model is None
    assert "Model dihapus karena log aktif berubah" in c.model_message
    assert "Model dihapus" in v.lbl_info.text() and "Model dihapus" in v.viewer.message
    assert not v.viewer.has_content
    assert not any(b.isEnabled() for b in v.export_buttons.values())
    assert "1 filter" in v.lbl_log.text()
    # jalankan ulang -> filter stack tercatat di model dan panel info
    model = run(app, win, "inductive")
    st = c.session.filter_status()
    assert model.record.cases == st.active_cases and len(model.record.filter_stack["filters"]) == 1
    assert "Filter stack (1):" in v.lbl_info.text() and "mandatory" in v.lbl_info.text()


def test_stale_result_discarded(app, win):
    c = win.controller
    assert c.run_discovery("alpha")
    c.session.set_filters([AttributeFilter("mandatory", "concept:name", ("O_Accepted",))])  # revision naik
    assert wait_for(app, lambda: not c.busy)
    assert c.model is None and "dibuang" in c.model_message


def test_zero_cases_disables_buttons(app, win):
    c = win.controller
    run(app, win, "alpha")
    c.apply_filters([AttributeFilter("mandatory", "concept:name", ("O_Accepted",)),
                     AttributeFilter("forbidden", "concept:name", ("O_Accepted",))])
    assert wait_for(app, lambda: not c.busy)
    v = win.discovery_view
    assert c.active_case_count() == 0 and c.model is None
    assert not any(b.isEnabled() for b in v.run_buttons.values())
    assert "0 case" in v.lbl_disabled.text() and v.lbl_disabled.isVisible()
    assert c.run_discovery("inductive") is False and not c.busy


# ==================================================================== kegagalan
def test_render_failure_keeps_model_and_info(app, win, monkeypatch):
    def boom(*_a, **_k):
        raise RenderError("Graphviz 'dot' tidak ditemukan (uji).")
    monkeypatch.setattr(petri_render, "render_dot", boom)
    model = run(app, win, "inductive")
    v = win.discovery_view
    assert model is not None and model.svg is None and "tidak ditemukan" in model.render_error
    assert model.record.counts.places == 14 and model.record.render_s is None
    assert "Initial marking:</b> source: 1" in v.lbl_info.text() and "Render gagal" in v.lbl_info.text()
    assert "Render gagal" in v.viewer.message and not v.viewer.has_content
    en = {f: b.isEnabled() for f, b in v.export_buttons.items()}
    assert en == {"png": False, "svg": False, "pnml": True, "json": True}
    assert v.lbl_export_note.isVisible() and "PNML dan ringkasan run (JSON) tetap bisa diekspor" in \
        v.lbl_export_note.text()


def test_discovery_failure_shows_no_old_model(app, win, monkeypatch):
    import gui.session as gs
    c = win.controller
    assert run(app, win, "alpha") is not None

    def boom(*_a, **_k):
        raise RuntimeError("discovery uji gagal")
    monkeypatch.setattr(gs, "discover", boom)
    win.discovery_view.run_buttons["inductive"].click()
    assert c.model is None                               # dikosongkan di awal run
    assert wait_for(app, lambda: not c.busy)
    v = win.discovery_view
    assert c.model is None and c.model_failed
    assert "Discovery Inductive Miner gagal" in c.model_message and "discovery uji gagal" in c.model_message
    assert "gagal" in v.viewer.message and not v.viewer.has_content
    assert "discovery uji gagal" in v.lbl_info.text()
    assert not any(b.isEnabled() for b in v.export_buttons.values())
    assert all(b.isEnabled() for b in v.run_buttons.values())


def test_png_fallback_when_svg_invalid(app, win, monkeypatch):
    import gui.session as gs
    monkeypatch.setattr(gs, "svg_is_valid", lambda _svg: False)
    monkeypatch.setattr(win.discovery_view.viewer, "set_svg", lambda _svg: False)
    model = run(app, win, "alpha")
    v = win.discovery_view
    assert model.svg is not None and win.controller.model_png is not None
    assert v.viewer.kind == "png" and "PNG" in v.viewer.note


def test_log_active_unchanged_by_gui_discovery(app, win):
    s = win.controller.session
    before = s.active.copy(deep=True)
    run(app, win, "alpha")
    run(app, win, "inductive")
    assert list(s.active.columns) == list(before.columns)
    assert s.active.dtypes.equals(before.dtypes) and s.active.index.equals(before.index)
    assert s.active.equals(before)
    assert fmt_int(len(s.active)) == "44"

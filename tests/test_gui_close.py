"""Proses berjalan, ekspor model, dan penutupan aplikasi (offscreen, B-2 langkah 6).

Worker "ditahan" dengan threading.Event (tanpa sleep tetap): fungsi discovery / ekspor XES
di-monkeypatch menjadi pembungkus yang menunggu gate lalu memanggil fungsi asli. Selama
tertahan, kondisi GUI diperiksa deterministik; setelah gate dibuka, selesainya ditunggu lewat
kondisi (wait_for). Exception di slot Qt / thread worker ditangkap lewat sys.excepthook dan
threading.excepthook.
"""

import json
import os
import sys
import threading
import time
import warnings

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
warnings.filterwarnings("ignore")

import pytest  # noqa: E402

QtWidgets = pytest.importorskip("PySide6.QtWidgets")

import analyzer  # noqa: E402
from analyzer import petri_render  # noqa: E402
from analyzer.loader import read_xes_raw  # noqa: E402
from analyzer.mapping import auto_mapping, normalize  # noqa: E402
from analyzer.model_export import read_run_summary  # noqa: E402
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
def errors(monkeypatch):
    """Exception tak tertangkap di slot Qt (sys.excepthook) atau thread worker (threading.excepthook)."""
    seen = []
    monkeypatch.setattr(sys, "excepthook", lambda t, v, tb: seen.append(f"{t.__name__}: {v}"))
    monkeypatch.setattr(threading, "excepthook", lambda a: seen.append(f"{a.exc_type.__name__}: {a.exc_value}"))
    return seen


@pytest.fixture
def win(app, raw, monkeypatch, errors):
    import gui.main_window as mw
    from gui import worker
    boxes, questions = [], []
    for name in ("information", "warning"):
        monkeypatch.setattr(mw.QMessageBox, name, lambda *a, _n=name, **k: boxes.append((_n, a[1:])))
    w = mw.MainWindow()
    w.boxes, w.questions = boxes, questions
    w.answer = mw.QMessageBox.Yes

    def question(*a, **k):
        questions.append(a[1:3])
        return w.answer
    monkeypatch.setattr(mw.QMessageBox, "question", question)
    c = w.controller
    c.session.commit(raw, normalize(raw.df, auto_mapping(raw.df.columns)))
    c.log_loaded.emit()
    c.active_log_changed.emit()
    w.show()
    assert wait_for(app, lambda: w.stats.stats is not None and worker.is_idle())
    yield w
    if w.isVisible():
        wait_for(app, lambda: worker.is_idle())
        w._closing = False
        w.close()
    assert not errors, errors


@pytest.fixture
def gate():
    ev = threading.Event()
    yield ev
    ev.set()          # jangan pernah meninggalkan worker tertahan


@pytest.fixture
def held_discovery(monkeypatch, gate):
    import gui.session as gs
    real = gs.discover

    def held(*a, **k):
        assert gate.wait(30), "gate tidak pernah dibuka"
        return real(*a, **k)
    monkeypatch.setattr(gs, "discover", held)
    return gate


def guarded(w):
    v = w.discovery_view
    return {"Buka file XES (tombol)": w.import_view.btn_open.isEnabled(),
            "Gunakan mapping": w.import_view.btn_apply.isEnabled(),
            "File → Buka file XES": w.open_action.isEnabled(),
            "File → Ekspor (CSV/XES)": any(a.isEnabled() for a in w.export_actions),
            "File → Ekspor → Model": any(a.isEnabled() for a in w.model_actions.values()),
            "Filter stack Simpan": w.save_stack_action.isEnabled(),
            "Filter stack Muat": w.load_stack_action.isEnabled(),
            "Filter…": w.filter_bar.btn_filter.isEnabled(),
            "Jalankan Alpha Miner": v.run_buttons["alpha"].isEnabled(),
            "Jalankan Inductive Miner": v.run_buttons["inductive"].isEnabled(),
            "Ekspor model (tombol)": any(b.isEnabled() for b in v.export_buttons.values())}


def run_model(app, w, alg="inductive"):
    assert w.controller.run_discovery(alg)
    assert wait_for(app, lambda: not w.controller.busy)
    return w.controller.model


# ==================================================================== proses berjalan
def test_discovery_busy_disables_actions_and_shows_status(app, win, held_discovery):
    from gui import worker
    held_discovery.set()
    run_model(app, win, "alpha")                       # ada model -> ekspor model aktif sebelum run
    held_discovery.clear()
    assert any(win.model_actions[f].isEnabled() for f in win.model_actions)
    assert win.discovery_view.run_buttons["inductive"].isEnabled()
    win.discovery_view.run_buttons["inductive"].click()
    app.processEvents()
    assert win.controller.busy_kind == "discovery"
    still_on = [k for k, on in guarded(win).items() if on]
    assert not still_on, still_on
    assert win.statusBar().currentMessage().startswith("Discovery Inductive Miner")
    assert win.lbl_elapsed.text() == "Berjalan 00:00"
    assert "Tunggu proses" in win.discovery_view.lbl_disabled.text()
    held_discovery.set()
    assert wait_for(app, lambda: not win.controller.busy and worker.is_idle())
    assert win.controller.model.record.algorithm == "inductive"
    assert guarded(win)["Jalankan Alpha Miner"] and guarded(win)["File → Ekspor → Model"]


def test_apply_in_open_filter_dialog_rejected_while_discovery_runs(app, win, held_discovery):
    from analyzer.filters import AttributeFilter
    c = win.controller
    dlg = win.open_filter_dialog([AttributeFilter("mandatory", "concept:name", ("O_Accepted",))])
    assert dlg is not None and dlg.has_changes()
    rev = c.session.revision
    assert c.run_discovery("inductive")              # discovery mulai saat dialog sudah terbuka
    dlg._on_apply()
    app.processEvents()
    assert dlg.isVisible(), "dialog harus tetap terbuka"
    assert "Tunggu proses" in dlg.lbl_error.text() and "Discovery Inductive Miner" in dlg.lbl_error.text()
    assert dlg.lbl_error.isVisible()
    assert c.busy_kind == "discovery" and c.session.revision == rev
    assert c.apply_filters(list(dlg.stack)) is False    # pengaman kedua di controller
    held_discovery.set()
    assert wait_for(app, lambda: not c.busy)
    assert c.model is not None and c.session.revision == rev
    dlg._on_apply()                                   # setelah selesai: Apply jalan normal
    assert wait_for(app, lambda: not c.busy and c.session.revision == rev + 1)
    assert c.model is None and "Model dihapus" in c.model_message


# ==================================================================== ekspor model
def test_export_model_four_formats_from_menu_and_button(app, win, monkeypatch, tmp_path):
    import gui.main_window as mw
    model = run_model(app, win, "inductive")
    asked = []

    def save(_parent, _title, default, _flt):
        asked.append(os.path.basename(default))
        return str(tmp_path / os.path.basename(default)), ""
    monkeypatch.setattr(mw.QFileDialog, "getSaveFileName", save)
    for fmt in ("png", "svg"):
        win.model_actions[fmt].trigger()
        assert wait_for(app, lambda: not win.controller.busy)
    for fmt in ("pnml", "json"):
        win.discovery_view.export_buttons[fmt].click()
        assert wait_for(app, lambda: not win.controller.busy)
    assert asked == ["synthetic_edge_cases_inductive.png", "synthetic_edge_cases_inductive.svg",
                     "synthetic_edge_cases_inductive.pnml", "synthetic_edge_cases_inductive_run.json"]
    names = sorted(p.name for p in tmp_path.iterdir())
    assert names == sorted(asked)                     # tanpa file .part tertinggal
    assert (tmp_path / asked[0]).read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    assert b"<svg" in (tmp_path / asked[1]).read_bytes()
    d = read_run_summary(str(tmp_path / asked[3]))
    assert d["app"]["version"] == analyzer.__version__ == "2.0.0.dev0"
    assert d["model"]["places"] == model.record.counts.places == 14
    assert [b[0] for b in win.boxes] == ["information"] * 4
    assert win._export_dir == str(tmp_path)


def test_model_export_disabled_without_model(app, win):
    assert not any(a.isEnabled() for a in win.model_actions.values())
    win.export_model("pnml")
    assert win.boxes[-1][1][1].startswith("Belum ada model")


def test_render_failure_disables_png_svg_only(app, win, monkeypatch, tmp_path):
    import gui.main_window as mw

    def boom(*_a, **_k):
        raise RenderError("Graphviz 'dot' tidak ditemukan (uji).")
    monkeypatch.setattr(petri_render, "render_dot", boom)
    run_model(app, win, "alpha")
    en = {f: a.isEnabled() for f, a in win.model_actions.items()}
    assert en == {"png": False, "svg": False, "pnml": True, "json": True}
    assert "PNG/SVG tidak tersedia" in win.discovery_view.lbl_export_note.text()
    monkeypatch.setattr(mw.QFileDialog, "getSaveFileName",
                        lambda *_a: (str(tmp_path / "m_run.json"), ""))
    win.export_model("png")                           # dipanggil paksa -> pesan, tanpa file
    assert "render gagal" in win.boxes[-1][1][1] and not list(tmp_path.iterdir())
    win.export_model("json")
    assert wait_for(app, lambda: not win.controller.busy)
    d = json.loads((tmp_path / "m_run.json").read_text(encoding="utf-8"))
    assert d["render"] == {"status": "failed", "error": "Graphviz 'dot' tidak ditemukan (uji)."}


# ==================================================================== penutupan aplikasi
def test_close_when_idle_closes_immediately(app, win):
    assert win.close() is True
    assert not win.isVisible() and win.questions == []


def test_close_during_discovery_waits_then_closes(app, win, held_discovery, errors):
    from gui import worker
    c = win.controller
    assert c.run_discovery("inductive")
    assert win.close() is False                      # konfirmasi -> menunggu
    assert len(win.questions) == 1 and "Discovery Inductive Miner" in win.questions[0][1]
    assert win.isVisible() and win._closing and c.closing
    assert not win.centralWidget().isEnabled() and not win.menuBar().isEnabled()
    assert win.statusBar().currentMessage() == "Menunggu proses selesai sebelum menutup…"
    # klik tutup kedua: tidak ada dialog kedua, jendela tetap ada
    assert win.close() is False and len(win.questions) == 1 and win.isVisible()
    # tidak ada job baru (termasuk job ringan seperti statistik)
    n = worker.active_count()
    assert n == 1
    assert c.run_discovery("alpha") is False and c.apply_filters([]) is False
    assert c.run_job("x", lambda _p: None, lambda _r: None, lambda _m: None) is False
    assert worker.start(lambda _p: None, lambda _r: None, lambda _m: None) is None
    win.stats.recompute()
    assert worker.active_count() == n
    held_discovery.set()
    assert wait_for(app, lambda: not win.isVisible())
    assert worker.is_idle() and c.model is None       # hasil tidak dipasang/ditampilkan
    assert not errors, errors


def test_close_during_xes_export_finishes_file(app, win, monkeypatch, gate, tmp_path, errors):
    import gui.main_window as mw
    from gui import worker
    real = mw.export_xes

    def held(*a, **k):
        assert gate.wait(30)
        return real(*a, **k)
    monkeypatch.setattr(mw, "export_xes", held)
    target = tmp_path / "log_aktif.xes.gz"
    monkeypatch.setattr(mw.QFileDialog, "getSaveFileName", lambda *_a: (str(target), "XES terkompresi (*.xes.gz)"))
    win.export_xes()
    assert win.controller.busy_kind == "export"
    assert win.close() is False and len(win.questions) == 1 and win.isVisible()
    n_boxes = len(win.boxes)
    gate.set()
    assert wait_for(app, lambda: not win.isVisible())
    assert target.exists() and target.stat().st_size > 0      # file tetap diselesaikan
    assert not list(tmp_path.glob("*.part"))
    assert len(win.boxes) == n_boxes                          # hasil tidak ditampilkan
    assert worker.is_idle() and not errors, errors


def test_close_cancelled_keeps_running(app, win, held_discovery):
    import gui.main_window as mw
    win.answer = mw.QMessageBox.No
    assert win.controller.run_discovery("alpha")
    assert win.close() is False and win.isVisible() and not win._closing and not win.controller.closing
    assert win.centralWidget().isEnabled()
    held_discovery.set()
    assert wait_for(app, lambda: not win.controller.busy)
    assert win.controller.model is not None                   # hasil tetap dipasang


def test_about_shows_dev_version(app, win, monkeypatch):
    import gui.main_window as mw
    seen = []
    monkeypatch.setattr(mw.QMessageBox, "about", lambda _p, _t, text: seen.append(text))
    win.show_about()
    assert analyzer.__version__ == "2.0.0.dev0" and "2.0.0.dev0" in seen[0]

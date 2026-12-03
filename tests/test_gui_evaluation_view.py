"""Tab Evaluation + baris status Discovery (offscreen) dan kamus terjemahan diagnostik."""

import importlib.util
import multiprocessing as mp

import pytest

from tests import eval_fakes as fakes
from tests.test_gui_close import app, errors, raw, run_model, wait_for, win  # noqa: F401  (fixture)

from analyzer import evaluation as ev
from analyzer import petri_render
from analyzer.petri_render import RenderError
from gui.evaluation_controller import EVAL_CLEARED
from gui.evaluation_view import (APP_LABEL, COL_NOTE, COL_TIME, COL_VALUE, NO_MODEL_TEXT, STOPS_AT_FIRST,
                                 row_texts)


@pytest.fixture(autouse=True)
def _no_orphans():
    yield
    assert mp.active_children() == []


def done(app, w):
    assert wait_for(app, lambda: not w.controller.busy, timeout=90)


def result(key, **kw):
    return ev.MetricResult(key, key, **kw)


def test_dictionary_keys_exist_in_installed_woflan():
    origin = importlib.util.find_spec("pm4py.algo.analysis.woflan.algorithm").origin
    with open(origin, encoding="utf-8") as fh:
        source = fh.read()
    keys = list(ev.SOUNDNESS_TRANSLATIONS) + list(ev.SOUNDNESS_PREFIX_TRANSLATIONS)
    assert [k for k in keys if k not in source] == []


def test_translate_soundness():
    assert ev.translate_soundness("Input is ok.") == "Input valid."
    assert ev.translate_soundness("The following tasks are dead: [a, b]") == "Task berikut mati (dead): [a, b]"
    assert "WF-net" in ev.translate_soundness("Petri Net is a not a worflow net.")
    assert ev.translate_soundness("Input is ok") is None and ev.translate_soundness("pesan lain") is None


def test_row_texts():
    assert row_texts(None) == ("-", "-", "")
    assert row_texts(result("precision")) == ("menunggu", "-", "")
    assert row_texts(result("precision", status="running"), 3.7)[0] == "menghitung… 3 detik"
    assert row_texts(result("precision", status="ok", value=0.82341, seconds=0.354)) == ("0,8234", "0,35 detik", "")
    fit = result("fitness", status="ok", value=1.0, seconds=1.0,
                 details={"average_trace_fitness": 0.98765, "percentage_of_fitting_traces": 50.0})
    assert row_texts(fit)[2] == "rata-rata trace 0,9877 · 50,00% trace fit"
    assert row_texts(result("soundness", status="ok", value=False, label="Not Sound", seconds=0.1))[0] == "Not Sound"
    na = result("soundness", status="na", error="melebihi batas waktu 120 detik")
    assert row_texts(na) == ("N/A", "-", "N/A — melebihi batas waktu 120 detik")


def test_real_evaluation_fills_table_and_diagnostics(app, win):
    view, c = win.evaluation_view, win.controller
    assert view.disabled_reason() == NO_MODEL_TEXT and not view.btn_run.isEnabled()
    model = run_model(app, win, "alpha")
    assert view.btn_run.isEnabled() and not view.btn_stop.isEnabled() and view.viewer.has_content
    assert win.discovery_view.lbl_eval.text() == "Evaluasi: belum dijalankan"
    order = []
    c.evaluation.metric_changed.connect(order.append)
    view.btn_run.click()
    assert c.evaluation.running and not view.btn_run.isEnabled() and view.btn_stop.isEnabled()
    assert not view.spin_timeout.isEnabled() and "sedang berjalan" in win.discovery_view.lbl_eval.text()
    assert c.busy_msg == "Evaluasi model…" and win.lbl_elapsed.text().startswith("Berjalan ")
    assert c.evaluation.timeout_s == ev.DEFAULT_TIMEOUT_S
    done(app, win)
    assert list(dict.fromkeys(order)) == [s.key for s in ev.DEFAULT_METRICS]
    rows = c.evaluation.result.metrics
    assert [view.table.item(r, 0).text() for r in range(5)] == [
        "Soundness", "Fitness", "Precision", "Generalization", "Simplicity"]
    for key, m in rows.items():
        expected = m.label if key == "soundness" else f"{m.value:.4f}".replace(".", ",")
        assert view.table.text(key, COL_VALUE) == expected
        assert view.table.text(key, COL_TIME).endswith(" detik")
    diag = view.lbl_diag.text()
    for msg in rows["soundness"].diagnostics:
        assert msg in diag and ev.translate_soundness(msg) in diag
    assert STOPS_AT_FIRST in diag and APP_LABEL in diag and "DeprecatedWarning" in diag
    assert f"tanpa arc masuk: {model.record.counts.transitions_without_input}" in diag
    assert view.lbl_summary.text().startswith("Evaluasi selesai: 5 dari 5 berhasil · total ")
    assert "selesai 5/5" in win.discovery_view.lbl_eval.text()
    win.discovery_view.lbl_eval.linkActivated.emit("evaluation")
    assert win.stack.currentWidget() is view


def test_no_limit_stop_and_clearing(app, win):
    view, c = win.evaluation_view, win.controller
    run_model(app, win)
    c.evaluation.metrics = (fakes.spec("simplicity", fakes.value_half), fakes.spec("soundness", fakes.sleep_forever))
    view.chk_no_limit.setChecked(True)
    assert not view.spin_timeout.isEnabled()
    view.btn_run.click()
    assert c.evaluation.timeout_s is None
    assert wait_for(app, lambda: view.table.text("soundness", COL_VALUE).startswith("menghitung…"))
    assert view.table.text("simplicity", COL_VALUE) == "0,5000" and view.box_diag.isHidden()
    view.btn_stop.click()
    assert not view.btn_stop.isEnabled()
    done(app, win)
    assert view.table.text("soundness", COL_NOTE) == "N/A — dihentikan pengguna"
    assert "hasil sebagian" in view.lbl_summary.text() and "1 berhasil, 1 N/A" in view.lbl_summary.text()
    assert "dihentikan 1/2" in win.discovery_view.lbl_eval.text()
    run_model(app, win, "alpha")
    assert view.table.text("simplicity", COL_VALUE) == "-" and view.lbl_message.text() == EVAL_CLEARED
    assert view.box_diag.isHidden() and view.lbl_summary.isHidden()


def test_render_failure_still_allows_evaluation(app, win, monkeypatch):
    def boom(*_a, **_k):
        raise RenderError("dot tidak ditemukan")
    monkeypatch.setattr(petri_render, "render_dot", boom)
    model = run_model(app, win)
    view = win.evaluation_view
    assert model.svg is None and not view.viewer.has_content
    assert view.viewer.message == win.discovery_view.viewer.message and "Render gagal" in view.viewer.message
    assert view.btn_run.isEnabled()

"""Controller evaluasi (offscreen): progres bertahap, Hentikan, timeout, pengosongan, hasil lama.

Fungsi metrik tiruan (tests/eval_fakes.py) dijalankan di proses anak sungguhan; kondisi ditunggu
lewat wait_for, tanpa sleep tetap.
"""

import multiprocessing as mp

import pytest

from tests import eval_fakes as fakes
from tests.test_gui_close import app, errors, raw, run_model, wait_for, win  # noqa: F401  (fixture)

from analyzer.filters import AttributeFilter
from gui.evaluation_controller import BUSY_KIND, EVAL_CLEARED

SLOW = (fakes.spec("simplicity", fakes.value_half), fakes.spec("soundness", fakes.sleep_forever))
FAST = (fakes.spec("simplicity", fakes.value_half), fakes.spec("fitness", fakes.value_half))


@pytest.fixture(autouse=True)
def _no_orphans():
    yield
    assert mp.active_children() == []


def start(w, specs, timeout_s=None):
    e = w.controller.evaluation
    e.metrics = specs
    assert e.start(timeout_s)
    return e


def idle(app, w):
    assert wait_for(app, lambda: not w.controller.busy)


def keep_case_filter():
    return [AttributeFilter(column="concept:name", mode="mandatory", values=["A"])]


def test_progress_arrives_gradually_then_stop_keeps_values(app, win):
    run_model(app, win)
    c = win.controller
    changed = []
    c.evaluation.metric_changed.connect(changed.append)
    e = start(win, SLOW)
    assert c.busy_kind == BUSY_KIND and e.running
    assert wait_for(app, lambda: e.rows["soundness"].status == "running")
    assert e.rows["simplicity"].value == 0.5 and e.result is None
    assert changed == ["simplicity", "simplicity", "soundness"]
    assert e.stop() and e.stopping
    idle(app, win)
    assert not e.running and e.result.stopped_by_user and not e.result.complete
    assert e.rows["simplicity"].value == 0.5 and e.rows["soundness"].error_kind == "stopped"
    assert not e.stop()


def test_timeout(app, win):
    run_model(app, win)
    e = start(win, SLOW, timeout_s=1)
    idle(app, win)
    assert e.rows["soundness"].error_kind == "timeout" and e.result.complete


def test_other_jobs_rejected_while_evaluating(app, win):
    model = run_model(app, win)
    c = win.controller
    e = start(win, SLOW)
    assert not c.run_discovery("alpha") and not c.apply_filters([]) and not e.start(None)
    assert c.model is model and e.running
    e.stop()
    idle(app, win)


def test_filter_apply_clears_result(app, win):
    run_model(app, win)
    c = win.controller
    e = start(win, FAST)
    idle(app, win)
    assert e.result is not None and e.message == ""
    assert c.apply_filters(keep_case_filter())
    idle(app, win)
    assert e.result is None and e.rows == {} and e.message == EVAL_CLEARED


def test_new_discovery_clears_result_and_reevaluation_clears_message(app, win):
    run_model(app, win)
    e = start(win, FAST)
    idle(app, win)
    run_model(app, win, "alpha")
    assert e.result is None and e.rows == {} and e.message == EVAL_CLEARED
    start(win, FAST)
    assert e.message == "" and e.result is None
    idle(app, win)
    assert e.result is not None


def test_result_for_stale_model_is_discarded(app, win):
    """Pengaman kedua: model berganti saat run (hanya mungkin lewat kode)."""
    model = run_model(app, win)
    c = win.controller
    e = start(win, SLOW)
    c._set_model(model, "")
    assert e.rows == {} and e.message == EVAL_CLEARED
    idle(app, win)
    assert e.result is None and e.rows == {} and not e.running


def test_cannot_start_without_model_or_cases(app, win):
    c = win.controller
    assert not c.evaluation.can_start() and not c.evaluation.start(None)
    run_model(app, win)
    assert c.evaluation.can_start()
    assert c.apply_filters([AttributeFilter(column="concept:name", mode="mandatory", values=["tidak ada"])])
    idle(app, win)
    assert c.active_case_count() == 0 and not c.evaluation.start(None) and not c.busy

"""Penutupan aplikasi saat evaluasi dan ekspor ringkasan run berisi `evaluation` (offscreen)."""

import multiprocessing as mp
import sys

import pytest

from tests import eval_fakes as fakes
from tests.test_gui_close import app, errors, guarded, raw, run_model, wait_for, win  # noqa: F401  (fixture)

from analyzer.evaluation import DISPLAY_ORDER
from analyzer.model_export import read_run_summary
from gui.main_window import CLOSE_EVAL_QUESTION, CLOSING_EVAL_MSG

SLOW = (fakes.spec("simplicity", fakes.value_half), fakes.spec("soundness", fakes.sleep_forever))
FIVE = tuple(fakes.spec(k, fakes.value_half) for k in
             ("simplicity", "fitness", "generalization", "precision", "soundness"))


@pytest.fixture(autouse=True)
def _no_orphans():
    yield
    assert mp.active_children() == []


def start_slow(app, w):
    run_model(app, w)
    e = w.controller.evaluation
    e.metrics = SLOW
    assert e.start(None)
    assert wait_for(app, lambda: e.rows["soundness"].status == "running")
    return e


def pid_alive(pid: int) -> bool:
    """Tanpa os.kill: di Windows os.kill meng-terminate proses."""
    import ctypes
    from ctypes import wintypes
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel32.OpenProcess(0x1000, False, pid)       # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return False
    code = wintypes.DWORD()
    ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
    kernel32.CloseHandle(handle)
    return bool(ok) and code.value == 259                   # STILL_ACTIVE


def test_busy_disables_actions_but_tabs_stay(app, win):
    start_slow(app, win)
    assert not any(guarded(win).values()), guarded(win)
    assert not win.evaluation_view.btn_run.isEnabled() and win.evaluation_view.btn_stop.isEnabled()
    assert win.tabs.isEnabled() and win.stats_view.isEnabled() and win.cases_view.isEnabled()
    win.tabs.setCurrentIndex(2)
    assert win.stack.currentWidget() is win.stats_view
    win.controller.evaluation.stop()
    assert wait_for(app, lambda: not win.controller.busy)


def test_close_cancelled_keeps_evaluating(app, win):
    e = start_slow(app, win)
    win.answer = 0x00010000                                 # QMessageBox.No
    assert not win.close() and win.isVisible() and e.running and not e.stopping
    assert win.questions[-1] == ("Tutup aplikasi", CLOSE_EVAL_QUESTION)
    e.stop()
    assert wait_for(app, lambda: not win.controller.busy)


@pytest.mark.skipif(sys.platform != "win32", reason="cek PID memakai API Windows")
def test_close_during_evaluation_kills_child(app, win, errors):
    start_slow(app, win)
    children = mp.active_children()
    assert len(children) == 1 and pid_alive(children[0].pid)
    pid = children[0].pid
    assert not win.close()                                  # menunggu worker, lalu tutup sendiri
    assert win.questions == [("Tutup aplikasi", CLOSE_EVAL_QUESTION)]
    assert win.statusBar().currentMessage() == CLOSING_EVAL_MSG
    assert wait_for(app, lambda: not win.isVisible(), timeout=15)
    assert mp.active_children() == [] and children[0].exitcode is not None
    assert not pid_alive(pid) and not errors


@pytest.mark.parametrize("stop", [False, True])
def test_run_summary_export_includes_evaluation(app, win, monkeypatch, tmp_path, stop):
    import gui.main_window as mw
    run_model(app, win)
    path = str(tmp_path / "run.json")
    monkeypatch.setattr(mw.QFileDialog, "getSaveFileName", lambda *a: (path, ""))

    def export():
        win.discovery_view.export_buttons["json"].click()
        assert wait_for(app, lambda: not win.controller.busy)
        return read_run_summary(path)["evaluation"]

    assert export() is None
    e = win.controller.evaluation
    e.metrics = SLOW[:1] + FIVE[1:4] + SLOW[1:] if stop else FIVE
    assert e.start(None)
    assert not win.model_actions["json"].isEnabled()
    if stop:
        assert wait_for(app, lambda: e.rows["soundness"].status == "running")
        e.stop()
    assert wait_for(app, lambda: not win.controller.busy)
    d = export()
    assert d == e.result.to_dict()
    assert d["complete"] is (not stop) and set(d["metrics"]) == set(DISPLAY_ORDER)
    run_model(app, win, "alpha")
    assert export() is None

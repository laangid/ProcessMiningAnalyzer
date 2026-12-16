"""Tab Perbandingan lewat MainWindow (offscreen)."""

import csv

import pytest
from PySide6.QtCore import Qt

from analyzer.filters import AttributeFilter
from gui.comparison_view import DIFFER_TEXT, EMPTY_TEXT
from tests.test_gui_discovery import app, raw, run, wait_for, win  # noqa: F401 (fixture)


def evaluate(app, w):
    e = w.controller.evaluation
    assert e.start(120)
    assert w.controller.busy
    assert wait_for(app, lambda: not w.controller.busy, 120)


def apply(app, w):
    c = w.controller
    assert c.apply_filters([AttributeFilter(column="concept:name", values=(c.session.active["concept:name"].iloc[0],),
                                            mode="mandatory")])
    assert wait_for(app, lambda: not c.busy)


def test_empty_history(app, win):
    v = win.comparison_view
    assert v.lbl_info.text() == EMPTY_TEXT and v.model.columnCount() == 0
    assert not any(b.isEnabled() for b in (v.btn_remove, v.btn_clear, v.btn_export))
    assert not v.lbl_warning.isVisibleTo(v)


def test_runs_and_evaluation_appear_and_survive_filter(app, win):
    c, v = win.controller, win.comparison_view
    run(app, win, "alpha")
    run(app, win, "heuristics")
    assert v.model.columnCount() == 2
    assert v.model.headerData(1, Qt.Horizontal) == "#2 Heuristics Miner"
    assert v.model.text("Fitness", 1) == "belum dievaluasi"
    evaluate(app, win)
    assert v.model.text("Fitness", 1) != "belum dievaluasi" and v.model.text("Fitness", 0) == "belum dievaluasi"
    assert v.model.text("Soundness", 1) in ("Sound", "Not Sound")
    apply(app, win)
    assert c.model is None and not c.evaluation.rows          # model aktif tetap dikosongkan
    assert v.model.columnCount() == 2 and not v.lbl_warning.isVisibleTo(v)
    run(app, win, "alpha")
    assert v.model.columnCount() == 3 and v.lbl_warning.isVisibleTo(v)
    assert v.lbl_warning.text() == DIFFER_TEXT


def test_same_algorithm_twice_identical_structure(app, win):
    run(app, win, "heuristics")
    run(app, win, "heuristics")
    m = win.comparison_view.model
    for label in ("Place", "Transition berlabel", "Transition silent", "Arc", "Initial → final marking"):
        assert m.text(label, 0) == m.text(label, 1)


def test_busy_disables_buttons_and_discarded_result_not_recorded(app, win):
    c, v = win.controller, win.comparison_view
    run(app, win, "inductive")
    v.table.selectColumn(0)
    assert v.btn_remove.isEnabled() and v.btn_clear.isEnabled() and v.btn_export.isEnabled()
    win.discovery_view.run_buttons["alpha"].click()
    assert c.busy
    assert not any(b.isEnabled() for b in (v.btn_remove, v.btn_clear, v.btn_export))
    c.session.revision += 1                                   # log aktif "berganti" saat run berjalan
    assert wait_for(app, lambda: not c.busy)
    assert len(c.history) == 1


def test_remove_clear_and_export(app, win, monkeypatch, tmp_path):
    import gui.comparison_view as cv
    import gui.main_window as mw
    c, v = win.controller, win.comparison_view
    for alg in ("alpha", "heuristics", "inductive"):
        run(app, win, alg)
    v.table.selectColumn(1)
    v.btn_remove.click()
    assert [e.record.algorithm for e in c.history.entries] == ["alpha", "inductive"]

    path = str(tmp_path / "banding.csv")
    monkeypatch.setattr(mw.QFileDialog, "getSaveFileName", lambda *a, **k: (path, ""))
    v.btn_export.click()
    assert wait_for(app, lambda: not c.busy and any(k == "information" for k, _ in win.boxes))
    with open(path, encoding="utf-8-sig", newline="") as fh:
        assert next(csv.reader(fh)) == ["parameter", "run_1", "run_3"]

    monkeypatch.setattr(cv.QMessageBox, "question", lambda *a, **k: cv.QMessageBox.No)
    v.btn_clear.click()
    assert len(c.history) == 2
    monkeypatch.setattr(cv.QMessageBox, "question", lambda *a, **k: cv.QMessageBox.Yes)
    v.btn_clear.click()
    assert len(c.history) == 0 and v.lbl_info.text() == EMPTY_TEXT
    assert c.model is not None                                # model aktif tidak disentuh

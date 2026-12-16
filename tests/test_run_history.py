"""Riwayat run & tabel perbandingan: analyzer/run_history.py."""

import csv
import threading
import warnings

import pytest

from analyzer import evaluation as ev
from analyzer.discovery import discover
from analyzer.filters import AttributeFilter, apply_stack
from analyzer.loader import ACT_COL
from analyzer.run_history import (NOT_EVALUATED, ROW_LABELS, RunHistory, comparison_rows, logs_differ,
                                  write_csv)
from tests.discovery_fixtures import parallel_bc_log


@pytest.fixture(autouse=True)
def _quiet():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        yield


def fake_eval(fitness=0.5, stopped=False):
    def metric(value, label=None, status="ok", error=None):
        return {"status": status, "value": value, "label": label, "error": error}

    return {"stopped_by_user": stopped, "metrics": {
        "soundness": metric(False, "Not Sound"),
        "fitness": metric(fitness),
        "precision": metric(None, status="na", error="dihentikan pengguna" if stopped else "melebihi batas"),
        "generalization": metric(0.25),
        "simplicity": metric(1.0),
    }}


def record(alg="alpha", **kw):
    return discover(parallel_bc_log(), alg, source_name="fixture.xes", **kw).record


def cells(history):
    return dict(comparison_rows(history.entries))


def test_add_numbers_and_unevaluated_rows():
    h = RunHistory()
    assert [h.add(record(a)) for a in ("alpha", "heuristics", "inductive")] == [1, 2, 3]
    rows = comparison_rows(h.entries)
    assert tuple(label for label, _ in rows) == ROW_LABELS
    t = cells(h)
    assert t["Algoritma"] == ["Alpha Miner", "Heuristics Miner", "Inductive Miner"]
    assert t["Parameter"][0] == "default" and t["Parameter"][1].startswith("default (dependency_threshold")
    assert t["Filter stack"] == ["tanpa filter"] * 3
    for label in ("Soundness", "Fitness", "Precision", "Generalization", "Simplicity"):
        assert t[label] == [NOT_EVALUATED] * 3
    assert [e.title for e in h.entries][1] == "#2 Heuristics Miner"


def test_evaluation_updates_only_target_and_overwrites():
    h = RunHistory()
    first, second = h.add(record()), h.add(record("inductive"))
    data = fake_eval(0.5)
    assert h.set_evaluation(second, data)
    data["metrics"]["fitness"]["value"] = 0.0          # riwayat memegang salinan
    t = cells(h)
    assert t["Fitness"] == [NOT_EVALUATED, "0,5000"]
    assert t["Soundness"][1] == "Not Sound"
    assert t["Precision"][1] == "N/A — melebihi batas"
    assert h.set_evaluation(second, fake_eval(0.75))
    assert cells(h)["Fitness"] == [NOT_EVALUATED, "0,7500"]
    assert first == 1


def test_stopped_evaluation_marked_partial():
    h = RunHistory()
    h.set_evaluation(h.add(record()), fake_eval(stopped=True))
    t = cells(h)
    assert t["Fitness"] == ["0,5000 (hasil sebagian)"]
    assert t["Precision"] == ["N/A — dihentikan pengguna (hasil sebagian)"]


def test_real_evaluation_dict_accepted():
    model = discover(parallel_bc_log(), "inductive")
    result = ev.run_evaluation(parallel_bc_log(), model.net, model.im, model.fm, stop_event=threading.Event())
    h = RunHistory()
    h.set_evaluation(h.add(model.record), result.to_dict())
    t = cells(h)
    assert t["Fitness"] == ["1,0000"] and t["Soundness"] == ["Sound"]


def test_remove_clear_and_numbers_not_reused():
    h = RunHistory()
    for _ in range(3):
        h.add(record())
    assert h.remove([2]) == 1 and [e.number for e in h.entries] == [1, 3]
    assert not h.set_evaluation(2, fake_eval())
    assert h.add(record()) == 4
    h.clear()
    assert len(h) == 0 and h.add(record()) == 5


def test_logs_differ():
    h = RunHistory()
    h.add(record("alpha"))
    h.add(record("inductive"))
    assert not logs_differ(h.entries)
    stack = [AttributeFilter(column=ACT_COL, values=("a",), mode="mandatory")]
    active = apply_stack(parallel_bc_log(), stack).df
    h.add(discover(active, "alpha", source_name="fixture.xes", filters=stack).record)
    assert logs_differ(h.entries)                       # filter stack berbeda, case/event sama
    assert cells(h)["Filter stack"][2].startswith("1) ")
    h.remove([3])
    h.add(discover(parallel_bc_log(), "alpha", source_name="lain.xes").record)
    assert logs_differ(h.entries)


def test_csv_round_trip(tmp_path):
    h = RunHistory()
    h.set_evaluation(h.add(record()), fake_eval(0.123456789))
    h.add(record("heuristics"))
    path = tmp_path / "banding.csv"
    assert write_csv(h.entries, str(path)) == 2
    raw = path.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    with open(path, encoding="utf-8-sig", newline="") as fh:
        table = {row[0]: row[1:] for row in csv.reader(fh)}
    assert table["parameter"] == ["run_1", "run_2"]
    assert table["algorithm"] == ["alpha", "heuristics"]
    assert float(table["fitness"][0]) == 0.123456789 and table["fitness"][1] == ""
    assert table["soundness"] == ["false", ""]
    assert table["precision"] == ["", ""] and table["precision_error"] == ["melebihi batas", ""]
    assert '"and_threshold"' in table["pm4py_defaults"][1]
    assert table["cases"][0] == str(h.entries[0].record.cases)
    assert list(tmp_path.iterdir()) == [path]

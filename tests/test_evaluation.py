"""Evaluasi headless: analyzer/evaluation.py (pembaca hasil, runner proses anak, nilai vs PM4Py)."""

from __future__ import annotations

import enum
import json
import multiprocessing as mp
import os
import subprocess
import sys
import threading
import warnings

import numpy as np
import pm4py
import pytest

from analyzer import evaluation as ev
from analyzer.discovery import EmptyLogError, discover, pm4py_input
from analyzer.loader import read_xes_raw
from analyzer.mapping import auto_mapping, normalize
from analyzer.model_export import export_model, read_run_summary
from tests import eval_fakes as fakes

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(scope="module")
def log():
    raw = read_xes_raw(os.path.join(ROOT, "data", "synthetic_edge_cases.xes"))
    return normalize(raw.df, auto_mapping(raw.df.columns)).df


@pytest.fixture(autouse=True)
def _no_orphans():
    yield
    assert mp.active_children() == []


def run(log, *specs, **kwargs):
    return ev.run_evaluation(log, None, None, None, metrics=specs, **kwargs)


# ==================================================================== pembaca
class Key(enum.Enum):
    DIAGNOSTIC_MESSAGES = "diagnostic_messages"


@pytest.mark.parametrize("key", [Key.DIAGNOSTIC_MESSAGES, "diagnostic_messages"])
@pytest.mark.parametrize("status,label", [(False, "Not Sound"), (True, "Sound"), (np.False_, "Not Sound")])
def test_read_soundness_tuple(status, label, key):
    out = ev.read_soundness((status, {"s_c_net": object(), key: ["Input is ok.", "x"]}))
    assert (out["status"], out["value"], out["label"]) == ("ok", bool(status), label)
    assert type(out["value"]) is bool
    assert out["diagnostics"] == ["Input is ok.", "x"]


def test_read_soundness_bool_only():
    out = ev.read_soundness(True)
    assert (out["value"], out["label"], out["diagnostics"]) == (True, "Sound", None)


@pytest.mark.parametrize("raw", [None, "Sound", 1, (1, {}), (True,), (True, {}, 3), {"sound": True}])
def test_read_soundness_unknown_shape(raw):
    out = ev.read_soundness(raw)
    assert (out["status"], out["value"], out["error_kind"]) == ("na", None, "format")
    assert "format hasil check_soundness tidak dikenal" in out["error"]
    assert "label" not in out


def test_read_fitness():
    raw = {"perc_fit_traces": 50.0, "average_trace_fitness": np.float64(0.9), "log_fitness": 0.8,
           "percentage_of_fitting_traces": 50.0}
    out = ev.read_fitness(raw)
    assert (out["status"], out["value"]) == ("ok", 0.8)
    assert out["details"] == {k: float(v) for k, v in raw.items()}
    missing = ev.read_fitness({"average_trace_fitness": 1.0})
    assert (missing["status"], missing["value"], missing["error_kind"]) == ("na", None, "format")
    assert "log_fitness" in missing["error"] and missing["details"] == {"average_trace_fitness": 1.0}
    nan = ev.read_fitness({"log_fitness": float("nan")})
    assert (nan["value"], nan["error_kind"], nan["details"]) == (None, "nan", {"log_fitness": None})
    assert ev.read_fitness(0.5)["error_kind"] == "format"


@pytest.mark.parametrize("raw,kind", [(float("nan"), "nan"), (float("inf"), "nan"), (None, "format"),
                                      (True, "format")])
def test_read_float_na(raw, kind):
    out = ev.read_float(raw)
    assert (out["status"], out["value"], out["error_kind"]) == ("na", None, kind)


# ==================================================================== nilai vs PM4Py langsung
@pytest.mark.parametrize("algorithm", ["alpha", "heuristics", "inductive"])
def test_values_identical_to_pm4py(log, algorithm):
    before = log.copy(deep=True)
    model = discover(log, algorithm)
    net, im, fm = model.net, model.im, model.fm
    result = ev.run_evaluation(log, net, im, fm)
    assert log.equals(before) and list(log.columns) == list(before.columns)
    assert list(log.dtypes) == list(before.dtypes) and log.index.equals(before.index)

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        data = pm4py_input(log)
        fitness = pm4py.fitness_token_based_replay(data, net, im, fm)
        sound, diag = pm4py.check_soundness(net, im, fm)
        direct = {
            "simplicity": pm4py.simplicity_petri_net(net, im, fm),
            "fitness": fitness["log_fitness"],
            "precision": pm4py.precision_token_based_replay(data, net, im, fm),
            "generalization": pm4py.generalization_tbr(data, net, im, fm),
            "soundness": sound,
        }
    m = result.metrics
    assert {k: v.status for k, v in m.items()} == dict.fromkeys(direct, "ok")
    assert {k: v.value for k, v in m.items()} == direct
    assert m["fitness"].details == fitness
    messages = next(v for k, v in diag.items() if getattr(k, "value", k) == "diagnostic_messages")
    assert m["soundness"].diagnostics == [str(x) for x in messages]
    assert m["soundness"].label == ("Sound" if sound else "Not Sound")
    assert "DeprecatedWarning" in [w["category"] for w in m["soundness"].warnings]
    assert all(v.seconds >= 0 and v.error is None and v.error_kind is None for v in m.values())
    assert result.complete and not result.stopped_by_user
    assert result.execution_order == ("simplicity", "fitness", "generalization", "precision", "soundness")
    assert [x.key for x in result.ordered()] == list(ev.DISPLAY_ORDER)
    d = result.to_dict()
    assert d["settings"] == {"timeout_seconds_per_metric": 120,
                             "execution_order": list(result.execution_order), "pm4py_progress_bar": False}
    assert json.loads(json.dumps(d, allow_nan=False)) == d


def test_empty_log_does_not_spawn(log, monkeypatch):
    monkeypatch.setattr(ev._Run, "one_process", lambda self: pytest.fail("tidak boleh spawn"))
    with pytest.raises(EmptyLogError):
        run(log.iloc[0:0], fakes.spec("a", fakes.value_half))


# ==================================================================== runner
def test_events_and_results(log):
    events = []
    result = run(log, fakes.fit_spec("a", fakes.rows_and_columns), fakes.spec("b", fakes.return_nan),
                 fakes.spec("c", fakes.raise_long), fakes.spec("d", fakes.warn_twice),
                 on_event=lambda kind, key, r: events.append((kind, key, r.status)))
    a, b, c, d = (result.metrics[k] for k in "abcd")
    assert (a.value, a.details["columns"]) == (len(log), 3)      # hanya proyeksi 3 kolom
    assert (b.status, b.value, b.error_kind, b.error) == ("na", None, "nan", ev.MSG_NAN)
    assert c.error_kind == "exception" and c.error.startswith("ValueError: xxx") and len(c.error) == 300
    assert d.warnings == [{"category": "DeprecationWarning", "message": "lama"}]
    assert events == [("start", "a", "running"), ("done", "a", "ok"), ("start", "b", "running"),
                      ("done", "b", "na"), ("start", "c", "running"), ("done", "c", "na"),
                      ("start", "d", "running"), ("done", "d", "ok")]
    assert result.complete


def test_timeout_then_next_metric_in_new_process(log):
    result = run(log, fakes.spec("slow", fakes.sleep_forever), fakes.spec("next", fakes.value_half),
                 timeout_s=1)
    slow, nxt = result.metrics["slow"], result.metrics["next"]
    assert (slow.status, slow.value, slow.error_kind, slow.seconds) == ("na", None, "timeout", None)
    assert slow.error == "melebihi batas waktu 1 detik"
    assert (nxt.status, nxt.value) == ("ok", 0.5)
    assert result.complete and result.to_dict()["settings"]["timeout_seconds_per_metric"] == 1


def test_default_order_runs_soundness_last():
    assert [s.key for s in ev.DEFAULT_METRICS] == ["simplicity", "fitness", "generalization", "precision",
                                                   "soundness"]


def default_order_fakes():
    """Urutan DEFAULT_METRICS dengan fungsi tiruan: soundness tidak pernah selesai."""
    return [fakes.spec(s.key, fakes.sleep_forever if s.key == "soundness" else fakes.value_half)
            for s in ev.DEFAULT_METRICS]


def test_soundness_timeout_keeps_other_values(log):
    result = run(log, *default_order_fakes(), timeout_s=1)
    assert result.metrics["soundness"].error_kind == "timeout"
    assert [m.value for k, m in result.metrics.items() if k != "soundness"] == [0.5] * 4
    assert result.complete


def test_stop_during_soundness_keeps_other_values(log):
    stop = threading.Event()
    result = run(log, *default_order_fakes(), stop_event=stop, timeout_s=None,
                 on_event=lambda kind, key, _r: stop.set() if (kind, key) == ("start", "soundness") else None)
    assert result.metrics["soundness"].error_kind == "stopped"
    assert [m.value for k, m in result.metrics.items() if k != "soundness"] == [0.5] * 4
    assert result.stopped_by_user and not result.complete


def test_crash_then_next_metric(log):
    result = run(log, fakes.spec("ok", fakes.value_half), fakes.spec("boom", fakes.exit_hard),
                 fakes.spec("next", fakes.value_half))
    boom = result.metrics["boom"]
    assert (boom.status, boom.error_kind) == ("na", "crashed")
    assert boom.error == "proses evaluasi berhenti tak terduga (exit code 3)"
    assert result.metrics["ok"].value == result.metrics["next"].value == 0.5
    assert result.complete


def test_stop_from_outside_keeps_finished_values(log):
    stop = threading.Event()

    def on_event(kind, key, _result):
        if kind == "start" and key == "slow":
            stop.set()

    result = run(log, fakes.spec("done", fakes.value_half), fakes.spec("slow", fakes.sleep_forever),
                 fakes.spec("never", fakes.value_half), stop_event=stop, on_event=on_event, timeout_s=None)
    assert result.metrics["done"].value == 0.5
    for key in ("slow", "never"):
        m = result.metrics[key]
        assert (m.status, m.value, m.error, m.error_kind) == ("na", None, "dihentikan pengguna", "stopped")
    assert result.stopped_by_user and not result.complete


def test_stop_before_start_does_not_spawn(log, monkeypatch):
    monkeypatch.setattr(ev._Run, "one_process", lambda self: pytest.fail("tidak boleh spawn"))
    stop = threading.Event()
    stop.set()
    result = run(log, fakes.spec("a", fakes.value_half), stop_event=stop)
    assert result.stopped_by_user and result.metrics["a"].error_kind == "stopped"


def test_no_limit_does_not_time_out(log):
    result = run(log, fakes.spec("nap", fakes.nap), timeout_s=None)
    assert result.metrics["nap"].value == 0.25
    assert result.metrics["nap"].seconds >= 1.0
    assert result.to_dict()["settings"]["timeout_seconds_per_metric"] is None


@pytest.mark.parametrize("how", ["dies", "too_slow"])
def test_startup_failure_marks_all_without_respawn(log, monkeypatch, how):
    spawned = []
    original = ev._Run.one_process
    monkeypatch.setattr(ev._Run, "one_process", lambda self: (spawned.append(1), original(self)))
    first = fakes.spec("a", fakes.value_half)
    kwargs = {}
    if how == "dies":
        first = ev.MetricSpec("a", "A", "tiruan.a", fakes.value_half, fakes.DiesOnUnpickle(), False)
    else:
        kwargs["startup_timeout_s"] = 0.01
    result = run(log, first, fakes.spec("b", fakes.value_half), **kwargs)
    assert len(spawned) == 1
    for m in result.metrics.values():
        assert (m.status, m.value, m.error, m.error_kind) == ("na", None, ev.MSG_STARTUP, "startup")


def test_parent_error_kills_child(log):
    def on_event(kind, _key, _result):
        raise RuntimeError("induk error")

    with pytest.raises(RuntimeError, match="induk error"):
        run(log, fakes.spec("slow", fakes.sleep_forever), on_event=on_event)


@pytest.mark.skipif(sys.platform != "win32", reason="memakai handle proses Windows")
def test_child_exits_when_parent_is_killed(tmp_path):
    import _winapi

    pid_file = str(tmp_path / "pid")
    script = tmp_path / "parent.py"
    script.write_text(
        "import sys\n"
        f"sys.path.insert(0, {ROOT!r})\n"
        "from analyzer import evaluation as ev\n"
        "from tests import eval_fakes as fakes\n"
        "from tests.discovery_fixtures import log_from_traces\n"
        "if __name__ == '__main__':\n"
        "    ev.run_evaluation(log_from_traces({'1': 'ab'}), sys.argv[1], None, None, timeout_s=None,\n"
        "                      metrics=(fakes.spec('a', fakes.write_pid_and_sleep),))\n", encoding="utf-8")
    parent = subprocess.Popen([sys.executable, str(script), pid_file])
    try:
        waiter = threading.Event()
        for _ in range(600):
            if os.path.exists(pid_file):
                break
            waiter.wait(0.1)
        with open(pid_file) as fh:
            pid = int(fh.read())
        handle = _winapi.OpenProcess(0x00100000, False, pid)   # SYNCHRONIZE
    finally:
        parent.kill()
        parent.wait()
    try:
        assert _winapi.WaitForSingleObject(handle, 30_000) == _winapi.WAIT_OBJECT_0
    finally:
        _winapi.CloseHandle(handle)


# ==================================================================== proses anak
def test_module_does_not_import_pm4py():
    code = ("import sys, analyzer.evaluation\n"
            "bad = {'pm4py', 'PySide6', 'gui'} & {m.split('.')[0] for m in sys.modules}\n"
            "assert not bad, bad\n")
    subprocess.run([sys.executable, "-c", code], cwd=ROOT, check=True)


def test_child_does_not_load_pm4py_by_itself(log):
    m = run(log, fakes.fit_spec("a", fakes.pm4py_not_loaded)).metrics["a"]
    assert m.details == {"log_fitness": 1.0, "gui_not_loaded": 1.0}


def test_child_progress_bar_disabled(log, monkeypatch):
    monkeypatch.setenv(ev.PROGRESS_ENV, "True")
    m = run(log, fakes.fit_spec("a", fakes.progress_bar_state, needs_pm4py=True)).metrics["a"]
    assert m.details == {"log_fitness": 1.0, "env_false": 1.0}
    assert os.environ[ev.PROGRESS_ENV] == "False"      # dipasang permanen di induk


# ==================================================================== ringkasan run JSON
METRIC_FIELDS = {"function", "status", "value", "label", "details", "diagnostics", "warnings", "seconds",
                 "error", "error_kind"}


def test_run_summary_evaluation_roundtrip(log, tmp_path):
    model = discover(log, "alpha")
    result = ev.run_evaluation(log, model.net, model.im, model.fm)
    path = str(tmp_path / "run.json")
    export_model(model, "json", path, evaluation=result)
    d = read_run_summary(path)["evaluation"]
    assert d == result.to_dict()
    assert set(d) == {"started_at", "finished_at", "total_wall_seconds", "settings", "complete",
                      "stopped_by_user", "metrics"}
    assert list(d["metrics"]) == list(ev.DISPLAY_ORDER)
    assert all(set(m) == METRIC_FIELDS and m["status"] in ("ok", "na") for m in d["metrics"].values())
    assert d["complete"] is True and d["total_wall_seconds"] > 0
    assert type(d["metrics"]["soundness"]["value"]) is bool
    export_model(model, "json", path)
    assert read_run_summary(path)["evaluation"] is None


def test_run_summary_partial_evaluation(log, tmp_path):
    stop = threading.Event()
    specs = [fakes.spec(k, fakes.sleep_forever if k == "precision" else fakes.value_half) for k in ev.DISPLAY_ORDER]
    result = run(log, *specs, stop_event=stop,
                 on_event=lambda kind, key, _r: stop.set() if (kind, key) == ("done", "fitness") else None)
    path = str(tmp_path / "run.json")
    export_model(discover(log, "alpha"), "json", path, evaluation=result)
    d = read_run_summary(path)["evaluation"]
    assert d["complete"] is False and d["stopped_by_user"] is True
    na = [m for m in d["metrics"].values() if m["status"] == "na"]
    assert len(na) == 3 and all(m["value"] is None and m["error_kind"] == "stopped" for m in na)


def test_read_run_summary_rejects_incomplete_evaluation(tmp_path):
    p = tmp_path / "bad.json"
    p.write_text(json.dumps({"schema": "ProcessMiningAnalyzer.run_summary", "version": 1,
                             "evaluation": {"metrics": {"fitness": {}}}}), encoding="utf-8")
    with pytest.raises(ValueError, match="evaluation"):
        read_run_summary(str(p))


# ==================================================================== inspect_log
def test_inspect_log_evaluate(tmp_path):
    xes = os.path.join(ROOT, "data", "synthetic_edge_cases.xes")
    cmd = [sys.executable, os.path.join(ROOT, "scripts", "inspect_log.py"), xes, "--discover", "alpha",
           "--evaluate", "--timeout", "none", "--render", str(tmp_path)]
    out = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, check=True, encoding="utf-8",
                         env={**os.environ, "PYTHONIOENCODING": "utf-8"}).stdout
    block = out[out.index("Evaluasi      :"):].splitlines()
    assert block[0].endswith("tanpa batas")
    assert [line.split(":")[0].strip() for line in block[1:7]] == list(ev.DISPLAY_ORDER) + ["total"]
    assert "5 berhasil, 0 N/A" in block[6]
    d = read_run_summary(str(tmp_path / "synthetic_edge_cases_alpha_run.json"))
    assert d["evaluation"]["settings"]["timeout_seconds_per_metric"] is None

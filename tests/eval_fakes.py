"""Fungsi metrik tiruan untuk test runner evaluasi (top-level agar bisa di-pickle untuk spawn).

Modul ini sengaja tidak meng-import pm4py maupun modul yang meng-import pm4py.
"""

from __future__ import annotations

import os
import sys
import time
import warnings

from analyzer.evaluation import PROGRESS_ENV, MetricSpec, read_float, read_fitness


def value_half(log, net, im, fm):
    return 0.5


def nap(log, net, im, fm):
    time.sleep(1.5)
    return 0.25


def sleep_forever(log, net, im, fm):
    time.sleep(600)


def exit_hard(log, net, im, fm):
    os._exit(3)


def return_nan(log, net, im, fm):
    return float("nan")


def raise_long(log, net, im, fm):
    raise ValueError("x" * 1000)


def warn_twice(log, net, im, fm):
    for _ in range(2):
        warnings.warn("lama", DeprecationWarning)
    return 1.0


def rows_and_columns(log, net, im, fm):
    return {"log_fitness": len(log), "columns": len(log.columns)}


def pm4py_not_loaded(log, net, im, fm):
    return {"log_fitness": float("pm4py" not in sys.modules),
            "gui_not_loaded": float(not {"PySide6", "gui"} & set(sys.modules))}


def progress_bar_state(log, net, im, fm):
    from pm4py.util import constants
    return {"log_fitness": float(constants.SHOW_PROGRESS_BAR is False),
            "env_false": float(os.environ.get(PROGRESS_ENV) == "False")}


def write_pid_and_sleep(log, net, im, fm):
    """`net` = path file: tulis PID anak, lalu tidur lama."""
    with open(net + ".tmp", "w") as fh:
        fh.write(str(os.getpid()))
    os.replace(net + ".tmp", net)
    time.sleep(600)


class DiesOnUnpickle:
    """Anak keluar saat meng-unpickle daftar metrik: mati sebelum "ready"."""

    def __reduce__(self):
        return (os._exit, (5,))


def spec(key, call, reader=read_float, needs_pm4py=False):
    return MetricSpec(key, key.title(), f"tiruan.{key}", call, reader, needs_pm4py)


def fit_spec(key, call, needs_pm4py=False):
    return spec(key, call, read_fitness, needs_pm4py)

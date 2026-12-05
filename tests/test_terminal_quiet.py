"""Kosmetik terminal (sesi E-1): peringatan hash networkx dan progress bar tqdm PM4Py tidak muncul.

Hanya tampilan; nilai tanda tangan dan hasil parse tidak berubah (dijaga test lain).
"""
from __future__ import annotations

import os
import subprocess
import sys
import warnings

import networkx as nx

from analyzer.discovery import WL_ITERATIONS, discover, net_graph, structure_signature, wl_graph_hash
from tests.discovery_fixtures import log_from_traces

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_discovery_does_not_emit_networkx_hash_warning():
    log = log_from_traces({"c1": "abc", "c2": "acb"})
    for algorithm in ("alpha", "inductive"):
        with warnings.catch_warnings(record=True) as seen:
            warnings.simplefilter("always")
            r = discover(log, algorithm)
            structure_signature(r.net, r.im, r.fm)
        hash_warnings = [w for w in seen if "hashes produced for directed graphs" in str(w.message)]
        assert hash_warnings == [], algorithm


def test_wl_graph_hash_value_unchanged_and_other_warnings_not_swallowed():
    r = discover(log_from_traces({"c1": "abc", "c2": "acb"}), "inductive")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        direct = nx.weisfeiler_lehman_graph_hash(net_graph(r.net, r.im, r.fm), node_attr="wl",
                                                 edge_attr="w", iterations=WL_ITERATIONS)
    assert wl_graph_hash(r.net, r.im, r.fm) == direct
    # filter hanya berlaku di dalam panggilan hash, tidak bocor ke luar
    with warnings.catch_warnings(record=True) as seen:
        warnings.simplefilter("always")
        wl_graph_hash(r.net, r.im, r.fm)
        warnings.warn("The hashes produced for directed graphs changed (uji)", UserWarning)
    assert len(seen) == 1


def test_main_sets_progress_bar_env_before_pm4py_import():
    code = ("import os, sys; os.environ.pop('PM4PY_SHOW_PROGRESS_BAR', None); import main; "
            "assert 'pm4py' not in sys.modules; "
            "print(os.environ['PM4PY_SHOW_PROGRESS_BAR']); "
            "import pm4py.util.constants as c; print(c.SHOW_PROGRESS_BAR)")
    env = {k: v for k, v in os.environ.items() if k != "PM4PY_SHOW_PROGRESS_BAR"}
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True,
                         text=True, timeout=120)
    assert out.returncode == 0, out.stderr[-2000:]
    assert out.stdout.split() == ["False", "False"]

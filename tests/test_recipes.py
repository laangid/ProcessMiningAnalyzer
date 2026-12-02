"""Regression resep Tahap 1 lewat filter generik (pengganti test_exercises.py).

Memuat docs/resep/*.json dan menerapkannya ke data/synthetic_edge_cases.xes lewat jalur yang
sama dengan GUI (read_xes_raw -> auto_mapping -> LogSession.set_filters). Himpunan case ID,
jumlah event, dan mean durasi DIKUNCI; angka ini sudah terbukti sama dengan exercises.py
Tahap 1 (test silang Sesi A2a langkah 5, lihat docs/progress.md; kode lama ada di tag
tahap1-final).
"""

import json
import os
import sys
import warnings

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import synthetic_log as syn  # noqa: E402
from analyzer import core  # noqa: E402
from analyzer.filters import SCHEMA, load_stack  # noqa: E402
from analyzer.loader import read_xes_raw  # noqa: E402
from analyzer.mapping import auto_mapping  # noqa: E402
from analyzer.session import LogSession  # noqa: E402

warnings.filterwarnings("ignore")
CASE = "case:concept:name"
RESEP = os.path.join(ROOT, "docs", "resep")
SYNTHETIC = os.path.join(ROOT, "data", "synthetic_edge_cases.xes")
ALL = set(syn.CASES)

# resep -> (himpunan case ID, jumlah event log aktif, mean durasi hari atau None)
LOCKED = {
    "11_7_AB": (ALL, 44, 62 / 11),
    "11_7_C": ({"S01_accepted_twice", "S03_refused_and_accepted", "S07_cancel_then_accept",
                "S08_accept_then_cancel_end", "S11_same_timestamp_tie"}, 17, 7.6),
    "11_7_D": ({"S03_refused_and_accepted", "S10_refused_then_cancel_end"}, 6, 5.5),
    "11_7_E": ({"S08_accept_then_cancel_end", "S10_refused_then_cancel_end", "S11_same_timestamp_tie"}, 9, 16 / 3),
    "11_15": ({"S05_fraud_two_complete_diff_resource", "S06_fraud_two_complete_same_resource",
               "S09_fraud_two_complete_empty_resource"}, 9, None),
    "11_18": ({"S06_fraud_two_complete_same_resource"}, 3, None),
    "11_22": ({"S07_cancel_then_accept"}, 4, 7.0),
}


@pytest.fixture(scope="module")
def session():
    raw = read_xes_raw(SYNTHETIC)
    s = LogSession()
    s.load(raw, auto_mapping(raw.df.columns))
    return s


def test_all_recipe_files_locked():
    files = sorted(f[:-5] for f in os.listdir(RESEP) if f.endswith(".json"))
    assert files == sorted(LOCKED)
    for name in files:
        with open(os.path.join(RESEP, f"{name}.json"), encoding="utf-8") as fh:
            d = json.load(fh)
        assert d["schema"] == SCHEMA
        assert "11" not in json.dumps(d["filters"])   # tidak ada nomor soal di dalam struktur


@pytest.mark.parametrize("name", sorted(LOCKED))
def test_recipe_locked_numbers(session, name):
    ids, n_events, mean_days = LOCKED[name]
    session.set_filters(load_stack(os.path.join(RESEP, f"{name}.json")))
    act = session.active
    assert set(act[CASE].unique()) == ids
    assert len(act) == n_events
    if mean_days is not None:
        assert core.case_durations(act)["duration_days"].mean() == pytest.approx(mean_days)


def test_recipes_agree_with_synthetic_answer_key(session):
    """Kunci jawaban log sintetis (tests/synthetic_log.py) = himpunan terkunci di atas."""
    key = {"11_7_C": "117C", "11_7_D": "117D", "11_7_E": "117E", "11_15": "1115", "11_18": "1118", "11_22": "1122"}
    for name, k in key.items():
        assert LOCKED[name][0] == syn.EXPECTED[k]


def test_11_7_durations_are_full_trace(session):
    """Filter level case: durasi = trace utuh (definisi Tahap 1)."""
    full = syn.expected_durations()
    for name in ("11_7_C", "11_7_D", "11_7_E", "11_22"):
        ids = LOCKED[name][0]
        assert LOCKED[name][2] == pytest.approx(sum(full[c] for c in ids) / len(ids))


def test_11_22_percentage(session):
    session.set_filters(load_stack(os.path.join(RESEP, "11_22.json")))
    assert session.filter_status().case_pct == pytest.approx(100 / 11)

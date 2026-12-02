"""Test silang SEMENTARA (Sesi A2a langkah 5): resep filter docs/resep/*.json == exercises.py Tahap 1.

Dibandingkan himpunan case ID dan mean durasi pada:
1. data/synthetic_edge_cases.xes (log sintetis yang di-commit; exercises lewat load_xes lama,
   filter lewat read_xes_raw + mapping + LogSession seperti GUI);
2. log acak bernama aktivitas BPIC17 (lifecycle campur, resource kosong, timestamp kembar).
File ini dihapus di langkah 6 bersama exercises.py, diganti tests/test_recipes.py (angka terkunci).
"""

import os
import random
import sys
import warnings
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from analyzer import core, exercises  # noqa: E402
from analyzer.filters import load_stack  # noqa: E402
from analyzer.loader import RawLog, load_xes, prepare_dataframe, read_xes_raw  # noqa: E402
from analyzer.mapping import auto_mapping  # noqa: E402
from analyzer.session import LogSession  # noqa: E402

warnings.filterwarnings("ignore")
CASE = "case:concept:name"
RESEP = os.path.join(ROOT, "docs", "resep")
SYNTHETIC = os.path.join(ROOT, "data", "synthetic_edge_cases.xes")
FRAUD = "W_Assess potential fraud"


def recipe_cases(session, name):
    session.set_filters(load_stack(os.path.join(RESEP, f"{name}.json")))
    return set(session.active[CASE].unique().tolist())


def exercise_results(data):
    dur = core.case_durations(data.df)
    r = {x.code: x for x in exercises.analyze_117(data, dur)}
    r["11.15"] = exercises.analyze_1115(data, durations=dur)
    r["11.18"] = exercises.analyze_1118(data, durations=dur)
    r["11.22"] = exercises.analyze_1122(data, durations=dur)
    return r, dur


PAIRS = [("11_7_AB", "11.7 A"), ("11_7_C", "11.7 C"), ("11_7_D", "11.7 D"), ("11_7_E", "11.7 E"),
         ("11_15", "11.15"), ("11_18", "11.18"), ("11_22", "11.22")]


def check_all(session, data):
    res, dur = exercise_results(data)
    total = len(dur)
    summary = {}
    for name, code in PAIRS:
        got = recipe_cases(session, name)
        expect = set(res[code].case_ids)
        assert got == expect, (name, sorted(got ^ expect))
        if code.startswith("11.7"):
            # filter level case -> durasi = durasi trace utuh, sama dengan Tahap 1
            m_new = core.case_durations(session.active)["duration_days"].mean() if got else float("nan")
            m_old = core.mean_duration_days(dur, expect) if expect else float("nan")
            assert (pd.isna(m_new) and pd.isna(m_old)) or abs(m_new - m_old) < 1e-9, name
        if code == "11.22":
            pct = session.filter_status().case_pct
            assert abs(pct - res[code].percentage) < 1e-9
        summary[name] = len(got)
    assert summary["11_7_AB"] == total
    return summary


def test_crosscheck_on_synthetic_log():
    raw = read_xes_raw(SYNTHETIC)
    s = LogSession()
    s.load(raw, auto_mapping(raw.df.columns))
    summary = check_all(s, load_xes(SYNTHETIC))
    # setiap resep punya kasus positif dan negatif di log sintetis
    for name, n in summary.items():
        if name != "11_7_AB":
            assert 0 < n < 11, name


ACTS = ["A_Create Application", "O_Created", "O_Accepted", "O_Refused", "O_Cancelled", FRAUD, "W_Other"]
LIFES = ["complete", "complete", "complete", "schedule", "start", "ate_abort"]
RESOURCES = ["User_1", "User_2", "User_3", "", None]


def random_bpic_like(seed, n_cases=200):
    rnd = random.Random(seed)
    base = datetime(2016, 1, 1, tzinfo=timezone.utc)
    rows = []
    for k in range(n_cases):
        for _ in range(rnd.randint(1, 10)):
            res = rnd.choice(RESOURCES)
            row = {CASE: f"Application_{k:04d}", "concept:name": rnd.choice(ACTS),
                   "lifecycle:transition": rnd.choice(LIFES),
                   "time:timestamp": base + timedelta(hours=rnd.randint(0, 30))}
            if res is not None:
                row["org:resource"] = res
            rows.append(row)
    return pd.DataFrame(rows)


@pytest.mark.parametrize("seed", range(12))
def test_crosscheck_on_random_logs(seed):
    raw_df = random_bpic_like(seed)
    s = LogSession()
    s.load(RawLog(df=raw_df, path="acak.xes"), auto_mapping(raw_df.columns))
    check_all(s, prepare_dataframe(raw_df))

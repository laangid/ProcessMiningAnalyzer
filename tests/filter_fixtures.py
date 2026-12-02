"""Fixture in-memory untuk test filter (TIDAK mengubah data/synthetic_edge_cases.xes).

Log kecil yang melewati normalize() seperti log hasil impor, berisi kasus yang tidak
ada di log sintetis: syarat atribut "beda" bercampur nilai kosong, A=B yang muncul
sekali, directly vs eventually, directly setelah keep selected, atribut numerik
(Age), datetime, case:*, dan nilai kosong pada kolom selain resource.

Plus generator log acak + oracle brute-force (loop Python, HANYA untuk test) untuk
membandingkan Follower tervektorisasi.
"""

from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

from analyzer.mapping import auto_mapping, empty_mask, normalize

CASE, ACT, TIME, RES, LIFE = "case:concept:name", "concept:name", "time:timestamp", "org:resource", "lifecycle:transition"
T0 = datetime(2020, 1, 1, tzinfo=timezone.utc)

# Setiap case: list (aktivitas, resource, lifecycle). Resource None = kosong. Timestamp = posisi (jam).
CASES = {
    "F01": [("A", "r1", "complete"), ("B", "r2", "complete"), ("C", "r1", "complete")],
    "F02": [("A", "r1", "complete"), ("C", "r1", "complete"), ("B", "r1", "complete")],
    "F03": [("A", "r1", "complete"), ("A", "r2", "complete"), ("B", "r1", "complete")],
    "F04": [("A", None, "complete"), ("B", "r1", "complete")],
    "F05": [("A", "r1", "complete"), ("B", None, "complete"), ("B", "r1", "complete")],
    "F06": [("B", "r1", "complete"), ("A", "r2", "complete")],
    "F07": [("A", "r1", "complete"), ("C", "r1", "complete")],
    "F08": [("A", "r1", "complete"), ("X", "r9", "start"), ("A", "r1", "complete")],
    "F09": [("C", "r3", "complete")],
    "F10": [("B", "r2", "complete"), ("A", "r1", "complete"), ("B", "r1", "complete")],
}

# Atribut tambahan per case (di event pertama saja, seperti Sepsis): Age numerik (float, ada NaN),
# lab (teks, ada kosong/spasi), case:region (atribut case), when (datetime).
AGE = {"F01": 20.0, "F02": 25.0, "F03": 20.0, "F04": np.nan, "F05": 30.0, "F06": 85.0, "F07": 20.0,
       "F08": 25.0, "F09": np.nan, "F10": 30.0}
REGION = {c: ("Utara" if i % 2 == 0 else "Selatan") for i, c in enumerate(CASES)}
# lab per event: event terakhir F01 kosong, F02 spasi, lainnya "L<posisi>"
LAB_EMPTY = {("F01", 2): None, ("F02", 2): "  "}


def fixture_raw() -> pd.DataFrame:
    rows = []
    for c, events in CASES.items():
        for i, (act, res, life) in enumerate(events):
            rows.append({
                CASE: c, ACT: act, TIME: T0 + timedelta(hours=i), LIFE: life,
                RES: "" if res is None else res,
                "Age": AGE[c] if i == 0 else np.nan,
                "lab": LAB_EMPTY.get((c, i), f"L{i}"),
                "case:region": REGION[c],
                "when": (pd.Timestamp("2021-06-01", tz="UTC") + pd.Timedelta(days=i)) if i == 0 else pd.NaT,
            })
    return pd.DataFrame(rows)


def fixture_log() -> pd.DataFrame:
    raw = fixture_raw()
    return normalize(raw, auto_mapping(raw.columns)).df


def cases_of(df: pd.DataFrame) -> set:
    return set(df[CASE].unique().tolist())


# ================================================================ log acak + oracle
def random_log(seed: int, n_cases: int = 30, acts="ABCD", resources=("r1", "r2", "r3", None)) -> pd.DataFrame:
    """Log acak kecil (sudah dinormalisasi). Timestamp sengaja sering kembar."""
    rnd = random.Random(seed)
    rows = []
    for k in range(n_cases):
        for i in range(rnd.randint(1, 8)):
            res = rnd.choice(resources)
            rows.append({CASE: f"c{k:03d}", ACT: rnd.choice(acts), TIME: T0 + timedelta(hours=rnd.randint(0, 3)),
                         RES: "" if res is None else res, LIFE: "complete"})
    raw = pd.DataFrame(rows)
    return normalize(raw, auto_mapping(raw.columns)).df


def oracle_follower(df: pd.DataFrame, mode: str, ref, fol, column=None, relation=None) -> set:
    """Referensi brute-force: enumerasi pasangan (i, j) per case. HANYA untuk test."""
    ref, fol = set(ref), set(fol)
    never = mode.startswith("never_")
    base = mode[len("never_"):] if never else mode
    out = set()
    for case, g in df.groupby(CASE, sort=False):
        acts = g[ACT].tolist()
        vals = g[column].tolist() if column else None
        emp = empty_mask(g[column]).tolist() if column else None
        hit = False
        for i in range(len(acts)):
            if acts[i] not in ref:
                continue
            js = [i + 1] if base == "directly" else range(i + 1, len(acts))
            for j in js:
                if j >= len(acts) or acts[j] not in fol:
                    continue
                if column:
                    if emp[i] or emp[j]:
                        continue
                    if relation == "same" and vals[i] != vals[j]:
                        continue
                    if relation == "different" and vals[i] == vals[j]:
                        continue
                hit = True
                break
            if hit:
                break
        if hit != never:
            out.add(case)
    return out

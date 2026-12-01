"""Alat pengembang: verifikasi headless impor + mapping pada log asli.

BUKAN fitur aplikasi dan tidak terhubung ke entry point app. Memakai fungsi yang
SAMA dengan GUI (read_xes_raw, auto_mapping, LogSession, core.case_durations);
tidak ada logika sendiri.

Pemakaian:
    python scripts/inspect_log.py <path.xes[.gz]> [--case KOL] [--activity KOL]
                                  [--timestamp KOL] [--resource KOL]
Opsi yang tidak diberikan memakai mapping otomatis (seperti panel Import).
"--resource none" memaksa resource tidak dipetakan.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
import warnings
from dataclasses import replace

warnings.filterwarnings("ignore")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from analyzer import core  # noqa: E402
from analyzer.formatting import fmt_days, fmt_seconds  # noqa: E402
from analyzer.loader import LogValidationError, read_xes_raw  # noqa: E402
from analyzer.mapping import MappingError, auto_mapping  # noqa: E402
from analyzer.session import LogSession  # noqa: E402


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Ringkasan impor + mapping event log (alat dev).")
    p.add_argument("path")
    for role in ("case", "activity", "timestamp", "resource"):
        p.add_argument(f"--{role}", metavar="KOL")
    args = p.parse_args(argv)

    try:
        raw = read_xes_raw(args.path, progress=lambda m: print("..", m))
    except LogValidationError as exc:
        print("IMPOR GAGAL:", exc)
        return 1

    mapping = auto_mapping(raw.df.columns)
    overrides = {r: getattr(args, r) for r in ("case", "activity", "timestamp", "resource") if getattr(args, r)}
    if overrides.get("resource", "").lower() == "none":
        overrides["resource"] = None
    mapping = replace(mapping, **overrides)
    print("Mapping       :", mapping.describe())

    session = LogSession()
    t0 = time.perf_counter()
    try:
        session.load(raw, mapping)
    except MappingError as exc:
        print("MAPPING DITOLAK:", exc)
        return 1
    t_norm = time.perf_counter() - t0

    print()
    for line in session.summary().lines():
        print(line)
    dur = core.case_durations(session.active)["duration_days"]
    print(f"Durasi case   : mean {fmt_days(dur.mean())}, median {fmt_days(dur.median())} "
          "(event terakhir - pertama, trace utuh)")
    print(f"Filter        : {session.filter_status().text()}")
    print(f"Waktu         : parse {fmt_seconds(raw.parse_seconds)}, normalisasi {fmt_seconds(t_norm)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

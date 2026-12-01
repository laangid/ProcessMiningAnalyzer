"""Alat pengembang: verifikasi headless impor + mapping pada log asli.

BUKAN fitur aplikasi dan tidak terhubung ke entry point app. Memakai fungsi yang
SAMA dengan GUI (read_xes_raw, auto_mapping, LogSession, core.case_durations,
analyzer.stats, analyzer.export); tidak ada logika sendiri.

Pemakaian:
    python scripts/inspect_log.py <path.xes[.gz]> [--case KOL] [--activity KOL]
                                  [--timestamp KOL] [--resource KOL]
                                  [--stats] [--export DIR]
Opsi yang tidak diberikan memakai mapping otomatis (seperti panel Import).
"--resource none" memaksa resource tidak dipetakan.
--stats       : Global lengkap, 10 aktivitas teratas, jumlah varian + 5 varian teratas,
                10 resource teratas (atau status "tidak tersedia").
--export DIR  : tulis CSV daftar case, daftar varian, dan log aktif ke DIR
                (fungsi ekspor yang sama dengan GUI).
"""

from __future__ import annotations

import argparse
import os
import sys
import time
import warnings
from dataclasses import replace

warnings.filterwarnings("ignore")
if hasattr(sys.stdout, "reconfigure"):   # karakter seperti "→" tidak membuat crash di Command Prompt
    sys.stdout.reconfigure(errors="replace")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from analyzer import core  # noqa: E402
from analyzer.export import EXPORT_KINDS, default_filename, export_kind  # noqa: E402
from analyzer.formatting import fmt_days, fmt_int, fmt_pct, fmt_seconds  # noqa: E402
from analyzer.loader import LogValidationError, read_xes_raw  # noqa: E402
from analyzer.mapping import MappingError, auto_mapping  # noqa: E402
from analyzer.session import LogSession  # noqa: E402
from analyzer.stats import Unavailable, ValueStats, compute_log_stats, global_rows, variant_text  # noqa: E402


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Ringkasan impor + mapping event log (alat dev).")
    p.add_argument("path")
    for role in ("case", "activity", "timestamp", "resource"):
        p.add_argument(f"--{role}", metavar="KOL")
    p.add_argument("--stats", action="store_true", help="cetak statistik log aktif")
    p.add_argument("--export", metavar="DIR", help="tulis ketiga CSV ke folder DIR")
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
          "(event terakhir - pertama, log aktif)")
    print(f"Filter        : {session.filter_status().text()}")
    print(f"Waktu         : parse {fmt_seconds(raw.parse_seconds)}, normalisasi {fmt_seconds(t_norm)}")

    if not (args.stats or args.export):
        return 0
    stats = compute_log_stats(session.active, resource_mapped=session.mapping.resource is not None,
                              revision=session.revision)
    if args.stats:
        print_stats(stats)
    if args.export:
        os.makedirs(args.export, exist_ok=True)
        print()
        print("== Ekspor CSV ==")
        for kind in EXPORT_KINDS:
            path = os.path.join(args.export, default_filename(raw.filename, kind))
            res = export_kind(kind, path, session.active, stats)
            print(f"{EXPORT_KINDS[kind][1]:<14}: {fmt_int(res.n_rows)} baris, {fmt_seconds(res.seconds)} -> {path}")
            for w in res.warnings:
                print("  PERINGATAN:", w)
    return 0


def _print_values(vs: ValueStats, top: int, label: str) -> None:
    t = vs.table.head(top)
    width = max([len(label)] + [len("(kosong)" if e else str(v)) for v, e in zip(t["value"], t["is_empty"])])
    width = min(width, 45)
    print(f"  {label:<{width}}  {'event':>11} {'% event':>9} {'case':>8} {'% case':>9}")
    for v, e, ne, pe, nc, pc in zip(t["value"], t["is_empty"], t["n_events"], t["pct_events"], t["n_cases"],
                                    t["pct_cases"]):
        name = "(kosong)" if e else str(v)
        print(f"  {name[:width]:<{width}}  {fmt_int(ne):>11} {fmt_pct(pe):>9} {fmt_int(nc):>8} {fmt_pct(pc):>9}")


def print_stats(stats) -> None:
    print()
    print(f"== Statistik log aktif (dihitung dalam {fmt_seconds(stats.seconds, 2)}) ==")
    print("Global")
    for label, value in global_rows(stats.glob):
        print(f"  {label:<26}: {value}")
    print()
    print(f"10 aktivitas teratas (dari {fmt_int(len(stats.activities.table))})")
    _print_values(stats.activities, 10, "Aktivitas")
    print()
    v = stats.variants
    print(f"Varian: {fmt_int(len(v))}. 5 varian teratas:")
    for row in v.head(5).itertuples():
        print(f"  #{row.variant}: {fmt_int(row.n_cases)} case ({fmt_pct(row.pct_cases)}), {row.n_events} event: "
              f"{variant_text(row.activities)}")
    print()
    if isinstance(stats.resources, Unavailable):
        print("Resource: tidak tersedia. " + stats.resources.reason)
    else:
        print(f"10 resource teratas (dari {fmt_int(stats.resources.n_unique)})")
        _print_values(stats.resources, 10, "Resource")


if __name__ == "__main__":
    sys.exit(main())

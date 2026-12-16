"""Alat pengembang: verifikasi headless impor + mapping pada log asli.

BUKAN fitur aplikasi dan tidak terhubung ke entry point app. Memakai fungsi yang
SAMA dengan GUI (read_xes_raw, auto_mapping, LogSession, analyzer.filters,
core.case_durations, analyzer.stats, analyzer.export); tidak ada logika sendiri.

Pemakaian:
    python scripts/inspect_log.py <path.xes[.gz]> [--case KOL] [--activity KOL]
                                  [--timestamp KOL] [--resource KOL]
                                  [--filters FILE] [--stats] [--export DIR]
                                  [--export-xes FILE]
                                  [--discover {alpha,heuristics,inductive} ...] [--render DIR]
                                  [--evaluate [--timeout S]]
                                  [--map [--map-metric M] [--map-activities P]
                                   [--map-paths P] [--render DIR]]
Opsi yang tidak diberikan memakai mapping otomatis (seperti panel Import).
"--resource none" memaksa resource tidak dipetakan.
--filters FILE: terapkan filter stack dari file JSON (format analyzer.filters, mis.
                docs/resep/*.json) dengan LogSession.set_filters, kode yang sama dengan GUI.
                --stats dan --export lalu bekerja atas log aktif hasil filter.
--stats       : Global lengkap, 10 aktivitas teratas, jumlah varian + 5 varian teratas,
                10 resource teratas (atau status "tidak tersedia").
--export DIR  : tulis CSV daftar case, daftar varian, dan log aktif ke DIR
                (fungsi ekspor yang sama dengan GUI).
--export-xes FILE: tulis log aktif (setelah --filters bila ada) ke FILE .xes / .xes.gz
                (analyzer.xes_export, fungsi yang sama dengan GUI); cetak waktu dan ukuran.
--discover ALG: jalankan discovery (analyzer.discovery, fungsi yang sama dengan GUI) atas log
                aktif; boleh diulang (--discover alpha --discover inductive) agar log cukup
                di-parse sekali. Cetak catatan run + tanda tangan struktur.
--render DIR  : (dengan --discover) render DOT -> SVG dan tulis SVG, PNG 150 dpi, PNML, dan
                ringkasan run JSON ke DIR; cetak waktu dan ukuran.
--evaluate    : (dengan --discover) soundness + 4 metrik (analyzer.evaluation, proses anak) atas
                log aktif; cetak 5 baris + total. Bila ada --render, JSON memuat `evaluation`.
--timeout S   : (dengan --evaluate) batas waktu per fungsi dalam detik, atau "none" (tanpa
                batas); default 120.
--map         : Process Map log aktif (analyzer.process_map): ringkasan aktivitas, edge, path,
                5 edge teratas, start/end, waktu. --map-metric frequency (default) / case /
                mean / median / total / min / max; --map-activities / --map-paths = posisi
                slider dalam persen 0-100 (default 100). Dengan --render DIR: tulis SVG + DOT.
Jumlah atribut level log dicetak; atribut pma:* (dari ekspor XES aplikasi ini) dicetak isinya.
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

from analyzer import core, process_map  # noqa: E402
from analyzer.discovery import ALGORITHMS, EmptyLogError, discover  # noqa: E402
from analyzer.evaluation import DEFAULT_TIMEOUT_S, run_evaluation  # noqa: E402
from analyzer.model_export import MODEL_FORMATS, default_model_filename, export_model  # noqa: E402
from analyzer.model_export import ModelExportError, environment_info  # noqa: E402
from analyzer.petri_render import RenderError, render_dot, render_model  # noqa: E402
from analyzer.filters import FilterError, load_stack  # noqa: E402
from analyzer.export import EMPTY_LOG_MESSAGE, EXPORT_KINDS, default_filename, export_kind  # noqa: E402
from analyzer.formatting import fmt_dec, fmt_days, fmt_duration_auto, fmt_int, fmt_pct, fmt_seconds  # noqa: E402
from analyzer.loader import LogValidationError, read_xes_raw  # noqa: E402
from analyzer.mapping import MappingError, auto_mapping  # noqa: E402
from analyzer.session import LogSession  # noqa: E402
from analyzer.stats import Unavailable, ValueStats, compute_log_stats, global_rows, variant_text  # noqa: E402
from analyzer.xes_export import export_xes  # noqa: E402


def _timeout(text: str) -> float | None:
    if text.lower() == "none":
        return None
    try:
        value = float(text)
    except ValueError:
        value = 0.0
    if not 0 < value < float("inf"):
        raise argparse.ArgumentTypeError(f"harus detik > 0 atau none, bukan {text!r}")
    return value


def _percent(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        value = -1.0
    if not 0 <= value <= 100:
        raise argparse.ArgumentTypeError(f"harus persen 0-100, bukan {text!r}")
    return value


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Ringkasan impor + mapping event log (alat dev).")
    p.add_argument("path")
    for role in ("case", "activity", "timestamp", "resource"):
        p.add_argument(f"--{role}", metavar="KOL")
    p.add_argument("--filters", metavar="FILE", help="terapkan filter stack dari file JSON")
    p.add_argument("--stats", action="store_true", help="cetak statistik log aktif")
    p.add_argument("--export", metavar="DIR", help="tulis ketiga CSV ke folder DIR")
    p.add_argument("--export-xes", metavar="FILE", help="tulis log aktif ke FILE .xes / .xes.gz")
    p.add_argument("--discover", action="append", choices=list(ALGORITHMS), metavar="ALG",
                   help="jalankan discovery atas log aktif (alpha / heuristics / inductive; boleh diulang)")
    p.add_argument("--render", metavar="DIR", help="dengan --discover: tulis SVG, PNG, PNML, JSON; dengan --map: SVG + DOT")
    p.add_argument("--map", action="store_true", help="Process Map log aktif")
    p.add_argument("--map-metric", choices=list(process_map.METRICS), default=argparse.SUPPRESS)
    p.add_argument("--map-activities", type=_percent, default=argparse.SUPPRESS, metavar="P",
                   help="slider Aktivitas dalam persen (default 100)")
    p.add_argument("--map-paths", type=_percent, default=argparse.SUPPRESS, metavar="P",
                   help="slider Path dalam persen (default 100)")
    p.add_argument("--evaluate", action="store_true", help="dengan --discover: soundness + 4 metrik")
    p.add_argument("--timeout", type=_timeout, default=argparse.SUPPRESS, metavar="S",
                   help="batas waktu per fungsi evaluasi (detik atau none; default 120)")
    args = p.parse_args(argv)
    if args.render and not (args.discover or args.map):
        p.error("--render membutuhkan --discover atau --map")
    if not args.map and any(hasattr(args, n) for n in ("map_metric", "map_activities", "map_paths")):
        p.error("--map-metric / --map-activities / --map-paths membutuhkan --map")
    if args.evaluate and not args.discover:
        p.error("--evaluate membutuhkan --discover")
    if hasattr(args, "timeout") and not args.evaluate:
        p.error("--timeout membutuhkan --evaluate")

    stack = None
    if args.filters:
        try:
            stack = load_stack(args.filters)
        except (OSError, FilterError) as exc:
            print("FILE FILTER TIDAK VALID:", exc)
            return 1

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
    if raw.log_attr_warning:
        print("PERINGATAN    :", raw.log_attr_warning)
    print(f"Atribut log   : {fmt_int(len(raw.log_attributes))} atribut level log "
          f"(dibaca dalam {fmt_seconds(raw.log_attr_seconds, 3)})")
    for key, value in raw.log_attributes.items():
        if key.startswith("pma:"):
            text = str(value)
            print(f"  {key} = {text if len(text) <= 300 else text[:300] + '...'}")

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
    if stack is not None:
        print()
        print(f"== Filter stack: {args.filters} ({fmt_int(len(stack))} filter) ==")
        try:
            result = session.set_filters(stack)
        except FilterError as exc:
            print("FILTER TIDAK BISA DITERAPKAN:")
            for line in str(exc).splitlines():
                print("  -", line)
            return 1
        if not result.steps:
            print("  (stack kosong: log aktif = log ternormalisasi)")
        for st in result.steps:
            print(f"  {st.index}. {st.label}")
            print(f"     -> {fmt_int(st.n_cases)} case, {fmt_int(st.n_events)} event, {fmt_seconds(st.seconds, 2)}")
            for note in st.notes:
                print("     CATATAN:", note)
        print(f"  Total waktu terapkan: {fmt_seconds(result.seconds, 2)}")
        print()
    dur = core.case_durations(session.active)["duration_days"]
    if stack is not None and not len(session.active):
        print("Durasi case   : tidak ada (0 case lolos filter)")
    else:
        print(f"Durasi case   : mean {fmt_days(dur.mean())}, median {fmt_days(dur.median())} "
              "(event terakhir - pertama, log aktif)")
    print(f"Filter        : {session.filter_status().text()}")
    print(f"Waktu         : parse {fmt_seconds(raw.parse_seconds)}, normalisasi {fmt_seconds(t_norm)}")

    if args.export_xes:
        print()
        print("== Ekspor XES ==")
        if not len(session.active):
            print(EMPTY_LOG_MESSAGE)
        else:
            res = export_xes(session.active, args.export_xes, filters=session.filters, source=raw.filename)
            print(f"Log aktif     : {fmt_int(res.n_cases)} case, {fmt_int(res.n_events)} event, "
                  f"{fmt_seconds(res.seconds)}, {fmt_int(res.size_bytes)} byte -> {res.path}")
            for w in res.warnings:
                print("  PERINGATAN:", w)

    for algorithm in args.discover or ():
        if run_discovery(session, raw.filename, algorithm, args.render, evaluate=args.evaluate,
                         timeout_s=getattr(args, "timeout", DEFAULT_TIMEOUT_S)) != 0:
            return 1

    if args.map:
        run_map(session, raw.filename, getattr(args, "map_metric", "frequency"),
                getattr(args, "map_activities", 100.0) / 100, getattr(args, "map_paths", 100.0) / 100,
                args.render)

    if not (args.stats or args.export):
        return 0
    stats = compute_log_stats(session.active, resource_mapped=session.mapping.resource is not None,
                              revision=session.revision)
    if args.stats:
        print_stats(stats)
    if args.export:
        print()
        print("== Ekspor CSV ==")
        if not len(session.active):
            print(EMPTY_LOG_MESSAGE)
            return 0
        os.makedirs(args.export, exist_ok=True)
        for kind in EXPORT_KINDS:
            path = os.path.join(args.export, default_filename(raw.filename, kind))
            res = export_kind(kind, path, session.active, stats)
            print(f"{EXPORT_KINDS[kind][1]:<14}: {fmt_int(res.n_rows)} baris, {fmt_seconds(res.seconds)} -> {path}")
            for w in res.warnings:
                print("  PERINGATAN:", w)
    return 0


def print_evaluation(evaluation) -> None:
    limit = "tanpa batas" if evaluation.timeout_s is None else f"{evaluation.timeout_s:g} detik per fungsi"
    print(f"Evaluasi      : batas waktu {limit}")
    for m in evaluation.ordered():
        if m.status == "ok":
            result = m.label or fmt_dec(m.value, 4)
        else:
            result = f"N/A - {m.error}"
        seconds = "-" if m.seconds is None else fmt_seconds(m.seconds, 2)
        print(f"  {m.key:<14}: {result}  [{seconds}]")
    n_ok = sum(m.status == "ok" for m in evaluation.metrics.values())
    print(f"  {'total':<14}: {n_ok} berhasil, {len(evaluation.metrics) - n_ok} N/A, "
          f"{fmt_seconds(evaluation.total_wall_seconds, 1)} (termasuk start proses)")


def run_discovery(session: LogSession, source: str, algorithm: str, render_dir: str | None, *,
                  evaluate: bool = False, timeout_s: float | None = DEFAULT_TIMEOUT_S) -> int:
    """Discovery + (opsional) render & ekspor model, lewat modul yang sama dengan GUI."""
    print()
    print(f"== Discovery: {ALGORITHMS[algorithm].label} ==")
    try:
        res = discover(session.active, algorithm, source_name=source, filters=session.filters,
                       revision=session.revision)
    except EmptyLogError as exc:
        print("DISCOVERY TIDAK DIJALANKAN:", exc)
        return 0
    if render_dir:
        render_model(res)
    rec, c = res.record, res.record.counts
    print(f"Algoritma     : {rec.algorithm_label} ({rec.pm4py_function}), parameter: {rec.params_text()}")
    print(f"Log aktif     : {rec.source_name}, {fmt_int(rec.cases)} case, {fmt_int(rec.events)} event, "
          f"revision {rec.revision}, {fmt_int(len(rec.filter_stack['filters']))} filter")
    print(f"Waktu run     : {rec.started_at_text()}  (PM4Py {rec.pm4py_version})")
    print(f"Net           : {fmt_int(c.places)} place, {fmt_int(c.transitions)} transition "
          f"({fmt_int(c.labeled_transitions)} berlabel + {fmt_int(c.silent_transitions)} silent), "
          f"{fmt_int(c.arcs)} arc")
    print(f"Tanpa arc     : {fmt_int(c.transitions_without_input)} transition tanpa arc masuk, "
          f"{fmt_int(c.transitions_without_output)} tanpa arc keluar")
    print(f"Marking       : initial [{rec.initial_marking}]  final [{rec.final_marking}]")
    render_txt = "-" if rec.render_s is None else fmt_seconds(rec.render_s, 3)
    print(f"Waktu         : persiapan {fmt_seconds(rec.preparation_s, 3)}, discovery "
          f"{fmt_seconds(rec.discovery_s, 3)}, render {render_txt}")
    print(f"Tanda tangan  : {rec.signature.text()}")
    evaluation = None
    if evaluate:
        sys.stdout.flush()
        evaluation = run_evaluation(session.active, res.net, res.im, res.fm, timeout_s=timeout_s)
        print_evaluation(evaluation)
    if not render_dir:
        return 0
    if res.render_error:
        print("RENDER GAGAL  :", res.render_error)
    os.makedirs(render_dir, exist_ok=True)
    env = environment_info()
    print(f"Lingkungan    : Python {env['python']}, Graphviz {env['graphviz'] or 'tidak ada'}")
    for fmt in MODEL_FORMATS:
        path = os.path.join(render_dir, default_model_filename(source, algorithm, fmt))
        t0 = time.perf_counter()
        try:
            size = export_model(res, fmt, path, evaluation=evaluation)
        except ModelExportError as exc:
            print(f"  {fmt.upper():<5}: GAGAL - {exc}")
            continue
        print(f"  {fmt.upper():<5}: {fmt_int(size)} byte, {fmt_seconds(time.perf_counter() - t0, 3)} -> {path}")
    return 0


def run_map(session: LogSession, source: str, metric: str, activities_pct: float, paths_pct: float,
            render_dir: str | None) -> None:
    """Process Map lewat analyzer.process_map (modul yang sama dengan GUI)."""
    label = process_map.METRICS[metric][1]
    print()
    print(f"== Process Map: {label} (aktivitas {activities_pct * 100:g}%, path {paths_pct * 100:g}%) ==")
    df = session.active
    if not len(df):
        print(process_map.EMPTY_MAP_MESSAGE)
        return
    t0 = time.perf_counter()
    ranking = process_map.activity_ranking(df)
    k = process_map.activities_k(len(ranking), activities_pct)
    data = process_map.compute_map(df, k, revision=session.revision, ranking=ranking)
    view = process_map.apply_paths(data, paths_pct)
    seconds = time.perf_counter() - t0
    full = data if k == len(ranking) else process_map.compute_map(df, len(ranking), ranking=ranking)

    print(f"Aktivitas     : {fmt_int(len(view.activities))} dari {fmt_int(len(ranking))} tampil "
          f"(slider Aktivitas: {fmt_int(k)})")
    print(f"Edge          : {fmt_int(len(view.edge_freq))} tampil dari {fmt_int(len(data.edge_freq))} "
          f"(peta proyeksi); peta penuh {fmt_int(len(full.edge_freq))}")
    print(f"Path          : {fmt_int(view.n_paths)} dari {fmt_int(data.n_paths)} path "
          f"(termasuk edge start/end); peta penuh {fmt_int(full.n_paths)}")
    print(f"Case          : {fmt_int(data.n_cases)}; tanpa aktivitas tampil "
          f"{fmt_int(data.cases_without_visible)}")
    print(f"Event         : {fmt_int(data.n_events_projected)} dari {fmt_int(data.n_events)} di proyeksi")
    for name, ends in (("Start", view.start), ("End", view.end)):
        items = sorted(ends.items(), key=lambda x: (-x[1], x[0]))
        print(f"{name:<14}: {fmt_int(len(items))} aktivitas: "
              + ", ".join(f"{a} {fmt_int(n)}" for a, n in items))
    fmt = fmt_duration_auto if process_map.METRICS[metric][0] == "perf" else fmt_int
    values = {e: process_map.metric_value(view, e, metric) for e in view.edge_freq}
    top = sorted(values, key=lambda e: (-values[e], e))[:5]
    print(f"5 edge teratas menurut {label}:" if top else "Tidak ada edge antar-aktivitas.")
    for a, b in top:
        print(f"  {a} → {b}: {fmt(values[(a, b)])}  (frekuensi {fmt_int(view.edge_freq[(a, b)])})")
    print("Waktu hitung  : " + ", ".join(f"{n} {fmt_seconds(s, 3)}" for n, s in data.timings.items())
          + f"; total {fmt_seconds(seconds, 2)}")
    if not render_dir:
        return
    os.makedirs(render_dir, exist_ok=True)
    dot = process_map.render_map_dot(view, metric)
    stem = os.path.join(render_dir, process_map.default_map_filename(source, metric, activities_pct,
                                                                     paths_pct, "dot"))[:-4]
    with open(stem + ".dot", "w", encoding="utf-8", newline="\n") as fh:
        fh.write(dot)
    print(f"  DOT  : {stem}.dot")
    try:
        t0 = time.perf_counter()
        svg = render_dot(dot, "svg")
    except RenderError as exc:
        print("RENDER GAGAL  :", exc)
        return
    with open(stem + ".svg", "wb") as fh:
        fh.write(svg)
    print(f"  SVG  : {fmt_int(len(svg))} byte, render {fmt_seconds(time.perf_counter() - t0, 2)} -> {stem}.svg")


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

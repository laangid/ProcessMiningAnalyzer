"""Ekspor model hasil discovery: SVG, PNG (150 dpi), PNML, ringkasan run JSON.

- SVG  : bytes SVG yang sama dengan tampilan (dirender dari DOT model).
- PNG  : dirender Graphviz dari DOT yang sama, 150 dpi.
- PNML : pm4py.write_pnml (tidak byte-identik antar-run: PM4Py menulis UUID/timestamp).
- JSON : format `ProcessMiningAnalyzer.run_summary` v1 (catatan run + lingkungan;
         `evaluation` null, diisi sesi C).

Semua file ditulis ke file `.part` di folder tujuan lalu di-rename, jadi tidak ada file
setengah jadi atau file sementara yang tertinggal.
"""

from __future__ import annotations

import json
import os
import platform

import pm4py

from .discovery import get_algorithm
from .evaluation import DISPLAY_ORDER
from . import __version__ as APP_VERSION
from .petri_render import PNG_DPI, RenderError, graphviz_version, render_dot

SCHEMA = "ProcessMiningAnalyzer.run_summary"
SCHEMA_VERSION = 1
APP_NAME = "ProcessMiningAnalyzer"


MODEL_FORMATS = {"svg": "SVG", "png": "PNG", "pnml": "PNML", "json": "Ringkasan run (JSON)"}


def default_model_filename(log_filename: str | None, algorithm: str, fmt: str) -> str:
    """'sepsis_cases.xes.gz' + 'inductive' + 'svg' -> 'sepsis_cases_inductive.svg' (json: '..._run.json')."""
    if fmt not in MODEL_FORMATS:
        raise ValueError(f"Format tidak dikenal: {fmt!r}")
    stem = os.path.basename(log_filename or "log")
    for ext in (".gz", ".xes"):
        if stem.lower().endswith(ext):
            stem = stem[: -len(ext)]
    return f"{stem}_{algorithm}_run.json" if fmt == "json" else f"{stem}_{algorithm}.{fmt}"


class ModelExportError(Exception):
    """Model tidak bisa diekspor dalam format yang diminta (mis. gambar belum tersedia)."""


def _cleanup(tmp: str) -> None:
    try:
        os.remove(tmp)
    except OSError:
        pass


def atomic_bytes(path: str, data: bytes) -> None:
    """Tulis lewat file .part lalu ganti nama; gagal -> tidak ada file sementara tertinggal."""
    tmp = path + ".part"
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
    except BaseException:
        _cleanup(tmp)
        raise


def _image_unavailable(result) -> ModelExportError:
    why = result.render_error or "model belum dirender."
    return ModelExportError("Gambar model tidak tersedia: " + why)


# ==================================================================== gambar
def write_svg(result, path: str) -> int:
    """Tulis SVG tampilan. Return ukuran byte."""
    if not result.svg:
        raise _image_unavailable(result)
    atomic_bytes(path, result.svg)
    return len(result.svg)


def png_bytes(result, dpi: int = PNG_DPI) -> bytes:
    if not result.dot:
        raise _image_unavailable(result)
    try:
        return render_dot(result.dot, "png", dpi=dpi)
    except RenderError as exc:
        raise ModelExportError(str(exc)) from exc


def write_png(result, path: str, dpi: int = PNG_DPI) -> int:
    """Render PNG dari DOT model (150 dpi) lalu tulis. Return ukuran byte."""
    data = png_bytes(result, dpi)
    atomic_bytes(path, data)
    return len(data)


# ==================================================================== PNML
def write_pnml(result, path: str) -> int:
    """pm4py.write_pnml ke path persis (PM4Py menambah '.pnml' bila akhiran lain). Return ukuran byte."""
    tmp = path + ".part.pnml"
    try:
        pm4py.write_pnml(result.net, result.im, result.fm, tmp)
        os.replace(tmp, path)
    except BaseException:
        _cleanup(tmp)
        raise
    return os.path.getsize(path)


# ==================================================================== ringkasan run
def environment_info() -> dict:
    """Versi Python, PM4Py, Graphviz (`dot -V`; None bila `dot` tidak ada)."""
    return {"python": platform.python_version(), "pm4py": pm4py.__version__, "graphviz": graphviz_version()}


def run_summary(result, environment: dict | None = None, evaluation=None) -> dict:
    """Ringkasan run format ProcessMiningAnalyzer.run_summary v1 (dict siap JSON).

    `evaluation`: EvaluationResult model ini, atau None (belum dievaluasi -> null).
    """
    rec = result.record
    env = dict(environment) if environment is not None else environment_info()
    env["pm4py"] = rec.pm4py_version            # versi yang benar-benar dipakai saat discovery
    c = rec.counts
    summary = {
        "schema": SCHEMA, "version": SCHEMA_VERSION,
        "app": {"name": APP_NAME, "version": APP_VERSION},
        "environment": env,
        "run": {"started_at_utc": rec.started_at_text(), "algorithm": rec.algorithm,
                "algorithm_label": rec.algorithm_label, "pm4py_function": rec.pm4py_function,
                "parameters": dict(rec.parameters)},
        "log": {"source": rec.source_name, "cases": rec.cases, "events": rec.events,
                "revision": rec.revision, "filter_stack": rec.filter_stack},
        "timing_seconds": {"preparation": rec.preparation_s, "discovery": rec.discovery_s,
                           "render": rec.render_s},
        "model": {"places": c.places, "transitions": c.transitions,
                  "labeled_transitions": c.labeled_transitions, "silent_transitions": c.silent_transitions,
                  "arcs": c.arcs, "transitions_without_input_arc": c.transitions_without_input,
                  "transitions_without_output_arc": c.transitions_without_output,
                  "initial_marking": rec.initial_marking, "final_marking": rec.final_marking,
                  "signature": rec.signature.to_dict()},
        "render": {"status": "ok" if result.svg else "failed", "error": result.render_error},
        "evaluation": None if evaluation is None else evaluation.to_dict(),
    }
    defaults = get_algorithm(rec.algorithm).pm4py_defaults()
    if defaults:
        summary["run"]["pm4py_defaults"] = defaults
    return summary


def run_summary_json(result, environment: dict | None = None, evaluation=None) -> str:
    return json.dumps(run_summary(result, environment, evaluation), indent=2, ensure_ascii=False,
                      allow_nan=False)


WRITERS = {"svg": lambda r, p: write_svg(r, p), "png": lambda r, p: write_png(r, p),
           "pnml": lambda r, p: write_pnml(r, p), "json": lambda r, p: write_run_summary(r, p)}


def export_model(result, fmt: str, path: str, evaluation=None) -> int:
    """Ekspor model dalam `fmt` (svg/png/pnml/json) ke `path`. Return ukuran byte.

    `evaluation` hanya dipakai format json.
    """
    if fmt not in WRITERS:
        raise ValueError(f"Format tidak dikenal: {fmt!r}")
    if fmt == "json":
        return write_run_summary(result, path, evaluation=evaluation)
    return WRITERS[fmt](result, path)


def write_run_summary(result, path: str, environment: dict | None = None, evaluation=None) -> int:
    data = (run_summary_json(result, environment, evaluation) + "\n").encode("utf-8")
    atomic_bytes(path, data)
    return len(data)


def read_run_summary(path: str) -> dict:
    """Baca ringkasan run; ValueError bila bukan ProcessMiningAnalyzer.run_summary v1."""
    with open(path, encoding="utf-8") as fh:
        try:
            d = json.load(fh)
        except json.JSONDecodeError as exc:
            raise ValueError(f"JSON tidak valid: {exc}") from exc
    if not isinstance(d, dict) or d.get("schema") != SCHEMA:
        raise ValueError(f"Bukan file {SCHEMA}.")
    if d.get("version") != SCHEMA_VERSION:
        raise ValueError(f"Versi {SCHEMA} tidak didukung: {d.get('version')!r} (didukung: {SCHEMA_VERSION}).")
    ev = d.get("evaluation")
    if ev is not None and not (isinstance(ev, dict) and isinstance(ev.get("metrics"), dict)
                               and set(DISPLAY_ORDER) <= set(ev["metrics"])):
        raise ValueError(f"Field evaluation di {SCHEMA} tidak lengkap (5 metrik).")
    return d

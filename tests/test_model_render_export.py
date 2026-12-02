"""Render (DOT -> SVG/PNG) dan ekspor model (SVG, PNG, PNML, ringkasan run JSON)."""

from __future__ import annotations

import json
import os
import struct
import subprocess
import tempfile
import warnings

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pm4py
import pytest

import analyzer
from analyzer import model_export, petri_render
from analyzer.discovery import discover, structure_signature
from analyzer.filters import AttributeFilter, apply_stack, stack_to_dict
from analyzer.loader import ACT_COL
from analyzer.model_export import (ModelExportError, read_run_summary, run_summary, write_png, write_pnml,
                                   write_run_summary, write_svg)
from analyzer.petri_render import PNG_DPI, RenderError, render_dot, render_model
from tests.discovery_fixtures import log_from_rows, parallel_bc_log, T0, H
from tests.filter_fixtures import fixture_log

ALGOS = ("alpha", "inductive")
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
needs_dot = pytest.mark.skipif(petri_render.find_dot() is None, reason="Graphviz 'dot' tidak ada di PATH")


@pytest.fixture(autouse=True)
def _quiet():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        yield


def _png_size(data: bytes) -> tuple:
    assert data[:8] == PNG_MAGIC
    return struct.unpack(">II", data[16:24])


def _filters():
    return [AttributeFilter(mode="mandatory", column=ACT_COL, values=("C",))]


def _result(algorithm="inductive", render=True):
    filters = _filters()
    active = apply_stack(fixture_log(), filters).df
    r = discover(active, algorithm, source_name="fixture.xes", filters=filters, revision=2)
    if render:
        render_model(r)
    return r


# ==================================================================== render
@needs_dot
@pytest.mark.parametrize("algorithm", ALGOS)
def test_render_svg_valid_in_qt(algorithm):
    from PySide6.QtCore import QByteArray
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtSvg import QSvgRenderer
    QGuiApplication.instance() or QGuiApplication([])
    r = _result(algorithm)
    assert r.render_error is None
    assert r.dot and r.dot.lstrip().startswith("digraph")
    assert b"<svg" in r.svg
    assert QSvgRenderer(QByteArray(r.svg)).isValid()
    assert r.record.render_s is not None and r.record.render_s >= 0


@needs_dot
def test_render_non_ascii_labels():
    rows = [("c1", "Prüfung é", T0), ("c1", "Ende → ok", T0 + H)]
    r = discover(log_from_rows(rows), "inductive")
    assert render_model(r)
    assert "Prüfung é" in r.svg.decode("utf-8")


@needs_dot
def test_png_uses_150_dpi():
    r = _result()
    w96, h96 = _png_size(render_dot(r.dot, "png"))          # default Graphviz bitmap: 96 dpi
    w, h = _png_size(model_export.png_bytes(r))
    scale = PNG_DPI / 96
    assert abs(w - w96 * scale) <= 4 and abs(h - h96 * scale) <= 4


def test_png_passes_dpi_argument(monkeypatch):
    seen = []

    def fake_run(args, **kw):
        seen.append(list(args))
        return subprocess.CompletedProcess(args, 0, stdout=PNG_MAGIC + b"x", stderr=b"")

    monkeypatch.setattr(petri_render, "find_dot", lambda: "dot")
    monkeypatch.setattr(petri_render.subprocess, "run", fake_run)
    out = render_dot("digraph { a }", "png", dpi=PNG_DPI)
    assert out.startswith(PNG_MAGIC)
    assert seen == [["dot", "-Tpng", "-Gdpi=150"]]


@needs_dot
def test_invalid_dot_raises_render_error():
    with pytest.raises(RenderError, match="gagal membuat SVG"):
        render_dot("digraph { this is not dot", "svg")


def test_dot_missing_keeps_model(monkeypatch, tmp_path):
    monkeypatch.setattr(petri_render, "find_dot", lambda: None)
    r = _result(render=False)
    sig_before = r.record.signature
    assert render_model(r) is False
    assert "tidak ditemukan di PATH" in r.render_error
    assert r.svg is None and r.record.render_s is None
    assert r.net is not None and structure_signature(r.net, r.im, r.fm) == sig_before
    with pytest.raises(ModelExportError, match="tidak ditemukan"):
        write_svg(r, str(tmp_path / "m.svg"))
    with pytest.raises(ModelExportError):
        write_png(r, str(tmp_path / "m.png"))
    write_pnml(r, str(tmp_path / "m.pnml"))
    write_run_summary(r, str(tmp_path / "m.json"), environment={"python": "x", "pm4py": "y", "graphviz": None})
    d = read_run_summary(str(tmp_path / "m.json"))
    assert d["render"] == {"status": "failed", "error": r.render_error}
    assert d["timing_seconds"]["render"] is None
    assert d["environment"]["graphviz"] is None
    assert sorted(os.listdir(tmp_path)) == ["m.json", "m.pnml"]


def test_graphviz_version_none_without_dot(monkeypatch):
    monkeypatch.setattr(petri_render, "find_dot", lambda: None)
    assert petri_render.graphviz_version() is None


@needs_dot
def test_graphviz_version_parsed():
    v = petri_render.graphviz_version()
    assert v and v[0].isdigit()


# ==================================================================== PNML
@pytest.mark.parametrize("algorithm", ALGOS)
def test_pnml_roundtrip_same_structure(algorithm, tmp_path):
    r = _result(algorithm, render=False)
    path = str(tmp_path / f"model_{algorithm}.pnml")
    size = write_pnml(r, path)
    assert size == os.path.getsize(path) > 0
    net, im, fm = pm4py.read_pnml(path)
    assert structure_signature(net, im, fm) == r.record.signature
    assert os.listdir(tmp_path) == [f"model_{algorithm}.pnml"]


def test_pnml_exact_path_without_extension(tmp_path):
    r = _result(render=False)
    path = str(tmp_path / "model.txt")
    write_pnml(r, path)
    assert os.listdir(tmp_path) == ["model.txt"]


# ==================================================================== ringkasan run JSON
def test_run_summary_schema_and_roundtrip(tmp_path):
    r = _result()
    env = {"python": "3.12.0", "pm4py": "ignored", "graphviz": "16.1.2"}
    path = str(tmp_path / "run.json")
    write_run_summary(r, path, environment=env)
    d = read_run_summary(path)
    assert d == json.loads(json.dumps(run_summary(r, env)))
    assert d["schema"] == "ProcessMiningAnalyzer.run_summary" and d["version"] == 1
    assert d["app"] == {"name": "ProcessMiningAnalyzer", "version": analyzer.__version__}
    assert d["environment"] == {"python": "3.12.0", "pm4py": pm4py.__version__, "graphviz": "16.1.2"}
    assert "pm4py_version" not in d["run"]                       # tidak dobel dengan environment
    assert d["run"]["algorithm"] == "inductive"
    assert d["run"]["parameters"] == {"noise_threshold": 0.0}
    assert d["run"]["started_at_utc"].endswith("Z")
    assert d["log"]["source"] == "fixture.xes" and d["log"]["revision"] == 2
    assert d["log"]["filter_stack"] == stack_to_dict(_filters())
    assert d["log"]["filter_stack"]["filters"][0]["mode"] == "mandatory"
    assert d["model"]["initial_marking"] == "source: 1"
    assert d["model"]["signature"]["wl_hash"] == r.record.signature.wl_hash
    assert d["render"]["status"] == ("ok" if r.svg else "failed")
    assert d["evaluation"] is None
    assert set(d["timing_seconds"]) == {"preparation", "discovery", "render"}


def test_run_summary_default_environment():
    d = run_summary(_result(render=False))
    assert set(d["environment"]) == {"python", "pm4py", "graphviz"}


def test_read_run_summary_rejects_other_files(tmp_path):
    p = tmp_path / "x.json"
    p.write_text("{rusak", encoding="utf-8")
    with pytest.raises(ValueError, match="JSON tidak valid"):
        read_run_summary(str(p))
    p.write_text(json.dumps({"schema": "ProcessMiningAnalyzer.filter_stack", "version": 1}), encoding="utf-8")
    with pytest.raises(ValueError, match="Bukan file"):
        read_run_summary(str(p))
    p.write_text(json.dumps({"schema": "ProcessMiningAnalyzer.run_summary", "version": 9}), encoding="utf-8")
    with pytest.raises(ValueError, match="tidak didukung"):
        read_run_summary(str(p))


# ==================================================================== tanpa file sementara
@needs_dot
@pytest.mark.parametrize("algorithm", ALGOS)
def test_full_flow_leaves_no_temp_files(algorithm, tmp_path, monkeypatch):
    tmpdir = tmp_path / "tmp"
    out = tmp_path / "out"
    tmpdir.mkdir()
    out.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmpdir))
    r = discover(parallel_bc_log(), algorithm, source_name="p.xes")
    assert render_model(r)
    for name, fn in [("m.svg", write_svg), ("m.png", write_png), ("m.pnml", write_pnml),
                     ("m.json", write_run_summary)]:
        assert fn(r, str(out / name)) > 0
    assert os.listdir(tmpdir) == []
    assert sorted(os.listdir(out)) == ["m.json", "m.png", "m.pnml", "m.svg"]
    assert (out / "m.svg").read_bytes() == r.svg


@needs_dot
def test_overwrite_existing_files(tmp_path):
    r = _result()
    for name, fn in [("m.svg", write_svg), ("m.png", write_png), ("m.pnml", write_pnml)]:
        p = tmp_path / name
        p.write_bytes(b"lama")
        fn(r, str(p))
        assert p.read_bytes() != b"lama"
    assert sorted(os.listdir(tmp_path)) == ["m.png", "m.pnml", "m.svg"]


def test_default_model_filename():
    f = model_export.default_model_filename
    assert f("sepsis_cases.xes.gz", "inductive", "svg") == "sepsis_cases_inductive.svg"
    assert f(r"C:\data\Log.XES", "alpha", "pnml") == "Log_alpha.pnml"
    assert f(None, "alpha", "json") == "log_alpha_run.json"
    with pytest.raises(ValueError):
        f("x.xes", "alpha", "bmp")


@needs_dot
def test_export_model_dispatch(tmp_path):
    r = _result()
    for fmt in model_export.MODEL_FORMATS:
        path = str(tmp_path / model_export.default_model_filename("fixture.xes", "inductive", fmt))
        assert model_export.export_model(r, fmt, path) == os.path.getsize(path)
    assert sorted(os.listdir(tmp_path)) == ["fixture_inductive.png", "fixture_inductive.pnml",
                                            "fixture_inductive.svg", "fixture_inductive_run.json"]


# ==================================================================== inspect_log.py --discover
def _inspect_log():
    import sys
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, os.path.join(root, "scripts"))
    import inspect_log
    return inspect_log, os.path.join(root, "data", "synthetic_edge_cases.xes")


@needs_dot
def test_inspect_log_discover_render(tmp_path, capsys):
    inspect_log, synthetic = _inspect_log()
    out = tmp_path / "render"
    assert inspect_log.main([synthetic, "--discover", "alpha", "--discover", "inductive", "--render", str(out)]) == 0
    text = capsys.readouterr().out
    assert "== Discovery: Alpha Miner ==" in text and "== Discovery: Inductive Miner ==" in text
    assert "Tanda tangan  : places=" in text
    assert sorted(os.listdir(out)) == sorted(model_export.default_model_filename("synthetic_edge_cases.xes", a, f)
                                             for a in ALGOS for f in model_export.MODEL_FORMATS)


def test_inspect_log_discover_empty_log(tmp_path, capsys):
    inspect_log, synthetic = _inspect_log()
    flt = tmp_path / "nol.json"
    flt.write_text(json.dumps({"schema": "ProcessMiningAnalyzer.filter_stack", "version": 1, "filters": [
        {"type": "performance", "mode": "events", "params": {"min": 10 ** 6, "max": None}}]}), encoding="utf-8")
    out = tmp_path / "render"
    assert inspect_log.main([synthetic, "--filters", str(flt), "--discover", "alpha", "--render", str(out)]) == 0
    assert "DISCOVERY TIDAK DIJALANKAN" in capsys.readouterr().out
    assert not out.exists()


def test_inspect_log_render_requires_discover(tmp_path):
    inspect_log, synthetic = _inspect_log()
    with pytest.raises(SystemExit):
        inspect_log.main([synthetic, "--render", str(tmp_path)])

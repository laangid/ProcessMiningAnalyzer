"""Test jalur impor file (read_xes_raw -> mapping -> LogSession), memakai file di tmp_path.

Melengkapi tests/test_mapping_session.py (yang memakai DataFrame di memori).
"""

import gzip
import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import synthetic_log as syn  # noqa: E402
from analyzer.loader import LogValidationError, read_xes_raw  # noqa: E402
from analyzer.mapping import ColumnMapping, MappingError, auto_mapping  # noqa: E402
from analyzer.session import LogSession  # noqa: E402

CASE, ACT, TIME, RES = "case:concept:name", "concept:name", "time:timestamp", "org:resource"


@pytest.fixture(scope="module")
def xes_path(tmp_path_factory):
    return syn.write_xes(str(tmp_path_factory.mktemp("log") / "synthetic.xes"))


# ---------------------------------------------------------------- file invalid
def test_missing_file(tmp_path):
    with pytest.raises(LogValidationError, match="tidak ditemukan"):
        read_xes_raw(str(tmp_path / "tidak_ada.xes"))


def test_wrong_extension(tmp_path):
    p = tmp_path / "log.csv"
    p.write_text("a,b\n1,2\n")
    with pytest.raises(LogValidationError, match=r"\.xes"):
        read_xes_raw(str(p))


def test_corrupt_xes(tmp_path):
    p = tmp_path / "rusak.xes"
    p.write_text("<log><trace>ini bukan xes valid")
    with pytest.raises(LogValidationError):
        read_xes_raw(str(p))


def test_empty_log(tmp_path):
    p = tmp_path / "kosong.xes"
    p.write_text('<?xml version="1.0" encoding="UTF-8"?>\n<log xes.version="1.0"></log>\n')
    with pytest.raises(LogValidationError):
        read_xes_raw(str(p))


def test_failed_import_keeps_active_log(xes_path, tmp_path):
    s = LogSession()
    raw = read_xes_raw(xes_path)
    s.load(raw, auto_mapping(raw.df.columns))
    before = (s.raw, s.active, s.revision)
    bad = tmp_path / "rusak.xes"
    bad.write_text("<log><trace>")
    with pytest.raises(LogValidationError):
        read_xes_raw(str(bad))
    assert (s.raw, s.active, s.revision) == before


# ---------------------------------------------------------------- alur impor end-to-end
def test_import_synthetic_auto_mapping(xes_path):
    raw = read_xes_raw(xes_path)
    assert raw.parse_seconds >= 0 and raw.filename == "synthetic.xes"
    s = LogSession()
    s.load(raw, auto_mapping(raw.df.columns))
    sm = s.summary()
    assert (sm.n_cases, sm.n_events) == (syn.EXPECTED["total_cases"], sum(len(v) for v in syn.CASES.values()))
    assert sm.resource_source == RES
    assert s.active is s.normalized.df                         # filter stack kosong


def test_import_gzip(xes_path, tmp_path):
    gz = tmp_path / "synthetic.xes.gz"
    with open(xes_path, "rb") as src, gzip.open(gz, "wb") as dst:
        shutil.copyfileobj(src, dst)
    raw = read_xes_raw(str(gz))
    s = LogSession()
    s.load(raw, auto_mapping(raw.df.columns))
    assert s.summary().n_cases == syn.EXPECTED["total_cases"]


def test_committed_synthetic_file_opens_like_any_log():
    raw = read_xes_raw(os.path.join(ROOT, "data", "synthetic_edge_cases.xes"))
    s = LogSession()
    s.load(raw, auto_mapping(raw.df.columns))
    assert s.summary().n_cases == syn.EXPECTED["total_cases"]


def test_remap_from_file_without_reparse(xes_path):
    raw = read_xes_raw(xes_path)
    s = LogSession()
    s.load(raw, auto_mapping(raw.df.columns))
    # mapping ulang: lifecycle sebagai resource, RawLog yang sama (tanpa parse ulang)
    s.load(raw, ColumnMapping(CASE, ACT, TIME, "lifecycle:transition"))
    assert s.raw is raw
    assert s.summary().resource_source == "lifecycle:transition"
    assert f"{RES} (asli)" in s.active.columns                  # org:resource asli tidak hilang
    with pytest.raises(MappingError):
        s.load(raw, ColumnMapping(CASE, ACT, ACT))
    assert s.summary().resource_source == "lifecycle:transition"


# ---------------------------------------------------------------- generator log sintetis
def test_synthetic_generator_without_args_writes_nothing(tmp_path):
    script = os.path.join(ROOT, "tests", "synthetic_log.py")
    r = subprocess.run([sys.executable, script], cwd=tmp_path, capture_output=True, text=True)
    assert r.returncode != 0
    assert "Pemakaian" in r.stderr
    assert list(tmp_path.iterdir()) == []

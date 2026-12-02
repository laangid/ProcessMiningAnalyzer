"""Header preview Import (A2b-2 langkah 4): nama kolom asli + penanda peran bila dipetakan,
ikut dropdown mapping sebelum "Gunakan mapping". Offscreen."""

import dataclasses
import os
import sys
import warnings

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
warnings.filterwarnings("ignore")

import pytest  # noqa: E402

QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import Qt  # noqa: E402

from analyzer.loader import read_xes_raw  # noqa: E402
from analyzer.mapping import ColumnMapping, role_header_labels  # noqa: E402
from gui.import_view import ImportView  # noqa: E402
from gui.session import SessionController  # noqa: E402

SYNTHETIC = os.path.join(ROOT, "data", "synthetic_edge_cases.xes")


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture(scope="module")
def sepsis_like():
    """Seperti Sepsis: tanpa org:resource, ada org:group."""
    raw = read_xes_raw(SYNTHETIC)
    df = raw.df.drop(columns=["org:resource"]).copy()
    df["org:group"] = "A"
    return dataclasses.replace(raw, df=df)


def headers(view):
    m = view.preview.proxy
    return [m.headerData(i, Qt.Horizontal, Qt.DisplayRole) for i in range(m.columnCount())]


def show(view, raw):
    view.controller.pending = raw
    view.controller.raw_parsed.emit(raw)


def test_role_header_labels():
    m = ColumnMapping(case="case:concept:name", activity="concept:name", timestamp="time:timestamp", resource=None)
    cols = ["case:concept:name", "concept:name", "time:timestamp", "org:group", "x"]
    assert role_header_labels(cols, m) == {
        "case:concept:name": "case:concept:name (Case ID)", "concept:name": "concept:name (Activity)",
        "time:timestamp": "time:timestamp (Timestamp)", "org:group": "org:group", "x": "x"}
    two = ColumnMapping(case="case:concept:name", activity="concept:name", timestamp="time:timestamp",
                        resource="concept:name")
    assert role_header_labels(["concept:name"], two) == {"concept:name": "concept:name (Activity, Resource)"}


def test_preview_headers_follow_dropdown(app, sepsis_like):
    view = ImportView(SessionController())
    show(view, sepsis_like)
    h = headers(view)
    assert "concept:name (Activity)" in h and "case:concept:name (Case ID)" in h
    assert "time:timestamp (Timestamp)" in h
    assert "org:group" in h and not any("Resource" in x for x in h)      # Resource "(tidak ada)"
    assert view.combos["resource"].currentData() is None
    cb = view.combos["resource"]
    cb.setCurrentIndex(cb.findData("org:group"))                          # belum "Gunakan mapping"
    assert "org:group (Resource)" in headers(view)
    cb.setCurrentIndex(cb.findData("concept:name"))
    assert "concept:name (Activity, Resource)" in headers(view)
    assert "org:group" in headers(view)
    cb.setCurrentIndex(0)
    assert not any("Resource" in x for x in headers(view))


def test_preview_headers_standard_xes_with_resource(app):
    raw = read_xes_raw(SYNTHETIC)
    view = ImportView(SessionController())
    show(view, raw)
    h = headers(view)
    assert "org:resource (Resource)" in h and "lifecycle:transition" in h
    assert "Lifecycle" not in h and "Aktivitas" not in h                  # bukan label PRETTY lagi

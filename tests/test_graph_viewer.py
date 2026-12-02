"""GraphViewer generik (offscreen): SVG, PNG fallback, kosong + pesan, zoom/Fit/100%."""

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import pytest  # noqa: E402

QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QWheelEvent  # noqa: E402

SVG = (b'<svg xmlns="http://www.w3.org/2000/svg" width="2000pt" height="500pt" viewBox="0 0 2000 500">'
       b'<rect x="0" y="0" width="2000" height="500" fill="white" stroke="black"/>'
       b'<circle cx="100" cy="250" r="40" fill="none" stroke="black"/></svg>')


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def viewer(app):
    from gui.graph_viewer import GraphViewer
    v = GraphViewer()
    v.resize(800, 600)
    v.show()
    app.processEvents()
    yield v
    v.close()


def png_bytes(w=300, h=100) -> bytes:
    img = QImage(w, h, QImage.Format_RGB32)
    img.fill(QColor("white"))
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    return bytes(ba)


def test_clear_shows_message(viewer):
    viewer.clear("Belum ada model.")
    assert not viewer.has_content and viewer.kind is None and viewer.message == "Belum ada model."


def test_svg_opens_in_fit_mode(viewer):
    assert viewer.set_svg(SVG)
    assert viewer.kind == "svg" and viewer.has_content and viewer.fit_mode and viewer.message == ""
    vp = viewer.viewport().rect()
    s = viewer.scale_factor
    assert 0 < s < 1 and 2000 * s <= vp.width() and abs(2000 * s - (vp.width() - 24)) < 2


def test_invalid_svg_rejected(viewer):
    viewer.clear("x")
    assert viewer.set_svg(b"<bukan svg") is False
    assert not viewer.has_content


def test_zoom_buttons_100_and_fit(viewer):
    seen = []
    viewer.zoom_changed.connect(seen.append)
    viewer.set_svg(SVG)
    fit = viewer.scale_factor
    viewer.zoom_in()
    assert viewer.scale_factor == pytest.approx(fit * 1.25) and not viewer.fit_mode
    viewer.zoom_out()
    assert viewer.scale_factor == pytest.approx(fit)
    viewer.zoom_100()
    assert viewer.scale_factor == pytest.approx(1.0) and not viewer.fit_mode
    viewer.fit()
    assert viewer.scale_factor == pytest.approx(fit) and viewer.fit_mode
    assert seen and seen[-1] == pytest.approx(fit)


def test_zoom_limits(viewer):
    viewer.set_svg(SVG)
    for _ in range(60):
        viewer.zoom_in()
    assert viewer.scale_factor == pytest.approx(10.0)
    for _ in range(80):
        viewer.zoom_out()
    assert viewer.scale_factor == pytest.approx(0.01)


def test_wheel_zooms_and_leaves_fit_mode(app, viewer):
    viewer.set_svg(SVG)
    fit = viewer.scale_factor
    pos = QPointF(200, 200)
    ev = QWheelEvent(pos, viewer.viewport().mapToGlobal(pos.toPoint()), QPoint(0, 0), QPoint(0, 120),
                     Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
    app.sendEvent(viewer.viewport(), ev)
    assert viewer.scale_factor == pytest.approx(fit * 1.25) and not viewer.fit_mode


def test_resize_refits_only_in_fit_mode(app, viewer):
    viewer.set_svg(SVG)
    s0 = viewer.scale_factor
    viewer.resize(500, 600)
    app.processEvents()
    s1 = viewer.scale_factor
    assert s1 < s0                       # Fit lengket
    viewer.zoom_100()
    viewer.resize(900, 600)
    app.processEvents()
    assert viewer.scale_factor == pytest.approx(1.0)


def test_png_fallback_with_note(viewer):
    assert viewer.set_png(png_bytes(), "SVG tidak terbaca; ditampilkan PNG.")
    assert viewer.kind == "png" and viewer.note.startswith("SVG tidak terbaca") and viewer.fit_mode
    assert viewer.set_png(b"bukan png") is False
    viewer.set_svg(SVG)
    assert viewer.note == "" and viewer.kind == "svg"

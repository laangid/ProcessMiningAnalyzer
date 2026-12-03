"""Viewer graf generik (SVG / PNG) dengan zoom, pan, Fit, dan 100%.

Dipakai halaman Discovery (Petri net) dan nanti Process Map (sesi D); tidak tahu apa pun
tentang model, hanya menerima bytes gambar.

- set_svg(bytes)        : tampilkan SVG (QGraphicsSvgItem). False bila QtSvg tidak bisa membacanya.
- set_png(bytes, note)  : tampilkan PNG (fallback) + catatan di atas gambar.
- clear(message)        : kosongkan viewer dan tampilkan pesan di tengah.
- zoom: roda mouse (anchor di kursor), zoom_in()/zoom_out(); pan: drag; fit(); zoom_100().
  100% = 1 unit gambar (pt pada SVG Graphviz, piksel pada PNG) = 1 piksel layar logis.
- Gambar baru tampil dalam mode Fit. Mode Fit "lengket": jendela di-resize -> Fit ulang,
  sampai user zoom sendiri.
"""

from __future__ import annotations

from PySide6.QtCore import QByteArray, QRectF, Qt, Signal
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtSvgWidgets import QGraphicsSvgItem
from PySide6.QtWidgets import QFrame, QGraphicsPixmapItem, QGraphicsScene, QGraphicsView, QLabel

MIN_SCALE = 0.01
MAX_SCALE = 10.0
ZOOM_STEP = 1.25
FIT_MARGIN = 12  # piksel di sekeliling gambar saat Fit


class GraphViewer(QGraphicsView):
    zoom_changed = Signal(float)     # skala saat ini (1.0 = 100%)
    content_changed = Signal(bool)   # True = ada gambar

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform | QPainter.TextAntialiasing)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.AnchorViewCenter)
        self.setViewportUpdateMode(QGraphicsView.SmartViewportUpdate)
        self.setFrameShape(QFrame.StyledPanel)
        self.setBackgroundBrush(Qt.white)
        self._item = None
        self._renderer: QSvgRenderer | None = None
        self._fit_mode = True
        self.kind: str | None = None          # "svg" / "png" / None
        self.note = ""
        self._msg = QLabel(self.viewport())
        self._msg.setAlignment(Qt.AlignCenter)
        self._msg.setWordWrap(True)
        self._msg.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self._msg.setStyleSheet("color:#555;font-size:14px;background:transparent")
        self._note = QLabel(self.viewport())
        self._note.setWordWrap(True)
        self._note.setStyleSheet("color:#7a4b00;background:#fff4d6;border:1px solid #e6c66e;padding:4px")
        self._note.hide()
        self._banner = QLabel(self.viewport())      # status sementara di atas gambar
        self._banner.setStyleSheet("color:#fff;background:#3f5f86;border-radius:4px;padding:5px 12px")
        self._banner.hide()
        self.clear("")

    # ---------------------------------------------------------------- isi
    @property
    def has_content(self) -> bool:
        return self._item is not None

    @property
    def message(self) -> str:
        return self._msg.text() if self._msg.isVisible() or not self.has_content else ""

    @property
    def banner(self) -> str:
        return "" if self._banner.isHidden() else self._banner.text()

    def set_banner(self, text: str) -> None:
        """Status kecil di atas gambar (mis. "Merender…"); "" atau tanpa gambar = sembunyi."""
        self._banner.setText(text)
        self._banner.setVisible(bool(text) and self.has_content)
        self._layout_overlays()

    def _reset_scene(self) -> None:
        self.scene().clear()
        self._item, self._renderer, self.kind, self.note = None, None, None, ""
        self._note.hide()

    def clear(self, message: str = "") -> None:
        self._reset_scene()
        self.scene().setSceneRect(QRectF())
        self.resetTransform()
        self._msg.setText(message)
        self._msg.show()
        self._layout_overlays()
        self.zoom_changed.emit(1.0)
        self.content_changed.emit(False)

    def set_svg(self, svg: bytes) -> bool:
        renderer = QSvgRenderer(QByteArray(svg))
        if not renderer.isValid():
            return False
        self._reset_scene()
        item = QGraphicsSvgItem()
        item.setSharedRenderer(renderer)
        self._renderer = renderer          # item tidak memegang referensi Python
        self._install(item, "svg", "")
        return True

    def set_png(self, png: bytes, note: str = "") -> bool:
        pix = QPixmap()
        if not pix.loadFromData(png, "PNG"):
            return False
        self._reset_scene()
        self._install(QGraphicsPixmapItem(pix), "png", note)
        return True

    def _install(self, item, kind: str, note: str) -> None:
        self.scene().addItem(item)
        self._item, self.kind, self.note = item, kind, note
        self.scene().setSceneRect(item.boundingRect())
        self._msg.hide()
        self._note.setText(note)
        self._note.setVisible(bool(note))
        self._layout_overlays()
        self.content_changed.emit(True)
        self.fit()

    # ---------------------------------------------------------------- zoom
    @property
    def scale_factor(self) -> float:
        return self.transform().m11()

    @property
    def fit_mode(self) -> bool:
        return self._fit_mode

    def _apply_scale(self, target: float) -> None:
        target = max(MIN_SCALE, min(MAX_SCALE, target))
        cur = self.scale_factor
        if cur > 0 and abs(target - cur) > 1e-12:
            self.scale(target / cur, target / cur)
        self.zoom_changed.emit(self.scale_factor)

    def fit(self) -> None:
        self._fit_mode = True
        if self._item is None:
            return
        rect = self._item.boundingRect()
        vp = self.viewport().rect().adjusted(FIT_MARGIN, FIT_MARGIN, -FIT_MARGIN, -FIT_MARGIN)
        if rect.isEmpty() or vp.width() <= 0 or vp.height() <= 0:
            return
        s = min(vp.width() / rect.width(), vp.height() / rect.height())
        self.resetTransform()
        self._apply_scale(s)
        self.centerOn(rect.center())

    def zoom_100(self) -> None:
        self._fit_mode = False
        center = self.mapToScene(self.viewport().rect().center())
        self.resetTransform()
        self.zoom_changed.emit(1.0)
        self.centerOn(center)

    def zoom_by(self, factor: float, anchor_under_mouse: bool = False) -> None:
        if self._item is None:
            return
        self._fit_mode = False
        old = self.transformationAnchor()
        if not anchor_under_mouse:
            self.setTransformationAnchor(QGraphicsView.AnchorViewCenter)
        self._apply_scale(self.scale_factor * factor)
        self.setTransformationAnchor(old)

    def zoom_in(self) -> None:
        self.zoom_by(ZOOM_STEP)

    def zoom_out(self) -> None:
        self.zoom_by(1 / ZOOM_STEP)

    # ---------------------------------------------------------------- event
    def wheelEvent(self, event):
        if self._item is None:
            return
        dy = event.angleDelta().y()
        if dy:
            self.zoom_by(ZOOM_STEP ** (dy / 120.0), anchor_under_mouse=True)
        event.accept()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._layout_overlays()
        if self._fit_mode and self._item is not None:
            self.fit()

    def _layout_overlays(self) -> None:
        r = self.viewport().rect()
        self._msg.setGeometry(r.adjusted(24, 24, -24, -24))
        if not self._banner.isHidden():
            self._banner.adjustSize()
            self._banner.move((r.width() - self._banner.width()) // 2, 8)
        if self._note.isVisible():
            self._note.setFixedWidth(max(100, r.width() - 16))
            self._note.adjustSize()
            self._note.move(8, 8)

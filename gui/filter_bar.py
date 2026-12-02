"""Bar filter yang selalu tampil di semua tab (ala Disco).

Menampilkan isi filter stack dan ringkasan log aktif: "X dari Y case (Z%) · N event".
Seluruh angka dibaca dari LogSession.

Tata letak: SATU baris dengan tinggi tetap. Daftar filter ("Filter (n): 1) … · 2) …")
dipotong dengan "…" sesuai lebar bar; daftar lengkap bernomor (satu filter per baris,
dengan label [level case]/[level event]) ada di tooltip. Catatan dari penerapan terakhir
(mis. nilai yang tidak ada di log input filter) tampil sebagai "ⓘ n catatan" + tooltip.

Tombol "Filter…" (dan klik pada daftar filter) memancarkan `filter_requested`; nonaktif
sebelum ada log dan selama ada proses berat (Apply, impor, ekspor).
"""

from __future__ import annotations

import html

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy

from .session import SessionController
from .stats_controller import apply_notes

NO_FILTER = "Filter: belum ada"


class ElidedLabel(QLabel):
    """QLabel satu baris yang memotong teksnya dengan "…" sesuai lebar yang tersedia."""
    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._full = ""
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setTextFormat(Qt.PlainText)

    def set_full_text(self, text: str) -> None:
        self._full = text
        self._elide()

    def full_text(self) -> str:
        return self._full

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._elide()

    def _elide(self) -> None:
        width = max(self.width(), 40)
        super().setText(self.fontMetrics().elidedText(self._full, Qt.ElideRight, width))

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class FilterBar(QFrame):
    filter_requested = Signal()

    def __init__(self, controller: SessionController, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.setObjectName("FilterBar")
        self.setStyleSheet("#FilterBar{background:#eef4f4;border:1px solid #cfdede;border-radius:4px}")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 4, 8, 4)

        self.btn_filter = QPushButton("Filter…")
        self.btn_filter.setToolTip("Rakit filter stack (Attribute, Endpoints, Follower) lalu klik Apply.")
        self.btn_filter.clicked.connect(self.filter_requested.emit)
        self.lbl_filters = ElidedLabel()
        self.lbl_filters.setCursor(Qt.PointingHandCursor)
        self.lbl_filters.clicked.connect(self._on_label_clicked)
        self.lbl_notes = QLabel()
        self.lbl_notes.setStyleSheet("color:#8a5a00")
        self.lbl_status = QLabel()
        self.lbl_status.setStyleSheet("font-weight:bold;color:#0b3d5e")
        lay.addWidget(self.btn_filter)
        lay.addWidget(self.lbl_filters, 1)
        lay.addWidget(self.lbl_notes)
        lay.addWidget(self.lbl_status)

        controller.active_log_changed.connect(self.refresh)
        controller.busy_changed.connect(lambda *_: self._update_enabled())
        self.refresh()

    # ---------------------------------------------------------------- status
    def _update_enabled(self) -> None:
        self.btn_filter.setEnabled(self.controller.session.has_log and not self.controller.busy)

    def _on_label_clicked(self) -> None:
        if self.btn_filter.isEnabled():
            self.filter_requested.emit()

    def refresh(self) -> None:
        s = self.controller.session
        self._update_enabled()
        if not s.has_log:
            self.lbl_filters.set_full_text("Filter: -")
            self.lbl_filters.setToolTip("")
            self.lbl_notes.setText("")
            self.lbl_notes.setToolTip("")
            self.lbl_status.setText("Belum ada log")
            return
        desc = s.filter_description()
        if desc:
            self.lbl_filters.set_full_text(f"Filter ({len(desc)}): "
                                           + "  ·  ".join(f"{i}) {d}" for i, d in enumerate(desc, 1)))
            self.lbl_filters.setToolTip("<b>Filter stack</b> (diterapkan berurutan, atas → bawah):<br>"
                                        + "<br>".join(f"{i}) {html.escape(d)}" for i, d in enumerate(desc, 1)))
        else:
            self.lbl_filters.set_full_text(NO_FILTER)
            self.lbl_filters.setToolTip("Belum ada filter. Klik Filter… untuk menambah.")
        notes = apply_notes(s)
        self.lbl_notes.setText(f"ⓘ {len(notes)} catatan" if notes else "")
        self.lbl_notes.setToolTip("<br>".join(html.escape(n) for n in notes))
        self.lbl_status.setText(f"{s.raw.filename}  ·  {s.filter_status().text()}")

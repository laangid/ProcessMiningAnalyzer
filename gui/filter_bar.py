"""Bar filter yang selalu tampil di semua tab (ala Disco).

Menampilkan isi filter stack dan ringkasan log aktif:
"X dari Y case (Z%) · N event". Seluruh angka dibaca dari LogSession.
"""

from __future__ import annotations

from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton

from .session import SessionController


class FilterBar(QFrame):
    def __init__(self, controller: SessionController, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.setObjectName("FilterBar")
        self.setStyleSheet("#FilterBar{background:#eef4f4;border:1px solid #cfdede;border-radius:4px}")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 4, 8, 4)

        self.btn_filter = QPushButton("Filter...")
        self.btn_filter.setEnabled(False)
        self.btn_filter.setToolTip("Filter tersedia di sesi berikutnya.")
        self.lbl_filters = QLabel()
        self.lbl_status = QLabel()
        self.lbl_status.setStyleSheet("font-weight:bold;color:#0b3d5e")
        lay.addWidget(self.btn_filter)
        lay.addWidget(self.lbl_filters, 1)
        lay.addWidget(self.lbl_status)

        controller.active_log_changed.connect(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        s = self.controller.session
        if not s.has_log:
            self.lbl_filters.setText("Filter: -")
            self.lbl_status.setText("Belum ada log")
            return
        desc = s.filter_description()
        self.lbl_filters.setText("Filter: " + (" → ".join(desc) if desc else "belum ada"))
        self.lbl_status.setText(f"{s.raw.filename}  ·  {s.filter_status().text()}")

"""Halaman placeholder untuk tab yang belum diimplementasikan."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from .session import SessionController

NO_LOG_TEXT = "Belum ada log. Impor file di tab Import."


class PlaceholderPage(QWidget):
    def __init__(self, title: str, note: str, controller: SessionController, parent=None):
        super().__init__(parent)
        self.title, self.note, self.controller = title, note, controller
        lay = QVBoxLayout(self)
        self.label = QLabel()
        self.label.setAlignment(Qt.AlignCenter)
        self.label.setWordWrap(True)
        self.label.setStyleSheet("color:#555;font-size:14px")
        lay.addWidget(self.label)
        controller.active_log_changed.connect(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        body = self.note if self.controller.session.has_log else NO_LOG_TEXT
        self.label.setText(f"<h2>{self.title}</h2><p>{body}</p>")

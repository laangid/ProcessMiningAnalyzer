"""Jendela utama ProcessMiningAnalyzer: kerangka navigasi ala Disco.

Tab bar:   Import · Map · Statistics · Cases · Discovery · Evaluation
Bar filter: selalu tampil di bawah tab bar (isi filter stack + ringkasan log aktif).
Status bar: indikator sibuk + teks status + waktu berjalan.

Satu SessionController (gui/session.py) menjadi sumber log untuk semua tab.
"""

from __future__ import annotations

import platform
import sys
import time

import pandas as pd
from PySide6.QtCore import QTimer
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QLabel, QMainWindow, QMessageBox, QProgressBar, QStackedWidget, QTabBar,
                               QVBoxLayout, QWidget)

import analyzer

from .cases_view import CasesView
from .filter_bar import FilterBar
from .import_view import ImportView
from .placeholder import PlaceholderPage
from .session import SessionController
from .stats_controller import StatsController
from .stats_view import StatsView

APP_NAME = "ProcessMiningAnalyzer"
NEXT_SESSION = "Bagian ini dikerjakan di sesi berikutnya."
TABS = ["Import", "Map", "Statistics", "Cases", "Discovery", "Evaluation"]


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(1280, 820)
        self.controller = SessionController(self)
        self.stats = StatsController(self.controller, self)

        # ---- tab bar + bar filter + halaman
        self.tabs = QTabBar()
        self.tabs.setExpanding(False)
        self.tabs.setStyleSheet("QTabBar::tab{padding:8px 22px;font-size:13px}")
        for name in TABS:
            self.tabs.addTab(name)
        self.filter_bar = FilterBar(self.controller)
        self.stack = QStackedWidget()
        self.pages = {}
        for name in TABS:
            page = self._build_page(name)
            self.pages[name] = page
            self.stack.addWidget(page)
        self.tabs.currentChanged.connect(self.stack.setCurrentIndex)

        central = QWidget()
        lay = QVBoxLayout(central)
        lay.addWidget(self.tabs)
        lay.addWidget(self.filter_bar)
        lay.addWidget(self.stack, 1)
        self.setCentralWidget(central)

        # ---- status bar: sibuk + waktu berjalan
        self.progress = QProgressBar()
        self.progress.setMaximumWidth(180)
        self.progress.setRange(0, 1)
        self.progress.setVisible(False)
        self.lbl_elapsed = QLabel()
        self.statusBar().addPermanentWidget(self.lbl_elapsed)
        self.statusBar().addPermanentWidget(self.progress)
        self.statusBar().showMessage("Siap. Mulai dengan mengimpor file di tab Import.")
        self._busy_msg = ""
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)
        self.controller.busy_changed.connect(self._on_busy)
        self.controller.progress.connect(lambda m: self.statusBar().showMessage(m))

        self._build_menu()

    def _build_page(self, name: str) -> QWidget:
        if name == "Import":
            self.import_view = ImportView(self.controller)
            return self.import_view
        if name == "Statistics":
            self.stats_view = StatsView(self.stats)
            return self.stats_view
        if name == "Cases":
            self.cases_view = CasesView(self.stats)
            return self.cases_view
        return PlaceholderPage(name, NEXT_SESSION, self.controller)

    # ================================================================ menu
    def _build_menu(self):
        m = self.menuBar().addMenu("&File")
        a = QAction("Buka file XES...", self)
        a.setShortcut("Ctrl+O")
        a.triggered.connect(self.open_file)
        m.addAction(a)
        m.addSeparator()
        a = QAction("Keluar", self)
        a.triggered.connect(self.close)
        m.addAction(a)
        h = self.menuBar().addMenu("&Help")
        a = QAction("About", self)
        a.triggered.connect(self.show_about)
        h.addAction(a)

    def open_file(self):
        self.tabs.setCurrentIndex(TABS.index("Import"))
        self.import_view.open_file()

    def show_about(self):
        import pm4py
        from PySide6 import __version__ as pyside_version
        QMessageBox.about(self, f"About {APP_NAME}", f"""
        <h3>{APP_NAME}</h3>
        <p>Aplikasi desktop process mining (PM4Py + PySide6).</p>
        <table cellpadding="2">
        <tr><td>Aplikasi</td><td>{analyzer.__version__}</td></tr>
        <tr><td>Python</td><td>{platform.python_version()} ({sys.platform})</td></tr>
        <tr><td>PM4Py</td><td>{pm4py.__version__}</td></tr>
        <tr><td>pandas</td><td>{pd.__version__}</td></tr>
        <tr><td>PySide6</td><td>{pyside_version}</td></tr>
        </table>""")

    # ================================================================ indikator sibuk
    def _on_busy(self, busy: bool, msg: str):
        self._busy_msg = msg
        self.statusBar().showMessage(msg)
        self.progress.setVisible(busy)
        self.progress.setRange(0, 0 if busy else 1)
        if busy:
            self._timer.start()
            self._tick()
        else:
            self._timer.stop()
            self.lbl_elapsed.setText("")

    def _tick(self):
        since = self.controller.busy_since
        if since is not None:
            s = int(time.monotonic() - since)
            self.lbl_elapsed.setText(f"Berjalan {s // 60:02d}:{s % 60:02d}")

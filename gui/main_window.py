"""Jendela utama ProcessMiningAnalyzer: kerangka navigasi ala Disco.

Tab bar:   Import · Map · Statistics · Cases · Discovery · Evaluation
Bar filter: selalu tampil di bawah tab bar (isi filter stack + ringkasan log aktif).
Status bar: indikator sibuk + teks status + waktu berjalan.

Satu SessionController (gui/session.py) menjadi sumber log untuk semua tab.
"""

from __future__ import annotations

import os
import platform
import sys
import time

import pandas as pd
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QFileDialog, QLabel, QMainWindow, QMessageBox, QProgressBar, QStackedWidget, QTabBar,
                               QVBoxLayout, QWidget)

import analyzer
from analyzer.export import EMPTY_LOG_MESSAGE, EXPORT_KINDS, default_filename, export_kind
from analyzer.formatting import fmt_int, fmt_seconds
from analyzer.stats import compute_log_stats

from .cases_view import CasesView
from .filter_bar import FilterBar
from .filter_dialog import FilterDialog
from .import_view import ImportView
from .log_profile_store import LogProfileStore
from .placeholder import PlaceholderPage
from .session import SessionController
from .stats_controller import StatsController
from .stats_view import StatsView
from .value_picker import ValueCatalogStore

APP_NAME = "ProcessMiningAnalyzer"
NEXT_SESSION = "Bagian ini dikerjakan di sesi berikutnya."
TABS = ["Import", "Map", "Statistics", "Cases", "Discovery", "Evaluation"]


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(1280, 820)
        self.controller = SessionController(self)
        self._export_dir = ""
        self.stats = StatsController(self.controller, self)
        self.value_store = ValueCatalogStore(self.controller.session, self)   # nilai untuk dialog Filter…
        self.profile_store = LogProfileStore(self.controller.session, self)   # info log untuk editor filter
        self.filter_dialog: FilterDialog | None = None

        # ---- tab bar + bar filter + halaman
        self.tabs = QTabBar()
        self.tabs.setExpanding(False)
        self.tabs.setStyleSheet("QTabBar::tab{padding:8px 22px;font-size:13px}")
        for name in TABS:
            self.tabs.addTab(name)
        self.filter_bar = FilterBar(self.controller)
        self.filter_bar.filter_requested.connect(self.open_filter_dialog)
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
        self.controller.filters_failed.connect(self._on_filters_failed)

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
            self.cases_view.export_requested.connect(self.export_csv)
            return self.cases_view
        return PlaceholderPage(name, NEXT_SESSION, self.controller)

    # ================================================================ menu
    def _build_menu(self):
        m = self.menuBar().addMenu("&File")
        a = QAction("Buka file XES...", self)
        a.setShortcut("Ctrl+O")
        a.triggered.connect(self.open_file)
        m.addAction(a)
        self.open_action = a
        em = m.addMenu("Ekspor")
        self.export_actions = []
        for kind, (_suffix, label) in EXPORT_KINDS.items():
            a = QAction(f"{label} (CSV)...", self)
            a.triggered.connect(lambda _checked=False, k=kind: self.export_csv(k))
            em.addAction(a)
            self.export_actions.append(a)
        self.controller.active_log_changed.connect(self._update_export_actions)
        self.controller.busy_changed.connect(lambda *_: self._update_export_actions())
        self._update_export_actions()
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

    # ================================================================ ekspor CSV
    def _update_export_actions(self):
        """Ekspor & Buka file nonaktif selama proses berat (impor, mapping, ekspor, Apply filter)."""
        busy = self.controller.busy
        ok = self.controller.session.has_log and not busy
        for a in self.export_actions:
            a.setEnabled(ok)
        self.open_action.setEnabled(not busy)

    def export_csv(self, kind: str):
        """Ekspor daftar case / daftar varian / log aktif (format mesin, lihat analyzer/export.py)."""
        c = self.controller
        s = c.session
        if not s.has_log:
            QMessageBox.information(self, "Ekspor CSV", "Belum ada log. Impor file di tab Import.")
            return
        if c.busy:
            QMessageBox.information(self, "Ekspor CSV", "Masih ada proses yang berjalan. Tunggu sampai selesai.")
            return
        if not len(s.active):
            QMessageBox.information(self, "Ekspor CSV", EMPTY_LOG_MESSAGE)
            return
        label = EXPORT_KINDS[kind][1]
        start_dir = self._export_dir or os.path.dirname(s.raw.path)
        path, _ = QFileDialog.getSaveFileName(self, f"Ekspor {label.lower()} ke CSV",
                                              os.path.join(start_dir, default_filename(s.raw.filename, kind)),
                                              "CSV (*.csv)")
        if not path:
            return
        self._export_dir = os.path.dirname(path)
        # Snapshot log aktif saat ini; selama ekspor Import nonaktif (status sibuk).
        rev, df, stats = s.revision, s.active, self.stats.stats
        mapped = s.mapping.resource is not None

        def job(progress):
            st = stats
            if kind != "log" and st is None:
                progress("Menghitung statistik log aktif untuk ekspor...")
                st = compute_log_stats(df, resource_mapped=mapped, revision=rev)
            try:
                return True, export_kind(kind, path, df, st, progress)
            except OSError as exc:
                return False, (f"File tidak bisa ditulis: {exc}\n\nPastikan file tidak sedang dibuka di "
                               "aplikasi lain (mis. Excel) dan folder bisa ditulisi.")

        def done(payload):
            ok, value = payload
            if not ok:
                self.statusBar().showMessage("Ekspor gagal.")
                QMessageBox.warning(self, "Ekspor gagal", value)
                return
            msg = (f"Ekspor {label.lower()} selesai: {fmt_int(value.n_rows)} baris, "
                   f"{fmt_seconds(value.seconds)} → {value.path}")
            self.statusBar().showMessage(msg)
            text = msg + ("\n\nPeringatan:\n" + "\n".join(value.warnings) if value.warnings else "")
            QMessageBox.information(self, "Ekspor CSV", text)

        def error(m):
            self.statusBar().showMessage("Ekspor gagal.")
            QMessageBox.warning(self, "Ekspor gagal", m)

        c.run_job(f"Ekspor {label.lower()} ke {path} ...", job, done, error)

    # ================================================================ filter
    def open_filter_dialog(self, filters=None, error: str | None = None) -> FilterDialog | None:
        """Buka dialog Filter… (non-blocking, modal). `filters`=None -> salinan stack aktif.

        Dipanggil juga setelah Apply gagal, dengan stack yang gagal + pesannya, supaya editan
        user tidak hilang (log aktif tetap).
        """
        c = self.controller
        if c.busy or not c.session.has_log or (self.filter_dialog is not None and self.filter_dialog.isVisible()):
            return None
        dlg = FilterDialog(c.session, self.value_store, c.session.filters if filters is None else filters,
                           error, self, profiles=self.profile_store)
        dlg.setAttribute(Qt.WA_DeleteOnClose)
        dlg.accepted.connect(lambda d=dlg: self._on_filter_dialog_accepted(d))
        dlg.finished.connect(lambda _r, d=dlg: self._forget_dialog(d))
        self.filter_dialog = dlg
        dlg.open()
        return dlg

    def _forget_dialog(self, dlg):
        if self.filter_dialog is dlg:
            self.filter_dialog = None

    def _on_filter_dialog_accepted(self, dlg: FilterDialog):
        stack = list(dlg.stack)
        if dlg.has_changes():
            self.controller.apply_filters(stack)
        else:
            self.statusBar().showMessage("Filter stack tidak berubah.")

    def _on_filters_failed(self, filters, msg: str):
        self.statusBar().showMessage("Filter gagal diterapkan. Log aktif tidak berubah.")
        # dibuka sesudah event saat ini selesai (dialog lama sudah tertutup)
        QTimer.singleShot(0, lambda: self.open_filter_dialog(filters, msg))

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

"""Jendela utama ProcessMiningAnalyzer: kerangka navigasi ala Disco.

Tab bar:   Import · Map · Statistics · Cases · Event log · Discovery · Evaluation · Perbandingan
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
from PySide6.QtCore import QStandardPaths, Qt, QTimer
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QFileDialog, QLabel, QMainWindow, QMessageBox, QProgressBar, QStackedWidget, QTabBar,
                               QVBoxLayout, QWidget)

import analyzer
from analyzer.export import EMPTY_LOG_MESSAGE, EXPORT_KINDS, default_filename, export_kind
from analyzer.filters import FilterError, load_stack, numeric_column_ranges, stack_to_json
from analyzer.formatting import fmt_bytes, fmt_int, fmt_seconds
from analyzer.model_export import MODEL_FORMATS, ModelExportError, default_model_filename, export_model
from analyzer.petri_render import RenderError
from analyzer.process_map import default_map_filename, write_map_image
from analyzer.run_history import write_csv
from analyzer.stats import compute_log_stats
from analyzer.xes_export import default_xes_filename, export_xes

from . import worker
from .cases_view import CasesView
from .event_log_view import EventLogView
from .discovery_view import DiscoveryView
from .evaluation_controller import BUSY_KIND
from .comparison_view import ComparisonView
from .evaluation_view import EvaluationView
from .filter_bar import FilterBar
from .filter_dialog import FilterDialog
from .import_view import ImportView
from .log_profile_store import LogProfileStore
from .map_controller import MapController
from .map_view import MapView
from .session import CLOSING_MSG, SessionController
from .stats_controller import StatsController
from .stats_view import StatsView
from .value_picker import ValueCatalogStore

APP_NAME = "ProcessMiningAnalyzer"
TABS = ["Import", "Map", "Statistics", "Cases", "Event log", "Discovery", "Evaluation", "Perbandingan"]
MODEL_FILE_FILTERS = {"png": "PNG (*.png)", "svg": "SVG (*.svg)", "pnml": "PNML (*.pnml)",
                      "json": "Ringkasan run JSON (*.json)"}
MODEL_MENU_ORDER = ("png", "svg", "pnml", "json")
CLOSE_EVAL_QUESTION = "Evaluasi sedang berjalan dan akan dihentikan. Tutup aplikasi?"
CLOSING_EVAL_MSG = "Menghentikan evaluasi lalu menutup…"


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(1280, 820)
        self.controller = SessionController(self)
        self._export_dir = ""
        self._closing = False        # menunggu job selesai sebelum menutup (lihat closeEvent)
        self._closing_msg = CLOSING_MSG
        self.stats = StatsController(self.controller, self)
        self.value_store = ValueCatalogStore(self.controller.session, self)   # nilai untuk dialog Filter…
        self.profile_store = LogProfileStore(self.controller.session, self)   # info log untuk editor filter
        self.numeric_store = LogProfileStore(self.controller.session, self,       # kolom numerik (Attribute rentang)
                                             compute=numeric_column_ranges)
        # dihitung di background begitu log baru dimuat, supaya biasanya sudah siap saat dialog Filter… dibuka
        self.controller.log_loaded.connect(self.profile_store.request)
        self.map_ctl = MapController(self.controller, self)   # tab Map (bukan busy)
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
        self.tabs.currentChanged.connect(lambda i: self.map_ctl.set_visible(TABS[i] == "Map"))
        self.tabs.currentChanged.connect(lambda i: self.event_log_view.set_visible(TABS[i] == "Event log"))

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
        self.controller.progress.connect(lambda m: self.statusBar().showMessage(self._closing_msg if self._closing else m))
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
        if name == "Event log":
            self.event_log_view = EventLogView(self.controller)
            self.event_log_view.export_requested.connect(self.export_csv)
            return self.event_log_view
        if name == "Discovery":
            self.discovery_view = DiscoveryView(self.controller)
            self.discovery_view.export_requested.connect(self.export_model)
            self.discovery_view.evaluation_requested.connect(
                lambda: self.tabs.setCurrentIndex(TABS.index("Evaluation")))
            return self.discovery_view
        if name == "Evaluation":
            self.evaluation_view = EvaluationView(self.controller)
            return self.evaluation_view
        if name == "Perbandingan":
            self.comparison_view = ComparisonView(self.controller)
            self.comparison_view.export_requested.connect(self.export_comparison)
            return self.comparison_view
        if name == "Map":
            self.map_view = MapView(self.map_ctl)
            self.map_view.export_requested.connect(self.export_map)
            return self.map_view
        raise ValueError(f"Tab tidak dikenal: {name}")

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
        em.addSeparator()
        self.xes_action = QAction("Log aktif (XES)...", self)
        self.xes_action.triggered.connect(self.export_xes)
        em.addAction(self.xes_action)
        self.export_actions.append(self.xes_action)
        em.addSeparator()
        mm = em.addMenu("Model")
        self.model_actions = {}
        for fmt in MODEL_MENU_ORDER:
            a = QAction(f"{MODEL_FORMATS[fmt]}...", self)
            a.triggered.connect(lambda _checked=False, f=fmt: self.export_model(f))
            mm.addAction(a)
            self.model_actions[fmt] = a
        pm_menu = em.addMenu("Process Map")
        self.map_actions = {}
        for fmt in ("png", "svg"):
            a = QAction(f"{fmt.upper()}...", self)
            a.triggered.connect(lambda _checked=False, f=fmt: self.export_map(f))
            pm_menu.addAction(a)
            self.map_actions[fmt] = a
        self.map_ctl.state_changed.connect(self._update_export_actions)
        self.controller.model_changed.connect(self._update_export_actions)
        fm = m.addMenu("Filter stack")
        self.save_stack_action = QAction("Simpan...", self)
        self.save_stack_action.triggered.connect(self.save_filter_stack)
        fm.addAction(self.save_stack_action)
        self.load_stack_action = QAction("Muat...", self)
        self.load_stack_action.triggered.connect(self.load_filter_stack)
        fm.addAction(self.load_stack_action)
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

    # ================================================================ folder dialog simpan/buka
    def _start_dir(self) -> str:
        """Folder awal dialog simpan/muat: folder terakhir yang dipakai user; kalau belum ada,
        Documents user. Bukan folder file log (data/ ada di dalam repo; hasil bisa ter-commit)."""
        if self._export_dir and os.path.isdir(self._export_dir):
            return self._export_dir
        return QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation) or os.path.expanduser("~")

    def _remember_dir(self, path: str) -> None:
        self._export_dir = os.path.dirname(path)

    def _dialog_open(self) -> bool:
        return self.filter_dialog is not None and self.filter_dialog.isVisible()

    # ================================================================ ekspor CSV
    def _update_export_actions(self):
        """Ekspor, Buka file, dan Simpan/Muat filter stack nonaktif selama proses berat (impor,
        mapping, ekspor, Apply filter). Muat juga nonaktif selama dialog Filter… terbuka."""
        busy = self.controller.busy
        has_log = self.controller.session.has_log
        ok = has_log and not busy
        for a in self.export_actions:
            a.setEnabled(ok)
        self.open_action.setEnabled(not busy)
        for a in self.map_actions.values():
            a.setEnabled(self.map_ctl.exportable is not None)
        self.save_stack_action.setEnabled(ok and bool(self.controller.session.filters))
        self.load_stack_action.setEnabled(ok and not self._dialog_open())
        m = self.controller.model
        for fmt, a in self.model_actions.items():
            a.setEnabled(m is not None and not busy and (m.svg is not None or fmt in ("pnml", "json")))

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
        path, _ = QFileDialog.getSaveFileName(self, f"Ekspor {label.lower()} ke CSV",
                                              os.path.join(self._start_dir(), default_filename(s.raw.filename, kind)),
                                              "CSV (*.csv)")
        if not path:
            return
        self._remember_dir(path)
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

    # ================================================================ ekspor perbandingan
    def export_comparison(self):
        """CSV riwayat run (format mesin, lihat analyzer/run_history.py)."""
        c = self.controller
        title = "Ekspor perbandingan"
        entries = c.history.entries
        if not entries or c.busy:
            return
        path, _ = QFileDialog.getSaveFileName(self, title, os.path.join(self._start_dir(), "perbandingan_run.csv"),
                                              "CSV (*.csv)")
        if not path:
            return
        self._remember_dir(path)

        def job(progress):
            try:
                return True, write_csv(entries, path)
            except OSError as exc:
                return False, (f"File tidak bisa ditulis: {exc}\n\nPastikan file tidak sedang dibuka di "
                               "aplikasi lain (mis. Excel) dan folder bisa ditulisi.")

        def done(payload):
            ok, value = payload
            if not ok:
                self.statusBar().showMessage("Ekspor gagal.")
                QMessageBox.warning(self, "Ekspor gagal", value)
                return
            msg = f"Ekspor perbandingan selesai: {fmt_int(value)} run → {path}"
            self.statusBar().showMessage(msg)
            QMessageBox.information(self, title, msg)

        def error(m):
            self.statusBar().showMessage("Ekspor gagal.")
            QMessageBox.warning(self, "Ekspor gagal", m)

        c.run_job(f"Ekspor perbandingan ke {path} ...", job, done, error)

    # ================================================================ ekspor XES
    def export_xes(self):
        """Ekspor log aktif ke XES (.xes.gz default / .xes) di background (analyzer/xes_export.py)."""
        c = self.controller
        s = c.session
        title = "Ekspor XES"
        if not s.has_log:
            QMessageBox.information(self, title, "Belum ada log. Impor file di tab Import.")
            return
        if c.busy:
            QMessageBox.information(self, title, "Masih ada proses yang berjalan. Tunggu sampai selesai.")
            return
        if not len(s.active):
            QMessageBox.information(self, title, EMPTY_LOG_MESSAGE)
            return
        path, selected = QFileDialog.getSaveFileName(
            self, "Ekspor log aktif ke XES", os.path.join(self._start_dir(), default_xes_filename(s.raw.filename)),
            "XES terkompresi (*.xes.gz);;XES (*.xes)")
        if not path:
            return
        if not path.lower().endswith((".xes", ".xes.gz")):
            path += ".xes" if selected.startswith("XES (") else ".xes.gz"
        self._remember_dir(path)
        # snapshot log aktif + filter stack saat ini; selama ekspor Import/Filter… nonaktif (busy)
        df, filters, source = s.active, list(s.filters), s.raw.filename

        def job(progress):
            try:
                return True, export_xes(df, path, filters=filters, source=source, progress=progress)
            except OSError as exc:
                return False, (f"File tidak bisa ditulis: {exc}\n\nPastikan folder bisa ditulisi dan file tidak "
                               "sedang dibuka aplikasi lain.")

        def done(payload):
            ok, value = payload
            if not ok:
                self.statusBar().showMessage("Ekspor XES gagal.")
                QMessageBox.warning(self, "Ekspor XES gagal", value)
                return
            msg = (f"Ekspor log aktif (XES) selesai: {fmt_int(value.n_cases)} case, {fmt_int(value.n_events)} "
                   f"event, {fmt_bytes(value.size_bytes)}, {fmt_seconds(value.seconds)}.")
            self.statusBar().showMessage(f"{msg} → {value.path}")
            text = f"{msg}\n\nFile: {value.path}"
            text += ("\n\nPeringatan:\n" + "\n".join(f"• {w}" for w in value.warnings) if value.warnings
                     else "\n\nTidak ada peringatan.")
            QMessageBox.information(self, title, text)

        def error(m):
            self.statusBar().showMessage("Ekspor XES gagal.")
            QMessageBox.warning(self, "Ekspor XES gagal", m)

        c.run_job(f"Ekspor log aktif ke XES: {path} ...", job, done, error)

    # ================================================================ simpan/muat filter stack
    def save_filter_stack(self):
        """Simpan filter stack AKTIF (yang sudah di-Apply) ke file JSON pilihan user."""
        c = self.controller
        s = c.session
        title = "Simpan filter stack"
        if c.busy or not s.has_log:
            return
        if not s.filters:
            QMessageBox.information(self, title, "Filter stack aktif kosong; tidak ada yang disimpan.")
            return
        stem = os.path.basename(s.raw.filename)
        for ext in (".gz", ".xes"):
            if stem.lower().endswith(ext):
                stem = stem[: -len(ext)]
        path, _ = QFileDialog.getSaveFileName(self, title, os.path.join(self._start_dir(), f"{stem}_filter_stack.json"),
                                              "Filter stack JSON (*.json)")
        if not path:
            return
        if not path.lower().endswith(".json"):
            path += ".json"
        self._remember_dir(path)
        try:
            with open(path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(stack_to_json(s.filters) + "\n")
        except OSError as exc:
            QMessageBox.warning(self, title, f"File tidak bisa ditulis: {exc}")
            return
        self.statusBar().showMessage(f"Filter stack ({fmt_int(len(s.filters))} filter) disimpan ke {path}")

    def load_filter_stack(self):
        """Muat filter stack dari file JSON pilihan user lalu BUKA dialog Filter… berisi stack itu
        (tidak langsung diterapkan; masalah terhadap log sekarang ditandai ⚠ dan Apply nonaktif).
        File rusak / skema salah -> pesan, log aktif dan stack tidak berubah."""
        c = self.controller
        title = "Muat filter stack"
        if not c.session.has_log:
            QMessageBox.information(self, title, "Belum ada log. Impor file di tab Import.")
            return
        if c.busy:
            QMessageBox.information(self, title, "Masih ada proses yang berjalan. Tunggu sampai selesai.")
            return
        if self._dialog_open():
            QMessageBox.information(self, title, "Tutup dialog Filter… dulu.")
            return
        path, _ = QFileDialog.getOpenFileName(self, title, self._start_dir(),
                                              "Filter stack JSON (*.json);;Semua file (*)")
        if not path:
            return
        self._remember_dir(path)
        try:
            stack = load_stack(path)
        except (FilterError, OSError, UnicodeDecodeError, ValueError, TypeError) as exc:
            QMessageBox.warning(self, title, f"File filter stack tidak bisa dimuat:\n{path}\n\n{exc}\n\n"
                                             "Log aktif dan filter stack tidak berubah.")
            return
        if self.open_filter_dialog(stack) is None:
            QMessageBox.information(self, title, "Dialog Filter… tidak bisa dibuka saat ini.")
            return
        self.statusBar().showMessage(f"Filter stack dimuat dari {os.path.basename(path)} "
                                     f"({fmt_int(len(stack))} filter). Periksa di dialog lalu tekan Apply.")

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
                           error, self, profiles=self.profile_store, numeric=self.numeric_store)
        dlg.setAttribute(Qt.WA_DeleteOnClose)
        dlg.apply_blocker = self._apply_block_reason
        dlg.accepted.connect(lambda d=dlg: self._on_filter_dialog_accepted(d))
        dlg.finished.connect(lambda _r, d=dlg: self._forget_dialog(d))
        self.filter_dialog = dlg
        dlg.open()
        self._update_export_actions()
        return dlg

    def _forget_dialog(self, dlg):
        if self.filter_dialog is dlg:
            self.filter_dialog = None
        self._update_export_actions()

    def _on_filter_dialog_accepted(self, dlg: FilterDialog):
        stack = list(dlg.stack)
        if dlg.has_changes():
            if not self.controller.apply_filters(stack) and self.controller.busy:
                # pengaman kedua (dialog biasanya sudah menahan Apply lewat apply_blocker)
                self.statusBar().showMessage("Filter tidak diterapkan: masih ada proses yang berjalan.")
                QMessageBox.information(self, "Filter", self._apply_block_reason() or "")
        else:
            self.statusBar().showMessage("Filter stack tidak berubah.")

    def _apply_block_reason(self) -> str | None:
        c = self.controller
        if c.closing:
            return CLOSING_MSG
        if c.busy:
            what = (c.busy_msg or "yang sedang berjalan").rstrip(". …")
            return (f"Tunggu proses \"{what}\" selesai sebelum menerapkan filter. Dialog tetap terbuka; "
                    "tekan Apply lagi setelah proses selesai.")
        return None

    def _on_filters_failed(self, filters, msg: str):
        self.statusBar().showMessage("Filter gagal diterapkan. Log aktif tidak berubah.")
        # dibuka sesudah event saat ini selesai (dialog lama sudah tertutup)
        QTimer.singleShot(0, lambda: self.open_filter_dialog(filters, msg))

    # ================================================================ ekspor model
    def export_model(self, fmt: str):
        """Ekspor model aktif: PNG (150 dpi) / SVG / PNML / ringkasan run JSON, di background."""
        c = self.controller
        m = c.model
        label = MODEL_FORMATS[fmt]
        title = f"Ekspor model ({label})"
        if m is None:
            QMessageBox.information(self, title, "Belum ada model. Jalankan discovery di tab Discovery.")
            return
        if c.busy:
            QMessageBox.information(self, title, "Masih ada proses yang berjalan. Tunggu sampai selesai.")
            return
        if fmt in ("png", "svg") and m.svg is None:
            QMessageBox.information(self, title, "Gambar model tidak tersedia: render gagal ("
                                    + (m.render_error or "model belum dirender")
                                    + ").\n\nPNML dan ringkasan run (JSON) tetap bisa diekspor.")
            return
        rec = m.record
        evaluation = c.evaluation.result          # hanya milik model aktif (None -> null di JSON)
        path, _ = QFileDialog.getSaveFileName(
            self, title, os.path.join(self._start_dir(), default_model_filename(rec.source_name, rec.algorithm, fmt)),
            MODEL_FILE_FILTERS[fmt])
        if not path:
            return
        ext = "." + fmt
        if not path.lower().endswith(ext):
            path += ext
        self._remember_dir(path)

        def job(_progress):
            try:
                return True, export_model(m, fmt, path, evaluation=evaluation)
            except (OSError, ModelExportError, RenderError) as exc:
                return False, f"{exc}\n\nPastikan folder bisa ditulisi dan file tidak sedang dibuka aplikasi lain."

        def done(payload):
            ok, value = payload
            if not ok:
                self.statusBar().showMessage("Ekspor model gagal.")
                QMessageBox.warning(self, "Ekspor model gagal", value)
                return
            msg = f"Ekspor model ({label}) selesai: {rec.algorithm_label}, {fmt_bytes(value)}."
            self.statusBar().showMessage(f"{msg} → {path}")
            QMessageBox.information(self, title, f"{msg}\n\nFile: {path}")

        def error(msg):
            self.statusBar().showMessage("Ekspor model gagal.")
            QMessageBox.warning(self, "Ekspor model gagal", msg)

        c.run_job(f"Ekspor model ({label}) ke {path} ...", job, done, error)

    # ================================================================ ekspor Process Map
    def export_map(self, fmt: str):
        """Ekspor peta yang sedang tampil (PNG 150 dpi / SVG) di background."""
        c = self.controller
        title = f"Ekspor Process Map ({fmt.upper()})"
        shown = self.map_ctl.exportable
        if shown is None:
            QMessageBox.information(self, title, "Masih ada proses yang berjalan. Tunggu sampai selesai." if c.busy
                                    else "Belum ada peta untuk diekspor. Buka tab Map dan tunggu peta tampil.")
            return
        name = default_map_filename(c.session.raw.filename, shown.metric, self.map_ctl.activities_pct / 100,
                                    shown.paths_pct / 100, fmt)
        path, _ = QFileDialog.getSaveFileName(self, title, os.path.join(self._start_dir(), name),
                                              MODEL_FILE_FILTERS[fmt])
        if not path:
            return
        if not path.lower().endswith("." + fmt):
            path += "." + fmt
        self._remember_dir(path)

        def job(_progress):
            try:
                return True, write_map_image(shown.dot, shown.svg, fmt, path)
            except (OSError, RenderError) as exc:
                return False, f"{exc}\n\nPastikan folder bisa ditulisi dan file tidak sedang dibuka aplikasi lain."

        def done(payload):
            ok, value = payload
            if not ok:
                self.statusBar().showMessage("Ekspor Process Map gagal.")
                QMessageBox.warning(self, "Ekspor Process Map gagal", value)
                return
            msg = f"{title} selesai: {fmt_bytes(value)}."
            self.statusBar().showMessage(f"{msg} → {path}")
            QMessageBox.information(self, title, f"{msg}\n\nFile: {path}")

        def error(msg):
            self.statusBar().showMessage("Ekspor Process Map gagal.")
            QMessageBox.warning(self, "Ekspor Process Map gagal", msg)

        c.run_job(f"{title} ke {path} ...", job, done, error)

    # ================================================================ penutupan aplikasi
    def closeEvent(self, event):
        """Tutup saat idle -> langsung. Saat proses berat berjalan -> konfirmasi, lalu jendela tetap
        terlihat (UI nonaktif, status menunggu) dan tertutup sendiri setelah semua job selesai.
        Klik tutup berikutnya selama menunggu diabaikan (tanpa dialog kedua).
        Saat evaluasi: konfirmasi khusus -> proses anak dihentikan -> jalur yang sama (cepat)."""
        if self._closing:
            if worker.is_idle():
                event.accept()
            else:
                event.ignore()
            return
        c = self.controller
        if not c.busy and worker.is_idle():
            event.accept()
            return
        if c.busy and c.busy_kind == BUSY_KIND:
            ans = QMessageBox.question(self, "Tutup aplikasi", CLOSE_EVAL_QUESTION,
                                       QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if ans != QMessageBox.Yes:
                event.ignore()
                return
            # evaluasi bisa saja selesai selama dialog terbuka: stop() lalu tidak berbuat apa-apa
            if c.evaluation.stop():
                self._closing_msg = CLOSING_EVAL_MSG
        elif c.busy:
            what = (c.busy_msg or "Proses").rstrip(". …")
            ans = QMessageBox.question(
                self, "Tutup aplikasi",
                f"Proses masih berjalan:\n{what}\n\nAplikasi akan menunggu proses ini selesai lalu tertutup "
                "sendiri (hasilnya tidak ditampilkan). Tutup setelah proses selesai?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if ans != QMessageBox.Yes:
                event.ignore()
                return
        event.ignore()
        self._begin_closing()

    def _begin_closing(self):
        self._closing = True
        self.controller.begin_closing()
        if self.filter_dialog is not None:
            self.filter_dialog.reject()
        self.centralWidget().setEnabled(False)
        self.menuBar().setEnabled(False)
        self.statusBar().showMessage(self._closing_msg)
        worker.tracker.idle.connect(self._on_worker_idle)
        if worker.is_idle():
            self._on_worker_idle()

    def _on_worker_idle(self):
        if self._closing:
            QTimer.singleShot(0, self.close)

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
        if self._closing:
            msg = self._closing_msg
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

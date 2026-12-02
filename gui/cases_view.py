"""Tab Cases ala Disco: varian → daftar case → detail case (trace).

Tiga panel (QSplitter horizontal):
  kiri   : "Complete log" + daftar varian (nomor, jumlah case, %, panjang trace)
  tengah : daftar case untuk pilihan di kiri + kotak cari case ID
  kanan  : detail case: atribut case (case:*) di atas, tabel event di bawah
Semua data diambil dari StatsController (hasil analyzer.stats yang sama dengan
Statistics view); tidak ada hitungan terpisah. Saat log aktif berubah, tampilan
langsung berganti ke "Menghitung…" dan semua pilihan direset.
"""

from __future__ import annotations

import pandas as pd
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton, QSplitter, QStackedWidget,
                               QVBoxLayout, QWidget)

from analyzer.formatting import fmt_days, fmt_int
from analyzer.loader import ACT_COL, RES_COL, TIME_COL
from analyzer.stats import case_attributes, event_columns

from .placeholder import NO_LOG_TEXT
from .stats_controller import StatsController, zero_case_text
from .table_model import FrameTableModel, fit_columns, make_table_view, reset_sort

COMPUTING = "Menghitung…"
NO_CASE_ATTRS = "Log ini tidak punya atribut level case (case:*) selain case ID."
PICK_CASE = "Pilih case di daftar tengah untuk melihat trace-nya."
EVENT_HEADERS = {ACT_COL: "Activity", TIME_COL: "Timestamp (UTC)", RES_COL: "Resource"}

VARIANT_COLUMNS = [("variant", "Varian", "int"), ("n_cases", "Case", "int"), ("pct_cases", "% case", "pct"),
                   ("n_events", "Event/case", "int"), ("activities", "Urutan aktivitas", "seq")]
CASE_COLUMNS = [("case_id", "Case ID", "text"), ("variant", "Varian", "int"), ("n_events", "Event", "int"),
                ("start", "Mulai (UTC)", "ts"), ("end", "Selesai (UTC)", "ts"),
                ("duration_days", "Durasi (hari)", "days")]


def _title(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setWordWrap(True)
    return lbl


def _message(text: str = "") -> QLabel:
    lbl = QLabel(text)
    lbl.setAlignment(Qt.AlignCenter)
    lbl.setWordWrap(True)
    lbl.setStyleSheet("color:#555")
    return lbl


class CasesView(QWidget):
    export_requested = Signal(str)   # "cases" | "variants" | "log" (ditangani MainWindow)

    def __init__(self, stats: StatsController, parent=None):
        super().__init__(parent)
        self.sc = stats
        self._variant: int | None = None
        lay = QVBoxLayout(self)

        self.outer = QStackedWidget()
        self.msg = _message()
        self.msg.setStyleSheet("color:#555;font-size:14px")
        self.outer.addWidget(self.msg)
        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        self.outer.addWidget(split)
        lay.addWidget(self.outer, 1)

        # ---- kiri: Complete log + varian
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        self.btn_complete = QPushButton("Complete log")
        self.btn_complete.setCheckable(True)
        self.btn_complete.setStyleSheet("QPushButton{text-align:left;padding:6px}"
                                        "QPushButton:checked{background:#0b5e57;color:white;border-radius:3px}")
        self.btn_complete.clicked.connect(self._select_complete)
        self.lbl_variants = _title("<b>Varian</b>")
        self.variant_model = FrameTableModel(VARIANT_COLUMNS)
        self.variant_view = make_table_view(self.variant_model)
        self.variant_view.selectionModel().currentRowChanged.connect(self._on_variant_row)
        ll.addWidget(self.btn_complete)
        ll.addWidget(self.lbl_variants)
        ll.addWidget(self.variant_view, 1)
        split.addWidget(left)

        # ---- tengah: daftar case
        mid = QWidget()
        ml = QVBoxLayout(mid)
        ml.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        self.lbl_cases = _title("")
        top.addWidget(self.lbl_cases, 1)
        self.btn_export = QPushButton("Ekspor CSV ▾")
        menu = QMenu(self.btn_export)
        for kind, label in (("cases", "Daftar case..."), ("variants", "Daftar varian..."),
                            ("log", "Log aktif...")):
            menu.addAction(label, lambda k=kind: self.export_requested.emit(k))
        self.btn_export.setMenu(menu)
        self.btn_export.setToolTip("Ekspor seluruh daftar case, daftar varian, atau log aktif (bukan hanya "
                                   "hasil pencarian/varian yang dipilih).")
        top.addWidget(self.btn_export)
        ml.addLayout(top)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Cari case ID...")
        self.search.setClearButtonEnabled(True)
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(200)
        self._search_timer.timeout.connect(self._fill_cases)
        self.search.textChanged.connect(lambda _t: self._search_timer.start())
        ml.addWidget(self.search)
        self.case_model = FrameTableModel(CASE_COLUMNS)
        self.case_view = make_table_view(self.case_model)
        self.case_view.selectionModel().currentRowChanged.connect(self._on_case_row)
        ml.addWidget(self.case_view, 1)
        split.addWidget(mid)

        # ---- kanan: detail case
        right = QSplitter(Qt.Vertical)
        right.setChildrenCollapsible(False)
        attr_box = QWidget()
        al = QVBoxLayout(attr_box)
        al.setContentsMargins(0, 0, 0, 0)
        self.lbl_case = _title(PICK_CASE)
        al.addWidget(self.lbl_case)
        al.addWidget(QLabel("<b>Atribut case</b>"))
        self.attr_stack = QStackedWidget()
        self.attr_model = FrameTableModel([("attribute", "Atribut", "text"), ("value", "Nilai", "auto")])
        self.attr_view = make_table_view(self.attr_model, sortable=False)
        self.attr_msg = _message()
        self.attr_stack.addWidget(self.attr_view)
        self.attr_stack.addWidget(self.attr_msg)
        al.addWidget(self.attr_stack, 1)
        right.addWidget(attr_box)
        ev_box = QWidget()
        el = QVBoxLayout(ev_box)
        el.setContentsMargins(0, 0, 0, 0)
        self.lbl_events = QLabel("<b>Event</b>")
        el.addWidget(self.lbl_events)
        self.event_model = FrameTableModel([])
        self.event_view = make_table_view(self.event_model)
        el.addWidget(self.event_view, 1)
        right.addWidget(ev_box)
        right.setSizes([170, 450])
        split.addWidget(right)
        split.setSizes([330, 450, 520])

        stats.pending.connect(lambda _rev: self.refresh())
        stats.ready.connect(lambda _rev: self.refresh())
        stats.failed.connect(lambda _rev, _msg: self.refresh())
        stats.controller.busy_changed.connect(lambda *_: self._update_export_enabled())
        self.refresh()

    # ================================================================ status log
    def refresh(self) -> None:
        sc = self.sc
        self._reset()
        if not sc.session.has_log:
            self._message(NO_LOG_TEXT)
        elif sc.stats is None:
            self._message("Statistik gagal dihitung:\n" + sc.last_error.splitlines()[0] if sc.last_error
                          else COMPUTING)
        elif sc.stats.glob.n_cases == 0:
            self._message(zero_case_text(sc.session))
        else:
            self._fill(sc.stats)
            self.outer.setCurrentIndex(1)
        self._update_export_enabled()

    def _update_export_enabled(self) -> None:
        # 0 case: tombol tetap aktif; MainWindow.export_csv menampilkan pesan tanpa menulis file.
        self.btn_export.setEnabled(self.sc.stats is not None and not self.sc.controller.busy)

    def _message(self, text: str) -> None:
        self.msg.setText(text)
        self.outer.setCurrentIndex(0)

    def _reset(self) -> None:
        """Pilihan, pencarian, dan semua tabel dikosongkan (dipanggil setiap log aktif berubah)."""
        self._variant = None
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self._search_timer.stop()
        self.variant_model.clear()
        self.case_model.clear()
        self.btn_complete.setChecked(True)
        self._clear_detail()

    def _fill(self, st) -> None:
        n = st.glob.n_cases
        self.btn_complete.setText(f"Complete log  ·  {fmt_int(n)} case, {fmt_int(st.glob.n_events)} event")
        self.lbl_variants.setText(f"<b>Varian</b> ({fmt_int(len(st.variants))})")
        self.variant_model.set_frame(st.variants)
        reset_sort(self.variant_view)
        fit_columns(self.variant_view, 260)
        self._fill_cases()
        fit_columns(self.case_view)

    # ================================================================ varian
    def _select_complete(self) -> None:
        self.btn_complete.setChecked(True)
        self.variant_view.selectionModel().clearSelection()
        self.variant_view.setCurrentIndex(self.variant_model.index(-1, -1))
        self._set_variant(None)

    def _on_variant_row(self, current, _previous) -> None:
        rec = self.variant_model.row_record(current.row()) if current.isValid() else None
        if rec is None:
            return
        self.btn_complete.setChecked(False)
        self._set_variant(int(rec["variant"]))

    def _set_variant(self, variant: int | None) -> None:
        if variant == self._variant and self.case_model.rowCount():
            return
        self._variant = variant
        self._fill_cases()
        self._clear_detail()

    # ================================================================ daftar case
    def _fill_cases(self) -> None:
        st = self.sc.stats
        if st is None:
            return
        cases = st.cases_of_variant(self._variant)
        total = len(cases)
        text = self.search.text().strip()
        if text:
            cases = cases[cases["case_id"].astype(str).str.contains(text, case=False, regex=False)]
        scope = "Complete log" if self._variant is None else f"Varian {fmt_int(self._variant)}"
        shown = (f"{fmt_int(len(cases))} dari {fmt_int(total)} case cocok dengan \"{text}\""
                 if text else f"{fmt_int(total)} case")
        self.lbl_cases.setText(f"<b>Case: {scope}</b> · {shown}")
        header = self.case_view.horizontalHeader()
        section, order = header.sortIndicatorSection(), header.sortIndicatorOrder()
        self.case_model.set_frame(cases)
        if 0 <= section < self.case_model.columnCount():
            self.case_model.sort(section, order)

    # ================================================================ detail case
    def _clear_detail(self) -> None:
        self.lbl_case.setText(PICK_CASE)
        self.attr_model.clear()
        self.attr_msg.setText("")
        self.attr_stack.setCurrentWidget(self.attr_msg)
        self.event_model.set_frame(pd.DataFrame(), [])
        self.lbl_events.setText("<b>Event</b>")

    def _on_case_row(self, current, _previous) -> None:
        st = self.sc.stats
        rec = self.case_model.row_record(current.row()) if current.isValid() else None
        if st is None or rec is None:
            return
        case_id = rec["case_id"]
        trace = st.trace(case_id)
        self.lbl_case.setText(f"<b>Case {case_id}</b> · varian {fmt_int(rec['variant'])} · "
                              f"{fmt_int(rec['n_events'])} event · durasi {fmt_days(rec['duration_days'])}")
        attrs = case_attributes(trace)
        if attrs.empty:
            self.attr_model.clear()
            self.attr_msg.setText(NO_CASE_ATTRS)
            self.attr_stack.setCurrentWidget(self.attr_msg)
        else:
            self.attr_model.set_frame(attrs)
            fit_columns(self.attr_view)
            self.attr_stack.setCurrentWidget(self.attr_view)
        cols = event_columns(trace)
        spec = [(c, EVENT_HEADERS.get(c, c), "ts" if c == TIME_COL else ("text" if c in EVENT_HEADERS else "auto"))
                for c in cols]
        self.event_model.set_frame(trace[cols], spec)
        reset_sort(self.event_view)
        fit_columns(self.event_view, 300)
        self.lbl_events.setText(f"<b>Event</b> ({fmt_int(len(trace))}, urutan trace)")

"""Halaman Evaluation: soundness + 4 metrik PM4Py atas model aktif, hasil bertahap.

Dua kolom (splitter): kiri label model → batas waktu + Evaluasi / Hentikan → tabel 5 baris
(urutan tampilan instruksi, bukan urutan eksekusi) → ringkasan → diagnostik soundness;
kanan GraphViewer model aktif. State dibaca dari `controller.evaluation`.
"""

from __future__ import annotations

import html
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QFrame, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
                               QPushButton, QScrollArea, QSpinBox, QSplitter, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)

from analyzer.evaluation import (DEFAULT_METRICS, DEFAULT_TIMEOUT_S, DISPLAY_ORDER, NA, OK, RUNNING,
                                 translate_soundness)
from analyzer.formatting import fmt_dec, fmt_int, fmt_ts_utc

from .discovery_view import BUSY_TEXT, NO_LOG_TEXT, show_model, stack_lines, zoom_toolbar
from .evaluation_controller import summary_text
from .graph_viewer import GraphViewer
from .session import SessionController

NO_MODEL_TEXT = "Belum ada model. Jalankan Alpha, Heuristics, atau Inductive Miner di tab Discovery."
ZERO_CASE_TEXT = "Log aktif berisi 0 case; evaluasi tidak bisa dijalankan. Ubah filter stack (Filter…)."
STOPS_AT_FIRST = "PM4Py berhenti pada pemeriksaan pertama yang gagal."
APP_LABEL = "dari aplikasi, bukan PM4Py"
COLUMNS = ("Dimensi", "Fungsi PM4Py", "Hasil", "Waktu hitung", "Keterangan")
COL_DIM, COL_FN, COL_VALUE, COL_TIME, COL_NOTE = range(5)
COL_WIDTHS = (96, 178, 92, 82)        # Keterangan mengisi sisa lebar (word wrap)
LEFT_WIDTH = 580
SPECS = {s.key: s for s in DEFAULT_METRICS}


def seconds_text(x, nd: int = 2) -> str:
    return "-" if x is None else f"{fmt_dec(x, nd)} detik"


def row_texts(m, elapsed: float | None = None) -> tuple:
    """(Hasil, Waktu hitung, Keterangan) untuk satu MetricResult (None = belum dievaluasi)."""
    if m is None:
        return "-", "-", ""
    if m.status == RUNNING:
        return f"menghitung… {int(elapsed or 0)} detik", "-", ""
    if m.status == NA:
        return "N/A", seconds_text(m.seconds), f"N/A — {m.error}"
    if m.status != OK:
        return "menunggu", "-", ""
    note = ""
    if m.key == "soundness":
        value = m.label
        if m.diagnostics:
            note = "lihat diagnostik di bawah"
    else:
        value = fmt_dec(m.value, 4)
    if m.key == "fitness" and m.details:
        parts = []
        avg, pct = m.details.get("average_trace_fitness"), m.details.get("percentage_of_fitting_traces")
        if avg is not None:
            parts.append(f"rata-rata trace {fmt_dec(avg, 4)}")
        if pct is not None:
            parts.append(f"{fmt_dec(pct, 2)}% trace fit")
        note = " · ".join(parts)
    return value, seconds_text(m.seconds), note


def diagnostics_html(m, counts) -> str:
    """Panel diagnostik soundness; "" selama soundness belum berstatus akhir."""
    if m is None or m.status not in (OK, NA):
        return ""
    e = html.escape
    out = []
    if m.diagnostics:
        out.append("<b>Pesan PM4Py:</b><ol style='margin-top:2px;margin-bottom:2px'>")
        for msg in m.diagnostics:
            tr = translate_soundness(msg)
            extra = f"<br><span style='color:#555'>{e(tr, quote=False)}</span>" if tr else ""
            out.append(f"<li>{e(msg, quote=False)}{extra}</li>")
        out.append(f"</ol><i>{STOPS_AT_FIRST}</i>")
    elif m.status == NA:
        out.append(f"Tidak ada diagnostik dari PM4Py (soundness N/A — {e(m.error)}).")
    else:
        out.append("PM4Py tidak mengembalikan pesan diagnostik.")
    if counts is not None:
        out.append(f"<br><b>Info struktur ({APP_LABEL}):</b> transition tanpa arc masuk: "
                   f"{fmt_int(counts.transitions_without_input)} · tanpa arc keluar: "
                   f"{fmt_int(counts.transitions_without_output)}")
    for w in m.warnings:
        out.append(f"<br><span style='color:#777;font-size:11px'>Catatan: {e(w['category'])} — "
                   f"{e(w['message'], quote=False)}</span>")
    return "".join(out)


class _MetricTable(QTableWidget):
    """5 baris statis (bukan tabel data besar); tinggi mengikuti isi, tanpa scrollbar vertikal."""

    def __init__(self):
        super().__init__(len(DISPLAY_ORDER), len(COLUMNS))
        self.setHorizontalHeaderLabels(COLUMNS)
        self.verticalHeader().setVisible(False)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setSelectionMode(QAbstractItemView.NoSelection)
        self.setFocusPolicy(Qt.NoFocus)
        self.setWordWrap(True)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        header = self.horizontalHeader()
        header.setMinimumSectionSize(60)
        for col, width in enumerate(COL_WIDTHS):
            self.setColumnWidth(col, width)
        header.setSectionResizeMode(COL_NOTE, QHeaderView.Stretch)
        for row, key in enumerate(DISPLAY_ORDER):
            spec = SPECS[key]
            for col in range(len(COLUMNS)):
                self.setItem(row, col, QTableWidgetItem())
            self.item(row, COL_DIM).setText(spec.dimension)
            self.item(row, COL_FN).setText(spec.function.removeprefix("pm4py."))
            self.item(row, COL_FN).setToolTip(spec.function)

    def set_row(self, key: str, texts: tuple) -> None:
        row = DISPLAY_ORDER.index(key)
        for col, text in zip((COL_VALUE, COL_TIME, COL_NOTE), texts):
            item = self.item(row, col)
            item.setText(text)
            item.setToolTip(text)
        self.fit_height()

    def text(self, key: str, col: int) -> str:
        return self.item(DISPLAY_ORDER.index(key), col).text()

    def fit_height(self) -> None:
        self.resizeRowsToContents()
        rows = sum(self.rowHeight(r) for r in range(self.rowCount()))
        bar = self.horizontalScrollBar()
        extra = bar.sizeHint().height() if bar.maximum() > 0 else 0
        self.setFixedHeight(rows + self.horizontalHeader().sizeHint().height() + 2 * self.frameWidth() + extra)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_height()


class EvaluationView(QWidget):
    def __init__(self, controller: SessionController, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.evaluation = controller.evaluation

        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(6, 6, 6, 6)

        def label(color: str | None = None) -> QLabel:
            w = QLabel()
            w.setWordWrap(True)
            w.setMinimumWidth(120)
            w.setTextInteractionFlags(Qt.TextSelectableByMouse)
            if color:
                w.setStyleSheet(f"color:{color}")
            return w

        self.lbl_model = label()
        ll.addWidget(self.lbl_model)

        row = QHBoxLayout()
        row.addWidget(QLabel("Batas waktu per fungsi:"))
        self.spin_timeout = QSpinBox()
        self.spin_timeout.setRange(10, 3600)
        self.spin_timeout.setValue(DEFAULT_TIMEOUT_S)
        self.spin_timeout.setSuffix(" detik")
        self.chk_no_limit = QCheckBox("Tanpa batas")
        self.chk_no_limit.toggled.connect(lambda *_: self.update_enabled())
        row.addWidget(self.spin_timeout)
        row.addWidget(self.chk_no_limit)
        row.addStretch(1)
        ll.addLayout(row)

        row = QHBoxLayout()
        self.btn_run = QPushButton("Evaluasi model")
        self.btn_run.clicked.connect(lambda _c=False: self.evaluation.start(self.timeout_value()))
        self.btn_stop = QPushButton("Hentikan evaluasi")
        self.btn_stop.clicked.connect(lambda _c=False: self.evaluation.stop())
        row.addWidget(self.btn_run)
        row.addWidget(self.btn_stop)
        row.addStretch(1)
        ll.addLayout(row)

        self.lbl_disabled = label("#8a5a00")
        ll.addWidget(self.lbl_disabled)
        self.lbl_message = label()
        ll.addWidget(self.lbl_message)

        self.table = _MetricTable()
        ll.addWidget(self.table)
        self.lbl_summary = label()
        ll.addWidget(self.lbl_summary)

        self.box_diag = QGroupBox("Diagnostik soundness")
        dl = QVBoxLayout(self.box_diag)
        self.lbl_diag = label()
        self.lbl_diag.setTextFormat(Qt.RichText)
        dl.addWidget(self.lbl_diag)
        ll.addWidget(self.box_diag)
        ll.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidget(left)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setMinimumWidth(320)
        self.scroll = scroll

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        self.viewer = GraphViewer()
        bar, _buttons = zoom_toolbar(self.viewer)
        rl.addLayout(bar)
        rl.addWidget(self.viewer, 1)

        self.splitter = QSplitter(Qt.Horizontal)
        self.splitter.addWidget(scroll)
        self.splitter.addWidget(right)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([LEFT_WIDTH, 800])
        self.splitter.setCollapsible(1, False)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.splitter)

        self._timer = QTimer(self)              # "menghitung… n detik"
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)

        controller.active_log_changed.connect(self.refresh)
        controller.busy_changed.connect(lambda *_: self.update_enabled())
        controller.model_changed.connect(self.refresh_model)
        self.evaluation.changed.connect(self.refresh)
        self.evaluation.metric_changed.connect(self.refresh_metric)
        self.refresh_model()

    # ---------------------------------------------------------------- kontrol
    def timeout_value(self) -> float | None:
        return None if self.chk_no_limit.isChecked() else self.spin_timeout.value()

    def disabled_reason(self) -> str:
        c = self.controller
        if not c.session.has_log:
            return NO_LOG_TEXT
        if self.evaluation.running:
            return ""
        if c.busy:
            return BUSY_TEXT
        if c.active_case_count() == 0:
            return ZERO_CASE_TEXT
        if c.model is None:
            return NO_MODEL_TEXT
        return ""

    def update_enabled(self) -> None:
        e = self.evaluation
        reason = self.disabled_reason()
        self.btn_run.setEnabled(not reason and not e.running)
        self.btn_stop.setEnabled(e.running and not e.stopping)
        self.chk_no_limit.setEnabled(not e.running)
        self.spin_timeout.setEnabled(not e.running and not self.chk_no_limit.isChecked())
        self.lbl_disabled.setText(reason)
        self.lbl_disabled.setVisible(bool(reason))

    # ---------------------------------------------------------------- isi
    def refresh_model(self) -> None:
        c = self.controller
        m = c.model
        if m is None:
            self.lbl_model.setText("<b>Model:</b> belum ada")
            self.lbl_model.setToolTip("")
        else:
            rec = m.record
            lines = stack_lines(rec.filter_stack)
            flt = f"{fmt_int(len(lines))} filter" if lines else "tanpa filter"
            self.lbl_model.setText(
                f"<b>{html.escape(rec.algorithm_label)}</b> ({html.escape(rec.params_text())})<br>"
                f"{html.escape(rec.source_name or '-')} · {fmt_int(rec.cases)} case · {fmt_int(rec.events)} event "
                f"· Filter stack: {flt}<br>Run discovery: {fmt_ts_utc(rec.started_at)}")
            self.lbl_model.setToolTip("<br>".join(f"{i}) {html.escape(t)}" for i, t in enumerate(lines, 1)))
        show_model(self.viewer, c)
        self.refresh()

    def _elapsed(self, key: str) -> float | None:
        t = self.evaluation.started.get(key)
        return None if t is None else time.monotonic() - t

    def refresh_metric(self, key: str) -> None:
        if key not in DISPLAY_ORDER:
            return
        self.table.set_row(key, row_texts(self.evaluation.rows.get(key), self._elapsed(key)))
        if key == "soundness":
            self._refresh_diagnostics()

    def _refresh_diagnostics(self) -> None:
        m = self.controller.model
        text = diagnostics_html(self.evaluation.rows.get("soundness"), m.record.counts if m else None)
        self.lbl_diag.setText(text)
        self.box_diag.setVisible(bool(text))

    def refresh(self) -> None:
        e = self.evaluation
        for key in DISPLAY_ORDER:
            self.table.set_row(key, row_texts(e.rows.get(key), self._elapsed(key)))
        self._refresh_diagnostics()
        if e.running:
            summary = "Menghentikan evaluasi…" if e.stopping else "Evaluasi berjalan…"
        elif e.result is not None:
            limit = "tanpa batas" if e.result.timeout_s is None else f"{fmt_int(e.result.timeout_s)} detik per fungsi"
            summary = (f"{summary_text(e.result)} · total {seconds_text(e.result.total_wall_seconds, 1)}"
                       f" · batas waktu {limit}")
        else:
            summary = ""
        self.lbl_summary.setText(summary)
        self.lbl_summary.setVisible(bool(summary))
        self.lbl_message.setText(e.message)
        self.lbl_message.setStyleSheet("color:#a40000" if e.failed else "color:#8a5a00")
        self.lbl_message.setVisible(bool(e.message))
        if e.running:
            self._timer.start()
        else:
            self._timer.stop()
        self.update_enabled()

    def _tick(self) -> None:
        for key, m in list(self.evaluation.rows.items()):
            if m.status == RUNNING:
                self.refresh_metric(key)

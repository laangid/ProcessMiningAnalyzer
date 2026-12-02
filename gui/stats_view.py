"""Tab Statistics ala Disco: navigasi kiri Global · Activity · Resource · Attribute, tanpa chart.

Semua angka dibaca dari StatsController (statistik log aktif per revision). Saat log
aktif berubah, halaman langsung berganti ke "Menghitung…" sehingga angka revision lama
tidak pernah tampil bersama log baru.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QLabel, QListWidget, QStackedWidget, QVBoxLayout,
                               QWidget)

from analyzer.formatting import fmt_int, fmt_seconds
from analyzer.mapping import user_columns
from analyzer.stats import MAX_ATTRIBUTE_VALUES, Unavailable, ValueStats, global_rows

from .placeholder import NO_LOG_TEXT
from .stats_controller import StatsController, zero_case_text
from .table_model import FrameTableModel, fit_columns, make_table_view, reset_sort

SECTIONS = ["Global", "Activity", "Resource", "Attribute"]
COMPUTING = "Menghitung…"
MULTI_NOTE = ("Satu case dapat memuat beberapa {what}, sehingga total % case bisa lebih dari 100%.")


def freq_columns(value_header: str) -> list:
    return [("value", value_header, "value"), ("n_events", "Frekuensi event", "int"),
            ("pct_events", "% event", "pct"), ("n_cases", "Jumlah case", "int"), ("pct_cases", "% case", "pct")]


def _message_label() -> QLabel:
    lbl = QLabel()
    lbl.setAlignment(Qt.AlignCenter)
    lbl.setWordWrap(True)
    lbl.setStyleSheet("color:#555;font-size:14px")
    return lbl


def _note_label(text: str = "") -> QLabel:
    lbl = QLabel(text)
    lbl.setWordWrap(True)
    lbl.setStyleSheet("color:#666")
    return lbl


class _FreqPage(QWidget):
    """Judul + catatan + tabel frekuensi (dipakai Activity dan Resource)."""

    def __init__(self, title: str, value_header: str, what: str):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.title = QLabel(f"<b>{title}</b>")
        self.info = _note_label()
        self.note = _note_label(MULTI_NOTE.format(what=what))
        self.model = FrameTableModel(freq_columns(value_header))
        self.view = make_table_view(self.model)
        self.view.setToolTip(MULTI_NOTE.format(what=what))
        self.inner = QStackedWidget()
        self.msg = _message_label()
        self.inner.addWidget(self.view)
        self.inner.addWidget(self.msg)
        lay.addWidget(self.title)
        lay.addWidget(self.info)
        lay.addWidget(self.inner, 1)
        lay.addWidget(self.note)

    def show_values(self, vs: ValueStats, info: str = "") -> None:
        self.info.setText(info)
        self.model.set_frame(vs.table)
        reset_sort(self.view)
        fit_columns(self.view)
        self.inner.setCurrentWidget(self.view)
        self.note.setVisible(True)

    def show_message(self, text: str) -> None:
        self.info.setText("")
        self.model.clear()
        self.msg.setText(text)
        self.inner.setCurrentWidget(self.msg)
        self.note.setVisible(False)


class StatsView(QWidget):
    def __init__(self, stats: StatsController, parent=None):
        super().__init__(parent)
        self.sc = stats
        lay = QHBoxLayout(self)

        self.nav = QListWidget()
        self.nav.addItems(SECTIONS)
        self.nav.setFixedWidth(150)
        self.nav.setStyleSheet("QListWidget{font-size:13px} QListWidget::item{padding:6px}")
        lay.addWidget(self.nav)

        # Halaman kanan: [0] pesan (belum ada log / menghitung / gagal), [1] konten per bagian
        self.outer = QStackedWidget()
        self.msg = _message_label()
        self.outer.addWidget(self.msg)
        self.pages = QStackedWidget()
        self.outer.addWidget(self.pages)
        lay.addWidget(self.outer, 1)

        # ---- Global
        gp = QWidget()
        gl = QVBoxLayout(gp)
        gl.setContentsMargins(0, 0, 0, 0)
        gl.addWidget(QLabel("<b>Global</b>"))
        self.global_model = FrameTableModel([("label", "Metrik", "text"), ("value", "Nilai", "text")])
        self.global_view = make_table_view(self.global_model, sortable=False)
        self.global_view.setMaximumWidth(560)
        gl.addWidget(self.global_view, 1)
        gl.addWidget(_note_label("Durasi case = timestamp event terakhir − pertama tiap case di log aktif, "
                                 "dalam hari. Timestamp dalam UTC."))
        self.global_info = _note_label()
        gl.addWidget(self.global_info)
        self.pages.addWidget(gp)

        # ---- Activity, Resource
        self.act_page = _FreqPage("Activity", "Aktivitas", "aktivitas")
        self.res_page = _FreqPage("Resource", "Resource", "resource")
        self.pages.addWidget(self.act_page)
        self.pages.addWidget(self.res_page)

        # ---- Attribute
        ap = QWidget()
        al = QVBoxLayout(ap)
        al.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        row.addWidget(QLabel("<b>Attribute</b>"))
        row.addSpacing(12)
        row.addWidget(QLabel("Atribut:"))
        self.attr_combo = QComboBox()
        self.attr_combo.setMinimumWidth(260)
        self.attr_combo.currentIndexChanged.connect(self._on_attr_selected)
        row.addWidget(self.attr_combo)
        row.addStretch(1)
        al.addLayout(row)
        self.attr_page = _FreqPage("", "Nilai", "nilai")
        self.attr_page.title.setVisible(False)
        al.addWidget(self.attr_page, 1)
        self.pages.addWidget(ap)

        self.nav.currentRowChanged.connect(self._on_section)
        self.nav.setCurrentRow(0)

        stats.pending.connect(lambda _rev: self.refresh())
        stats.ready.connect(lambda _rev: self.refresh())
        stats.failed.connect(lambda _rev, _msg: self.refresh())
        stats.attribute_ready.connect(self._on_attr_ready)
        stats.attribute_failed.connect(self._on_attr_failed)
        self.refresh()

    # ================================================================ alur
    def _on_section(self, row: int) -> None:
        self.pages.setCurrentIndex(max(row, 0))
        if SECTIONS[max(row, 0)] == "Attribute":
            self._request_attr()

    def refresh(self) -> None:
        sc = self.sc
        if not sc.session.has_log:
            self._show_message(NO_LOG_TEXT)
            return
        st = sc.stats
        if st is None:
            if sc.last_error:
                self._show_message("Statistik gagal dihitung:\n" + sc.last_error.splitlines()[0])
            else:
                self._show_message(COMPUTING)
            return
        if st.glob.n_cases == 0:
            self._show_message(zero_case_text(sc.session))
            return
        self._fill(st)
        self.outer.setCurrentIndex(1)

    def _show_message(self, text: str) -> None:
        # kosongkan semua tabel supaya angka lama tidak tersisa di halaman tersembunyi
        self.msg.setText(text)
        self.outer.setCurrentIndex(0)
        self.global_model.clear()
        for p in (self.act_page, self.res_page, self.attr_page):
            p.show_message(COMPUTING)
        self._fill_attr_combo([])

    def _fill(self, st) -> None:
        import pandas as pd
        rows = global_rows(st.glob)
        self.global_model.set_frame(pd.DataFrame(rows, columns=["label", "value"]))
        fit_columns(self.global_view)
        self.global_info.setText(f"Dihitung dalam {fmt_seconds(st.seconds)}.")

        self.act_page.show_values(st.activities, f"{fmt_int(len(st.activities.table))} aktivitas.")
        if isinstance(st.resources, Unavailable):
            self.res_page.show_message("Statistik resource tidak tersedia.\n\n" + st.resources.reason)
        else:
            vs = st.resources
            extra = (f" Event tanpa resource: {fmt_int(vs.n_empty_events)} (baris \"(kosong)\")."
                     if vs.n_empty_events else "")
            self.res_page.show_values(vs, f"{fmt_int(vs.n_unique)} resource.{extra}")

        self._fill_attr_combo(user_columns(st.df))
        if self.pages.currentIndex() == SECTIONS.index("Attribute"):
            self._request_attr()

    # ================================================================ Attribute
    def _fill_attr_combo(self, columns: list) -> None:
        prev = self.attr_combo.currentText()
        self.attr_combo.blockSignals(True)
        self.attr_combo.clear()
        self.attr_combo.addItems(columns)
        if prev in columns:
            self.attr_combo.setCurrentText(prev)
        self.attr_combo.blockSignals(False)

    def _on_attr_selected(self, _idx: int) -> None:
        self._request_attr()

    def _request_attr(self) -> None:
        col = self.attr_combo.currentText()
        if not col or self.sc.stats is None:
            return
        res = self.sc.attribute(col)
        if res is None:
            self.attr_page.show_message(COMPUTING)
            self.sc.request_attribute(col)
        else:
            self._show_attr(res)

    def _on_attr_ready(self, rev: int, column: str) -> None:
        if rev == self.sc.revision and column == self.attr_combo.currentText():
            res = self.sc.attribute(column)
            if res is not None:
                self._show_attr(res)

    def _on_attr_failed(self, rev: int, column: str, msg: str) -> None:
        if rev == self.sc.revision and column == self.attr_combo.currentText():
            self.attr_page.show_message(f"Statistik atribut '{column}' gagal dihitung:\n{msg.splitlines()[0]}")

    def _show_attr(self, vs: ValueStats) -> None:
        parts = [f"{fmt_int(vs.n_unique)} nilai unik."]
        if vs.truncated:
            parts.append(f"Menampilkan {fmt_int(MAX_ATTRIBUTE_VALUES)} nilai teratas dari {fmt_int(vs.n_unique)} "
                         "nilai unik (urut frekuensi event).")
        if vs.n_empty_events:
            parts.append(f"{fmt_int(vs.n_empty_events)} event tanpa nilai ditampilkan sebagai baris (kosong).")
        if vs.case_level:
            parts.append("Atribut level case: jumlah case = jumlah case unik.")
        self.attr_page.show_values(vs, " ".join(parts))

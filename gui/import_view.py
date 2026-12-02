"""Tab Import (F08): pilih file XES, panel mapping (selalu tampil), ringkasan log aktif.

Alur:
1. "Buka file..." -> parse di background (SessionController.parse).
2. Panel mapping terisi otomatis dari atribut standar XES; bisa diubah lewat dropdown.
   Tombol "Gunakan mapping" nonaktif sampai kolom wajib terisi (dengan keterangan).
3. "Gunakan mapping" -> normalisasi di background -> log aktif baru + ringkasan.
Mapping bisa diubah dan diterapkan ulang tanpa parse ulang file.
Impor/mapping yang gagal tidak mengubah log aktif maupun ringkasannya.
"""

from __future__ import annotations

import html

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame, QGroupBox,
                               QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSplitter,
                               QVBoxLayout, QWidget)

from analyzer.formatting import fmt_int, fmt_seconds
from analyzer.mapping import ALL_ROLES, REQUIRED_ROLES, ROLE_LABELS, ColumnMapping, auto_mapping, mapping_problems, \
    role_header_labels, user_columns
from analyzer.session import STACK_KEY, summarize_log_attributes

from .session import SessionController
from .table_model import SearchableTable

PREVIEW_ROWS = 20
CHOOSE = "(pilih kolom)"
NONE_RESOURCE = "(tidak ada)"
LINK_STACK = "log-attr:filter-stack"
LINK_ALL = "log-attr:all"


class ImportView(QWidget):
    def __init__(self, controller: SessionController, parent=None):
        super().__init__(parent)
        self.controller = controller
        lay = QVBoxLayout(self)

        # ---- baris file
        row = QHBoxLayout()
        self.btn_open = QPushButton("Buka file XES...")
        self.btn_open.setStyleSheet("QPushButton{background:#0b5e57;color:white;padding:6px 14px;border-radius:4px}"
                                    "QPushButton:disabled{background:#9bb}")
        self.btn_open.clicked.connect(self.open_file)
        self.lbl_pending = QLabel("Belum ada file dibuka. Format: .xes atau .xes.gz.")
        self.lbl_pending.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.lbl_pending.setWordWrap(True)
        row.addWidget(self.btn_open)
        row.addWidget(self.lbl_pending, 1)
        lay.addLayout(row)

        split = QSplitter(Qt.Vertical)

        # ---- panel mapping (selalu tampil)
        grp = QGroupBox("Mapping kolom")
        g = QHBoxLayout(grp)
        form_box = QWidget()
        form = QFormLayout(form_box)
        form.setContentsMargins(0, 0, 0, 0)
        self.combos: dict = {}
        for role in ALL_ROLES:
            cb = QComboBox()
            cb.setMinimumWidth(240)
            cb.currentIndexChanged.connect(self._update_apply_state)
            self.combos[role] = cb
            label = ROLE_LABELS[role] + (" *" if role in REQUIRED_ROLES else " (opsional)")
            form.addRow(label, cb)
        self.lbl_problem = QLabel()
        self.lbl_problem.setWordWrap(True)
        self.btn_apply = QPushButton("Gunakan mapping")
        self.btn_apply.clicked.connect(self.apply_mapping)
        form.addRow(self.lbl_problem)
        form.addRow(self.btn_apply)
        g.addWidget(form_box)
        self.preview = SearchableTable(f"Preview {PREVIEW_ROWS} baris pertama (urutan file)", "Cari di preview...")
        self.preview.model.set_header_labels({})          # header = nama kolom asli (+ peran bila dipetakan)
        g.addWidget(self.preview, 1)
        split.addWidget(grp)

        # ---- ringkasan log aktif
        # Isi ringkasan (terutama daftar peringatan) bisa lebih tinggi dari ruang yang tersedia,
        # jadi label dibungkus QScrollArea agar semua baris tetap bisa dibaca.
        sgrp = QGroupBox("Ringkasan log aktif")
        sl = QVBoxLayout(sgrp)
        self.lbl_summary = QLabel()
        self.lbl_summary.setWordWrap(True)
        self.lbl_summary.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.LinksAccessibleByMouse)
        self.lbl_summary.setOpenExternalLinks(False)
        self.lbl_summary.linkActivated.connect(self._on_summary_link)
        self.lbl_summary.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.summary_scroll = QScrollArea()
        self.summary_scroll.setWidgetResizable(True)
        self.summary_scroll.setFrameShape(QFrame.NoFrame)
        self.summary_scroll.setWidget(self.lbl_summary)
        sl.addWidget(self.summary_scroll, 1)
        sgrp.setMinimumHeight(140)
        split.addWidget(sgrp)
        split.setChildrenCollapsible(False)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        split.setSizes([440, 300])
        lay.addWidget(split, 1)

        c = controller
        c.raw_parsed.connect(self._on_raw_parsed)
        c.parse_failed.connect(lambda msg: self._fail("Impor gagal", msg))
        c.mapping_failed.connect(lambda msg: self._fail("Mapping ditolak", msg))
        c.log_loaded.connect(self._on_log_loaded)
        c.busy_changed.connect(lambda *_: self._update_enabled())
        self._fill_combos([], ColumnMapping())
        self._refresh_summary()
        self._update_enabled()

    # ================================================================ aksi
    def open_file(self):
        if self.controller.busy:
            return
        path, _ = QFileDialog.getOpenFileName(self, "Pilih event log XES", "",
                                              "Event log XES (*.xes *.xes.gz);;Semua file (*)")
        if path:
            self.controller.parse(path)

    def current_mapping(self) -> ColumnMapping:
        return ColumnMapping(**{r: self.combos[r].currentData() for r in ALL_ROLES})

    def apply_mapping(self):
        if self.btn_apply.isEnabled():
            self.controller.apply_mapping(self.current_mapping())

    # ================================================================ slot controller
    def _on_raw_parsed(self, raw):
        self._fill_combos(user_columns(raw.df), auto_mapping(raw.df.columns))
        self.preview.set_df(raw.df[user_columns(raw.df)].head(PREVIEW_ROWS))
        self._update_preview_headers()
        self._update_pending_label()
        self._update_enabled()

    def _on_log_loaded(self):
        self._update_pending_label()
        self._refresh_summary()
        self._update_enabled()

    def _fail(self, title: str, msg: str):
        self._update_enabled()
        QMessageBox.warning(self, title, msg + "\n\nLog aktif tidak berubah.")

    # ================================================================ tampilan
    def _fill_combos(self, columns: list, mapping: ColumnMapping):
        for role, cb in self.combos.items():
            cb.blockSignals(True)
            cb.clear()
            cb.addItem(NONE_RESOURCE if role == "resource" else CHOOSE, None)
            for col in columns:
                cb.addItem(col, col)
            idx = cb.findData(mapping.get(role)) if mapping.get(role) else 0
            cb.setCurrentIndex(max(idx, 0))
            cb.blockSignals(False)
        self._update_apply_state()

    def _update_pending_label(self):
        raw = self.controller.pending
        if raw is None:
            return
        state = ("<span style='color:#0a0'>aktif</span>" if self.controller.pending_is_active()
                 else "<span style='color:#b60'>belum diterapkan</span>")
        self.lbl_pending.setText(f"File di panel mapping: <b>{html.escape(raw.filename)}</b> ({state}) — "
                                 f"{fmt_int(len(raw.df))} baris, {fmt_int(len(user_columns(raw.df)))} kolom, "
                                 f"parse {fmt_seconds(raw.parse_seconds)}")

    def _update_preview_headers(self):
        """Penanda peran di header preview ikut dropdown mapping (sebelum Gunakan mapping)."""
        cols = list(self.preview.model.df.columns)
        self.preview.model.set_header_labels(role_header_labels(cols, self.current_mapping()))

    def _update_apply_state(self):
        self._update_preview_headers()
        raw = self.controller.pending
        if raw is None:
            problems = ["Buka file XES terlebih dahulu."]
        else:
            problems = mapping_problems(self.current_mapping(), raw.df.columns)
        if problems:
            self.lbl_problem.setText("<span style='color:#b00'>" + "<br>".join(html.escape(p) for p in problems)
                                     + "</span>")
        else:
            self.lbl_problem.setText("<span style='color:#0a0'>Mapping lengkap, siap diterapkan.</span>")
        self.btn_apply.setEnabled(not problems and not self.controller.busy)

    def _update_enabled(self):
        busy = self.controller.busy
        self.btn_open.setEnabled(not busy)
        for cb in self.combos.values():
            cb.setEnabled(not busy and self.controller.pending is not None)
        self._update_apply_state()

    def _refresh_summary(self):
        sm = self.controller.session.summary()
        if sm is None:
            self.lbl_summary.setText("<i>Belum ada log aktif.</i>")
            return
        e = html.escape
        rows = [("File", e(sm.path)), ("Case", fmt_int(sm.n_cases)), ("Event", fmt_int(sm.n_events)),
                ("Aktivitas", fmt_int(sm.n_activities)),
                (f"Atribut ({len(sm.attributes)})", e(", ".join(sm.attributes))),
                ("Rentang waktu", e(sm.time_range_text)), ("Resource", e(sm.resource_text)),
                ("Waktu parse", fmt_seconds(sm.parse_seconds))]
        self.log_attr_summary = las = summarize_log_attributes(sm.log_attributes)
        self._log_attrs = sm.log_attributes
        if las.n_total:
            rows.append((f"Atribut log ({fmt_int(las.n_total)})", self._log_attr_html(las)))
        txt = "<table cellpadding='2'>" + "".join(
            f"<tr><td valign='top'><b>{k}</b></td><td>{v}</td></tr>" for k, v in rows) + "</table>"
        warnings = list(sm.warnings) + ([sm.log_attr_warning] if sm.log_attr_warning else [])
        if warnings:
            txt += "<p><b style='color:#b60'>Peringatan:</b><ul>" + "".join(
                f"<li>{e(w)}</li>" for w in warnings) + "</ul></p>"
        else:
            txt += "<p>Tidak ada peringatan.</p>"
        self.lbl_summary.setText(txt)

    # ================================================================ atribut log
    @staticmethod
    def _log_attr_html(las) -> str:
        e = html.escape
        lines = []
        for key, text in las.rows:
            line = f"<code>{e(key)}</code>: {e(text)}"
            if key == STACK_KEY and las.stack_json is not None:
                line += f" <a href='{LINK_STACK}'>Lihat…</a>"
            lines.append(line)
        if las.others:
            more = ", ".join(las.others[:3]) + (", …" if len(las.others) > 3 else "")
            lines.append(f"+ {fmt_int(len(las.others))} atribut lain ({e(more)}) <a href='{LINK_ALL}'>Lihat…</a>")
        return "<br>".join(lines)

    def _on_summary_link(self, link: str) -> None:
        las = getattr(self, "log_attr_summary", None)
        if las is None:
            return
        if link == LINK_STACK:
            self.show_text("Atribut log pma:filter_stack", las.stack_json or "")
        elif link == LINK_ALL:
            self.show_text(f"Atribut log ({fmt_int(las.n_total)})", las.full_text(self._log_attrs))

    def show_text(self, title: str, text: str) -> QDialog:
        """Dialog read-only (non-blocking) untuk teks panjang; bisa diseleksi dan disalin."""
        dlg = QDialog(self)
        dlg.setWindowTitle(title)
        dlg.setAttribute(Qt.WA_DeleteOnClose)
        dlg.resize(720, 520)
        lay = QVBoxLayout(dlg)
        view = QPlainTextEdit(text)
        view.setReadOnly(True)
        view.setLineWrapMode(QPlainTextEdit.NoWrap)
        lay.addWidget(view, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(dlg.reject)
        lay.addWidget(buttons)
        dlg.text_view = view
        self.text_dialog = dlg
        dlg.open()
        return dlg

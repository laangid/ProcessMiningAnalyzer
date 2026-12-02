"""Dialog "Filter…": merakit filter stack (Attribute / Endpoints / Follower) ala Disco.

Tata letak:
  kiri   : daftar filter stack (urutan = urutan penerapan, atas → bawah) dengan label
           [level case]/[level event] dan ⚠ bila filter belum lengkap; tombol Tambah ▾,
           Hapus, Naik, Turun, Reset semua.
  kanan  : editor filter terpilih (QStackedWidget, satu editor per tipe).
  bawah  : daftar masalah (memblokir Apply), catatan, tombol Apply dan Batal.

Model: dialog bekerja di SALINAN stack (`self.stack`, list objek filter frozen dari
analyzer/filters.py). Editor tidak menyimpan state filter sendiri: load(f) mengisi widget,
setiap perubahan widget membangun objek filter BARU (build()) lalu dialog mengganti
self.stack[row]. Validasi hanya lewat problems()/notes() milik filter (tanpa logika
validasi di GUI). Batal membuang salinan; log aktif baru berubah setelah Apply
(SessionController.apply_filters, di background).

Daftar nilai di pemilih diambil dari log TERNORMALISASI (sebelum filter apa pun), seperti
Disco, lewat ValueCatalogStore.
"""

from __future__ import annotations

import html

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QFormLayout, QGroupBox, QHBoxLayout,
                               QLabel, QListWidget, QListWidgetItem, QMenu, QPushButton, QRadioButton, QSplitter,
                               QStackedWidget, QVBoxLayout, QWidget)

from analyzer.filters import AttributeFilter, EndpointsFilter, FollowerFilter, filterable_columns, stack_problems
from analyzer.loader import ACT_COL, CASE_COL

from .value_picker import ValueCatalogStore, ValuePicker

NOTES_DEBOUNCE_MS = 300
FILTER_TYPES = [("attribute", "Attribute"), ("endpoints", "Endpoints"), ("follower", "Follower")]


def _hint(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setWordWrap(True)
    lbl.setStyleSheet("color:#666")
    return lbl


def _column_combo(columns: list) -> QComboBox:
    cb = QComboBox()
    cb.setMinimumWidth(260)
    for c in columns:
        cb.addItem(c, c)
    return cb


def _set_combo(cb: QComboBox, value) -> None:
    idx = cb.findData(value)
    if idx < 0 and value:
        cb.addItem(value, value)          # kolom tidak ada di log: tetap tampil, problems() menjelaskan
        idx = cb.findData(value)
    cb.setCurrentIndex(max(idx, 0))


# ================================================================ editor
class FilterEditor(QWidget):
    """Kelas dasar editor. `changed(filter_baru)` dipancarkan setiap widget diubah user."""
    changed = Signal(object)

    def __init__(self, store: ValueCatalogStore, df, parent=None):
        super().__init__(parent)
        self.store, self.df = store, df
        self._loading = False

    def load(self, f) -> None:
        self._loading = True
        try:
            self._load(f)
        finally:
            self._loading = False

    def _emit(self, *_args) -> None:
        if not self._loading:
            self.changed.emit(self.build())

    def _load(self, f) -> None:
        raise NotImplementedError

    def build(self):
        raise NotImplementedError


class AttributeEditor(FilterEditor):
    def __init__(self, store, df, parent=None):
        super().__init__(store, df, parent)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("<b>Attribute</b>"))
        form = QFormLayout()
        self.cb_column = _column_combo(filterable_columns(df))
        form.addRow("Kolom:", self.cb_column)
        mode_box = QWidget()
        ml = QHBoxLayout(mode_box)
        ml.setContentsMargins(0, 0, 0, 0)
        self.mode_group = QButtonGroup(self)
        self.mode_buttons = {}
        for mode, label in AttributeFilter.MODES.items():
            level = AttributeFilter(mode=mode).level_label
            rb = QRadioButton(f"{label[:1].upper()}{label[1:]} {level}")
            self.mode_group.addButton(rb)
            self.mode_buttons[mode] = rb
            ml.addWidget(rb)
        ml.addStretch(1)
        form.addRow("Mode:", mode_box)
        lay.addLayout(form)
        lay.addWidget(_hint("Keep selected [level event]: hanya event bernilai terpilih yang dipertahankan "
                            "(trace dipangkas). Mandatory [level case]: case utuh dipertahankan bila punya "
                            "≥ 1 event bernilai terpilih. Forbidden [level case]: case dibuang bila punya "
                            "≥ 1 event bernilai terpilih."))
        self.picker = ValuePicker(store)
        lay.addWidget(self.picker, 1)

        self.cb_column.currentIndexChanged.connect(self._on_column)
        self.mode_group.buttonToggled.connect(lambda _b, on: on and self._emit())
        self.picker.selection_changed.connect(self._emit)

    def _on_column(self, _idx: int) -> None:
        if self._loading:
            return
        self._loading = True
        self.picker.set_column(self.cb_column.currentData())
        self.picker.set_selected(())                 # nilai melekat pada kolom
        self._loading = False
        self._emit()

    def _load(self, f: AttributeFilter) -> None:
        _set_combo(self.cb_column, f.column)
        self.mode_buttons.get(f.mode, self.mode_buttons["keep_selected"]).setChecked(True)
        self.picker.set_column(f.column)
        self.picker.set_selected(f.values)

    def build(self) -> AttributeFilter:
        mode = next((m for m, b in self.mode_buttons.items() if b.isChecked()), "keep_selected")
        return AttributeFilter(mode=mode, column=self.cb_column.currentData() or "",
                               values=self.picker.selected_values())


class EndpointsEditor(FilterEditor):
    def __init__(self, store, df, parent=None):
        super().__init__(store, df, parent)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("<b>Endpoints</b>"))
        form = QFormLayout()
        self.cb_column = _column_combo(filterable_columns(df))
        form.addRow("Kolom:", self.cb_column)
        form.addRow("Mode:", QLabel(f"Discard cases {EndpointsFilter().level_label}"))
        lay.addLayout(form)
        lay.addWidget(_hint("Case utuh dipertahankan bila nilai event PERTAMA-nya termasuk Start dan nilai event "
                            "TERAKHIR-nya termasuk End. \"Semua nilai\" = tanpa syarat di sisi itu."))
        split = QSplitter(Qt.Horizontal)
        self.sides = {}
        for side, title in (("start", "Start (event pertama)"), ("end", "End (event terakhir)")):
            box = QGroupBox(title)
            bl = QVBoxLayout(box)
            chk = QCheckBox("Semua nilai")
            picker = ValuePicker(store)
            bl.addWidget(chk)
            bl.addWidget(picker, 1)
            split.addWidget(box)
            chk.toggled.connect(lambda on, p=picker: (p.setEnabled(not on), self._emit()))
            picker.selection_changed.connect(self._emit)
            self.sides[side] = (chk, picker)
        lay.addWidget(split, 1)
        self.cb_column.currentIndexChanged.connect(self._on_column)

    def _on_column(self, _idx: int) -> None:
        if self._loading:
            return
        self._loading = True
        for _chk, picker in self.sides.values():
            picker.set_column(self.cb_column.currentData())
            picker.set_selected(())
        self._loading = False
        self._emit()

    def _load(self, f: EndpointsFilter) -> None:
        _set_combo(self.cb_column, f.column)
        for side, (chk, picker) in self.sides.items():
            values = getattr(f, side)
            chk.setChecked(values is None)
            picker.setEnabled(values is not None)
            picker.set_column(f.column)
            picker.set_selected(values or ())

    def build(self) -> EndpointsFilter:
        kw = {side: (None if chk.isChecked() else picker.selected_values())
              for side, (chk, picker) in self.sides.items()}
        return EndpointsFilter(mode="discard_cases", column=self.cb_column.currentData() or "", **kw)


class FollowerEditor(FilterEditor):
    def __init__(self, store, df, parent=None):
        super().__init__(store, df, parent)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("<b>Follower</b>"))
        form = QFormLayout()
        self.cb_mode = QComboBox()
        for mode, label in FollowerFilter.MODES.items():
            self.cb_mode.addItem(f"{label} {FollowerFilter(mode=mode).level_label}", mode)
        form.addRow("Mode:", self.cb_mode)
        lay.addLayout(form)
        lay.addWidget(_hint(f"Atas aktivitas ({ACT_COL}). Eventually: ada event Referensi (A) yang kemudian "
                            "diikuti event Follower (B). Directly: B tepat sesudah A. Never = kebalikannya. "
                            "A dan B boleh sama (dua event berbeda). Case utuh dipertahankan/dibuang."))
        split = QSplitter(Qt.Horizontal)
        self.pickers = {}
        for key, title in (("reference", "Referensi (A)"), ("follower", "Follower (B)")):
            box = QGroupBox(title)
            bl = QVBoxLayout(box)
            picker = ValuePicker(store)
            bl.addWidget(picker)
            split.addWidget(box)
            picker.selection_changed.connect(self._emit)
            self.pickers[key] = picker
        lay.addWidget(split, 1)

        self.grp_cond = QGroupBox("Syarat atribut")
        self.grp_cond.setCheckable(True)
        self.grp_cond.setChecked(False)
        cl = QHBoxLayout(self.grp_cond)
        cl.addWidget(QLabel("Kolom:"))
        self.cb_cond = _column_combo([c for c in filterable_columns(df) if c != CASE_COL])
        cl.addWidget(self.cb_cond)
        self.rb_same = QRadioButton("Sama")
        self.rb_diff = QRadioButton("Beda")
        self.rb_same.setChecked(True)
        rel = QButtonGroup(self)
        rel.addButton(self.rb_same)
        rel.addButton(self.rb_diff)
        cl.addWidget(self.rb_same)
        cl.addWidget(self.rb_diff)
        cl.addStretch(1)
        lay.addWidget(self.grp_cond)
        lay.addWidget(_hint("Syarat atribut: nilai kolom pada pasangan event A dan B harus sama/beda. "
                            "Pasangan yang salah satu nilainya kosong diabaikan."))

        self.cb_mode.currentIndexChanged.connect(self._emit)
        self.grp_cond.toggled.connect(self._emit)
        self.cb_cond.currentIndexChanged.connect(self._emit)
        rel.buttonToggled.connect(lambda _b, on: on and self._emit())

    def _load(self, f: FollowerFilter) -> None:
        self.cb_mode.setCurrentIndex(max(self.cb_mode.findData(f.mode), 0))
        for key, picker in self.pickers.items():
            picker.set_column(ACT_COL)
            picker.set_selected(getattr(f, key))
        has_cond = f.condition_column is not None or f.relation is not None
        self.grp_cond.setChecked(has_cond)
        if f.condition_column:
            _set_combo(self.cb_cond, f.condition_column)
        (self.rb_diff if f.relation == "different" else self.rb_same).setChecked(True)

    def build(self) -> FollowerFilter:
        cond = self.grp_cond.isChecked()
        return FollowerFilter(mode=self.cb_mode.currentData(),
                              reference=self.pickers["reference"].selected_values(),
                              follower=self.pickers["follower"].selected_values(),
                              condition_column=self.cb_cond.currentData() if cond else None,
                              relation=("different" if self.rb_diff.isChecked() else "same") if cond else None)


def default_filter(kind: str):
    """Filter baru dari tombol Tambah ▾ (belum lengkap kecuali Endpoints, yang memberi catatan)."""
    if kind == "attribute":
        return AttributeFilter(mode="keep_selected", column=ACT_COL)
    if kind == "endpoints":
        return EndpointsFilter(mode="discard_cases", column=ACT_COL, start=None, end=None)
    if kind == "follower":
        return FollowerFilter(mode="eventually")
    raise ValueError(kind)


# ================================================================ dialog
class FilterDialog(QDialog):
    def __init__(self, session, store: ValueCatalogStore, filters, error: str | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Filter")
        self.resize(1180, 720)
        self.session = session
        self.df = session.normalized.df
        self.initial = list(session.filters)
        self.stack = list(filters)          # salinan; objek filter frozen -> aman dibagi
        self._row = -1

        lay = QVBoxLayout(self)
        self.lbl_error = QLabel()
        self.lbl_error.setWordWrap(True)
        self.lbl_error.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.lbl_error.setStyleSheet("color:#b00;background:#fdecec;padding:6px;border-radius:3px")
        self.lbl_error.setVisible(bool(error))
        if error:
            self.lbl_error.setText("<b>Filter gagal diterapkan; log aktif tidak berubah.</b><br>"
                                   + html.escape(error).replace("\n", "<br>"))
        lay.addWidget(self.lbl_error)

        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        # ---- kiri
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.addWidget(QLabel("<b>Filter stack</b> (diterapkan atas → bawah)"))
        self.list = QListWidget()
        self.list.setWordWrap(True)
        self.list.currentRowChanged.connect(self._on_row)
        ll.addWidget(self.list, 1)
        row1 = QHBoxLayout()
        self.btn_add = QPushButton("Tambah ▾")
        menu = QMenu(self.btn_add)
        for kind, title in FILTER_TYPES:
            menu.addAction(title, lambda k=kind: self.add_filter(k))
        self.btn_add.setMenu(menu)
        self.btn_remove = QPushButton("Hapus")
        self.btn_up = QPushButton("Naik")
        self.btn_down = QPushButton("Turun")
        self.btn_reset = QPushButton("Reset semua")
        for b in (self.btn_add, self.btn_remove, self.btn_up, self.btn_down):
            row1.addWidget(b)
        ll.addLayout(row1)
        ll.addWidget(self.btn_reset)
        self.btn_remove.clicked.connect(self.remove_current)
        self.btn_up.clicked.connect(lambda: self.move_current(-1))
        self.btn_down.clicked.connect(lambda: self.move_current(1))
        self.btn_reset.clicked.connect(self.reset_all)
        split.addWidget(left)

        # ---- kanan
        self.editors = QStackedWidget()
        self.empty_page = QLabel()
        self.empty_page.setAlignment(Qt.AlignCenter)
        self.empty_page.setWordWrap(True)
        self.empty_page.setStyleSheet("color:#555;font-size:14px")
        self.editors.addWidget(self.empty_page)
        self.attr_editor = AttributeEditor(store, self.df)
        self.endpoints_editor = EndpointsEditor(store, self.df)
        self.follower_editor = FollowerEditor(store, self.df)
        self.editor_of = {"attribute": self.attr_editor, "endpoints": self.endpoints_editor,
                          "follower": self.follower_editor}
        for ed in self.editor_of.values():
            self.editors.addWidget(ed)
            ed.changed.connect(self._on_editor_changed)
        split.addWidget(self.editors)
        split.setSizes([360, 820])
        lay.addWidget(split, 1)

        # ---- bawah
        self.lbl_problems = QLabel()
        self.lbl_problems.setWordWrap(True)
        self.lbl_notes = QLabel()
        self.lbl_notes.setWordWrap(True)
        self.lbl_notes.setStyleSheet("color:#8a5a00")
        lay.addWidget(self.lbl_problems)
        lay.addWidget(self.lbl_notes)
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        self.btn_apply = QPushButton("Apply")
        self.btn_apply.setDefault(True)
        self.btn_cancel = QPushButton("Batal")
        bottom.addWidget(self.btn_apply)
        bottom.addWidget(self.btn_cancel)
        lay.addLayout(bottom)
        self.btn_apply.clicked.connect(self._on_apply)
        self.btn_cancel.clicked.connect(self.reject)

        self._notes_timer = QTimer(self)
        self._notes_timer.setSingleShot(True)
        self._notes_timer.setInterval(NOTES_DEBOUNCE_MS)
        self._notes_timer.timeout.connect(self.update_notes)

        self._rebuild_list(0 if self.stack else -1)

    # ---------------------------------------------------------------- operasi stack (salinan)
    def add_filter(self, kind: str) -> None:
        self.stack.append(default_filter(kind))
        self._rebuild_list(len(self.stack) - 1)

    def remove_current(self) -> None:
        r = self.list.currentRow()
        if 0 <= r < len(self.stack):
            del self.stack[r]
            self._rebuild_list(min(r, len(self.stack) - 1))

    def move_current(self, delta: int) -> None:
        r = self.list.currentRow()
        t = r + delta
        if 0 <= r < len(self.stack) and 0 <= t < len(self.stack):
            self.stack[r], self.stack[t] = self.stack[t], self.stack[r]
            self._rebuild_list(t)

    def reset_all(self) -> None:
        self.stack = []
        self._rebuild_list(-1)

    def has_changes(self) -> bool:
        return self.stack != self.initial

    # ---------------------------------------------------------------- tampilan
    def _item_text(self, i: int, f) -> str:
        warn = "⚠ " if f.problems(self.df) else ""
        return f"{warn}{i + 1}. {f.label()}"

    def _rebuild_list(self, select: int) -> None:
        self.list.blockSignals(True)
        self.list.clear()
        for i, f in enumerate(self.stack):
            item = QListWidgetItem(self._item_text(i, f))
            item.setToolTip(f.label())
            self.list.addItem(item)
        self.list.setCurrentRow(select)
        self.list.blockSignals(False)
        self._on_row(select)

    def _on_row(self, row: int) -> None:
        self._row = row
        if not 0 <= row < len(self.stack):
            self.empty_page.setText("Belum ada filter. Klik Tambah ▾ untuk menambah Attribute, Endpoints, "
                                    "atau Follower." if not self.stack else "Pilih filter di daftar kiri.")
            self.editors.setCurrentWidget(self.empty_page)
        else:
            ed = self.editor_of[self.stack[row].TYPE]
            ed.load(self.stack[row])
            self.editors.setCurrentWidget(ed)
        n = len(self.stack)
        self.btn_remove.setEnabled(0 <= row < n)
        self.btn_up.setEnabled(0 < row < n)
        self.btn_down.setEnabled(0 <= row < n - 1)
        self.btn_reset.setEnabled(n > 0)
        self.update_problems()
        self.update_notes()

    def _on_editor_changed(self, f) -> None:
        r = self._row
        if not 0 <= r < len(self.stack) or self.editors.currentWidget() is not self.editor_of.get(f.TYPE):
            return
        self.stack[r] = f
        item = self.list.item(r)
        item.setText(self._item_text(r, f))
        item.setToolTip(f.label())
        self.update_problems()
        self._notes_timer.start()

    def update_problems(self) -> None:
        problems = stack_problems(self.df, self.stack)
        if problems:
            self.lbl_problems.setText("<span style='color:#b00'><b>Belum bisa Apply:</b><br>"
                                      + "<br>".join(html.escape(p) for p in problems) + "</span>")
        else:
            n = len(self.stack)
            self.lbl_problems.setText("<span style='color:#0a0'>"
                                      + (f"{n} filter siap diterapkan." if n else
                                         "Tanpa filter: Apply menampilkan log lengkap.") + "</span>")
        self.btn_apply.setEnabled(not problems)
        self.problems = problems

    def update_notes(self) -> None:
        """Catatan filter terpilih (dihitung atas log ternormalisasi, sebelum filter lain)."""
        self._notes_timer.stop()
        r = self._row
        notes = []
        if 0 <= r < len(self.stack) and not self.stack[r].problems(self.df):
            notes = self.stack[r].notes(self.df)
        self.lbl_notes.setText("<br>".join("ⓘ " + html.escape(n) for n in notes))

    def _on_apply(self) -> None:
        self.update_problems()
        if not self.problems:
            self.accept()

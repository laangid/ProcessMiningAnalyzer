"""Dialog "Filter…": merakit filter stack ala Disco (Attribute, Attribute rentang, Endpoints, Follower, Timeframe,
Variation, Performance, Case subset).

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
Disco, lewat ValueCatalogStore. Info log untuk editor Timeframe/Variation/Performance/Case
subset (rentang waktu, min/maks, varian) juga dari log ternormalisasi, lewat LogProfileStore
(background + cache); selama dihitung editor menampilkan "Menghitung info log…" tetapi tetap
bisa diisi.
"""

from __future__ import annotations

import html
import math

import numpy as np
import pandas as pd
from PySide6.QtCore import QDate, QDateTime, Qt, QTime, QTimer, QTimeZone, Signal
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDateTimeEdit, QDialog, QDoubleSpinBox,
                               QFormLayout, QGroupBox, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMenu,
                               QPushButton, QRadioButton, QSpinBox, QSplitter, QStackedWidget, QVBoxLayout, QWidget)

from analyzer.filters import (AttributeFilter, AttributeRangeFilter, CaseSubsetFilter, EndpointsFilter, FollowerFilter, PerformanceFilter,
                              TimeframeFilter, VariationFilter, filterable_columns, numeric_column_ranges,
                              stack_problems, ts_text)
from analyzer.formatting import fmt_dec, fmt_int, fmt_value
from analyzer.loader import ACT_COL, CASE_COL

from .log_profile_store import LogProfileStore
from .value_picker import ValueCatalogStore, ValuePicker

NOTES_DEBOUNCE_MS = 300
FILTER_TYPES = [("attribute", "Attribute"), ("attribute_range", "Attribute rentang"), ("endpoints", "Endpoints"), ("follower", "Follower"),
                ("timeframe", "Timeframe"), ("variation", "Variation"), ("performance", "Performance"),
                ("case_subset", "Case subset")]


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


# ================================================================ editor berbasis info log
MAX_INT_SPIN = 2_147_483_647
MAX_DOUBLE_SPIN = 1e12
PROFILE_PENDING = "Menghitung info log…"
TIMEFRAME_LABELS = {
    "contained": "contained: case seluruhnya di dalam rentang",
    "intersecting": "intersecting: rentang case beririsan dengan rentang filter",
    "started": "started: case dimulai (event pertama) di dalam rentang",
    "completed": "completed: case selesai (event terakhir) di dalam rentang",
}
# satuan durasi: (label, detik per satuan, desimal). Resolusi < 1 detik, jadi nilai detik bulat
# apa pun kembali utuh setelah ditampilkan lalu dibulatkan ke detik terdekat.
DURATION_UNITS = [("menit", 60, 2), ("jam", 3600, 4), ("hari", 86400, 5)]
UTC_TZ = QTimeZone.utc()
DT_FORMAT = "yyyy-MM-dd HH:mm:ss.zzz"
DT_UNSET = QDateTime(QDate(1900, 1, 1), QTime(0, 0), UTC_TZ)   # nilai minimum = "(belum diisi)"


def ts_floor_ms(ts) -> pd.Timestamp | None:
    return None if ts is None else pd.Timestamp(ts).floor("ms")


def ts_ceil_ms(ts) -> pd.Timestamp | None:
    return None if ts is None else pd.Timestamp(ts).ceil("ms")


def default_timeframe_range(profile) -> tuple:
    """Rentang default editor Timeframe: rentang log ternormalisasi, awal dibulatkan ke bawah
    dan akhir ke atas (milidetik). (None, None) bila profil belum ada."""
    if profile is None or profile.start is None:
        return None, None
    return ts_floor_ms(profile.start), ts_ceil_ms(profile.end)


def to_qdatetime(ts) -> QDateTime:
    if ts is None:
        return DT_UNSET
    t = pd.Timestamp(ts)
    t = t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")
    ms = t.value // 1_000_000          # floor ke milidetik
    return QDateTime.fromMSecsSinceEpoch(int(ms), UTC_TZ)


def from_qdatetime(dt: QDateTime) -> pd.Timestamp | None:
    ms = dt.toMSecsSinceEpoch()
    if ms <= DT_UNSET.toMSecsSinceEpoch():
        return None
    return pd.Timestamp(ms, unit="ms", tz="UTC")


def seconds_from_display(value: float, factor: int) -> int:
    """Nilai tampilan (dalam satuan) -> detik bulat terdekat (setengah dibulatkan ke atas)."""
    return int(math.floor(value * factor + 0.5))


def best_duration_unit(*seconds) -> int:
    """Indeks satuan terbesar yang membagi habis semua nilai (None/0 diabaikan); selain itu hari."""
    vals = [float(s) for s in seconds if s]
    for i in range(len(DURATION_UNITS) - 1, -1, -1):
        k = DURATION_UNITS[i][1]
        if all(v % k == 0 for v in vals):
            return i
    return len(DURATION_UNITS) - 1


def _int_spin() -> QSpinBox:
    sb = QSpinBox()
    sb.setRange(0, MAX_INT_SPIN)
    sb.setGroupSeparatorShown(True)
    sb.setMinimumWidth(160)
    return sb


class ProfileEditor(FilterEditor):
    """Editor yang menampilkan info log dari LogProfileStore (bukan ValueCatalogStore)."""

    def __init__(self, profiles, df, parent=None):
        super().__init__(profiles, df, parent)
        self.profiles = profiles
        self.lbl_info = _hint(PROFILE_PENDING)
        if profiles is not None:
            profiles.ready.connect(self.refresh_info)
            profiles.failed.connect(lambda msg: self.lbl_info.setText(f"Info log gagal dihitung: {msg}"))

    def profile(self):
        return self.profiles.get() if self.profiles is not None else None

    def refresh_info(self) -> None:
        p = self.profile()
        self.lbl_info.setText(PROFILE_PENDING if p is None else self.info_text(p))

    def info_text(self, p) -> str:
        raise NotImplementedError

    def showEvent(self, event):  # noqa: N802 - Qt
        super().showEvent(event)
        if self.profiles is not None and self.profile() is None:
            self.profiles.request()
        self.refresh_info()


class TimeframeEditor(ProfileEditor):
    def __init__(self, profiles, df, parent=None):
        super().__init__(profiles, df, parent)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("<b>Timeframe</b>"))
        form = QFormLayout()
        self.cb_mode = QComboBox()
        for mode, label in TIMEFRAME_LABELS.items():
            self.cb_mode.addItem(f"{label} {TimeframeFilter(mode=mode).level_label}", mode)
        form.addRow("Mode:", self.cb_mode)
        self.dt = {}
        for side, title in (("start", "Batas awal (UTC):"), ("end", "Batas akhir (UTC):")):
            ed = QDateTimeEdit()
            ed.setTimeZone(UTC_TZ)
            ed.setDisplayFormat(DT_FORMAT)
            ed.setCalendarPopup(True)
            ed.setMinimumDateTime(DT_UNSET)
            ed.setSpecialValueText("(belum diisi)")
            ed.setMinimumWidth(220)
            ed.dateTimeChanged.connect(self._emit)
            row = QHBoxLayout()
            row.addWidget(ed)
            row.addWidget(QLabel("UTC"))
            row.addStretch(1)
            form.addRow(title, row)
            self.dt[side] = ed
        self.btn_reset = QPushButton("Reset ke rentang log")
        self.btn_reset.clicked.connect(self.reset_to_log_range)
        form.addRow("", self.btn_reset)
        lay.addLayout(form)
        lay.addWidget(self.lbl_info)
        lay.addWidget(_hint("Batas inklusif di kedua ujung, presisi milidetik. Rentang case = timestamp event "
                            "pertama sampai terakhir di log input filter ini. Case utuh dipertahankan/dibuang "
                            "(tanpa trim)."))
        lay.addStretch(1)
        self.cb_mode.currentIndexChanged.connect(self._emit)

    def info_text(self, p) -> str:
        if p.start is None:
            return "Log kosong."
        return f"Rentang log asli: {ts_text(p.start)} – {ts_text(p.end)} UTC ({fmt_int(p.n_cases)} case)."

    def refresh_info(self) -> None:
        super().refresh_info()
        self.btn_reset.setEnabled(self.profile() is not None and self.profile().start is not None)

    def reset_to_log_range(self) -> None:
        start, end = default_timeframe_range(self.profile())
        if start is None:
            return
        self._loading = True
        self.dt["start"].setDateTime(to_qdatetime(start))
        self.dt["end"].setDateTime(to_qdatetime(end))
        self._loading = False
        self._emit()

    def _load(self, f: TimeframeFilter) -> None:
        self.cb_mode.setCurrentIndex(max(self.cb_mode.findData(f.mode), 0))
        self.dt["start"].setDateTime(to_qdatetime(f.start))
        self.dt["end"].setDateTime(to_qdatetime(f.end))

    def build(self) -> TimeframeFilter:
        return TimeframeFilter(mode=self.cb_mode.currentData(), start=from_qdatetime(self.dt["start"].dateTime()),
                               end=from_qdatetime(self.dt["end"].dateTime()))


class RangeWidgets:
    """Min + Max dengan centang 'Tanpa batas' (max None)."""

    def __init__(self, make_spin):
        self.spin_min = make_spin()
        self.spin_max = make_spin()
        self.chk_unlimited = QCheckBox("Tanpa batas")
        self.max_row = QWidget()
        ml = QHBoxLayout(self.max_row)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.addWidget(self.spin_max)
        ml.addWidget(self.chk_unlimited)
        ml.addStretch(1)
        self.chk_unlimited.toggled.connect(lambda on: self.spin_max.setEnabled(not on))


class VariationEditor(ProfileEditor):
    def __init__(self, profiles, df, parent=None):
        super().__init__(profiles, df, parent)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("<b>Variation</b>"))
        form = QFormLayout()
        form.addRow("Mode:", QLabel(f"Jumlah case per varian {VariationFilter().level_label}"))
        self.rng = RangeWidgets(_int_spin)
        form.addRow("Minimum:", self.rng.spin_min)
        form.addRow("Maksimum:", self.rng.max_row)
        lay.addLayout(form)
        lay.addWidget(self.lbl_info)
        lay.addWidget(_hint("Case utuh dipertahankan bila variannya (urutan aktivitas, definisi sama dengan "
                            "tab Cases) punya jumlah case dalam rentang [min, max] (inklusif). Varian dihitung "
                            "dari log input filter ini. Untuk memilih varian tertentu, pakai Attribute."))
        lay.addStretch(1)
        self.rng.spin_min.valueChanged.connect(self._emit)
        self.rng.spin_max.valueChanged.connect(self._emit)
        self.rng.chk_unlimited.toggled.connect(self._emit)

    def info_text(self, p) -> str:
        if not p.n_cases:
            return "Log kosong."
        return (f"Log asli: {fmt_int(p.n_variants)} varian, case per varian maks "
                f"{fmt_int(p.max_cases_per_variant)}.")

    def _load(self, f: VariationFilter) -> None:
        self.rng.spin_min.setValue(int(f.min or 0))
        unlimited = f.max is None
        self.rng.chk_unlimited.setChecked(unlimited)
        self.rng.spin_max.setEnabled(not unlimited)
        if not unlimited:
            self.rng.spin_max.setValue(int(f.max))
        else:
            p = self.profile()
            self.rng.spin_max.setValue(max(int(f.min or 0), p.max_cases_per_variant or 0) if p else int(f.min or 0))

    def build(self) -> VariationFilter:
        return VariationFilter(mode="cases_per_variant", min=self.rng.spin_min.value(),
                               max=None if self.rng.chk_unlimited.isChecked() else self.rng.spin_max.value())


class PerformanceEditor(ProfileEditor):
    """Durasi disimpan internal dalam DETIK (self._sec); satuan hanya mengubah tampilan,
    jadi mengganti satuan tidak mengubah filter. Input user dibulatkan ke detik terdekat."""

    def __init__(self, profiles, df, parent=None):
        super().__init__(profiles, df, parent)
        self._sec = {"min": 0, "max": None}
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("<b>Performance</b>"))
        form = QFormLayout()
        self.cb_metric = QComboBox()
        self.cb_metric.addItem(f"Durasi case {PerformanceFilter(mode='duration').level_label}", "duration")
        self.cb_metric.addItem(f"Jumlah event {PerformanceFilter(mode='events').level_label}", "events")
        form.addRow("Metrik:", self.cb_metric)

        def spin():
            sb = QDoubleSpinBox()
            sb.setRange(0, MAX_DOUBLE_SPIN)
            sb.setGroupSeparatorShown(True)
            sb.setMinimumWidth(160)
            return sb
        self.rng = RangeWidgets(spin)
        self.cb_unit = QComboBox()
        for label, _k, _d in DURATION_UNITS:
            self.cb_unit.addItem(label)
        self.lbl_unit = QLabel("Satuan:")
        form.addRow("Minimum:", self.rng.spin_min)
        form.addRow("Maksimum:", self.rng.max_row)
        form.addRow(self.lbl_unit, self.cb_unit)
        lay.addLayout(form)
        lay.addWidget(self.lbl_info)
        lay.addWidget(_hint("Rentang [min, max] inklusif atas log input filter ini; case utuh dipertahankan/"
                            "dibuang. Durasi case = event terakhir − event pertama (disimpan dalam detik, "
                            "dibulatkan ke detik terdekat)."))
        lay.addStretch(1)
        self.cb_metric.currentIndexChanged.connect(self._on_metric)
        self.cb_unit.currentIndexChanged.connect(self._on_unit)
        self.rng.spin_min.valueChanged.connect(lambda v: self._on_value("min", v))
        self.rng.spin_max.valueChanged.connect(lambda v: self._on_value("max", v))
        self.rng.chk_unlimited.toggled.connect(self._on_unlimited)

    # ---- helper
    def metric(self) -> str:
        return self.cb_metric.currentData()

    def factor(self) -> int:
        return DURATION_UNITS[self.cb_unit.currentIndex()][1] if self.metric() == "duration" else 1

    def _show_values(self) -> None:
        """Tampilkan self._sec dalam metrik/satuan sekarang (tanpa memancarkan perubahan)."""
        was = self._loading
        self._loading = True
        dur = self.metric() == "duration"
        decimals = DURATION_UNITS[self.cb_unit.currentIndex()][2] if dur else 0
        k = self.factor()
        for key, sb in (("min", self.rng.spin_min), ("max", self.rng.spin_max)):
            sb.setDecimals(decimals)
            v = self._sec[key]
            if v is None:
                v = self._sec["min"] or 0
            sb.setValue(float(v) / k)
        unlimited = self._sec["max"] is None
        self.rng.chk_unlimited.setChecked(unlimited)
        self.rng.spin_max.setEnabled(not unlimited)
        self.lbl_unit.setVisible(dur)
        self.cb_unit.setVisible(dur)
        self._loading = was

    def _to_internal(self, value: float):
        return seconds_from_display(value, self.factor()) if self.metric() == "duration" else int(round(value))

    # ---- slot
    def _on_metric(self, _idx) -> None:
        if self._loading:
            return
        self._sec = {"min": 0, "max": None}       # angka tidak bermakna lintas metrik
        self._show_values()
        self.refresh_info()
        self._emit()

    def _on_unit(self, _idx) -> None:
        if self._loading:
            return
        self._show_values()                        # filter tetap sama
        self.refresh_info()

    def _on_value(self, key: str, value: float) -> None:
        if self._loading:
            return
        self._sec[key] = self._to_internal(value)
        self._emit()

    def _on_unlimited(self, on: bool) -> None:
        if self._loading:
            return
        self._sec["max"] = None if on else self._to_internal(self.rng.spin_max.value())
        self.rng.spin_max.setEnabled(not on)
        self._emit()

    def info_text(self, p) -> str:
        if not p.n_cases:
            return "Log kosong."
        if self.metric() == "duration":
            label, k, _d = DURATION_UNITS[self.cb_unit.currentIndex()]
            return (f"Teramati di log asli: durasi case min {fmt_dec(p.dur_min / k)} {label} – "
                    f"maks {fmt_dec(p.dur_max / k)} {label}.")
        return f"Teramati di log asli: jumlah event per case min {fmt_int(p.ev_min)} – maks {fmt_int(p.ev_max)}."

    def _load(self, f: PerformanceFilter) -> None:
        self.cb_metric.setCurrentIndex(max(self.cb_metric.findData(f.mode), 0))
        self._sec = {"min": f.min, "max": f.max}
        if f.mode == "duration":
            self.cb_unit.setCurrentIndex(best_duration_unit(f.min, f.max))
        self._show_values()
        self.refresh_info()

    def build(self) -> PerformanceFilter:
        return PerformanceFilter(mode=self.metric(), min=self._sec["min"], max=self._sec["max"])


class CaseSubsetEditor(ProfileEditor):
    def __init__(self, profiles, df, parent=None):
        super().__init__(profiles, df, parent)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("<b>Case subset</b>"))
        form = QFormLayout()
        form.addRow("Mode:", QLabel(f"N case pertama menurut waktu mulai {CaseSubsetFilter().level_label}"))
        self.spin_n = _int_spin()
        form.addRow("N:", self.spin_n)
        lay.addLayout(form)
        lay.addWidget(self.lbl_info)
        lay.addWidget(_hint("Urutan: menurut waktu mulai (event pertama di log input filter ini) naik, lalu case "
                            "ID sebagai teks (Application_10 sebelum Application_2). Deterministik. Bukan filter "
                            "Disco; dipakai untuk subset bila discovery di log penuh gagal."))
        lay.addStretch(1)
        self.spin_n.valueChanged.connect(self._emit)

    def info_text(self, p) -> str:
        return f"Log asli: {fmt_int(p.n_cases)} case."

    def _load(self, f: CaseSubsetFilter) -> None:
        self.spin_n.setValue(int(f.n) if isinstance(f.n, (int, np.integer)) and not isinstance(f.n, bool) else 0)

    def build(self) -> CaseSubsetFilter:
        return CaseSubsetFilter(mode="first_by_start", n=self.spin_n.value())


NUMERIC_PENDING = "Menghitung kolom numerik…"
RANGE_DECIMALS_FLOAT = 4          # desimal spinbox untuk kolom yang tidak semuanya bulat
MAX_RANGE_DECIMALS = 10


def needed_decimals(v) -> int:
    """Jumlah desimal yang dibutuhkan agar angka v tampil tanpa pembulatan (maks MAX_RANGE_DECIMALS)."""
    if v is None or float(v).is_integer():
        return 0
    text = np.format_float_positional(float(v), trim="-")
    return min(len(text.split(".")[1]) if "." in text else 0, MAX_RANGE_DECIMALS)


def spin_limit(*values) -> float:
    """Batas spinbox ±L yang mencakup semua nilai (min/max log, batas filter), minimal MAX_DOUBLE_SPIN."""
    big = max([abs(float(v)) for v in values if v is not None] + [0.0])
    return max(MAX_DOUBLE_SPIN, big * 10)


class AttributeRangeEditor(FilterEditor):
    """Kolom numerik (dari numeric_column_ranges atas log ternormalisasi, background + cache),
    mode + level, Min/Max dengan centang "Tanpa batas", info rentang log. Desimal & range spinbox
    mengikuti kolom (kolom bulat -> 0 desimal) dan batas filter yang dimuat, supaya angka tidak
    terpotong diam-diam."""

    def __init__(self, numeric, df, parent=None):
        super().__init__(numeric, df, parent)
        self.numeric = numeric
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("<b>Attribute rentang</b>"))
        form = QFormLayout()
        self.cb_column = QComboBox()
        self.cb_column.setMinimumWidth(260)
        form.addRow("Kolom:", self.cb_column)
        mode_box = QWidget()
        ml = QHBoxLayout(mode_box)
        ml.setContentsMargins(0, 0, 0, 0)
        self.mode_group = QButtonGroup(self)
        self.mode_buttons = {}
        for mode, label in AttributeRangeFilter.MODES.items():
            level = AttributeRangeFilter(mode=mode).level_label
            rb = QRadioButton(f"{label[:1].upper()}{label[1:]} {level}")
            self.mode_group.addButton(rb)
            self.mode_buttons[mode] = rb
            ml.addWidget(rb)
        ml.addStretch(1)
        form.addRow("Mode:", mode_box)
        self.spins, self.chks, rows = {}, {}, {}
        for key in ("min", "max"):
            sb = QDoubleSpinBox()
            sb.setGroupSeparatorShown(True)
            sb.setMinimumWidth(200)
            chk = QCheckBox("Tanpa batas")
            row = QWidget()
            rl = QHBoxLayout(row)
            rl.setContentsMargins(0, 0, 0, 0)
            rl.addWidget(sb)
            rl.addWidget(chk)
            rl.addStretch(1)
            self.spins[key], self.chks[key], rows[key] = sb, chk, row
            sb.valueChanged.connect(self._emit)
            chk.toggled.connect(lambda on, s=sb: (s.setEnabled(not on), self._emit()))
        form.addRow("Minimum:", rows["min"])
        form.addRow("Maksimum:", rows["max"])
        lay.addLayout(form)
        self.lbl_info = _hint(NUMERIC_PENDING)
        lay.addWidget(self.lbl_info)
        lay.addWidget(_hint("Syarat: nilai numerik kolom dalam rentang [min, max] (inklusif; salah satu batas "
                            "boleh tanpa batas). Kolom berisi angka sebagai teks dikonversi ke angka. Nilai "
                            "kosong dianggap di luar rentang. Keep selected [level event]: hanya event dalam "
                            "rentang yang dipertahankan. Mandatory [level case]: case utuh bila punya ≥ 1 event "
                            "dalam rentang. Forbidden [level case]: case dibuang bila punya ≥ 1 event dalam "
                            "rentang. Daftar kolom & rentang dihitung dari log sebelum filter apa pun."))
        lay.addStretch(1)
        self.cb_column.currentIndexChanged.connect(self._on_column)
        self.mode_group.buttonToggled.connect(lambda _b, on: on and self._emit())
        if numeric is not None:
            numeric.ready.connect(self._on_ready)
            numeric.failed.connect(lambda msg: self.lbl_info.setText(f"Kolom numerik gagal dihitung: {msg}"))

    # ---- info kolom
    def ranges(self) -> dict | None:
        return self.numeric.get() if self.numeric is not None else None

    def column(self) -> str:
        return self.cb_column.currentData() or ""

    def _fill_columns(self, current: str) -> None:
        was = self._loading
        self._loading = True
        self.cb_column.clear()
        self.cb_column.addItem("(pilih kolom)", "")
        for c in (self.ranges() or {}):
            self.cb_column.addItem(c, c)
        if current and self.cb_column.findData(current) < 0:
            self.cb_column.addItem(current, current)     # tidak numerik/tidak ada: problems() menjelaskan
        self.cb_column.setCurrentIndex(max(self.cb_column.findData(current), 0))
        self._loading = was

    def _refresh_info(self) -> None:
        rng, col = self.ranges(), self.column()
        if rng is None:
            text = NUMERIC_PENDING
        elif not rng:
            text = "Log ini tidak punya kolom numerik yang bisa dipakai filter rentang."
        elif not col:
            text = f"{fmt_int(len(rng))} kolom numerik tersedia. Pilih kolom."
        elif col in rng:
            lo, hi, _ = rng[col]
            text = f"Rentang di log: {fmt_value(lo)} – {fmt_value(hi)}"
        else:
            text = f"Kolom '{col}' tidak numerik / tidak ada di log."
        self.lbl_info.setText(text)

    def _configure_spins(self, extra=()) -> None:
        """Desimal & range spinbox dari kolom terpilih + nilai lain yang harus muat (batas filter)."""
        rng = (self.ranges() or {}).get(self.column())
        lo, hi, integral = rng if rng else (None, None, True)
        dec = max([0 if integral else RANGE_DECIMALS_FLOAT] + [needed_decimals(v) for v in extra])
        lim = spin_limit(lo, hi, *extra)
        for sb in self.spins.values():
            sb.blockSignals(True)
            sb.setDecimals(dec)
            sb.setRange(-lim, lim)
            sb.blockSignals(False)

    def _set_bounds(self, lo, hi) -> None:
        was = self._loading
        self._loading = True
        rng = (self.ranges() or {}).get(self.column())
        for key, v, fallback in (("min", lo, rng[0] if rng else 0.0), ("max", hi, rng[1] if rng else 0.0)):
            self.spins[key].setValue(float(fallback if v is None else v))
            self.chks[key].setChecked(v is None)
            self.spins[key].setEnabled(v is not None)
        self._loading = was

    # ---- slot
    def showEvent(self, event):  # noqa: N802 - Qt
        super().showEvent(event)
        if self.numeric is not None and self.ranges() is None:
            self.numeric.request()
        self._refresh_info()

    def _on_ready(self) -> None:
        f = self.build()
        self.load(f)                 # isi ulang daftar kolom; filter tidak berubah

    def _on_column(self, _idx: int) -> None:
        if self._loading:
            return
        rng = (self.ranges() or {}).get(self.column())
        self._configure_spins()
        self._set_bounds(rng[0] if rng else None, rng[1] if rng else None)   # default = rentang log kolom
        self._refresh_info()
        self._emit()

    def _load(self, f: AttributeRangeFilter) -> None:
        self._fill_columns(f.column)
        self.mode_buttons.get(f.mode, self.mode_buttons["keep_selected"]).setChecked(True)
        self._configure_spins(extra=(f.min, f.max))
        self._set_bounds(f.min, f.max)
        self._refresh_info()

    def _bound(self, key: str):
        if self.chks[key].isChecked():
            return None
        v = self.spins[key].value()
        return int(round(v)) if self.spins[key].decimals() == 0 else float(v)

    def build(self) -> AttributeRangeFilter:
        mode = next((m for m, b in self.mode_buttons.items() if b.isChecked()), "keep_selected")
        return AttributeRangeFilter(mode=mode, column=self.column(), min=self._bound("min"), max=self._bound("max"))


def default_filter(kind: str, profile=None):
    """Filter baru dari tombol Tambah ▾. Attribute/Follower/Case subset (N = 0) belum lengkap
    (⚠); Endpoints, Variation, Performance lengkap dan memberi catatan "tidak membuang case".
    Timeframe memakai rentang log bila info log sudah ada, selain itu batasnya belum diisi."""
    if kind == "attribute":
        return AttributeFilter(mode="keep_selected", column=ACT_COL)
    if kind == "attribute_range":
        return AttributeRangeFilter(mode="keep_selected", column="", min=None, max=None)
    if kind == "endpoints":
        return EndpointsFilter(mode="discard_cases", column=ACT_COL, start=None, end=None)
    if kind == "follower":
        return FollowerFilter(mode="eventually")
    if kind == "timeframe":
        start, end = default_timeframe_range(profile)
        return TimeframeFilter(mode="contained", start=start, end=end)
    if kind == "variation":
        return VariationFilter(mode="cases_per_variant", min=1, max=None)
    if kind == "performance":
        return PerformanceFilter(mode="duration", min=0, max=None)
    if kind == "case_subset":
        return CaseSubsetFilter(mode="first_by_start", n=0)
    raise ValueError(kind)


# ================================================================ dialog
class FilterDialog(QDialog):
    def __init__(self, session, store: ValueCatalogStore, filters, error: str | None = None, parent=None,
                 profiles: LogProfileStore | None = None, numeric: LogProfileStore | None = None):
        super().__init__(parent)
        # kolom numerik + rentang untuk Attribute rentang; tanpa store dari pemanggil -> sinkron
        self.numeric = numeric if numeric is not None else LogProfileStore(
            session, self, synchronous=True, compute=numeric_column_ranges)
        # info log (rentang/min/maks/varian); tanpa store dari pemanggil -> dihitung sinkron
        self.profiles = profiles if profiles is not None else LogProfileStore(session, self, synchronous=True)
        self._autofill: set = set()      # id() filter Timeframe baru yang batasnya menunggu info log
        self.setWindowTitle("Filter")
        self.resize(1180, 720)
        self.session = session
        self.df = session.normalized.df
        self.initial = list(session.filters)
        self.stack = list(filters)          # salinan; objek filter frozen -> aman dibagi
        self._row = -1
        # callable -> teks alasan bila Apply belum boleh (mis. proses lain sedang berjalan), atau None
        self.apply_blocker = None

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
        self.range_editor = AttributeRangeEditor(self.numeric, self.df)
        self.endpoints_editor = EndpointsEditor(store, self.df)
        self.follower_editor = FollowerEditor(store, self.df)
        self.timeframe_editor = TimeframeEditor(self.profiles, self.df)
        self.variation_editor = VariationEditor(self.profiles, self.df)
        self.performance_editor = PerformanceEditor(self.profiles, self.df)
        self.case_subset_editor = CaseSubsetEditor(self.profiles, self.df)
        self.editor_of = {"attribute": self.attr_editor, "attribute_range": self.range_editor,
                          "endpoints": self.endpoints_editor,
                          "follower": self.follower_editor, "timeframe": self.timeframe_editor,
                          "variation": self.variation_editor, "performance": self.performance_editor,
                          "case_subset": self.case_subset_editor}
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

        self.profiles.ready.connect(self._on_profile_ready)
        self._rebuild_list(0 if self.stack else -1)
        self.profiles.request()

    # ---------------------------------------------------------------- info log
    def _on_profile_ready(self) -> None:
        """Isi batas Timeframe yang masih kosong pada filter yang DITAMBAHKAN sebelum info log
        siap (filter hasil Muat/stack aktif tidak diubah diam-diam)."""
        start, end = default_timeframe_range(self.profiles.get())
        if not self._autofill or start is None:
            self._autofill.clear()
            return
        changed = False
        for i, f in enumerate(self.stack):
            if id(f) in self._autofill and (f.start is None or f.end is None):
                self.stack[i] = TimeframeFilter(mode=f.mode, start=f.start if f.start is not None else start,
                                                end=f.end if f.end is not None else end)
                changed = True
        self._autofill.clear()
        if changed:
            self._rebuild_list(self.list.currentRow())

    # ---------------------------------------------------------------- operasi stack (salinan)
    def add_filter(self, kind: str) -> None:
        f = default_filter(kind, self.profiles.get())
        if kind == "timeframe" and f.start is None:
            self._autofill.add(id(f))
        self.stack.append(f)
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
            self.empty_page.setText("Belum ada filter. Klik Tambah ▾ untuk menambah Attribute, Attribute rentang, "
                                    "Endpoints, Follower, Timeframe, Variation, Performance, atau Case subset."
                                    if not self.stack else "Pilih filter di daftar kiri.")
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
        old = self.stack[r]
        if id(old) in self._autofill:
            self._autofill.discard(id(old))
            self._autofill.add(id(f))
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
        if self.problems:
            return
        reason = self.apply_blocker() if self.apply_blocker is not None else None
        if reason:      # dialog tetap terbuka; editan user tidak hilang
            self.lbl_error.setText("<b>Filter belum diterapkan.</b><br>" + html.escape(reason).replace("\n", "<br>"))
            self.lbl_error.setVisible(True)
            return
        self.accept()

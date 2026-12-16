"""Tab Event log (sesi F-2): tabel SELURUH event log aktif.

Kolom: # (nomor urut di log aktif), Case ID, Activity, Timestamp (UTC), Resource (bila dipetakan),
lalu atribut lain dari user_columns() (tanpa kolom bantu). Urutan default = urutan log aktif.

Kinerja (BPIC17 ±1,2 juta baris):
- EventLogData menyimpan array NumPy asli per kolom (tanpa konversi ke object per sel); teks sel
  diformat lazy di data() hanya untuk sel yang terlihat, dengan format yang sama dengan Cases.
- Tabel dibangun di background, LAZY (hanya saat tab tampil), cache per revision log aktif; hasil
  revision lama dibuang. Log aktif berubah -> tabel lama dilepas (memori) dan dibangun ulang saat
  tab tampil lagi.
- Klik judul kolom: permutasi urutan dihitung di background (pandas mergesort stabil, kosong di
  bawah, angka numerik), lalu dipasang ke model; permintaan sort terbaru menang.
Tampilan saja: log aktif tidak diubah. Ekspor memakai ekspor CSV log aktif yang sudah ada.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import numpy as np
import pandas as pd
from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QStackedWidget, QVBoxLayout, QWidget

from analyzer.formatting import MISSING, fmt_int, fmt_ts
from analyzer.loader import ACT_COL, CASE_COL, RES_COL, TIME_COL
from analyzer.mapping import user_columns

from . import worker
from .table_model import NUMERIC_KINDS, _cell_text, fit_columns, make_table_view, reset_sort

NO_LOG = "Belum ada log. Impor file di tab Import."
EMPTY_LOG = ("Log aktif berisi 0 case (semua case terbuang oleh filter stack). Ubah atau reset filter "
             "lewat tombol Filter….")
PREPARING = "Menyiapkan tabel…"
ROW_NO = "#"
HEADERS = {CASE_COL: "Case ID", ACT_COL: "Activity", TIME_COL: "Timestamp (UTC)", RES_COL: "Resource"}


# ================================================================ data (tanpa Qt)
@dataclass
class EventLogData:
    revision: int
    columns: list            # [(key, header, kind)]
    arrays: list             # array NumPy per kolom, urutan log aktif
    n_events: int
    n_cases: int
    build_s: float = 0.0


def event_log_columns(df: pd.DataFrame, resource_mapped: bool) -> list:
    """Spesifikasi kolom [(key, header, kind)]: #, case ID, activity, timestamp, resource (bila
    dipetakan), lalu atribut lain dari user_columns()."""
    first = [CASE_COL, ACT_COL, TIME_COL] + ([RES_COL] if resource_mapped and RES_COL in df.columns else [])
    spec = [(ROW_NO, ROW_NO, "int")]
    spec += [(c, HEADERS[c], "ts" if c == TIME_COL else "text") for c in first if c in df.columns]
    spec += [(c, c, "auto") for c in user_columns(df) if c not in first]
    return spec


def _column_array(s: pd.Series) -> np.ndarray:
    if pd.api.types.is_datetime64_any_dtype(s):
        return s.dt.tz_convert("UTC").dt.tz_localize(None).to_numpy() if s.dt.tz is not None else s.to_numpy()
    if pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_extension_array_dtype(s):
        return s.to_numpy()
    return s.to_numpy(dtype=object, na_value=None)


def build_event_log_data(df: pd.DataFrame, resource_mapped: bool, revision: int) -> EventLogData:
    t0 = time.perf_counter()
    spec = event_log_columns(df, resource_mapped)
    arrays = [np.arange(1, len(df) + 1, dtype=np.int64) if k == ROW_NO else _column_array(df[k])
              for k, _h, _kind in spec]
    n_cases = int(df[CASE_COL].nunique()) if len(df) else 0
    return EventLogData(revision, spec, arrays, len(df), n_cases, time.perf_counter() - t0)


def sort_permutation(arr: np.ndarray, ascending: bool) -> np.ndarray:
    """Posisi baris terurut menurut nilai mentah: stabil, kosong/NaN selalu di bawah; tipe campuran
    yang tidak bisa dibandingkan diurutkan sebagai teks.
    Kolom object: urutkan kode pd.factorize(sort=True) (hash + argsort integer stabil), jauh lebih
    cepat daripada membandingkan string baris per baris di log besar."""
    s = pd.Series(arr, copy=False)
    if s.dtype == object:
        try:
            codes, _uniq = pd.factorize(s, sort=True, use_na_sentinel=True)
        except TypeError:
            codes = None
        if codes is not None:
            na = codes < 0
            key = codes.astype(np.int64) if ascending else -codes.astype(np.int64)
            key[na] = np.iinfo(np.int64).max                 # kosong selalu di bawah
            return np.argsort(key, kind="stable")
    try:
        out = s.sort_values(ascending=ascending, kind="mergesort", na_position="last")
    except TypeError:
        out = s.sort_values(ascending=ascending, kind="mergesort", na_position="last",
                            key=lambda x: x.map(lambda v: None if v is None or pd.isna(v) else str(v)))
    return out.index.to_numpy()


def _ts_text(v) -> str:
    return MISSING if v is None or pd.isna(v) else fmt_ts(pd.Timestamp(v))


# ================================================================ model
class EventLogModel(QAbstractTableModel):
    """Model tampilan atas EventLogData + permutasi urutan (None = urutan log aktif).
    sort() tidak mengurutkan di main thread: memancarkan sort_requested(kolom, naik)."""
    sort_requested = Signal(int, bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.data_: EventLogData | None = None
        self.order: np.ndarray | None = None

    def set_data(self, data: EventLogData | None) -> None:
        self.beginResetModel()
        self.data_, self.order = data, None
        self.endResetModel()

    def set_order(self, order: np.ndarray | None) -> None:
        self.layoutAboutToBeChanged.emit()
        self.order = order
        self.layoutChanged.emit()

    def source_row(self, row: int) -> int:
        return int(self.order[row]) if self.order is not None else row

    def value(self, row: int, col: int):
        return self.data_.arrays[col][self.source_row(row)]

    def rowCount(self, parent=QModelIndex()):  # noqa: N802 - Qt
        return 0 if parent.isValid() or self.data_ is None else self.data_.n_events

    def columnCount(self, parent=QModelIndex()):  # noqa: N802 - Qt
        return 0 if parent.isValid() or self.data_ is None else len(self.data_.columns)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or self.data_ is None:
            return None
        kind = self.data_.columns[index.column()][2]
        if role in (Qt.DisplayRole, Qt.ToolTipRole):
            v = self.value(index.row(), index.column())
            text = _ts_text(v) if kind == "ts" else _cell_text(kind, v)
            if role == Qt.ToolTipRole:
                return text if len(text) > 40 else None
            return text
        if role == Qt.TextAlignmentRole:
            v = self.value(index.row(), index.column()) if kind == "auto" else None
            numeric = kind in NUMERIC_KINDS or (isinstance(v, (int, float, np.number)) and not isinstance(v, bool))
            return int(Qt.AlignRight | Qt.AlignVCenter) if numeric else None
        return None

    def headerData(self, section, orientation, role=Qt.DisplayRole):  # noqa: N802 - Qt
        if role != Qt.DisplayRole or self.data_ is None:
            return None
        if orientation == Qt.Horizontal:
            return self.data_.columns[section][1] if section < len(self.data_.columns) else None
        return None

    def sort(self, column, order=Qt.AscendingOrder):
        if self.data_ is None:
            return
        if column < 0 or column >= len(self.data_.columns):
            self.set_order(None)
            return
        self.sort_requested.emit(int(column), order in (Qt.AscendingOrder, 0))


# ================================================================ view
class EventLogView(QWidget):
    export_requested = Signal(str)     # "log" (ditangani MainWindow.export_csv)
    state_changed = Signal()           # tabel siap / urutan terpasang (dipakai test & measure_gui)

    def __init__(self, controller, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.session = controller.session
        self.visible = False
        self._building: int | None = None     # revision yang sedang dibangun
        self._sort_token = 0
        self.sorting = False
        self.last_sort_s: float | None = None

        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.lbl_title = QLabel("<b>Event log</b>")
        top.addWidget(self.lbl_title)
        top.addStretch(1)
        self.lbl_sort = QLabel()
        self.lbl_sort.setStyleSheet("color:#666")
        top.addWidget(self.lbl_sort)
        self.btn_export = QPushButton("Ekspor CSV log aktif…")
        self.btn_export.setToolTip("Ekspor seluruh log aktif (bukan hanya baris yang terlihat) ke CSV.")
        self.btn_export.clicked.connect(lambda: self.export_requested.emit("log"))
        top.addWidget(self.btn_export)
        lay.addLayout(top)
        hint = QLabel("Timestamp ditampilkan dalam UTC. Urutan awal = urutan log aktif (kolom #); klik judul "
                      "kolom untuk mengurutkan. Tampilan saja: log aktif tidak berubah.")
        hint.setStyleSheet("color:#666")
        hint.setWordWrap(True)
        lay.addWidget(hint)

        self.model = EventLogModel(self)
        self.model.sort_requested.connect(self._start_sort)
        self.table = make_table_view(self.model)
        self.table.setSelectionMode(self.table.SelectionMode.ExtendedSelection)
        self.msg = QLabel(NO_LOG)
        self.msg.setAlignment(Qt.AlignCenter)
        self.msg.setWordWrap(True)
        self.msg.setStyleSheet("color:#555;font-size:14px")
        self.pages = QStackedWidget()
        self.pages.addWidget(self.msg)
        self.pages.addWidget(self.table)
        lay.addWidget(self.pages, 1)

        controller.active_log_changed.connect(self._on_log_changed)
        controller.busy_changed.connect(lambda *_: self._update_export())
        self._update_export()

    # ---------------------------------------------------------------- status
    @property
    def ready(self) -> bool:
        d = self.model.data_
        return d is not None and d.revision == self.session.revision

    def message(self) -> str:
        return self.msg.text() if self.pages.currentWidget() is self.msg else ""

    def _show_message(self, text: str) -> None:
        self.msg.setText(text)
        self.pages.setCurrentWidget(self.msg)

    def _update_export(self) -> None:
        s = self.session
        self.btn_export.setEnabled(s.has_log and s.active is not None and not self.controller.busy)

    # ---------------------------------------------------------------- siklus hidup
    def set_visible(self, visible: bool) -> None:
        if visible == self.visible:
            return
        self.visible = visible
        if visible:
            self._update()

    def _on_log_changed(self) -> None:
        self._sort_token += 1                # sort untuk data lama dibuang
        self.sorting = False
        self.lbl_sort.clear()
        if self.model.data_ is not None and self.model.data_.revision != self.session.revision:
            self.model.set_data(None)        # lepas tabel lama (memori)
            reset_sort(self.table)
        self._update_export()
        self._update()

    def _update(self) -> None:
        s = self.session
        if not s.has_log or s.active is None:
            self.lbl_title.setText("<b>Event log</b>")
            self._show_message(NO_LOG)
            return
        if not len(s.active):
            self.lbl_title.setText("<b>Event log</b> · 0 event · 0 case")
            self._show_message(EMPTY_LOG)
            self.state_changed.emit()
            return
        if self.ready:
            self.pages.setCurrentWidget(self.table)
            return
        self._show_message(PREPARING)
        if not self.visible or self._building == s.revision:
            return
        rev, df, mapped = s.revision, s.active, s.mapping.resource is not None
        self._building = rev

        def done(data):
            if self._building == rev:
                self._building = None
            if data.revision != self.session.revision:
                return                        # log aktif sudah berubah: hasil basi dibuang
            self._install(data)

        def error(msg):
            if self._building == rev:
                self._building = None
            if rev == self.session.revision:
                self._show_message(f"Tabel event log gagal disiapkan: {msg}")

        if worker.start(lambda _p: build_event_log_data(df, mapped, rev), done, error) is None:
            self._building = None

    def _install(self, data: EventLogData) -> None:
        self.model.set_data(data)
        reset_sort(self.table)
        self.lbl_title.setText(f"<b>Event log</b> · {fmt_int(data.n_events)} event · {fmt_int(data.n_cases)} case")
        self.pages.setCurrentWidget(self.table)
        fit_columns(self.table, 300)
        self.state_changed.emit()

    # ---------------------------------------------------------------- sort (background)
    def _start_sort(self, column: int, ascending: bool) -> None:
        data = self.model.data_
        if data is None:
            return
        self._sort_token += 1
        token = self._sort_token
        self.sorting = True
        header = data.columns[column][1]
        self.lbl_sort.setText(f"Mengurutkan menurut {header}…")
        arr = data.arrays[column]
        t0 = time.perf_counter()

        def done(perm):
            if token != self._sort_token or self.model.data_ is not data:
                return                        # ada sort/log yang lebih baru
            self.sorting = False
            self.last_sort_s = time.perf_counter() - t0
            self.lbl_sort.clear()
            self.model.set_order(perm)
            self.state_changed.emit()

        def error(msg):
            if token == self._sort_token:
                self.sorting = False
                self.lbl_sort.setText(f"Gagal mengurutkan: {msg}")

        if column == 0:   # kolom # = urutan log aktif: tanpa hitung
            n = data.n_events
            done(None if ascending else np.arange(n - 1, -1, -1))
            return
        if worker.start(lambda _p: sort_permutation(arr, ascending), done, error) is None:
            self.sorting = False
            self.lbl_sort.clear()


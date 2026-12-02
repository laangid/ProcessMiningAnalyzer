"""Model tabel Qt untuk pandas DataFrame + tabel dengan kotak pencarian."""

from __future__ import annotations

import re

import pandas as pd
from PySide6.QtCore import QAbstractTableModel, QModelIndex, QRegularExpression, QSortFilterProxyModel, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QAbstractItemView, QHBoxLayout, QLabel, QLineEdit, QTableView, QVBoxLayout, QWidget

from analyzer.formatting import MISSING, fmt_dec, fmt_int, fmt_pct, fmt_ts, fmt_value

# Nama kolom yang lebih mudah dibaca di GUI
PRETTY = {
    "case:concept:name": "Case ID",
    "concept:name": "Aktivitas",
    "time:timestamp": "Timestamp (UTC)",
    "lifecycle:transition": "Lifecycle",
    "org:resource": "Resource",
    "_event_idx": "Posisi",
    "duration_days": "Durasi (hari)",
    "n_events": "Jumlah event",
    "activity": "Aktivitas",
    "n_cases": "Jumlah case",
    "jumlah_complete": "Jumlah complete",
    "total_complete": "Total complete",
    "jumlah_oleh_resource": "Complete oleh resource",
    "resource": "Resource (sama)",
    "dihitung_complete": "Dihitung (complete)?",
    "peran": "Peran dalam pola",
    "start": "Mulai",
    "end": "Selesai",
}


def _fmt(v) -> str:
    return fmt_value(v)


class DataFrameModel(QAbstractTableModel):
    def __init__(self, df: pd.DataFrame | None = None, parent=None):
        super().__init__(parent)
        self._df = pd.DataFrame()
        self._cache = []
        self._header_labels: dict | None = None     # None: label PRETTY; dict: label per kolom
        self.set_df(df if df is not None else pd.DataFrame())

    def set_header_labels(self, labels: dict | None) -> None:
        """Timpa label header horizontal per nama kolom (kolom tanpa entri: nama asli).
        None = kembali ke label bawaan (PRETTY)."""
        self._header_labels = None if labels is None else dict(labels)
        if len(self._df.columns):
            self.headerDataChanged.emit(Qt.Horizontal, 0, len(self._df.columns) - 1)

    def set_df(self, df: pd.DataFrame):
        self.beginResetModel()
        self._df = df.reset_index(drop=True)
        self._raw = self._df.to_numpy(dtype=object) if len(self._df.columns) else []
        self.endResetModel()

    @property
    def df(self) -> pd.DataFrame:
        return self._df

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._df)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._df.columns)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        v = self._raw[index.row()][index.column()]
        if role == Qt.DisplayRole:
            return _fmt(v)
        if role == Qt.UserRole:  # untuk sorting numerik
            if isinstance(v, pd.Timestamp):
                return v.value
            if v is None or (not isinstance(v, str) and pd.isna(v)):
                return ""
            return v
        if role == Qt.TextAlignmentRole and isinstance(v, (int, float)) and not isinstance(v, bool):
            return int(Qt.AlignRight | Qt.AlignVCenter)
        return None

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role != Qt.DisplayRole:
            return None
        if orientation == Qt.Horizontal:
            name = str(self._df.columns[section])
            if self._header_labels is not None:
                return self._header_labels.get(self._df.columns[section], name)
            return PRETTY.get(name, name)
        return str(section + 1)


class SearchableTable(QWidget):
    """QTableView + kotak pencarian (mencari di semua kolom)."""

    def __init__(self, title: str = "", placeholder: str = "Cari...", parent=None):
        super().__init__(parent)
        self.model = DataFrameModel()
        self.proxy = QSortFilterProxyModel(self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setFilterKeyColumn(-1)
        self.proxy.setFilterCaseSensitivity(Qt.CaseInsensitive)
        self.proxy.setSortRole(Qt.UserRole)

        self.view = QTableView()
        self.view.setModel(self.proxy)
        self.view.setSortingEnabled(True)
        self.view.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.view.setSelectionMode(QAbstractItemView.SingleSelection)
        self.view.setAlternatingRowColors(True)
        self.view.verticalHeader().setDefaultSectionSize(22)

        self.search = QLineEdit()
        self.search.setPlaceholderText(placeholder)
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._on_search)
        self.info = QLabel("")
        self.info.setStyleSheet("color:#666")

        top = QHBoxLayout()
        if title:
            lbl = QLabel(f"<b>{title}</b>")
            top.addWidget(lbl)
        top.addWidget(self.search, 1)
        top.addWidget(self.info)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(top)
        lay.addWidget(self.view)

    def set_df(self, df: pd.DataFrame):
        self.model.set_df(df)
        # tampilkan sesuai urutan data asli (urutan trace) sampai pengguna klik header
        self.proxy.sort(-1)
        self.view.horizontalHeader().setSortIndicator(-1, Qt.AscendingOrder)
        self.view.resizeColumnsToContents()
        for c in range(self.model.columnCount()):
            if self.view.columnWidth(c) > 380:
                self.view.setColumnWidth(c, 380)
        self._update_info()

    def _on_search(self, text: str):
        self.proxy.setFilterKeyColumn(-1)
        self.proxy.setFilterRegularExpression(
            QRegularExpression(re.escape(text), QRegularExpression.CaseInsensitiveOption))
        self._update_info()

    def filter_exact(self, column: int, value: str):
        """Tampilkan hanya baris yang nilai kolomnya persis sama (dipakai untuk bukti per case)."""
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.proxy.setFilterKeyColumn(column)
        self.proxy.setFilterRegularExpression(QRegularExpression("^" + re.escape(value) + "$"))
        self._update_info()

    def clear_filter(self):
        self.search.clear()
        self._on_search("")

    def _update_info(self):
        self.info.setText(f"{fmt_int(self.proxy.rowCount())} / {fmt_int(self.model.rowCount())} baris")

    def selected_value(self, column: int = 0):
        idx = self.view.selectionModel().selectedRows(column) if self.view.selectionModel() else []
        if not idx:
            return None
        src = self.proxy.mapToSource(idx[0])
        return self.model.df.iat[src.row(), column]


# ================================================================ model tabel berkolom (statistik, case)
EMPTY_TEXT = "(kosong)"
NUMERIC_KINDS = {"int", "dec", "pct", "days"}


def _cell_text(kind: str, v) -> str:
    if kind == "value":
        if v is None or (not isinstance(v, (list, tuple)) and pd.isna(v)):
            return EMPTY_TEXT
        return fmt_value(v)
    if kind == "seq":
        return " → ".join(str(a) for a in v) if isinstance(v, (list, tuple)) else fmt_value(v)
    if v is None or (not isinstance(v, (list, tuple)) and pd.isna(v)):
        return MISSING if kind in NUMERIC_KINDS or kind == "ts" else ""
    if kind == "int":
        return fmt_int(v)
    if kind in ("dec", "days"):
        return fmt_dec(v)
    if kind == "pct":
        return fmt_pct(v)
    if kind == "ts":
        return fmt_ts(v)
    return fmt_value(v) if kind == "auto" else str(v)


_FRAME_ROLES = {Qt.DisplayRole, Qt.ToolTipRole, Qt.TextAlignmentRole, Qt.ForegroundRole}


class FrameTableModel(QAbstractTableModel):
    """Model tabel untuk DataFrame dengan spesifikasi kolom [(key, header, kind)].

    - Teks sel diformat lazy (gaya Indonesia) di data(); nilai mentah tidak diubah.
    - sort() mengurutkan nilai MENTAH dengan pandas (angka numerik, NaN/kosong selalu di
      bawah, stabil). Kolom -1 = urutan asli. Tanpa QSortFilterProxyModel supaya tetap
      cepat untuk puluhan ribu baris.
    kind: text · int · dec · pct · days · ts · value (nilai atribut, kosong -> "(kosong)")
          · seq (tuple aktivitas, dipisah " → ") · auto (format menurut tipe nilai)
    """

    def __init__(self, columns: list | None = None, parent=None):
        super().__init__(parent)
        self._spec = list(columns or [])
        self._base = pd.DataFrame()
        self._df = pd.DataFrame()
        self._arrays: list = []

    # ---------------------------------------------------------------- data
    def set_columns(self, columns: list) -> None:
        self.beginResetModel()
        self._spec = list(columns)
        self._load(self._base)
        self.endResetModel()

    def set_frame(self, df: pd.DataFrame, columns: list | None = None) -> None:
        self.beginResetModel()
        if columns is not None:
            self._spec = list(columns)
        self._base = df.reset_index(drop=True)
        self._load(self._base)
        self.endResetModel()

    def clear(self) -> None:
        self.set_frame(pd.DataFrame(columns=[k for k, _, _ in self._spec]))

    def _load(self, df: pd.DataFrame) -> None:
        self._df = df
        self._arrays = [df[k].to_numpy(dtype=object) if k in df.columns else [None] * len(df)
                        for k, _, _ in self._spec]

    @property
    def frame(self) -> pd.DataFrame:
        """DataFrame dalam urutan tampilan saat ini."""
        return self._df

    def row_record(self, row: int):
        return self._df.iloc[row] if 0 <= row < len(self._df) else None

    # ---------------------------------------------------------------- Qt
    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._df)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._spec)

    def data(self, index, role=Qt.DisplayRole):
        if role not in _FRAME_ROLES or not index.isValid():
            return None
        kind = self._spec[index.column()][2]
        if role in (Qt.DisplayRole, Qt.ToolTipRole):
            text = _cell_text(kind, self._arrays[index.column()][index.row()])
            if role == Qt.ToolTipRole:
                return text if len(text) > 40 else None
            return text
        if role == Qt.TextAlignmentRole and kind in NUMERIC_KINDS:
            return int(Qt.AlignRight | Qt.AlignVCenter)
        if role == Qt.ForegroundRole and kind == "value":
            v = self._arrays[index.column()][index.row()]
            if v is None or (not isinstance(v, (list, tuple)) and pd.isna(v)):
                return QColor("#888")
        return None

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role != Qt.DisplayRole:
            return None
        if orientation == Qt.Horizontal:
            return self._spec[section][1] if section < len(self._spec) else None
        return fmt_int(section + 1)

    def sort(self, column, order=Qt.AscendingOrder):
        self.layoutAboutToBeChanged.emit()
        if column < 0 or column >= len(self._spec) or self._spec[column][0] not in self._base.columns:
            df = self._base
        else:
            key, _, kind = self._spec[column]
            asc = order in (Qt.AscendingOrder, 0)
            df = self._base
            if kind == "seq":
                df = df.sort_values(key, ascending=asc, kind="mergesort", na_position="last",
                                    key=lambda s: s.map(lambda t: " → ".join(map(str, t)) if isinstance(t, tuple)
                                                        else str(t)))
            else:
                try:
                    df = df.sort_values(key, ascending=asc, kind="mergesort", na_position="last")
                except TypeError:   # tipe campuran -> urut sebagai teks, kosong tetap di bawah
                    df = df.sort_values(key, ascending=asc, kind="mergesort", na_position="last",
                                        key=lambda s: s.map(lambda v: None if v is None or
                                                            (not isinstance(v, (list, tuple)) and pd.isna(v))
                                                            else str(v)))
        self._load(df)
        self.layoutChanged.emit()


def make_table_view(model: QAbstractTableModel, sortable: bool = True) -> QTableView:
    view = QTableView()
    view.setModel(model)
    view.setSelectionBehavior(QAbstractItemView.SelectRows)
    view.setSelectionMode(QAbstractItemView.SingleSelection)
    view.setAlternatingRowColors(True)
    view.setWordWrap(False)
    view.verticalHeader().setDefaultSectionSize(22)
    view.horizontalHeader().setStretchLastSection(True)
    if sortable:
        view.horizontalHeader().setSortIndicator(-1, Qt.AscendingOrder)
        view.setSortingEnabled(True)
    return view


RESIZE_SAMPLE_ROWS = 100


def fit_columns(view: QTableView, max_width: int = 380) -> None:
    """Lebar kolom dari sampel baris teratas (cepat untuk tabel puluhan ribu baris)."""
    view.horizontalHeader().setResizeContentsPrecision(RESIZE_SAMPLE_ROWS)
    view.resizeColumnsToContents()
    for c in range(view.model().columnCount()):
        if view.columnWidth(c) > max_width:
            view.setColumnWidth(c, max_width)


def reset_sort(view: QTableView) -> None:
    """Kembali ke urutan asli data (tanpa indikator sort)."""
    view.horizontalHeader().setSortIndicator(-1, Qt.AscendingOrder)

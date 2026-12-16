"""Tab Perbandingan: riwayat run discovery berdampingan (baris = parameter, kolom = run).

Isinya arsip catatan run yang sudah selesai (analyzer/run_history.py), bukan model aktif.
"""

from __future__ import annotations

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QHeaderView, QLabel, QMessageBox,
                               QPushButton, QTableView, QVBoxLayout, QWidget)

from analyzer.formatting import fmt_int
from analyzer.run_history import comparison_rows, logs_differ

from .session import SessionController

EMPTY_TEXT = "Belum ada run. Jalankan discovery di tab Discovery."
DIFFER_TEXT = "Run memakai log/filter berbeda — bandingkan dengan hati-hati."
CLEAR_TITLE = "Kosongkan riwayat"
COLUMN_WIDTH = 230


class ComparisonModel(QAbstractTableModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.entries: tuple = ()
        self.rows: list = []

    def set_entries(self, entries) -> None:
        self.beginResetModel()
        self.entries = tuple(entries)
        self.rows = comparison_rows(self.entries) if self.entries else []
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.entries)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        if role in (Qt.DisplayRole, Qt.ToolTipRole):
            return self.rows[index.row()][1][index.column()]
        if role == Qt.TextAlignmentRole:
            return int(Qt.AlignLeft | Qt.AlignTop)
        return None

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role != Qt.DisplayRole:
            return None
        if orientation == Qt.Horizontal:
            return self.entries[section].title
        return self.rows[section][0]

    def text(self, label: str, column: int) -> str:
        return dict(self.rows)[label][column]


class ComparisonView(QWidget):
    export_requested = Signal()

    def __init__(self, controller: SessionController, parent=None):
        super().__init__(parent)
        self.controller = controller

        lay = QVBoxLayout(self)
        self.lbl_info = QLabel()
        self.lbl_info.setWordWrap(True)
        lay.addWidget(self.lbl_info)
        self.lbl_warning = QLabel(DIFFER_TEXT)
        self.lbl_warning.setWordWrap(True)
        self.lbl_warning.setStyleSheet("color:#8a5a00;font-weight:bold")
        lay.addWidget(self.lbl_warning)

        self.model = ComparisonModel(self)
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setWordWrap(True)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectColumns)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.setDefaultSectionSize(COLUMN_WIDTH)
        header.sectionResized.connect(lambda *_: self.table.resizeRowsToContents())
        lay.addWidget(self.table, 1)

        row = QHBoxLayout()
        self.btn_remove = QPushButton("Hapus run terpilih")
        self.btn_remove.clicked.connect(self.remove_selected)
        self.btn_clear = QPushButton(CLEAR_TITLE)
        self.btn_clear.clicked.connect(self.clear_history)
        self.btn_export = QPushButton("Ekspor CSV…")
        self.btn_export.clicked.connect(self.export_requested.emit)
        for b in (self.btn_remove, self.btn_clear, self.btn_export):
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)

        controller.history_changed.connect(self.refresh)
        controller.busy_changed.connect(lambda *_: self.update_enabled())
        self.table.selectionModel().selectionChanged.connect(lambda *_: self.update_enabled())
        self.refresh()

    def refresh(self) -> None:
        entries = self.controller.history.entries
        self.model.set_entries(entries)
        self.table.resizeRowsToContents()
        self.table.setVisible(bool(entries))
        self.lbl_info.setText(f"{fmt_int(len(entries))} run. Klik judul kolom untuk memilih run."
                              if entries else EMPTY_TEXT)
        self.lbl_warning.setVisible(logs_differ(entries))
        self.update_enabled()

    def selected_numbers(self) -> list:
        columns = sorted({i.column() for i in self.table.selectionModel().selectedIndexes()})
        return [self.model.entries[c].number for c in columns]

    def update_enabled(self) -> None:
        free = not self.controller.busy
        has = len(self.controller.history) > 0
        self.btn_remove.setEnabled(free and bool(self.selected_numbers()))
        self.btn_clear.setEnabled(free and has)
        self.btn_export.setEnabled(free and has)

    def remove_selected(self) -> None:
        self.controller.remove_runs(self.selected_numbers())

    def clear_history(self) -> None:
        answer = QMessageBox.question(self, CLEAR_TITLE, "Hapus semua run dari riwayat?",
                                      QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer == QMessageBox.Yes:
            self.controller.clear_history()

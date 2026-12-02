"""Pemilih nilai (checkable) untuk editor filter, dipakai ulang semua tipe filter.

Tiga lapis:
- `ValueCatalog` (tanpa Qt): SEMUA nilai unik satu kolom log ternormalisasi (sebelum filter
  apa pun, seperti Disco) dari analyzer.stats.value_frequency(limit=None), urut frekuensi
  event menurun. Nilai kosong = sentinel EMPTY, tampil "(kosong)". Pencarian teks biasa
  (regex=False), tidak peka huruf besar/kecil, atas seluruh nilai unik; hasil yang
  ditampilkan dibatasi MAX_SHOWN baris.
- `ValueCatalogStore` (QObject): membangun catalog di background sekali per (log, kolom)
  dan menyimpannya. Cache terpisah dari cache log aktif: kuncinya identitas log
  ternormalisasi, jadi Apply filter tidak membuangnya; log/mapping baru membuangnya.
- `ValuePickerModel` + widget `ValuePicker`: tabel ☐ · Nilai · Frekuensi event · Case,
  kotak Cari… (debounce 250 ms), Pilih semua / Kosongkan / Balik pilihan (hanya baris
  yang sedang tampil). Pilihan disimpan sebagai HIMPUNAN NILAI (bukan nomor baris), jadi
  pilihan di luar tampilan (hasil cari lain / di luar 10.000 teratas) tetap tersimpan.
  Kunci pilihan = (tipe, nilai), sama dengan filters.clean_values ("20" ≠ 20).
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import numpy as np
import pandas as pd
from PySide6.QtCore import QAbstractTableModel, QModelIndex, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QLabel, QLineEdit, QPushButton, QStackedWidget, QVBoxLayout,
                               QWidget)

from analyzer.filters import EMPTY, clean_value, value_text
from analyzer.formatting import fmt_int, fmt_seconds
from analyzer.stats import MAX_ATTRIBUTE_VALUES, value_frequency

from . import worker
from .table_model import fit_columns, make_table_view

MAX_SHOWN = MAX_ATTRIBUTE_VALUES
SEARCH_DEBOUNCE_MS = 250
LOADING = "Memuat nilai…"
SEARCH_U_MIN = 1_000                     # jalur np.strings hanya untuk kolom besar
SEARCH_U_MAX_BYTES = 256 * 2 ** 20       # batas memori array <U


def value_key(v) -> tuple:
    """Kunci himpunan pilihan: tipe ikut menentukan (konsisten dengan filters.clean_values)."""
    return (type(v).__name__, v)


# ================================================================ catalog (tanpa Qt)
@dataclass
class ValueCatalog:
    column: str
    values: np.ndarray        # object: nilai filter (clean_value; kosong = EMPTY)
    texts: np.ndarray         # object: teks tampilan
    n_events: np.ndarray
    n_cases: np.ndarray
    seconds: float = 0.0

    def __post_init__(self):
        self._lower: pd.Series | None = None      # jalur umum (pandas, object)
        self._lower_u: np.ndarray | None = None   # jalur cepat: teks ASCII sebagai array <U huruf kecil

    @property
    def n_values(self) -> int:
        return len(self.values)

    @property
    def truncated(self) -> bool:
        return self.n_values > MAX_SHOWN

    def prepare_search(self) -> None:
        """Siapkan teks huruf kecil (sekali). Dipanggil di background untuk kolom besar.

        Kolom besar ASCII (mis. EventID) memakai np.strings (ufunc yang melepas GIL, jadi GUI
        tidak tersendat); hasilnya identik dengan str.lower() Python untuk teks ASCII. Kolom
        lain memakai pandas .str.lower() (aturan huruf kecil Unicode Python apa adanya).
        """
        if self._lower is not None or self._lower_u is not None:
            return
        t = self.texts
        width = max(map(len, t), default=0)
        if (len(t) >= SEARCH_U_MIN and width and width * 4 * len(t) <= SEARCH_U_MAX_BYTES
                and all(s.isascii() and "\x00" not in s for s in t)):
            self._lower_u = np.strings.lower(t.astype(f"<U{width}"))
        else:
            self._lower = pd.Series(t, dtype=object).str.lower()

    def search(self, text: str, limit: int = MAX_SHOWN) -> tuple:
        """-> (indeks baris yang tampil (maks `limit`, urut frekuensi), jumlah total yang cocok).

        Teks biasa (regex=False), tidak peka huruf besar/kecil: '?', '(', '+' aman.
        """
        text = (text or "").strip()
        if not text:
            return np.arange(min(self.n_values, limit)), self.n_values
        self.prepare_search()
        needle = text.lower()
        if self._lower_u is not None:
            # teks ASCII tanpa NUL tidak mungkin memuat needle non-ASCII atau ber-NUL
            mask = (np.strings.find(self._lower_u, needle) >= 0) if needle.isascii() and "\x00" not in needle \
                else np.zeros(self.n_values, dtype=bool)
        else:
            mask = self._lower.str.contains(needle, regex=False, na=False).to_numpy(dtype=bool)
        hits = np.flatnonzero(mask)
        return hits[:limit], len(hits)


def _clean_fast(arr) -> list:
    # string tidak kosong sudah bersih (value_frequency membuang string kosong/spasi)
    return [v if type(v) is str else clean_value(v) for v in arr]


def build_catalog(df: pd.DataFrame, column: str) -> ValueCatalog:
    t0 = time.perf_counter()
    vs = value_frequency(df, column, limit=None)
    t = vs.table
    vals = [EMPTY if e else v for v, e in zip(_clean_fast(t["value"].to_numpy(dtype=object)),
                                              t["is_empty"].to_numpy(dtype=bool))]
    values = np.empty(len(vals), dtype=object)
    values[:] = vals
    texts = np.empty(len(vals), dtype=object)
    texts[:] = [v if type(v) is str else value_text(v) for v in vals]
    cat = ValueCatalog(column=column, values=values, texts=texts,
                       n_events=t["n_events"].to_numpy(dtype=np.int64), n_cases=t["n_cases"].to_numpy(dtype=np.int64))
    cat.prepare_search()          # sekali, di background: pencarian pertama tidak menunggu
    cat.seconds = time.perf_counter() - t0
    return cat


# ================================================================ store (background + cache per log)
class ValueCatalogStore(QObject):
    """Catalog per kolom atas log TERNORMALISASI (bukan log aktif).

    ready(column) / failed(column, msg) dipancarkan untuk log yang masih sama. Hasil untuk
    log lama (log/mapping berganti selama hitungan) dibuang. `synchronous=True` membangun
    catalog langsung di thread pemanggil (dipakai test).
    """
    ready = Signal(str)
    failed = Signal(str, str)

    def __init__(self, session, parent=None, synchronous: bool = False):
        super().__init__(parent)
        self.session = session
        self.synchronous = synchronous
        self._norm = None
        self._cache: dict = {}
        self._running: set = set()

    def _check_log(self) -> None:
        if self._norm is not self.session.normalized:
            self._norm = self.session.normalized
            self._cache.clear()
            self._running.clear()

    def get(self, column: str) -> ValueCatalog | None:
        self._check_log()
        return self._cache.get(column)

    def request(self, column: str) -> None:
        self._check_log()
        norm = self._norm
        if norm is None or not column:
            return
        if column in self._cache:
            self.ready.emit(column)
            return
        if column in self._running:
            return
        if self.synchronous:
            try:
                self._cache[column] = build_catalog(norm.df, column)
            except Exception as exc:  # noqa: BLE001 - pesan ke pengguna
                self.failed.emit(column, f"{type(exc).__name__}: {exc}")
                return
            self.ready.emit(column)
            return
        self._running.add(column)
        df = norm.df

        def done(cat):
            if self._norm is not norm:
                return                  # log sudah berganti: hasil basi dibuang
            self._running.discard(column)
            self._cache[column] = cat
            self.ready.emit(column)

        def error(msg):
            if self._norm is not norm:
                return
            self._running.discard(column)
            self.failed.emit(column, msg)

        worker.start(lambda _p: build_catalog(df, column), done, error)


# ================================================================ model
class ValuePickerModel(QAbstractTableModel):
    HEADERS = ["", "Nilai", "Frekuensi event", "Case"]
    selection_changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.catalog: ValueCatalog | None = None
        self.rows = np.array([], dtype=np.int64)    # indeks catalog yang tampil
        self.n_matches = 0
        self.search_text = ""
        self._selected: dict = {}                    # value_key -> nilai (urutan dipilih)
        self._visible_keys: set = set()

    # ---------------------------------------------------------------- data
    def set_catalog(self, catalog: ValueCatalog | None) -> None:
        self.catalog = catalog
        self.apply_search(self.search_text)

    def apply_search(self, text: str, result: tuple | None = None) -> None:
        """Tampilkan hasil cari `text`. `result` = (rows, n_matches) bila sudah dihitung (background)."""
        self.beginResetModel()
        self.search_text = text or ""
        if self.catalog is None:
            self.rows, self.n_matches = np.array([], dtype=np.int64), 0
        else:
            self.rows, self.n_matches = result if result is not None else self.catalog.search(self.search_text)
        self._visible_keys = {value_key(v) for v in self._visible_values()}
        self.endResetModel()
        self.selection_changed.emit()

    def _visible_values(self) -> list:
        return [] if self.catalog is None else list(self.catalog.values[self.rows])

    # ---------------------------------------------------------------- pilihan
    def set_selected(self, values) -> None:
        self._selected = {value_key(v): v for v in values}
        self._changed()

    def selected_values(self) -> tuple:
        return tuple(self._selected.values())

    def is_selected(self, v) -> bool:
        return value_key(v) in self._selected

    def toggle_row(self, row: int) -> None:
        if not 0 <= row < len(self.rows):
            return
        v = self.catalog.values[self.rows[row]]
        k = value_key(v)
        if k in self._selected:
            del self._selected[k]
        else:
            self._selected[k] = v
        self._changed()

    def select_visible(self) -> None:
        for v in self._visible_values():
            self._selected.setdefault(value_key(v), v)
        self._changed()

    def clear_visible(self) -> None:
        for v in self._visible_values():
            self._selected.pop(value_key(v), None)
        self._changed()

    def invert_visible(self) -> None:
        for v in self._visible_values():
            k = value_key(v)
            if k in self._selected:
                del self._selected[k]
            else:
                self._selected[k] = v
        self._changed()

    @property
    def n_selected(self) -> int:
        return len(self._selected)

    @property
    def n_selected_hidden(self) -> int:
        """Nilai terpilih yang tidak ada di baris yang sedang tampil."""
        return sum(1 for k in self._selected if k not in self._visible_keys)

    def _changed(self) -> None:
        if len(self.rows):
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.rows) - 1, 0), [Qt.CheckStateRole])
        self.selection_changed.emit()

    # ---------------------------------------------------------------- Qt
    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else 4

    def flags(self, index):
        f = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        return f | Qt.ItemIsUserCheckable if index.column() == 0 else f

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or self.catalog is None:
            return None
        i, col = int(self.rows[index.row()]), index.column()
        if col == 0:
            if role == Qt.CheckStateRole:
                return Qt.Checked if value_key(self.catalog.values[i]) in self._selected else Qt.Unchecked
            return None
        if role in (Qt.DisplayRole, Qt.ToolTipRole):
            if col == 1:
                text = self.catalog.texts[i]
                return text if role == Qt.DisplayRole or len(text) > 40 else None
            if role == Qt.DisplayRole:
                return fmt_int(self.catalog.n_events[i] if col == 2 else self.catalog.n_cases[i])
            return None
        if role == Qt.TextAlignmentRole and col >= 2:
            return int(Qt.AlignRight | Qt.AlignVCenter)
        if role == Qt.ForegroundRole and col == 1 and self.catalog.values[i] is EMPTY:
            return QColor("#888")
        return None

    def setData(self, index, value, role=Qt.EditRole):
        if role == Qt.CheckStateRole and index.isValid() and index.column() == 0:
            try:
                want = Qt.CheckState(value) == Qt.Checked
            except (TypeError, ValueError):
                want = bool(value)
            if want != (value_key(self.catalog.values[self.rows[index.row()]]) in self._selected):
                self.toggle_row(index.row())
            return True
        return False

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role != Qt.DisplayRole:
            return None
        return self.HEADERS[section] if orientation == Qt.Horizontal else fmt_int(section + 1)


# ================================================================ widget
class ValuePicker(QWidget):
    """Pemilih nilai satu kolom. `selection_changed` dipancarkan setiap pilihan berubah."""
    selection_changed = Signal()

    def __init__(self, store: ValueCatalogStore, parent=None):
        super().__init__(parent)
        self.store = store
        self.column: str | None = None
        self._search_token = 0
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)

        top = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Cari…")
        self.search.setClearButtonEnabled(True)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(SEARCH_DEBOUNCE_MS)
        self._timer.timeout.connect(lambda: self.search_now(self.search.text()))
        self.search.textChanged.connect(lambda _t: self._timer.start())
        top.addWidget(self.search, 1)
        lay.addLayout(top)
        buttons = QHBoxLayout()
        self.btn_all = QPushButton("Pilih semua")
        self.btn_none = QPushButton("Kosongkan")
        self.btn_invert = QPushButton("Balik pilihan")
        for b, tip in ((self.btn_all, "Pilih semua baris yang sedang tampil."),
                       (self.btn_none, "Hapus pilihan pada baris yang sedang tampil."),
                       (self.btn_invert, "Balik pilihan pada baris yang sedang tampil.")):
            b.setToolTip(tip)
            buttons.addWidget(b)
        buttons.addStretch(1)
        lay.addLayout(buttons)

        self.model = ValuePickerModel(self)
        self.view = make_table_view(self.model, sortable=False)
        self.view.setSelectionMode(QAbstractItemView.NoSelection)
        self.view.clicked.connect(self._on_click)
        self.msg = QLabel()
        self.msg.setAlignment(Qt.AlignCenter)
        self.msg.setWordWrap(True)
        self.msg.setStyleSheet("color:#555")
        self.pages = QStackedWidget()
        self.pages.addWidget(self.msg)
        self.pages.addWidget(self.view)
        lay.addWidget(self.pages, 1)
        self.lbl_info = QLabel()
        self.lbl_info.setWordWrap(True)
        self.lbl_info.setStyleSheet("color:#555")
        lay.addWidget(self.lbl_info)

        self.btn_all.clicked.connect(self.model.select_visible)
        self.btn_none.clicked.connect(self.model.clear_visible)
        self.btn_invert.clicked.connect(self.model.invert_visible)
        self.model.selection_changed.connect(self._on_selection_changed)
        store.ready.connect(self._on_ready)
        store.failed.connect(self._on_failed)
        self._set_message("Pilih kolom terlebih dahulu.")

    # ---------------------------------------------------------------- API
    def set_column(self, column: str | None) -> None:
        """Ganti kolom. Pilihan TIDAK diubah (pemanggil yang memutuskan lewat set_selected)."""
        self.column = column
        self._timer.stop()
        self._search_token += 1
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.model.search_text = ""
        self.model.set_catalog(None)
        if not column:
            self._set_message("Pilih kolom terlebih dahulu.")
            return
        cat = self.store.get(column)
        if cat is not None:
            self._show_catalog(cat)
        else:
            self._set_message(f"{LOADING}\n({column})")
            self.store.request(column)

    def set_selected(self, values) -> None:
        self.model.set_selected(values)

    def selected_values(self) -> tuple:
        return self.model.selected_values()

    def is_loading(self) -> bool:
        return bool(self.column) and self.model.catalog is None

    def search_now(self, text: str) -> None:
        """Terapkan pencarian sekarang (tanpa debounce). Kolom besar -> dicari di background."""
        self._timer.stop()
        cat = self.model.catalog
        if cat is None:
            return
        self._search_token += 1
        token = self._search_token
        if not cat.truncated or self.store.synchronous:
            self.model.apply_search(text)
            return
        self.lbl_info.setText(f"Mencari \"{text}\"…")

        def done(result):
            if token == self._search_token and self.model.catalog is cat:
                self.model.apply_search(text, result)
        worker.start(lambda _p: cat.search(text), done, lambda m: self.lbl_info.setText("Pencarian gagal: " + m))

    # ---------------------------------------------------------------- slot
    def _on_ready(self, column: str) -> None:
        if column == self.column and self.model.catalog is None:
            cat = self.store.get(column)
            if cat is not None:
                self._show_catalog(cat)

    def _on_failed(self, column: str, msg: str) -> None:
        if column == self.column:
            self._set_message(f"Nilai kolom '{column}' gagal dimuat:\n{msg.splitlines()[0]}")

    def _on_click(self, index) -> None:
        if index.column() > 0:
            self.model.toggle_row(index.row())

    def _on_selection_changed(self) -> None:
        self._update_info()
        self.selection_changed.emit()

    # ---------------------------------------------------------------- tampilan
    def _set_message(self, text: str) -> None:
        self.msg.setText(text)
        self.pages.setCurrentWidget(self.msg)
        self.lbl_info.setText("")
        for w in (self.search, self.btn_all, self.btn_none, self.btn_invert):
            w.setEnabled(False)

    def _show_catalog(self, cat: ValueCatalog) -> None:
        self.model.set_catalog(cat)
        self.pages.setCurrentWidget(self.view)
        for w in (self.search, self.btn_all, self.btn_none, self.btn_invert):
            w.setEnabled(True)
        fit_columns(self.view, 240)
        self.view.setColumnWidth(0, 28)
        self._update_info()

    def _update_info(self) -> None:
        m, cat = self.model, self.model.catalog
        if cat is None:
            return
        parts = [f"{fmt_int(m.n_selected)} dari {fmt_int(cat.n_values)} nilai dipilih."]
        if m.n_selected_hidden:
            parts.append(f"+{fmt_int(m.n_selected_hidden)} nilai terpilih di luar daftar.")
        if m.search_text.strip():
            parts.append(f"Cari \"{m.search_text.strip()}\": {fmt_int(m.n_matches)} nilai cocok"
                         + (f", menampilkan {fmt_int(len(m.rows))} pertama." if m.n_matches > len(m.rows) else "."))
        elif cat.truncated:
            parts.append(f"Menampilkan {fmt_int(len(m.rows))} nilai teratas dari {fmt_int(cat.n_values)} "
                         "(urut frekuensi event). Gunakan Cari… untuk menemukan nilai lain.")
        parts.append(f"Dimuat dalam {fmt_seconds(cat.seconds)}.")
        self.lbl_info.setText(" ".join(parts))

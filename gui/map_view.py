"""Tab Map: kontrol (metrik, slider Aktivitas & Path, ringkasan) di kiri, peta di kanan.

Semua hitungan/render ada di MapController; view hanya meneruskan setelan dan menampilkan
`controller.state`.
- Slider Aktivitas: label "k dari n" ikut saat digeser; hitung saat slider dilepas
  (keyboard, roda, klik alur, spinbox: debounce DEBOUNCE_MS).
- Slider Path & metrik: langsung (render ulang tanpa hitung ulang).
"""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (QComboBox, QFrame, QGroupBox, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSlider,
                               QSpinBox, QSplitter, QVBoxLayout, QWidget)

from analyzer.formatting import fmt_int, fmt_seconds
from analyzer.process_map import METRICS

from .discovery_view import zoom_toolbar
from .graph_viewer import GraphViewer
from .map_controller import MapController

LEFT_WIDTH = 300
DEBOUNCE_MS = 250
DFG_NOTE = ("Peta proses = directly-follows graph (DFG) dari log aktif, bukan model formal; "
            "tidak dipakai untuk soundness/metrik.")
SLIDER_NOTE = ("Slider bukan filter: log aktif tidak berubah. Path yang melewati aktivitas tersembunyi "
               "digabung. Aktivitas 0% = aktivitas paling sering, bukan varian paling sering.")
PNG_FALLBACK_NOTE = "SVG tidak terbaca oleh QtSvg; ditampilkan sebagai PNG (Graphviz)."
_GROUPS = (("freq", "Frekuensi"), ("perf", "Performa"))


def metric_combo() -> QComboBox:
    """Satu combo dengan judul grup yang tidak bisa dipilih."""
    combo = QComboBox()
    model = QStandardItemModel(combo)
    for kind, title in _GROUPS:
        header = QStandardItem(title)
        header.setFlags(Qt.NoItemFlags)
        model.appendRow(header)
        for key, (metric_kind, label) in METRICS.items():
            if metric_kind == kind:
                item = QStandardItem(label)
                item.setData(key, Qt.UserRole)
                model.appendRow(item)
    combo.setModel(model)
    combo.setCurrentIndex(1)
    return combo


def _percent_row(value: int):
    row = QHBoxLayout()
    slider = QSlider(Qt.Horizontal)
    slider.setRange(0, 100)
    slider.setPageStep(10)
    slider.setValue(value)
    spin = QSpinBox()
    spin.setRange(0, 100)
    spin.setSuffix("%")
    spin.setValue(value)
    spin.setKeyboardTracking(False)       # angka diketik dipakai setelah Enter / pindah fokus
    row.addWidget(slider, 1)
    row.addWidget(spin)
    return row, slider, spin


def _set_silently(widget, value: int) -> None:
    widget.blockSignals(True)
    widget.setValue(value)
    widget.blockSignals(False)


def _note(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setWordWrap(True)
    lbl.setStyleSheet("color:#666;font-size:11px")
    return lbl


class MapView(QWidget):
    export_requested = Signal(str)     # "png" / "svg"

    def __init__(self, map_ctl: MapController, parent=None):
        super().__init__(parent)
        self.ctl = map_ctl
        self._displayed = None            # MapResult yang sedang ada di viewer

        # ---------------------------------------------------------- kolom kiri
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(4, 2, 4, 2)
        ll.setSpacing(6)

        g_metric = QGroupBox("Metrik")
        gl = QVBoxLayout(g_metric)
        self.combo_metric = metric_combo()
        gl.addWidget(self.combo_metric)
        ll.addWidget(g_metric)

        g_act = QGroupBox("Aktivitas")
        al = QVBoxLayout(g_act)
        row, self.slider_activities, self.spin_activities = _percent_row(map_ctl.activities_pct)
        al.addLayout(row)
        self.lbl_k = QLabel()
        al.addWidget(self.lbl_k)
        ll.addWidget(g_act)

        g_path = QGroupBox("Path")
        pl = QVBoxLayout(g_path)
        row, self.slider_paths, self.spin_paths = _percent_row(map_ctl.paths_pct)
        pl.addLayout(row)
        ll.addWidget(g_path)

        self.lbl_status = QLabel()
        self.lbl_status.setWordWrap(True)
        self.lbl_status.setStyleSheet("color:#8a5a00")
        ll.addWidget(self.lbl_status)
        self.lbl_summary = QLabel()
        self.lbl_summary.setWordWrap(True)
        self.lbl_summary.setTextInteractionFlags(Qt.TextSelectableByMouse)
        ll.addWidget(self.lbl_summary)
        ll.addWidget(_note(DFG_NOTE))
        ll.addWidget(_note(SLIDER_NOTE))
        ll.addStretch(1)
        buttons = QHBoxLayout()
        self.export_buttons = {}
        for fmt in ("png", "svg"):
            b = QPushButton(f"Ekspor {fmt.upper()}…")
            b.clicked.connect(lambda _c=False, f=fmt: self.export_requested.emit(f))
            buttons.addWidget(b)
            self.export_buttons[fmt] = b
        ll.addLayout(buttons)

        self.scroll = QScrollArea()
        self.scroll.setWidget(left)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setFixedWidth(LEFT_WIDTH)

        # ---------------------------------------------------------- kolom kanan
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        self.viewer = GraphViewer()
        bar, (self.btn_zoom_out, self.btn_zoom_in, self.btn_fit, self.btn_100) = zoom_toolbar(self.viewer)
        rl.addLayout(bar)
        rl.addWidget(self.viewer, 1)

        self.splitter = QSplitter(Qt.Horizontal)
        self.splitter.addWidget(self.scroll)
        self.splitter.addWidget(right)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setCollapsible(0, False)
        self.splitter.setCollapsible(1, False)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.splitter)

        # ---------------------------------------------------------- sinyal
        self.debounce = QTimer(self)
        self.debounce.setSingleShot(True)
        self.debounce.setInterval(DEBOUNCE_MS)
        self.debounce.timeout.connect(self._apply_activities)
        self.slider_activities.valueChanged.connect(self._on_activities_slider)
        self.slider_activities.sliderPressed.connect(self.debounce.stop)
        self.slider_activities.sliderReleased.connect(self._apply_activities)
        self.spin_activities.valueChanged.connect(self._on_activities_spin)
        self.slider_paths.valueChanged.connect(lambda v: self._on_paths(v, self.spin_paths))
        self.spin_paths.valueChanged.connect(lambda v: self._on_paths(v, self.slider_paths))
        self.combo_metric.currentIndexChanged.connect(
            lambda _i: map_ctl.set_metric(self.combo_metric.currentData()))
        map_ctl.state_changed.connect(self.refresh)
        map_ctl.controller.busy_changed.connect(lambda *_: self.update_enabled())
        self.refresh()

    # ---------------------------------------------------------------- slider
    def _on_activities_slider(self, value: int) -> None:
        _set_silently(self.spin_activities, value)
        self._update_k_label()
        if not self.slider_activities.isSliderDown():
            self.debounce.start()

    def _on_activities_spin(self, value: int) -> None:
        _set_silently(self.slider_activities, value)
        self._update_k_label()
        self.debounce.start()

    def _apply_activities(self) -> None:
        self.debounce.stop()
        self.ctl.set_activities(self.slider_activities.value())

    def _on_paths(self, value: int, other) -> None:
        _set_silently(other, value)
        self.ctl.set_paths(value)

    def _update_k_label(self) -> None:
        k, n = self.ctl.k_for(self.slider_activities.value()), self.ctl.n_activities
        self.lbl_k.setText("… dari … aktivitas" if k is None else f"{fmt_int(k)} dari {fmt_int(n)} aktivitas")

    # ---------------------------------------------------------------- tampilan
    def summary_text(self) -> str:
        r = self.ctl.state.shown
        if r is None:
            return ""
        view, data = r.view, r.view.data
        paths = f"{fmt_int(view.n_paths)} dari {fmt_int(data.n_paths)} path (peta proyeksi, termasuk start/end)"
        full = self.ctl.full_paths(r.k)
        if full is not None:
            paths += f" · {fmt_int(full)} path di peta penuh"
        lines = [f"{fmt_int(len(view.activities))} dari {fmt_int(data.n_activities_total)} aktivitas", paths]
        if data.cases_without_visible:
            lines.append(f"{fmt_int(data.cases_without_visible)} case tanpa aktivitas tampil")
        lines.append(f"Log aktif: {fmt_int(data.n_cases)} case · {fmt_int(data.n_events)} event")
        lines.append(f"Waktu: hitung {fmt_seconds(r.compute_s, 2)} · render {fmt_seconds(r.render_s, 2)}")
        return "<br>".join(lines)

    def refresh(self) -> None:
        state = self.ctl.state
        self._update_k_label()
        r = state.shown
        if r is None:
            self._displayed = None
            self.viewer.set_banner("")
            self.viewer.clear(state.text)
        else:
            if r is not self._displayed:          # jangan muat ulang: zoom/geser user tetap
                self._displayed = r
                if not self.viewer.set_svg(r.svg) and not (r.png and self.viewer.set_png(r.png, PNG_FALLBACK_NOTE)):
                    self.viewer.clear("Gambar peta tidak bisa ditampilkan (SVG tidak valid, PNG tidak tersedia).")
            self.viewer.set_banner(state.text)
        self.lbl_status.setText(state.text if state.kind in ("computing", "rendering") else "")
        self.lbl_status.setVisible(bool(self.lbl_status.text()))
        self.lbl_summary.setText(self.summary_text())
        self.update_enabled()

    def update_enabled(self) -> None:
        can = self.ctl.exportable is not None
        for b in self.export_buttons.values():
            b.setEnabled(can)

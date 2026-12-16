"""Halaman Discovery: Alpha, Heuristics, Inductive Miner atas log aktif + viewer Petri net.

Dua kolom (splitter): kiri satu area scroll berisi
    Log aktif → dua tombol discovery + parameter (read-only) → keterangan nonaktif →
    panel info (marking paling atas, jumlah place/transition/arc, transition tanpa arc,
    log aktif saat run + filter stack bernomor, waktu, versi PM4Py) → Ekspor model;
kanan toolbar zoom + GraphViewer (selebar mungkin, untuk net yang lebar).

Model dibaca dari SessionController (`model`, `model_message`); halaman ini tidak menyimpan
model sendiri. Status kosong: belum ada model, model dihapus (log aktif berubah), run
gagal, render gagal (panel info tetap ada), log aktif 0 case (tombol nonaktif).
"""

from __future__ import annotations

import html

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QFrame, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QPushButton, QScrollArea,
                               QSplitter, QVBoxLayout, QWidget)

from analyzer.discovery import ALGORITHMS
from analyzer.filters import stack_from_dict
from analyzer.formatting import fmt_dec, fmt_int, fmt_ts_utc

from .graph_viewer import GraphViewer
from .session import SessionController

NO_LOG_TEXT = "Belum ada log. Impor file di tab Import."
ZERO_CASE_TEXT = ("Log aktif berisi 0 case; discovery tidak bisa dijalankan. "
                  "Ubah filter stack (Filter…) agar ada case tersisa.")
BUSY_TEXT = "Tunggu proses yang sedang berjalan selesai."
EXPORT_FORMATS = (("png", "PNG…"), ("svg", "SVG…"), ("pnml", "PNML…"), ("json", "Ringkasan run (JSON)…"))
LEFT_WIDTH = 340


def secs_text(x) -> str:
    """Detik gaya Indonesia: 3 desimal di bawah 1 s (0,035 s), 2 desimal di atasnya (86,30 s)."""
    if x is None:
        return "-"
    return fmt_dec(x, 3 if x < 1 else 2) + " s"


def stack_lines(stack: dict) -> list:
    """Deskripsi filter bernomor dari filter stack (format v1) catatan run."""
    try:
        return [f.label() for f in stack_from_dict(stack)]
    except Exception:  # noqa: BLE001 - catatan run tetap tampil walau stack tak terbaca
        n = len((stack or {}).get("filters", []))
        return [f"({n} filter; deskripsi tidak tersedia)"] if n else []


def info_html(result) -> str:
    """Panel info model (dipakai juga test: nilai = RunRecord)."""
    rec, c = result.record, result.record.counts
    e = html.escape
    rows = [
        f"<b>{e(rec.algorithm_label)}</b> <span style='color:#555'>({e(rec.params_text())})</span>",
        f"<b>Initial marking:</b> {e(rec.initial_marking)}",
        f"<b>Final marking:</b> {e(rec.final_marking)}",
        f"<b>Place:</b> {fmt_int(c.places)}",
        f"<b>Transition:</b> {fmt_int(c.transitions)} ({fmt_int(c.labeled_transitions)} berlabel + "
        f"{fmt_int(c.silent_transitions)} silent)",
        f"<b>Arc:</b> {fmt_int(c.arcs)}",
        f"<b>Transition tanpa arc masuk:</b> {fmt_int(c.transitions_without_input)} · "
        f"<b>tanpa arc keluar:</b> {fmt_int(c.transitions_without_output)}",
    ]
    if result.render_error is not None:
        rows.append(f"<span style='color:#a40000'><b>Render gagal:</b> {e(result.render_error)}</span>")
    lines = stack_lines(rec.filter_stack)
    flt = ("<br>".join(f"&nbsp;&nbsp;{i}) {e(t)}" for i, t in enumerate(lines, 1)) if lines else "&nbsp;&nbsp;tanpa filter")
    rows += [
        "<hr>",
        f"<b>Log aktif saat run:</b> {e(rec.source_name or '-')}",
        f"{fmt_int(rec.cases)} case · {fmt_int(rec.events)} event",
        f"<b>Filter stack ({fmt_int(len(lines))}):</b><br>{flt}",
        "<hr>",
        f"<b>Waktu run:</b> {fmt_ts_utc(rec.started_at)}",
        f"<b>Persiapan:</b> {secs_text(rec.preparation_s)} · <b>Discovery:</b> {secs_text(rec.discovery_s)} · "
        f"<b>Render:</b> {secs_text(rec.render_s)}",
        f"<b>Fungsi:</b> {e(rec.pm4py_function)}",
        f"<b>PM4Py:</b> {e(rec.pm4py_version)}",
    ]
    return "<br>".join(rows).replace("<br><hr><br>", "<hr>")


def zoom_toolbar(viewer: GraphViewer):
    """Toolbar zoom untuk GraphViewer. Return (layout, (−, +, Fit, 100%))."""
    bar = QHBoxLayout()
    buttons = []
    for text, slot, tip in (("−", viewer.zoom_out, "Perkecil"), ("+", viewer.zoom_in, "Perbesar"),
                            ("Fit", viewer.fit, "Seluruh model muat di layar"),
                            ("100%", viewer.zoom_100, "Ukuran asli (100%)")):
        b = QPushButton(text)
        b.clicked.connect(slot)
        b.setToolTip(tip)
        bar.addWidget(b)
        buttons.append(b)
    lbl = QLabel()
    lbl.setMinimumWidth(80)
    bar.addWidget(lbl)
    hint = QLabel("Roda mouse: zoom · drag: geser")
    hint.setStyleSheet("color:#777")
    bar.addStretch(1)
    bar.addWidget(hint)
    viewer.zoom_changed.connect(lambda s: lbl.setText(f"Zoom {fmt_dec(s * 100, 0)}%"))

    def content(has: bool) -> None:
        for b in buttons:
            b.setEnabled(has)
        if not has:
            lbl.setText("")
    viewer.content_changed.connect(content)
    content(viewer.has_content)
    return bar, tuple(buttons)


def show_model(viewer: GraphViewer, controller: SessionController) -> None:
    """Gambar model aktif (SVG / PNG fallback), atau pesan status bila tidak ada / render gagal."""
    m = controller.model
    if m is None:
        viewer.clear(controller.model_message.split("\n\n")[0])  # tanpa traceback di tengah viewer
    elif m.svg is not None and viewer.set_svg(m.svg):
        pass
    elif controller.model_png is not None and viewer.set_png(
            controller.model_png, "SVG tidak terbaca oleh QtSvg; ditampilkan sebagai PNG (Graphviz)."):
        pass
    elif m.render_error is not None:
        viewer.clear("Render gagal: " + m.render_error + "\n\nModel dan panel info tetap tersedia; "
                     "PNML dan ringkasan run (JSON) tetap bisa diekspor.")
    else:
        viewer.clear("Gambar model tidak bisa ditampilkan (SVG tidak valid dan PNG tidak tersedia).")


class DiscoveryView(QWidget):
    export_requested = Signal(str)   # "png" / "svg" / "pnml" / "json"
    evaluation_requested = Signal()  # link "→ tab Evaluation"

    def __init__(self, controller: SessionController, parent=None):
        super().__init__(parent)
        self.controller = controller

        # ---------------------------------------------------------- kolom kiri
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(6, 6, 6, 6)

        g_log = QGroupBox("Log aktif")
        gl = QVBoxLayout(g_log)
        self.lbl_log = QLabel()
        self.lbl_log.setWordWrap(True)
        self.lbl_log.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.lbl_log.setMinimumWidth(120)
        gl.addWidget(self.lbl_log)
        ll.addWidget(g_log)

        g_run = QGroupBox("Discovery")
        grid = QGridLayout(g_run)
        self.run_buttons = {}
        self.param_labels = {}
        for row, (key, alg) in enumerate(ALGORITHMS.items()):
            b = QPushButton(f"Jalankan {alg.label}")
            b.clicked.connect(lambda _c=False, k=key: self.controller.run_discovery(k))
            b.setMinimumWidth(60)                 # kolom kiri boleh dipersempit (splitter)
            p = QLabel(alg.params_text())
            p.setWordWrap(True)
            p.setMinimumWidth(40)
            p.setStyleSheet("color:#555")
            p.setToolTip(f"Parameter {alg.function} (read-only)")
            grid.addWidget(b, 2 * row, 0)
            grid.addWidget(p, 2 * row + 1, 0)
            self.run_buttons[key], self.param_labels[key] = b, p
        self.lbl_disabled = QLabel()
        self.lbl_disabled.setWordWrap(True)
        self.lbl_disabled.setStyleSheet("color:#8a5a00")
        grid.addWidget(self.lbl_disabled, 2 * len(ALGORITHMS), 0)
        ll.addWidget(g_run)

        g_info = QGroupBox("Model")
        il = QVBoxLayout(g_info)
        self.lbl_eval = QLabel()
        self.lbl_eval.setWordWrap(True)
        self.lbl_eval.setMinimumWidth(120)
        self.lbl_eval.linkActivated.connect(lambda _href: self.evaluation_requested.emit())
        il.addWidget(self.lbl_eval)
        self.lbl_info = QLabel()
        self.lbl_info.setWordWrap(True)
        self.lbl_info.setTextFormat(Qt.RichText)
        self.lbl_info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.lbl_info.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.lbl_info.setMinimumWidth(120)
        il.addWidget(self.lbl_info)
        ll.addWidget(g_info)

        g_exp = QGroupBox("Ekspor model")
        el = QGridLayout(g_exp)
        self.export_buttons = {}
        for i, (fmt, text) in enumerate(EXPORT_FORMATS):
            b = QPushButton(text)
            b.setMinimumWidth(60)
            b.clicked.connect(lambda _c=False, f=fmt: self.export_requested.emit(f))
            el.addWidget(b, i // 2, i % 2)
            self.export_buttons[fmt] = b
        self.lbl_export_note = QLabel()
        self.lbl_export_note.setWordWrap(True)
        self.lbl_export_note.setStyleSheet("color:#8a5a00")
        el.addWidget(self.lbl_export_note, 2, 0, 1, 2)
        ll.addWidget(g_exp)
        ll.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidget(left)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setMinimumWidth(260)

        # ---------------------------------------------------------- kolom kanan: toolbar + viewer
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        self.viewer = GraphViewer()
        bar, (self.btn_zoom_out, self.btn_zoom_in, self.btn_fit, self.btn_100) = zoom_toolbar(self.viewer)
        rl.addLayout(bar)
        rl.addWidget(self.viewer, 1)

        self.splitter = QSplitter(Qt.Horizontal)
        self.splitter.addWidget(scroll)
        self.splitter.addWidget(right)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([LEFT_WIDTH, 1000])
        self.splitter.setCollapsible(1, False)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.splitter)

        controller.active_log_changed.connect(self.refresh_log)
        controller.busy_changed.connect(lambda *_: self.update_enabled())
        controller.model_changed.connect(self.refresh_model)
        controller.evaluation.changed.connect(self.refresh_evaluation)
        self.refresh_log()
        self.refresh_model()

    # ---------------------------------------------------------------- log aktif + tombol
    def disabled_reason(self) -> str:
        c = self.controller
        if not c.session.has_log:
            return NO_LOG_TEXT
        if c.busy:
            return BUSY_TEXT
        if c.active_case_count() == 0:
            return ZERO_CASE_TEXT
        return ""

    def refresh_log(self) -> None:
        s = self.controller.session
        if not s.has_log:
            self.lbl_log.setText(NO_LOG_TEXT)
            self.lbl_log.setToolTip("")
        else:
            st = s.filter_status()
            desc = s.filter_description()
            flt = f"{fmt_int(len(desc))} filter" if desc else "tanpa filter"
            self.lbl_log.setText(f"<b>{html.escape(s.raw.filename)}</b><br>{fmt_int(st.active_cases)} case · "
                                 f"{fmt_int(st.active_events)} event<br>Filter stack: {flt}")
            self.lbl_log.setToolTip("<br>".join(f"{i}) {html.escape(d)}" for i, d in enumerate(desc, 1)))
        self.update_enabled()

    def update_enabled(self) -> None:
        c = self.controller
        reason = self.disabled_reason()
        for b in self.run_buttons.values():
            b.setEnabled(not reason)
        self.lbl_disabled.setText(reason)
        self.lbl_disabled.setVisible(bool(reason))
        m = c.model
        can = m is not None and not c.busy
        image_ok = m is not None and m.svg is not None
        for fmt, b in self.export_buttons.items():
            b.setEnabled(can and (image_ok or fmt in ("pnml", "json")))
        if m is not None and not image_ok:
            note = ("PNG/SVG tidak tersedia: render gagal (" + (m.render_error or "model belum dirender") +
                    "). PNML dan ringkasan run (JSON) tetap bisa diekspor.")
        elif m is None:
            note = "Belum ada model untuk diekspor."
        else:
            note = ""
        self.lbl_export_note.setText(note)
        self.lbl_export_note.setVisible(bool(note))

    # ---------------------------------------------------------------- status evaluasi
    def evaluation_status(self) -> str:
        e = self.controller.evaluation
        if e.running:
            return "Evaluasi: sedang berjalan…"
        if e.failed:
            return "Evaluasi: gagal → tab Evaluation"
        if e.result is None:
            return "Evaluasi: belum dijalankan"
        ok = sum(m.status == "ok" for m in e.result.metrics.values())
        word = "dihentikan" if e.result.stopped_by_user else "selesai"
        return f"Evaluasi: {word} {ok}/{len(e.result.metrics)} → tab Evaluation"

    def refresh_evaluation(self) -> None:
        text = self.evaluation_status().replace("→ tab Evaluation", "<a href='evaluation'>→ tab Evaluation</a>")
        self.lbl_eval.setText(text)
        self.lbl_eval.setVisible(self.controller.model is not None)

    # ---------------------------------------------------------------- model
    def refresh_model(self) -> None:
        c = self.controller
        m = c.model
        if m is None:
            text = html.escape(c.model_message).replace("\n", "<br>")
            color = "#a40000" if c.model_failed else "#555"
            self.lbl_info.setText(f"<span style='color:{color}'>{text}</span>")
        else:
            self.lbl_info.setText(info_html(m))
        show_model(self.viewer, c)
        self.refresh_evaluation()
        self.update_enabled()

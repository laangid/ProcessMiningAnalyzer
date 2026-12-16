"""Alat pengembang: ukur responsivitas GUI (offscreen) saat discovery + render + viewer.

BUKAN fitur aplikasi dan tidak dijalankan pytest. Memakai MainWindow asli: log dipasang ke
SessionController (seperti setelah "Gunakan mapping"), filter stack opsional diterapkan lewat
controller.apply_filters (jalur Apply GUI), lalu tombol "Jalankan <algoritma>" di halaman
Discovery diklik dan event loop Qt berjalan sungguhan (QEventLoop) sampai model tampil.

Yang diukur per algoritma:
- waktu dari klik sampai model tampil, waktu discovery & render (RunRecord);
- jeda event loop: QTimer 10 ms di main thread, selisih antar-timeout (maks, p99, jumlah > 100 ms
  dan > 1 s). Discovery berjalan di thread worker tetapi memegang GIL; jeda besar = GUI tersendat;
- viewer: Fit, zoom pertama (+), 100%, dan pan (geser scrollbar), masing-masing dengan
  repaint paksa (viewport().repaint(), sinkron).

--evaluate (per algoritma, setelah discovery; klik "Evaluasi model" di tab Evaluation, batas --timeout):
- waktu total evaluasi, waktu sampai nilai ke-4 tampil, jeda event loop selama evaluasi;
- run kedua: klik "Hentikan evaluasi" saat metrik --stop-at berjalan (default: precision untuk
  Alpha, soundness untuk Inductive), ukur dari klik sampai UI siap lagi.

--eventlog (menggantikan pengukuran discovery): tab Event log. Waktu sampai tabel tampil, memori
proses (working set), sort beberapa kolom (naik/turun) sampai urutan tampil, scroll, dengan jeda
event loop.

--map (menggantikan pengukuran discovery): tab Map. Waktu sampai peta pertama tampil (setelah job
statistik selesai), slider Aktivitas 100 -> 50 (dihitung saat dilepas) sampai peta baru tampil,
slider Path dan ganti metrik sampai render selesai, masing-masing dengan jeda event loop.

Pemakaian:
    python scripts/measure_gui.py <path.xes[.gz]> [--case KOL] [--activity KOL] [--timestamp KOL]
                                  [--resource KOL|none] [--filters FILE] [--alg alpha|heuristics|inductive ...]
                                  [--cache FILE.pkl] [--size 1366x768]
                                  [--evaluate [--timeout S] [--stop-at METRIK]] [--map] [--eventlog]
--alg     : boleh diulang; default alpha lalu inductive (urutan demo).
--cache   : pickle (RawLog, NormalizedLog). Bila FILE ada -> dibaca (tanpa parse); bila belum ->
            parse lalu ditulis. Taruh di folder scratch DI LUAR repo dan hapus sendiri sesudahnya
            (CLAUDE.md §5.8). Cache dibuat oleh versi kode yang sama; jangan dipakai lintas versi.
Angka offscreen memakai raster software; di layar asli bisa sedikit berbeda.
"""

from __future__ import annotations

import argparse
import multiprocessing
import os
import pickle
import statistics
import sys
import time
import warnings
from dataclasses import replace

warnings.filterwarnings("ignore")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.path.isdir(r"C:\Windows\Fonts"):
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")   # ukuran teks realistis di offscreen
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(errors="replace")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from analyzer.discovery import ALGORITHMS  # noqa: E402
from analyzer.evaluation import DISPLAY_ORDER  # noqa: E402
from analyzer.filters import FilterError, load_stack  # noqa: E402
from analyzer.formatting import fmt_int  # noqa: E402
from analyzer.loader import LogValidationError, read_xes_raw  # noqa: E402
from analyzer.mapping import MappingError, auto_mapping, normalize  # noqa: E402

PROBE_MS = 10


class LoopProbe:
    """Catat selisih antar-timeout QTimer di main thread (jeda event loop)."""

    def __init__(self):
        self.timer = QTimer()
        self.timer.setInterval(PROBE_MS)
        self.timer.timeout.connect(self._tick)
        self.gaps: list = []
        self._last = None

    def _tick(self):
        now = time.perf_counter()
        if self._last is not None:
            self.gaps.append(now - self._last)
        self._last = now

    def start(self):
        self.gaps, self._last = [], time.perf_counter()
        self.timer.start()

    def stop(self):
        self.timer.stop()
        self._tick()

    def summary(self) -> str:
        g = sorted(self.gaps)
        if not g:
            return "jeda event loop: -"
        p99 = g[min(len(g) - 1, int(0.99 * len(g)))]
        return (f"jeda event loop: maks {g[-1] * 1000:.0f} ms, p99 {p99 * 1000:.0f} ms, median "
                f"{statistics.median(g) * 1000:.0f} ms, >100 ms: {sum(x > 0.1 for x in g)}x, "
                f">1 s: {sum(x > 1 for x in g)}x ({len(g)} tick)")


def wait_signal(signal, cond) -> None:
    """Jalankan event loop sungguhan sampai cond() benar (dicek setiap signal di-emit)."""
    if cond():
        return
    loop = QEventLoop()

    def check(*_):
        if cond():
            loop.quit()
    signal.connect(check)
    loop.exec()
    signal.disconnect(check)


def timed_ms(fn, viewer) -> float:
    t0 = time.perf_counter()
    fn()
    viewer.viewport().repaint()
    return (time.perf_counter() - t0) * 1000


def measure_evaluation(app, w, alg: str, args, probe) -> None:
    c, view = w.controller, w.evaluation_view
    e = c.evaluation
    w.tabs.setCurrentIndex(w.stack.indexOf(view))
    view.spin_timeout.setValue(args.timeout)
    done_at: dict = {}
    t0 = 0.0

    def record(key):
        m = e.rows.get(key)
        if m is not None and m.status in ("ok", "na"):
            app.processEvents()                     # sel tabel sudah digambar
            done_at.setdefault(key, time.perf_counter() - t0)

    e.metric_changed.connect(record)
    probe.start()
    t0 = time.perf_counter()
    view.btn_run.click()
    wait_signal(c.busy_changed, lambda: not c.busy)
    app.processEvents()
    total = time.perf_counter() - t0
    probe.stop()
    e.metric_changed.disconnect(record)
    for key, m in e.result.metrics.items():
        value = m.label if key == "soundness" and m.label else (m.error if m.value is None else f"{m.value:.4f}")
        secs = "-" if m.seconds is None else f"{m.seconds:.2f} s"
        print(f"  {key:<14}: {value} ({secs}), tampil setelah {done_at.get(key, float('nan')):.1f} s")
    fourth = sorted(done_at.values())[3] if len(done_at) >= 4 else float("nan")
    print(f"Evaluasi      : total {total:.1f} s (batas {args.timeout} s); nilai ke-4 tampil setelah {fourth:.1f} s")
    print(f"              : {probe.summary()}")
    sizes = view.splitter.sizes()
    print(f"Tata letak    : kolom {sizes[0]}/{sizes[1]} px, scroll kiri vertikal maks "
          f"{view.scroll.verticalScrollBar().maximum()} px")

    target = args.stop_at or ("precision" if alg == "alpha" else "soundness")
    clicked: list = []

    def stop_when_running(key):
        if not clicked and key == target and e.rows[key].status == "running":
            clicked.append(time.perf_counter())
            view.btn_stop.click()

    e.metric_changed.connect(stop_when_running)
    view.btn_run.click()
    wait_signal(c.busy_changed, lambda: not c.busy)
    app.processEvents()
    e.metric_changed.disconnect(stop_when_running)
    if clicked:
        print(f"Hentikan      : saat {target} berjalan; klik → UI siap {time.perf_counter() - clicked[0]:.2f} s, "
              f"{sum(m.status == 'ok' for m in e.result.metrics.values())} nilai tetap tampil, "
              f"proses anak tersisa {len(multiprocessing.active_children())}")
    else:
        print(f"Hentikan      : metrik {target} tidak sempat dihentikan")
    w.tabs.setCurrentIndex(w.stack.indexOf(w.discovery_view))


def measure_map(app, w, probe) -> int:
    from gui import worker

    ctl, view = w.map_ctl, w.map_view
    if not worker.is_idle():                     # statistik log tidak ikut terukur
        wait_signal(worker.tracker.idle, worker.is_idle)

    def step(label, action) -> bool:
        probe.start()
        t0 = time.perf_counter()
        action()
        wait_signal(ctl.state_changed, lambda: ctl.state.kind in ("ready", "error", "empty"))
        app.processEvents()
        view.viewer.viewport().repaint()
        wall = time.perf_counter() - t0
        probe.stop()
        r = ctl.state.shown
        print()
        print(f"== {label} ==")
        if r is None:
            print("Tidak ada peta:", ctl.state.text.splitlines()[0])
            return False
        print(f"Peta          : {len(r.view.activities)} aktivitas, {len(r.view.edge_freq)} edge, "
              f"{r.view.n_paths} path; Fit {view.viewer.scale_factor * 100:.1f}%")
        print(f"Waktu         : aksi→tampil {wall:.2f} s; hitung (k={r.k}) {r.compute_s:.2f} s, render {r.render_s:.2f} s")
        print(probe.summary())
        return True

    def drag_activities(pct):
        view.slider_activities.setSliderDown(True)
        view.slider_activities.setValue(pct)
        view.slider_activities.setSliderDown(False)

    ok = step("Peta pertama (buka tab Map)", lambda: w.tabs.setCurrentIndex(w.stack.indexOf(view)))
    ok = ok and step("Slider Aktivitas 100 -> 50", lambda: drag_activities(50))
    ok = ok and step("Slider Path -> 60", lambda: view.slider_paths.setValue(60))
    ok = ok and step("Metrik -> Durasi median", lambda: view.combo_metric.setCurrentText("Durasi median"))
    return 0 if ok else 1


def process_memory_mb() -> tuple:
    """(working set, puncak working set) proses ini dalam MB (Windows; lain OS -> (None, None))."""
    try:
        import ctypes
        from ctypes import wintypes

        class PMC(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                        ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                        ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
        pmc = PMC()
        pmc.cb = ctypes.sizeof(PMC)
        k32 = ctypes.WinDLL("kernel32")
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        fn = k32.K32GetProcessMemoryInfo
        fn.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD]
        fn.restype = wintypes.BOOL
        if not fn(k32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb):
            return None, None
        return pmc.WorkingSetSize / 2**20, pmc.PeakWorkingSetSize / 2**20
    except (AttributeError, OSError):
        return None, None


def measure_event_log(app, w, probe) -> int:
    """Tab Event log: bangun tabel (lazy, background), sort beberapa kolom, scroll ke bawah."""
    from PySide6.QtCore import Qt

    from gui import worker

    v = w.event_log_view
    if not worker.is_idle():                     # statistik log tidak ikut terukur
        wait_signal(worker.tracker.idle, worker.is_idle)
    mem0, _ = process_memory_mb()
    probe.start()
    t0 = time.perf_counter()
    w.tabs.setCurrentIndex(w.stack.indexOf(v))
    wait_signal(v.state_changed, lambda: v.ready or bool(v.message()) and v.message() != "Menyiapkan tabel…")
    app.processEvents()
    v.table.viewport().repaint()
    wall = time.perf_counter() - t0
    probe.stop()
    mem1, peak = process_memory_mb()
    print()
    print("== Event log: buka tab ==")
    if not v.ready:
        print("Tabel tidak tampil:", v.message())
        return 1
    d = v.model.data_
    print(f"Tabel         : {fmt_int(d.n_events)} baris, {len(d.columns)} kolom, {fmt_int(d.n_cases)} case")
    print(f"Waktu         : klik→tampil {wall:.2f} s; bangun data (worker) {d.build_s:.2f} s")
    if mem0 is not None:
        print(f"Memori        : working set {mem0:.0f} MB → {mem1:.0f} MB (+{mem1 - mem0:.0f} MB), puncak {peak:.0f} MB")
    print(probe.summary())
    cols = [k for k, _h, _kind in d.columns]
    picks = [1, 3, 2, len(cols) - 1]             # case ID, timestamp, activity, kolom atribut terakhir
    for col in dict.fromkeys(picks):
        for order in (Qt.AscendingOrder, Qt.DescendingOrder):
            probe.start()
            t0 = time.perf_counter()
            v.table.sortByColumn(col, order)
            wait_signal(v.state_changed, lambda: not v.sorting)
            app.processEvents()
            v.table.viewport().repaint()
            wall = time.perf_counter() - t0
            probe.stop()
            arah = "naik" if order == Qt.AscendingOrder else "turun"
            print(f"Sort {d.columns[col][1]} ({arah}): klik→tampil {wall:.2f} s; {probe.summary()}")
    probe.start()
    t0 = time.perf_counter()
    v.table.scrollToBottom()
    v.table.viewport().repaint()
    v.table.scrollToTop()
    v.table.viewport().repaint()
    probe.stop()
    print(f"Scroll bawah + atas (repaint): {(time.perf_counter() - t0) * 1000:.0f} ms")
    return 0


def load_log(args):
    if args.cache and os.path.exists(args.cache):
        t0 = time.perf_counter()
        with open(args.cache, "rb") as fh:
            raw, norm = pickle.load(fh)
        print(f"Cache dibaca  : {args.cache} ({time.perf_counter() - t0:.1f} s)")
        return raw, norm
    t0 = time.perf_counter()
    raw = read_xes_raw(args.path)
    t_parse = time.perf_counter() - t0
    mapping = auto_mapping(raw.df.columns)
    overrides = {r: getattr(args, r) for r in ("case", "activity", "timestamp", "resource") if getattr(args, r)}
    if overrides.get("resource", "").lower() == "none":
        overrides["resource"] = None
    mapping = replace(mapping, **overrides)
    norm = normalize(raw.df, mapping)
    print(f"Parse + map   : {t_parse:.1f} s + {time.perf_counter() - t0 - t_parse:.1f} s")
    if args.cache:
        with open(args.cache, "wb") as fh:
            pickle.dump((raw, norm), fh, protocol=pickle.HIGHEST_PROTOCOL)
        print(f"Cache ditulis : {args.cache}")
    return raw, norm


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Ukur responsivitas GUI discovery (alat dev, offscreen).")
    p.add_argument("path")
    for role in ("case", "activity", "timestamp", "resource"):
        p.add_argument(f"--{role}", metavar="KOL")
    p.add_argument("--filters", metavar="FILE")
    p.add_argument("--alg", action="append", choices=list(ALGORITHMS))
    p.add_argument("--cache", metavar="FILE.pkl")
    p.add_argument("--size", default="1366x768")
    p.add_argument("--evaluate", action="store_true")
    p.add_argument("--timeout", type=int, default=120)
    p.add_argument("--stop-at", choices=list(DISPLAY_ORDER))
    p.add_argument("--map", action="store_true")
    p.add_argument("--eventlog", action="store_true")
    args = p.parse_args(argv)
    algs = args.alg or ["alpha", "inductive"]
    width, height = (int(x) for x in args.size.lower().split("x"))

    app = QApplication.instance() or QApplication([])
    from gui.main_window import MainWindow
    try:
        stack = load_stack(args.filters) if args.filters else None
        raw, norm = load_log(args)
    except (OSError, FilterError, LogValidationError, MappingError) as exc:
        print("GAGAL:", exc)
        return 1

    w = MainWindow()
    w.resize(width, height)
    w.show()
    w.tabs.setCurrentIndex(w.stack.indexOf(w.discovery_view))
    c = w.controller
    c.session.commit(raw, norm)
    c.log_loaded.emit()
    c.active_log_changed.emit()
    if stack is not None:
        t0 = time.perf_counter()
        if not c.apply_filters(stack):
            print("Filter stack ditolak.")
            return 1
        wait_signal(c.busy_changed, lambda: not c.busy)
        print(f"Apply filter  : {time.perf_counter() - t0:.2f} s")
    st = c.session.filter_status()
    print(f"Log aktif     : {raw.filename}, {fmt_int(st.active_cases)} case, {fmt_int(st.active_events)} event, "
          f"{len(c.session.filters)} filter; jendela {width}×{height}")

    if args.eventlog:
        code = measure_event_log(app, w, LoopProbe())
        w.close()
        return code

    if args.map:
        code = measure_map(app, w, LoopProbe())
        w.close()
        return code

    v = w.discovery_view
    viewer = v.viewer
    probe = LoopProbe()
    for alg in algs:
        wait_signal(c.busy_changed, lambda: not c.busy)
        print()
        print(f"== {ALGORITHMS[alg].label} ==")
        probe.start()
        t0 = time.perf_counter()
        v.run_buttons[alg].click()
        wait_signal(c.model_changed, lambda: not c.busy)
        app.processEvents()
        wall = time.perf_counter() - t0
        probe.stop()
        m = c.model
        if m is None:
            print("Tidak ada model:", c.model_message.splitlines()[0])
            continue
        rec = m.record
        cnt = rec.counts
        print(f"Model         : {cnt.places} place, {cnt.transitions} transition ({cnt.labeled_transitions} + "
              f"{cnt.silent_transitions}), {cnt.arcs} arc; {rec.initial_marking} -> {rec.final_marking}")
        print(f"Waktu         : klik→tampil {wall:.2f} s; persiapan {rec.preparation_s:.3f} s, discovery "
              f"{rec.discovery_s:.3f} s, render {rec.render_s if rec.render_s is None else round(rec.render_s, 3)} s")
        print(probe.summary())
        if not viewer.has_content:
            print("Viewer kosong:", viewer.message.splitlines()[0] if viewer.message else "-")
            continue
        br = viewer.scene().sceneRect()
        print(f"Viewer        : {viewer.kind}, {br.width():.0f}×{br.height():.0f} pt, viewport "
              f"{viewer.viewport().width()}×{viewer.viewport().height()} px, Fit {viewer.scale_factor * 100:.1f}%")
        t_fit = timed_ms(viewer.fit, viewer)
        t_zoom1 = timed_ms(viewer.zoom_in, viewer)
        t_zoom2 = timed_ms(viewer.zoom_in, viewer)
        t_100 = timed_ms(viewer.zoom_100, viewer)
        hs = viewer.horizontalScrollBar()
        pans = []
        for i in range(10):
            pans.append(timed_ms(lambda i=i: hs.setValue(hs.minimum() + (hs.maximum() - hs.minimum()) * i // 9), viewer))
        t_z200 = timed_ms(lambda: viewer.zoom_by(2.0), viewer)
        print(f"Viewer (ms)   : Fit {t_fit:.0f}, zoom pertama {t_zoom1:.0f}, zoom kedua {t_zoom2:.0f}, 100% {t_100:.0f}, "
              f"pan@100% rata-rata {statistics.mean(pans):.0f} / maks {max(pans):.0f}, zoom 200% {t_z200:.0f}")
        viewer.fit()
        if args.evaluate:
            measure_evaluation(app, w, alg, args, probe)
    w.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

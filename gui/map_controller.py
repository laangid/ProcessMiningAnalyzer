"""Process Map untuk tab Map: cache hitungan, render di background, tanpa `busy`.

Satu MapController per jendela. Dua jalur background, masing-masing paling banyak SATU job:
- hitung : analyzer.process_map.compute_map (mahal) -> MapData, di-cache per (revision, k)
- render : apply_paths + render_map_dot + Graphviz (slider Path & metrik tidak menghitung ulang)

*Latest wins*: tidak ada antrean. `_update()` selalu membaca setelan SAAT INI; setiap job yang
selesai dibandingkan dengan setelan itu, yang sudah basi tidak dipasang dan `_update()` memulai
yang terbaru. Hasil revision lama dibuang (CLAUDE.md §2.7).

Lazy: job hanya dimulai saat tab Map tampil. Selama discovery berjalan tidak ada job BARU
(waktu discovery dicatat sebagai data); job yang sudah berjalan dibiarkan selesai.
"""

from __future__ import annotations

import time
from collections import OrderedDict
from dataclasses import dataclass

from PySide6.QtCore import QObject, Signal

from analyzer.formatting import fmt_int
from analyzer.petri_render import RenderError, render_dot
from analyzer.process_map import (DEFAULT_PATHS_PCT, EMPTY_MAP_MESSAGE, MapData, MapView, activities_k,
                                  activity_ranking, apply_paths, compute_map, render_map_dot)

from . import worker
from .session import SessionController, svg_is_valid
from .stats_controller import apply_notes

CACHE_LIMIT = 6          # MapData per revision; k = semua tidak pernah dibuang ("r path di peta penuh")
DISCOVERY_KIND = "discovery"

NO_LOG_TEXT = "Belum ada log. Impor file di tab Import."
RENDERING_TEXT = "Merender peta…"
WAIT_DISCOVERY_TEXT = "Menunggu discovery selesai sebelum memproses peta…"


@dataclass(frozen=True)
class MapResult:
    """Peta yang sudah jadi (boleh ditampilkan dan diekspor)."""
    revision: int
    k: int
    paths_pct: int
    metric: str
    view: MapView
    dot: str
    svg: bytes
    png: bytes | None      # fallback bila QtSvg tidak bisa membaca SVG
    compute_s: float
    render_s: float


@dataclass(frozen=True)
class MapState:
    """kind: no_log / empty / computing / rendering / ready / error.

    `shown` = peta yang boleh tampil (None -> viewer dikosongkan dan menampilkan `text`).
    Saat "rendering", `shown` boleh peta lama dari (revision, k) yang sama.
    """
    kind: str
    text: str = ""
    shown: MapResult | None = None


class MapController(QObject):
    state_changed = Signal()

    def __init__(self, controller: SessionController, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.activities_pct = 100                  # persen bulat 0..100
        self.paths_pct = DEFAULT_PATHS_PCT
        self.metric = "frequency"
        self.visible = False
        self.state = MapState("no_log", NO_LOG_TEXT)
        self.ranking: tuple | None = None          # milik revision saat ini
        self._revision: int | None = None
        self._cache: OrderedDict = OrderedDict()   # k -> (MapData, detik hitung)
        self._computing = False
        self._rendering = False
        self._deferred = False                     # ada job yang ditunda karena discovery
        controller.active_log_changed.connect(self._on_log_changed)
        controller.busy_changed.connect(self._on_busy_changed)

    # ---------------------------------------------------------------- info untuk view
    @property
    def session(self):
        return self.controller.session

    @property
    def n_activities(self) -> int | None:
        return len(self.ranking) if self.ranking is not None else None

    def k_for(self, pct: int) -> int | None:
        """Jumlah aktivitas untuk posisi slider; None bila ranking belum dihitung."""
        n = self.n_activities
        return None if n is None else activities_k(n, pct / 100)

    def full_paths(self, k: int) -> int | None:
        """Jumlah path peta penuh, HANYA dari cache dan hanya bila k < semua aktivitas."""
        n = self.n_activities
        if n is None or k >= n or n not in self._cache:
            return None
        return self._cache[n][0].n_paths

    @property
    def exportable(self) -> MapResult | None:
        """Peta yang boleh diekspor: sudah siap (sesuai setelan) dan tidak ada proses berat."""
        if self.state.kind != "ready" or self.controller.busy:
            return None
        return self.state.shown

    # ---------------------------------------------------------------- setelan
    def set_visible(self, visible: bool) -> None:
        if visible == self.visible:
            return
        self.visible = visible
        if visible:
            self._update()

    def set_activities(self, pct: int) -> None:
        if pct != self.activities_pct:
            self.activities_pct = pct
            self._update()

    def set_paths(self, pct: int) -> None:
        if pct != self.paths_pct:
            self.paths_pct = pct
            self._update()

    def set_metric(self, metric: str) -> None:
        if metric != self.metric:
            self.metric = metric
            self._update()

    # ---------------------------------------------------------------- kejadian
    def _on_log_changed(self) -> None:
        self._revision = self.session.revision
        self.ranking = None
        self._cache.clear()
        self._deferred = False
        # buang peta revision lama SEKARANG, juga saat tab tidak tampil
        self.state = MapState("computing", "Menghitung peta…")
        self._update()
        self.state_changed.emit()       # status di atas bisa sama persis dengan hasil _update

    def _on_busy_changed(self, *_) -> None:
        if self._deferred and self.controller.busy_kind != DISCOVERY_KIND:
            self._deferred = False
            self._update()

    # ---------------------------------------------------------------- inti
    def _set_state(self, kind: str, text: str = "", shown: MapResult | None = None) -> None:
        state = MapState(kind, text, shown)
        if state != self.state:
            self.state = state
            self.state_changed.emit()

    def _may_start(self) -> bool:
        if self.controller.busy_kind == DISCOVERY_KIND:
            self._deferred = True
            return False
        return True

    def _update(self) -> None:
        if not self.visible or self.controller.closing:
            return
        s = self.session
        if not s.has_log:
            self._set_state("no_log", NO_LOG_TEXT)
            return
        if not len(s.active):
            notes = apply_notes(s)
            self._set_state("empty", EMPTY_MAP_MESSAGE
                            + ("\n\nCatatan filter:\n" + "\n".join(notes) if notes else ""))
            return
        k = self.k_for(self.activities_pct)
        if k is None or k not in self._cache:
            self._start_compute(k)
        else:
            self._start_render(k)

    # ---------------------------------------------------------------- hitung
    def _computing_text(self, k: int | None) -> str:
        if k is None:
            return "Menghitung peta…"
        return f"Menghitung peta ({fmt_int(k)} dari {fmt_int(self.n_activities)} aktivitas)…"

    def _start_compute(self, k: int | None) -> None:
        may = self._may_start()
        self._set_state("computing", self._computing_text(k) if may or self._computing else WAIT_DISCOVERY_TEXT)
        if self._computing or not may:
            return
        rev, df, pct, ranking = self.session.revision, self.session.active, self.activities_pct, self.ranking

        def job(_progress):
            t0 = time.perf_counter()
            rank = ranking if ranking is not None else activity_ranking(df)
            data = compute_map(df, activities_k(len(rank), pct / 100), revision=rev, ranking=rank)
            return rank, data, time.perf_counter() - t0

        def done(payload):
            self._computing = False
            if rev == self.session.revision and not self.controller.closing:
                self.ranking = payload[0]
                self._store(payload[1], payload[2])
            self._update()

        def error(msg):
            self._computing = False
            if self.controller.closing:
                return
            if rev == self.session.revision and pct == self.activities_pct:
                self._set_state("error", "Process Map gagal dihitung:\n" + msg.split("\n\n")[0])
            else:
                self._update()

        self._computing = True
        if worker.start(job, done, error) is None:
            self._computing = False

    def _store(self, data: MapData, seconds: float) -> None:
        self._cache[data.k] = (data, seconds)
        self._cache.move_to_end(data.k)
        full = len(self.ranking)
        while len(self._cache) > CACHE_LIMIT:
            del self._cache[next(k for k in self._cache if k != full)]

    # ---------------------------------------------------------------- render
    def _target(self, k: int) -> tuple:
        return self.session.revision, k, self.paths_pct, self.metric

    def _start_render(self, k: int) -> None:
        self._cache.move_to_end(k)
        target = self._target(k)
        shown = self.state.shown
        if shown is not None and (shown.revision, shown.k, shown.paths_pct, shown.metric) == target:
            self._set_state("ready", "", shown)
            return
        # gambar lama hanya boleh tetap tampil untuk (revision, k) yang sama
        old = shown if shown is not None and (shown.revision, shown.k) == target[:2] else None
        may = self._may_start()
        self._set_state("rendering", RENDERING_TEXT if may or self._rendering else WAIT_DISCOVERY_TEXT, old)
        if self._rendering or not may:
            return
        data, compute_s = self._cache[k]
        _rev, _k, paths_pct, metric = target

        def job(_progress):
            t0 = time.perf_counter()
            view = apply_paths(data, paths_pct / 100)
            dot = render_map_dot(view, metric)
            try:
                svg = render_dot(dot, "svg")
                png = None if svg_is_valid(svg) else render_dot(dot, "png")
            except RenderError as exc:
                return False, str(exc)
            return True, MapResult(data.revision, data.k, paths_pct, metric, view, dot, svg, png,
                                   compute_s, time.perf_counter() - t0)

        def current() -> bool:
            return self.session.revision == target[0] and self.k_for(self.activities_pct) == target[1] \
                and (self.paths_pct, self.metric) == target[2:]

        def finish(ok, value):
            self._rendering = False
            if self.controller.closing:
                return
            if not current():
                self._update()
            elif ok:
                self._set_state("ready", "", value)
            else:                                   # gambar lama TIDAK dipertahankan
                self._set_state("error", "Peta tidak bisa dirender: " + value)

        self._rendering = True
        if worker.start(job, lambda p: finish(*p), lambda m: finish(False, m.split("\n\n")[0])) is None:
            self._rendering = False

"""Render Petri net: visualizer PM4Py -> DOT source -> SVG/PNG lewat Graphviz `dot`.

DOT diambil dari `graphviz.Digraph.source` hasil visualizer Petri net PM4Py (tanpa render
oleh library graphviz). Gambar dibuat dengan menjalankan `dot` lewat stdin/stdout, jadi
tidak ada file sementara. SVG tampilan dan SVG/PNG ekspor berasal dari DOT yang sama.

`dot` tidak ditemukan atau gagal -> RenderError (pesan jelas); model tidak tersentuh.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import time

PNG_DPI = 150
STDERR_LIMIT = 1500
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0


class RenderError(Exception):
    """Gambar model tidak bisa dibuat (Graphviz tidak ada / gagal)."""


def find_dot() -> str | None:
    """Path executable Graphviz `dot`, atau None bila tidak ada di PATH."""
    return shutil.which("dot")


def _dot_or_raise() -> str:
    exe = find_dot()
    if exe is None:
        raise RenderError("Graphviz 'dot' tidak ditemukan di PATH. Pasang Graphviz dan pastikan folder "
                          "bin-nya ada di PATH, lalu jalankan ulang aplikasi. Model tetap tersedia "
                          "(PNML dan ringkasan run tetap bisa diekspor).")
    return exe


def graphviz_version() -> str | None:
    """Versi Graphviz dari `dot -V` (mis. '16.1.2'), None bila `dot` tidak ada/gagal."""
    exe = find_dot()
    if exe is None:
        return None
    try:
        out = subprocess.run([exe, "-V"], capture_output=True, timeout=30, creationflags=_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return None
    text = (out.stderr or b"").decode("utf-8", "replace") + (out.stdout or b"").decode("utf-8", "replace")
    m = re.search(r"version\s+(\S+)", text)
    return m.group(1) if m else None


def petri_dot(net, im, fm) -> str:
    """DOT source dari visualizer Petri net PM4Py (parameter default)."""
    from pm4py.visualization.petri_net import visualizer as pn_visualizer
    try:
        return pn_visualizer.apply(net, im, fm).source
    except Exception as exc:  # visualizer PM4Py gagal: laporkan sebagai kegagalan render
        raise RenderError(f"Visualizer Petri net PM4Py gagal: {type(exc).__name__}: {exc}") from exc


def render_dot(dot: str, fmt: str, dpi: int | None = None) -> bytes:
    """Render DOT ke `fmt` ('svg' / 'png') lewat `dot -T<fmt>` (stdin -> stdout, tanpa file)."""
    if fmt not in ("svg", "png"):
        raise ValueError(f"Format tidak didukung: {fmt!r}")
    args = [_dot_or_raise(), f"-T{fmt}"]
    if dpi is not None:
        args.append(f"-Gdpi={int(dpi)}")
    try:
        out = subprocess.run(args, input=dot.encode("utf-8"), capture_output=True, creationflags=_NO_WINDOW)
    except OSError as exc:
        raise RenderError(f"Graphviz 'dot' tidak bisa dijalankan: {exc}") from exc
    if out.returncode != 0 or not out.stdout:
        err = (out.stderr or b"").decode("utf-8", "replace").strip()[:STDERR_LIMIT]
        raise RenderError(f"Graphviz 'dot' gagal membuat {fmt.upper()} (kode {out.returncode})"
                          + (f":\n{err}" if err else "."))
    return out.stdout


def render_model(result) -> bool:
    """Isi result.dot + result.svg + waktu render (DOT + SVG). Gagal -> result.render_error, False.

    Objek hasil discovery (net, im, fm, catatan run) tetap utuh apa pun hasilnya.
    """
    result.dot, result.svg, result.render_error = None, None, None
    result.with_render_time(None)
    t0 = time.perf_counter()
    try:
        result.dot = petri_dot(result.net, result.im, result.fm)
        result.svg = render_dot(result.dot, "svg")
    except RenderError as exc:
        result.svg, result.render_error = None, str(exc)
        return False
    result.with_render_time(time.perf_counter() - t0)
    return True

"""File → Filter stack → Simpan…/Muat…, File → Ekspor → Log aktif (XES)…, dan baris
"Atribut log" di ringkasan Import (A2b-2 langkah 3). Offscreen; dialog file & pesan di-
monkeypatch, selesainya proses background ditunggu lewat kondisi (tanpa sleep tetap).
"""

import json
import os
import sys
import time
import warnings

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
warnings.filterwarnings("ignore")

import pandas as pd  # noqa: E402
import pytest  # noqa: E402

QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QStandardPaths  # noqa: E402

from analyzer.export import EMPTY_LOG_MESSAGE  # noqa: E402
from analyzer.filters import (AttributeFilter, CaseSubsetFilter, TimeframeFilter, VariationFilter,  # noqa: E402
                              stack_to_json)
from analyzer.formatting import fmt_bytes  # noqa: E402
from analyzer.loader import read_xes_raw  # noqa: E402
from analyzer.mapping import auto_mapping, normalize  # noqa: E402
from analyzer.session import STACK_KEY, filter_stack_attr_text, summarize_log_attributes  # noqa: E402

SYNTHETIC = os.path.join(ROOT, "data", "synthetic_edge_cases.xes")
STACK = [AttributeFilter("mandatory", "concept:name", ("O_Accepted",)),
         VariationFilter(mode="cases_per_variant", min=1, max=None)]


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture(scope="module")
def raw():
    return read_xes_raw(SYNTHETIC)


def wait_for(app, cond, timeout=30.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.005)
    app.processEvents()
    return cond()


class Dialogs:
    """Pengganti QFileDialog: mencatat folder awal yang diminta dan mengembalikan path antrean."""

    def __init__(self):
        self.save, self.open, self.calls = [], [], []

    def get_save(self, _parent, _title, start, _filters="", *a, **k):
        self.calls.append(("save", start))
        path = self.save.pop(0) if self.save else ""
        return path, (_filters.split(";;")[0] if path else "")

    def get_open(self, _parent, _title, start, _filters="", *a, **k):
        self.calls.append(("open", start))
        return (self.open.pop(0) if self.open else ""), ""


def _load_raw(c, raw):
    c.pending = raw
    c.raw_parsed.emit(raw)
    c.session.commit(raw, normalize(raw.df, auto_mapping(raw.df.columns)))
    c.log_loaded.emit()
    c.active_log_changed.emit()


@pytest.fixture
def win(app, raw, monkeypatch):
    import gui.main_window as mw
    boxes = []
    for name in ("information", "warning"):
        monkeypatch.setattr(mw.QMessageBox, name, lambda *a, _n=name, **k: boxes.append((_n, a[1:])))
    dialogs = Dialogs()
    monkeypatch.setattr(mw.QFileDialog, "getSaveFileName", dialogs.get_save)
    monkeypatch.setattr(mw.QFileDialog, "getOpenFileName", dialogs.get_open)
    w = mw.MainWindow()
    w.boxes, w.dialogs = boxes, dialogs
    _load_raw(w.controller, raw)
    yield w
    if w.filter_dialog is not None:
        w.filter_dialog.reject()
    w.close()


def apply(app, win, stack):
    c = win.controller
    assert c.apply_filters(stack)
    assert wait_for(app, lambda: not c.busy)
    assert c.session.filters == stack


# ================================================================ logika tanpa GUI
def test_fmt_bytes():
    assert fmt_bytes(512) == "512 byte"
    assert fmt_bytes(176_271) == "172,1 KiB"
    assert fmt_bytes(int(25.8 * 1024 ** 2)) == "25,8 MiB"
    assert fmt_bytes(3 * 1024 ** 3) == "3,0 GiB"


def test_filter_stack_attr_summary():
    stack = [AttributeFilter("mandatory", "concept:name", ("A",)),
             TimeframeFilter(mode="contained", start=pd.Timestamp("2014-01-01", tz="UTC"),
                             end=pd.Timestamp("2015-01-01", tz="UTC")),
             CaseSubsetFilter(mode="first_by_start", n=5)]
    text, pretty = filter_stack_attr_text(stack_to_json(stack, indent=None))
    assert text == ("3 filter: Attribute mandatory · Timeframe contained · "
                    "Case subset N case pertama menurut waktu mulai")
    assert json.loads(pretty) == json.loads(stack_to_json(stack)) and "\n" in pretty
    assert filter_stack_attr_text(stack_to_json([]))[0] == "tanpa filter (0 filter)"
    bad, raw_text = filter_stack_attr_text("{bukan json")
    assert bad.startswith("tidak bisa dibaca: JSON tidak valid") and raw_text == "{bukan json"
    assert filter_stack_attr_text('{"schema": "lain"}')[0].startswith("tidak bisa dibaca: Bukan file")


def test_log_attribute_summary_does_not_flood():
    attrs = {f"meta_{i}": "x" * 500 for i in range(40)}
    attrs["pma:source"] = "sepsis_cases.xes.gz"
    attrs[STACK_KEY] = stack_to_json(STACK)
    las = summarize_log_attributes(attrs)
    assert las.n_total == 42
    assert [k for k, _ in las.rows[:2]] == ["pma:source", STACK_KEY]
    assert las.rows[0][1] == "sepsis_cases.xes.gz"
    assert las.rows[1][1] == "2 filter: Attribute mandatory · Variation jumlah case per varian"
    assert len(las.rows) == 7 and len(las.others) == 35
    assert all(len(t) <= 80 for k, t in las.rows[2:])
    assert summarize_log_attributes({}).n_total == 0


# ================================================================ Simpan / Muat
def test_save_disabled_when_stack_empty_and_default_dir_documents(app, win, tmp_path):
    assert not win.save_stack_action.isEnabled() and win.load_stack_action.isEnabled()
    apply(app, win, STACK)
    assert win.save_stack_action.isEnabled()
    path = tmp_path / "stack"                                   # tanpa ekstensi -> .json
    win.dialogs.save.append(str(path))
    win.save_filter_stack()
    docs = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation)
    kind, start = win.dialogs.calls[0]
    assert kind == "save" and os.path.dirname(start) == docs
    assert os.path.basename(start) == "synthetic_edge_cases_filter_stack.json"
    assert not os.path.abspath(start).startswith(os.path.join(ROOT, "data"))
    saved = tmp_path / "stack.json"
    assert json.loads(saved.read_text(encoding="utf-8")) == json.loads(stack_to_json(STACK))
    win.dialogs.save.append("")                                 # dialog berikut: folder terakhir
    win.save_filter_stack()
    assert os.path.dirname(win.dialogs.calls[1][1]) == str(tmp_path)


def test_csv_export_dialog_starts_in_documents(app, win):
    win.export_csv("cases")                                     # dibatalkan (path kosong)
    docs = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation)
    assert os.path.dirname(win.dialogs.calls[0][1]) == docs


def test_load_opens_dialog_without_applying(app, win, tmp_path):
    p = tmp_path / "s.json"
    p.write_text(stack_to_json(STACK), encoding="utf-8")
    rev = win.controller.session.revision
    win.dialogs.open.append(str(p))
    win.load_filter_stack()
    dlg = win.filter_dialog
    assert dlg is not None and dlg.isVisible() and dlg.stack == STACK
    assert win.controller.session.filters == [] and win.controller.session.revision == rev
    assert not win.load_stack_action.isEnabled()                # nonaktif selama dialog terbuka
    win.load_filter_stack()                                     # dipicu paksa -> pesan, tanpa dialog baru
    assert win.boxes[-1][1][1] == "Tutup dialog Filter… dulu." and win.filter_dialog is dlg
    dlg.btn_apply.click()
    assert wait_for(app, lambda: not win.controller.busy and win.controller.session.filters == STACK)
    assert win.load_stack_action.isEnabled()


def test_load_roundtrip_save_reset_load(app, win, tmp_path):
    apply(app, win, STACK)
    n_active = len(win.controller.session.active)
    win.dialogs.save.append(str(tmp_path / "rt.json"))
    win.save_filter_stack()
    apply(app, win, [])                                         # Reset semua
    win.dialogs.open.append(str(tmp_path / "rt.json"))
    win.load_filter_stack()
    assert win.filter_dialog.stack == STACK
    win.filter_dialog.btn_apply.click()
    assert wait_for(app, lambda: not win.controller.busy and win.controller.session.filters == STACK)
    assert len(win.controller.session.active) == n_active


@pytest.mark.parametrize("content", ["{rusak", '{"schema": "x", "version": 1, "filters": []}',
                                     '{"schema": "ProcessMiningAnalyzer.filter_stack", "version": 1, '
                                     '"filters": [{"type": "nope", "mode": "x", "params": {}}]}',
                                     b"\xff\xfe\x00bukan-utf8"])
def test_load_corrupt_file_shows_message(app, win, tmp_path, content):
    apply(app, win, STACK)
    rev = win.controller.session.revision
    p = tmp_path / "bad.json"
    (p.write_bytes if isinstance(content, bytes) else lambda c: p.write_text(c, encoding="utf-8"))(content)
    win.dialogs.open.append(str(p))
    win.load_filter_stack()
    assert win.filter_dialog is None
    kind, (title, msg) = win.boxes[-1]
    assert kind == "warning" and title == "Muat filter stack" and "tidak berubah" in msg
    assert win.controller.session.filters == STACK and win.controller.session.revision == rev


def test_load_missing_file(app, win, tmp_path):
    win.dialogs.open.append(str(tmp_path / "tidak-ada.json"))
    win.load_filter_stack()
    assert win.filter_dialog is None and win.boxes[-1][0] == "warning"


def test_loaded_stack_with_problems_marked(app, win, tmp_path):
    stack = [AttributeFilter("mandatory", "kolom_tidak_ada", ("x",)), CaseSubsetFilter(mode="first_by_start", n=0)]
    p = tmp_path / "p.json"
    p.write_text(stack_to_json(stack), encoding="utf-8")
    win.dialogs.open.append(str(p))
    win.load_filter_stack()
    dlg = win.filter_dialog
    assert dlg.stack == stack and dlg.problems and not dlg.btn_apply.isEnabled()
    assert all(dlg.list.item(i).text().startswith("⚠") for i in range(2))


# ================================================================ ekspor XES dari menu
def guarded(w):
    return {"Buka file": w.open_action.isEnabled(), "Ekspor": any(a.isEnabled() for a in w.export_actions),
            "Filter…": w.filter_bar.btn_filter.isEnabled(), "Muat": w.load_stack_action.isEnabled(),
            "Simpan": w.save_stack_action.isEnabled(), "Buka (Import)": w.import_view.btn_open.isEnabled(),
            "Gunakan mapping": w.import_view.btn_apply.isEnabled()}


def test_export_xes_background_then_reimport(app, win, tmp_path):
    apply(app, win, STACK)
    c, s = win.controller, win.controller.session
    n_cases, n_events = s.active["case:concept:name"].nunique(), len(s.active)
    target = tmp_path / "hasil"                                 # tanpa ekstensi -> .xes.gz
    win.dialogs.save.append(str(target))
    win.export_xes()
    start = win.dialogs.calls[0][1]
    assert os.path.basename(start) == "synthetic_edge_cases_log_aktif.xes.gz"
    # belum ada processEvents: worker belum mungkin selesai -> busy, semua aksi terkait nonaktif
    assert c.busy and c.busy_kind == "export"
    assert not any(guarded(win).values()), guarded(win)
    assert wait_for(app, lambda: not c.busy)
    out = tmp_path / "hasil.xes.gz"
    assert out.exists()
    kind, (title, msg) = win.boxes[-1]
    assert kind == "information" and title == "Ekspor XES"
    assert f"{n_cases} case" in msg and f"{n_events} event" in msg and ("KiB" in msg or "byte" in msg)

    raw2 = read_xes_raw(str(out))
    assert raw2.log_attributes["pma:source"] == "synthetic_edge_cases.xes"
    _load_raw(c, raw2)
    assert s.active["case:concept:name"].nunique() == n_cases and len(s.active) == n_events
    text = win.import_view.lbl_summary.text()
    assert "Atribut log (2)" in text and "pma:source" in text
    assert "2 filter: Attribute mandatory · Variation jumlah case per varian" in text
    win.import_view._on_summary_link("log-attr:filter-stack")
    shown = win.import_view.text_dialog.text_view.toPlainText()
    assert json.loads(shown) == json.loads(stack_to_json(STACK))
    win.import_view.text_dialog.reject()


def test_export_xes_plain_extension(app, win, tmp_path, monkeypatch):
    import gui.main_window as mw
    monkeypatch.setattr(mw.QFileDialog, "getSaveFileName", lambda *_a, **_k: (str(tmp_path / "a"), "XES (*.xes)"))
    win.export_xes()
    assert wait_for(app, lambda: not win.controller.busy)
    assert (tmp_path / "a.xes").exists() and win.boxes[-1][0] == "information"


def test_export_xes_zero_cases_no_dialog(app, win, tmp_path):
    apply(app, win, [AttributeFilter("mandatory", "concept:name", ("tidak-ada",))])
    win.export_xes()
    assert not win.dialogs.calls and win.boxes[-1][1][1] == EMPTY_LOG_MESSAGE
    assert not list(tmp_path.iterdir())


def test_import_summary_plain_log_attribute(app, win):
    text = win.import_view.lbl_summary.text()          # log sintetis: satu atribut log biasa
    assert "Atribut log (1)" in text and "<code>origin</code>: csv" in text and "Lihat…" not in text


def test_import_summary_hidden_without_log_attributes(app, win, raw):
    import dataclasses
    _load_raw(win.controller, dataclasses.replace(raw, log_attributes={}))
    assert "Atribut log" not in win.import_view.lbl_summary.text()

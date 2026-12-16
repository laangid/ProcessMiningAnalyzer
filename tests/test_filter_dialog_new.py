"""Editor Timeframe / Variation / Performance / Case subset di dialog Filter… (A2b-2 langkah 2)
dan analyzer.stats.log_profile. Offscreen, tanpa timing: store info log sinkron, atau
dipicu manual (FakeProfiles) untuk menguji keadaan "Menghitung info log…".

Stack hasil dialog dibandingkan dengan stack yang dibangun langsung lewat analyzer/filters.py.
"""

import os
import sys
import warnings

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
warnings.filterwarnings("ignore")

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pytest  # noqa: E402

QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QObject, Signal  # noqa: E402

from analyzer import core  # noqa: E402
from analyzer.filters import (CaseSubsetFilter, PerformanceFilter, TimeframeFilter, VariationFilter,  # noqa: E402
                              apply_stack, stack_from_json, stack_to_json)
from analyzer.loader import read_xes_raw  # noqa: E402
from analyzer.mapping import auto_mapping  # noqa: E402
from analyzer.session import LogSession  # noqa: E402
from analyzer.stats import compute_log_stats, log_profile  # noqa: E402
from gui.filter_dialog import (DURATION_UNITS, PROFILE_PENDING, FilterDialog, best_duration_unit,  # noqa: E402
                               default_timeframe_range, from_qdatetime, seconds_from_display, to_qdatetime)
from gui.log_profile_store import LogProfileStore  # noqa: E402
from gui.value_picker import ValueCatalogStore  # noqa: E402

SYNTHETIC = os.path.join(ROOT, "data", "synthetic_edge_cases.xes")
DAY = 86400


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture(scope="module")
def raw():
    return read_xes_raw(SYNTHETIC)


@pytest.fixture
def session(raw):
    s = LogSession()
    s.load(raw, auto_mapping(raw.df.columns))
    return s


def make_dialog(session, filters=(), profiles=None):
    store = ValueCatalogStore(session, synchronous=True)
    return FilterDialog(session, store, list(filters), profiles=profiles)


def ts(text):
    return pd.Timestamp(text, tz="UTC")


class FakeProfiles(QObject):
    """Store info log yang selesai hanya saat finish() dipanggil (meniru hitungan background)."""
    ready = Signal()
    failed = Signal(str)

    def __init__(self, session):
        super().__init__()
        self.session, self._p, self.requests = session, None, 0

    def get(self):
        return self._p

    def request(self):
        self.requests += 1

    def finish(self):
        self._p = log_profile(self.session.normalized.df)
        self.ready.emit()


# ================================================================ log_profile
def test_log_profile_matches_existing_stats(session):
    df = session.normalized.df
    p = log_profile(df)
    st = compute_log_stats(df, resource_mapped=True)
    cd = core.case_durations(df)
    assert p.n_cases == st.glob.n_cases == cd.shape[0]
    assert p.n_events == len(df)
    assert p.n_variants == st.glob.n_variants
    assert p.max_cases_per_variant == int(st.variants["n_cases"].max())
    assert p.ev_min == int(cd["n_events"].min()) and p.ev_max == int(cd["n_events"].max())
    assert p.dur_min == pytest.approx(cd["duration_days"].min() * DAY)
    assert p.dur_max == pytest.approx(cd["duration_days"].max() * DAY)
    assert p.start == pd.Timestamp(df["time:timestamp"].min()).tz_convert("UTC")
    assert p.end == pd.Timestamp(df["time:timestamp"].max()).tz_convert("UTC")


def test_log_profile_empty(session):
    p = log_profile(session.normalized.df.iloc[:0])
    assert p.n_cases == 0 and p.start is None and p.n_variants == 0


def test_profile_store_cache_and_log_change(app, session, raw):
    store = LogProfileStore(session, synchronous=True)
    hits = []
    store.ready.connect(lambda: hits.append(1))
    store.request()
    p1 = store.get()
    assert p1 is not None and hits == [1]
    store.request()                                  # dari cache
    assert store.get() is p1 and hits == [1, 1]
    session.load(raw, auto_mapping(raw.df.columns))  # log ternormalisasi baru -> cache dibuang
    assert store.get() is None


# ================================================================ helper satuan & waktu
@pytest.mark.parametrize("seconds", [0, 1, 59, 61, 3599, 86399, 2_419_200, 2_419_201, 31_536_001, 123_456_789])
def test_duration_display_roundtrip_every_unit(seconds):
    for _label, k, decimals in DURATION_UNITS:
        shown = round(seconds / k, decimals)          # nilai yang dipegang QDoubleSpinBox
        assert seconds_from_display(shown, k) == seconds


def test_best_duration_unit():
    names = [u[0] for u in DURATION_UNITS]
    assert names[best_duration_unit(28 * DAY, None)] == "hari"
    assert names[best_duration_unit(0, 90 * 60)] == "menit"
    assert names[best_duration_unit(2 * 3600, 5 * 3600)] == "jam"
    assert names[best_duration_unit(2_419_201)] == "hari"


def test_qdatetime_roundtrip_ms_utc(app):
    t = ts("2014-05-13 16:53:20.123")
    assert from_qdatetime(to_qdatetime(t)) == t
    assert from_qdatetime(to_qdatetime(pd.Timestamp("2014-05-13 16:53:20.123"))) == t   # naif = UTC
    assert from_qdatetime(to_qdatetime(None)) is None


def test_default_range_floor_ceil_ms():
    class P:
        start, end = ts("2020-01-01 00:00:00.0004567"), ts("2020-01-02 00:00:00.0001")
    a, b = default_timeframe_range(P)
    assert a == ts("2020-01-01 00:00:00.000") and b == ts("2020-01-02 00:00:00.001")
    assert default_timeframe_range(None) == (None, None)


# ================================================================ dialog: menu
def test_add_menu_has_eight_types(app, session):
    dlg = make_dialog(session)
    titles = [a.text() for a in dlg.btn_add.menu().actions()]
    assert titles == ["Attribute", "Attribute rentang", "Endpoints", "Follower", "Timeframe", "Variation",
                      "Performance", "Case subset"]


# ================================================================ Timeframe
def test_timeframe_default_is_log_range(app, session):
    dlg = make_dialog(session)
    dlg.add_filter("timeframe")
    start, end = default_timeframe_range(log_profile(session.normalized.df))
    assert dlg.stack == [TimeframeFilter(mode="contained", start=start, end=end)]
    assert not dlg.problems and dlg.btn_apply.isEnabled()


def test_timeframe_widgets_build_same_filter(app, session):
    dlg = make_dialog(session)
    dlg.add_filter("timeframe")
    ed = dlg.timeframe_editor
    ed.cb_mode.setCurrentIndex(ed.cb_mode.findData("intersecting"))
    ed.dt["start"].setDateTime(to_qdatetime(ts("2021-01-02 03:04:05.678")))
    ed.dt["end"].setDateTime(to_qdatetime(ts("2021-02-01 00:00:00.001")))
    want = TimeframeFilter(mode="intersecting", start=ts("2021-01-02 03:04:05.678"),
                           end=ts("2021-02-01 00:00:00.001"))
    assert dlg.stack == [want]
    assert dlg.timeframe_editor.dt["start"].text() == "2021-01-02 03:04:05.678"
    df = session.normalized.df
    assert apply_stack(df, dlg.stack).df.equals(apply_stack(df, [want]).df)


def test_timeframe_start_after_end_blocks_apply_and_reset(app, session):
    dlg = make_dialog(session)
    dlg.add_filter("timeframe")
    ed = dlg.timeframe_editor
    ed.dt["start"].setDateTime(to_qdatetime(ts("2030-01-01")))
    assert dlg.problems and not dlg.btn_apply.isEnabled()
    assert dlg.list.item(0).text().startswith("⚠")
    ed.btn_reset.click()
    start, end = default_timeframe_range(log_profile(session.normalized.df))
    assert dlg.stack[0].start == start and dlg.stack[0].end == end
    assert dlg.btn_apply.isEnabled()


def test_timeframe_waits_for_profile_then_autofills(app, session):
    prof = FakeProfiles(session)
    dlg = make_dialog(session, profiles=prof)
    dlg.add_filter("timeframe")
    assert dlg.stack[0].start is None and dlg.problems          # belum ada info log
    assert dlg.timeframe_editor.lbl_info.text() == PROFILE_PENDING
    ed = dlg.timeframe_editor                                   # tetap bisa diisi
    ed.cb_mode.setCurrentIndex(ed.cb_mode.findData("started"))
    ed.dt["start"].setDateTime(to_qdatetime(ts("2000-01-01")))
    prof.finish()
    _s, end = default_timeframe_range(prof.get())
    assert dlg.stack == [TimeframeFilter(mode="started", start=ts("2000-01-01"), end=end)]
    assert "Rentang log asli" in dlg.timeframe_editor.lbl_info.text()


def test_loaded_timeframe_without_bounds_not_autofilled(app, session):
    prof = FakeProfiles(session)
    loaded = TimeframeFilter(mode="contained", start=None, end=None)
    dlg = make_dialog(session, [loaded], profiles=prof)
    prof.finish()
    assert dlg.stack == [loaded] and dlg.problems


# ================================================================ Variation
def test_variation_default_and_unlimited(app, session):
    dlg = make_dialog(session)
    dlg.add_filter("variation")
    assert dlg.stack == [VariationFilter(mode="cases_per_variant", min=1, max=None)]
    assert dlg.btn_apply.isEnabled()
    dlg.update_notes()
    assert "tidak membuang case" in dlg.lbl_notes.text()
    p = log_profile(session.normalized.df)
    assert dlg.variation_editor.lbl_info.text() == (
        f"Log asli: {p.n_variants} varian, case per varian maks {p.max_cases_per_variant}.")
    ed = dlg.variation_editor
    ed.rng.spin_min.setValue(2)
    assert dlg.stack == [VariationFilter(mode="cases_per_variant", min=2, max=None)]
    ed.rng.chk_unlimited.setChecked(False)
    ed.rng.spin_max.setValue(3)
    assert dlg.stack == [VariationFilter(mode="cases_per_variant", min=2, max=3)]
    ed.rng.spin_min.setValue(5)
    assert dlg.problems and not dlg.btn_apply.isEnabled()      # min > max


def test_variation_after_keep_selected_matches_direct(app, session):
    from analyzer.filters import AttributeFilter
    keep = AttributeFilter(mode="keep_selected", column="lifecycle:transition", values=("complete",))
    dlg = make_dialog(session, [keep])
    dlg.add_filter("variation")
    dlg.variation_editor.rng.spin_min.setValue(2)
    want = [keep, VariationFilter(mode="cases_per_variant", min=2, max=None)]
    assert dlg.stack == want
    df = session.normalized.df
    assert apply_stack(df, dlg.stack).df.equals(apply_stack(df, want).df)


# ================================================================ Performance
def test_performance_duration_units_to_seconds(app, session):
    dlg = make_dialog(session)
    dlg.add_filter("performance")
    assert dlg.stack == [PerformanceFilter(mode="duration", min=0, max=None)]
    ed = dlg.performance_editor
    ed.cb_unit.setCurrentIndex(2)                               # hari
    ed.rng.spin_min.setValue(28)
    assert dlg.stack == [PerformanceFilter(mode="duration", min=28 * DAY, max=None)]
    assert isinstance(dlg.stack[0].min, int)
    ed.cb_unit.setCurrentIndex(1)                               # jam: tampilan 672, filter sama
    assert ed.rng.spin_min.value() == 672
    assert dlg.stack == [PerformanceFilter(mode="duration", min=28 * DAY, max=None)]
    ed.rng.chk_unlimited.setChecked(False)
    ed.rng.spin_max.setValue(1000.5)                            # jam
    assert dlg.stack == [PerformanceFilter(mode="duration", min=28 * DAY, max=3_601_800)]
    ed.rng.chk_unlimited.setChecked(True)
    assert dlg.stack[0].max is None


def test_performance_loaded_odd_seconds_survive_unit_change(app, session):
    f = PerformanceFilter(mode="duration", min=2_419_201, max=None)
    dlg = make_dialog(session, [f])
    ed = dlg.performance_editor
    for i in range(len(DURATION_UNITS)):
        ed.cb_unit.setCurrentIndex(i)
        assert dlg.stack == [f]
    ed.rng.chk_unlimited.setChecked(False)                      # max = tampilan min, dibulatkan ke detik
    assert dlg.stack[0].min == 2_419_201


def test_performance_events_metric_int(app, session):
    dlg = make_dialog(session)
    dlg.add_filter("performance")
    ed = dlg.performance_editor
    ed.cb_metric.setCurrentIndex(ed.cb_metric.findData("events"))
    assert not ed.cb_unit.isVisibleTo(ed)
    ed.rng.spin_min.setValue(20)
    assert dlg.stack == [PerformanceFilter(mode="events", min=20, max=None)]
    assert type(dlg.stack[0].min) is int
    p = log_profile(session.normalized.df)
    assert f"min {p.ev_min} – maks {p.ev_max}" in ed.lbl_info.text()
    ed.cb_metric.setCurrentIndex(ed.cb_metric.findData("duration"))   # ganti metrik -> reset
    assert dlg.stack == [PerformanceFilter(mode="duration", min=0, max=None)]


# ================================================================ Case subset
def test_case_subset_default_zero_blocks_apply(app, session):
    dlg = make_dialog(session)
    dlg.add_filter("case_subset")
    assert dlg.stack == [CaseSubsetFilter(mode="first_by_start", n=0)]
    assert dlg.problems and not dlg.btn_apply.isEnabled()
    assert dlg.list.item(0).text().startswith("⚠")
    dlg.case_subset_editor.spin_n.setValue(3)
    assert dlg.stack == [CaseSubsetFilter(mode="first_by_start", n=3)]
    assert dlg.btn_apply.isEnabled()
    df = session.normalized.df
    assert apply_stack(df, dlg.stack).df["case:concept:name"].nunique() == 3


# ================================================================ load -> tampil -> tidak berubah
def test_loaded_stack_unchanged_by_visiting_editors(app, session):
    stack = [TimeframeFilter(mode="completed", start=ts("2020-01-01 00:00:00.5"), end=ts("2030-01-01")),
             VariationFilter(mode="cases_per_variant", min=2, max=4),
             PerformanceFilter(mode="duration", min=90 * 60, max=2.5 * DAY),
             PerformanceFilter(mode="events", min=3, max=None),
             CaseSubsetFilter(mode="first_by_start", n=5)]
    stack = stack_from_json(stack_to_json(stack))
    dlg = make_dialog(session, stack)
    for i in range(len(stack)):
        dlg.list.setCurrentRow(i)
    assert dlg.stack == stack
    assert dlg.performance_editor.cb_unit.currentText() == "menit"   # 90 menit & 3600 menit
    dlg.list.setCurrentRow(3)
    assert dlg.performance_editor.cb_unit.isHidden()


def test_apply_from_dialog_equals_direct_stack(app, session):
    df = session.normalized.df
    want = [VariationFilter(mode="cases_per_variant", min=1, max=None), PerformanceFilter(mode="events", min=2, max=None),
            CaseSubsetFilter(mode="first_by_start", n=4)]
    dlg = make_dialog(session)
    dlg.add_filter("variation")
    dlg.add_filter("performance")
    pe = dlg.performance_editor
    pe.cb_metric.setCurrentIndex(pe.cb_metric.findData("events"))
    pe.rng.spin_min.setValue(2)
    dlg.add_filter("case_subset")
    dlg.case_subset_editor.spin_n.setValue(4)
    assert dlg.stack == want
    got, exp = apply_stack(df, dlg.stack), apply_stack(df, want)
    assert got.df.equals(exp.df)
    assert np.unique(got.df["case:concept:name"]).size == 4

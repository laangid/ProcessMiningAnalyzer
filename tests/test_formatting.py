"""Helper format angka gaya Indonesia (analyzer/formatting.py)."""

import os
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from analyzer.formatting import (MISSING, fmt_dec, fmt_days, fmt_duration_auto, fmt_int, fmt_pct, fmt_seconds,  # noqa: E402
                                 fmt_ts, fmt_ts_utc, fmt_value)


@pytest.mark.parametrize("x, expected", [
    (0, "0"), (7, "7"), (999, "999"), (1050, "1.050"), (31509, "31.509"), (1202267, "1.202.267"),
    (-1234567, "-1.234.567"), (np.int64(15214), "15.214"),
])
def test_fmt_int(x, expected):
    assert fmt_int(x) == expected


@pytest.mark.parametrize("x, nd, expected", [
    (0, 2, "0,00"), (21.9, 2, "21,90"), (1234.5, 2, "1.234,50"), (-1234.5, 2, "-1.234,50"),
    (0.005, 2, "0,01"), (2.675, 2, "2,67"),            # 2.675 tersimpan sebagai 2.67499999...
    (-0.001, 2, "0,00"),                                # tidak ada "-0,00"
    (1234567.891, 1, "1.234.567,9"), (np.float64(18.125), 2, "18,12"),
])
def test_fmt_dec(x, nd, expected):
    assert fmt_dec(x, nd) == expected


def test_fmt_pct_days_seconds():
    assert fmt_pct(2.857) == "2,86%"
    assert fmt_pct(100) == "100,00%"
    assert fmt_pct(0) == "0,00%"
    assert fmt_days(21.9) == "21,90 hari"
    assert fmt_days(0) == "0,00 hari"
    assert fmt_seconds(0.6) == "0,6 detik"
    assert fmt_seconds(68.04) == "68,0 detik"


@pytest.mark.parametrize("fn", [fmt_int, fmt_dec, fmt_pct, fmt_days, fmt_seconds, fmt_ts, fmt_ts_utc])
def test_missing(fn):
    assert fn(None) == MISSING
    assert fn(float("nan")) == MISSING
    assert fn(pd.NaT) == MISSING


def test_fmt_ts_utc():
    ts = pd.Timestamp("2016-01-01 10:51:15.304", tz="Europe/Amsterdam")
    assert fmt_ts(ts) == "2016-01-01 09:51:15"
    assert fmt_ts_utc(ts) == "2016-01-01 09:51:15 UTC"
    assert fmt_ts(pd.Timestamp("2016-01-01 09:51:15")) == "2016-01-01 09:51:15"   # naive dianggap UTC


def test_fmt_value():
    assert fmt_value(None) == ""
    assert fmt_value(float("nan")) == ""
    assert fmt_value(True) == "ya"
    assert fmt_value(15214) == "15.214"
    assert fmt_value(85.0) == "85"
    assert fmt_value(1234.5678) == "1.234,5678"
    assert fmt_value("A,b.c") == "A,b.c"
    assert fmt_value(pd.Timestamp("2016-01-01 09:51:15", tz="UTC")) == "2016-01-01 09:51:15"


@pytest.mark.parametrize("seconds, expected", [
    (0, "0 detik"), (0.5, "0 detik"), (1.5, "2 detik"), (2.5, "2 detik"), (45, "45 detik"),   # half-even
    (59.4, "59 detik"), (59.5, "1,0 menit"), (59.6, "1,0 menit"), (60, "1,0 menit"), (90, "1,5 menit"),
    (3594, "59,9 menit"), (3599, "1,0 jam"), (3600, "1,0 jam"), (11520, "3,2 jam"),
    (86040, "23,9 jam"), (86399, "1,0 hari"), (86400, "1,0 hari"), (1892160, "21,9 hari"),
    (86400 * 1234.5, "1.234,5 hari"),
    (-30, "-30 detik"), (-11520, "-3,2 jam"), (-0.4, "0 detik"),
    (np.float64(120), "2,0 menit"), (np.int64(7), "7 detik"),
    (None, MISSING), (float("nan"), MISSING), (pd.NA, MISSING),
])
def test_fmt_duration_auto(seconds, expected):
    assert fmt_duration_auto(seconds) == expected

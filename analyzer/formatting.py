"""Format angka untuk TAMPILAN (gaya Indonesia). Tanpa Qt, dipakai GUI dan scripts/inspect_log.py.

- Pemisah ribuan titik, desimal koma: 1.050 · 21,90 · 2,86% · 21,90 hari.
- Timestamp: YYYY-MM-DD HH:MM:SS dalam UTC.
- Nilai kosong (None/NaN/NaT) ditampilkan sebagai MISSING ("–").

Hanya untuk tampilan. Nilai internal dan ekspor CSV tetap angka mentah.

Pembulatan mengikuti format() Python pada nilai float biner (mis. 2.675 -> "2,67"
karena 2.675 tersimpan sebagai 2.67499999...). Hasil yang dibulatkan ke nol tidak
diberi tanda minus ("-0,00" -> "0,00").
"""

from __future__ import annotations

import math

import pandas as pd

MISSING = "–"
TS_FORMAT = "%Y-%m-%d %H:%M:%S"
_SWAP = str.maketrans({",": ".", ".": ","})


def _is_missing(x) -> bool:
    if x is None:
        return True
    try:
        return bool(pd.isna(x))
    except (TypeError, ValueError):
        return False


def _swap(s: str) -> str:
    return s.translate(_SWAP)


def fmt_int(x) -> str:
    """1050 -> '1.050'; -1234567 -> '-1.234.567'."""
    if _is_missing(x):
        return MISSING
    return _swap(f"{int(round(x)):,}")


def fmt_dec(x, nd: int = 2) -> str:
    """21.9 -> '21,90'; 1234.5 -> '1.234,50'."""
    if _is_missing(x):
        return MISSING
    x = float(x)
    if math.isinf(x):
        return "∞" if x > 0 else "-∞"
    s = f"{x:,.{nd}f}"
    if s.startswith("-") and float(s[1:].replace(",", "")) == 0:
        s = s[1:]
    return _swap(s)


def fmt_pct(x, nd: int = 2) -> str:
    """Input sudah dalam persen: 2.857 -> '2,86%'."""
    return MISSING if _is_missing(x) else fmt_dec(x, nd) + "%"


def fmt_days(x, nd: int = 2) -> str:
    """21.9 -> '21,90 hari'."""
    return MISSING if _is_missing(x) else fmt_dec(x, nd) + " hari"


def fmt_seconds(x, nd: int = 1) -> str:
    """0.6 -> '0,6 detik'."""
    return MISSING if _is_missing(x) else fmt_dec(x, nd) + " detik"


def fmt_duration_auto(seconds) -> str:
    """Durasi (detik) dengan satuan otomatis: detik (bulat), menit/jam/hari (1 desimal).

    Dipakai Process Map; durasi case di tempat lain tetap dalam hari (fmt_days).
    Satuan dipilih SETELAH pembulatan: satuan terkecil yang nilainya, sesudah dibulatkan,
    masih di bawah 60 detik / 60 menit / 24 jam (59,6 s -> '1,0 menit', bukan '60 detik').
    Pembulatan format() Python adalah half-even: 0,5 s -> '0 detik', 2,5 s -> '2 detik'.
    Nilai negatif tetap ditampilkan bertanda minus (tidak disembunyikan / di-clamp);
    yang dibulatkan ke nol tanpa minus. None/NaN -> MISSING.
    """
    if _is_missing(seconds):
        return MISSING
    x = float(seconds)
    if math.isinf(x):
        return fmt_dec(x)
    a = abs(x)
    for unit, size, limit, nd in (("detik", 1, 60, 0), ("menit", 60, 60, 1), ("jam", 3600, 24, 1),
                                  ("hari", 86400, None, 1)):
        value = a / size
        if limit is None or float(f"{value:.{nd}f}") < limit:
            break
    text = fmt_dec(value, nd)
    sign = "-" if x < 0 and float(f"{value:.{nd}f}") != 0 else ""
    return f"{sign}{text} {unit}"


def fmt_bytes(n) -> str:
    """Ukuran file: 176271 -> '172,1 KiB'; 27053670 -> '25,8 MiB'; < 1 KiB dalam byte."""
    if _is_missing(n):
        return MISSING
    n = int(n)
    if n < 1024:
        return f"{fmt_int(n)} byte"
    for unit, k in (("GiB", 1024 ** 3), ("MiB", 1024 ** 2), ("KiB", 1024)):
        if n >= k:
            return f"{fmt_dec(n / k, 1)} {unit}"
    return f"{fmt_int(n)} byte"


def fmt_ts(ts) -> str:
    """Timestamp -> 'YYYY-MM-DD HH:MM:SS' dalam UTC (tanpa label; label UTC ada di header/teks)."""
    if _is_missing(ts):
        return MISSING
    ts = pd.Timestamp(ts)
    ts = ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")
    return ts.strftime(TS_FORMAT)


def fmt_ts_utc(ts) -> str:
    """Timestamp -> 'YYYY-MM-DD HH:MM:SS UTC' untuk teks lepas."""
    s = fmt_ts(ts)
    return s if s == MISSING else s + " UTC"


def fmt_value(v) -> str:
    """Format umum untuk sel tabel dengan tipe campuran (preview, atribut)."""
    if isinstance(v, (list, tuple, dict, set)):
        return str(v)
    if _is_missing(v):
        return ""
    if isinstance(v, bool):
        return "ya" if v else "tidak"
    if isinstance(v, pd.Timestamp):
        return fmt_ts(v)
    if isinstance(v, int) or (hasattr(v, "dtype") and getattr(v.dtype, "kind", "") in "iu"):
        return fmt_int(v)
    if isinstance(v, float) or (hasattr(v, "dtype") and getattr(v.dtype, "kind", "") == "f"):
        v = float(v)
        if v.is_integer() and abs(v) < 1e15:
            return fmt_int(v)
        return _swap(f"{v:,.4f}".rstrip("0").rstrip("."))
    return str(v)

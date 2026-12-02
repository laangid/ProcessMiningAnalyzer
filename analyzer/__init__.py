"""Mesin analisis ProcessMiningAnalyzer (logika tanpa GUI).

Modul:
- loader     : parse XES via PM4Py (RawLog) + konstanta nama kolom standar
- mapping    : mapping kolom + normalisasi (NormalizedLog)
- session    : objek state pusat LogSession (log, mapping, filter stack, log aktif, revision)
- filters    : filter generik ala Disco (Attribute, Endpoints, Follower), filter stack, JSON
- core       : primitif bersama (durasi case)
- stats      : statistik log aktif (Global, Activity, Resource, Attribute, varian, case)
- export     : ekspor CSV
- formatting : format angka/waktu gaya Indonesia untuk UI
"""

__version__ = "1.0.0"

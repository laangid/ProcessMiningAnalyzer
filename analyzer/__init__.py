"""Mesin analisis ProcessMiningAnalyzer (logika tanpa GUI).

Modul:
- loader     : parse XES via PM4Py (RawLog) + konstanta nama kolom standar
- mapping    : mapping kolom + normalisasi (NormalizedLog)
- session    : objek state pusat LogSession (log, mapping, filter stack, log aktif, revision)
- filters    : filter generik ala Disco (Attribute, Endpoints, Follower), filter stack, JSON
- core       : primitif bersama (durasi case)
- stats      : statistik log aktif (Global, Activity, Resource, Attribute, varian, case)
- export     : ekspor CSV
- discovery  : Alpha Miner & Inductive Miner (PM4Py) atas log aktif, catatan run, tanda tangan struktur
- evaluation : soundness + 4 metrik (PM4Py) di proses anak, batas waktu per fungsi, bisa dihentikan
- petri_render : visualizer Petri net PM4Py -> DOT -> SVG/PNG lewat Graphviz `dot`
- model_export : ekspor model (SVG, PNG 150 dpi, PNML, ringkasan run JSON)
- formatting : format angka/waktu gaya Indonesia untuk UI
"""

__version__ = "2.0.0.dev0"

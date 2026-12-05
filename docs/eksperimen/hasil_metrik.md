# Hasil Metrik — Exercise 11.10 (Sepsis Cases)

Hasil eksperimen discovery dan evaluasi model dengan ProcessMiningAnalyzer 2.0.0. Penjelasan arti setiap
angka ada di [`../interpretasi.md`](../interpretasi.md).

## 1. Sumber angka

| Run | Sumber | File |
|---|---|---|
| Sepsis penuh, Alpha Miner | **JSON ringkasan run dari GUI** (run final pemilik repo, 5 Des 2026) | [`sepsis_alpha.json`](sepsis_alpha.json), [`sepsis_alpha.svg`](sepsis_alpha.svg) |
| Sepsis penuh, Inductive Miner | **JSON ringkasan run dari GUI** (run final pemilik repo, 5 Des 2026) | [`sepsis_inductive.json`](sepsis_inductive.json), [`sepsis_inductive.svg`](sepsis_inductive.svg) |
| Sepsis subset 500 case, Alpha & IM | **`scripts/inspect_log.py`** (bukan JSON GUI), 5 Des 2026 | tidak ada file; perintah di bagian 4 |
| Log sintetis, Inductive Miner | **`scripts/inspect_log.py`** (bukan JSON GUI), 5 Des 2026 | tidak ada file; perintah di bagian 5 |

Run final GUI hanya mengekspor dua run Sepsis penuh (keputusan pemilik repo). Angka subset dan sintetis diambil
dari `inspect_log.py`, yang memanggil modul `analyzer/` yang sama dengan GUI (discovery, `pm4py_input`, evaluasi di
proses anak). Kelima nilai metrik Sepsis penuh dari GUI identik dengan hasil `inspect_log.py` pada log yang sama,
jadi kedua jalur memberi angka yang sama. Waktu hitung berbeda antar-run (lihat bagian 6).

Kedua JSON sudah divalidasi: `app.version = "2.0.0"`, PM4Py 2.7.23.15, `evaluation.complete = true`,
`stopped_by_user = false`, dan tidak memuat path lokal. Isinya tidak diubah (hanya nama file).

## 2. Konfigurasi bersama

| Item | Nilai |
|---|---|
| Aplikasi | ProcessMiningAnalyzer 2.0.0 (commit `4814250`) |
| Lingkungan | Python 3.12.0, PM4Py 2.7.23.15, Graphviz 16.1.2, PySide6 6.12.0, pandas 3.1.1 |
| Mesin | Laptop Windows 11 Home, Intel Core i5-1235U (10 core / 12 thread), RAM 16 GB (15,7 GB terbaca). Kondisi daya (charger/baterai) tidak dicatat |
| Log | `sepsis_cases.xes.gz` (4TU), 1.050 case, 15.214 event, 16 aktivitas, 846 varian |
| Mapping | `case:concept:name`, `concept:name`, `time:timestamp`; resource tidak dipetakan |
| Preprocessing | Stable sort per timestamp (event dengan timestamp sama mengikuti urutan file); PM4Py menerima proyeksi 3 kolom (case, activity, timestamp) dari log aktif. Identik untuk kedua algoritma |
| Alpha Miner | `pm4py.discover_petri_net_alpha`, parameter default |
| Inductive Miner | `pm4py.discover_petri_net_inductive`, `noise_threshold = 0.0` |
| Evaluasi | `check_soundness`, `fitness_token_based_replay`, `precision_token_based_replay`, `generalization_tbr`, `simplicity_petri_net`; semua parameter default |
| Batas waktu | 120 detik per fungsi (proses anak terpisah) |
| Urutan eksekusi | simplicity → fitness → generalization → precision → soundness |

## 3. Sepsis penuh (tanpa filter) — sumber JSON GUI

| | Alpha Miner | Inductive Miner |
|---|---|---|
| Log aktif | 1.050 case, 15.214 event, filter stack kosong | sama |
| Waktu discovery | 0,024 detik | 0,313 detik |
| Place / transition (berlabel + silent) / arc | 6 / 16 (16 + 0) / 34 | 39 / 50 (16 + 34) / 116 |
| Transition tanpa arc masuk / keluar | 6 / 2 | 0 / 0 |
| Marking awal → akhir | `start: 1` → `end: 1` | `source: 1` → `sink: 1` |
| **Soundness** | **Not Sound** (0,0013 detik) | **N/A**: melebihi batas waktu 120 detik |
| **Fitness** (`log_fitness`) | **0,2659** (0,79 detik) | **1,0000** (1,07 detik) |
| – rata-rata fitness per trace | 0,2940 | 1,0000 |
| – trace fit sempurna | 0% | 100% |
| **Precision** | **0,4426** (2,15 detik) | **0,2576** (21,30 detik) |
| **Generalization** | **0,9132** (0,87 detik) | **0,9025** (0,95 detik) |
| **Simplicity** | **0,4783** (< 0,001 detik) | **0,6224** (< 0,001 detik) |
| Waktu dinding evaluasi | 7,0 detik | 146,4 detik |

Diagnostik soundness Alpha (PM4Py, berurutan): `Input is ok.` → `Petri Net is a not a worflow net.`
PM4Py juga memberi `DeprecatedWarning` "check_soundness is deprecated as of 2.3.0 …" (dicatat di JSON, bukan
error). Soundness IM tidak punya diagnostik karena fungsinya dihentikan saat batas waktu.

Tanda tangan struktur (hash WL): Alpha `7d15aa9bec82a29d540cc2233fa133ec`, IM `842a32ecc7713c08a428b2fdedbcbbae`.

## 4. Sepsis subset 500 case — sumber `inspect_log.py`

Filter stack: **Case subset**, 500 case pertama menurut waktu mulai (tie-break case ID) → 500 dari 1.050 case
(47,62%), 7.090 event. Perintah (file filter sementara berisi stack itu, di luar repo):

```bat
python scripts\inspect_log.py data\sepsis_cases.xes.gz --filters subset500.json --discover alpha --evaluate --timeout 120
python scripts\inspect_log.py data\sepsis_cases.xes.gz --filters subset500.json --discover inductive --evaluate --timeout 120
```

| | Alpha Miner | Inductive Miner |
|---|---|---|
| Waktu discovery | 0,024 detik | 0,229 detik |
| Place / transition (berlabel + silent) / arc | 7 / 16 (16 + 0) / 34 | 41 / 51 (16 + 35) / 120 |
| Transition tanpa arc masuk / keluar | 7 / 2 | 0 / 0 |
| Marking awal → akhir | `start: 1` → `end: 1` | `source: 1` → `sink: 1` |
| **Soundness** | **Not Sound** | **N/A**: melebihi batas waktu 120 detik |
| **Fitness** | **0,2113** (0,36 detik) | **1,0000** (0,48 detik) |
| **Precision** | **0,3543** (0,99 detik) | **0,2819** (14,52 detik) |
| **Generalization** | **0,8706** (0,40 detik) | **0,8851** (0,46 detik) |
| **Simplicity** | **0,5111** | **0,6216** |

`inspect_log.py` tidak mencetak detail fitness dan diagnostik. Dari skrip verifikasi sekali pakai dengan modul
yang sama: rata-rata fitness per trace Alpha 0,2340 (0% trace fit), IM 1,0000 (100%); diagnostik soundness
Alpha sama dengan log penuh (`Input is ok.` → `Petri Net is a not a worflow net.`).

## 5. Log sintetis, Inductive Miner — sumber `inspect_log.py`

`python scripts\inspect_log.py data\synthetic_edge_cases.xes --discover inductive --evaluate --timeout 120`

11 case, 44 event, tanpa filter. Net: 14 place, 20 transition (7 berlabel + 13 silent), 42 arc,
`source: 1` → `sink: 1`. **Soundness: Sound** (0,08 detik) · Fitness **1,0000** · Precision **0,7925** ·
Generalization **0,4823** · Simplicity **0,6800**. Angka yang sama juga diperoleh di uji instalasi bersih
(lihat `docs/progress.md`, Sesi E-1). Run ini menunjukkan bahwa pemeriksaan soundness PM4Py selesai untuk net IM
yang kecil.

## 6. Catatan waktu

- Nilai metrik deterministik; waktu hitung tidak. Precision IM Sepsis penuh: 21,30 detik di run GUI,
  17,29 detik di `inspect_log.py` pada mesin yang sama hari yang sama.
- Run final tidak memakai stopwatch, jadi waktu "nilai ke-4 tampil" tidak diukur manual. Dari JSON: keempat metrik
  IM selesai dalam ±23,3 detik waktu hitung PM4Py (jumlah `seconds` keempat metrik). Total dinding 146,4 detik =
  metrik + ±120 detik soundness sampai batas waktu + start proses.

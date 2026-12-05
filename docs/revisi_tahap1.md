# Catatan Revisi Tahap 1

> Revisi aplikasi Tahap 1 berdasarkan masukan diskusi kelas. Fakta perubahan diambil dari repo (riwayat git, tag `tahap1-final`, test, `docs/progress.md`).

## 1. Masukan diskusi kelas

Masukan dosen untuk aplikasi Tahap 1:
1. **Jangan membuat menu atau fitur per soal / per jawaban pertanyaan.** Aplikasi Tahap 1 punya menu tersendiri untuk soal 11.7, 11.15, 11.18, dan 11.22.
2. **Tiru atau mengacu ke Fluxicon Disco.** Aplikasi process mining sebaiknya bekerja secara umum: impor log apa pun, saring dengan filter, lalu analisis.

Ditambah prasyarat Tahap 2: aplikasi harus **general-purpose** (tidak ada nilai hasil, nama file, atau nama aktivitas yang ditanam di kode) dan semua fitur harus berjalan dari satu GUI.

## 2. Perubahan yang dilakukan

### 2.1 Menu per soal diganti filter generik ala Disco
Menu soal dihapus. Pertanyaan Tahap 1 sekarang dijawab dengan **merakit filter** di dialog **Filter…**, seperti di Disco. Ada 7 tipe filter (Attribute, Follower, Endpoints, Timeframe, Variation, Performance, Case subset) yang disusun sebagai **filter stack** berurutan, terlihat di bar filter, dan bisa disimpan/dimuat sebagai file JSON (seperti *Recipes* di Disco).

### 2.2 Struktur aplikasi mengikuti Disco
Navigasi utama **Import → Map · Statistics · Cases**, ditambah **Discovery** dan **Evaluation** untuk Tahap 2.

Tabel "sebelum (`tahap1-final`, `86dbe9c`) → sesudah (2.0.0)":

| Sebelum (`tahap1-final`) | Sesudah (2.0.0) |
|---|---|
| Halaman **1. Dataset & Status** (path dataset tetap) | Tab **Import**: pemilih berkas `.xes`/`.xes.gz` + **panel mapping kolom** (`gui/import_view.py`, `analyzer/mapping.py`) |
| Halaman **2. Overview** (`analyzer/overview.py`) | **Statistics › Global** (+ Activity, Resource, Attribute) (`analyzer/stats.py`, `gui/stats_view.py`) |
| Halaman **3. Exercise 11.7**, **4. Exercise 11.15 & 11.18**, **5. Exercise 11.22** (`analyzer/exercises.py`, `analyzer/result.py`, `gui/result_view.py`) | Dihapus. Dijawab lewat **filter stack** di dialog **Filter…** (`analyzer/filters.py`, `gui/filter_dialog.py`, `gui/filter_bar.py`); resep contoh di `docs/resep/` |
| Halaman **6. Case Explorer** | Tab **Cases**: varian → daftar case → trace (`gui/cases_view.py`) |
| Halaman **7. Export** (CSV hasil per soal) | **File → Ekspor**: CSV daftar case / varian / log aktif, XES log aktif, model, Process Map |
| Loader lama `load_xes` / `prepare_dataframe` | `analyzer/loader.py` (parse, `RawLog`) + `analyzer/mapping.py` (normalisasi) + `analyzer/session.py` (state pusat, log aktif, revision) |
| Mode `python main.py --cli` (`analyzer/cli.py`) | Dihapus. Skrip pengembang `scripts/inspect_log.py` (memanggil modul `analyzer/` yang sama dengan GUI) |
| `tests/test_exercises.py` | `tests/test_recipes.py` + 30 file test lain (31 file `test_*.py`) |
| Nama app "BPIC17 Event Log Analyzer" | `ProcessMiningAnalyzer` |

Fitur baru: panel mapping kolom (resource opsional), 7 tipe filter + **Simpan/Muat** filter stack (JSON), bar filter, ekspor CSV & XES, **Map** (process map ala Disco), **Discovery** (Alpha & Inductive Miner, viewer Petri net, ekspor PNG/SVG/PNML/JSON), **Evaluation** (soundness + 4 metrik di proses terpisah dengan batas waktu). Ringkasan perubahan kode `tahap1-final..HEAD` (folder `analyzer/`, `gui/`, `scripts/`, `main.py`): 42 file, +10.137 / −1.387 baris.

### 2.3 General-purpose
- Impor XES apa pun lewat pemilih berkas, dengan **panel mapping kolom** (case ID, activity, timestamp wajib; resource opsional) yang terisi otomatis dari atribut standar XES.
- Tidak ada nama file, nama aktivitas, atau nilai hasil yang ditanam di kode. Resep soal Tahap 1 disimpan sebagai file JSON di `docs/resep/` hanya untuk dokumentasi dan skrip verifikasi, dan **tidak dimuat otomatis** oleh aplikasi.
- Log yang sama-sama dibuka lewat Import biasa: BPIC17, Sepsis, dan log sintetis untuk pengujian.

## 3. Bukti uji ulang

### 3.1 Angka Tahap 1 dengan filter generik (BPIC17)

| Soal | Resep filter | File | Target Tahap 1 | Filter generik | Case ID identik dengan `tahap1-final` |
|---|---|---|---|---|---|
| 11.7 A/B | tanpa filter | `11_7_AB.json` | 31.509 case; 21,90 hari | 31.509; 21,90 | ya |
| 11.7 C | Attribute *mandatory* `concept:name` = `O_Accepted` | `11_7_C.json` | 17.228; 18,13 hari | 17.228; 18,13 | ya |
| 11.7 D | Attribute *mandatory* `concept:name` = `O_Refused` | `11_7_D.json` | 3.720; 16,88 hari | 3.720; 16,88 | ya |
| 11.7 E | Endpoints: end = `O_Cancelled` (start semua nilai) | `11_7_E.json` | 4.436; 23,51 hari | 4.436; 23,51 | ya |
| 11.15 | *Keep selected* `lifecycle:transition` = `complete` → Follower *eventually* `W_Assess potential fraud` → `W_Assess potential fraud` | `11_15.json` | 13 case | 13 | ya |
| 11.18 | Resep 11.15 + syarat `org:resource` **sama** | `11_18.json` | 3 case | 3 | ya |
| 11.22 | Follower *eventually* `O_Cancelled` → `O_Accepted` | `11_22.json` | 902 case (2,86%) | 902 (2,86%) | ya |

Sumber: `docs/progress.md` Sesi A2a-1 (angka lewat `inspect_log.py --filters`) dan A2a-2 (CLI `tahap1-final` dijalankan ulang 2 Des 2026 di worktree sementara; ketujuh resep menghasilkan himpunan case ID identik dengan `exercise_*_daftar_case.csv` lama). Uji akhir 5 Des 2026 mengulang 11.7 C dan 11.18 di GUI.

Catatan perbedaan: nilai dicocokkan persis (case-sensitive), dan soal 11.15/11.18 memakai *keep selected* `lifecycle:transition = complete` lebih dulu. Hasilnya sama dengan Tahap 1 (13 dan 3 case).

### 3.2 Pengujian otomatis
- `tests/test_recipes.py` memuat ketujuh file `docs/resep/*.json` dan menerapkannya ke log sintetis `data/synthetic_edge_cases.xes` lewat kode filter yang sama dengan GUI. Himpunan case ID dan durasi tiap resep dikunci, dicocokkan dengan kunci jawaban log sintetis, dan durasi 11.7 diuji memakai trace utuh (filter level case).
- Sebelum `exercises.py` dihapus (Sesi A2a-1), resep diuji silang terhadap `exercises.py` lama (case ID, mean durasi, % 11.22) di log sintetis dan 12 log acak bernama aktivitas BPIC17: semua sama.
- Versi 2.0.0: **764 test** lulus (`python -m pytest`), termasuk test filter, statistik, discovery, evaluasi, Process Map, dan GUI offscreen.

### 3.3 Uji manual
Uji akhir aplikasi dilakukan 5 Des 2026 di laptop pengembang (Windows): log sintetis, Sepsis (Map, discovery, evaluasi, subset 500 case), dan BPIC17 (impor, Map, soal 11.7 C → 17.228 case / 18,13 hari, soal 11.18 lewat Muat resep → 3 case). Semua sesuai target. Rincian uji per sesi ada di `docs/progress.md`.
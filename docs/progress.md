# Progress ProcessMiningAnalyzer

## Sesi A1a — 2026-12-01
**Scope:** housekeeping (rename, `.gitattributes`, hapus menu per soal/`--cli`/aksi log sintetis), objek state pusat `LogSession`, kerangka GUI ala Disco, Import & mapping (F08), skrip dev `scripts/inspect_log.py`.

**Perubahan:**
- Rename ke ProcessMiningAnalyzer; `.gitattributes` (`*.xes text eol=lf`). Renormalisasi tidak mengubah file apa pun di index.
- Dihapus: halaman 11.7/11.15&11.18/11.22/Export, `analyzer/cli.py`, `gui/result_view.py`, `open_synthetic()`. `exercises.py` + test-nya tetap ada (referensi regression).
- `tests/synthetic_log.py`: tanpa argumen → pesan pemakaian, exit 2, tidak menulis file.
- `analyzer/loader.py`: `RawLog` + `read_xes_raw()` (parse tanpa validasi atribut).
- `analyzer/mapping.py`: `ColumnMapping`, `auto_mapping` (hanya nama standar XES), `normalize()`. Kolom dipakai ganda (termasuk Resource) → ditolak. Nilai wajib kosong dibuang sebelum cast ke str, lalu dilaporkan. Timestamp tak kosong yang gagal di-parse → ditolak (kolom numerik/boolean juga). Nama standar yang terpakai kolom lain → kolom asli di-rename jadi `"<nama> (asli)"`. Timestamp dikonversi ke UTC, lalu stable sort.
- `analyzer/session.py`: `LogSession` (raw, mapping, normalized, filters, active, revision); load gagal tidak menyentuh state. Ada `LogFilter` protocol, `FilterStatus`, `LogSummary`.
- `gui/session.py` (`SessionController` + sinyal), `gui/main_window.py` (tab bar + bar filter + status bar sibuk/waktu berjalan), `gui/filter_bar.py`, `gui/placeholder.py`, `gui/import_view.py`.
- `scripts/inspect_log.py`, README diperbarui minimal.

**Hasil test:** `python -m pytest -v` → 54 passed, 0 failed (19 lama + 25 `test_mapping_session.py` + 10 `test_import.py`).

**Hasil di data asli (`scripts/inspect_log.py`):**
- Sepsis (`sepsis_cases.xes.gz`): 1.050 case, 15.214 event, 16 aktivitas, 32 atribut, resource tidak dipetakan. Rentang 2013-11-07 07:18:29 – 2015-06-05 10:25:11 (UTC). Mean 28,47 hari, median 5,34 hari. Parse 0,9 s. Peringatan: **1.006 case punya event dengan timestamp sama** (urutan mengikuti file).
- Sepsis `--resource org:group`: resource dipetakan dari `org:group`, case/event tetap 1.050/15.214, atribut 33 (`org:resource` baru, `org:group` tetap ada).
- BPIC17: 31.509 case, 1.202.267 event, 26 aktivitas, 19 atribut, **mean 21,90 hari** (median 19,09). Parse 68,0 s + normalisasi 5,2 s. Tidak ada peringatan.
- Log sintetis: 11 case, 44 event, 7 aktivitas. Peringatan: 2 event tanpa resource (S09), 1 case dengan timestamp sama (S11).

**Checklist uji manual GUI** (`python main.py`):
1. Sebelum impor: semua tab analisis "Belum ada log…"; bar filter "Belum ada log"; tombol Filter disabled + tooltip.
2. Import → buka `data/sepsis_cases.xes.gz` → mapping otomatis, Resource = "(tidak ada)", preview 20 baris tanpa `_orig_pos`/`_event_idx` → "Gunakan mapping" → ringkasan 1.050 case / 15.214 event / 16 aktivitas, rentang waktu berlabel (UTC); bar filter "1,050 dari 1,050 case (100.0%) · 15,214 event".
3. Ubah Resource ke `org:group` → Gunakan mapping (tanpa parse ulang) → status resource "dipetakan dari 'org:group'".
4. Pilih kolom yang sama untuk Activity dan Resource → tombol nonaktif + keterangan merah. Kosongkan Case ID → keterangan "Kolom wajib belum dipilih".
5. Pilih `Age` sebagai Timestamp → Gunakan mapping → pesan ditolak; log aktif tetap Sepsis.
6. Buka BPIC17: GUI tetap responsif (pindah tab, geser jendela), progress bar + "Berjalan mm:ss" jalan ±70 detik; setelah mapping: 31.509 case.
7. Buka file rusak (mis. file teks diganti ekstensi `.xes`) → pesan "Impor gagal"; ringkasan, bar filter, dan panel mapping tetap log sebelumnya.
8. Buka `data/synthetic_edge_cases.xes` lewat Import → 11 case, 2 peringatan (resource kosong, timestamp sama).

**Kendala / keputusan yang perlu didiskusikan:**
- **Utang teknis:** loader lama (`load_xes`/`prepare_dataframe`) masih berdampingan dengan `read_xes_raw` + `normalize`. Di A2, regression resep harus lewat jalur baru, lalu loader lama dihapus.
- Kolom bantu `_orig_pos`/`_event_idx` disembunyikan dari dropdown dan daftar atribut. Ekspor (A1b) wajib memakai `mapping.user_columns()`.
- Mapping baru/ulang selalu me-reset filter stack (filter bisa merujuk kolom yang berubah).
- Kalau file baru gagal di-mapping, panel tetap menampilkan file baru itu. Untuk memetakan ulang log aktif, file aktif harus dibuka lagi.
- Sepsis punya timestamp kembar di 96% case, jadi urutan trace bergantung urutan file. Ini perlu dicatat saat discovery (B).
- Memori puncak BPIC17 belum terukur (`psutil` tidak terpasang); perlu dicek manual di Task Manager.
- Format angka masih memakai pemisah ribuan koma (gaya Tahap 1).

**Langkah berikutnya:** A1b (Statistics, Cases, ekspor CSV), lalu A2 (filter stack + Apply, regression lewat filter, hapus loader lama).

## Sesi A1b — 2026-12-01
**Scope:** fix panel peringatan Import, helper format angka Indonesia, statistik log aktif (Global · Activity · Resource · Attribute), Cases (varian → case → trace), ekspor CSV, `inspect_log.py --stats/--export`.

**Perubahan:**
- `CLAUDE.md` di-commit terpisah. `gui/import_view.py`: ringkasan dibungkus `QScrollArea`, splitter tidak bisa di-collapse.
- `analyzer/formatting.py` (baru): `fmt_int/dec/pct/days/seconds/ts/ts_utc/value`. Diterapkan di bar filter, ringkasan Import, label file mapping, status bar, peringatan normalisasi, dan preview.
- `analyzer/stats.py` (baru): `compute_log_stats` (Global, Activity, Resource, varian, daftar case + offset baris per case), `attribute_stats` (lazy, maks 10.000 nilai, baris "(kosong)" selalu ada), `RevisionCache` (hasil dengan revision lama ditolak), helper detail case. Memakai ulang `core.case_durations`. `overview.py` tidak disentuh.
- Varian: jumlah case menurun, lalu urutan aktivitas leksikografis per elemen. Frekuensi nilai: event menurun, lalu nilai naik (urutan alami: angka numerik).
- `gui/stats_controller.py` (baru): satu hitungan background per revision, dibagi Statistics & Cases. Sinyal `pending` dipancarkan langsung, sehingga view menampilkan "Menghitung…" sebelum angka lama sempat tampil.
- `gui/stats_view.py`, `gui/cases_view.py` (baru); `gui/table_model.py`: `FrameTableModel` (format lazy, sort numerik via pandas, tanpa proxy).
- `analyzer/export.py` **ditulis ulang** (fungsi lama untuk `AnalysisResult` sudah tidak dipanggil). Tidak ada test lama yang memakai `export.py`, jadi **tidak ada test yang dihapus**; `test_exercises.py` (19 test) tetap ada dan pass.
- `gui/main_window.py`: menu File → Ekspor; `gui/session.py`: `run_job()` (status sibuk, Import nonaktif selama ekspor). README: bagian Statistics/Cases/ekspor + cara buka CSV di Excel.
- `scripts/inspect_log.py`: `--stats`, `--export DIR`; stdout tidak crash pada karakter `→` di Command Prompt.

**Hasil test:** `python -m pytest -v` → **110 passed**, 0 failed (54 lama + 27 `test_formatting` + 22 `test_stats` + 7 `test_export`).

**Hasil di data asli (`inspect_log.py --stats --export <folder temp di luar repo>`):**
- **BPIC17**: 31.509 case, 1.202.267 event, 26 aktivitas, 19 atribut, **15.930 varian**, **mean 21,90 hari** (median 19,09; min 0,00; maks 286,07), event/case 38,16 (10–180). Statistik inti **1,7 detik** (CLI; di GUI ±3–6 detik di background). Attribute terberat (`EventID`, 1.202.267 nilai unik → 10.000 ditampilkan) ±2,7 detik. Ekspor: case 0,2 s, varian 0,4 s, log aktif 7,1 s (1.202.267 baris, 209 MB). CSV dibaca ulang pandas: 1.202.267 × 19 kolom, tanpa kolom bantu. Cases (GUI offscreen): klik varian ±10 ms, cari case ±20 ms, klik case ±0,12 s, tidak ada jeda event loop >0,2 detik.
- **Sepsis**: 1.050 case, 15.214 event, 16 aktivitas, **846 varian**, sama dengan literatur meskipun 1.006 case punya timestamp kembar (urutan mengikuti file). Resource "tidak tersedia". Dengan `--resource org:group`: 26 resource, teratas B 8.111 event (53,31%), 1.013 case. Catatan: `?` adalah nilai `org:group` asli di data (294 event).
- **Log sintetis**: 11 case, 44 event, 7 aktivitas, 9 varian (S05=S06, S08=S11), mean 5,64 hari; User_1 19 event/11 case; resource kosong 2 event/1 case. Semuanya cocok dengan `test_stats.py`.

**Checklist uji manual GUI** (`python main.py`):
1. Lakukan: Import → **Buka file XES...** → `sepsis_cases.xes.gz` → **Gunakan mapping**, dengan window ukuran default lalu dimaksimalkan. Cek: "Ringkasan log aktif" punya scrollbar bila perlu; judul **Peringatan:** dan butir "1.006 case punya beberapa event dengan timestamp sama…" terbaca utuh.
2. Cek: bar filter "sepsis_cases.xes.gz · 1.050 dari 1.050 case (100,00%) · 15.214 event"; ringkasan Case 1.050, Event 15.214; label file "15.214 baris, 32 kolom, parse x,x detik" (koma desimal).
3. Lakukan: tab **Statistics** → **Global**. Cek: Case 1.050, Event 15.214, Aktivitas 16, Atribut 32, Varian 846, Mulai 2013-11-07 07:18:29 UTC, Durasi case: rata-rata 28,47 hari, median 5,34 hari, Event per case: rata-rata 14,49, minimum 3, maksimum 185.
4. Lakukan: **Activity**. Cek: baris teratas Leucocytes · 3.383 · 22,24% · 1.012 · 96,38%; catatan "total % case bisa lebih dari 100%" tampil di bawah tabel. Klik header "Frekuensi event" dua kali → urutan numerik naik/turun (bukan urutan teks).
5. Lakukan: **Resource**. Cek: pesan "Statistik resource tidak tersedia… Resource tidak dipetakan…".
6. Lakukan: Import → Resource (opsional) = `org:group` → **Gunakan mapping** → Statistics → **Resource**. Cek: "26 resource."; teratas B · 8.111 · 53,31% · 1.013 · 96,48%. Global: Atribut 33.
7. Lakukan: **Attribute** → Atribut: `Diagnose`. Cek: "146 nilai unik. 14.417 event tanpa nilai ditampilkan sebagai baris (kosong)."; baris pertama (kosong) · 14.417 · 94,76% · 1.050 · 100,00%. Pilih `Age`, klik header "Nilai" → urutan 20, 25, 30, … (numerik).
8. Lakukan: tab **Cases** (Sepsis) → klik case `A`. Cek: "Case A · varian 792 · 22 event · durasi 11,21 hari"; panel Atribut case berisi "Log ini tidak punya atribut level case (case:*) selain case ID."; tabel event diawali ER Registration.
9. Lakukan: buka BPIC17 → **Gunakan mapping** → tab **Cases** (selama hitung tampil "Menghitung…"). Cek: "Complete log · 31.509 case, 1.202.267 event", "Varian (15.930)"; varian 1 = 1.056 case, 3,35%, Event/case 21. Klik varian 3 → "Case: Varian 3 · 734 case". Klik **Complete log** → 31.509 case. Window tetap bisa digeser dan berpindah tab.
10. Lakukan: ketik `Application_1000086665` di "Cari case ID..." → klik barisnya. Cek: "1 dari 31.509 case cocok…"; detail "varian 3 · 22 event · durasi 32,59 hari"; Atribut case: case:LoanGoal "Other, see explanation", case:ApplicationType "New credit", case:RequestedAmount 5.000.
11. Lakukan: Statistics → Attribute → `EventID`. Cek: "Menghitung…" lalu "1.202.267 nilai unik. Menampilkan 10.000 nilai teratas dari 1.202.267 nilai unik (urut frekuensi event)."
12. Lakukan: **Ekspor CSV ▾** → Daftar case…, Daftar varian…, Log aktif… (nama default "BPI Challenge 2017_daftar_case.csv" dst.). Cek: selama ekspor log aktif, status bar menampilkan "Ekspor log aktif: 300.000 / 1.202.267 baris" dan **Buka file XES...** nonaktif; selesai ±7 detik dengan dialog jumlah baris. Ulangi lewat menu **File → Ekspor**.
13. Lakukan: buka ketiga CSV di Excel lewat Data → From Text/CSV (UTF-8, Comma). Cek: kolom terpisah, `→` di kolom activities terbaca, timestamp berbentuk `2016-…T…+00:00`, tidak ada kolom `_orig_pos`/`_event_idx`.
14. Lakukan: dengan BPIC17 aktif, Import → Resource = `(tidak ada)` → **Gunakan mapping**, lalu langsung buka Statistics. Cek: segera setelah mapping baru terpasang, Statistics & Cases menampilkan "Menghitung…" (tabel resource User_1 tidak tersisa); setelah selesai, Resource menampilkan "tidak tersedia".

**Kendala / keputusan yang perlu didiskusikan:**
- **Utang teknis A2:** `overview.py` dan `result.py` dihapus bersama loader lama (`load_xes`/`prepare_dataframe`).
- Perbaikan performa `fit_columns` (sampel 100 baris; `resizeColumnsToContents` penuh menahan main thread ±2,6 detik) ikut masuk commit langkah 6.
- Pemisah ` → ` di CSV varian: ekspor memberi peringatan bila ada nama aktivitas yang memuat `→` (BPIC17/Sepsis tidak ada).
- Statistik di GUI berjalan di background, tetapi GIL membuat hitungan BPIC17 di GUI ±2× lebih lama daripada di CLI. GUI tetap responsif.
- README bagian Tahap 1 (alur demo, struktur folder) masih usang; perlu dirapikan di sesi dokumentasi.

**Langkah berikutnya:** A2 (filter stack + Apply, regression §8 lewat filter, hapus loader lama, `overview.py`, `result.py`).

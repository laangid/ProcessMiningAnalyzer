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

## Sesi A2a-1 — 2026-12-02
**Scope:** langkah 1–6 brief A2a (dipotong di langkah 6; GUI filter/dialog/README resep → A2a-2): model filter + stack + JSON, filter Attribute/Endpoints/Follower, resep + `inspect_log.py --filters`, test silang, verifikasi BPIC17, hapus kode per soal.

**Perubahan:**
- `CLAUDE.md` versi pemilik repo di-commit (langkah 1).
- `analyzer/filters.py` (baru): kelas dasar `LogFilter` (level dari mode, `describe/label`, `problems` = pemblokir, `notes` = info, `apply`), `apply_stack` (rincian per langkah: case/event/waktu/catatan), JSON skema `ProcessMiningAnalyzer.filter_stack` v1 (nilai skalar JSON apa adanya, `null` = "(kosong)", `{"$datetime": ISO}`; round-trip lossless). `AttributeFilter`, `EndpointsFilter` (kolom apa pun kecuali timestamp), `FollowerFilter` (4 mode, syarat sama/beda; "beda" dengan trik p1/p2).
- **Nilai dicocokkan persis (case-sensitive, tipe ikut menentukan: "20" ≠ 20)**, berbeda dengan `resolve_activity` Tahap 1 yang mengabaikan huruf besar/kecil. Resep memakai ejaan log (`W_Assess potential fraud`).
- `analyzer/session.py`: `set_filters` (FilterError → log aktif tidak berubah), `commit_filters(..., base_revision)` menolak hasil revision lama, `last_apply`, `filter_description()` + label level. `mapping._empty_mask` → `empty_mask` (publik).
- Jalur PM4Py vs pandas (benchmark BPIC17, terbaik dari 3; semua **identik**): Attribute mandatory/forbidden PM4Py 0,08–0,17 s vs pandas 0,14–0,24 s → **PM4Py** (kecuali "(kosong)" dipilih → pandas). Keep selected PM4Py 0,13 vs pandas 0,11; Endpoints PM4Py 0,18–0,23 vs pandas 0,14–0,19 → **pandas**. Follower tanpa syarat PM4Py 0,18–0,93 vs pandas 0,06–0,28 → **pandas**; dengan syarat 0,19–0,56 s. PM4Py jadi pembanding di test.
- `docs/resep/*.json` (7 resep), `scripts/inspect_log.py --filters FILE` (bisa digabung `--stats`/`--export`).
- Dihapus: `exercises.py`, `overview.py`, `result.py`, `load_xes`/`prepare_dataframe`/`EventLogData`, primitif `core.py` khusus soal (tersisa `case_durations`), `test_exercises.py`, test silang sementara.
- Test baru: `tests/filter_fixtures.py` (fixture in-memory + log acak + oracle brute-force), `test_filter_stack.py`, `test_filter_attribute_endpoints.py`, `test_filter_follower.py`, `test_recipes.py` (angka terkunci), `test_gui_smoke.py` (offscreen).

**Hasil test:** sebelum hapus (langkah 5): 281 passed, termasuk test silang resep vs `exercises.py` (case ID + mean durasi + % 11.22) di log sintetis dan 12 log acak bernama aktivitas BPIC17. Akhir sesi: `python -m pytest -v` → **249 passed**, 0 failed. `data/synthetic_edge_cases.xes` tidak berubah.

**Hasil di data asli (BPIC17, `inspect_log.py --filters docs/resep/<x>.json`, parse ±45 s):**
| Resep | Hasil | Target §8 | Waktu terapkan |
|---|---|---|---|
| 11_7_AB | 31.509 case, mean 21,90 hari | 31.509; 21,90 | 0,00 s |
| 11_7_C | 17.228 case, 18,13 hari | 17.228; 18,13 | 0,47 s |
| 11_7_D | 3.720 case, 16,88 hari | 3.720; 16,88 | 0,26 s |
| 11_7_E | 4.436 case, 23,51 hari | 4.436; 23,51 | 0,36 s |
| 11_15 | 13 case (keep selected 0,31 s + follower 0,19 s) | 13 | 0,60 s |
| 11_18 | 3 case (follower + resource sama 0,52 s) | 3 | 0,94 s |
| 11_22 | 902 case (2,86%) | 902; 2,86% | 0,43 s |
Semua cocok; filter terlama 0,52 s (jauh di bawah batas 10 s).

**Checklist uji manual GUI** (`python main.py`; memastikan penghapusan kode tidak merusak app):
1. Lakukan: jalankan `python main.py`. Cek: jendela terbuka tanpa error di terminal; bar filter "Belum ada log", tombol **Filter...** nonaktif.
2. Lakukan: Import → **Buka file XES...** → `data/synthetic_edge_cases.xes` → **Gunakan mapping**. Cek: bar filter "synthetic_edge_cases.xes · 11 dari 11 case (100,00%) · 44 event", "Filter: belum ada".
3. Lakukan: tab **Statistics** → klik **Global**, **Activity**, **Resource**, **Attribute** (pilih `lifecycle:transition`). Cek: Global Case 11, Event 44, Varian 9, rata-rata 5,64 hari; Activity/Resource/Attribute menampilkan tabel tanpa error.
4. Lakukan: tab **Cases** → klik varian 1, lalu satu case. Cek: daftar case dan detail trace tampil.
5. Lakukan: **Ekspor CSV ▾** → **Daftar case...** → simpan. Cek: dialog "Ekspor daftar case selesai: 11 baris".

**Kendala / keputusan yang perlu didiskusikan:**
- `CLAUDE.md` di disk awalnya belum memuat perjelasan §8; sempat saya tulis sendiri, lalu diganti versi pemilik repo setelah tersimpan (commit langkah 1 di-amend, belum pernah di-push).
- Nilai `True` cocok dengan `1` di pandas `isin` (bool vs int); kasus langka, dibiarkan.
- Follower hanya atas aktivitas (seperti Disco); syarat atribut boleh kolom apa pun kecuali case ID & timestamp.
- Endpoints "semua nilai" di kedua sisi valid tetapi diberi catatan (tidak membuang case).
- README: struktur folder & tabel Tahap 1 masih menyebut `exercises.py`/`overview.py`/`result.py` (sudah dihapus) → dirapikan di sesi E; bagian resep di A2a-2.
- Belum ada Apply di background: `commit_filters` sudah siap; perilaku Apply vs Import diputuskan di brief A2a-2.

**Langkah berikutnya:** A2a-2 (bar filter + Apply background + 0 case di view, dialog Filter…, README resep, checklist GUI lengkap).

## Sesi A2a-2 — 2026-12-02
**Scope:** langkah 7–9 brief A2a: Apply filter stack di background + bar filter + 0 case, `ValuePicker`, dialog **Filter…** (Attribute / Endpoints / Follower), README resep + tabel Tahap 1 vs filter generik + struktur folder.

**Perubahan:**
- `9b74410` `CLAUDE.md` versi pemilik repo (memuat §5.6 dan "Selama Apply berjalan").
- `344a002` `gui/session.py`: `apply_filters(stack)` (validasi `stack_problems` → `apply_stack` di worker → `commit_filters(..., base_revision)`; hasil basi dibuang), `busy_kind` (`import`/`mapping`/`export`/`apply`), sinyal `filters_applied` / `filters_failed(stack, pesan)`. Selama sibuk nonaktif: **Buka file XES...** (tombol + menu File), **Gunakan mapping** + dropdown mapping, **File → Ekspor**, **Ekspor CSV ▾**, **Filter…**. Bar filter satu baris (dipotong "…", daftar bernomor lengkap di tooltip, "ⓘ n catatan" dari `StackResult`). 0 case: pesan di Statistics/Cases (+ catatan filter); `export_kind` menolak log 0 case (`EmptyLogError`, tanpa file; `inspect_log.py --export` mencetak pesan).
- `bed9bef` `gui/value_picker.py`: `ValueCatalog` (semua nilai unik log ternormalisasi; cari teks biasa, tidak peka huruf besar/kecil; tampil maks 10.000), `ValueCatalogStore` (background, cache per log ternormalisasi, bukan per revision), `ValuePickerModel` (pilihan = himpunan nilai berkunci (tipe, nilai)), widget **Cari…** / **Pilih semua** / **Kosongkan** / **Balik pilihan**.
- `a01f4e0` `gui/filter_dialog.py`: dialog bekerja di salinan stack; editor membangun objek filter baru di setiap perubahan; validasi hanya `problems()`/`notes()`. Dibuka non-blocking (`open()`). **Apply gagal → dialog dibuka lagi berisi stack yang gagal + pesan merah** (log aktif tetap). Stack tidak berubah → Apply hanya menutup dialog.
- `79c9d84` README bagian 3b (resep per soal + tabel Tahap 1 vs sekarang) + struktur folder.
- `a8467ab` (temuan saat verifikasi BPIC17, di luar rencana): `analyzer/stats._natural_order` mengurutkan teks murni lewat array unicode NumPy (urutan identik, sort tanpa memegang GIL), dan pencarian kolom besar ASCII lewat `np.strings`. Sebelumnya, membuka pemilih `EventID` membuat GUI tersendat **2,5 s** (argsort array object memegang GIL) dan pencarian pertama 1,1 s. Ikut mempercepat Statistics › Attribute. `filters.py` tidak diubah.

**Hasil test:** `python -m pytest -v` → **297 passed**, 0 failed (249 lama + 48 baru: `test_gui_apply.py`, `test_value_picker.py`, `test_filter_dialog.py`, tambahan di `test_stats.py`/`test_gui_smoke.py`). Stack hasil dialog == resep `docs/resep` 11_7_C/11_7_E/11_15/11_18.

**Hasil di data asli:**
- **Tahap 1 vs filter generik (BPIC17):** CLI tag `tahap1-final` (`86dbe9c`) dijalankan 2 Des 2026 dari git worktree sementara di `%TEMP%` (`python main.py --cli "<abs>/BPI Challenge 2017.xes.gz" --out <scratch>`, exit 0, tanpa perubahan di worktree; lalu `git worktree remove` + `prune`, `git worktree list` hanya repo utama). Ketujuh resep menghasilkan **himpunan case ID identik** dengan `exercise_*_daftar_case.csv` lama: 31.509 / 21,90 h; 17.228 / 18,13; 3.720 / 16,88; 4.436 / 23,51; 13 (28,16 h); 3 (36,94 h); 902 (2,86%, 21,40 h).
- **GUI offscreen BPIC17** (MainWindow; jeda event loop maks dalam kurung): parse 89 s (0,94 s, dari PM4Py, sudah ada sejak A1a); pemilih `EventID` pertama **7,3 s** "Memuat nilai…" (0,54 s), kedua **0,14 s** (cache); case ID 0,7 s / 0,13 s; cari di `EventID` 0,07 s. Apply lewat dialog/controller: 11.7 E 1,0 s, 11.15 1,4 s, 11.18 2,0 s, 11.22 1,1 s (≤ 0,46 s); selama Apply keenam widget di atas nonaktif, sesudahnya aktif lagi.
- **Sepsis**: keep selected `Diagnose` = (kosong) → 1.050 case · 14.417 event; `C` saja → 147 case · 147 event; `org:group` punya nilai `?` (294 event). Resource = `org:group`: Follower eventually `ER Registration` → `ER Triage` dengan syarat **beda** → 1.044 case (99,43%); **sama** → 0 case.

**Checklist uji manual GUI** (`python main.py`):
1. Lakukan: Import → **Buka file XES...** → `data/synthetic_edge_cases.xes` → **Gunakan mapping**. Cek: bar "Filter: belum ada" dan "11 dari 11 case (100,00%) · 44 event"; **Filter…** aktif.
2. Lakukan: **Filter…** → **Tambah ▾** → **Attribute**. Cek: item kiri diawali "⚠ 1. Attribute keep selected · concept:name:" dan diakhiri "[level event]"; teks merah "Belum bisa Apply: Filter 1 (Attribute): Belum ada nilai terpilih."; **Apply** nonaktif.
3. Lakukan: **Mode:** *Mandatory [level case]*, centang `O_Accepted` → **Apply**. Cek: status bar "Menerapkan filter (1 filter) ..." lalu "Filter diterapkan: …"; bar "Filter (1): 1) Attribute mandatory · concept:name: O_Accepted [level case]" dan "5 dari 11 case (45,45%) · 17 event"; Statistics › Global **Durasi case: rata-rata 7,60 hari**.
4. Lakukan: **Filter…** → filter 1: hapus centang `O_Accepted`, centang `O_Refused` → **Tambah ▾ → Endpoints** → **End (event terakhir)**: hapus centang **Semua nilai**, centang `O_Cancelled` → **Apply**. Cek: 2 filter, "1 dari 11 case (9,09%) · 3 event". Lalu **Filter…** → pilih Endpoints → **Naik** → **Apply**. Cek: urutan di bar berubah (Endpoints jadi nomor 1), tetap 1 case.
5. Lakukan: **Filter…** → **Tambah ▾ → Attribute** → centang sembarang nilai → **Batal**. Cek: bar dan angka tidak berubah (2 filter, 1 case).
6. Lakukan: **Filter…** → pilih satu filter → **Hapus** → **Apply**; lalu **Filter…** → **Reset semua** → **Apply**. Cek: 1 filter, lalu "Filter: belum ada" dan 11 case.
7. Lakukan: **Tambah ▾ → Attribute**, **Kolom:** `lifecycle:transition`, *Keep selected [level event]*, centang `complete` → **Apply**. Cek: label **[level event]** di daftar dialog dan bar (bandingkan *Mandatory* = **[level case]** di langkah 3); "11 dari 11 case (100,00%) · 35 event".
8. Lakukan (0 case): **Reset semua** → dua Attribute `concept:name` = `O_Accepted`, satu *Mandatory*, satu *Forbidden* → **Apply**. Cek: bar "0 dari 11 case (0,00%) · 0 event" + "ⓘ 1 catatan"; Statistics dan Cases: "Tidak ada case yang lolos filter. Ubah filter lewat tombol Filter…" + "Filter 2: Tidak ada case yang lolos filter ini."; **Ekspor CSV ▾ → Daftar case...** dan **File → Ekspor → Log aktif (CSV)...**: pesan "Log aktif berisi 0 case … File tidak ditulis …" tanpa dialog simpan; tidak crash.
9. Lakukan: **Tambah ▾ → Follower**, isi Referensi (A) saja. Cek: **Apply** nonaktif, "Belum ada aktivitas follower terpilih."
10. Lakukan (Sepsis): buka `data/sepsis_cases.xes.gz` → **Gunakan mapping** → **Filter…** → Attribute, **Kolom:** `Diagnose`, *Keep selected*, centang **(kosong)** → **Apply**. Cek: "1.050 dari 1.050 case (100,00%) · 14.417 event". Ganti ke `C` saja → "147 dari 1.050 case (14,00%) · 147 event".
11. Lakukan: Attribute **Kolom:** `org:group` → ketik `?` di **Cari…**, lalu `(` dan `+`. Cek: tidak ada error; `?` menampilkan baris `?` (294 event).
12. Lakukan: Import → **Resource** = `org:group` → **Gunakan mapping**. Cek: bar kembali "Filter: belum ada" (stack ter-reset). **Filter…** → Follower *eventually follows*, Referensi `ER Registration`, Follower `ER Triage`, centang **Syarat atribut**, **Kolom:** `org:resource`, **Beda** → **Apply**. Cek: "1.044 dari 1.050 case (99,43%)". Ganti ke **Sama** → 0 case + pesan informatif.
13. Lakukan (BPIC17): buka BPIC17 → **Gunakan mapping** → **Filter…** → Endpoints, End `O_Cancelled` (Start **Semua nilai**) → **Apply**. Cek: "4.436 dari 31.509 case (14,08%)"; **Durasi case: rata-rata 23,51 hari**. Selama Apply (±1 s): window bisa digeser; **Buka file XES...**, **Gunakan mapping**, menu ekspor, **Ekspor CSV ▾**, **Filter…** nonaktif, lalu aktif lagi.
14. Lakukan: **Reset semua** → Attribute *Keep selected* `lifecycle:transition` = `complete` → Follower *eventually follows* `W_Assess potential fraud` → `W_Assess potential fraud` → **Apply**. Cek: **13** case. Lalu **Filter…** → pilih Follower → centang **Syarat atribut**, `org:resource`, **Sama** → **Apply**. Cek: **3** case.
15. Lakukan: **Filter…** → Attribute → **Kolom:** `EventID`. Cek: "Memuat nilai…" lalu tabel muncul tanpa freeze (catat waktunya; offscreen ±7 s); label "Menampilkan 10.000 nilai teratas dari 1.202.267 …". Ganti kolom lalu kembali ke `EventID`: tabel langsung muncul (cache). Ketik sebagian sebuah EventID di **Cari…**, centang hasilnya, *Keep selected* → **Apply**. Cek: "1 dari 31.509 case (0,00%) · 1 event". Ulangi singkat dengan **Kolom:** `case:concept:name` (±1 s).
16. Lakukan: buat 5+ filter (mis. lima Attribute *Forbidden* `concept:name` dengan nilai berbeda) → **Apply**. Cek: bar tetap satu baris, dipotong "…"; tooltip berisi daftar bernomor lengkap.

**Kendala / keputusan yang perlu didiskusikan:**
- Perbaikan performa di `analyzer/stats.py` (`a8467ab`) di luar rencana awal; urutan hasil identik (diuji terhadap jalur lama). Commit langkah jadi 7 (6 langkah + 1 perbaikan).
- Potongan nilai di bar memakai `values_text` yang sudah ada: "a, b, c (+3 nilai)" (bukan "… (+n)"), supaya `filters.py` tetap utuh.
- Catatan (`notes`) di dialog dihitung atas log ternormalisasi; catatan per langkah yang akurat muncul setelah Apply (ⓘ di bar).
- Endpoints baru default Start/End = **Semua nilai** (valid, dengan catatan "tidak membuang case").
- Parse BPIC17 tetap membuat event loop tersendat ±1 s sesekali (PM4Py, sudah ada sejak A1a).

**Langkah berikutnya:** A2b (Timeframe, Variation, Performance, Case subset; output XES deterministik; header preview Import).

## Sesi A2b-1 — 2026-12-02
**Scope:** langkah 1–4 brief A2b (dipotong setelah langkah 4, lalu push): `CLAUDE.md`, filter Timeframe / Case subset / Variation / Performance (logika + test, tanpa GUI), ekspor XES deterministik + `inspect_log.py --export-xes`. Langkah 5–8 (editor GUI, Simpan/Muat stack, menu ekspor XES, header preview Import, README) → A2b-2.

**Perubahan:**
- `ff14f80` `CLAUDE.md` versi pemilik repo.
- `9c09680` `analyzer/filters.py`: `TimeframeFilter` (contained / intersecting / started / completed, batas UTC inklusif, batas tanpa zona dianggap UTC) dan `CaseSubsetFilter` (`first_by_start`: urut waktu mulai, tie-break case ID sebagai teks). JSON: `{"start": {"$datetime": …}, "end": …}`, `{"n": 500}`.
- `d8f00f3` `VariationFilter` (`cases_per_variant`, `{"min": 2, "max": null}`) memakai definisi varian yang sama dengan Cases: `stats._segments` → publik `case_segments`, plus `stats.variant_keys` (dipakai `compute_variants` dan filter). `PerformanceFilter` (`duration` dalam detik / `events`, max `null` = tanpa batas).
- `b48d923` `analyzer/xes_export.py` (penulis XES sendiri, streaming per ±100 ribu event di batas case, tulis ke `.tmp` lalu rename; gzip `mtime=0`, tanpa nama file). `analyzer/loader.py`: `RawLog.log_attributes` dibaca lewat iterparse yang berhenti di `<trace>` pertama; gagal → kosong + `log_attr_warning`, impor tetap jalan. `inspect_log.py`: `--export-xes FILE` (bisa digabung `--filters`), mencetak jumlah atribut log + isi atribut `pma:*`.
- Semua filter baru memakai pandas/NumPy; PM4Py jadi pembanding di test (lihat angka di bawah: dengan input yang sama, versi kita lebih cepat).

**Hasil test:** `python -m pytest -v` → **375 passed**, 0 failed (297 lama + 23 Timeframe/Case subset + 33 Variation/Performance + 22 XES).

**Hasil di data asli** (`inspect_log.py --filters`, JSON di luar repo):
- **Sepsis** (1.050 case): Variation min 2 → **266 case, 2.038 event, 62 varian**; Performance durasi > 28 hari (min 2.419.201 s) → **214 case, 4.633 event**; event ≥ 20 → **161 case, 5.002 event**; Timeframe contained 2014 → **848 case, 12.120 event**; Case subset 500 → **500 case, 7.090 event**. Semua ≤ 0,02 s.
- **Varian vs `pm4py.get_variants`:** Sepsis 846 = 846, BPIC17 15.930 = 15.930; Variation min 2 identik dengan `pm4py.filter_variants` (Sepsis 266 case/62 varian, BPIC17 17.602 case/2.023 varian). Tidak ada temuan beda untuk sesi B.
- **BPIC17** (rentang uji 2016-04-09 – 2016-07-18; kita vs PM4Py pada df yang sama, semua **identik**): contained 5.846 case 0,44 s vs 0,66 s; intersecting 9.873 case 0,55 vs 0,93; started 8.316 case 0,52 s; completed 7.401 case 0,52 s; Case subset 500 → 500 case 0,50 s; Variation min 2 → 17.602 case 1,14 s; durasi > 28 hari 11.584 case 0,63 vs 0,86; event ≥ 20 29.840 case 0,88 vs 1,71.
- **Ekspor XES Sepsis** → impor ulang: **1.050 case, 15.214 event, 846 varian**; 32 atribut, nilai dan dtype setiap kolom identik, urutan case/event sama; 176.271 byte (.xes.gz), 0,1 s; ekspor ulang byte-identik.
- **Ekspor XES BPIC17** (.xes.gz): **13,7 s**, **25,8 MiB**, alokasi puncak selama ekspor 125 MiB (working set proses 1,8 GiB sebelum/sesudah; puncak proses 3,0 GiB dari parse). Ekspor ulang byte-identik (SHA-256 sama); impor ulang 31.509 case / 1.202.267 event / 15.930 varian, semua kolom identik. File uji sudah dihapus.
- **Atribut log** BPIC17 .xes.gz: **0,45 s** (pertama 1,07 s). Header BPIC17 memuat ±131 ribu elemen atribut log bersarang (`meta_*`) sebelum `<trace>` pertama, jadi waktu ini bawaan file; Sepsis 0,01 s.

**Checklist uji manual** (Command Prompt, dari folder repo):
- (a) Lakukan: `python main.py` → Import → **Buka file XES...** → `data\synthetic_edge_cases.xes` → **Gunakan mapping** → **Filter…** → **Tambah ▾ → Attribute**, *Mandatory*, centang `O_Accepted` → **Apply**. Cek: aplikasi terbuka tanpa error; bar "5 dari 11 case (45,45%) · 17 event"; Statistics › Global **Durasi case: rata-rata 7,60 hari**.
- (b) Lakukan: simpan teks `{"schema": "ProcessMiningAnalyzer.filter_stack", "version": 1, "filters": [{"type": "variation", "mode": "cases_per_variant", "params": {"min": 2, "max": null}}]}` sebagai `%TEMP%\var_min2.json`, lalu `python scripts\inspect_log.py data\sepsis_cases.xes.gz --filters %TEMP%\var_min2.json --stats`. Cek: "1. Variation · jumlah case per varian 2 – tanpa batas [level case]", "-> 266 case, 2.038 event", "Filter : 266 dari 1.050 case (25,33%)", "Varian: 62".
- (c) Lakukan: `python scripts\inspect_log.py data\sepsis_cases.xes.gz --export-xes %TEMP%\sepsis_aktif.xes.gz`. Cek: "Log aktif : 1.050 case, 15.214 event, …, 176.271 byte". Lalu di GUI: Import → **Buka file XES...** → `%TEMP%\sepsis_aktif.xes.gz` → **Gunakan mapping**. Cek: bar "1.050 dari 1.050 case (100,00%) · 15.214 event"; Statistics › Global **Varian 846**. Hapus file itu sesudahnya (jangan di-commit).

**Kendala / keputusan yang perlu didiskusikan:**
- PM4Py `filter_time_range` *intersecting* memakai batas ketat (`min < b`, `max > a`): case yang hanya menyentuh batas persis lolos di filter kita (inklusif) tetapi tidak di PM4Py. Diuji dan didokumentasikan; di data asli tidak terjadi (hasil identik).
- Round-trip XES: nilai terjaga; yang berubah hanya kolom integer nullable (`Int64` dengan kosong) yang diimpor kembali sebagai `float64`, dan kosong jadi `NaN` (perilaku impor PM4Py, sama seperti impor file asli). Kolom object campuran (mis. `1`, `"1"`, `True`) ditulis bertipe per nilai.
- Ekspor XES tidak membawa atribut log asli (mis. `meta_*` Sepsis/BPIC17), hanya `pma:filter_stack` + `pma:source`.
- Optimasi di luar rencana (sebelum commit `b48d923`): ekspor BPIC17 awalnya 44 s; escape dengan jalur cepat, kolom object satu tipe lewat factorize, dan penyusunan teks per baris → 13,7 s dengan output byte-identik (hash sama).
- `log_profile` + `LogProfileStore` (rentang default editor) ditunda ke A2b-2 karena hanya dipakai editor GUI.
- Deskripsi Performance memakai satuan terbesar yang pas ("28 hari", "90 menit"); nilai tak bulat seperti 2.419.201 s ditampilkan dalam detik.

**Langkah berikutnya:** A2b-2 (langkah 5–8): editor GUI keempat filter baru + `log_profile`, **File → Filter stack → Simpan… / Muat…**, **File → Ekspor → Log aktif (XES)…** (default `.xes.gz`, background), header preview Import, README, checklist GUI lengkap, push.

## Sesi A2b-2 — 2026-12-02
**Scope:** langkah 5–8 brief A2b (lanjutan A2b-1): editor GUI Timeframe / Variation / Performance / Case subset + `log_profile`, Simpan/Muat filter stack, menu ekspor XES, ringkasan Atribut log di Import, header preview Import, README, push.

**Perubahan:**
- `9d5ac77` `CLAUDE.md` versi pemilik repo (memuat §5.8).
- `033b0ed` `analyzer/stats.py`: `LogProfile` + `log_profile(df)` (memakai `filters.case_time_bounds`, `case_segments`, `variant_keys`). `gui/log_profile_store.py`: `LogProfileStore` (background + cache per log ternormalisasi, pola `ValueCatalogStore`). `gui/filter_dialog.py`: **Tambah ▾** berisi 7 tipe dan 4 editor baru. Timeframe memakai `QDateTimeEdit` zona UTC `yyyy-MM-dd HH:mm:ss.zzz`; default rentang log (floor/ceil ms); kalau info log belum siap, batas Timeframe yang *baru ditambah* diisi otomatis begitu siap (stack hasil Muat tidak diubah diam-diam). Performance menyimpan nilai internal dalam detik, sehingga ganti satuan menit/jam/hari tidak mengubah filter; input dibulatkan ke detik terdekat, resolusi per satuan < 1 s.
- `4d8ea1d` `gui/main_window.py`: **File → Filter stack → Simpan… / Muat…** dan **File → Ekspor → Log aktif (XES)…** (`run_job`, ikut aturan busy). Folder awal dialog simpan/muat/ekspor (termasuk CSV) = folder terakhir, kalau belum ada **Documents** (sebelumnya CSV mulai di folder file log). `analyzer/session.py`: `summarize_log_attributes` + `filter_stack_attr_text`, dan `LogSummary` membawa atribut log. `gui/import_view.py`: baris **Atribut log (n)** + link **Lihat…** (dialog teks read-only). `analyzer/formatting.py`: `fmt_bytes`. `.gitignore`: `*.xes` dan `*.xes.gz` di folder mana pun (kecuali `data/synthetic_edge_cases.xes`).
- `d410ffd` `analyzer/mapping.py`: `role_header_labels`. `gui/table_model.py`: `set_header_labels` (menimpa label PRETTY). Header preview Import = nama kolom asli + peran, ikut dropdown sebelum **Gunakan mapping**.
- Commit langkah 5: README (bagian 3b diperbarui, 3c baru), entri ini, dan satu perubahan di luar rencana: `profile_store.request()` dipanggil saat log dimuat (lihat kendala).

**Hasil test:** `python -m pytest -v` → **426 passed**, 0 failed (375 lama + 30 editor/`log_profile` + 18 Simpan/Muat/ekspor XES/atribut log + 3 header preview).

**Hasil di data asli** (script offscreen di scratch, lewat `MainWindow` dan dialog yang sama dengan GUI):
- **Sepsis** lewat editor dialog: Variation min 2 → **266 case / 2.038 event**; Performance durasi ≥ 28,00001 hari (= 2.419.201 s) → **214 / 4.633**; event ≥ 20 → **161 / 5.002**; Timeframe contained 2014 → **848 / 12.120**; Case subset 500 → **500 / 7.090** (semua sama dengan A2b-1). Stack Timeframe 2014 + event ≥ 10 → 594 case; Simpan → Reset → Muat (dialog berisi stack sama, `filters` aktif masih 0) → Apply → 594 case. Ekspor XES 594 case / 10.458 event, 114,6 KiB, 0,1 s → impor ulang: case ID, jumlah case/event identik; Atribut log (2): `pma:source`, "2 filter: Timeframe contained · Performance jumlah event per case". Atribut log Sepsis asli: 79, tampil 5 + "74 atribut lain".
- **BPIC17** (parse **satu kali**, cache sudah dihapus): parse lewat GUI 76,3 s, mapping 6,8 s, `log_profile` siap 5,6 s setelah mapping (paralel dengan statistik). Performance durasi ≥ 28,00001 hari lewat dialog → **11.584 dari 31.509 case (36,76%) · 399.029 event**, Apply 1,0 s. Ekspor XES **4,7 s, 8,7 MiB**, tanpa peringatan; selama ekspor semua aksi terkait nonaktif (Buka, Ekspor, Filter…, Simpan, Muat, Gunakan mapping). Atribut log BPIC17: 80 atribut → 5 baris + "75 atribut lain" (±1.500 karakter teks ringkasan).

**Checklist uji manual GUI** (Command Prompt, `python main.py`):
- **Sintetis** (Import → **Buka file XES...** → `data\synthetic_edge_cases.xes` → **Gunakan mapping**; sebelum tiap langkah **Filter…** → **Reset semua**):
  - Lakukan: **Tambah ▾ → Timeframe**. Cek: batas awal `2016-01-01 08:00:00.000`, akhir `2016-01-13 08:00:00.000` (UTC); info "Rentang log asli: … (11 case)". Ubah akhir ke `2016-01-05 23:59:59.999`, Mode *contained* → **Apply**. Cek bar "5 dari 11 case (45,45%) · 21 event".
  - Lakukan: **Tambah ▾ → Variation**. Cek: Minimum 1, **Tanpa batas** tercentang, info "Log asli: 9 varian, case per varian maks 2.", catatan "… tidak membuang case". Minimum 2 → **Apply**. Cek "4 dari 11 case (36,36%) · 16 event".
  - Lakukan: **Tambah ▾ → Attribute**, `lifecycle:transition`, *Keep selected*, centang `complete`; lalu **Tambah ▾ → Variation**, Minimum 2 → **Apply**. Cek "5 dari 11 case (45,45%) · 15 event".
  - Lakukan: **Tambah ▾ → Performance**, Metrik *Durasi case*, Satuan *hari*, Minimum 7 → **Apply**. Cek "4 dari 11 case (36,36%) · 14 event". Buka **Filter…** lagi, ganti Satuan ke *jam*. Cek: Minimum menjadi 168, label filter di daftar tetap "… 7 hari – tanpa batas".
  - Lakukan: Performance, Metrik *Jumlah event*, Minimum 3, hapus centang **Tanpa batas**, Maksimum 4 → **Apply**. Cek "8 dari 11 case (72,73%) · 27 event".
  - Lakukan: **Tambah ▾ → Case subset**. Cek: N = 0, daftar kiri "⚠", "Belum bisa Apply: … N harus lebih dari 0.", **Apply** nonaktif. N = 3 → **Apply**. Cek "3 dari 11 case (27,27%) · 11 event"; tab Cases berisi `S01_accepted_twice`, `S02_cancel_middle`, `S03_refused_and_accepted`.
  - Lakukan: Timeframe, batas awal `2017-01-01 00:00:00.000`. Cek: ⚠ "Batas awal (…) sesudah batas akhir (…)", **Apply** nonaktif; **Reset ke rentang log** → ⚠ hilang.
- **Sepsis** (`data\sepsis_cases.xes.gz`):
  - Lakukan: Import → **Buka file XES...**. Cek header preview: `case:concept:name (Case ID)`, `concept:name (Activity)`, `time:timestamp (Timestamp)`; Resource "(tidak ada)" → tidak ada header berlabel Resource. Ganti dropdown Resource ke `org:group` (belum **Gunakan mapping**). Cek header `org:group (Resource)`. Kembalikan ke "(tidak ada)" → **Gunakan mapping**. Cek ringkasan: baris **Atribut log (79)** berisi 5 atribut + "+ 74 atribut lain (…) Lihat…".
  - Lakukan (masing-masing setelah **Reset semua**): Variation min 2 → Cek "266 dari 1.050 case (25,33%) · 2.038 event". Performance *Durasi case*, *hari*, Minimum `28,00001` → Cek label "durasi case 2.419.201 detik – tanpa batas", "214 dari 1.050 case · 4.633 event". Performance *Jumlah event* min 20 → "161 … · 5.002 event". Timeframe *contained* `2014-01-01 00:00:00.000` – `2014-12-31 23:59:59.999` → "848 … · 12.120 event". Case subset N 500 → "500 … · 7.090 event".
  - Lakukan: stack Timeframe contained 2014 + Performance *Jumlah event* min 10 → **Apply** ("594 dari 1.050 case (56,57%) · 10.458 event") → **File → Filter stack → Simpan...**. Cek: dialog pertama kali terbuka di **Documents** (bukan `data\`), nama `sepsis_cases_filter_stack.json`. Lalu **Filter…** → **Reset semua** → **Apply** → **File → Filter stack → Muat...** → file tadi. Cek: dialog Filter… terbuka berisi 2 filter yang sama, bar masih "1.050 dari 1.050"; selama dialog terbuka, menu **Muat...** abu-abu. **Apply** → "594 dari 1.050 case (56,57%) · 10.458 event".
  - Lakukan: simpan teks `{rusak` sebagai `%TEMP%\rusak.json` → **Muat...**. Cek: pesan "File filter stack tidak bisa dimuat … JSON tidak valid … Log aktif dan filter stack tidak berubah.", tidak crash, bar tidak berubah.
  - Lakukan: dengan stack 594 case, **File → Ekspor → Log aktif (XES)...** → nama default `sepsis_cases_log_aktif.xes.gz` → simpan di `%TEMP%`. Cek dialog "594 case, 10.458 event, 114,6 KiB, …", "Tidak ada peringatan." Lalu **Buka file XES...** → file itu → **Gunakan mapping**. Cek bar "594 dari 594 case (100,00%) · 10.458 event"; **Atribut log (2)**: `pma:source: sepsis_cases.xes.gz`, `pma:filter_stack: 2 filter: Timeframe contained · Performance jumlah event per case` **Lihat…** → JSON lengkap. Hapus file ekspor & JSON uji sesudahnya.
- **BPIC17**:
  - Lakukan: impor BPIC17 → **Filter…** → **Tambah ▾ → Performance**. Cek info "durasi case min 0,00 hari – maks 286,07 hari" (atau "Menghitung info log…" sebentar). *hari*, Minimum `28,00001` → **Apply**. Cek "11.584 dari 31.509 case (36,76%) · 399.029 event".
  - Lakukan: **File → Ekspor → Log aktif (XES)...** → simpan. Cek: selama ekspor (±5 s) **Filter…**, **Buka file XES...**, **Gunakan mapping**, menu Ekspor dan Filter stack abu-abu; selesai → "11.584 case, 399.029 event, 8,7 MiB". Ringkasan Import: **Atribut log (80)** hanya 5 baris + "+ 75 atribut lain". Hapus file ekspornya.

**Kendala / keputusan yang perlu didiskusikan:**
- Di luar rencana: `LogProfileStore.request()` dipanggil saat log dimuat. Tanpa ini, Timeframe yang ditambah tepat setelah dialog dibuka sempat kosong (⚠) sampai info log siap (BPIC17 ±5 s).
- Header preview tidak lagi memakai label PRETTY ("Aktivitas", "Lifecycle"); semua kolom memakai nama asli, sesuai brief.
- Ekspor CSV kini mulai di folder terakhir/Documents, bukan folder file log (permintaan pemilik repo).
- `VariationFilter.notes()` sudah memberi "tidak membuang case" untuk min 1/tanpa batas, jadi `filters.py` tidak diubah.
- Nilai yang dimuat dari JSON tetap utuh sampai diedit (Timeframe sub-milidetik, Performance detik pecahan). Setelah diedit, dibulatkan ke milidetik/detik.
- Memori puncak BPIC17 selama ekspor tidak terukur di sesi ini (pembacaan ctypes gagal, mengembalikan 0); parse ulang tidak dilakukan demi angka itu (§5.8). Angka A2b-1: alokasi puncak ekspor 125 MiB.
- Script verifikasi yang keluar saat worker background masih jalan mencetak `RuntimeError: Signal source has been deleted`. Ini terjadi saat proses ditutup, bukan saat aplikasi dipakai.

**Langkah berikutnya:** sesi B (discovery Alpha/Inductive Miner + viewer Petri net) di atas log aktif.

## Sesi B-1 — 2026-12-02
**Scope:** langkah 1–4 brief B (dipotong setelah langkah 4, lalu push): `CLAUDE.md`, modul discovery headless, render & ekspor model, `inspect_log.py --discover` + verifikasi data asli. Langkah 5–8 (tab Discovery + viewer, menu ekspor model, penutupan aplikasi, ukur GUI, README) → B-2.

**Perubahan:**
- `57caa54` `CLAUDE.md` versi pemilik repo (revisi kedua: §2.8 proyeksi kolom standar, §6 Discovery / Ekspor model / Proses berjalan).
- `19adf3b` `analyzer/discovery.py`: `pm4py_input(df)` (proyeksi publik `case:concept:name`, `concept:name`, `time:timestamp`; dipakai juga evaluasi sesi C), `ALGORITHMS` (Alpha default; IM `noise_threshold=0.0` eksplisit), `discover()` → `DiscoveryResult` (net, im, fm, `RunRecord`), `EmptyLogError` (0 case, PM4Py tidak dipanggil), `net_counts`, `marking_text`, `structure_signature` (jumlah, label terurut, token im/fm, hash WL `iterations=8`, tanpa nama place/transition). Fixture `tests/discovery_fixtures.py`.
- `0e4c069` `analyzer/petri_render.py`: visualizer PM4Py → `Digraph.source` (DOT) → `dot -Tsvg` / `-Tpng -Gdpi=150` lewat stdin/stdout (tanpa file sementara, `CREATE_NO_WINDOW`); `RenderError`; `graphviz_version()` dari `dot -V`; `render_model()` mengisi DOT/SVG/waktu render atau `render_error` tanpa menyentuh model. `analyzer/model_export.py`: SVG, PNG 150 dpi, PNML (`pm4py.write_pnml`), ringkasan run JSON `ProcessMiningAnalyzer.run_summary` v1 (`app`, `environment` {python, pm4py, graphviz}, `run`, `log` + filter stack, `timing_seconds`, `model` + `signature`, `render`, `evaluation: null`); tulis ke `.part` lalu rename.
- Commit langkah 4: `scripts/inspect_log.py --discover ALG` (boleh diulang, satu parse untuk dua algoritma) `[--render DIR]`; `model_export.default_model_filename` (`sepsis_cases_inductive.svg`, `…_run.json`) + `export_model`; entri ini.

**Hasil test:** `python -m pytest -v` → **486 passed**, 0 failed (426 lama + 37 discovery + 23 render/ekspor/CLI).

**Hasil di data asli** (`inspect_log.py --discover alpha --discover inductive --render DIR`, folder uji di scratch, sudah dihapus):
| Log | Alg. | Place | Transition (berlabel + silent) | Arc | Tanpa arc masuk / keluar | Marking | Discovery | Render (DOT+SVG) | SVG / PNG |
|---|---|---|---|---|---|---|---|---|---|
| Sepsis 1.050 case / 15.214 event | Alpha | 6 | 16 (16 + 0) | 34 | 6 / 2 | `start: 1` → `end: 1` | 0,035 s | 0,46 s | 20,1 KB / 248 KB (2035×1460 px) |
| | IM | 39 | 50 (16 + 34) | 116 | 0 / 0 | `source: 1` → `sink: 1` | 0,54 s | 0,50 s | 60,2 KB / 585 KB (5304×2233 px) |
| Sepsis + Timeframe contained 2014 + event ≥ 10 (594 case / 10.458 event) | Alpha | 6 | 16 (16 + 0) | 28 | 6 / 4 | `start: 1` → `end: 1` | 0,020 s | 0,48 s | – |
| | IM | 36 | 46 (16 + 30) | 108 | 0 / 0 | `source: 1` → `sink: 1` | 0,37 s | 0,43 s | – |
| BPIC17 31.509 case / 1.202.267 event | Alpha | 12 | 26 (26 + 0) | 55 | 17 / 6 | `start: 1` → `end: 1` | 2,95 s | 0,55 s | 32,5 KB / 281 KB (2402×1685 px) |
| | IM | 55 | 87 (26 + 61) | 184 | 0 / 0 | `source: 1` → `sink: 1` | **86,3 s** | 0,56 s | 98,8 KB / 986 KB (14991×1850 px) |
- **Sepsis dua kali di proses terpisah**: tanda tangan struktur (jumlah, label, token, hash WL) **identik** untuk Alpha dan IM. PNML proses ke-2 dibaca ulang `pm4py.read_pnml` → tanda tangan = JSON proses ke-1. SVG valid di `QSvgRenderer` (Alpha 977×701, IM 2546×1072 pt).
- Sepsis + filter: ringkasan JSON memuat `log.filter_stack` (2 filter), `cases` 594, `revision` 2.
- BPIC17: parse 86,7 s (sekali, kedua algoritma dalam satu proses, tanpa cache); persiapan 0,14 s; PNG IM 150 dpi 1,4 s. Render tidak jadi masalah; yang mahal hanya discovery IM.
- Waktu render ±0,4–0,5 s didominasi start-up `dot` (log sintetis pun 0,41 s).

**Checklist uji manual** (Command Prompt, dari folder repo; GUI Discovery belum ada di B-1):
- Lakukan: `python scripts\inspect_log.py data\synthetic_edge_cases.xes --discover alpha --discover inductive`. Cek: Alpha "Net : 7 place, 7 transition (7 berlabel + 0 silent), 15 arc", "Tanpa arc : 2 transition tanpa arc masuk, 0 tanpa arc keluar", "Marking : initial [start: 1]  final [end: 1]"; IM "14 place, 20 transition (7 berlabel + 13 silent), 42 arc", "initial [source: 1]  final [sink: 1]".
- Lakukan: `python scripts\inspect_log.py data\sepsis_cases.xes.gz --discover alpha --discover inductive --render %TEMP%\pma_render`. Cek: angka sama dengan tabel (Alpha 6/16/34, IM 39/50 (16 + 34)/116), 8 file di `%TEMP%\pma_render` (`sepsis_cases_alpha.svg/.png/.pnml`, `sepsis_cases_alpha_run.json`, idem `inductive`). Buka SVG/PNG di viewer gambar: place, transition berlabel, transisi silent (kotak hitam), token di place awal terlihat. Jalankan perintah yang sama sekali lagi: baris "Tanda tangan" (termasuk `wl=…`) sama persis.
- Lakukan: `python -c "import pm4py; n,i,f=pm4py.read_pnml(r'%TEMP%\pma_render\sepsis_cases_inductive.pnml'); print(len(n.places), len(n.transitions), len(n.arcs), i, f)"`. Cek: `39 50 116`, marking `['source:1']` / `['sink:1']`.
- Lakukan: buka `%TEMP%\pma_render\sepsis_cases_inductive_run.json` di editor teks. Cek: `"schema": "ProcessMiningAnalyzer.run_summary"`, `"version": 1`, `environment` berisi versi Python/PM4Py/Graphviz, `"parameters": {"noise_threshold": 0.0}`, `"filter_stack"` dengan `"filters": []`, `"evaluation": null`. Hapus folder `%TEMP%\pma_render` sesudahnya.

**Kendala / keputusan yang perlu didiskusikan:**
- `app.version` diisi `analyzer.__version__` ("1.0.0", yang sudah tampil di dialog Tentang). Kalau ini belum dianggap versi resmi, ubah ke `null`.
- Hash WL networkx meng-encode atribut sebagai ASCII: label non-ASCII sempat crash. Label kini di-escape lewat `json.dumps` (juga mencegah label "tau" bentrok dengan transisi silent). Ada test-nya.
- `model.signature` di JSON memakai `StructureSignature.to_dict()` lengkap (termasuk jumlah place/transition/arc dan token), sedikit lebih dari skema rencana, supaya run beda proses bisa dibandingkan langsung dari JSON.
- Layout SVG/PNG berbeda antar-proses walau struktur sama (Sepsis Alpha 20.093 vs 20.521 byte). Penyebab yang mungkin: urutan iterasi set PM4Py. Jangan janjikan gambar byte-identik.
- Model Alpha "aneh" (transisi tanpa arc masuk/keluar: Sepsis 6/2, BPIC17 17/6) adalah keluaran PM4Py apa adanya.
- IM BPIC17 86 s tanpa tombol batal (sesuai keputusan); di B-2 status bar menampilkan waktu berjalan.

**Langkah berikutnya:** B-2 (langkah 5–8): tab Discovery + viewer generik, state model di controller (dikosongkan saat log aktif berubah / awal run), menu **File → Ekspor → Model ▸**, penutupan aplikasi saat worker berjalan (tanpa job baru selama `_closing`), ukur GUI offscreen, README, checklist GUI, push.


## Sesi B-2 — 2026-12-03
**Scope:** langkah 5–8 brief B: halaman Discovery + viewer generik, menu ekspor model, proses berjalan & penutupan aplikasi, versi `2.0.0.dev0`, pengukuran GUI offscreen, README bagian Discovery. Termasuk revisi persetujuan: tata letak dua kolom, `scripts/measure_gui.py` di-commit, keterangan render gagal sebagai teks, Apply ditahan saat busy.

**Perubahan:**
- `f100e0f` `gui/graph_viewer.py` (baru): `GraphViewer` generik (SVG / PNG fallback + catatan / kosong + pesan), zoom roda (anchor kursor) & tombol (1%–1000%), pan drag, **Fit** (lengket sampai user zoom), **100%** (1 pt = 1 px). `gui/discovery_view.py` (baru): dua kolom (kiri ±340 px dalam satu area scroll: Log aktif → tombol + parameter → keterangan nonaktif → panel Model dengan marking paling atas → Ekspor model; kanan toolbar + viewer). `gui/session.py`: `model`, `model_png`, `model_message`, `model_changed`, `run_discovery()` (model dikosongkan di awal run & saat `active_log_changed`; revision lama dibuang; discovery + render + cek QtSvg dalam satu job `busy_kind="discovery"`).
- `51d4f40` **File → Ekspor → Model ▸** + tombol di halaman Discovery (`export_model` di background; PNG/SVG nonaktif + teks keterangan bila render gagal). `gui/worker.py`: `tracker.idle`, `active_count()`, `stop_accepting()`. `MainWindow.closeEvent`: konfirmasi bila busy → jendela tetap terlihat, UI nonaktif, status "Menunggu proses selesai sebelum menutup…", tertutup sendiri saat worker idle; klik kedua diabaikan; tidak ada job baru (gerbang pusat di `worker.start`, plus gerbang `closing` di callback controller: hasil tidak dipasang/ditampilkan). `main.py`: `waitForDone()` setelah `app.exec()`. Dialog Filter…: `apply_blocker` → Apply saat busy tidak menutup dialog, pesan "Tunggu proses "…" selesai…"; `apply_filters` tetap menolak saat busy. `analyzer.__version__ = "2.0.0.dev0"`. `tests/conftest.py` memulihkan `worker` setelah tiap test.
- `ae723b7` `scripts/measure_gui.py` (alat dev, tidak dijalankan pytest): path log + opsi mapping/`--filters`/`--alg`/`--cache`/`--size`; klik tombol lewat `MainWindow`, event loop asli, jeda event loop (QTimer 10 ms), waktu Fit/zoom/100%/pan dengan repaint paksa.
- Langkah 8: README §3d (Discovery + Ekspor model), entri ini.

**Hasil test:** `python -m pytest -v` → **516 passed**, 0 failed (486 lama + 8 viewer + 12 halaman Discovery + 10 proses/ekspor/penutupan).

**Hasil di data asli** (`scripts/measure_gui.py`, offscreen, jendela 1366×768, viewport viewer 1002×603 px):
| Log | Alg. | Place / Transition / Arc | Klik→tampil | Discovery | Render | Jeda event loop maks (p99) | Fit / zoom / 100% / pan |
|---|---|---|---|---|---|---|---|
| Sepsis 1.050 case | Alpha | 6 / 16 (16 + 0) / 34 | 0,57 s | 0,108 s | 0,44 s | 114 ms (114) | ≤ 3 ms |
| | IM | 39 / 50 (16 + 34) / 116 | 0,77 s | 0,310 s | 0,44 s | 16 ms (16) | ≤ 3 ms |
| Sepsis + Timeframe 2014 + event ≥ 10 (594 case / 10.458 event) | Alpha | 6 / 16 / 28 | 0,56 s | 0,034 s | 0,50 s | 106 ms | ≤ 3 ms |
| | IM | 36 / 46 (16 + 30) / 108 | 0,69 s | 0,210 s | 0,46 s | 16 ms | ≤ 2 ms |
| BPIC17 31.509 case / 1.202.267 event | Alpha | 12 / 26 / 55 | 3,63 s | 2,28 s | 0,48 s | 487 ms (309) | ≤ 5 ms |
| | IM | 55 / 87 (26 + 61) / 184 | 67,0 s | **65,8 s** | 0,49 s | **329 ms** (37), 2× > 100 ms, 0× > 1 s | ≤ 4 ms |
- Angka struktur dan marking sama dengan B-1. BPIC17 parse 48,8 s + mapping 4,2 s, sekali ke cache pickle di scratch (sudah dihapus).
- **Jeda event loop selama IM BPIC17 jauh di bawah 1 s**: GIL dilepas cukup sering, status bar "Berjalan mm:ss" tetap berdetak. Subprocess tidak diperlukan.
- Viewer IM BPIC17 (SVG 7134×870 pt, Fit 13,7%): Fit, zoom, 100%, pan, dan zoom 200% semuanya ≤ 5 ms (offscreen raster). Cache item/pixmap tidak diperlukan.
- Penutupan di event loop asli (`app.exec()` + `waitForDone`, IM Sepsis, tutup 50 ms setelah klik): jendela menunggu, exit 0 setelah ±1 s, stderr tanpa traceback.

**Checklist uji manual GUI** (Command Prompt, folder repo, `venv\Scripts\activate`, lalu `python main.py`):
- Lakukan: **Help → About**. Cek: baris Aplikasi = `2.0.0.dev0`.
- Lakukan: **Buka file XES...** → `data\synthetic_edge_cases.xes` → **Gunakan mapping** → tab **Discovery**. Cek: grup "Log aktif" berisi `synthetic_edge_cases.xes`, "11 case · 44 event", "Filter stack: tanpa filter"; di sebelah tombol tertulis `default` dan `noise_threshold = 0.0`; viewer "Belum ada model…"; empat tombol Ekspor model nonaktif.
- Lakukan: **Jalankan Alpha Miner**. Cek panel Model: "Initial marking: start: 1", "Final marking: end: 1", "Place: 7", "Transition: 7 (7 berlabel + 0 silent)", "Arc: 15", "Transition tanpa arc masuk: 2 · tanpa arc keluar: 0". Net tampil penuh (Fit); place awal bertoken (titik hitam).
- Lakukan: **Jalankan Inductive Miner**. Cek: "source: 1" / "sink: 1", "Place: 14", "Transition: 20 (7 berlabel + 13 silent)", "Arc: 42".
- Lakukan: putar roda mouse di atas net, klik **+** dan **−**, drag net, klik **100%**, lalu **Fit**. Cek: zoom berpusat di kursor; label "Zoom …%" berubah; 100% → "Zoom 100%" (teks terbaca, perlu digeser); Fit → seluruh net terlihat lagi. Ubah ukuran jendela setelah Fit → net menyesuaikan.
- Lakukan: ekspor 4 format lewat **File → Ekspor → Model ▸** (PNG…, SVG…) dan tombol **PNML…**, **Ringkasan run (JSON)…** ke folder `%TEMP%` (ketik `%TEMP%` di kolom nama folder dialog). Cek: nama default `synthetic_edge_cases_inductive.png/.svg/.pnml`, `synthetic_edge_cases_inductive_run.json`; tiap ekspor memunculkan dialog "Ekspor model (…) selesai"; PNG & SVG terbuka di viewer gambar/browser; `python -c "import pm4py; n,i,f=pm4py.read_pnml(r'%TEMP%\synthetic_edge_cases_inductive.pnml'); print(len(n.places), len(n.transitions), len(n.arcs))"` → `14 20 42`; JSON berisi `"app": {"name": "ProcessMiningAnalyzer", "version": "2.0.0.dev0"}` dan `"evaluation": null`. Hapus keempat file sesudahnya.
- **Sepsis (urutan demo video).** Persiapan sekali: `python -c "import pandas as pd; from analyzer.filters import TimeframeFilter, PerformanceFilter, stack_to_json; open(r'%TEMP%\sepsis_2014_ev10.json','w',encoding='utf-8').write(stack_to_json([TimeframeFilter(mode='contained', start=pd.Timestamp('2014-01-01', tz='UTC'), end=pd.Timestamp('2014-12-31 23:59:59.999', tz='UTC')), PerformanceFilter(mode='events', min=10, max=None)]))"`.
  - Lakukan: buka `data\sepsis_cases.xes.gz` → **Gunakan mapping** → **Discovery** → **Jalankan Alpha Miner**. Cek: Place 6, Transition 16 (16 berlabel + 0 silent), Arc 34, tanpa arc masuk 6 · tanpa arc keluar 2, `start: 1` → `end: 1`.
  - Lakukan: **Jalankan Inductive Miner**. Cek: saat diklik, model Alpha langsung hilang ("Menjalankan Inductive Miner … Model lama sudah dihapus."), lalu Place 39, Transition 50 (16 + 34), Arc 116, `source: 1` → `sink: 1`.
  - Lakukan: **File → Filter stack → Muat…** → `%TEMP%\sepsis_2014_ev10.json` → **Apply**. Cek: bar filter "594 dari 1.050 case (56,57%) · 10.458 event"; tab Discovery: viewer & panel "Model dihapus karena log aktif berubah … Jalankan ulang discovery."; ekspor model nonaktif.
  - Lakukan: **Jalankan Inductive Miner** → **Ringkasan run (JSON)…**. Cek panel: Place 36, Transition 46 (16 + 30), Arc 108, "594 case · 10.458 event", "Filter stack (2):" berisi 1) Timeframe contained … 2) Performance jumlah event per case 10 – tanpa batas. JSON: `"cases": 594`, `filter_stack.filters` berisi 2 filter.
  - Lakukan: **Filter…** → **Tambah ▾** → Attribute, mode *mandatory*, kolom `concept:name`, nilai `ER Registration`; **Tambah ▾** → Attribute, mode *forbidden*, kolom `concept:name`, nilai `ER Registration` → **Apply**. Cek: bar filter "0 dari 1.050 case (0,00%) · 0 event"; tab Discovery: kedua tombol nonaktif dengan keterangan "Log aktif berisi 0 case; discovery tidak bisa dijalankan. Ubah filter stack (Filter…) agar ada case tersisa." Kembalikan dengan **Filter…** → **Reset semua** → **Apply**.
- **Proses** (BPIC17: `data\BPI Challenge 2017.xes.gz`, impor ±1 menit):
  - Lakukan: **Jalankan Inductive Miner** (±1–1,5 menit). Cek selama berjalan: status bar "Discovery Inductive Miner…" + "Berjalan mm:ss" terus naik; tombol **Buka file XES...**, **Gunakan mapping**, **Filter…**, **File → Ekspor** (semua, termasuk **Model ▸**), **File → Filter stack → Simpan/Muat**, kedua tombol discovery dan tombol Ekspor model nonaktif; jendela tetap bisa digeser/di-resize tanpa "Not Responding". Hasil: Place 55, Transition 87 (26 + 61), Arc 184. Zoom/pan net lebar tetap lancar.
  - Lakukan: **Jalankan Inductive Miner** lagi, lalu klik **X** jendela di tengah run → **Yes**. Cek: jendela tetap terlihat, isinya abu-abu (nonaktif), status "Menunggu proses selesai sebelum menutup…"; klik **X** lagi → tidak ada dialog kedua; setelah run selesai aplikasi tertutup sendiri; **terminal tanpa traceback** (tidak ada `Signal source has been deleted`).
  - Lakukan: buka lagi, impor BPIC17, **File → Ekspor → Log aktif (XES)...** ke `%TEMP%`, lalu segera klik **X** → **Yes**. Cek: sama seperti di atas; tidak ada dialog "Ekspor XES selesai"; file `.xes.gz` ada di `%TEMP%` dan tanpa `.part` (hapus sesudahnya).
  - Lakukan: tutup aplikasi saat idle. Cek: langsung tertutup tanpa konfirmasi.
- Lakukan (opsional): `python scripts\measure_gui.py data\sepsis_cases.xes.gz`. Cek: angka struktur sama dengan tabel di atas, "jeda event loop: maks" < 200 ms.

**Kendala / keputusan yang perlu didiskusikan:**
- Dialog Filter… bersifat window-modal, jadi tombol discovery tidak bisa diklik selama dialog terbuka. Skenario "dialog terbuka lalu discovery mulai" hanya bisa terjadi lewat kode, dan diuji dengan cara itu: Apply ditahan, dialog tetap terbuka, lalu Apply berhasil setelah proses selesai.
- Fit memperbesar net kecil melewati 100% (mis. Alpha Sepsis + filter 103%). Ini disengaja agar net memenuhi layar. Kalau ingin dibatasi maksimal 100%, perubahannya satu baris.
- Penutupan saat idle tetapi masih ada job ringan (statistik/profil) → tanpa konfirmasi, menunggu sebentar lalu tertutup.
- IM BPIC17 lewat GUI 65,8 s vs 86,3 s di B-1 (CLI, proses yang juga baru selesai parse). Selisihnya kemungkinan dari kondisi mesin/memori, bukan perubahan kode discovery.

**Langkah berikutnya:** sesi C: soundness + 4 metrik di tab Evaluation (pakai `pm4py_input`, isi `evaluation` di ringkasan run, bersihkan hasil saat model/log berubah). `scripts/measure_gui.py` bisa diperluas untuk mengukur jeda event loop selama evaluasi.

## Sesi C-1 — 2026-12-03
**Scope:** langkah 1–4 brief C (headless): soundness + 4 metrik di proses anak, JSON `evaluation`, `inspect_log.py --evaluate`, pengukuran & verifikasi data asli. GUI (langkah 5–8) = sesi C-2. Default batas waktu final **120 s**.

**Perubahan:**
- `2bad6dd` `CLAUDE.md` versi pemilik repo.
- `bfa46ff` `analyzer/evaluation.py` (baru): `MetricSpec`/`DEFAULT_METRICS` (urutan eksekusi) + `DISPLAY_ORDER`, pembaca soundness/fitness/angka, `MetricResult`/`EvaluationResult`, `run_evaluation` (spawn, Pipe, batas per fungsi, `stop_event`, `on_event`, spawn ulang setelah timeout/crash, watchdog induk mati). Tidak meng-import PM4Py di level modul. `tests/eval_fakes.py`, `tests/test_evaluation.py`.
- `ad2f4be` `analyzer/model_export.py`: `evaluation=` di `run_summary`/`export_model`/`write_run_summary`; `read_run_summary` memeriksa 5 metrik. `scripts/inspect_log.py`: `--evaluate`, `--timeout S|none`.
- `main.py` tidak diubah: re-import oleh spawn 0,03 s tanpa PySide6/gui/PM4Py.

**Hasil test:** `python -m pytest -q` → **555 passed** (516 lama + 39 baru, `test_recipes.py` ikut lolos).

**Hasil di data asli** (batas 120 s; waktu = panggilan PM4Py; nilai 4 desimal):
| Log / alg. | Soundness | Fitness | Precision | Generalization | Simplicity | Total |
|---|---|---|---|---|---|---|
| Sepsis Alpha | Not Sound | 0,2659 | 0,4426 (1,1 s) | 0,9132 | 0,4783 | 4,6 s |
| Sepsis IM | **N/A** > 120 s | 1,0000 | 0,2576 (15,8 s) | 0,9025 | 0,6224 | 143 s |
| Sepsis 594 Alpha | Not Sound | 0,2432 | 0,4398 | 0,8964 | 0,6471 | 4,2 s |
| Sepsis 594 IM | **N/A** > 120 s | 1,0000 | 0,2938 (11,3 s) | 0,8503 | 0,6119 | 138 s |
| BPIC17 Alpha | Not Sound | 0,3826 (22,8 s) | 0,0904 (**112,9 s**) | 0,9824 (22,9 s) | 0,5278 | 162 s |
| BPIC17 IM | **N/A** > 120 s | 1,0000 (57,7 s) | **N/A** > 120 s | 0,9485 (58,2 s) | 0,6283 | 363 s |
- Sepsis penuh 2 run di proses terpisah: status, nilai, details, diagnostik, warning **identik** (kedua algoritma). 594 case dan BPIC17 satu run.
- Diagnostik Alpha: "Input is ok." + "Petri Net is a not a worflow net.". Warning hanya `DeprecatedWarning` dari `check_soundness`. Input tidak berubah.
- Spawn + `import pm4py` di Windows: median 3,34 s (3,30–3,43). Payload: Sepsis 0,39 MB; BPIC17 41,4 MB (pickle 0,39 s, unpickle 0,16 s). Tidak ada fungsi yang gagal karena proses daemon. Tidak ada `python.exe` tertinggal.
- **Run panjang soundness net IM** (scratch, `print_diagnostics=True`): Sepsis penuh **tidak selesai dalam 3.600 s** (memori puncak 264 MB); 594 case **tidak selesai dalam 1.800 s** (222 MB). Keduanya mencetak "Input is ok.", "Petri Net is a workflow net." (0,0 s), "Every place is covered by s-components." (0,2 s), lalu diam. Jadi macet di `step_10` woflan (minimal coverability graph / pemeriksaan dead task). Sound/Not Sound **tidak diketahui**.

**Verifikasi CLI** (Command Prompt, folder repo, venv aktif):
- `python scripts\inspect_log.py data\sepsis_cases.xes.gz --discover alpha --discover inductive --evaluate` → baris Sepsis di tabel (±2,5 menit).
- `python scripts\inspect_log.py data\synthetic_edge_cases.xes --discover inductive --evaluate --timeout none --render %TEMP%\c1` → "5 berhasil, 0 N/A"; JSON di `%TEMP%\c1` memuat `evaluation` (hapus folder sesudahnya).
- Sepsis 594: buat `%TEMP%\sepsis_2014_ev10.json` (perintah di entri B-2), tambahkan `--filters %TEMP%\sepsis_2014_ev10.json`.

**Kendala / keputusan yang perlu didiskusikan:**
- Soundness IM N/A di Sepsis penuh dan 594 case, juga dengan 1 jam. Untuk laporan: tulis N/A + penyebab; menaikkan batas waktu di app tidak terbukti membantu.
- BPIC17 Alpha precision 112,9 s, dekat batas 120 s: di mesin sibuk bisa jadi N/A.
- Detail di luar rencana: protokol anak `hello` → payload → `ready` (fase start mencakup unpickle + import PM4Py); `MetricSpec.needs_pm4py` agar fungsi tiruan tidak meng-import PM4Py; `poll()` Windows melempar `BrokenPipeError` saat anak mati (ditangani). Hentikan tidak membatalkan hasil yang sudah terkirim anak.
- BPIC17 diverifikasi dalam satu proses (parse sekali) tanpa file cache.

**Langkah berikutnya:** C-2: tab Evaluation, `busy_kind="evaluation"` + Hentikan, pengosongan, penutupan app, `measure_gui.py --evaluate`, README, checklist GUI.

## Sesi C-2 — 2026-12-03
**Scope:** brief C-2: evaluasi di GUI (tab Evaluation, Hentikan, pengosongan, penutupan, ekspor), urutan eksekusi baru (soundness terakhir).

**Perubahan:**
- `CLAUDE.md` versi pemilik repo; `analyzer/evaluation.py`: urutan Simplicity → Fitness → Generalization → Precision → Soundness; kamus `SOUNDNESS_TRANSLATIONS` + `translate_soundness`.
- `gui/evaluation_controller.py` (baru): job `busy_kind="evaluation"`, progres lewat sinyal, token (revision, `model_serial`). `gui/session.py`: `model_serial`, `start_job`, `controller.evaluation`.
- `gui/evaluation_view.py` (baru, kolom kiri 580 px). `gui/discovery_view.py`: baris status evaluasi; `zoom_toolbar` dan `show_model` dipakai bersama.
- `gui/main_window.py`: tutup saat evaluasi (konfirmasi → hentikan → jalur D35); ringkasan run memuat `evaluation`.
- `scripts/measure_gui.py --evaluate [--timeout S] [--stop-at METRIK]`. README §3e.
- Di luar daftar kamus brief: 4 pesan woflan tambahan ("There is no sink/source place.", "There is more than one source/sink place.").

**Hasil test:** `python -m pytest -q` → **576 passed**, 0 failed (555 lama + 21 baru).

**Hasil di data asli** (Sepsis 1.050 case, `measure_gui.py`, offscreen 1366×768, **laptop dengan baterai 15%**):
| Alg. | Total | Nilai ke-4 tampil | Precision | Jeda event loop maks | Hentikan → UI siap |
|---|---|---|---|---|---|
| Alpha | 18,3 s | 17,7 s | 3,9 s | 22 ms | 0,16 s (saat precision) |
| IM, batas 120 s | 195,2 s | **75,0 s** | 58,9 s | 22 ms | 0,08 s (saat soundness) |
- Nilai metrik sama dengan C-1. Soundness IM N/A "melebihi batas waktu 120 detik"; empat nilai lain sudah tampil sebelumnya.
- Target "empat nilai ±25 s" **tidak tercapai di pengukuran ini**: mesin lebih lambat 3–4× dibanding C-1 (render 1,6 s vs 0,44 s). A/B: precision IM 53,4–53,8 s sendirian vs 53,6–54,3 s setelah fitness+generalization, jadi urutan bukan penyebab. Headless sebelumnya di hari yang sama: nilai ke-4 36,8 s. Ukur ulang dengan charger.
- Tab muat tanpa scroll di 1366×708 dan 1920×1020 (Alpha dengan dua pesan diagnostik; IM dengan N/A).
- Tutup aplikasi di event loop asli saat soundness IM: keluar 0,11 s, tanpa traceback, tanpa proses anak.

**Checklist uji manual GUI** (Command Prompt, folder repo, `venv\Scripts\activate`, `python main.py`; laptop tersambung charger):
- Lakukan: buka `data\synthetic_edge_cases.xes` → **Gunakan mapping** → **Discovery** → **Jalankan Alpha Miner** → tab **Evaluation** → **Evaluasi model**. Cek: Soundness Not Sound, Fitness 0,6666, Precision 0,5250, Generalization 0,4960, Simplicity 0,8750; "Evaluasi selesai: 5 dari 5 berhasil".
- Lakukan: **Jalankan Inductive Miner** → **Evaluasi model**. Cek: Sound, 1,0000, 0,7925, 0,4823, 0,6800; Discovery menampilkan "Evaluasi: selesai 5/5 → tab Evaluation" dan link-nya membuka tab.
- Lakukan: Sepsis (`data\sepsis_cases.xes.gz`) → Alpha → **Evaluasi model**. Cek: Not Sound, 0,2659, 0,4426, 0,9132, 0,4783; diagnostik berisi "Input is ok." dan "Petri Net is a not a worflow net." beserta terjemahan, "PM4Py berhenti pada pemeriksaan pertama yang gagal", "Info struktur (dari aplikasi, bukan PM4Py): … masuk: 6 · … keluar: 2", catatan DeprecatedWarning.
- Lakukan: Sepsis IM → **Evaluasi model**. Cek: Fitness 1,0000, Precision 0,2576, Generalization 0,9025, Simplicity 0,6224 muncul lebih dulu (catat detiknya; target ±25 s); Soundness "menghitung… n detik" lalu N/A "melebihi batas waktu 120 detik".
- Lakukan: Sepsis IM → **Evaluasi model** → saat Soundness "menghitung…", tekan **Hentikan evaluasi**. Cek: Soundness "N/A — dihentikan pengguna", empat lainnya tetap bernilai, "Evaluasi dihentikan (hasil sebagian): 4 berhasil, 1 N/A".
- Lakukan: batas **10 detik**, Sepsis IM → **Evaluasi model**. Cek: Precision dan Soundness N/A "melebihi batas waktu 10 detik" (precision selalu lewat 10 s pada pengukuran sejauh ini: 15–59 s).
- Lakukan: setelah ada hasil, **Filter…** → tambah filter → **Apply**. Cek: tabel kembali "-" dan muncul "Hasil evaluasi dihapus karena model/log aktif berubah. Jalankan ulang evaluasi.". Ulangi dengan discovery baru.
- Lakukan: selama evaluasi IM, periksa menu **File** dan tab lain. Cek: Buka file XES, Gunakan mapping, Filter…, Simpan/Muat, semua Ekspor, tombol discovery, **Evaluasi model** nonaktif; tab Statistics/Cases bisa dibuka; status bar "Evaluasi model… Berjalan mm:ss".
- Lakukan: saat evaluasi IM, klik **X** → **No**; lalu **X** → **Yes**. Cek: No → evaluasi lanjut; Yes → tertutup segera, Command Prompt tanpa traceback; `tasklist /fi "imagename eq python.exe"` tanpa sisa.
- Lakukan: setelah evaluasi, **Ringkasan run (JSON)…** ke `%TEMP%`. Cek: `evaluation` berisi `complete` dan `metrics` (5 kunci). Hapus file.
- Lakukan: ulang verifikasi CLI C-1: `python -m pytest -v`; `git log 1286352..HEAD --format=%B | findstr /i "Co-Authored Claude-Session Generated"` (cek: tidak ada trailer atribusi; baris yang hanya menyebut CLAUDE.md bukan atribusi); `python scripts\inspect_log.py data\sepsis_cases.xes.gz --discover alpha --discover inductive --evaluate`.

**Kendala / keputusan yang perlu didiskusikan:**
- Waktu precision IM Sepsis sangat bergantung mesin (15,8 s di C-1; 29–59 s di sesi ini).

**Langkah berikutnya:** Process Map (D); README penuh, interpretasi, versi 2.0.0 (E).

## Sesi D-1 — 2026-12-03
**Scope:** brief D-1: logika Process Map tanpa GUI (angka DFG PM4Py, slider Aktivitas & Path, DOT sendiri, `fmt_duration_auto`, `inspect_log.py --map`). GUI → D-2.

**Perubahan:**
- `CLAUDE.md` versi pemilik repo (§6 Process Map, bug `filter_df_keeping_spno_activities`).
- `analyzer/process_map.py` (baru): `activity_ranking`, `activities_k`, `compute_map` → `MapData` (cache per (revision, k)), `apply_paths` → `MapView`, `metric_value`, `render_map_dot`, `default_map_filename`. Persen = pecahan 0..1.
- `analyzer/formatting.py`: `fmt_duration_auto`. `scripts/inspect_log.py`: `--map [--map-metric] [--map-activities] [--map-paths]`; `--render` kini juga berlaku untuk `--map` (SVG + DOT).
- `tests/test_process_map.py` (baru), `tests/test_formatting.py`. Log sintetis tidak diubah.
- Di luar / beda dari rencana: (1) escape DOT: Graphviz memperlakukan backslash berbeda, jadi label ×2 dan tooltip ×4, `&` → `&amp;` (diuji sampai SVG); (2) label edge diberi 3 spasi karena garis tebal self-loop menutupi angka pertama ("1,0 hari" terbaca ",0 hari"); (3) `MapView` tidak menyimpan jumlah path peta penuh (usulan awal `paths_total_full`): pemanggil memakai `MapData` k = semua; (4) tidak ada penanganan khusus aktivitas bertipe campuran (normalisasi menjadikannya teks).
- **D-1 perbaikan layout:** peta Sepsis 100/100 terbaca terbalik (urutan deklarasi mengikuti ranking), sehingga node kini dideklarasikan menurut `layout_order` (DFS iteratif dari Start mengikuti edge paling sering; tanpa `weight`/`rank`/`constraint`; ID dan angka tidak berubah). BFS yang diminta semula diuji dan tidak cukup (ER Triage di baris 14 dari 15), sedangkan DFS menaruhnya di baris 3, dengan konsekuensi IV Liquid dan IV Antibiotics turun lebih bawah. 6 node teratas versi final: Sepsis 100/100 = Start, ER Registration, ER Triage, ER Sepsis Triage, Admission IC, LacticAcid (3156×1279 pt; sebelum 3517×1037); Path 20% = Start, ER Registration, ER Triage, ER Sepsis Triage, IV Liquid, IV Antibiotics (477×957 pt; sebelum 667×796). BPIC17 tidak diukur ulang (cache sudah dihapus).

**Hasil test:** `python -m pytest -q` → **719 passed**, 0 failed (576 lama + 143 baru).

**Pengukuran langkah 2** (skrip scratch di luar repo):
| | Sepsis | BPIC17 |
|---|---|---|
| Semua panggilan PM4Py, peta 100% | 0,05 s | 6,4 s (dfg 1,86; performance 1,88; edge case 1,92) |
| Per k pada aktivitas 0/25/50/75/100% | ≤ 0,10 s | 1,4 / 5,1 / 6,0 / 6,5 / 6,5 s |
| Render `dot` peta 100/100, TB · LR | 0,5 s · 2528×1184 pt / 1775×2500 pt | 0,8 s · 3053×1938 pt / 4040×2902 pt |
| Slider Path 0/25/50/100% (edge) | 8/31/60/115 | 6/45/91/178 |

Case tak terwakili (punya event di aktivitas yang dibuang) bila memakai `filter_dfg_on_activities_percentage`, dibanding case tanpa aktivitas tampil pada slider hibrida:
| Aktivitas | 0% | 25% | 50% | 75% | 100% |
|---|---|---|---|---|---|
| Sepsis: PM4Py / hibrida | 1.050 / 38 | 1.050 / 0 | 785 / 0 | 55 / 0 | 0 / 0 |
| BPIC17: PM4Py / hibrida | 31.509 / 9.639 | 31.509 / 0 | 31.467 / 0 | 5.617 / 0 | 0 / 0 |

- Layout final: **TB** (lebih terbaca saat Fit di viewer landscape).
- Timestamp kembar (1.006 case Sepsis): `discover_dfg` dan `keep_once_per_case=True` identik dengan pasangan menurut urutan log aktif.
- `discover_performance_dfg` menambah `start_timestamp`; `filter_df_keeping_spno_activities` terkonfirmasi tidak memfilter.

**Hasil di data asli** (kode final; angka sama dengan pengukuran scratch):
- Sepsis 100/100: 16 aktivitas, 115 edge, start 6 / end 14, 135 path (termasuk edge start/end). 3 edge teratas absolut: Leucocytes → CRP 1.778; CRP → Leucocytes 1.445; ER Registration → ER Triage 971.
- BPIC17 100/100 (fungsi `run_map` yang sama, atas cache hasil parse; file tidak di-parse ulang lewat CLI): 26 aktivitas, 178 edge, 191 path, start 1 / end 12; hitung 4,6 s, render 0,9 s. Aktivitas 50%: 14 aktivitas, 58 edge. Aktivitas 0%: 9.639 case tanpa aktivitas tampil. Path 25%: 45 edge, 50 path. Log aktif tidak berubah. Cache dihapus.

**Checklist uji CLI** (Command Prompt, folder repo, `venv\Scripts\activate`):
- Lakukan: `python -m pytest -v`. Cek: 719 passed (setelah D-2: lihat entri D-2).
- Lakukan: `python scripts\inspect_log.py data\sepsis_cases.xes.gz --map`. Cek: "16 dari 16 tampil"; "115 tampil dari 115"; "135 dari 135 path (termasuk edge start/end)"; case tanpa aktivitas tampil 0; Start 6 aktivitas (ER Registration 995 teratas), End 14 aktivitas; 3 edge teratas seperti di atas.
- Lakukan: tambah `--map-activities 50`. Cek: "9 dari 16 tampil"; 71 edge; 85 path; start 6 / end 8; Leucocytes → CRP 1.785 (naik dari 1.778 karena path digabung).
- Lakukan: `... --map --map-activities 0`. Cek: 1 aktivitas (Leucocytes), 1 edge (self-loop 2.371), 3 path, case tanpa aktivitas tampil 38.
- Lakukan: `... --map --map-paths 20`. Cek: "16 dari 16 tampil"; 31 edge; "38 dari 135 path"; start 1 / end 6. (diperbarui D-2: keep_all_activities=True)
- Lakukan: `... --map --map-paths 25`. Cek: 16 aktivitas; 37 edge; 45 path; start 1 / end 7. (diperbarui D-2: keep_all_activities=True)
- Lakukan: `... --map --map-metric median`. Cek: teratas Release E → Return ER 112,7 hari; Release C → Return ER 69,7 hari; Release A → Return ER 47,3 hari.
- Lakukan: `python scripts\inspect_log.py data\sepsis_cases.xes.gz --map --map-metric median --render %TEMP%\pm_map` lalu `start "" "%TEMP%\pm_map\sepsis_cases_map_median_a100_p100.svg"` (buka di browser). Cek: peta atas ke bawah dengan urutan atas Start → ER Registration → ER Triage → ER Sepsis Triage, Start/End dan edge-nya putus-putus tanpa durasi, label durasi gaya Indonesia, catatan "log satu timestamp per event → durasi aktivitas tidak tersedia" di bawah, tooltip node/edge muncul saat disorot.
- Lakukan: `python scripts\inspect_log.py data\sepsis_cases.xes.gz --map --render %TEMP%\pm_map` lalu `start "" "%TEMP%\pm_map\sepsis_cases_map_frequency_a100_p100.svg"`. Cek: urutan atas Start → ER Registration → ER Triage → ER Sepsis Triage, garis putus-putus untuk Start/End, tooltip muncul. Hapus folder `%TEMP%\pm_map`.
- Lakukan: `python scripts\inspect_log.py data\synthetic_edge_cases.xes --map`. Cek: 7 aktivitas, 13 edge, 18 path, start A_Create Application 11, end 4 aktivitas, edge teratas W_Assess potential fraud → W_Assess potential fraud 12.
- Lakukan: `... data\synthetic_edge_cases.xes --map --map-activities 0`. Cek: 1 aktivitas, case tanpa aktivitas tampil 7, 3 path.
- Lakukan: `git log 0c9cc90..HEAD --format=%B | findstr /i "Co-Authored Claude-Session Generated"`. Cek: tidak ada keluaran.

**Kendala / keputusan yang perlu didiskusikan:**
- Bahan D-2: BPIC17 butuh ±4–6,5 s per k (harus di background + cache per (revision, k)); "r path di peta penuh" butuh `MapData` k = semua (satu hitungan lagi bila belum di-cache); `activity_ranking` cukup sekali per revision.
- Bahan D-2: panggilan `dot` pertama bisa lambat (4,6 s teramati sekali, berikutnya 0,5 s).
- Bahan D-2: tooltip membuat SVG memakai `<a>`; render QtSvg offscreen sudah dicek (bentuk tetap tergambar), tooltip di `GraphViewer` belum dicek. Pada peta penuh teks kecil saat Fit, zoom tetap perlu.

**Langkah berikutnya:** D-2 (tab Map, slider, ekspor, README); lalu E.

## Sesi D-2 — 2026-12-03
**Scope:** brief D-2: tab Map di GUI (metrik, slider, ringkasan, ekspor), `keep_all_activities=True`, default Path, pengukuran, README.

**Perubahan:**
- `CLAUDE.md` versi pemilik repo. `analyzer/process_map.py`: `keep_all_activities=True`, `DEFAULT_PATHS_PCT = 30`, `write_map_image`.
- `gui/map_controller.py` (baru): cache per (revision, k) maks. 6 (peta penuh tidak dibuang), hitung & render di background tanpa `busy`, lazy, *latest wins*, tidak memulai job baru selama discovery.
- `gui/map_view.py` (baru): tab Map. `gui/graph_viewer.py`: `set_banner` ("Merender peta…" di atas gambar). `gui/main_window.py`: menu **Ekspor → Process Map**.
- `analyzer/model_export.py`: `_atomic_bytes` → `atomic_bytes` (publik); perilaku ekspor model tidak berubah, test lama pass.
- `scripts/measure_gui.py --map`, `tests/test_gui_map.py` (baru), README §3f.
- Beda dari rencana: *latest wins* memakai pembandingan setelan saat job selesai (satu job per jalur), bukan nomor permintaan; `gui/placeholder.py` tinggal `NO_LOG_TEXT` (kelas placeholder tidak terpakai lagi).

**Hasil test:** `python -m pytest -q` → **761 passed**, 0 failed (719 lama + 42 baru).

**Pengukuran default Path** (Aktivitas 100%; Fit = min(1060/w, 600/h)):
| | Path | Aktivitas | Edge | Path (n) | Ukuran pt | Fit |
|---|---|---|---|---|---|---|
| Sepsis | 10 / 20 / 30 / 100% | 16/16 | 22 / 31 / 43 / 115 | 29 / 38 / 51 / 135 | 661×998 / 775×998 / 895×1078 / 3147×1271 | 0,60 / 0,60 / 0,56 / 0,34 |
| BPIC17 | 10 / 20 / 30 / 100% | 26/26 | 42 / 46 / 59 / 178 | 44 / 50 / 65 / 191 | 1450×868 / 1670×949 / 1834×1054 / 3699×1754 | 0,69 / 0,63 / 0,57 / 0,29 |

Urutan atas Sepsis (semua posisi): Start → ER Registration → ER Triage → ER Sepsis Triage. BPIC17: Start → A_Create Application → A_Submitted → W_Handle leads.

**Fit nyata di viewer** (Sepsis, offscreen, Path 30% / 20%):
| Jendela | Viewport | Fit 30% | Fit 20% |
|---|---|---|---|
| 1366×768 | 1042×589 | 0,52 | 0,56 |
| 1366×705 (± maksimal di layar 768) | 1042×526 | 0,46 | 0,50 (0,499) |
| 1920×1080 / 1920×1017 | 1596×901 / 838 | 0,81 / 0,75 | 0,87 / 0,81 |

Aturan cadangan tidak terpicu → tetap 30. Kolom kiri tidak perlu scroll di keempat ukuran.

**Hasil di data asli** (`measure_gui.py --map`, offscreen 1366×768, laptop memakai baterai, CPU 1,3 GHz):
| | Sepsis | BPIC17 |
|---|---|---|
| Buka tab → peta pertama | 0,96 s | 25,3 s (hitung 19,7 + render 5,6) |
| Slider Aktivitas 100 → 50 | 0,87 s | 14,6 s (hitung 13,9) |
| Slider Path / ganti metrik | 0,77 / 0,74 s | 0,78 / 0,68 s |
| Jeda event loop maks | 217 ms | 1.043 ms (peta pertama), 332 ms (slider Aktivitas) |

Headless pada kondisi yang sama: hitung BPIC17 10,3–11,3 s (D-1: 4,6–6,5 s). Jadi sebagian besar selisih dari kondisi mesin, sisanya kira-kira dari jalur GUI (rebutan GIL; belum dibuktikan). Cache dihapus.

**Checklist uji manual GUI** (Command Prompt: `venv\Scripts\activate`, `python main.py`):
- Lakukan: impor `data\sepsis_cases.xes.gz`, **Gunakan mapping**, buka tab **Map**. Cek: Aktivitas 100%, Path 30%, Metrik "Frekuensi absolut"; "16 dari 16 aktivitas"; "51 dari 135 path (peta proyeksi, termasuk start/end)"; urutan atas Start → ER Registration → ER Triage; panah ER Registration → ER Triage 971.
- Lakukan: Metrik → **Durasi median**. Cek: banner "Merender peta…" lalu label durasi; ER Registration → ER Triage "7,9 menit", ER Triage → ER Sepsis Triage "25 detik".
- Lakukan: slider **Path** ke 100. Cek: "135 dari 135 path".
- Lakukan: Path kembali 30, **Aktivitas** 50 (geser lalu lepas). Cek: label "9 dari 16 aktivitas" ikut saat digeser; ringkasan "9 dari 16 aktivitas", "27 dari 85 path … · 135 path di peta penuh".
- Lakukan: ketik 0 di spinbox Aktivitas, Enter. Cek: "1 dari 16 aktivitas", "3 dari 3 path", "38 case tanpa aktivitas tampil".
- Lakukan: zoom/geser peta, pindah tab, kembali ke **Map**. Cek: peta, zoom, dan slider tidak berubah.
- Lakukan: Aktivitas 100. Tab Map terbuka → **Filter…** → **Tambah ▾** Attribute, kolom activity, mode Mandatory, nilai `Release A` → **Apply**. Cek: status menghitung lalu peta baru; "12 dari 12 aktivitas", "34 dari 104 path", "Log aktif: 671 case · 11.025 event"; slider tetap 100 / 30. Setelah itu **Reset semua** + Apply.
- Lakukan: **Ekspor PNG…** lalu **File → Ekspor → Process Map → SVG...**. Cek: nama default `sepsis_cases_map_<metrik>_a100_p30`, file terbuka (SVG di browser), isi sama dengan tampilan.
- Lakukan: buka **File → Ekspor → Process Map** sebelum tab Map pernah dibuka pada log baru. Cek: PNG/SVG nonaktif.
- Lakukan: impor `data\synthetic_edge_cases.xes`, tab **Discovery** → **Jalankan Alpha Miner**, tab **Evaluation** → **Evaluasi model**. Cek: Not Sound · fitness 0,6666 · precision 0,5250 · generalization 0,4960 · simplicity 0,8750.
- Lakukan (opsional, BPIC17): buka tab Map; saat "Menghitung peta…" klik tab lain, **Filter…**, tab Discovery. Cek: tombol Import, Filter…, dan discovery tetap aktif; peta muncul setelah selesai.
- Lakukan (opsional, BPIC17): jalankan **Jalankan Inductive Miner**, lalu saat berjalan buka tab Map dan geser Aktivitas. Cek: "Menunggu discovery selesai sebelum memproses peta…", peta diproses sesudahnya.
- Lakukan (BPIC17, atau Sepsis secepatnya setelah slider dilepas): tutup aplikasi saat "Menghitung peta…". Cek: tanpa dialog konfirmasi, jendela menunggu lalu tertutup tanpa traceback.
- Lakukan: `git log b933dc5..HEAD --format=%B | findstr /i "Co-Authored Claude-Session Generated"`. Cek: tidak ada keluaran.

**Kendala / keputusan yang perlu didiskusikan:**
- Pada Fit, teks peta Sepsis di layar 1366×768 kecil (±6 px); zoom tetap perlu.
- Job peta yang sudah berjalan saat discovery dimulai bisa menambah waktu discovery (ditulis di README).
- Pengukuran BPIC17 sebaiknya diulang dengan charger terpasang bila angkanya akan dilaporkan.
- README §4 Struktur folder belum menyebut modul Map (di luar scope; sesi E).

**Langkah berikutnya:** sesi E.

## Sesi E-1 — 2026-12-05
**Scope:** brief E-1: kosmetik terminal, versi 2.0.0, dependency + uji instalasi bersih, README ditulis ulang, `docs/dokumentasi_teknis.md`, `docs/revisi_tahap1.md`, cek `docs/interpretasi.md`, (Bagian B) bukti eksperimen `docs/eksperimen/` + tag `tahap2-final`. Tanpa fitur baru.

**Perubahan (Bagian A):**
- `c06f69e`: `CLAUDE.md` sesi E + draft `docs/interpretasi.md`, `docs/revisi_tahap1.md` (apa adanya dari pemilik repo).
- `analyzer/discovery.py`: hash WL lewat `wl_graph_hash` yang membungkam **hanya** `UserWarning` networkx "The hashes produced for directed graphs changed…" di sekitar panggilan hash (nilai sama; test tanda tangan lama tidak diubah).
- `main.py`: `PM4PY_SHOW_PROGRESS_BAR=False` dipasang sebelum import lain (sebelum PM4Py ter-import) → progress bar parse XES tidak muncul di terminal saat Import. Mekanisme D48 di `evaluation.py` tetap. `scripts/inspect_log.py` tidak diubah (masih menampilkan progress bar; alat pengembang, di luar brief).
- `analyzer.__version__ = "2.0.0"`; dua assert `2.0.0.dev0` di `tests/test_gui_close.py` diperbarui. `tests/test_terminal_quiet.py` (baru, 3 test).
- `requirements.txt` dipin (pm4py 2.7.23.15, PySide6 6.12.0, pandas 3.1.1, numpy 2.5.5, networkx 3.7, pytest 9.2.0); `requirements-lock.txt` dari venv bersih (32 baris, komentar Windows + Python 3.12.0).
- README ditulis ulang (9 bagian brief; alur demo Tahap 1, pemetaan soal → fungsi lama, dan definisi Tahap 1 yang usang dihapus; isi §3b lama dipertahankan sebagai §4). `docs/dokumentasi_teknis.md` (baru). `docs/revisi_tahap1.md`: ketiga bagian [ISI CLAUDE CODE] diisi, catatan kerangka di atas diganti satu kalimat sumber.
- `docs/interpretasi.md`: angka & struktur dicek, tidak ada yang berbeda (lihat bawah); tidak diubah.

**Hasil test:** `python -m pytest -q` → **764 passed** (761 lama + 3 baru).

**Uji instalasi bersih** (`git clone` lokal `8568add` ke `%TEMP%\pma_clean`, venv Python 3.12.0 baru): `pip install -r requirements.txt` **210 s**, tanpa error; `pytest -q` → 764 passed (223 s); `inspect_log.py data/synthetic_edge_cases.xes --discover inductive --evaluate` → **Sound**, 1,0000 / 0,7925 / 0,4823 / 0,6800; `measure_gui.py` log sintetis offscreen → Alpha & IM tampil, exit 0. Folder scratch dihapus.

**Hasil di data asli (cek `interpretasi.md`, `inspect_log.py --evaluate --timeout 120`):** Sepsis 1.050 case / 15.214 event / 846 varian. Alpha: 6 place, 16 transition (16 + 0), 34 arc, 6 tanpa arc masuk / 2 tanpa keluar, `start: 1` → `end: 1`; Not Sound, 0,2659 / 0,4426 / 0,9132 / 0,4783. IM: 39 place, 50 transition (16 + 34), 116 arc, `source: 1` → `sink: 1`; soundness N/A (timeout 120 s), 1,0000 / 0,2576 / 0,9025 / 0,6224 (precision 17,3 s). Semua sama dengan `interpretasi.md`.
Subset 500 (Case subset N = 500, skrip scratch dengan modul yang sama): 500 case / 7.090 event; Alpha Not Sound (`Input is ok.` → `Petri Net is a not a worflow net.`), 0,2113 / 0,3543 / 0,8706 / 0,5111; IM 41 place / 51 transition / 120 arc, soundness N/A (timeout 120 s), 1,0000 / 0,2819 / 0,8851 / 0,6216. Detail fitness log penuh: Alpha rata-rata trace 0,2940, 0% trace fit; IM 100%. Semua sama dengan `interpretasi.md`; placeholder soundness IM subset dibiarkan sampai run final.

**Perubahan (Bagian B, setelah run final GUI):**
- `docs/eksperimen/`: `sepsis_alpha.json/.svg`, `sepsis_inductive.json/.svg` (disalin dari folder run final pemilik repo, hanya ganti nama; JSON byte-identik). Validasi: `app.version` 2.0.0, PM4Py 2.7.23.15, `evaluation.complete = true`, `stopped_by_user = false`, tanpa path lokal (JSON & SVG). Nilai kelima metrik identik dengan `inspect_log.py` (Bagian A).
- **Beda dari brief (keputusan pemilik repo):** run final versi singkat, hanya Sepsis penuh Alpha & IM (JSON + SVG), tanpa stopwatch. Subset 500 (Alpha & IM) dan IM sintetis tidak diekspor dari GUI; angkanya dari `inspect_log.py` (subset lewat `--filters` file sementara di luar repo, sudah dihapus) dan ditulis terbuka sebagai "sumber = inspect_log" di `hasil_metrik.md`. Waktu "nilai ke-4 tampil" diganti jumlah `seconds` keempat metrik dari JSON (±23,3 s).
- `docs/eksperimen/hasil_metrik.md` (baru): sumber angka, konfigurasi bersama (mesin: i5-1235U, RAM 16 GB; kondisi daya tidak dicatat), per run (struktur, marking, 5 metrik + waktu, detail fitness, diagnostik), catatan waktu.
- `docs/interpretasi.md`: hanya placeholder subset IM diisi (Soundness N/A timeout + satu kalimat). Angka lain sudah sama dengan JSON.

**Hasil di data asli (Bagian B):** GUI Sepsis penuh: Alpha evaluasi 7,0 s dinding; IM 146,4 s dinding (precision 21,30 s di GUI vs 17,29 s headless). Subset 500 via `inspect_log`: Alpha 7 place / 16 transition / 34 arc, Not Sound, 0,2113 / 0,3543 / 0,8706 / 0,5111; IM 41 / 51 (16 + 35) / 120, N/A timeout, 1,0000 / 0,2819 / 0,8851 / 0,6216. Sintetis IM: Sound, 1,0000 / 0,7925 / 0,4823 / 0,6800.

**Kendala / keputusan yang perlu didiskusikan:**
- Menu "Tentang" di brief bernama **Help → About** di aplikasi.
- Bukti subset 500 dan sintetis tidak berupa JSON GUI (lihat di atas); bila dibutuhkan untuk laporan, bisa diekspor dari GUI kapan saja (perubahan dokumen saja, boleh setelah freeze).

**Langkah berikutnya:** tag `tahap2-final` dibuat di akhir sesi ini; setelahnya freeze kode (CLAUDE.md §5.9).

## Sesi F-1 — 16 Des 2026
**Scope:** UAS: G1 Heuristics Miner (algoritma ketiga), G2 Riwayat run + tab Perbandingan.

**Perubahan:**
- `analyzer/discovery.py`: `heuristics` → `pm4py.discover_petri_net_heuristics` tanpa parameter; urutan Alpha · Heuristics · Inductive. Teks parameter menampilkan nilai default PM4Py yang dibaca dari `inspect.signature` (gagal dibaca → `default`). Ringkasan run JSON menambah `run.pm4py_defaults` (hanya Heuristics).
- `gui/discovery_view.py`: teks parameter pindah ke bawah tombol (kolom kiri tidak sempit).
- `analyzer/run_history.py` (baru): riwayat run di memori, tabel perbandingan, ekspor CSV (`utf-8-sig`, nilai mentah).
- `gui/comparison_view.py` (baru) + `session.py`, `evaluation_controller.py`, `main_window.py`: tab **Perbandingan**; evaluasi dicocokkan lewat nomor run; hasil yang dibuang tidak masuk riwayat. Perilaku model/evaluasi aktif tidak berubah.
- `inspect_log --discover heuristics`, `measure_gui --alg heuristics`. Satu test lama yang memakai "heuristics" sebagai nama algoritma tak dikenal diganti contohnya.

**Hasil test:** `python -m pytest -q` → **790 passed** (764 lama + 26 baru), `test_recipes.py` lolos.

**Hasil di data asli (`inspect_log.py`):**
- Log A (13.087 case, 60.849 event), Heuristics: 12 place, 18 transition (10 + 8 silent), 39 arc, `source0: 1` → `sink0: 1`, Not Sound, sama dengan audit F-0. Tanda tangan identik di dua proses terpisah.
- Sepsis: Alpha 6/16/34 dan IM 39/50/116; metrik sama dengan `docs/eksperimen/hasil_metrik.md` (soundness IM N/A, diuji dengan batas 40 s).

**Checklist uji manual GUI:**
1. Lakukan: **File → Buka file XES...** → `%TEMP%\f0\BPIC2012_A.xes` → **Gunakan mapping**. Buka tab **Perbandingan**. Cek: "Belum ada run. Jalankan discovery di tab Discovery."; ketiga tombol bawah nonaktif.
2. Lakukan: tab **Discovery**. Cek: tiga tombol urut **Jalankan Alpha Miner**, **Jalankan Heuristics Miner**, **Jalankan Inductive Miner**; teks Heuristics `default (dependency_threshold = 0.5, and_threshold = 0.65, loop_two_threshold = 0.5)` terbaca utuh.
3. Lakukan: jalankan tiap algoritma, lalu setiap kali tab **Evaluation** → **Evaluasi model** sampai selesai. Buka tab **Perbandingan**. Cek: tiga kolom "#1 Alpha Miner", "#2 Heuristics Miner", "#3 Inductive Miner", tanpa peringatan:

| Baris | Alpha | Heuristics | Inductive |
|---|---|---|---|
| Place / Arc | 12 / 41 | 12 / 39 | 13 / 36 |
| Transition berlabel / silent | 10 / 0 | 10 / 8 | 10 / 6 |
| Soundness | Not Sound | Not Sound | Sound |
| Fitness | 0,7033 | 0,8896 | 1,0000 |
| Precision | 1,0000 | 1,0000 | 0,6346 |
| Generalization | 0,9849 | 0,8880 | 0,9763 |
| Simplicity | 0,3667 | 0,6250 | 0,6744 |

4. Lakukan: **Jalankan Heuristics Miner** dua kali berturut-turut. Cek: dua kolom Heuristics baru dengan Place, Transition, Arc, dan marking identik (bukti determinisme); kolom barunya "belum dievaluasi".
5. Lakukan: **Filter…** → tambah **Case subset** 500 → **Apply**. Cek: tab Discovery "Model dihapus…", kolom Perbandingan tetap ada. Lakukan: jalankan Alpha. Cek: kolom baru 500 case dan peringatan "Run memakai log/filter berbeda — bandingkan dengan hati-hati."
6. Lakukan: klik judul kolom run filter tadi → **Hapus run terpilih**. Cek: kolom hilang, peringatan hilang.
7. Lakukan: **Ekspor CSV…**, buka di Excel. Cek: baris = parameter, kolom = `run_n`; metrik bertitik desimal (Excel locale Indonesia: pakai Data → From Text/CSV, pemisah koma).
8. Lakukan: selama evaluasi berjalan, buka tab **Perbandingan**. Cek: tab bisa dibuka, tiga tombol nonaktif.
9. Lakukan: **Kosongkan riwayat** → **No**, lalu ulangi → **Yes**. Cek: No tidak menghapus; Yes menampilkan pesan kosong dan model aktif tetap ada.
10. Regresi Sepsis: buka `data\sepsis_cases.xes.gz`, jalankan Alpha dan Inductive + evaluasi. Cek: Alpha 6 place / 16 transition / 34 arc, Not Sound, 0,2659 / 0,4426 / 0,9132 / 0,4783; IM 39 / 50 / 116, soundness N/A (batas 120 detik), 1,0000 / 0,2576 / 0,9025 / 0,6224.

**Kendala / keputusan yang perlu didiskusikan:**
- Riwayat hanya di memori (hilang saat app ditutup); ekspor CSV sebelum menutup bila perlu.
- `%TEMP%\f0\BPIC2012_A.xes` berada di folder sementara Windows; salin ke tempat aman sebelum rekam video.
- Tampilan tab Perbandingan belum dicek dengan mata (render offscreen tanpa font).

**Langkah berikutnya:** F-2 (filter Attribute rentang, tab Event log, versi `2.1.0`, README).

## Sesi F-2 — 16 Des 2026
**Scope:** UAS: G3 filter **Attribute rentang**, G4 tab **Event log**, versi `2.1.0`, README.

**Perubahan:**
- `analyzer/filters.py`: `AttributeRangeFilter` (`attribute_range`; keep selected [level event] / mandatory / forbidden [level case]; `min`/`max` angka atau `null`, inklusif). Konversi lewat `pd.factorize` + `pd.to_numeric(errors="coerce")` atas nilai unik (string angka ikut); boolean/datetime/inf = tidak numerik; kosong = di luar rentang. `numeric_column_ranges(df)` → kolom yang memenuhi syarat + min/max (cek cepat 200 nilai pertama untuk kolom teks). Tanpa PM4Py (tidak ada filter rentang yang menerima string angka); pembanding di test = oracle loop.
- `gui/filter_dialog.py`: `AttributeRangeEditor` (Kolom dengan placeholder "(pilih kolom)", Mode + level, Minimum/Maksimum + centang **Tanpa batas**, "Rentang di log: a – b"). Desimal spinbox: kolom bulat → 0, lainnya 4, ditambah desimal batas yang dimuat; range spinbox ±max(1e12, 10 × |nilai|), jadi 99.999 atau 123.456.789 tidak terpotong. Memilih kolom mengisi batas dengan rentang log kolom itu.
- `gui/log_profile_store.py`: parameter `compute` (di luar rencana, minimal): instans kedua di `MainWindow` menghitung `numeric_column_ranges` di background, cache per log ternormalisasi.
- `gui/event_log_view.py` (baru) + `main_window.py`: tab **Event log** setelah Cases. **Beda dari CLAUDE.md §6 (yang menyebut `FrameTableModel`)**: model khusus `EventLogModel`, karena `FrameTableModel` mengubah setiap sel jadi array object dan mengurutkan di main thread (berat di BPIC17). Model baru menyimpan array NumPy asli, format sel lazy (helper `_cell_text` yang sama dengan Cases), sort = permutasi di background (kolom teks lewat kode `factorize(sort=True)`, hasilnya identik dengan `sort_values` mergesort; diuji). Lazy, cache per revision, tabel lama dilepas saat log aktif berubah, hasil revision lama dibuang. Tidak memakai `busy`; job ikut ditunggu saat aplikasi ditutup.
- `scripts/measure_gui.py --eventlog` (memori lewat `K32GetProcessMemoryInfo`). `analyzer.__version__ = "2.1.0"`. README: bagian "Fitur tambahan UAS (2.1.0)", tab, tabel filter, 3.5a Event log, 3.8 Perbandingan, struktur folder (README belum memuat tambahan F-1, jadi sekalian dilengkapi).

**Hasil test:** `python -m pytest -q` → **849 passed** (790 lama + 59 baru: 35 logika rentang, 13 editor, 11 Event log); `test_recipes.py` lolos.

**Hasil di data asli:**
- BPIC12 (`inspect_log --filters`, JSON scratch): kolom numerik `case:AMOUNT_REQ` (0 – 99.999) dan `org:resource` (112 – 11.339). Mandatory [10.000; 20.000] → **4.370 case / 97.740 event**, sama dengan oracle pandas. Case tepat di batas: 1.399 (= 10.000) dan 621 (= 20.000), **semuanya lolos**. Batas satu sisi ≥ 10.000 → 6.847 / 160.987; ≤ 20.000 → 10.610 / 198.953; forbidden → 8.717 / 164.460. Filter nilai persis `10000` (int) → 0 case (tetap).
- Sepsis: kolom numerik `Age`, `Leucocytes`, `CRP`, `LacticAcid`. `Age` [70; 90]: keep selected 678 case / 678 event, mandatory 678 / 10.243, forbidden 372 / 4.971. `CRP` ≥ 100: keep 589 / 1.507, mandatory 589 / 10.566 (catatan: 12.091 event kosong, 103 case tanpa nilai).
- Event log (`measure_gui --eventlog`, offscreen): BPIC12 262.200 baris tampil 0,16 s, sort 0,07–0,43 s. **BPIC17** 1.202.267 × 20 kolom tampil **0,62 s** (bangun 0,38 s), memori **+47 MB**; sort Case ID 0,27/0,63 s, Timestamp 0,16 s, Activity 1,7 s, OfferID 0,4 s; jeda event loop maks 0,68 s (tidak pernah > 1 s); scroll bawah + atas 62 ms. **Tanpa batas baris.** `numeric_column_ranges` BPIC17 0,30 s; filter rentang 0,3–0,5 s. Cache parse di scratch sudah dihapus.

**Checklist uji manual GUI:**
1. Lakukan: buka `data\BPI_Challenge_2012.xes.gz` → **Gunakan mapping** → **Filter…** → **Tambah ▾** → **Attribute rentang**. Cek: item `⚠ 1. Attribute rentang keep selected · (kolom belum dipilih) ∈ [tanpa batas; tanpa batas] [level event]`, **Apply** nonaktif, Kolom berisi "(pilih kolom)", `org:resource`, `case:AMOUNT_REQ`.
2. Lakukan: Kolom `case:AMOUNT_REQ`. Cek: "Rentang di log: 0 – 99.999", Minimum 0, Maksimum 99.999 (tanpa desimal, tidak terpotong).
3. Lakukan: Mode **Mandatory [level case]**, Minimum 10000, Maksimum 20000 → **Apply**. Cek bar filter: `Attribute rentang mandatory · case:AMOUNT_REQ ∈ [10.000; 20.000] [level case]`, **4.370 dari 13.087 case (33,39%) · 97.740 event**.
4. Lakukan: **Filter…** → centang **Tanpa batas** di Maksimum → **Apply**. Cek: `∈ [10.000; tanpa batas]`, 6.847 case · 160.987 event.
5. Lakukan: **Filter…** → hapus centang, Minimum 20000, Maksimum 10000. Cek: item bertanda ⚠, "Minimum lebih besar dari maksimum.", **Apply** nonaktif. **Batal** → bar filter tetap seperti langkah 4.
6. Lakukan: **File → Filter stack → Simpan...** lalu **Reset semua** + **Apply**, lalu **Muat...** file tadi. Cek: dialog terbuka dengan filter yang sama (belum diterapkan); **Apply** → angka langkah 4.
7. Lakukan: buka `data\sepsis_cases.xes.gz` → **Filter…** → Attribute rentang, Kolom `Age` (rentang 20 – 90), Minimum 70, Maksimum 90, **Keep selected** → **Apply**. Cek: 678 case · 678 event; catatan "14.164 event bernilai kosong pada Age (dianggap di luar rentang)." di dialog. Ganti ke **Mandatory** → **Apply**. Cek: 678 case · 10.243 event.
8. Lakukan: Sepsis, `CRP` Minimum 100, Maksimum **Tanpa batas**, Mandatory. Cek: 589 case · 10.566 event; catatan menyebut 103 case tanpa nilai.
9. Lakukan: buka tab **Event log** (Sepsis tanpa filter). Cek: "Menyiapkan tabel…" sebentar, lalu "Event log · 15.214 event · 1.050 case", kolom `#`, Case ID, Activity, Timestamp (UTC), Resource (bila dipetakan), lalu atribut lain; catatan "Timestamp ditampilkan dalam UTC".
10. Lakukan: terapkan filter langkah 7 (keep selected), kembali ke **Event log**. Cek: 678 event · 678 case. Ganti filter dengan **Case subset** N = 10 → **Apply**. Cek: 10 case.
11. Lakukan: klik judul **Activity**, lalu klik lagi; klik **Timestamp (UTC)**; klik **#**. Cek: urutan berubah (naik/turun), kolom `#` mengembalikan urutan log aktif; GUI tidak membeku.
12. Lakukan: Attribute mandatory `concept:name` dengan nilai yang tidak ada di log (mis. hanya "(kosong)") → **Apply** → tab **Event log**. Cek: pesan "Log aktif berisi 0 case…", "0 event · 0 case".
13. Lakukan: **Ekspor CSV log aktif…** di tab Event log. Cek: file CSV sama dengan **File → Ekspor → Log aktif (CSV)...**.
14. Lakukan: BPIC12 penuh → tab **Event log** → sort beberapa kolom. Cek: tampil < 1 detik, sort < 1 detik.
15. Regresi: `python -m pytest -q tests\test_recipes.py` lolos; alur F-1 (checklist F-1 langkah 3, tab **Perbandingan**) tetap; **Help → About** menampilkan 2.1.0.

**Kendala / keputusan yang perlu didiskusikan:**
- Event log memakai model khusus, bukan `FrameTableModel` seperti tertulis di CLAUDE.md §6 (alasan dan angka di atas). Perlu diselaraskan di CLAUDE.md oleh pemilik repo bila disetujui.
- `org:resource` BPIC12 ikut terdaftar sebagai kolom numerik (konsisten dengan aturan general, sesuai arahan).
- Sort kolom teks di BPIC17 masih menahan GIL sampai ±0,7 s (Activity); tidak ada jeda > 1 s.
- Tampilan editor dan tab baru belum dicek dengan mata (render offscreen).

**Uji manual:** checklist F-2 lolos semua (pemilik repo, 16 Des 2026). CLAUDE.md §6 Event log diselaraskan (model tabel khusus).

**Langkah berikutnya:** tag `uas-final` (versi 2.1.0); setelahnya kode beku (CLAUDE.md §5.9).

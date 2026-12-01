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

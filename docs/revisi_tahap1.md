# Catatan Revisi Tahap 1

> Kerangka dari sesi diskusi. Bagian bertanda **[ISI CLAUDE CODE]** diisi Claude Code dari repo (riwayat git, `tahap1-final`, test, `docs/progress.md`). Bagian lain boleh dikoreksi bila ada fakta yang keliru (laporkan di `docs/progress.md`).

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

[ISI CLAUDE CODE] Tabel "sebelum (`tahap1-final`) → sesudah": halaman/menu/modul lama → penggantinya (mis. halaman Overview → Statistics Global; Case Explorer → Cases; menu soal → filter stack; loader lama → `loader.py` + `mapping.py`; `exercises.py` → `filters.py`; mode `--cli` → dihapus, skrip dev `scripts/inspect_log.py`). Sebut juga fitur baru: panel mapping kolom, ekspor CSV/XES, Simpan/Muat filter stack, Process Map, nama app `ProcessMiningAnalyzer`.

### 2.3 General-purpose
- Impor XES apa pun lewat pemilih berkas, dengan **panel mapping kolom** (case ID, activity, timestamp wajib; resource opsional) yang terisi otomatis dari atribut standar XES.
- Tidak ada nama file, nama aktivitas, atau nilai hasil yang ditanam di kode. Resep soal Tahap 1 disimpan sebagai file JSON di `docs/resep/` hanya untuk dokumentasi dan skrip verifikasi, dan **tidak dimuat otomatis** oleh aplikasi.
- Log yang sama-sama dibuka lewat Import biasa: BPIC17, Sepsis, dan log sintetis untuk pengujian.

## 3. Bukti uji ulang

### 3.1 Angka Tahap 1 dengan filter generik (BPIC17)

[ISI CLAUDE CODE] Tabel 7 soal: soal · resep filter (bahasa sederhana + nama file di `docs/resep/`) · target Tahap 1 · hasil filter generik · himpunan case ID identik dengan `tahap1-final` (ya/tidak). Sumber: CLAUDE.md §8, Konteks §5, `docs/progress.md` (A2a-1, A2a-2).

Catatan perbedaan: nilai dicocokkan persis (case-sensitive), dan soal 11.15/11.18 memakai *keep selected* `lifecycle:transition = complete` lebih dulu. Hasilnya sama dengan Tahap 1 (13 dan 3 case).

### 3.2 Pengujian otomatis
[ISI CLAUDE CODE] `tests/test_recipes.py` (resep diterapkan ke log sintetis, himpunan case ID + durasi dikunci), jumlah test total saat versi 2.0.0, dan cara menjalankan (`python -m pytest`).

### 3.3 Uji manual
Uji akhir aplikasi dilakukan 5 Des 2026 di laptop pengembang (Windows): log sintetis, Sepsis (Map, discovery, evaluasi, subset 500 case), dan BPIC17 (impor, Map, soal 11.7 C → 17.228 case / 18,13 hari, soal 11.18 lewat Muat resep → 3 case). Semua sesuai target. Rincian uji per sesi ada di `docs/progress.md`.
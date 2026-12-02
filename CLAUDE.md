# CLAUDE.md — ProcessMiningAnalyzer

Panduan untuk Claude Code di repo ini. Baca seluruhnya sebelum mengerjakan apa pun.
Bahasa komunikasi: Bahasa Indonesia santai, istilah teknis tetap Bahasa Inggris.

## 1. Tentang proyek
Aplikasi desktop process mining (Python + PM4Py + PySide6) untuk tugas kelompok mata kuliah Penambangan Data (UNDIP).
- **Tahap 1 (selesai, tag `tahap1-final`)**: analisis event log BPIC17, menjawab Exercise Bab 11 buku *Fundamentals of BPM* (Dumas dkk.).
- **Tahap 2 (sedang dikerjakan)**: process discovery (Alpha Miner & Inductive Miner) dan evaluasi kualitas model pada **Sepsis Cases Event Log** (Exercise 11.10), sekaligus merevisi Tahap 1.
- Arah akhir: tool process mining **general-purpose** yang meniru pola kerja **Fluxicon Disco**: Import → Filter → Map / Statistics / Cases, ditambah Discovery (Petri net) dan Evaluation.

## 2. Aturan keras (jangan dilanggar)
1. **Tidak ada hard-code** nilai hasil, nama file, atau nama aktivitas di fitur umum. Semua hasil dihitung dari log yang dimuat lewat GUI.
2. **Tidak ada menu/halaman per soal atau per jawaban** (masukan dosen). Soal Tahap 1 dijawab lewat kombinasi filter generik. Jangan membuat **preset filter bawaan per soal** di aplikasi (tombol, menu, daftar resep bawaan, folder default ke `docs/resep/`, atau file resep yang dimuat otomatis). File resep di `docs/resep/` hanya untuk skrip verifikasi dan dokumentasi. **Simpan/Muat filter stack generik** (file dipilih user, seperti Recipes di Disco) diizinkan.
3. Semua fitur harus bisa dijalankan dari **satu aplikasi GUI terintegrasi**. Logika boleh di modul tanpa GUI, tapi harus dipanggil dari GUI. Tidak ada mode CLI di aplikasi; skrip di `scripts/` hanya alat pengembang untuk verifikasi.
4. Discovery, soundness, dan metrik **wajib memakai fungsi PM4Py** dengan parameter default. Jangan mengimplementasikan algoritma atau rumus sendiri, jangan melakukan tuning, dan jangan memodifikasi/menyederhanakan model hasil discovery.
5. Metrik yang gagal ditampilkan sebagai **N/A + penyebab**, bukan 0. Hasil kosong karena aktivitas, atribut, atau nilai tidak ada di log juga harus dijelaskan lewat pesan informatif, jangan diam-diam ditampilkan sebagai 0. Data yang dibuang (mis. baris dengan nilai wajib kosong) harus dilaporkan jumlahnya.
6. `pm4py.check_soundness` bisa mengembalikan tuple `(bool, diagnostik)`. Ambil status Boolean-nya secara eksplisit, jangan mengevaluasi tuple sebagai True.
7. **Jangan tampilkan hasil lama seolah hasil baru.** Discovery baru mengosongkan hasil evaluasi lama. **Log aktif berubah (Apply filter, mapping/log baru) → model dan hasil evaluasi dikosongkan, dengan pesan informatif.** Run discovery baru mengosongkan model lama **di awal** run (run gagal tidak menyisakan model lama). Hasil hitungan background yang selesai setelah log aktif berubah (revision berbeda) dibuang, bukan ditampilkan. Kegagalan menampilkan pesan informatif.
8. Kedua algoritma dan semua metrik memakai **log aktif yang sama** (log setelah filter stack). Event selalu di-stable-sort per timestamp. **Fungsi PM4Py tidak boleh mengubah log aktif**: beberapa fungsi PM4Py menambah kolom ke DataFrame yang dioper (mis. `discover_petri_net_alpha` dan `discover_dfg` menambah `start_timestamp`), jadi PM4Py selalu menerima proyeksi kolom standar dari log aktif, bukan log aktif itu sendiri.
9. Proses berat dijalankan di background thread (pola `QThreadPool` dari Tahap 1). GUI tidak boleh freeze. Tabel besar memakai model (`QAbstractTableModel` + `QTableView`), bukan `QTableWidget`.

## 3. Aturan git
- **Jangan menambahkan atribusi Claude** dalam bentuk apa pun: tanpa trailer `Co-Authored-By: Claude`, tanpa trailer `Claude-Session:`, tanpa "Generated with Claude Code" di commit atau PR. Commit atas nama pemilik repo (pakai `git config` yang ada, jangan diubah). Sebelum commit, periksa pesan commit-nya; kalau tooling menambahkan trailer seperti itu, hapus sebelum commit.
- Pesan commit singkat, deskriptif, dalam Bahasa Indonesia atau Inggris (konsisten per sesi).
- **Jangan commit dataset** (`.xes`, `.xes.gz` asli di `data/`, termasuk hasil ekspor XES dan file cache) maupun hasil ekspor model (PNG/SVG/PNML/JSON uji). Pengecualian: log sintetis untuk test/demo (`data/synthetic_edge_cases.xes`).
- Jangan push tanpa diminta. Jangan force-push.

## 4. Lingkungan
- Windows, Python 3.12.0, venv di `venv\`, terminal pengguna **Command Prompt** (bukan PowerShell).
- Versi terverifikasi (1 Des 2026): PM4Py 2.7.23.15, PySide6 6.12.0, pandas 3.1.1, Graphviz 16.1.2.
- Graphviz terpasang di sistem (dibutuhkan PM4Py untuk render). Kalau `dot` tidak ditemukan, laporkan, jangan diakali.
- Dataset asli ada di `data/` (tidak di-commit):
  - BPIC17: `data/BPI Challenge 2017.xes.gz`, ±1,2 juta event, parse ±45–90 detik, memori puncak ±2 GB. Header berisi ±131 ribu elemen `meta_*` sebelum `<trace>` pertama.
  - Sepsis: `data/sepsis_cases.xes(.gz)`, 1.050 case, 15.214 event, 16 aktivitas, lifecycle hanya `complete`. **Tidak ada `org:resource`**, hanya `org:group`. 96% case punya event dengan timestamp sama (urutan mengikuti file). Atribut seperti `Diagnose`, `Age`, `CRP` adalah atribut event (umumnya hanya di event pertama), bukan `case:*`. Nilai `?` di `org:group` adalah nilai asli.
- Test: `python -m pytest -v`. Test GUI memakai Qt offscreen (`QT_QPA_PLATFORM=offscreen`), tanpa sleep/timing tetap.
- Verifikasi headless di data asli: `python scripts/inspect_log.py <path> [opsi mapping] [--filters FILE] [--stats] [--export DIR] [--export-xes FILE] [--discover {alpha,inductive} [--render DIR]]` (memanggil modul `analyzer/` yang sama dengan GUI). `--filters` menerapkan filter stack dari file JSON memakai kode filter yang sama dengan GUI. Claude Code tidak bisa mengoperasikan GUI, jadi pemeriksaan GUI ditulis sebagai checklist manual untuk pemilik repo (ditambah pengukuran offscreen).

## 5. Cara kerja per sesi
1. Setiap sesi punya **brief** dari pemilik repo. Kerjakan hanya scope di brief itu.
2. **Jelaskan rencana dulu** (file yang diubah/dibuat, pendekatan, risiko), lalu **tunggu persetujuan** sebelum menulis kode.
3. Jalankan test setelah perubahan. Jalankan juga `scripts/inspect_log.py` di data asli kalau relevan.
4. Akhir sesi: tambahkan entri di `docs/progress.md` dengan format di bawah.
5. Kalau menemukan konflik antara brief dan aturan di file ini, berhenti dan tanyakan.
6. **Jangan mengedit `CLAUDE.md` sendiri.** File ini milik pemilik repo (disalin dari dokumen diskusi). Kalau isinya tampak kurang atau berbeda dari yang disebut brief/balasan persetujuan, berhenti dan tanyakan.
7. Perubahan di luar rencana boleh bila beralasan, diuji, dan dilaporkan terbuka di `docs/progress.md`.
8. **Efisiensi verifikasi** (sesi panjang memicu auto compact):
   - Iterasi pakai log sintetis, fixture, dan Sepsis. **BPIC17 hanya untuk verifikasi akhir.**
   - Parse BPIC17 **sekali per sesi**: simpan hasil parse/normalisasi ke cache (mis. parquet/pickle) di folder scratch **di luar repo**, lalu skrip verifikasi membaca cache itu. Hapus cache di akhir sesi.
   - Gabungkan beberapa pemeriksaan dalam satu proses; jangan mengulang benchmark tanpa alasan.
   - Batasi output perintah (ringkasan, bukan dump tabel/log panjang) supaya konteks tidak cepat penuh. Kalau terjadi auto compact, baca ulang `CLAUDE.md` dan brief sebelum melanjutkan.

Format entri `docs/progress.md` (ringkas, maksimal ±40 baris di luar checklist):
```
## Sesi <kode> — <tanggal>
**Scope:** ...
**Perubahan:** (file utama + ringkasan)
**Hasil test:** (jumlah pass/fail)
**Hasil di data asli:** (angka penting: case/event, waktu, nilai metrik, dll.)
**Checklist uji manual GUI:** (per langkah: "Lakukan: …" lalu "Cek: …" dengan nilai yang diharapkan; sebut nama tombol/label persis seperti di layar)
**Kendala / keputusan yang perlu didiskusikan:** ...
**Langkah berikutnya:** ...
```

## 6. Keputusan desain (final)
- **Nama**: repo & judul app `ProcessMiningAnalyzer`.
- **Navigasi utama**: Import · Map · Statistics · Cases · Discovery · Evaluation. **Bar filter** selalu tampil (isi filter stack + "X dari Y case (Z%), N event").
- **Log session**: satu objek state pusat menyimpan log mentah hasil parse, mapping, log ternormalisasi, filter stack, dan log aktif; memberi tahu GUI setiap kali log aktif berubah (`revision` naik). Semua view membaca log aktif dari sini.
- **Import (F08)**: pilih file `.xes`/`.xes.gz` dari GUI (log sintetis juga dibuka lewat jalur ini). Panel mapping **selalu tampil** (berbeda dari Disco yang mengimpor XES langsung; disengaja agar resource bisa dipetakan), dengan preview baris, terisi otomatis dari atribut standar XES (`case:concept:name`, `concept:name`, `time:timestamp`, `org:resource`) dan bisa diubah via dropdown. **Header preview memakai nama kolom asli**, dengan penanda peran bila dipetakan (mis. `concept:name (Activity)`); kolom yang tidak dipetakan tidak diberi label peran. Tombol terapkan nonaktif sampai kolom wajib terisi, dengan keterangan apa yang kurang. Loader menormalisasi ke nama kolom standar tanpa menghilangkan atribut asli. Case ID, activity, dan timestamp wajib. **Resource opsional**: kalau `org:resource` tidak ada, biarkan kosong (jangan diam-diam memakai atribut lain), user boleh memetakan atribut lain (mis. `org:group`) secara manual, dan fitur yang butuh resource menampilkan pesan informatif bila kosong. Tampilkan ringkasan (case, event, aktivitas, atribut, rentang waktu, dan **atribut log** dari `RawLog.log_attributes` bila ada, mis. `pma:source` dan `pma:filter_stack`) dan pesan error yang jelas untuk file invalid. Impor gagal tidak merusak log yang sedang aktif.
- **Log aktif**: hasil filter stack atas log ternormalisasi. Dipakai oleh semua tampilan, discovery, dan evaluasi. Semua statistik (termasuk durasi case) dihitung dari event yang ada di log aktif (seperti Disco).
- **Format angka di UI**: gaya Indonesia lewat satu helper (pemisah ribuan titik, desimal koma: `1.050`, `2,86%`, `21,90 hari`). Durasi dalam **hari, 2 desimal** (definisi Tahap 1). Timestamp `YYYY-MM-DD HH:MM:SS` berlabel UTC. Ekspor CSV/XES/JSON **tidak** memakai format ini.
- **Ekspor CSV**: koma sebagai pemisah, titik desimal, encoding UTF-8 dengan BOM (`utf-8-sig`), timestamp ISO 8601 UTC, tanpa pemisah ribuan, hanya kolom `user_columns()` (tanpa kolom bantu). Tiga jenis: daftar case, daftar varian, log aktif. Saat log aktif 0 case: tampilkan pesan, jangan menulis file.
- **Ekspor XES** (**File → Ekspor → Log aktif (XES)…**, `.xes` atau `.xes.gz`, default `.xes.gz`): penulis sendiri `analyzer/xes_export.py` (stream, bukan `pm4py.write_xes`; dibaca kembali dengan `pm4py.read_xes`). Log aktif dengan kolom `user_columns()` (tanpa kolom bantu). **Deterministik**: log aktif yang sama → file byte-identik (urutan case & event = log aktif, atribut terurut nama, gzip tanpa nama file/mtime). Atribut log `pma:filter_stack` (JSON filter stack) dan `pma:source` (nama file asal, tanpa path). Atribut log asli (mis. `meta_*` BPIC17) tidak dibawa. Nilai kosong tidak ditulis; kolom int dengan nilai kosong kembali sebagai float saat diimpor (perilaku PM4Py). Round-trip: ekspor → impor lewat jalur biasa → case/event/varian/case ID sama. Berjalan di background. Log 0 case → pesan, tanpa file.
- **Filter (ala Disco)**, mode inti saja (implementasi: `analyzer/filters.py`; acuan semantik: Disco, bab "Filtering"):
  - Attribute: keep selected / mandatory / forbidden; untuk activity, resource, atau atribut apa pun (kecuali timestamp, yang ditangani Timeframe). Nilai kosong bisa dipilih sebagai "(kosong)".
  - Follower: hanya atas **aktivitas** (seperti Disco); eventually / directly / never eventually / never directly; aktivitas referensi dan follower boleh sama (dua event berbeda, i < j). Syarat atribut opsional pada kolom apa pun **kecuali case ID & timestamp**: nilai pada pasangan event harus **sama** atau **beda** ("4-eyes"). **Pasangan yang salah satu nilainya kosong diabaikan** (tidak memenuhi "sama" maupun "beda"). Mode *never* = negasi dari mode biasa dengan syarat yang sama.
  - Endpoints: discard cases (start/end values) pada **kolom apa pun kecuali timestamp, default activity**. "Semua nilai" pada satu sisi = tanpa syarat di sisi itu.
  - Timeframe: **contained** (case seluruhnya di dalam rentang), **intersecting** (rentang case [event pertama, event terakhir] beririsan dengan rentang filter), **started** (event pertama di rentang), **completed** (event terakhir di rentang). Batas datetime UTC, **inklusif** di kedua ujung (PM4Py *intersecting* memakai batas ketat; kita sengaja inklusif); editor presisi milidetik, default = rentang log ternormalisasi (awal dibulatkan ke bawah, akhir ke atas). Tanpa mode *trim*.
  - Variation: batas **jumlah case per varian** (min, max; inklusif; max boleh tanpa batas). Bukan memilih varian tertentu (itu Attribute). Varian dihitung dari log input filter dengan definisi yang sama dengan Cases (`stats.case_segments`, `stats.variant_keys`).
  - Performance: **durasi case** (event pertama–terakhir) atau **jumlah event per case**; rentang min–max inklusif, max boleh tanpa batas. Durasi diinput dengan satuan menit/jam/hari, disimpan dalam **detik** di JSON. Tanpa utilization/active/waiting time.
  - Case subset: **N case pertama menurut waktu mulai** (event pertama di log input) naik, tie-break case ID **sebagai teks** (`Application_10` < `Application_2`); deterministik; label jelas "N case pertama menurut waktu mulai". Bukan filter Disco; untuk protokol dosen (subset bila discovery di log penuh gagal).
  - Semua filter dihitung atas **log input filter** (output filter sebelumnya di stack), termasuk start/end/durasi/varian case.
  - Pakai filter bawaan PM4Py bila tersedia **dan** hasilnya identik serta tidak lebih lambat; kalau tidak, pandas (PM4Py jadi pembanding di test). Wajib vektorisasi; jangan enumerasi pasangan event per case. Tanpa mode trim, time constraint, dan active/waiting time.
  - Nilai dicocokkan **persis**: case-sensitive dan tipe ikut menentukan (`"20"` ≠ `20`), berbeda dengan `resolve_activity` Tahap 1. Batasan yang diketahui: `True` cocok dengan `1` (perilaku pandas `isin`).
  - **Level filter ditentukan oleh mode**: Attribute *keep selected* = **[level event]** (memangkas trace); semua mode lain (Attribute *mandatory/forbidden*, Follower, Endpoints, Timeframe, Variation, Performance, Case subset) = **[level case]** (trace utuh). Label ini tampil di dialog dan bar filter.
- **Filter stack**: diterapkan berurutan (atas → bawah) lewat tombol Apply di background, terlihat di bar filter. Ringkasan "X dari Y case (Z%), event tersisa" selalu tampil. Isi filter stack dicatat di setiap hasil discovery/evaluasi. Tanpa copy dataset dan tanpa preset per soal. Mapping baru/ulang dan log baru me-reset stack. **Selama Apply berjalan, Import (Buka file XES, Gunakan mapping), ekspor, Filter…, dan tombol discovery nonaktif**. `commit_filters` tetap menolak hasil dengan revision lama sebagai pengaman.
- **Dialog filter** (tombol **Filter…**): kiri daftar filter stack (tambah, pilih untuk edit, hapus, naik/turun, Reset semua), kanan panel konfigurasi filter terpilih, bawah **Apply** dan **Batal**. Dialog bekerja di **salinan** stack; Batal membuang semua perubahan. **Daftar nilai, rentang default, dan info log di panel konfigurasi diambil dari log ternormalisasi (sebelum filter apa pun)**, seperti Disco, bukan dari output filter sebelumnya; penerapannya tetap berurutan. Info yang mahal dihitung di background + cache per log ternormalisasi (`log_profile`), editor tetap bisa diisi selama dihitung. Pencarian nilai: teks biasa (`regex=False`), tidak peka huruf besar/kecil.
- **Hasil 0 case** diizinkan (seperti Disco): bar menampilkan "0 dari Y case (0,00%)", view menampilkan pesan informatif, tidak crash. Tombol discovery nonaktif dengan keterangan.
- **Serialisasi filter stack**: JSON format umum `ProcessMiningAnalyzer.filter_stack` v1 (tipe filter, mode, parameter, nama kolom log ternormalisasi; nilai skalar JSON apa adanya, `null` = "(kosong)", datetime `{"$datetime": ISO}`; tanpa nama soal di dalam struktur). Dipakai `inspect_log.py --filters`, file resep `docs/resep/`, atribut `pma:filter_stack` di ekspor XES, ringkasan run discovery, dan **File → Filter stack → Simpan… / Muat…** di GUI (file `.json` dipilih user). **Muat tidak langsung menerapkan**: stack dibuka di dialog **Filter…** (masalah ditandai ⚠), lalu user menekan Apply. Tanpa daftar resep bawaan; preset bawaan per soal tetap dilarang (§2.2).
- **Statistics**: navigasi kiri ala Disco **Global · Activity · Resource · Attribute**, tanpa chart.
  - Global: case, event, aktivitas, atribut, **jumlah** varian, rentang waktu, durasi case (mean/median/min/max), event per case (mean/min/max).
  - Activity: frekuensi event, % event, jumlah case yang memuat, % case.
  - Resource: kolom sama dengan Activity; pesan informatif bila resource tidak dipetakan.
  - Attribute: pilih atribut apa pun → tabel nilai (frekuensi event, jumlah case, %); nilai kosong tampil sebagai baris tersendiri, tidak dibuang diam-diam. Atribut dengan nilai unik sangat banyak ditampilkan maksimal 10.000 nilai teratas menurut frekuensi, dengan label yang menyebut jumlah total nilai unik.
  - Tabel varian **tidak** di sini (ada di Cases).
- **Cases**: daftar varian (Complete log + varian: nomor, jumlah case, %, panjang trace/jumlah event per case; urut jumlah case menurun, tie-break urutan aktivitas leksikografis) → daftar case (case ID, jumlah event, start, end, durasi) → klik case → trace lengkap (atribut case `case:*` + tabel event: activity, timestamp, resource, atribut event). Pilihan direset saat log aktif berubah. Ekspor CSV daftar case, daftar varian (aktivitas dipisah ` → `), dan log aktif.
- **Discovery (F09)**:
  - Tab Discovery: ringkasan log aktif (file, case, event, filter stack ringkas) + **dua tombol**: **Jalankan Alpha Miner** (parameter: default) dan **Jalankan Inductive Miner** (parameter: `noise_threshold = 0.0`), parameter tampil read-only. Nonaktif bila log aktif 0 case (dengan keterangan; PM4Py tetap menghasilkan "model" dari log kosong tanpa error).
  - Fungsi: `pm4py.discover_petri_net_alpha(...)` default dan `pm4py.discover_petri_net_inductive(..., noise_threshold=0.0)` (ditulis eksplisit). Hasil `(net, im, fm)` apa adanya: tanpa reduksi/penyederhanaan, dan jangan "memperbaiki" bentuk model Alpha yang tampak aneh (mis. transisi tanpa arc masuk/keluar).
  - Input = **proyeksi 3 kolom standar log aktif** (`case:concept:name`, `concept:name`, `time:timestamp`) lewat satu helper publik yang juga dipakai evaluasi (sesi C). Proyeksi adalah DataFrame lokal per panggilan (bukan snapshot yang disimpan); urutan baris dan indeks sama dengan log aktif (sudah stable-sorted). Waktunya dicatat sebagai "persiapan". Test wajib: urutan event pada timestamp kembar terjaga di varian dan DFG; log aktif tidak berubah setelah discovery (kolom, dtype, nilai, indeks).
  - **Satu model aktif.** Run baru mengosongkan model lama di awal run. Log aktif berubah → model dikosongkan dengan pesan "Model dihapus karena log aktif berubah … Jalankan ulang discovery." Tidak ada status "model basi" dan tidak ada penyimpanan model per algoritma.
  - **Catatan run**: algoritma, parameter, versi PM4Py, nama file log (tanpa path), jumlah case/event log aktif, filter stack (JSON), revision log aktif, waktu run (UTC), waktu persiapan / **discovery** / render terpisah (waktu discovery = hanya panggilan fungsi discovery PM4Py), jumlah place, transition (berlabel + silent), arc, transition tanpa arc masuk dan tanpa arc keluar, initial & final marking (teks, mis. `source: 1`).
  - **Tanda tangan struktur** untuk test/verifikasi: jumlah place/transition/arc, label terurut, token im/fm, hash Weisfeiler-Lehman graf net (atribut node dari jenis + label/token, **bukan nama place/transition**). Jangan membandingkan byte file (PNML berisi UUID/timestamp, layout SVG bisa berubah) dan jangan memakai isomorfisme persis (terlalu lambat pada net dengan banyak transisi silent).
- **Viewer Petri net (F10)**: visualizer Petri net PM4Py → DOT source (disimpan bersama model) → SVG di `QGraphicsView`: zoom (roda + tombol), pan (drag), **Fit** (default saat model baru), **100%**; fallback PNG dengan pesan bila SVG tidak valid di QtSvg. Viewer generik (menerima SVG) agar dipakai ulang Process Map. **Panel info** di samping: algoritma + parameter, initial & final marking (teks), jumlah place / transition (berlabel + silent) / arc, log aktif (case/event, filter stack ringkas), waktu discovery & render, waktu run, versi PM4Py. Render di background; render gagal (mis. `dot` tidak ada) → pesan informatif, model & panel info tetap ada.
- **Ekspor model**: **File → Ekspor → Model ▸** (PNG…, SVG…, PNML…, Ringkasan run (JSON)…) + tombol di halaman Discovery; nonaktif tanpa model / saat busy. SVG dan PNG **150 dpi** dirender Graphviz dari DOT yang sama dengan tampilan; PNML lewat `pm4py.write_pnml` (tidak byte-identik antar-run); ringkasan run JSON format `ProcessMiningAnalyzer.run_summary` v1 berisi catatan run, versi Python & Graphviz, dan `evaluation: null` (diisi di sesi C). Nama default dari nama log + algoritma; folder terakhir/Documents. Tidak meninggalkan file sementara.
- **Proses berjalan & penutupan aplikasi**: semua proses berat lewat `run_job` dengan `busy` + `busy_kind` (`import`/`mapping`/`export`/`apply`/`discovery`; nanti `evaluation`). Selama berjalan, Import, mapping, Filter…, Simpan/Muat, semua ekspor, dan tombol discovery nonaktif; status bar menampilkan proses + waktu berjalan. Tanpa tombol batal. **Menutup aplikasi saat proses berjalan**: minta konfirmasi → jendela **tetap terlihat**, UI nonaktif, status "Menunggu proses selesai sebelum menutup…" → aplikasi tertutup otomatis setelah worker selesai, tanpa traceback (tidak ada `RuntimeError: Signal source has been deleted`). Selama menunggu, tidak ada job baru yang dimulai; job yang sedang berjalan (mis. ekspor) tetap menyelesaikan pekerjaannya, hanya hasilnya tidak ditampilkan. Jangan paksa keluar (file ekspor bisa setengah jadi) dan jangan menyembunyikan jendela.
- **Evaluation (F11–F12)**: satu tombol "Evaluasi model", memakai **log aktif** (model selalu milik log aktif saat ini) lewat helper proyeksi yang sama dengan discovery. Berurutan di background: `pm4py.check_soundness`, `pm4py.fitness_token_based_replay` (tampilkan `log_fitness`), `pm4py.precision_token_based_replay`, `pm4py.generalization_tbr`, `pm4py.simplicity_petri_net`. Tiap baris muncul bertahap: nilai atau N/A + alasan, plus waktu hitung. Panel diberi label model (algoritma, parameter, filter stack, waktu run). Hasil ditambahkan ke ringkasan run JSON.
- **Process Map** (prioritas terakhir): DFG frekuensi/performa dengan slider aktivitas & path, memakai ulang viewer SVG.

## 7. Warisan Tahap 1 yang dipertahankan
- Struktur `analyzer/` (logika tanpa GUI) + `gui/` (PySide6, tema terang dipaksa) + `tests/`.
- `analyzer/core.py` kini hanya berisi `case_durations`, `mean_duration_days`, `SECONDS_PER_DAY`.
- Menu per soal, mode `--cli`, halaman Overview/Case Explorer lama, `exercises.py`, `overview.py`, `result.py`, dan loader lama (`load_xes`/`prepare_dataframe`) **sudah dihapus** (A1a & A2a-1). Versi lama tersimpan di tag `tahap1-final`. Regression Tahap 1 kini dijaga `tests/test_recipes.py`.
- Log sintetis `data/synthetic_edge_cases.xes` di-commit dan dibuka lewat Import biasa. Generator `tests/synthetic_log.py` wajib diberi path output (tidak pernah menimpa file secara default). **Jangan mengubah isi log sintetis** (angka-angkanya dikunci test dan checklist); kalau test butuh kasus lain, buat fixture terpisah di `tests/` (mis. `tests/filter_fixtures.py`).
- Definisi operasional Tahap 1: stable sort per timestamp; durasi case = event terakhir − pertama (hari) dari event case itu **di log aktif**. Filter level case mempertahankan trace utuh, sehingga durasinya sama dengan trace utuh seperti definisi Tahap 1. Filter level event (Attribute keep selected) memangkas trace, sehingga durasi ikut berubah (perilaku Disco). 11.15/11.18 hanya menghitung event `lifecycle:transition == complete`; resource kosong dibuang.

## 8. Regression target (BPIC17 harus tetap menghasilkan angka ini lewat filter)
| Soal | Resep filter | Target |
|---|---|---|
| 11.7 A/B | tanpa filter | 31.509 case; mean 21,90 hari |
| 11.7 C | Attribute mandatory `concept:name` = `O_Accepted` | 17.228 case; 18,13 hari |
| 11.7 D | Attribute mandatory `concept:name` = `O_Refused` | 3.720 case; 16,88 hari |
| 11.7 E | Endpoints discard pada `concept:name`: start = semua, end = `O_Cancelled` | 4.436 case; 23,51 hari |
| 11.15 | Attribute keep selected `lifecycle:transition` = `complete` → Follower eventually `W_Assess potential fraud` → `W_Assess potential fraud` (**aktivitas sama, tanpa syarat atribut**) | 13 case |
| 11.18 | Resep 11.15 + syarat atribut `org:resource` **sama** (pasangan dengan resource kosong diabaikan) | 3 case |
| 11.22 | Follower eventually `O_Cancelled` → `O_Accepted` | 902 case (2,86%) |

Ejaan nilai mengikuti log asli (case-sensitive): `W_Assess potential fraud` dengan huruf kecil. Pola 11.18 sama dengan solusi Disco di materi (follower fraud → fraud dengan resource sama); *keep selected* complete membuat angkanya sama dengan Celonis (13 dan 3).

Resep disimpan sebagai JSON di `docs/resep/` (hanya untuk `inspect_log.py --filters` dan dokumentasi, tidak dimuat otomatis oleh GUI). Regression test otomatis (`tests/test_recipes.py`) memuat resep itu dan menerapkannya ke log sintetis dengan himpunan case ID + durasi terkunci. Angka BPIC17 terverifikasi di A2a-1 (CLI) dan A2a-2 (himpunan case ID identik dengan output CLI `tahap1-final`).
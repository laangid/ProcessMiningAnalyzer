# ProcessMiningAnalyzer

> Aplikasi desktop process mining (Python + PM4Py + PySide6). Tahap 1 menganalisis BPIC17;
> Tahap 2 sedang dikerjakan (process discovery & evaluasi model). Dokumentasi di bawah sebagian
> masih mengacu Tahap 1 dan akan diperbarui.

Aplikasi desktop Python + PM4Py untuk menjawab **Exercise 11.7 (A–E), 11.15, 11.18, dan 11.22**
(Dumas et al., *Fundamentals of Business Process Management*, Bab 11) dari event log
**BPI Challenge 2017**. Aplikasi ini dibuat untuk Proyek Tahap 1 mata kuliah Process Mining.

Semua jawaban dihitung langsung dari file XES yang dipilih pengguna. Tidak ada angka yang ditulis
manual di kode. Setiap jawaban disertai aturan filter, denominator, daftar case ID, dan event bukti.

---

## 1. Instalasi (Windows + VS Code)

Prasyarat: **Python 3.10 atau lebih baru** dan **Git** (opsional).

1. Ambil proyek dari GitHub, pilih salah satu:
   - `git clone https://github.com/laangid/BPIC17-Analyzer.git`, atau
   - di halaman repo klik **Code → Download ZIP**, lalu extract.
2. Buka folder `BPIC17-Analyzer` di VS Code (**File → Open Folder**).
3. Buka terminal (**Terminal → New Terminal**). Klik panah **˅** di sebelah tombol **+** pada panel terminal,
   lalu pilih **Command Prompt**. Jangan pakai PowerShell, karena perintah `activate` sering diblokir di sana.
4. Jalankan:

   ```bash
   python -m venv venv
   venv\Scripts\activate
   pip install -r requirements.txt
   ```

   Pastikan `(venv)` muncul di awal baris terminal. Proses `pip install` butuh beberapa menit.
   Jika `python` tidak dikenali, ganti dengan `py`.
5. (Opsional) Cek instalasi: `python -m pytest -v` → semua test harus **passed**.
6. Jalankan aplikasi: `python main.py`

> Setiap membuka terminal baru, aktifkan lagi venv dengan `venv\Scripts\activate`.
> **Dataset BPIC17 tidak disertakan di repo** karena ukurannya besar. Unduh sesuai bagian 2,
> lalu taruh di folder `data/`.

## 2. Dataset

Unduh **`BPI Challenge 2017.xes.gz`** (sekitar 29,6 MB) dari 4TU.ResearchData:
https://data.4tu.nl/articles/dataset/BPI_Challenge_2017/12696884
(DOI: 10.4121/uuid:5f3067df-f10b-45da-b98b-86ae4c7a310b).
Gunakan log aplikasi utama, **bukan** "BPI Challenge 2017 – Offer log".

File `.xes.gz` dapat dibuka langsung tanpa di-extract. Simpan, misalnya, di folder `data/`.
Pembacaan BPIC17 (sekitar 1,2 juta event) membutuhkan waktu sekitar 1–3 menit dan RAM sekitar 4–8 GB.

## 3. Cara pakai (alur demo)

1. **Dataset & Status** → *Buka file XES...* → pilih file BPIC17. Halaman ini menampilkan status baca,
   jumlah case/event, atribut, dan hasil validasi.
2. **Overview** → total case/event, frekuensi aktivitas, aktivitas × lifecycle, rentang waktu,
   rata-rata/median cycle time, tabel durasi per case.
3. **Exercise 11.7** → *Jalankan analisis 11.7* → tab A–E.
4. **Exercise 11.15 & 11.18** → *Jalankan* → tab 11.15 dan 11.18.
5. **Exercise 11.22** → *Jalankan* → jumlah, persentase, denominator, pasangan event O_Cancelled → O_Accepted.
6. Di setiap halaman soal, pilih satu case untuk memfilter **bukti event**. Klik ganda (atau
   *Buka rincian case*) untuk membuka **Case Explorer**: urutan event lengkap, durasi, dan daftar
   soal yang diloloskan atau tidak diloloskan oleh case tersebut.
7. **Export** → *Jalankan semua & ekspor CSV* (ringkasan semua jawaban + daftar case + bukti event
   per soal). Ekspor per soal juga tersedia lewat tombol *Export CSV...* di setiap halaman soal.
8. Log sintetis edge case (`data/synthetic_edge_cases.xes`) dibuka lewat *Buka file XES...* seperti log lain.
   Untuk membuat ulang: `python tests/synthetic_log.py <path_output.xes>` (path wajib).

> Catatan Tahap 2: halaman per soal (langkah 3–7 di atas) dan mode `--cli` sudah dihapus. Soal
> Tahap 1 kini dijawab dengan merakit filter generik, lihat bagian 3b.

## 3a. Statistics, Cases, dan ekspor CSV (Tahap 2)

- **Statistics**: pilih Global · Activity · Resource · Attribute di kiri. Semua angka dihitung dari
  log aktif. Resource hanya tersedia bila kolom resource dipetakan di tab Import (Sepsis: petakan
  `org:group`). Halaman Attribute menampilkan maksimal 10.000 nilai teratas, dengan label jumlah total.
- **Cases**: klik *Complete log* atau sebuah varian → daftar case (bisa dicari per case ID) → klik
  case → atribut case dan tabel event.
- **Ekspor CSV**: menu **File → Ekspor** atau tombol **Ekspor CSV ▾** di Cases. Tiga jenis:
  daftar case, daftar varian, dan log aktif.

### Format CSV dan cara membukanya di Excel (bahasa Indonesia)

File CSV memakai format mesin: pemisah kolom **koma**, desimal **titik**, tanpa pemisah ribuan,
encoding **UTF-8 (dengan BOM)**, dan timestamp ISO 8601 UTC (`2016-01-01T09:51:15.304000+00:00`).
Di daftar varian, urutan aktivitas ditulis dalam satu kolom dengan pemisah ` → `.

Excel berbahasa Indonesia memakai titik koma sebagai pemisah daftar, jadi **jangan klik ganda**
file CSV-nya, karena semua kolom akan tergabung jadi satu. Cara membukanya:

1. Buka Excel → **Data** → **From Text/CSV** (Dari Teks/CSV) → pilih file `.csv`.
2. Di jendela pratinjau, set **File Origin** = *65001: Unicode (UTF-8)* dan **Delimiter** = *Comma*.
3. Supaya angka desimal (mis. `21.9`) tidak terbaca sebagai teks atau tanggal, klik **Transform Data**,
   lalu untuk kolom angka pilih **Change Type → Using Locale…** → *Decimal Number*, locale
   *English (United States)*. Setelah itu klik **Close & Load**.

## 3b. Menjawab soal Tahap 1 dengan filter

Aplikasi tidak punya menu, tombol, atau preset per soal. Setiap soal dijawab dengan **merakit
filter generik** di dialog **Filter…** (seperti Disco), lalu membaca angkanya di bar filter dan
tab **Statistics → Global**.

### Cara kerja dialog Filter…

1. Impor BPIC17 di tab **Import** (**Buka file XES...** → **Gunakan mapping**).
2. Klik **Filter…** di bar filter (di bawah tab). Dialog bekerja di salinan filter stack:
   - kiri: daftar filter (diterapkan **atas → bawah**), tombol **Tambah ▾** (Attribute / Endpoints /
     Follower / Timeframe / Variation / Performance / Case subset, lihat 3c), **Hapus**, **Naik**,
     **Turun**, **Reset semua**. Filter yang belum lengkap ditandai ⚠;
   - kanan: editor filter yang dipilih. Nilai dipilih dengan mencentang baris di tabel nilai; kotak
     **Cari…** mencari teks biasa (tidak peka huruf besar/kecil);
   - bawah: daftar masalah (bila ada, **Apply** nonaktif), **Apply**, **Batal**.
3. Klik **Apply**: filter diterapkan di background. Selama proses ini **Buka file XES...**,
   **Gunakan mapping**, ekspor, dan **Filter…** nonaktif. Bar filter lalu menampilkan isi stack dan
   "X dari Y case (Z%) · N event". **Batal** membuang semua perubahan; log aktif tidak berubah.
4. Rata-rata durasi ada di **Statistics → Global**, baris **Durasi case: rata-rata** (hari).

Label level ikut tampil di dialog dan bar filter: **[level event]** (*Keep selected*, memangkas trace)
dan **[level case]** (*Mandatory*, *Forbidden*, Endpoints, Follower, Timeframe, Variation, Performance,
Case subset; trace utuh dipertahankan atau dibuang).

### Langkah per soal

| Soal | Rakit di dialog Filter… | Hasil BPIC17 |
|---|---|---|
| 11.7 A/B | Tanpa filter: **Reset semua** → **Apply** (atau buka log tanpa menambah filter) | 31.509 case; rata-rata 21,90 hari |
| 11.7 C | **Tambah ▾ → Attribute**; **Kolom:** `concept:name`; **Mode:** *Mandatory [level case]*; centang `O_Accepted` → **Apply** | 17.228 case; 18,13 hari |
| 11.7 D | Sama seperti 11.7 C, tetapi centang `O_Refused` | 3.720 case; 16,88 hari |
| 11.7 E | **Tambah ▾ → Endpoints**; **Kolom:** `concept:name`; **Start (event pertama)**: biarkan **Semua nilai** tercentang; **End (event terakhir)**: hapus centang **Semua nilai**, lalu centang `O_Cancelled` → **Apply** | 4.436 case; 23,51 hari |
| 11.15 | (1) **Tambah ▾ → Attribute**; **Kolom:** `lifecycle:transition`; **Mode:** *Keep selected [level event]*; centang `complete`. (2) **Tambah ▾ → Follower**; **Mode:** *eventually follows*; **Referensi (A)** dan **Follower (B)**: keduanya centang `W_Assess potential fraud`; **Syarat atribut** tidak dicentang → **Apply** | 13 case |
| 11.18 | Resep 11.15, lalu pilih filter Follower di daftar kiri → centang **Syarat atribut**; **Kolom:** `org:resource`; **Sama** → **Apply** | 3 case |
| 11.22 | **Tambah ▾ → Follower**; **Mode:** *eventually follows*; **Referensi (A)** `O_Cancelled`; **Follower (B)** `O_Accepted` → **Apply** | 902 case (2,86%) |

Catatan:
- Pada 11.15/11.18, urutan filter penting: *Keep selected* `complete` harus berada **di atas**
  Follower (pakai **Naik**/**Turun**), sehingga hanya event complete yang dihitung.
- Pada 11.18, pasangan event yang resource-nya kosong diabaikan (tidak dianggap "sama").
- Durasi 11.7 C–E sama dengan Tahap 1 karena filter level case mempertahankan trace utuh. Setelah
  *Keep selected* (11.15/11.18), durasi di Statistics dihitung dari trace yang sudah dipangkas
  (perilaku Disco). Di BPIC17 angkanya kebetulan sama dengan trace utuh (28,16 dan 36,94 hari), tetapi
  secara umum bisa berbeda. Soal 11.15/11.18 sendiri hanya menanyakan jumlah case.

### Angka BPIC17: Tahap 1 vs filter generik

| Soal | Tahap 1 (halaman per soal) | Sekarang (filter generik, resep di atas) | Himpunan case ID |
|---|---|---|---|
| 11.7 A/B | 31.509 case; 21,90 hari | 31.509 case; 21,90 hari | identik |
| 11.7 C | 17.228 case; 18,13 hari | 17.228 case; 18,13 hari | identik |
| 11.7 D | 3.720 case; 16,88 hari | 3.720 case; 16,88 hari | identik |
| 11.7 E | 4.436 case; 23,51 hari | 4.436 case; 23,51 hari | identik |
| 11.15 | 13 case | 13 case | identik |
| 11.18 | 3 case | 3 case | identik |
| 11.22 | 902 case (2,86%) | 902 case (2,86%) | identik |

Sumber kolom Tahap 1: output CLI tag `tahap1-final` (commit `86dbe9c`), dijalankan 2 Desember 2026
dari git worktree sementara dengan
`python main.py --cli "<path>/BPI Challenge 2017.xes.gz" --out <folder sementara>`. Kolom "Sekarang"
dihitung dengan resep `docs/resep/*.json` lewat kode filter yang sama dengan GUI. Daftar case ID tiap
soal dibandingkan dengan `exercise_<soal>_daftar_case.csv` dari CLI lama, dan hasilnya identik untuk
ketujuh soal. Penerapan filter terlama 1,8 detik (11.18).

### Perbedaan dengan Tahap 1

- **Nilai dicocokkan persis** (case-sensitive, tipe ikut menentukan: `"20"` ≠ `20`). Tahap 1
  mencocokkan nama aktivitas tanpa membedakan huruf besar/kecil. Soal menulis
  "W_Assess Potential Fraud", tetapi di log tertulis `W_Assess potential fraud` (huruf kecil). Pilih
  nilai dari daftar di dialog, jangan diketik ulang.
- File `docs/resep/*.json` berisi ketujuh resep di atas dalam format `ProcessMiningAnalyzer.filter_stack`.
  File ini dipakai skrip verifikasi pengembang (`python scripts/inspect_log.py <xes> --filters
  docs/resep/11_7_E.json`) dan regression test (`tests/test_recipes.py`). Aplikasi **tidak** memuat
  file ini secara otomatis dan tidak punya daftar resep bawaan (lihat **Simpan/Muat filter stack** di 3c).

## 3c. Filter ala Disco, Simpan/Muat filter stack, dan ekspor XES (Tahap 2)

### Tujuh tipe filter

| Tipe | Mode | Level |
|---|---|---|
| Attribute | keep selected | [level event] (memangkas trace) |
| Attribute | mandatory / forbidden | [level case] |
| Endpoints | discard cases (nilai event pertama/terakhir, kolom apa pun kecuali timestamp) | [level case] |
| Follower | eventually / directly / never eventually / never directly, syarat atribut sama/beda opsional | [level case] |
| Timeframe | contained / intersecting / started / completed | [level case] |
| Variation | jumlah case per varian (min–max) | [level case] |
| Performance | durasi case atau jumlah event per case (min–max) | [level case] |
| Case subset | N case pertama menurut waktu mulai | [level case] |

- Semua filter dihitung atas **log input filter**, yaitu output filter di atasnya dalam stack. Start/end,
  durasi, dan varian case juga dihitung dari log input itu. Daftar nilai, rentang default, dan info di
  editor (mis. "Log asli: 846 varian, case per varian maks 35") diambil dari log **sebelum filter apa
  pun**, seperti Disco. Selama info itu dihitung, editor menampilkan "Menghitung info log…" tetapi tetap
  bisa diisi.
- **Timeframe**: batas UTC dengan presisi milidetik, **inklusif di kedua ujung**. Defaultnya rentang
  log (awal dibulatkan ke bawah, akhir ke atas); tombol **Reset ke rentang log** mengembalikannya.
  Rentang case = event pertama sampai terakhir. *Intersecting* sengaja inklusif, sedangkan
  `pm4py.filter_time_range` memakai batas ketat. Hasilnya berbeda hanya untuk case yang menyentuh
  batas persis. Tanpa mode *trim*.
- **Variation** dan **Performance**: rentang [min, max] inklusif; centang **Tanpa batas** untuk max
  tanpa batas. Varian = urutan aktivitas, definisinya sama dengan tab Cases. Durasi diisi dalam
  menit/jam/hari, disimpan dalam detik (dibulatkan ke detik terdekat). Mengganti satuan hanya mengubah
  tampilan, nilai filter tidak berubah.
- **Case subset** (bukan filter Disco; untuk subset bila discovery di log penuh gagal): urut naik
  menurut waktu mulai, tie-break case ID **sebagai teks** (`Application_10` sebelum `Application_2`),
  jadi hasilnya deterministik. N = 0 ditandai ⚠.

### Simpan/Muat filter stack

- **File → Filter stack → Simpan…** menyimpan filter stack **aktif** (yang sudah di-Apply) ke file
  `.json` pilihan user (format `ProcessMiningAnalyzer.filter_stack` v1). Menu ini nonaktif bila stack
  kosong.
- **File → Filter stack → Muat…** membaca file `.json` pilihan user lalu **membuka dialog Filter…**
  berisi stack itu. Stack **tidak langsung diterapkan**: filter yang bermasalah terhadap log sekarang
  ditandai ⚠ (Apply nonaktif). Periksa dulu, lalu tekan **Apply**. File rusak atau skemanya salah
  memunculkan pesan, dan log aktif tidak berubah. Muat nonaktif selama dialog Filter… terbuka atau ada
  proses yang berjalan.
- Bedanya dengan `docs/resep/`: file resep di sana hanya untuk skrip verifikasi dan regression test.
  Aplikasi tidak punya daftar resep bawaan. Kalau ingin, file resep bisa dibuka lewat **Muat…** seperti
  file lain.
- Dialog simpan/muat (juga ekspor CSV/XES) mulai di folder yang terakhir dipakai. Kalau belum ada, di
  **Documents**, bukan folder `data/` repo.

### Ekspor XES

- **File → Ekspor → Log aktif (XES)…** (default `.xes.gz`, bisa `.xes`) berjalan di background. Selama
  ekspor, Import, **Filter…**, ekspor lain, dan Simpan/Muat nonaktif. Selesai → dialog berisi jumlah
  case/event, ukuran, waktu, dan peringatan (mis. karakter XML tidak valid, atribut `case:*` tidak
  konstan dalam case).
- Isinya hanya log aktif dengan kolom asli (tanpa kolom bantu). Ekspor **deterministik**: log aktif
  yang sama menghasilkan file byte-identik.
- Atribut log yang ditulis: `pma:source` (nama file asal) dan `pma:filter_stack` (JSON filter stack).
  Atribut log asli (mis. `meta_*` BPIC17/Sepsis) **tidak dibawa**.
- Saat file hasil ekspor dibuka lewat **Buka file XES...**, ringkasan Import menampilkan baris
  **Atribut log**: `pma:source` apa adanya, `pma:filter_stack` sebagai ringkasan
  ("2 filter: Timeframe contained · Performance jumlah event per case") dengan link **Lihat…** untuk
  JSON lengkapnya. Atribut log lain diringkas: maksimal 5 ditampilkan, sisanya "+ N atribut lain".

## 3d. Discovery: Alpha Miner & Inductive Miner (Tahap 2)

Tab **Discovery** menemukan Petri net dari **log aktif**, yaitu log setelah filter stack. Hanya
kolom case, activity, dan timestamp yang dikirim ke PM4Py, dan event tetap terurut per timestamp
(stable sort).

| Tombol | Fungsi PM4Py | Parameter |
|---|---|---|
| **Jalankan Alpha Miner** | `pm4py.discover_petri_net_alpha` | default |
| **Jalankan Inductive Miner** | `pm4py.discover_petri_net_inductive` | `noise_threshold = 0.0` |

- **Tata letak**: kolom kiri berisi ringkasan log aktif, dua tombol beserta parameternya
  (read-only), panel info model, dan **Ekspor model**. Sisa layar dipakai viewer Petri net.
  Hasil PM4Py ditampilkan apa adanya, tanpa penyederhanaan. Model Alpha boleh punya transition
  tanpa arc masuk/keluar.
- **Panel info**:
  - algoritma + parameter;
  - initial & final marking (mis. `source: 1` → `sink: 1`);
  - jumlah place / transition (berlabel + silent) / arc;
  - transition tanpa arc masuk/keluar;
  - log aktif saat run (file, case, event, filter stack bernomor);
  - waktu run (UTC), waktu persiapan / discovery / render;
  - fungsi dan versi PM4Py.
- **Satu model aktif**:
  - Run baru langsung menghapus model lama di awal, jadi run yang gagal tidak menyisakan model lama.
  - Setiap kali log aktif berubah (Apply filter, mapping/log baru), model dihapus dengan pesan
    "Model dihapus karena log aktif berubah … Jalankan ulang discovery." Discovery tidak dijalankan
    ulang otomatis.
  - Bila log aktif 0 case, kedua tombol nonaktif dengan keterangan.
- **Viewer**:
  - zoom dengan roda mouse (berpusat di kursor) atau tombol **−**/**+**; geser dengan drag;
  - **Fit**: seluruh net muat di layar. Ini tampilan awal model baru, dan ikut menyesuaikan saat
    jendela diubah ukurannya sampai kamu zoom sendiri;
  - **100%**: 1 pt SVG = 1 piksel.
  - Render gagal (mis. Graphviz `dot` tidak ditemukan) → model dan panel info tetap ada, viewer
    menampilkan pesannya. Bila SVG tidak terbaca QtSvg, viewer memakai PNG sebagai cadangan dengan
    catatan.
- **Proses berjalan**:
  - Discovery dan render berjalan di background. Status bar menampilkan mis.
    "Discovery Inductive Miner… Berjalan mm:ss". Untuk BPIC17, IM butuh ±1–1,5 menit.
  - Selama berjalan, Import, mapping, **Filter…**, Simpan/Muat, semua ekspor, dan kedua tombol
    nonaktif. Apply di dialog Filter… yang sudah terbuka ditahan dengan pesan "Tunggu proses …
    selesai".
  - **Menutup aplikasi** saat proses berjalan meminta konfirmasi. Jendela tetap terlihat (UI
    nonaktif, status "Menunggu proses selesai sebelum menutup…") lalu tertutup sendiri setelah
    proses selesai. Hasilnya tidak ditampilkan, tetapi file ekspor yang sedang ditulis tetap
    diselesaikan.

### Ekspor model

**File → Ekspor → Model ▸** (PNG…, SVG…, PNML…, Ringkasan run (JSON)…) atau tombol **Ekspor model**
di halaman Discovery. Keduanya nonaktif bila belum ada model atau ada proses yang berjalan. Nama
default: `<log>_<algoritma>.png/.svg/.pnml` dan `<log>_<algoritma>_run.json`.

| Format | Isi |
|---|---|
| PNG | 150 dpi, dirender Graphviz dari DOT yang sama dengan tampilan |
| SVG | SVG yang sama dengan tampilan |
| PNML | `pm4py.write_pnml`; bisa dibaca kembali dengan `pm4py.read_pnml` |
| Ringkasan run (JSON) | format `ProcessMiningAnalyzer.run_summary` v1: versi aplikasi, Python, PM4Py, Graphviz; algoritma + parameter; log (file, case, event, filter stack JSON); waktu; jumlah place/transition/arc, marking, tanda tangan struktur; status render; `evaluation: null` (diisi tahap evaluasi) |

- **Gambar dan PNML tidak byte-identik antar-run**: PNML memuat UUID/timestamp, dan layout Graphviz
  bisa sedikit berbeda walau strukturnya sama. Untuk membandingkan model, pakai jumlah dan tanda
  tangan struktur di ringkasan run JSON.
- Bila render gagal, PNG/SVG nonaktif dengan keterangan tertulis di halaman Discovery. PNML dan
  ringkasan run (JSON) tetap bisa diekspor.

## 3e. Evaluation: soundness dan empat metrik kualitas model (Tahap 2)

Tab **Evaluation** menilai model aktif (hasil **Jalankan Alpha Miner** / **Jalankan Inductive Miner**) terhadap log aktif. Tekan **Evaluasi model**; hasil muncul satu per satu.

| Dimensi | Fungsi PM4Py (parameter default) | Yang ditampilkan |
|---|---|---|
| Soundness | `pm4py.check_soundness(net, im, fm)` | **Sound** / **Not Sound** + pesan diagnostik |
| Fitness | `pm4py.fitness_token_based_replay(log, net, im, fm)` | `log_fitness`; detail `average_trace_fitness` dan `percentage_of_fitting_traces` |
| Precision | `pm4py.precision_token_based_replay(log, net, im, fm)` | nilai 4 desimal |
| Generalization | `pm4py.generalization_tbr(log, net, im, fm)` | nilai 4 desimal |
| Simplicity | `pm4py.simplicity_petri_net(net, im, fm)` | nilai 4 desimal |

**Urutan.** Tabel selalu memakai urutan di atas. Perhitungannya berurutan: Simplicity → Fitness → Generalization → Precision → Soundness. Soundness paling akhir karena ia selesai seketika (net tidak sound) atau tidak selesai sama sekali (net Inductive Miner pada Sepsis), sehingga tidak menahan metrik lain.

**Batas waktu.** Berlaku per fungsi: default 120 detik, bisa diatur 10–3.600 detik, atau **Tanpa batas**. Perhitungan berjalan di proses Python terpisah; fungsi yang melewati batas dihentikan dan fungsi sisanya tetap dihitung.

**Hentikan evaluasi.** Nilai yang sudah selesai tetap tampil (ditandai "hasil sebagian"); sisanya N/A "dihentikan pengguna". Menutup aplikasi saat evaluasi akan meminta konfirmasi, menghentikan perhitungan, lalu menutup.

**Arti N/A.** Metrik tidak punya nilai, bukan bernilai 0. Penyebabnya tertulis di kolom Keterangan: melebihi batas waktu, dihentikan pengguna, error dari PM4Py, hasil NaN, atau proses perhitungan berhenti.

- Soundness net Inductive Miner pada Sepsis tidak selesai bahkan dalam 1 jam. N/A adalah hasil yang wajar di sini; Sound / Not Sound-nya tidak diketahui.
- BPIC17 + Alpha Miner: precision butuh sekitar 113 detik, sangat dekat dengan batas 120 detik. Naikkan batas bila perlu.
- Lama perhitungan bergantung pada mesin (mis. laptop dengan baterai bisa beberapa kali lebih lambat).

**Diagnostik soundness.** Pesan asli PM4Py ditampilkan berurutan beserta terjemahannya. PM4Py berhenti pada pemeriksaan pertama yang gagal. Baris "Info struktur (dari aplikasi, bukan PM4Py)" menghitung transition tanpa arc masuk atau keluar.

**Kapan hasil dihapus.** Saat discovery baru dijalankan atau log aktif berubah (Apply filter, log baru).

**Di ringkasan run (JSON).** Field `evaluation` berisi `null` bila belum dievaluasi. Bila sudah: `started_at`, `finished_at`, `total_wall_seconds`, `settings` (batas waktu, urutan eksekusi), `complete` (`false` bila dihentikan), `stopped_by_user`, dan `metrics` per dimensi (`status` `ok`/`na`, `value`, `seconds`, `error`, `error_kind`, `diagnostics`, `warnings`, `details`).

## 3f. Map: Process Map (Tahap 2)

Tab **Map** menampilkan peta proses dari **log aktif** (log setelah filter). Peta ini adalah **directly-follows graph (DFG)**: panah A → B berarti B terjadi tepat setelah A pada case yang sama. Peta **bukan model formal**, jadi tidak dipakai untuk soundness atau metrik. Untuk itu pakai Discovery dan Evaluation. Semua angka berasal dari fungsi PM4Py.

**Metrik**

| Grup | Pilihan | Arti pada panah |
|---|---|---|
| Frekuensi | absolut (default) | berapa kali A langsung diikuti B |
| Frekuensi | case | berapa case yang memuat A → B |
| Performa | mean, median, total, min, max | waktu antara A dan B |

Pada metrik performa, kotak aktivitas tetap menampilkan frekuensi absolut. Log dengan satu timestamp per event tidak punya durasi aktivitas.

**Dua slider**

- **Aktivitas** (default 100%): menyisakan aktivitas yang paling sering. Log diproyeksikan ke aktivitas itu lalu semua angka dihitung ulang, sehingga path yang melewati aktivitas tersembunyi **digabung** dan durasinya menjadi waktu antar-aktivitas yang tampil. Case yang semua aktivitasnya tersembunyi dilaporkan jumlahnya. Hitungan dimulai saat slider dilepas.
- **Path** (default 30%): hanya membuang panah yang jarang (filter DFG PM4Py, dasar frekuensi absolut). Semua aktivitas tetap tampil dan tetap terhubung dari Start sampai End.

Slider **bukan filter**: log aktif, Statistics, Cases, Discovery, dan Evaluation tidak berubah. Beda dengan Disco: Aktivitas 0% berarti **aktivitas** paling sering, bukan **varian** paling sering.

**Ekspor**: tombol **Ekspor PNG…** / **Ekspor SVG…**, atau **File → Ekspor → Process Map**. Isinya peta yang sedang tampil (PNG 150 dpi; SVG memuat tooltip semua nilai bila dibuka di browser). Tooltip tidak tampil di dalam aplikasi.

**Catatan performa**

- Log besar seperti BPIC17 (±1,2 juta event) butuh beberapa detik per posisi slider Aktivitas: terukur ±5 detik (headless, laptop normal) sampai ±20 detik (GUI, laptop memakai baterai). Posisi yang sudah pernah dihitung diambil dari cache. Slider Path dan ganti metrik hanya merender ulang (±1 detik).
- Selama **discovery** berjalan, peta tidak memulai hitungan atau render baru supaya waktu discovery tidak terpengaruh. Hitungan peta yang **sudah berjalan** saat discovery dimulai tetap diselesaikan dan bisa menambah waktu discovery yang tercatat. Untuk mencatat waktu discovery BPIC17, jalankan setelah peta selesai tampil.

## 4. Struktur folder

```
BPIC17-Analyzer/
├── main.py                    # entry point GUI (satu-satunya cara memakai aplikasi)
├── requirements.txt
├── README.md
├── CLAUDE.md                  # aturan pengembangan (milik pemilik repo)
├── analyzer/                  # logika tanpa GUI (dipanggil GUI dan skrip verifikasi)
│   ├── loader.py              # baca XES (.xes / .xes.gz) via PM4Py + validasi dasar
│   ├── mapping.py             # mapping kolom (case ID, activity, timestamp, resource) + normalisasi
│   ├── session.py             # LogSession: log mentah, mapping, log ternormalisasi, filter stack, log aktif
│   ├── filters.py             # filter Attribute / Endpoints / Follower + filter stack + JSON
│   ├── stats.py               # statistik Global/Activity/Resource/Attribute, varian, daftar case
│   ├── core.py                # durasi case (hari)
│   ├── formatting.py          # format angka gaya Indonesia (1.050, 2,86%, 21,90 hari)
│   └── export.py              # ekspor CSV (daftar case, daftar varian, log aktif)
├── gui/                       # PySide6
│   ├── main_window.py         # jendela utama: tab Import · Map · Statistics · Cases · Discovery · Evaluation
│   ├── session.py             # SessionController: impor, mapping, Apply filter di background
│   ├── import_view.py         # tab Import (pilih file + panel mapping + ringkasan)
│   ├── filter_bar.py          # bar filter (selalu tampil) + tombol Filter…
│   ├── filter_dialog.py       # dialog Filter… (merakit filter stack)
│   ├── value_picker.py        # pemilih nilai (centang + Cari…) untuk editor filter
│   ├── stats_controller.py    # statistik log aktif di background (dibagi Statistics & Cases)
│   ├── stats_view.py          # tab Statistics
│   ├── cases_view.py          # tab Cases (varian → case → trace)
│   ├── table_model.py         # model tabel Qt untuk DataFrame
│   ├── placeholder.py         # halaman yang belum dikerjakan (Map, Discovery, Evaluation)
│   └── worker.py              # background thread (GUI tidak membeku)
├── scripts/
│   └── inspect_log.py         # alat pengembang: verifikasi headless (--filters, --stats, --export)
├── docs/
│   ├── progress.md            # catatan per sesi + checklist uji manual
│   └── resep/                 # resep filter soal Tahap 1 (JSON) untuk inspect_log.py & test; TIDAK dimuat aplikasi
├── tests/                     # pytest (test GUI memakai Qt offscreen)
│   ├── synthetic_log.py       # generator log sintetis edge case (path output wajib)
│   ├── filter_fixtures.py     # fixture in-memory untuk test filter
│   └── test_*.py
└── data/
    └── synthetic_edge_cases.xes   # log sintetis (dataset asli tidak di-commit)
```

## 5. Pemetaan soal → fungsi

| Soal | Fungsi | Aturan |
|---|---|---|
| 11.7 A | `exercises.analyze_117` | jumlah `case:concept:name` unik |
| 11.7 B | `core.case_durations` | mean (event terakhir − event pertama) per case, hari |
| 11.7 C | `core.cases_containing("O_Accepted")` | **contains** |
| 11.7 D | `core.cases_containing("O_Refused")` | **contains** (tidak eksklusif dengan C) |
| 11.7 E | `core.cases_ending_with("O_Cancelled")` | **endpoint**: event terakhir trace |
| 11.15 | `core.cases_with_min_complete` | ≥ 2 event `W_Assess potential fraud` dengan lifecycle `complete` |
| 11.18 | `core.same_resource_repeats` | ≥ 2 complete oleh `org:resource` identik dan tidak kosong |
| 11.22 | `core.eventually_follows` | ada i < j: event i = O_Cancelled, event j = O_Accepted |

## 6. Definisi operasional & keputusan implementasi

- **Urutan event dalam trace**: diurutkan berdasarkan `time:timestamp` (ascending). Jika timestamp sama,
  urutan asli di file XES dipertahankan (stable sort). Diuji pada skenario `S11_same_timestamp_tie`.
- **Cycle time** dihitung dari trace **utuh**. Filter hanya memilih case dan tidak menghapus event,
  sehingga durasi tidak berubah karena filter.
- **Level case**: satu case dihitung sekali walaupun event pemicunya muncul berkali-kali.
- **Complete occurrence**: `lifecycle:transition == "complete"`. Status `schedule`, `start`, `suspend`,
  `resume`, `ate_abort`, dan `withdraw` tidak dihitung. Halaman 11.15 menampilkan semua event aktivitas
  tersebut beserta kolom *Dihitung (complete)?* sebagai bukti.
- **Nama aktivitas**: soal menulis "W_Assess Potential Fraud", sedangkan BPIC17 memakai
  "W_Assess potential fraud". Pencocokan nama tidak membedakan huruf besar/kecil, dan nama yang
  dipakai ditampilkan di hasil.
- **Resource kosong**: `org:resource` kosong atau tidak ada dinormalisasi menjadi NA lalu dibuang sebelum
  pengelompokan 11.18, sehingga tidak pernah dianggap "resource yang sama".
- **11.22** dianalisis pada level case/trace (bukan level offer ID). Persentase = case cocok ÷ seluruh case
  pada log aktif × 100%, dan denominatornya ditampilkan.
- **Validasi silang PM4Py**: setiap jawaban dihitung dengan pandas di atas DataFrame hasil `pm4py.read_xes`,
  lalu dibandingkan dengan filter bawaan PM4Py: `filter_event_attribute_values(level="case")`,
  `filter_end_activities`, `filter_activities_rework` (pada event complete),
  `filter_eventually_follows_relation`, dan `get_all_case_durations`. Hasil perbandingan tampil di setiap
  jawaban. 11.18 tidak memiliki filter bawaan yang setara.

## 7. Pengujian

```bash
python -m pytest -v
```

Log sintetis (`tests/synthetic_log.py`) mencakup seluruh skenario uji di instruksi bagian 8:

| Skenario | Hasil yang diuji |
|---|---|
| S01 O_Accepted dua kali | 11.7 C menghitung case sekali |
| S02 O_Cancelled di tengah lalu event lain | tidak lolos 11.7 E |
| S03 O_Refused dan O_Accepted | lolos C dan D |
| S04 fraud dijadwalkan 2×, complete 1× | tidak lolos 11.15 |
| S05 dua complete, resource berbeda | lolos 11.15, tidak lolos 11.18 |
| S06 dua complete, resource sama | lolos 11.15 dan 11.18 |
| S07 O_Cancelled → event lain → O_Accepted | lolos 11.22 (tidak bertetangga) |
| S08 O_Accepted → O_Cancelled (akhir) | tidak lolos 11.22, lolos 11.7 E |
| S09 dua complete tanpa resource | lolos 11.15, tidak lolos 11.18 |
| S10 O_Refused → O_Cancelled (akhir) | lolos D dan E |
| S11 timestamp sama | urutan file dipertahankan |

Test lain: impor `.xes` dan `.xes.gz`, file rusak, atribut wajib hilang, durasi per case, konsistensi
Overview vs 11.7 B, validasi silang PM4Py, dan reproduktibilitas (impor ulang → hasil identik).
Performa diuji pada log sintetis berukuran BPIC17 (31.509 case, ±1,2 juta event): seluruh analisis
selesai dalam ±11 detik setelah log dimuat.

## 8. Pembanding dengan materi (BPIC-2017.pdf)

| Soal | Jawaban materi | Catatan |
|---|---|---|
| 11.7 A | 31.509 case | |
| 11.7 B | 21,9 hari | |
| 11.7 C | 17.228 case, 18,1 hari | |
| 11.7 D | 3.720 case, 16,8 hari | |
| 11.7 E | 4.436 case, 23 hari | |
| 11.15 | 13 case (Celonis, complete-only) | Disco: 20 case karena ikut menghitung schedule/start/abort |
| 11.18 | 3 case (Celonis) | Disco v2.0: 8 case |
| 11.22 | (tidak ada kunci jawaban) | |

Selisih kecil dengan materi dapat terjadi karena perbedaan alat (Disco/Celonis) dalam menangani lifecycle,
pembulatan, dan definisi durasi. Penjelasannya perlu dicatat di laporan pengujian.

## 9. Keterbatasan

- Pembacaan XES berukuran besar memakan waktu dan memori. Progres ditampilkan di status bar.
- `User_1` di BPIC17 adalah akun sistem/otomatis, tetapi tetap diperlakukan sebagai resource valid
  (tidak kosong) sesuai definisi soal.
- Analisis 11.22 tidak membedakan offer ID. Interpretasi per offer bukan bagian dari jawaban soal.
- Process discovery (Alpha/Heuristics/Inductive Miner, Petri net) di luar cakupan Tahap 1.

## 10. Lingkungan yang diuji

Python 3.13, PM4Py 2.7.23, pandas 3.0, PySide6 6.12. Versi saat dijalankan ditampilkan di menu **About**.

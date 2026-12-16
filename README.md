# ProcessMiningAnalyzer

Aplikasi desktop **process mining general-purpose** (Python + PM4Py + PySide6) yang meniru pola kerja
**Fluxicon Disco**: **Import → Filter → Map / Statistics / Cases**, ditambah **Discovery** (Petri net) dan
**Evaluation** (soundness + metrik kualitas model). Versi **2.1.0**.

Dibuat untuk tugas kelompok mata kuliah Penambangan Data (UNDIP), berdasarkan buku *Fundamentals of
Business Process Management* (Dumas dkk.), Bab 11:

- **Tahap 1**: analisis event log **BPI Challenge 2017** untuk Exercise 11.7, 11.15, 11.18, dan 11.22.
  Di versi ini soal-soal tersebut dijawab dengan **filter generik** (bagian 5), bukan menu per soal.
- **Tahap 2**: **Sepsis Cases Event Log**, Exercise 11.10: process discovery dengan **Alpha Miner** dan
  **Inductive Miner**, lalu evaluasi model (soundness, fitness, precision, generalization, simplicity).
- **UAS (2.1.0)**: tambahan general-purpose untuk demo dengan **BPI Challenge 2012** (lihat
  "Fitur tambahan UAS (2.1.0)" di bawah).

Aplikasi tidak memuat nilai hasil, nama file, atau nama aktivitas yang ditanam di kode. Semua angka
dihitung dari log yang dibuka lewat GUI.

### Fitur tambahan UAS (2.1.0)

- **Heuristics Miner**: algoritma discovery ketiga (`pm4py.discover_petri_net_heuristics`, parameter
  default PM4Py), dievaluasi dengan lima fungsi yang sama.
- **Riwayat run & tab Perbandingan**: setiap discovery yang berhasil dicatat (struktur model + hasil
  evaluasi) dan dibandingkan berdampingan; ekspor CSV. Riwayat hanya di memori.
- **Filter Attribute rentang**: syarat nilai numerik dalam [min, max] untuk kolom apa pun yang berisi
  angka, termasuk atribut yang tersimpan sebagai teks angka di XES.
- **Tab Event log**: seluruh event log aktif dalam satu tabel yang bisa diurutkan, dengan ekspor CSV.

---

## 1. Prasyarat & instalasi (Windows, Command Prompt)

Prasyarat:

- **Python 3.12** (terverifikasi 3.12.0). Cek: `python --version`.
- **Graphviz** (program sistem, bukan paket pip), dibutuhkan untuk menggambar Petri net dan Process Map.
  Unduh dari https://graphviz.org/download/, lalu pastikan folder `bin` Graphviz ada di **PATH**
  (installer Windows menawarkan opsi ini). Cek di terminal baru: `dot -V`.
- **Git** (opsional; bisa juga **Code → Download ZIP** di GitHub).

Langkah (Command Prompt, bukan PowerShell):

```bat
git clone https://github.com/laangid/ProcessMiningAnalyzer.git
cd ProcessMiningAnalyzer
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
```

- `requirements.txt` berisi paket yang dipakai langsung, dengan versi persis (PM4Py 2.7.23.15,
  PySide6 6.12.0, pandas 3.1.1, numpy, networkx, pytest). Instalasi butuh ±3–4 menit.
- Bila `pip install -r requirements.txt` gagal, pakai `pip install -r requirements-lock.txt`
  (hasil `pip freeze` dari instalasi bersih di Windows + Python 3.12.0).
- Setiap membuka terminal baru, aktifkan lagi venv: `venv\Scripts\activate` (muncul `(venv)` di awal baris).
- Cek instalasi (opsional): `python -m pytest -q` → semua test lulus.

## 2. Menjalankan

```bat
python main.py
```

**Dataset tidak disertakan di repo** (ukurannya besar). Unduh lalu simpan di folder `data/`:

| Log | Sumber | File |
|---|---|---|
| Sepsis Cases | https://data.4tu.nl/articles/dataset/Sepsis_Cases_-_Event_Log/12707639 | `sepsis_cases.xes.gz` (atau `.xes`) |
| BPI Challenge 2017 | https://data.4tu.nl/articles/dataset/BPI_Challenge_2017/12696884 (log aplikasi utama, **bukan** "Offer log") | `BPI Challenge 2017.xes.gz` |
| Log sintetis | sudah ada di repo | `data/synthetic_edge_cases.xes` (11 case, 44 event) |

File `.xes.gz` dibuka langsung tanpa di-extract. Lokasi `data/` hanya saran: file apa pun dipilih lewat
**Buka file XES...**.

## 3. Panduan per tab

Tab utama: **Import · Map · Statistics · Cases · Event log · Discovery · Evaluation · Perbandingan**.
Di bawah tab selalu ada **bar filter**: isi filter stack dan "X dari Y case (Z%) · N event". Semua tab
membaca **log aktif** (log setelah filter stack). Angka di layar memakai format Indonesia (`1.050`, `2,86%`, `21,90 hari`).

### 3.1 Import & mapping

1. **Buka file XES...** (tab Import atau **File → Buka file XES...**, `Ctrl+O`) → pilih `.xes`/`.xes.gz`.
   Parse berjalan di background (BPIC17 ±1 menit).
2. Panel mapping terisi otomatis dari atribut standar XES: **Case ID** `case:concept:name`, **Activity**
   `concept:name`, **Timestamp** `time:timestamp`, **Resource** `org:resource`. Ketiganya wajib;
   **Resource opsional** (Sepsis tidak punya `org:resource`; petakan `org:group` secara manual bila perlu).
   Header preview memakai nama kolom asli + penanda peran, mis. `concept:name (Activity)`.
3. Klik **Gunakan mapping**. Ringkasan menampilkan case, event, aktivitas, atribut, rentang waktu, dan
   atribut log (bila ada). File rusak memunculkan pesan dan tidak merusak log yang sedang aktif.

Mapping baru atau log baru mereset filter stack dan mengosongkan model serta hasil evaluasi.

### 3.2 Bar filter & dialog **Filter…**

Klik **Filter…** di bar filter. Kiri: daftar filter (diterapkan **atas → bawah**) dengan **Tambah ▾**,
**Hapus**, **Naik**, **Turun**, **Reset semua**. Kanan: editor filter terpilih (nilai dicentang di tabel,
**Cari…** mencari teks biasa, tidak peka huruf besar/kecil). Bawah: daftar masalah, **Apply**, **Batal**.
Dialog bekerja di salinan stack: **Batal** membuang perubahan. **Apply** berjalan di background.

| Tipe | Mode | Level |
|---|---|---|
| Attribute | keep selected | **[level event]** (memangkas trace) |
| Attribute | mandatory / forbidden | [level case] |
| Attribute rentang | keep selected (nilai numerik dalam [min, max]) | **[level event]** |
| Attribute rentang | mandatory / forbidden | [level case] |
| Endpoints | discard cases (nilai event pertama/terakhir, kolom apa pun kecuali timestamp) | [level case] |
| Follower | eventually / directly / never eventually / never directly; syarat atribut **sama**/**beda** opsional | [level case] |
| Timeframe | contained / intersecting / started / completed (UTC, inklusif) | [level case] |
| Variation | jumlah case per varian (min–max) | [level case] |
| Performance | durasi case atau jumlah event per case (min–max) | [level case] |
| Case subset | N case pertama menurut waktu mulai (bukan filter Disco) | [level case] |

- Setiap filter dihitung atas output filter di atasnya. Daftar nilai dan rentang default di editor diambil
  dari log **sebelum filter apa pun**, seperti Disco.
- Nilai dicocokkan **persis** (case-sensitive; `"20"` ≠ `20`). Nilai kosong bisa dipilih sebagai "(kosong)".
- **Attribute rentang** hanya menawarkan kolom yang semua nilai tidak-kosongnya berupa angka (kolom teks
  berisi angka dikonversi, mis. `"15000"` → 15000). Batas inklusif; salah satu batas boleh **Tanpa batas**.
  Nilai kosong dianggap di luar rentang dan jumlahnya ditampilkan sebagai catatan. Editor menampilkan
  "Rentang di log: min – max".
- Hasil 0 case diizinkan: bar menampilkan "0 dari Y case (0,00%)", view menampilkan pesan, tombol
  discovery dan evaluasi nonaktif.
- **File → Filter stack → Simpan...** menyimpan stack aktif ke file `.json` pilihan user.
  **Muat...** membuka stack di dialog **Filter…** (filter bermasalah ditandai ⚠); stack baru diterapkan
  setelah **Apply**. Tidak ada daftar resep bawaan.
- **File → Ekspor → Log aktif (XES)...** menulis log aktif ke `.xes.gz`/`.xes` (deterministik; atribut log
  `pma:source` dan `pma:filter_stack`). **File → Ekspor → … (CSV)...**: daftar case, daftar varian, log aktif.

CSV memakai format mesin (pemisah koma, desimal titik, UTF-8 dengan BOM, timestamp ISO 8601 UTC). Di Excel
berbahasa Indonesia jangan klik ganda file-nya; buka lewat **Data → From Text/CSV**, **File Origin**
*65001: Unicode (UTF-8)*, **Delimiter** *Comma*.

### 3.3 Map

Peta proses log aktif berupa **directly-follows graph** (panah A → B: B terjadi tepat setelah A pada case
yang sama). Peta bukan model formal dan tidak dipakai Discovery/Evaluation. Semua angka berasal dari
fungsi PM4Py.

- **Metrik**: Frekuensi absolut (default) / case; Performa mean / median / total / min / max (waktu antar
  aktivitas pada panah). Pada metrik performa, kotak aktivitas tetap menampilkan frekuensi absolut.
- Slider **Aktivitas** (default 100%): menyisakan aktivitas paling sering. Log diproyeksikan ke aktivitas
  itu lalu angka dihitung ulang, sehingga path lewat aktivitas tersembunyi **digabung**. Case yang semua
  aktivitasnya tersembunyi dilaporkan jumlahnya. Hitung dimulai saat slider dilepas.
- Slider **Path** (default 30%): hanya membuang panah yang jarang (filter DFG PM4Py); semua aktivitas yang
  tampil tetap terhubung dari start sampai end.
- Slider **bukan filter**: log aktif dan tab lain tidak berubah. Beda dengan Disco: Aktivitas 0% =
  **aktivitas** paling sering, bukan **varian** paling sering.
- Ekspor: **Ekspor PNG…** / **Ekspor SVG…** atau **File → Ekspor → Process Map**.
- BPIC17 butuh beberapa detik per posisi slider Aktivitas (posisi yang sudah dihitung diambil dari cache).

### 3.4 Statistics

Navigasi kiri **Global · Activity · Resource · Attribute**.

- **Global**: case, event, aktivitas, atribut, jumlah varian, rentang waktu, durasi case (rata-rata,
  median, min, max; hari), event per case.
- **Activity** / **Resource**: frekuensi event, % event, jumlah case yang memuat, % case. Resource
  menampilkan pesan bila kolom resource tidak dipetakan.
- **Attribute**: pilih atribut apa pun → tabel nilai (maks. 10.000 nilai teratas, dengan jumlah total).
  Nilai kosong tampil sebagai baris tersendiri.

Durasi case = event terakhir − event pertama **di log aktif**.

### 3.5 Cases

Daftar varian (**Complete log** + varian, urut jumlah case) → daftar case (case ID, jumlah event, start,
end, durasi; bisa dicari) → klik case → atribut case dan tabel event. Tombol **Ekspor CSV ▾**: daftar
case, daftar varian, log aktif.

### 3.5a Event log

Seluruh event log aktif dalam satu tabel: **#** (nomor urut di log aktif), Case ID, Activity, Timestamp
(UTC), Resource (bila dipetakan), lalu atribut lain. Klik judul kolom untuk mengurutkan (diurutkan di
background; klik **#** untuk kembali ke urutan log aktif). Tabel disiapkan saat tab dibuka dan disiapkan
ulang setelah filter berubah. Tombol **Ekspor CSV log aktif…** menulis seluruh log aktif.

### 3.6 Discovery

| Tombol | Fungsi PM4Py | Parameter |
|---|---|---|
| **Jalankan Alpha Miner** | `pm4py.discover_petri_net_alpha` | default |
| **Jalankan Heuristics Miner** | `pm4py.discover_petri_net_heuristics` | default PM4Py |
| **Jalankan Inductive Miner** | `pm4py.discover_petri_net_inductive` | `noise_threshold = 0.0` |

- Input = kolom case, activity, timestamp dari log aktif (event terurut timestamp, stable sort). Model
  PM4Py ditampilkan apa adanya: tanpa penyederhanaan (model Alpha boleh punya transition tanpa arc).
- **Satu model aktif.** Run baru menghapus model lama di awal; log aktif berubah → model dihapus dengan
  pesan "Model dihapus karena log aktif berubah … Jalankan ulang discovery."
- **Viewer**: roda mouse/tombol **−** **+** untuk zoom, drag untuk geser, **Fit** (tampilan awal), **100%**.
- **Panel info**: algoritma + parameter, marking (mis. `source: 1` → `sink: 1`), jumlah place /
  transition (berlabel + silent) / arc, transition tanpa arc masuk/keluar, log aktif saat run, waktu
  discovery & render, versi PM4Py.
- **Ekspor model** (kotak tombol **PNG…**, **SVG…**, **PNML…**, **Ringkasan run (JSON)…** di tab
  Discovery, atau **File → Ekspor → Model**): PNG 150 dpi, SVG, PNML, dan ringkasan run (format `ProcessMiningAnalyzer.run_summary` v1: versi, log,
  filter stack, struktur model, dan hasil evaluasi).

### 3.7 Evaluation

Kiri: info model, **Batas waktu per fungsi:** (detik, 10–3.600, default **120**; atau centang
**Tanpa batas**), tombol **Evaluasi model** dan **Hentikan evaluasi**, tabel lima dimensi, ringkasan,
diagnostik soundness. Kanan: gambar model aktif.

| Dimensi | Fungsi PM4Py (parameter default) |
|---|---|
| Soundness | `pm4py.check_soundness(net, im, fm)` → **Sound** / **Not Sound** + diagnostik |
| Fitness | `pm4py.fitness_token_based_replay` → `log_fitness` (+ rata-rata fitness trace, % trace fit) |
| Precision | `pm4py.precision_token_based_replay` |
| Generalization | `pm4py.generalization_tbr` |
| Simplicity | `pm4py.simplicity_petri_net` |

- Dihitung di proses Python terpisah, satu fungsi demi satu fungsi, urutan Simplicity → Fitness →
  Generalization → Precision → Soundness. Hasil muncul satu per satu.
- **Batas waktu** berlaku per fungsi: fungsi yang melewatinya dihentikan (N/A), fungsi sisanya tetap dihitung.
- **Hentikan evaluasi**: nilai yang sudah selesai tetap tampil ("hasil sebagian"), sisanya N/A
  "dihentikan pengguna".
- **N/A** berarti tidak ada nilai, **bukan 0**. Penyebabnya tertulis di kolom Keterangan: melebihi batas
  waktu, dihentikan pengguna, error PM4Py, hasil NaN, atau proses berhenti.
- **Soundness model Inductive Miner pada Sepsis** tidak selesai dalam batas waktu (bahkan 1 jam), jadi
  tampil N/A. Aplikasi tidak menulis "Sound" yang tidak berasal dari PM4Py, walaupun secara teori net IM
  sound. Pada log sintetis, IM menghasilkan **Sound**.
- Hasil evaluasi dihapus saat discovery baru dijalankan atau log aktif berubah.

### 3.8 Perbandingan

Setiap discovery yang berhasil menambah satu kolom "#n Algoritma" (baris = parameter: algoritma, log,
filter stack, case/event, struktur model, lalu lima metrik setelah evaluasi). Peringatan muncul bila
run memakai log/filter berbeda. **Hapus run terpilih**, **Kosongkan riwayat**, **Ekspor CSV…**. Riwayat
hanya di memori (hilang saat aplikasi ditutup) dan bukan model aktif.

## 4. Menjawab soal Tahap 1 dengan filter

Aplikasi tidak punya menu, tombol, atau preset per soal. Setiap soal dijawab dengan **merakit filter
generik** di dialog **Filter…** (seperti Disco), lalu membaca angkanya di bar filter dan tab
**Statistics → Global** (baris durasi rata-rata, dalam hari). Buka BPIC17 dulu di tab Import
(**Buka file XES...** → **Gunakan mapping**).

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

- Pada 11.15/11.18, *Keep selected* `complete` harus berada **di atas** Follower (pakai **Naik**/**Turun**),
  sehingga hanya event complete yang dihitung.
- Pada 11.18, pasangan event yang resource-nya kosong diabaikan (tidak dianggap "sama").
- Durasi 11.7 C–E sama dengan Tahap 1 karena filter level case mempertahankan trace utuh. Setelah
  *Keep selected* (11.15/11.18), durasi di Statistics dihitung dari trace yang sudah dipangkas
  (perilaku Disco). Soal 11.15/11.18 sendiri hanya menanyakan jumlah case.
- Nilai dicocokkan persis. Soal menulis "W_Assess Potential Fraud", di log tertulis
  `W_Assess potential fraud`. Pilih nilai dari daftar di dialog, jangan diketik ulang.
- Ketujuh resep juga tersedia sebagai file `docs/resep/*.json` (format `ProcessMiningAnalyzer.filter_stack`)
  untuk skrip verifikasi dan regression test. Aplikasi tidak memuatnya otomatis; bila ingin, file itu bisa
  dibuka lewat **File → Filter stack → Muat...** seperti file lain.

**Tahap 1 vs filter generik.** Ketujuh soal menghasilkan **himpunan case ID identik** dengan output versi
Tahap 1 (tag `tahap1-final`, dijalankan ulang 2 Des 2026). Untuk 11.15 dan 11.18, hasil 13 dan 3 case sama
dengan solusi Celonis di materi (Disco menghitung semua lifecycle sehingga angkanya berbeda). Rincian
perubahan dari Tahap 1: [`docs/revisi_tahap1.md`](docs/revisi_tahap1.md).

## 5. Eksperimen Exercise 11.10 (Sepsis)

Langkah reproduksi di GUI:

1. Import `sepsis_cases.xes.gz` → **Gunakan mapping** (tanpa filter: 1.050 case, 15.214 event).
2. Discovery → **Jalankan Alpha Miner** → tab Evaluation, batas 120 detik → **Evaluasi model** →
   **Ringkasan run (JSON)…** (kotak **Ekspor model** di tab Discovery).
3. Ulangi dengan **Jalankan Inductive Miner**.
4. Eksperimen pengganti: **Filter…** → **Tambah ▾ → Case subset**, N = 500 → **Apply**, lalu ulangi 2–3.

Hasil, konfigurasi, dan file bukti (JSON ringkasan run + SVG model):
[`docs/eksperimen/hasil_metrik.md`](docs/eksperimen/hasil_metrik.md).
Penjelasan arti setiap metrik dan perbandingan kedua model: [`docs/interpretasi.md`](docs/interpretasi.md).

## 6. Batasan yang diketahui

- **Soundness model Inductive Miner pada Sepsis tidak selesai** dalam batas waktu (woflan PM4Py macet di
  analisis ruang state); hasilnya N/A, bukan Sound/Not Sound.
- **BPIC17**: parse ±1 menit (bisa lebih lama di laptop memakai baterai), memori puncak ±2–3 GB. Evaluasi
  Alpha di BPIC17: precision ±113 detik, dekat dengan batas default 120 detik.
- **Timestamp kembar**: 96% case Sepsis punya event dengan timestamp sama. Urutannya mengikuti file
  (stable sort); urutan ini konsisten tetapi belum tentu urutan sebenarnya.
- Waktu hitung bergantung mesin dan kondisi daya; nilai metrik deterministik.
- Bug PM4Py 2.7.23.15 di `filter_df_keeping_spno_activities` (mengembalikan DataFrame tanpa filter)
  sengaja dihindari; aplikasi memakai proyeksi sendiri yang setara dengan filter Attribute *keep selected*.
- Tidak ada filter *trim*, time constraint, active/waiting time, atau metrik alternatif (alignment).

### Kalau gagal

| Gejala | Solusi |
|---|---|
| `pip install` gagal / paket tidak ditemukan | Pastikan **Python 3.12** (`python --version`); versi lain mungkin tidak punya wheel yang sesuai. Coba `pip install -r requirements-lock.txt`. |
| `python` tidak dikenali | Pakai `py -3.12`, atau pasang Python dengan opsi "Add to PATH". |
| `activate` diblokir | Pakai Command Prompt, bukan PowerShell. |
| Petri net/peta tidak tampil, pesan `dot` tidak ditemukan | Pasang Graphviz dan tambahkan folder `bin`-nya ke PATH, buka terminal baru, cek `dot -V`. |
| Tidak ada file Sepsis/BPIC17 | Dataset tidak ada di repo; unduh sesuai bagian 2. |

## 7. Struktur folder

```
ProcessMiningAnalyzer/
├── main.py                    # entry point GUI (satu-satunya cara memakai aplikasi)
├── requirements.txt           # dependency langsung, versi dipin
├── requirements-lock.txt      # pip freeze instalasi bersih (cadangan)
├── README.md
├── CLAUDE.md                  # aturan pengembangan (milik pemilik repo)
├── analyzer/                  # logika tanpa GUI (dipanggil GUI dan skrip verifikasi)
│   ├── loader.py              # parse XES via PM4Py (RawLog) + nama kolom standar
│   ├── mapping.py             # mapping kolom + normalisasi (log ternormalisasi)
│   ├── session.py             # LogSession: log, mapping, filter stack, log aktif, revision
│   ├── filters.py             # 8 tipe filter, filter stack, JSON filter_stack v1
│   ├── stats.py               # statistik Global/Activity/Resource/Attribute, varian, case
│   ├── core.py                # durasi case (hari)
│   ├── formatting.py          # format angka/waktu gaya Indonesia
│   ├── export.py              # ekspor CSV
│   ├── xes_export.py          # ekspor XES log aktif (deterministik)
│   ├── process_map.py         # Process Map: angka DFG dari PM4Py, slider, DOT
│   ├── discovery.py           # Alpha/Heuristics/Inductive Miner, pm4py_input, catatan run, tanda tangan struktur
│   ├── petri_render.py        # Petri net → DOT → SVG/PNG lewat Graphviz
│   ├── model_export.py        # ekspor model (SVG, PNG, PNML, ringkasan run JSON)
│   ├── evaluation.py          # soundness + 4 metrik di proses anak, batas waktu, hentikan
│   └── run_history.py         # riwayat run, tabel perbandingan, ekspor CSV
├── gui/                       # PySide6
│   ├── main_window.py         # jendela utama, menu, tab
│   ├── session.py             # SessionController: impor, mapping, Apply, job background
│   ├── worker.py              # background thread (QThreadPool)
│   ├── import_view.py         # tab Import
│   ├── filter_bar.py          # bar filter
│   ├── filter_dialog.py       # dialog Filter…
│   ├── value_picker.py        # pemilih nilai (centang + Cari…)
│   ├── log_profile_store.py   # info log & kolom numerik untuk editor filter (background + cache)
│   ├── map_controller.py      # hitung/render Process Map di background, cache
│   ├── map_view.py            # tab Map
│   ├── stats_controller.py    # statistik di background (Statistics & Cases)
│   ├── stats_view.py          # tab Statistics
│   ├── cases_view.py          # tab Cases
│   ├── event_log_view.py      # tab Event log
│   ├── discovery_view.py      # tab Discovery
│   ├── evaluation_controller.py # job evaluasi (memantau proses anak)
│   ├── evaluation_view.py     # tab Evaluation
│   ├── comparison_view.py     # tab Perbandingan
│   ├── graph_viewer.py        # viewer SVG (zoom, pan, Fit, 100%)
│   ├── table_model.py         # model tabel Qt untuk DataFrame
│   └── placeholder.py         # halaman/pesan pengganti
├── scripts/                   # alat pengembang (bukan mode aplikasi)
│   ├── inspect_log.py         # verifikasi headless: filter, statistik, discovery, evaluasi, peta
│   └── measure_gui.py         # pengukuran GUI offscreen
├── docs/
│   ├── progress.md            # catatan per sesi + checklist uji manual
│   ├── dokumentasi_teknis.md  # arsitektur, keputusan, pengujian
│   ├── interpretasi.md        # interpretasi metrik Sepsis
│   ├── revisi_tahap1.md       # catatan revisi Tahap 1
│   ├── eksperimen/            # bukti run final (JSON + SVG) + hasil_metrik.md
│   └── resep/                 # resep filter soal Tahap 1 (JSON); TIDAK dimuat aplikasi
├── tests/                     # pytest (GUI memakai Qt offscreen)
└── data/
    └── synthetic_edge_cases.xes   # log sintetis (dataset asli tidak di-commit)
```

## 8. Pengembangan

- Test: `python -m pytest -q` (test GUI memakai Qt offscreen, tanpa jendela).
- Verifikasi headless memakai modul `analyzer/` yang sama dengan GUI:
  ```bat
  python scripts\inspect_log.py data\sepsis_cases.xes.gz --discover inductive --evaluate --timeout 120
  python scripts\inspect_log.py "data\BPI Challenge 2017.xes.gz" --filters docs\resep\11_18.json --stats
  python scripts\inspect_log.py data\sepsis_cases.xes.gz --map --map-paths 30 --render hasil
  ```
- Pengukuran GUI offscreen: `python scripts\measure_gui.py <log.xes[.gz]>` (opsi `--map`).
- Log sintetis dibuat ulang dengan `python tests\synthetic_log.py <path_output.xes>` (path wajib; isi file
  di repo dikunci test, jangan ditimpa).
- Dokumen di `docs/`: [`progress.md`](docs/progress.md) (riwayat sesi), [`dokumentasi_teknis.md`](docs/dokumentasi_teknis.md),
  [`interpretasi.md`](docs/interpretasi.md), [`revisi_tahap1.md`](docs/revisi_tahap1.md),
  [`eksperimen/hasil_metrik.md`](docs/eksperimen/hasil_metrik.md), [`resep/`](docs/resep/).
- Versi Tahap 1 tersimpan di tag `tahap1-final`; versi akhir Tahap 2 di tag `tahap2-final`.

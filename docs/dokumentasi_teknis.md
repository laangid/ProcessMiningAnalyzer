# Dokumentasi Teknis — ProcessMiningAnalyzer 2.0.0

Dokumen ini untuk pemeriksa teknis. Isinya: arsitektur, alur data, keputusan implementasi yang memengaruhi
hasil, fungsi PM4Py yang dipakai, cara pengujian, dan batasan. Panduan pemakaian ada di [README](../README.md),
hasil eksperimen di [`eksperimen/hasil_metrik.md`](eksperimen/hasil_metrik.md), dan interpretasinya di
[`interpretasi.md`](interpretasi.md).

Lingkungan terverifikasi: Windows 11, Python 3.12.0, PM4Py 2.7.23.15, PySide6 6.12.0, pandas 3.1.1,
Graphviz 16.1.2.

## 1. Arsitektur

| Lapisan | Isi | Aturan |
|---|---|---|
| `analyzer/` | Semua logika: parse, mapping, filter, statistik, ekspor, discovery, evaluasi, Process Map | Tanpa import PySide6/`gui`. Bisa dipanggil dari GUI, test, dan skrip verifikasi |
| `gui/` | PySide6: jendela, tab, dialog, controller background | Hanya menyajikan; tidak menghitung angka sendiri |
| `scripts/` | `inspect_log.py` (verifikasi headless), `measure_gui.py` (pengukuran GUI offscreen) | Alat pengembang, bukan mode aplikasi; memanggil modul `analyzer/` yang sama |
| `tests/` | pytest, termasuk test GUI dengan Qt offscreen | |

Semua fitur dipakai dari satu aplikasi GUI (`python main.py`). Pekerjaan berat berjalan di background
(`QThreadPool`). Satu objek state pusat (`analyzer.session.LogSession`, dibungkus `gui.session.SessionController`)
menyimpan log mentah, mapping, log ternormalisasi, filter stack, dan **log aktif**. Setiap kali log aktif
berubah, `revision` naik dan semua view membaca ulang dari sana.

## 2. Alur data

```
file XES ──pm4py.read_xes──▶ RawLog (DataFrame mentah + atribut log)        analyzer/loader.py
   └─ mapping kolom (case ID, activity, timestamp wajib; resource opsional)  analyzer/mapping.py
        └─ log ternormalisasi (kolom standar + atribut asli, stable sort per timestamp)
             └─ filter stack (berurutan, atas → bawah)                        analyzer/filters.py
                  └─ LOG AKTIF (revision n) ──▶ Statistics · Cases · ekspor CSV/XES
                       └─ pm4py_input(log aktif): proyeksi 3 kolom, salinan baru per panggilan
                            ├─▶ Discovery (Alpha / Inductive Miner)           analyzer/discovery.py
                            ├─▶ Evaluation (proses anak spawn)                analyzer/evaluation.py
                            └─▶ Process Map (DFG PM4Py + proyeksi slider)      analyzer/process_map.py
```

Semua statistik, durasi case, discovery, evaluasi, dan peta memakai log aktif yang sama.

## 3. Keputusan yang memengaruhi hasil

1. **Urutan event.** Event di-*stable sort* per timestamp saat normalisasi. Event dengan timestamp sama
   (96% case Sepsis) mempertahankan urutan file. Test memastikan urutan ini terjaga sampai varian dan DFG.
2. **Proyeksi 3 kolom (`pm4py_input`).** PM4Py hanya menerima `case:concept:name`, `concept:name`,
   `time:timestamp` dari log aktif, sebagai DataFrame **baru per panggilan** (urutan baris dan indeks sama).
   Alasannya: (a) beberapa fungsi PM4Py menambah kolom ke DataFrame yang dioper (mis.
   `discover_petri_net_alpha`, `discover_dfg`, `discover_performance_dfg` menambah `start_timestamp`), jadi
   log aktif tidak boleh dioper langsung; (b) kedua algoritma dan semua metrik mendapat input yang identik.
   Test memeriksa log aktif tidak berubah (kolom, dtype, nilai, indeks) setelah discovery.
3. **Parameter default, tanpa tuning.** Alpha: default. Inductive Miner: `noise_threshold = 0.0` (ditulis
   eksplisit). Model hasil discovery tidak disederhanakan atau "diperbaiki", termasuk transition Alpha
   tanpa arc masuk/keluar.
4. **Satu model aktif, hasil lama tidak pernah tampil sebagai hasil baru.** Run discovery baru mengosongkan
   model lama di awal run. Log aktif berubah (Apply filter, mapping/log baru) → model dan hasil evaluasi
   dihapus dengan pesan. Hasil background diberi kunci `(revision log aktif, id model)`; hasil yang selesai
   setelah kuncinya berubah dibuang.
5. **Evaluasi di proses anak.** Fungsi evaluasi PM4Py bisa berjalan sangat lama dan thread Python tidak
   bisa dihentikan. Karena itu evaluasi berjalan di proses `multiprocessing` (context `spawn`) yang dipantau
   job background (polling ±100 ms):
   - payload `(pm4py_input, net, im, fm)` di-pickle sekali dan dikirim lewat `Pipe`; anak tidak meng-import
     PySide6/`gui`;
   - **batas waktu per fungsi** (default 120 s, 10–3.600 s, atau tanpa batas): lewat batas → `terminate()`,
     fungsi itu N/A, fungsi sisanya di proses baru;
   - **Hentikan evaluasi** membunuh proses anak; nilai yang sudah selesai tetap disimpan ("hasil sebagian");
   - waktu hitung yang dilaporkan = hanya panggilan fungsi PM4Py (diukur di anak).
6. **Urutan eksekusi metrik**: Simplicity → Fitness → Generalization → Precision → **Soundness**. Waktu
   precision bergantung ukuran log, sedangkan soundness selesai seketika (net tidak sound) atau tidak selesai
   sama sekali (net IM Sepsis, macet di woflan). Dengan soundness terakhir, timeout/Hentikan soundness tidak
   membatalkan metrik lain. Tampilan tetap urut Soundness, Fitness, Precision, Generalization, Simplicity.
7. **Membaca `check_soundness`.** Hasilnya bisa tuple `(bool, diagnostik)`. Status diambil dari elemen
   pertama secara eksplisit (tuple tidak dievaluasi sebagai `True`). Pesan diagnostik ada di dict dengan
   **kunci Enum** (`Outputs.DIAGNOSTIC_MESSAGES`), sehingga dicari lewat `getattr(k, "value", k) ==
   "diagnostic_messages"`. Bentuk lain → N/A "format hasil tidak dikenal". "Sound" hanya tampil bila
   berasal dari PM4Py.
8. **N/A, bukan 0.** Metrik yang gagal (timeout, dihentikan, crash, exception, NaN, format tak dikenal)
   tampil N/A + penyebab; di JSON `value: null` + `error_kind`. Data yang dibuang dan hasil kosong selalu
   dilaporkan dengan pesan.
9. **Process Map.** Semua angka dari fungsi PM4Py; yang dibuat sendiri hanya penyajian (DOT, warna, format).
   Slider Aktivitas memilih `k` aktivitas teratas dengan urutan yang sama dengan PM4Py
   `filter_dfg_on_activities_percentage`, lalu **memproyeksikan log aktif** ke aktivitas itu (logika sama
   dengan filter Attribute *keep selected*) dan menghitung ulang semua angka, sehingga aliran lewat
   aktivitas tersembunyi tergabung seperti di Disco. Slider Path memakai `filter_dfg_on_paths_percentage`
   dengan `keep_all_activities=True`. Slider tidak mengubah log aktif.
10. **Filter.** Semantik mengikuti Disco (Attribute, Follower, Endpoints, Timeframe, Variation, Performance)
    ditambah Case subset. Nilai dicocokkan persis; level event/case ditentukan mode. Implementasi
    vektorisasi pandas, atau filter PM4Py bila hasilnya identik dan tidak lebih lambat. Untuk Timeframe
    *intersecting* batasnya sengaja inklusif (PM4Py ketat).

## 4. Fungsi PM4Py yang dipakai

| Keperluan | Fungsi | Parameter |
|---|---|---|
| Parse XES | `pm4py.read_xes` | default |
| Filter Attribute (mandatory/forbidden) | `pm4py.filter_event_attribute_values` | `level="case"`, `retain` sesuai mode |
| Discovery Alpha | `pm4py.discover_petri_net_alpha` | default |
| Discovery Inductive | `pm4py.discover_petri_net_inductive` | `noise_threshold=0.0` |
| Gambar Petri net | `pm4py.visualization.petri_net.visualizer` → DOT, dirender Graphviz `dot` | default |
| Ekspor PNML | `pm4py.write_pnml` | default |
| Soundness | `pm4py.check_soundness(net, im, fm)` | default |
| Fitness | `pm4py.fitness_token_based_replay(log, net, im, fm)` | default |
| Precision | `pm4py.precision_token_based_replay(log, net, im, fm)` | default |
| Generalization | `pm4py.generalization_tbr(log, net, im, fm)` | default |
| Simplicity | `pm4py.simplicity_petri_net(net, im, fm)` | default (`arc_degree`) |
| Map: frekuensi edge, start/end | `pm4py.discover_dfg` | default |
| Map: performa edge | `pm4py.discover_performance_dfg` | `perf_aggregation_key="all"` |
| Map: frekuensi node | `pm4py.get_event_attribute_values` | `"concept:name"`; case frequency: `count_once_per_case=True` |
| Map: case frequency edge | `df_statistics.get_dfg_graph` | `measure="frequency"`, `keep_once_per_case=True` |
| Map: slider Path | `dfg_filtering.filter_dfg_on_paths_percentage` | `keep_all_activities=True` |

Progress bar tqdm PM4Py dimatikan (`PM4PY_SHOW_PROGRESS_BAR=False`, dipasang di awal `main.py` dan diwarisi
proses anak). Ini hanya memengaruhi tampilan terminal.

Satu fungsi PM4Py sengaja **tidak** dipakai: `filter_df_keeping_spno_activities` di PM4Py 2.7.23.15
mengembalikan DataFrame input tanpa filter (bug).

## 5. Pengujian

**Test otomatis**: 764 test (`python -m pytest -q`, ±4 menit), 31 file:

| Kategori | Jumlah | Contoh isi |
|---|---|---|
| Filter (7 tipe + stack + JSON) | 191 | semantik Disco, kasus tepi (nilai kosong, timestamp kembar, 0 case), jalur pandas vs PM4Py identik |
| Process Map | 132 | angka == PM4Py langsung, proyeksi slider == filter *keep selected*, DOT deterministik |
| GUI (Qt offscreen) | 177 | dialog Filter…, tab Map/Discovery/Evaluation, ekspor, penutupan app saat proses berjalan |
| Discovery + render/ekspor model | 60 | hasil == panggilan PM4Py langsung, log aktif tidak berubah, tanda tangan struktur |
| Format angka | 54 | gaya Indonesia, durasi |
| Evaluasi | 42 | nilai == panggilan PM4Py langsung, timeout, Hentikan, crash proses anak, NaN, tuple soundness |
| Import, mapping, session | 38 | file rusak, kolom wajib, impor gagal tidak merusak log aktif |
| Ekspor CSV & XES | 29 | format, round-trip XES, byte-identik |
| Statistik | 27 | Global/Activity/Resource/Attribute, varian |
| Resep Tahap 1 | 11 | `test_recipes.py`: `docs/resep/*.json` pada log sintetis, himpunan case ID + durasi dikunci |
| Kosmetik terminal | 3 | peringatan hash networkx dibungkam, env progress bar |

Prinsip utama: setiap angka yang berasal dari PM4Py diuji **sama persis** dengan memanggil fungsi PM4Py
langsung (discovery, kelima fungsi evaluasi, semua angka Process Map). Log sintetis
`data/synthetic_edge_cases.xes` (11 case, 44 event) angkanya dikunci test.

**Verifikasi di data asli**: `scripts/inspect_log.py` (headless, memakai modul `analyzer/` yang sama dengan
GUI) dipakai tiap sesi untuk BPIC17 dan Sepsis: angka Tahap 1 lewat `--filters docs/resep/*.json`, discovery
dan evaluasi Sepsis (`--discover … --evaluate`), dan Process Map (`--map`). Hasil per sesi tercatat di
[`progress.md`](progress.md).

**Uji manual GUI**: setiap sesi menghasilkan checklist "Lakukan / Cek" di `progress.md` yang dijalankan
pemilik repo. **Uji akhir 5 Des 2026** (commit `bb415a1`) lolos tanpa bug: log sintetis, Map Sepsis, Sepsis
Alpha/IM + subset 500 case, BPIC17 resep 11.7 C dan 11.18, menutup aplikasi saat peta dihitung.

**Uji instalasi bersih** (5 Des 2026): clone repo ke folder baru, venv Python 3.12.0 baru,
`pip install -r requirements.txt` (±3,5 menit, tanpa error) → 764 test lulus; `inspect_log.py` IM pada log
sintetis → Sound, 1,0000 / 0,7925 / 0,4823 / 0,6800; aplikasi start offscreen. `requirements-lock.txt` diambil
dari venv ini.

## 6. Batasan

- Soundness model Inductive Miner pada Sepsis tidak selesai dalam batas waktu (woflan PM4Py macet di analisis
  ruang state); hasilnya N/A, walaupun secara teori net IM sound.
- Semua metrik berbasis token replay sesuai instruksi; tidak ada metrik alignment.
- Timestamp kembar diurutkan menurut file; urutan ini konsisten tetapi belum tentu urutan sebenarnya.
- BPIC17: parse ±1 menit, memori puncak ±2–3 GB; precision Alpha ±113 s (dekat batas 120 s).
- Waktu hitung bergantung mesin dan kondisi daya; nilai metrik deterministik.
- Filter tanpa mode *trim*, time constraint, dan active/waiting time. Process Map tanpa durasi aktivitas
  (log satu timestamp per event).
- Process Map adalah DFG, bukan model formal; tidak dipakai discovery atau evaluasi.

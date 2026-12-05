# Interpretasi Hasil Evaluasi Model — Sepsis Cases (Exercise 11.10)

> Dokumen ini menjelaskan makna hasil soundness dan empat dimensi kualitas (fitness, precision, generalization, simplicity) untuk model Alpha Miner dan Inductive Miner pada Sepsis Cases Event Log. Semua angka berasal dari aplikasi ProcessMiningAnalyzer (PM4Py 2.7.23.15, parameter default). Angka final dan konfigurasinya tercatat di [`docs/eksperimen/hasil_metrik.md`](eksperimen/hasil_metrik.md) beserta file JSON ringkasan run dari aplikasi.

## 1. Ringkasan

| Dimensi | Alpha Miner | Inductive Miner (`noise_threshold = 0.0`) |
|---|---|---|
| Soundness | **Not Sound** (bukan workflow net) | **N/A**: melebihi batas waktu 120 detik |
| Fitness (`log_fitness`) | 0,2659 | 1,0000 |
| Precision | 0,4426 | 0,2576 |
| Generalization | 0,9132 | 0,9025 |
| Simplicity | 0,4783 | 0,6224 |

Log: seluruh Sepsis Log (1.050 case, 15.214 event, 16 aktivitas), tanpa filter, log dan preprocessing identik untuk kedua algoritma.

**Kesimpulan singkat.** Model Alpha **tidak layak dipakai**: tidak sound dan hanya sebagian kecil perilaku log yang bisa diputar ulang. Model Inductive Miner **memutar ulang seluruh log** tetapi **terlalu permisif**: model mengizinkan banyak perilaku yang tidak pernah terjadi (precision rendah). Ini contoh nyata *trade-off* fitness vs precision di Bab 11.

## 2. Cara PM4Py mengukur setiap dimensi

Rumus di bawah dibaca langsung dari source PM4Py 2.7.23.15. Penjelasan ini penting karena beberapa angka hanya bisa dibaca dengan benar bila cara hitungnya diketahui.

| Dimensi | Fungsi | Cara hitung (ringkas) | Source |
|---|---|---|---|
| Soundness | `check_soundness` | Analisis **woflan**: cek apakah net adalah workflow net (tepat satu source place dan satu sink place, setiap node berada di jalur source → sink), lalu cek *option to complete*, *proper completion*, dan *tidak ada transition mati* lewat analisis ruang state. Berhenti pada pemeriksaan pertama yang gagal. | `algo/analysis/woflan` |
| Fitness | `fitness_token_based_replay` | Token replay: `log_fitness = 0,5·(1 − Σmissing/Σconsumed) + 0,5·(1 − Σremaining/Σproduced)` atas seluruh trace. 1 = semua trace bisa diputar tanpa token hilang/tersisa. | `algo/evaluation/replay_fitness/variants/token_replay.py` |
| Precision | `precision_token_based_replay` | *Escaping edges*: untuk setiap prefix log, bandingkan aktivitas yang **diizinkan model** dengan aktivitas yang **benar-benar terjadi** di log setelah prefix itu. `precision = 1 − Σescaping/Σdiizinkan`. **Hanya prefix yang bisa diputar ulang (fit) yang ikut dihitung.** | `algo/evaluation/precision/variants/etconformance_token.py` |
| Generalization | `generalization_tbr` | `1 − (Σ 1/√n_t + jumlah transition yang tidak pernah aktif) / jumlah transition`, dengan n_t = berapa kali transition t aktif saat token replay. Makin sering setiap transition dipakai, makin tinggi. | `algo/evaluation/generalization/variants/token_based.py` |
| Simplicity | `simplicity_petri_net` (default `arc_degree`) | `1 / (1 + max(rata-rata derajat node − 2, 0))`, derajat = jumlah arc masuk + keluar setiap place dan transition (termasuk silent). Tidak menghitung jumlah node. | `algo/evaluation/simplicity/variants/arc_degree.py` |

## 3. Model Alpha Miner

Struktur: 6 place, 16 transition (semua berlabel), 34 arc. **6 transition tidak punya arc masuk** dan 2 tidak punya arc keluar. Marking `start: 1` → `end: 1`.

- **Soundness: Not Sound.** Diagnostik PM4Py: `Input is ok.` → `Petri Net is a not a worflow net.` Net gagal di syarat paling dasar. Transition tanpa arc masuk tidak berada di jalur dari source place, dan secara perilaku bisa menyala kapan saja tanpa token. Penyebabnya adalah keterbatasan Alpha Miner. Alpha hanya membentuk place dari pola hubungan sebab-akibat yang ketat. Pola yang banyak muncul di Sepsis (loop pendek seperti Leucocytes ↔ CRP dan aktivitas yang berulang, urutan yang sangat bervariasi; 846 varian dari 1.050 case) tidak membentuk pola itu, sehingga sebagian aktivitas tidak mendapat place masuk.
- **Fitness 0,2659** (rata-rata fitness per trace 0,2940; **0% trace** cocok sempurna). Saat replay banyak token yang hilang dan tersisa: model tidak bisa menjelaskan perilaku nyata di log.
- **Precision 0,4426.** Angka ini **tidak bisa dibaca sebagai "Alpha lebih presisi daripada IM"**. PM4Py hanya menghitung precision dari prefix yang fit. Karena tidak ada trace Alpha yang fit penuh, angka ini hanya mencerminkan sebagian kecil perilaku (prefix-prefix awal yang masih bisa diputar).
- **Generalization 0,9132.** Tinggi karena rumusnya hanya melihat seberapa sering setiap transition aktif saat replay. Token replay tetap "menembakkan" transition walau tokennya kurang, dan log berisi 1.050 case, sehingga setiap transition aktif berkali-kali. **Angka ini tidak berarti model Alpha menggeneralisasi perilaku proses dengan baik.**
- **Simplicity 0,4783.** 22 node dan 34 arc → rata-rata derajat 3,09 → 1/(1 + 1,09) = 0,4783. Banyak arc per node karena place start dan end terhubung ke banyak transition.

## 4. Model Inductive Miner

Struktur: 39 place, 50 transition (16 berlabel + 34 silent), 116 arc. Semua transition terhubung (0 tanpa arc masuk/keluar). Marking `source: 1` → `sink: 1`.

- **Soundness: N/A (melebihi batas waktu 120 detik).** PM4Py tidak menyelesaikan pemeriksaan dalam batas waktu aplikasi. Dalam percobaan di luar aplikasi dengan waktu 1 jam pun pemeriksaan tidak selesai. Woflan melewati tahap "workflow net" dan "S-coverability" dalam < 1 detik, lalu berhenti lama di tahap pembentukan *minimal coverability graph* untuk memeriksa transition mati. Net dengan 34 silent transition dan banyak paralelisme membuat ruang state sangat besar.
  - Secara teori, Inductive Miner membangun net dari *process tree*, sehingga hasilnya **sound secara konstruksi**. Namun aplikasi hanya menampilkan hasil dari PM4Py. Karena PM4Py tidak menyelesaikan pembuktian, status yang jujur adalah **N/A**, bukan "Sound".
  - Sebagai pembanding, pada log sintetis kecil (11 case) PM4Py menyelesaikan pemeriksaan model Inductive Miner dengan hasil **Sound**.
- **Fitness 1,0000** (100% trace cocok sempurna). Inductive Miner dengan `noise_threshold = 0.0` menjamin setiap trace di log bisa diputar ulang.
- **Precision 0,2576.** Rendah: setelah sebuah prefix, model sering mengizinkan banyak aktivitas yang tidak pernah terjadi di log. Penyebabnya, pola tidak teratur di Sepsis diubah menjadi blok paralel dan loop dengan banyak silent transition (untuk melewati atau mengulang aktivitas). Model jadi mendekati *flower model*: memutar ulang semua trace, tetapi juga banyak trace lain. Model ini **underfitting**.
- **Generalization 0,9025.** Tinggi dengan alasan yang sama seperti Alpha (berbasis frekuensi, log besar). Sedikit lebih rendah karena silent transition tertentu jarang dipakai.
- **Simplicity 0,6224.** 89 node dan 116 arc → rata-rata derajat 2,61 → 1/(1 + 0,61) = 0,6224. **Lebih tinggi dari Alpha walaupun net-nya jauh lebih besar**, karena rumus PM4Py hanya melihat rata-rata arc per node, bukan jumlah node. Secara visual model IM justru lebih rumit.

## 5. Perbandingan (di luar aplikasi)

- **Fitness vs precision**: Alpha rendah di keduanya (angka precision-nya pun tidak representatif). IM sempurna di fitness tetapi rendah di precision. Tidak ada model yang seimbang; IM lebih berguna karena setidaknya sound secara konstruksi dan menjelaskan seluruh log.
- **Generalization** tidak membedakan kedua model secara berarti di log ini, dan sebaiknya tidak dibandingkan antar-log (nilainya naik seiring ukuran log).
- **Simplicity** perlu dibaca bersama ukuran net: angka IM lebih baik, tetapi model IM 4× lebih besar.

## 6. Eksperimen pengganti: subset 500 case

Sesuai protokol (subset berbasis case bila eksperimen penuh tidak selesai, identik untuk kedua algoritma), kedua algoritma juga dijalankan pada **500 case pertama menurut waktu mulai** (filter Case subset; 7.090 event).

| Dimensi | Alpha | Inductive Miner |
|---|---|---|
| Soundness | Not Sound | **N/A**: melebihi batas waktu 120 detik |
| Fitness | 0,2113 | 1,0000 |
| Precision | 0,3543 | 0,2819 |
| Generalization | 0,8706 | 0,8851 |
| Simplicity | 0,5111 | 0,6216 |

Polanya sama dengan log penuh. Generalization turun sedikit pada kedua model karena log lebih kecil, sesuai sifat rumusnya. Soundness model IM subset (41 place, 51 transition termasuk 35 silent) juga tidak selesai dalam 120 detik, sehingga tetap N/A: memperkecil log tidak membantu karena yang mahal adalah analisis ruang state net, bukan ukuran log. Angka subset berasal dari `scripts/inspect_log.py` (lihat [`hasil_metrik.md`](eksperimen/hasil_metrik.md) bagian 4).

## 7. Ancaman validitas

1. **Timestamp kembar**: 96% case Sepsis punya event dengan timestamp sama. Urutan event dengan timestamp sama mengikuti urutan di file (stable sort). Aplikasi menjaga urutan ini konsisten untuk kedua algoritma, tetapi tidak bisa menjamin urutan itu mencerminkan urutan sebenarnya. Hubungan directly-follows, dan karena itu model Alpha khususnya, dipengaruhi hal ini.
2. **Soundness IM tidak diketahui oleh PM4Py** dalam batas waktu; kesimpulan "sound" hanya dari teori.
3. **Waktu hitung bergantung mesin** (laptop, kondisi daya). Nilai metrik deterministik: dua run berturut-turut memberi angka identik.
4. Semua metrik berbasis **token replay** (sesuai instruksi). Metrik berbasis alignment bisa memberi angka berbeda, terutama untuk model yang tidak fit seperti Alpha.
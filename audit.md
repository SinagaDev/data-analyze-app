# Audit Nominatif Analyst Desktop

**Tanggal penyusunan:** 7 Desember 2026
**Repository:** `data-analyze-app`
**Versi source saat diperiksa:** 0.1.30
**Status dokumen:** peta awal berdasarkan dokumentasi dan source; bukan hasil audit performa atau verifikasi native menyeluruh.

## Tujuan

Dokumen ini menjelaskan alur bisnis dan stack aplikasi saat ini serta menyediakan prompt audit menyeluruh. Fokus audit adalah membuat proses lebih efektif, efisien, cepat, mudah dipahami, dan andal **tanpa mengubah flow bisnis**.

## Gambaran Aplikasi

Nominatif Analyst Desktop adalah aplikasi desktop lokal untuk memeriksa dan menganalisis laporan nominatif LPBBTI/Pindar. Pengguna memilih CSV/XLSX, folder lokal, atau sumber SharePoint publik yang didukung; meninjau dan mengimpor data; lalu memeriksa hasil analisis bulanan dan mengekspor data bila diperlukan.

Aplikasi ini bukan addon Odoo.

## Alur Bisnis Saat Ini

1. **Buka aplikasi dan mulai sesi baru.** Aplikasi menyiapkan layanan dan database sesi lokal. Data sesi sebelumnya dibersihkan ketika aplikasi dibuka kembali, sehingga pengguna perlu mengimpor data lagi.
2. **Pilih sumber data.** Pengguna memilih satu atau beberapa file CSV/XLSX, folder lokal, atau tautan publik SharePoint. Pemindaian folder mencakup subfolder. Tautan yang memerlukan login tidak termasuk dukungan yang dijanjikan.
3. **Temukan dan tinjau file.** Aplikasi memeriksa kandidat file, tipe, ukuran, hash, metadata petunjuk platform/periode, sheet dan kolom. Pengguna dapat menentukan atau mengoreksi platform, periode, sheet dan mapping kolom yang belum pasti.
4. **Validasi dan preview.** Aplikasi memeriksa header, nilai, format dan peringatan. Pengguna dapat meninjau masalah serta mengunduh laporan validasi. File sumber tidak seharusnya dimodifikasi.
5. **Konfirmasi impor.** Setelah dikonfirmasi, file diproses melalui antrean impor. Data submission dan baris pinjaman disimpan dalam database sesi, dengan informasi sumber untuk penelusuran. Analisis menggunakan submission committed.
6. **Tinjau dashboard bulanan.** Pengguna memilih periode/platform, melihat skenario analisis yang tersedia, membuka rincian lender, borrower atau pinjaman, serta memeriksa bukti dan cakupan data.
7. **Ekspor bila diperlukan.** Source saat ini menyediakan workbook dashboard XLSX dengan sheet Dashboard, Cakupan, Ringkasan, Lender KOL, Borrower, dan Pinjaman, serta ekspor pinjaman CSV. Workbook dashboard menambahkan KPI, matriks TWP/NPF, komposisi lender per platform, grafik donat, dan tabel borrower. Sheet Dashboard mengikuti tampilan Dashboard dan memuat NIK lengkap; sheet rincian Borrower dan Pinjaman tetap menggunakan referensi tersamarkan. Data sesi dimulai kembali dari kosong saat aplikasi dibuka ulang.

## Empat Skenario Bisnis yang Harus Dipertahankan

1. **TWP 90.** Jumlah outstanding pada pinjaman dengan DPD lebih dari 90 hari dibagi total outstanding yang masuk perhitungan. PRD mendefinisikan batas DPD sebagai `> 90`; perlakuan nilai outstanding yang tidak valid/negatif serta denominator harus diaudit terhadap implementasi dan hasil yang disetujui.
2. **NPF Gross.** Outstanding KOL 3–5 dibagi outstanding dengan KOL valid 1–5. Baris dengan KOL kosong/tidak valid memengaruhi cakupan dan perlu ditampilkan dengan jelas.
3. **Porsi lender dan distribusi KOL.** Porsi outstanding lender dihitung terhadap total outstanding platform. Rincian KOL menampilkan nominal dan porsi berdasarkan outstanding, serta jumlah loan/borrower sesuai denominator yang ditampilkan. Pengguna dapat menelusuri bukti pinjaman.
4. **Eksposur borrower dan perbedaan KOL.** Borrower disertakan bila memenuhi minimal satu kondisi: outstanding positif pada lebih dari 3 platform; total outstanding lintas platform lebih dari Rp100 juta; atau memiliki pinjaman KOL 3, 4, atau 5. Daftar juga mendukung pemeriksaan variasi KOL dalam satu platform dan antarplatform. Identitas ditampilkan tersamarkan; pencocokan lintas platform harus mengikuti aturan kunci yang disetujui.

## Tech Stack

| Bagian | Teknologi dan tanggung jawab |
|---|---|
| Desktop shell/lifecycle | Tauri 2 dan Rust stable; membuka window, mengelola lifecycle aplikasi, memilih file/folder, dan menjalankan sidecar. Cargo menetapkan minimum Rust 1.94. |
| Antarmuka | Svelte 5, TypeScript 6, Vite 8; layar impor, review, dashboard, submissions, pengaturan, dan interaksi pengguna. |
| Bridge desktop | API Tauri untuk native picker/dialog dan fungsi desktop; bridge frontend ke layanan lokal berada di `src/lib/desktop.ts`. |
| Analisis/API lokal | Python 3.12+, FastAPI, Pydantic dan Uvicorn; menangani discovery, validasi, impor, analisis, ekspor, job dan API lokal. |
| Database sesi | DuckDB 1.4.1 tertanam pada proses Python; menyimpan sumber/submission, loans, analysis runs dan audit events untuk sesi lokal. |
| CSV/XLSX | Modul Python `csv` dan `openpyxl`; mendukung parsing dan ekspor spreadsheet. |
| Packaging sidecar | PyInstaller membungkus backend Python untuk dijalankan sebagai sidecar Tauri. Build memakai `uv` dan lockfile backend. |
| Target desktop | macOS dan Windows; setiap OS/arsitektur memerlukan artefak yang sesuai. Build tidak otomatis membuktikan installer native berjalan benar. |

Alur komunikasi utama: **Tauri window → Svelte UI → API lokal FastAPI di loopback → DuckDB**. Tauri mengawasi proses sidecar Python. Backend menangani akses database; frontend tidak seharusnya membuka DuckDB secara langsung.

## Dua Update Terbaru yang Sudah Dicatat

Pemeriksaan branch `main` menemukan dua commit terbaru pada 7 Desember 2026:

1. **`65d3789` — `[IMP] desktop: export dashboard worksheet view` (versi 0.1.29).** Ekspor dashboard XLSX diperluas dengan sheet Dashboard yang memuat KPI, matriks TWP/NPF, komposisi lender per platform dan grafik donat, serta tabel borrower. Workbook juga menyediakan sheet Cakupan, Ringkasan, Lender KOL, Borrower, dan Pinjaman dengan tabel/filter untuk rincian. Request ekspor membawa pilihan platform matriks. Ekspor Dashboard menampilkan nama dan NIK borrower sebagaimana ditampilkan pada dashboard lokal; sheet rinci Borrower dan Pinjaman memakai referensi identitas tersamarkan.
2. **`32d3809` — `[FIX] desktop: repair styled dashboard export` (versi 0.1.30).** Perbaikan membuat sel bergaya pada worksheet dibuat dengan worksheet yang benar sebagai induknya (`WriteOnlyCell(sheet, ...)`), termasuk sel judul dan header. Update ini juga menyelaraskan versi frontend/Tauri ke 0.1.30.

Kedua commit mengubah jalur ekspor; alur bisnis utama impor → konfirmasi → analisis → tinjau tetap sama. Kedua commit tidak mengubah berkas test, jadi keberadaan perubahan ini sendiri bukan bukti bahwa workbook terbaru sudah dibangun, dibuka, direkonsiliasi, atau diuji pada aplikasi native.

**Titik audit yang ditambahkan:**

- Pastikan pilihan platform, cakupan matriks, denominator dan angka pada Dashboard XLSX cocok dengan dashboard UI serta endpoint sumbernya.
- Verifikasi data NIK penuh pada sheet Dashboard: pastikan sesuai keputusan akses/privasi, tujuan pengguna, label peringatan, dan cakupan file ekspor yang dipilih.
- Periksa bahwa sheet detail tetap termasking, formula injection tetap ditangani, dan ekspor tetap melindungi file sumber serta data aplikasi.
- Ukur waktu dan peak memory saat membuat workbook dengan chart dan tabel besar; buka hasilnya dengan Excel/LibreOffice pada target yang relevan dan periksa sheet, filter, chart, format angka, serta batas baris.
- Verifikasi bug sel bergaya sudah teratasi pada build saat ini; jangan menyamakan commit fix dengan bukti runtime.

## Batas dan Catatan Verifikasi

- README menyebut CSV/XLSX, impor folder, dashboard, dan sumber SharePoint publik; fitur dan batasannya perlu dibuktikan dari source dan pengujian saat audit.
- `PRD.md` mencakup ketentuan produk serta konteks historis. Jika bagian-bagiannya bertentangan, auditor harus mengidentifikasi konflik dan mengutamakan instruksi desktop terkini dan keputusan bisnis yang dikonfirmasi.
- `docs/implementation-status.md` berisi status bertanggal dan bukti dari tahap pengembangan sebelumnya. Status tersebut bukan bukti otomatis bahwa source terbaru atau installer saat ini memiliki kondisi yang sama.
- Uraian ini berasal dari pemeriksaan dokumentasi dan source. Tidak ada benchmark, verifikasi Windows, atau audit runtime native yang dilakukan saat dokumen ini disusun.

## Prompt Audit Menyeluruh

Salin prompt berikut untuk menjalankan audit terhadap repository ini.

```text
Lakukan audit menyeluruh terhadap aplikasi Nominatif Analyst Desktop di repository ini.

TUJUAN
Temukan cara membuat seluruh proses lebih efektif, efisien, cepat, mudah dipahami, dan andal, TANPA MENGUBAH FLOW BISNIS yang sudah berlaku.

Batas utama:
- Jangan mengubah urutan tahap bisnis, peran pengguna, aturan persetujuan impor, definisi metrik, filter, kriteria borrower, arti status, isi hasil, atau format bukti bisnis.
- Jangan menambah, menghapus, atau menggabungkan skenario analisis.
- Jangan mengubah hasil historis atau menyarankan optimasi yang dapat menghasilkan angka berbeda tanpa menyebutkan perbedaan itu secara eksplisit.
- Optimasi boleh menyentuh implementasi, query, parsing, concurrency, caching, rendering, pemakaian memori, penanganan error, navigasi, atau pengurangan langkah teknis yang tidak mengubah keputusan dan kontrol bisnis.
- Jangan mengubah file atau membuat commit selama audit. Berikan temuan dan rekomendasi terlebih dahulu.

KONTEKS PRODUK
Ini aplikasi desktop lokal untuk memeriksa laporan nominatif LPBBTI/Pindar. Alur umumnya:
1. Pengguna membuka aplikasi dan memulai sesi analisis lokal.
2. Pengguna memilih file CSV/XLSX, folder lokal, atau sumber SharePoint yang didukung.
3. Aplikasi menemukan file, meminta/menampilkan metadata platform dan periode, memeriksa struktur dan isi, lalu memberi kesempatan untuk meninjau dan memvalidasi.
4. Pengguna mengonfirmasi impor.
5. Aplikasi menyimpan data submission dan menjalankan analisis untuk periode yang relevan.
6. Pengguna meninjau dashboard, filter dan bukti, kemudian mengekspor hasil bila diperlukan.
7. Data sesi dibersihkan ketika aplikasi dibuka kembali; pengguna mengimpor data lagi.

Empat skenario bisnis yang harus dipertahankan:
1. TWP 90: outstanding dengan DPD > 90 hari dibagi total outstanding yang masuk perhitungan.
2. NPF Gross: outstanding KOL 3–5 dibagi outstanding dengan KOL valid 1–5.
3. Porsi lender terhadap outstanding platform dan distribusi outstanding/pinjaman/borrower berdasarkan KOL.
4. Eksposur borrower: memenuhi setidaknya satu kondisi, yaitu outstanding positif pada lebih dari 3 platform, total outstanding lintas platform > Rp100 juta, atau memiliki pinjaman KOL 3/4/5. Daftar mendukung pemeriksaan perbedaan KOL dalam satu platform dan antarplatform, dengan identitas tersamarkan.

PERIKSA SUMBER DAN BUKTI
- Baca README, PRD desktop, status implementasi, konfigurasi build, kode frontend, bridge API, backend, database, parser/importer, analitik, ekspor, tests, CI/release workflow, dan dokumentasi relevan.
- Gunakan ../data-analyze sebagai pembanding perilaku web jika repository tersebut tersedia. Perlakukan source dan dokumen sebagai bukti berbeda; jangan menganggap salah satunya otomatis benar jika bertentangan.
- Bedakan requirement normatif, keputusan bisnis yang sudah dikonfirmasi, asumsi, implementasi source saat ini, test otomatis, dan bukti menjalankan aplikasi.
- Periksa semua entry point dan alur sampai penyimpanan, query analitik, bukti drilldown, serta ekspor. Ikuti pemanggil fungsi penting dan jangan berhenti pada nama fitur atau deskripsi README.
- Jika akses ke aplikasi native, OS lain, data nyata, atau repo pembanding tidak tersedia, catat batas verifikasinya secara eksplisit.
- Jangan menampilkan NIK, nama, token, secret, atau data pribadi dalam laporan audit.

CAKUPAN AUDIT
1. Alur pengguna dan friksi
   - Petakan layar, tindakan, status, kesalahan, percabangan, dan titik tunggu dari buka aplikasi sampai ekspor.
   - Temukan pengulangan input, navigasi membingungkan, progres yang tidak jelas, error yang sulit dipulihkan, dan pekerjaan manual yang tidak perlu.
   - Pastikan usulan UX tidak mengubah titik konfirmasi atau kontrol bisnis.

2. Ketepatan data dan aturan bisnis
   - Verifikasi definisi TWP 90, NPF Gross, lender/KOL, syarat borrower, pencocokan borrower, periode, platform, submission current, data kosong/tidak valid, outstanding negatif, duplikasi, dan batas ambang.
   - Cocokkan rumus antara PRD, frontend, backend, ekspor dan tests.
   - Periksa pembilang/penyebut, cakupan data, batas > versus >=, pembulatan, nilai nol, denominasi mata uang, serta hasil ketika input parsial.
   - Pastikan optimasi tidak mengubah hasil, urutan bukti, filter atau cakupan.

3. Performa dari ujung ke ujung
   - Ukur atau telusuri waktu startup, scanning folder, hashing, download, parsing CSV/XLSX, review, commit, analisis, query dashboard, pagination, rendering UI, dan ekspor XLSX terbaru termasuk pembentukan chart/tabel serta penggunaan memori.
   - Identifikasi query berulang, full-table scans, agregasi mahal, N+1 request, duplikasi parsing, hashing berulang, blocking UI, serialisasi besar, penggunaan memori/disk berlebih, serta antrean yang menghambat pekerjaan.
   - Gunakan data sintetis yang representatif dan jelaskan ukuran data, mesin, metode, jumlah pengulangan, p50/p95 bila relevan, RAM, dan batas pengukuran.
   - Jangan mengarang angka benchmark. Jika belum dapat mengukur, nyatakan hipotesis dan cara mengukurnya.

4. Keandalan dan integritas
   - Periksa transaksi dan rollback, impor parsial, retry/cancel, duplikasi, perubahan file saat diproses, penutupan aplikasi saat job berjalan, crash/restart, sesi stale, konsistensi hasil analisis, serta pembaruan dashboard setelah data berubah.
   - Periksa batas ukuran file, workbook rusak/berbahaya, format/encoding/delimiter/locale, nilai numerik ekstrem, dan pelaporan baris yang ditolak.
   - Periksa job state, progress, timeout, error handling dan apakah data sumber selalu tidak diubah.

5. Privasi dan keamanan
   - Periksa pemrosesan data pribadi, penyamaran identitas (termasuk NIK lengkap pada sheet Dashboard hasil ekspor), pencocokan lintas platform, penyimpanan lokal, file staging, log/audit, ekspor, clipboard, token, localhost API, CORS/origin/Host checks, Tauri capabilities, file picker, URL SharePoint, redirect, path traversal, dan dependensi.
   - Pastikan rekomendasi tidak membuat identitas mentah lebih mudah diakses atau data lebih lama tersimpan.
   - Jangan menguji terhadap layanan eksternal atau data produksi tanpa izin eksplisit.

6. Kualitas arsitektur dan pemeliharaan
   - Jelaskan batas antara Tauri/Rust, Svelte, Python/FastAPI, DuckDB, dan sistem packaging.
   - Cari duplikasi aturan, modul/fungsi terlalu besar, coupling, kontrak API lemah, konfigurasi/version drift, migrasi skema, logging/diagnostik, dan gap test.
   - Periksa build macOS dan Windows secara terpisah; bedakan bukti compile, installer, launch native, dan penggunaan alur nyata.
   - Laporkan dependensi dan risiko supply chain yang relevan tanpa menambah dependency sebagai solusi default.

FORMAT HASIL
A. Ringkasan eksekutif: kondisi sistem dan 5 prioritas utama.
B. Peta flow bisnis saat ini: tiap tahap, aktor, input, keputusan, output, serta aturan bisnis yang tidak boleh berubah.
C. Peta arsitektur dan stack: komponen, tanggung jawab, komunikasi, penyimpanan dan siklus hidup.
D. Tabel temuan:
   - ID dan severity (P0–P3)
   - kategori
   - lokasi file dan baris
   - bukti yang dapat ditelusuri
   - dampak pengguna/bisnis
   - frekuensi atau kondisi pemicu
   - akar masalah
   - rekomendasi terkecil yang berpotensi menyelesaikan masalah
   - risiko rekomendasi terhadap flow dan hasil
   - keyakinan temuan
E. Peta bottleneck berurutan menurut dampak: baseline terukur atau cara verifikasi.
F. Rencana perbaikan bertahap:
   - quick wins tanpa perubahan flow bisnis
   - perbaikan menengah
   - pekerjaan struktural
   Untuk tiap usulan tulis manfaat, ukuran keberhasilan, risiko, biaya relatif, dependency, dan cara rollback.
G. Matriks requirement-to-code-to-test untuk 4 skenario, impor, privasi, ekspor, dan lifecycle.
H. Daftar gap verifikasi native macOS/Windows dan gap bukti yang masih perlu diperoleh.
I. Kesimpulan eksplisit bahwa flow bisnis, keputusan pengguna, rumus, cakupan, dan hasil akan tetap sama untuk setiap rekomendasi optimasi yang diajukan.

Aturan kualitas:
- Semua temuan harus punya bukti kode/dokumen/test atau label “hipotesis yang perlu diverifikasi”.
- Jangan menyebut “lambat”, “aman”, “berfungsi”, atau “selesai” tanpa konteks ukuran atau bukti.
- Tandai konflik antara PRD, source, test, dokumentasi, dan aplikasi berjalan.
- Prioritaskan masalah yang berdampak ke waktu kerja, kegagalan, salah hitung, kehilangan data, atau privasi.
- Hindari refactor kosmetik dan migrasi teknologi tanpa manfaat yang dapat diukur.
- Tulis laporan dalam Bahasa Indonesia yang jelas dan langsung.
```

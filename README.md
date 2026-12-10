<p align="center">
  <img src="src-tauri/icons/icon.png" width="96" alt="Ikon Nominatif Analyst">
</p>

<h1 align="center">Nominatif Analyst Desktop</h1>

<p align="center">
  Aplikasi desktop untuk memeriksa dan menganalisis laporan nominatif LPBBTI/Pindar di komputer Anda. Pilih file CSV atau XLSX, tinjau data sebelum impor, lalu lihat ringkasan kualitas pendanaan per periode dan platform.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/status-dalam%20pengembangan-orange" alt="Dalam pengembangan">
  <img src="https://img.shields.io/badge/Tauri-2-24C8DB?logo=tauri&logoColor=white" alt="Tauri 2">
  <img src="https://img.shields.io/badge/Svelte-5-FF3E00?logo=svelte&logoColor=white" alt="Svelte 5">
  <img src="https://img.shields.io/badge/Rust-stable-000000?logo=rust" alt="Rust stable">
  <img src="https://img.shields.io/badge/DuckDB-local-FFF000?logo=duckdb&logoColor=black" alt="DuckDB lokal">
</p>

> **Status:** fondasi aplikasi masih dikembangkan. Installer siap pakai belum tersedia dan hasil analisis belum direkonsiliasi seluruhnya dengan aplikasi web. Lihat [status implementasi](docs/implementation-status.md) dan [PRD](PRD.md) untuk pekerjaan yang tersisa.

## Fitur yang tersedia dalam versi pengembangan

- **Impor file dan folder:** pilih CSV/XLSX atau pindai folder dan subfolder; file tersembunyi, file sementara, dan symlink dilewati.
- **Tinjau sebelum impor:** lihat file yang ditemukan, tentukan platform dan periode, periksa hasil validasi, lalu konfirmasi penyimpanan. Setiap file disimpan secara atomik dan sumbernya tidak diubah.
- **Dashboard bulanan:** ringkasan TWP 90 (DPD lebih dari 90 hari) dan NPF Gross (KOL 3–5 terhadap outstanding dengan KOL valid 1–5), termasuk cakupan nilai kosong.
- **Pemberi dana dan kualitas:** lihat porsi outstanding lender pada platform serta distribusi KOL. Jika ID lender tidak tersedia, aplikasi menggunakan identitas atau nama ternormalisasi sebagai fallback dan menandai sumber kuncinya.
- **Eksposur borrower:** cari dan filter borrower berdasarkan jumlah platform, outstanding, KOL 3–5, serta perbedaan KOL dalam atau lintas platform. NIK ditampilkan lengkap; lindungi ekspor dan akses perangkat.
- **Analisis lokal:** layanan Python dan database DuckDB berjalan di perangkat. Sesi baru dimulai kosong setiap aplikasi dibuka kembali.

Tautan SharePoint publik Anyone dengan host sharepoint.com dapat digunakan untuk mengambil CSV/XLSX ke staging lokal. Tautan yang memerlukan login dan tautan pendek OneDrive belum didukung. Ekspor XLSX dashboard, daftar pinjaman, dan riwayat submission tersedia pada source terbaru; parser lengkap, ekspor lain, dan fitur lain dari aplikasi web masih dalam pengerjaan. Status dan batasan setiap bagian tersedia di [status implementasi](docs/implementation-status.md).

## Privasi dan sesi

Analisis file lokal dirancang berjalan tanpa koneksi internet. Data sesi, staging, dan database disimpan di direktori aplikasi pengguna; database sesi dibersihkan saat aplikasi berikutnya dimulai. Simpan file sumber karena data harus diimpor kembali. Layanan analisis hanya mendengarkan `127.0.0.1` dan memakai token sesi sementara. Perilaku aplikasi native dan seluruh alur privasi masih perlu diverifikasi pada kedua sistem operasi.

## Download

Unduh installer dari halaman **[Releases](https://github.com/SinagaDev/data-analyze-app/releases)**:

| Platform | File release |
|---|---|
| macOS Apple Silicon | `.dmg` arm64 |
| macOS Intel | `.dmg` x64 |
| Windows 10/11 (x64) | installer `.exe` atau `.msi` |

Release dibuat sebagai **alpha preview** setelah workflow berhasil membangun semua target. Windows mungkin menampilkan SmartScreen karena installer belum ditandatangani. macOS belum notarized dan dapat meminta persetujuan di Privacy & Security. Periksa [status implementasi](docs/implementation-status.md) sebelum memakai aplikasi untuk pekerjaan operasional.

## Persyaratan

- Git dan Node.js 22 atau lebih baru.
- [Rust stable melalui rustup](https://rust-lang.org/tools/install/) (minimal Rust 1.94).
- [uv](https://docs.astral.sh/uv/getting-started/installation/) dan Python 3.12 atau lebih baru untuk membangun sidecar; uv dapat mengelola Python.
- **macOS:** Xcode Command Line Tools (`xcode-select --install`).
- **Windows:** Microsoft C++ Build Tools dengan workload C++, WebView2 Runtime, dan Git Bash untuk skrip sidecar. Lihat [prasyarat Tauri](https://v2.tauri.app/start/prerequisites/).

Aplikasi yang sudah dikemas ditujukan untuk berjalan tanpa instalasi Python atau server database terpisah.

## Development

Clone repository dan install dependensi frontend:

```sh
git clone https://github.com/SinagaDev/data-analyze-app.git
cd data-analyze-app
npm ci
```

Bangun sidecar pada komputer dengan OS dan arsitektur yang sama dengan target. Periksa target host dengan `rustc -vV` dan pastikan `rustc` serta `uv` ada di PATH.

```sh
# macOS Apple Silicon
bash scripts/package-sidecar.sh aarch64-apple-darwin

# macOS Intel
bash scripts/package-sidecar.sh x86_64-apple-darwin

# Windows x64, menggunakan Git Bash
bash scripts/package-sidecar.sh x86_64-pc-windows-msvc
```

Jalankan aplikasi atau build executable lokal:

```sh
npm run tauri dev                 # jalankan aplikasi
npm run check                     # periksa Svelte dan TypeScript
npm run tauri build -- --no-bundle # kompilasi tanpa installer
npm run tauri build               # buat bundle; packaging belum diverifikasi
```

Sidecar menggunakan dependensi terkunci di `backend/uv.lock`. Signing, notarization, installer, dan instalasi pada mesin bersih masih perlu diselesaikan.

### Susunan proyek

- `src/`: antarmuka Svelte dan komunikasi dengan layanan lokal.
- `src-tauri/`: shell Tauri/Rust, pemilihan file, dan proses sidecar.
- `backend/`: layanan Python untuk impor, analisis, dan penyimpanan DuckDB per sesi.
- `PRD.md` dan `docs/implementation-status.md`: kebutuhan produk dan status pengerjaan.

# Nominatif Analyst Desktop

Desktop implementation workspace for the requirements in [PRD.md](PRD.md). It is a Tauri 2 shell, Svelte 5 interface, and Python local service backed by a session-scoped DuckDB file. The local service binds to loopback, uses a fresh random per-launch token, and deletes the prior session database when a new service starts.

## Current implementation

The current slice includes the native file/folder chooser, recursive CSV/XLSX discovery, hidden/temp/symlink skips, content hashes, explicit per-file platform/month entry, a separate confirmation step, atomic per-file DuckDB commits, source row provenance, automatic monthly summary runs, initial TWP 90/NPF metrics, lender grouping by ID/identity/normalized name with unassigned coverage, and a searchable, criterion-filtered, paged matched-borrower list.

This is a development foundation, not a release-complete desktop port. See [docs/implementation-status.md](docs/implementation-status.md) for the parity gaps and release blockers. Do not treat the desktop metrics as operationally approved until they are reconciled with the baseline web app and reviewed by the business owner.

## Instalasi dan menjalankan aplikasi

**Status:** aplikasi masih dalam pengembangan. Installer siap pakai belum tersedia; langkah berikut ditujukan untuk developer yang membangun aplikasi dari source. Lihat [status implementasi](docs/implementation-status.md) sebelum menggunakan hasil analisis.

### Prasyarat

Prerequisites: Node.js 22+, Rust stable (Cargo enforces Rust 1.94 or newer), and `uv` with Python 3.12 or newer. macOS builds need Xcode Command Line Tools. Windows builds need the MSVC C++ Build Tools and WebView2 Runtime. The installed application will not depend on a system Python interpreter; packaging builds the Python service as a native sidecar for each target OS/architecture.

1. Install Git, Node.js 22 atau lebih baru, [Rust melalui rustup](https://rust-lang.org/tools/install/), dan [uv](https://docs.astral.sh/uv/getting-started/installation/). Python 3.12 atau lebih baru diperlukan untuk membangun sidecar; `uv` dapat mengelola Python.
2. Di macOS, jalankan `xcode-select --install`. Di Windows, pasang Microsoft C++ Build Tools dengan workload C++ dan WebView2 Runtime sesuai [prasyarat Tauri](https://v2.tauri.app/start/prerequisites/). Gunakan Git Bash untuk menjalankan skrip shell di Windows.
3. Clone repository dan install dependensi frontend:

```sh
git clone https://github.com/SinagaDev/data-analyze-app.git
cd data-analyze-app
npm ci
```

4. Di terminal yang memiliki `rustc` dan `uv` pada PATH, lihat target host dengan `rustc -vV`. Bangun sidecar pada mesin dengan OS dan arsitektur yang sama dengan target. Contoh:

```sh
# macOS Apple Silicon
bash scripts/package-sidecar.sh aarch64-apple-darwin
# macOS Intel: bash scripts/package-sidecar.sh x86_64-apple-darwin
# Windows x64, Git Bash: bash scripts/package-sidecar.sh x86_64-pc-windows-msvc
```

5. Jalankan untuk pengembangan:

```sh
npm run tauri dev
```

Untuk mengompilasi executable lokal tanpa membuat installer, jalankan `npm run tauri build -- --no-bundle`. Untuk membuat bundle, jalankan `npm run tauri build`; packaging, signing dan instalasi pada mesin bersih masih harus diverifikasi. Sidecar dihasilkan dari dependensi terkunci `backend/uv.lock` dan tidak perlu Python sistem pada perangkat pengguna setelah dikemas.

Setiap target memerlukan sidecar yang dibangun pada host target masing-masing. Sertifikat signing dan notarization tidak disertakan dalam repository.

The local service token is passed from the Tauri process through the sidecar environment and held only in application memory. The service announces its ephemeral loopback port and instance identifier over its child stdout pipe. The frontend never connects to a remote backend, and no external fonts, analytics, telemetry, or update service are loaded.

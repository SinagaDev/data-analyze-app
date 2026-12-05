# PRD implementation and parity status

Status below describes source code present in this checkout only. Nothing here is evidence of a signed installer or clean-machine behavior.

| PRD area | Current status | Remaining release work |
|---|---|---|
| D1 / D4 desktop stack and session lifecycle | Partial | Rust stable 1.100.1 is installed. The macOS Apple Silicon Tauri executable compiled successfully; native startup, crash/close supervision, and cleanup remain to be verified on macOS and Windows. |
| D4 local service protection | Partial | Random child token, loopback bind, host/origin checks, child-instance health handshake, and an OS-backed one-instance lock are implemented; validate Tauri origins, local-origin attacks, process termination and lock recovery natively. |
| D5 / D6 local selection and discovery | Partial | Native file/folder picker, recursion, supported extension checks, hidden/temp/symlink skips, size/hash, and explicit metadata inputs exist; bounded scanning/progress, per-file validation details, race checks and retry are incomplete. |
| D6 parsing and commits | Partial | Basic CSV/XLSX reader and atomic file commit exist; complete 42-column mapping, workbook sheet selection, encoding/locale/header correction, issue accounting, invalid-value reporting, duplicate review, logical-part replacement/version lineage, write-off sheet, large-file streaming and staging recovery are incomplete. |
| D7 local DuckDB model | Partial | Session metadata, source, submission, loan, run and audit tables exist; migration/version management, HMAC identity, full references, evidence/findings, caches, audit coverage and concurrency/recovery are incomplete. |
| D8 scenarios | Partial | Initial TWP90/NPF, lender/KOL, and borrower threshold/KOL-variation calculations and Dashboard sections exist, including lender fallback/coverage and borrower search/pagination; full per-loan evidence, within/across KOL drilldowns, denominator/exclusion detail, results freshness, and baseline golden reconciliation remain. |
| D9 web parity | Not complete | Existing Dashboard, NIK comparison, loan CRUD, submission history, scenario catalog/findings, resume, month comparison, complete exports, settings and all existing API behavior must be inventoried and ported. |
| D6.1a / D9 SharePoint | Not implemented | Add explicit user-triggered public-link file/folder import with safe URL/redirect validation, nested discovery, download limits and offline error handling. |
| D10 jobs | Partial | Per-file API responses and monthly summary generation exist; durable job state, cancellation/retry, stage progress, coalescing, stable batch scope and interrupted-run handling remain. |
| D11 accessibility and UX | Partial | Initial desktop import/dashboard shell exists; full navigation parity, keyboard/screen-reader review, responsive window scaling and all loading/empty/error states remain. |
| D12 exports/privacy | Not complete | Add CSV/XLSX exports, formula escaping, masking policy review, audit events for exports and row-limit splitting. |
| D13 performance | Not measured | Benchmark 100k/1m rows, 500 MB files, memory, disk, dashboard and exports on named macOS/Windows reference machines. |
| D14 acceptance | Not run | Execute AC-01 through AC-16, with native clean-install and synthetic/authorized masked golden fixtures on both OSes. |
| D15 distribution | Partial | Rust stable 1.100.1 is installed; Cargo.lock and a macOS Apple Silicon Tauri executable have been generated. The macOS sidecar passed a startup/health smoke check. Windows and Intel Mac builds, installers, signing/notarization, clean-machine smoke tests and rollback/release docs remain. |

## Source reference

The web baseline is the sibling `../data-analyze` checkout. It currently uses FastAPI/Svelte and PostgreSQL with DuckDB/Parquet analytics; its database adapter and SQL are PostgreSQL-specific in places. The desktop service here is a separate DuckDB implementation. Copying the existing web API or changing its connection string would not preserve correct behavior, so every ported screen and calculation still needs side-by-side reconciliation.

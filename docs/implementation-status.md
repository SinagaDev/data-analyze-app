# Desktop PRD implementation and verification status

Audit: 6 December 2026. Scope: desktop PRD D1–D17 in `PRD.md` and the current sibling web checkout. The historical web PRD is reference only where superseded by the desktop PRD. Source presence is not proof of native runtime or business parity. **The application does not yet meet the PRD release gate.**

## Requirements inventory

| PRD | Status | Evidence and outstanding work |
|---|---|---|
| D1–D3 objective, stack and scope | Partial | Tauri, Svelte, Python sidecar and session DuckDB exist. The application has no login or scheduled Monitoring, as specified. Web parity remains incomplete. |
| D4 lifecycle and protection | Partial | Instance lock, per-user storage, loopback, token, host/origin checks and child handshake exist. macOS close and native Quit route through a confirmation before exit; PyInstaller process-group cleanup is enabled and the local v0.1.11 DMG confirmed that Quit stops the UI and sidecar. Windows native lifecycle, startup recovery, shutdown during active jobs, orphan recovery, disk-space checks and broader native security tests remain. |
| D5 workflow | Partial | File/folder discovery, review, commit and summary exist. Dashboard XLSX export exists; sheet/mapping controls, batch defaults, progress, job queue, full job handling and evidence remain incomplete. Manual analysis, selected-platform scope and latest completion time are available. |
| D6.1 discovery and versions | Partial | Recursive local scanning, skip statuses, hints and content hashes exist. Explicit replacement of a selected submission preserves the superseded version and current views exclude it. Identical files within one discovery batch are now detected before import, with the later candidate blocked as a duplicate. User-directed handling of duplicates, full logical-part naming and lineage workflows remain. |
| D6.1a SharePoint | Partial | Public SharePoint folder/file links can stage supported files. Live Anyone link, offline handling, incomplete downloads, per-file errors, link forms and nested-folder parity need verification; private links are excluded. |
| D6.2 parsing and validation | Partial | Basic CSV/XLSX, required headers, row review and atomic per-file commits exist. Original source columns, including unmapped columns, are retained in the private session database and can be viewed with identity masking. Users can choose an outstanding XLSX sheet and the selected sheet is retained with source evidence. Invalid amounts, DPD, KOL and identities produce warnings with total counts; manual header-row and mapping controls recognize all 42 PRD Outstanding Pendanaan headers, persist selected mappings and store mapped values as lossless canonical strings alongside raw source values. Loan source detail displays both canonical fields and original columns, with identity masking. CSV encoding (auto/UTF-8/Windows-1252), delimiter (auto/comma/semicolon/tab/pipe), and numeric locale (auto/Indonesia/English) can be selected per file and reused by review and commit. Users can save a CSV validation report with file summaries and warning/error details; report writing is atomic, formula-safe, and protected against overwriting source files or app data. Tests cover all 42 header aliases and canonical values, Windows-1252, semicolon CSV, Indonesian decimal text, typed XLSX numerics and validation-report safety. Remaining: separate typed columns for the complete domain model if required by the PRD's storage design, rejected-row accounting, write-off import and full version workflows. |
| D7 data model | Partial | DuckDB source, submission, loan, run and audit tables exist. Exact submission IDs, file hashes and mutation sequence are recorded per run, and older runs are marked stale. Schema migrations, scenario versions, immutable row-level run evidence, issue tables, full lineage, references and complete audit remain. |
| D8.1–D8.2 TWP90 and NPF | Partial | Monthly dashboard shows platform figures, missing DPD/KOL and excludes negative amounts. Formula boundary tests and selected-platform dashboard/export filtering exist. Complete coverage/negative detail, evidence, golden web reconciliation and approval remain. |
| D8.3 lender composition | Partial | Platform-scoped lender groups and KOL distribution exist. More-than-50 grouping and full lender rows in XLSX exist; lender evidence drilldown, coverage UI and golden reconciliation remain. |
| D8.4 borrower and KOL differences | Partial | OR flags, within/across KOL and server pagination exist on Dashboard. Selected-platform filtering exists; borrower loan/source drilldown exists; complete coverage and baseline reconciliation remain. Boundary tests are not yet exhaustive. |
| D9 web parity | Not complete | See surface inventory below. Desktop has basic loan create/edit/delete, submission history/deletion and dashboard XLSX export, but complete loan fields and validation, settings, scenario/finding workflows, comparisons and all exports do not yet match the web. No owner-approved deferrals. |
| D10 jobs | Partial | A single background import queue shows per-file progress and supports cooperative cancellation with per-file rollback. Durable job history, detailed validation progress, retry, analysis queue/coalescing, stale results and interruption handling remain. |
| D11 accessibility and UX | Partial | Dashboard and import UI exist, and the layout now adapts below 980 px with compact navigation at 720 px; the native minimum width is 720 px. Inactive navigation is disabled. Visual verification at supported sizes, keyboard/screen-reader and OS display scaling checks, retry and detailed states remain. |
| D12 export, privacy and network | Not complete | Dashboard XLSX export, formula escaping, masked identity, export audit and a close warning are implemented; loan CSV export is also present. macOS native Quit and window close were exercised; close with session data prompted before exit. Full export parity, Windows close-flow and large export verification remain. Local/offline architecture requires security testing. |
| D13 performance | Not complete | Local synthetic benchmark below is preliminary. A synthetic 1m-row Mac import was measured; Windows, 500 MB, large XLSX/export and clean-machine measurements remain. |
| D14 acceptance | Not complete | See acceptance matrix below; no full AC has been signed off. |
| D15 release | Partial | The v0.1.11 GitHub prerelease contains Apple Silicon and Intel DMGs, a Windows x64 EXE, and an MSI. All three build runners and backend test steps passed in run 47668738231. GitHub blocked the automatic publish job because of account billing/spending-limit status, so the verified workflow artifacts were manually uploaded and the release assets were checked. A local v0.1.11 Apple Silicon DMG was mounted, launched, and verified through service startup and Quit shutdown. Windows installer execution, clean-machine installs, code signing and macOS notarization remain unverified; release gate remains open. |
| D16 risks | Open | Data semantics, full parity, secure lifecycle, performance and native release risks remain. |
| D17 decisions and assumptions | Partial | Session reset, no app login/Monitoring and public-link model are represented; outstanding domain assumptions require reconciliation and owner review. |

## Web surface inventory

Comparison is against `../data-analyze/frontend/src/lib/components/app-sidebar.svelte` and `../data-analyze/backend/src/nominatif_analyst_backend/app.py`, not an observed production instance.

| Existing surface/API group | Desktop status |
|---|---|
| Dashboard, periods and selectors | Partial: per-month summary and three dashboard sections; month/platform filters, scope-aware manual analysis and XLSX export exist; full run controls and evidence remain. |
| NIK/credit-grade and quality comparisons | Partial: KOL flags on Dashboard and separate normalized Credit Grade comparison with borrower evidence exist; complete web filters, exports and golden reconciliation remain. |
| Loan list, detail, create, edit, delete | Partial: list, search, pagination and basic create/edit/delete exist with analysis invalidation; source-column detail is available; full editable fields and baseline reconciliation remain missing. |
| Submission upload, status, preview, validation, issues, commit, delete | Partial: local discovery/review/commit only; session history and deletion exist; job status, versioning and detailed issues are missing. |
| Operators and settings | Partial: local storage and privacy status are displayed; operator/reference configuration and other web controls remain missing. |
| Analysis runs, coverage, findings and scenario catalog | Partial: monthly analysis can be started manually and its latest history displayed; full web run history, findings and scenario catalog remain missing. |
| Resume and month comparisons | Partial: a dashboard comparison shows monthly TWP/NPF positions; full web resume and comparison parity remain missing. |
| CSV/XLSX exports and evidence | Partial: dashboard XLSX includes summary, lender, borrower and loan sheets; loan CSV export also exists; full web export/evidence parity remains missing. |
| Monitoring, scheduled sources and login | Intentionally excluded by D3; manual public SharePoint import is partial. |

## Acceptance matrix

| AC | Status and evidence |
|---|---|
| 01 | Partial: downloaded v0.1.8 and locally built v0.1.11 Apple Silicon DMGs start the local service and present the upload dashboard; v0.1.11 native Quit closes the app and sidecar. Clean-machine install/reopen and Windows native start/close remain unverified. |
| 02 | Partial: recursive scanner exists; no complete mixed-folder native test. |
| 03 | Partial: automated valid/corrupt CSV batch test confirms independent commits; review warnings/errors can be saved to a tested formula-safe CSV validation report. The v0.1.9 DMG smoke test confirmed the native UI save flow with synthetic input; complete batch-count acceptance remains unverified. |
| 04 | Partial: a synthetic two-part replacement test confirms only the selected part is superseded and failed replacement rolls back; full lineage UI and native E2E remain. |
| 05 | Partial: synthetic test covers DPD 90/91, missing KOL and negative amounts; Zero denominator is tested; complete KOL 1–5 coverage remains. |
| 06 | Partial: lender aggregation exists; unknown-lender/KOL and full export not verified; full web export parity remains missing. |
| 07–09 | Partial: synthetic tests cover strict thresholds, within/across KOL and unmatched identity count; full identity/coverage golden cases remain. |
| 10 | Partial: dashboard, stored analysis and XLSX filter selected platforms within a month; runs record submission hashes and mutation sequence and are marked stale on change. Immutable row-level historical evidence remains incomplete. |
| 11 | Not run: process termination during commit/analysis and restart. |
| 12 | Not run: web versus desktop golden-data reconciliation. |
| 13 | Partial: XLSX sheets split at Excel row limit; exceeding that limit has not been tested. |
| 14 | Partial: wrong-token, origin and Host checks are covered by TestClient; native/local-origin and arbitrary-path threat tests remain. |
| 15 | Partial: dashboard XLSX and close warning exist; on macOS, close with imported synthetic data prompted to export first and v0.1.11 native Quit closed the empty session and sidecar. Save/close/reopen cleanup and Windows lifecycle remain unverified. |
| 16 | Partial: mocked public SharePoint discovery tests; live Anyone link and offline end-to-end tests not run. |

## Validation in this audit

`backend/tests/test_desktop_core.py` covers CSV review/commit, DPD/NPF, negative amounts, invalid identity coverage, changed files, duplicate imports, independent failure in a mixed batch, protection against selecting Hapus Buku as outstanding, locale/encoding/delimiter selection, and typed XLSX numeric values. `backend/tests/test_sharepoint_guest.py` covers mocked guest enumeration and unsafe redirect rejection. Tests use synthetic data; they do not establish web parity or native installer behavior.

## Preliminary performance measurement

On a MacBook Air M4, 16 GB RAM, macOS 27.2.1, a generated CSV of 100,000 identical synthetic rows was imported into an isolated temporary session. Timing starts immediately before the commit call and excludes manual review, but includes commit-time file checks and analysis. The previous 500-row parameter batching took 77.15 seconds; the revised streaming CSV staging plus DuckDB bulk COPY took 0.95 seconds, with 100,000 stored rows asserted. Three subsequent dashboard queries together took 0.06 seconds. These are single local measurements with highly repetitive data, not a cross-platform SLA or proof of bounded peak memory/disk at 500 MB. Tests for realistic data, large XLSX, 1m rows, Windows and UI responsiveness remain required.

## Work after the audit

The parity follow-up fixed duplicate detection for files selected together: content hashes are tracked during discovery, so the later identical candidate is blocked before review/commit. A regression test confirms the first file remains ready and the second is marked duplicate. The native window minimum width is now 720 px and responsive styles adapt the navigation and dashboard for smaller widths. Frontend build and all 41 backend tests pass; responsive rendering still needs native visual verification.

The import review can save a CSV validation report containing each reviewed file's validity, row counts, warning details and errors. It uses the native save dialog, writes atomically, escapes spreadsheet formulas, and rejects session-data or source-file destinations. Regression coverage confirms report contents, formula escaping and source protection; all 39 backend tests pass locally. The v0.1.9 Apple Silicon DMG was downloaded from GitHub and exercised with a synthetic CSV through discovery, review and native report save; the resulting CSV contained the warning row and report header.

Desktop column mapping now recognizes the complete 42-header Outstanding Pendanaan dictionary from the PRD, including lender, borrower, loan, economics, and repayment/risk fields. A regression test checks the dictionary size, representative mappings, and full automatic detection. For each imported row, the desktop stores both every original source value and the selected field-to-value mapping in the private session database. The loan detail UI displays canonical values and original columns; identity fields are masked in both views. The analytical `loans` table continues to use its smaller typed subset.

Validation for v0.1.10: `backend/.venv/bin/python -m unittest discover -s backend/tests -q` passed all 40 tests; `npm run build` passed Svelte diagnostics (0 errors, 0 warnings) and Vite; `cargo check --manifest-path src-tauri/Cargo.toml` succeeded; `git diff --check` succeeded. GitHub Actions repeated backend tests on all three release runners.

Version 0.1.10 was built and published as a GitHub prerelease. Run 47666654540 passed on macOS Apple Silicon, macOS Intel and Windows x64; every runner passed the backend test step. The release page contains both `.dmg` files, the Windows `.exe`, and its MSI. The application has not yet been launched from the v0.1.10 Windows installer or Intel DMG.

The v0.1.10 native smoke test exposed that Quit closed the window but left the PyInstaller sidecar alive. Tauri Shell killed only the wrapper process by default. v0.1.11 enables process-group/job-object cleanup and was rebuilt locally; opening that DMG, waiting for “Layanan lokal siap”, then issuing Cmd+Q caused the app to quit and left no process from that mounted app path. The mounted image ejected cleanly. Windows native Quit remains to be verified.

The v0.1.11 macOS Apple Silicon, macOS Intel, and Windows x64 installer jobs all succeeded, including each runner's backend test step. The workflow's publish job was blocked by GitHub account billing/spending-limit status. The three workflow artifacts were downloaded and manually published to [the v0.1.11 prerelease](https://github.com/SinagaDev/data-analyze-app/releases/tag/v0.1.11), then its four asset names were verified.

For v0.1.9, the GitHub prerelease workflow completed successfully on Apple Silicon, Intel macOS, and Windows x64. All three runners passed the backend test step; the release contains `Nominatif.Analyst_0.1.9_aarch64.dmg`, `Nominatif.Analyst_0.1.9_x64.dmg`, `Nominatif.Analyst_0.1.9_x64-setup.exe`, and the Windows MSI. The Apple Silicon DMG was downloaded from that release and the native report-export flow was exercised with synthetic data. The app is unsigned and macOS is not notarized, so this is not a clean-machine installation result. Windows native launch and the SharePoint live Anyone-link flow have not been verified.

The desktop adds a dashboard XLSX export, a close warning, a searchable loan list with basic create/edit/delete and session submission history/deletion. The export includes all matching borrower pages and all loan rows for the selected month, masks borrower identity, escapes spreadsheet formulas, splits long borrower/lender/loan sheets, saves atomically and refuses to overwrite source files. Automated synthetic tests cover 206 borrower rows, source protection and submission deletion. Full feature parity, native installer and large-file end-to-end verification remain open.

A separate synthetic 1,000,000-row CSV test on the same Mac asserted all rows committed: commit took 16.53 s and three dashboard queries 0.27 s. The process peak RSS was about 681 MiB, including the Python test harness and DuckDB. All rows used identical synthetic values; the file was well below 500 MB and export was not measured.

After source-column retention was added, the same repetitive 100,000-row synthetic CSV test took 2.66 s to commit and 0.15 s for three dashboard queries; peak process RSS was about 238 MiB including the test harness. These are single-machine measurements, not large XLSX or 500 MB validation. Source values, including full original identities, remain in the private session database until the next session cleanup; views mask identities and exports do not include them.

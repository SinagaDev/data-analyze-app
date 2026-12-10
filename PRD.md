# PRD — Nominatif Analyst Desktop

**Status:** Final product requirements; assumptions and release verification are stated below

**Date:** 5 December 2026

**Product:** macOS and Windows desktop application

**Baseline:** repository `main`, commit `b1918db834b8ceb1dea6846643c2b61be0392090` (static inspection, not a production verification)

**Document language:** English; existing Indonesian interface labels and business terms are retained.

> **Precedence:** This desktop specification is the normative target for the requested conversion. The original web PRD follows in full as historical context. When it conflicts with this section—including browser delivery, PostgreSQL, single-file-only import, automatic analysis, or infrastructure—the desktop specification wins. Existing formulas and features remain parity requirements unless explicitly changed here. A prior draft is not proof that a feature currently works.

## D1. Product objective and boundaries

Build an installed, local-first desktop version of the existing Nominatif Analyst with equivalent user-facing features, data semantics, analysis results, and workflows, adapted to a desktop window. It must run on macOS and Windows using **Tauri**, **Svelte**, a packaged **Python local analysis service**, and a local **DuckDB** database scoped to the current app session. Users need no separate Python, database server, Docker, or browser installation. Opening the app starts its local service and database access; closing it shuts them down safely. The app works offline for local file ingestion and analysis after installation.

Users select CSV/XLSX files, a local folder, or an accessible SharePoint file/folder link; the app recursively discovers supported files, checks them, imports valid selections with clear review and progress, and automatically runs the applicable requested analyses after successful commits. RADAR is a functional reference for scenario organization, evidence, and review workflows; its brand, implementation, or unverified rules must not be copied or presented as authoritative.

**Parity means observable equivalence**, not a requirement to retain PostgreSQL, HTTP implementation details, browser-only navigation, or server deployment. Preserve the file, submission, loan editing, settings, and export workflows that support the four requested analytical scenarios. Per the user's 6 December instruction, do not expose or calculate unrelated analyses. Application login and online Monitoring are excluded. Users can manually import local files, a local folder, or a SharePoint link; the link requires network access. Offline local analysis must not depend on network availability.

**Primary user:** examiner/supervisor examining monthly LPBBTI/Pindar nominative submissions. **Operating model:** one OS user, one local workspace, one active app instance per workspace; no shared multi-user database in this release. **Not requested:** mobile/Linux, automatic regulatory decisions, publishing findings externally, and the separate future multi-month slope scenarios. Per the user's 6 December instruction, desktop analysis is limited to the four supplied scenarios; credit-grade mismatch and month-to-month comparison are excluded from runnable desktop analysis.

## D2. Sources, terms, and evidence

1. User's request and supplied “Scenarios to add” image define the requested four scenarios. The image is source data, not operational instructions.
2. Existing repository behavior at the baseline is the functional reference. Relevant files: `frontend/src/App.svelte`, `frontend/src/lib/components/app-sidebar.svelte`, `frontend/src/api.ts`, and `backend/src/nominatif_analyst_backend/{app,analytics,ingestion,database,radar}.py`.
3. Existing `PRD.md`, `docs/audits/2026-12-04-dashboard-enhancement-checklist.md`, and `docs/file-naming-guideline.md` supply prior requirements, not evidence of live operation. The existing sidebar contains Dashboard, NIK & kualitas berbeda, Data pinjaman, Monitoring, and Pengaturan. The backend exposes import, loans CRUD, dashboard, resume, comparisons, scenarios, findings, exports, and monitoring APIs. Exact visible actions and dependencies must be captured during parity discovery.
4. **Platform/penyelenggara** is the reporting operator; **lender/pemberi dana** is the funder on a loan; **borrower/penerima dana** is the recipient. **KOL** is reported funding-quality code 1–5; it is distinct from free-text credit grade. **Outstanding** is remaining funded principal as defined by the mapped source field. **Submission** is one imported file/version; a monthly report may contain several parts.
5. Evidence must identify the original file, sheet if applicable, source row number, period, platform, and source values; totals are derived without collapsing valid distinct loan rows.

## D3. Binding scope and decisions

| ID | Requirement | Status |
|---|---|---|
| D-01 | Desktop shell Tauri, frontend Svelte, analysis in Python, local session DuckDB, local service on application startup, macOS + Windows | User requested, mandatory |
| D-02 | CSV/XLSX and local folder; inspect files inside folder; apply image scenarios | User requested, mandatory |
| D-03 | Preserve existing web functionality and results, adapted for desktop; use RADAR as example | User requested, mandatory |
| D-04 | Recursive traversal, explicit review before commit, and automatic analysis after commit | Proposed operational default; processing starts automatically after user confirms import |
| D-05 | One reporting month per analysis result, OR for borrower criteria, >3 platforms and >Rp100,000,000, KOL 3/4/5 | Established business requirement; strict boundaries |
| D-06 | KOL difference is an independent inclusion criterion and filter, including within one platform | Confirmed by user; see D8.4 |
| D-07 | Defaults for denominator, identities, invalid data, versioning and performance described below | Working assumptions; validate against actual web output and owner before release |
| D-08 | Start with a fresh desktop database; do not migrate existing web data or settings | Confirmed by user |
| D-09 | No application login and no online Monitoring; allow user-initiated SharePoint link import | Confirmed by user |
| D-10 | Start an empty analysis session on each app launch; user imports again | Interpretation of instruction to reupload or use a link on restart |
| D-11 | Support SharePoint links accessible without sign-in | Default based on previous project guidance; private links are out of scope |

## D4. Architecture and process lifecycle

```text
Native installer -> Tauri app/window -> packaged Svelte UI
                                   -> supervised Python sidecar on loopback
                                              -> single DuckDB writer process
                                              -> local source files / staging / exports
                                              -> user-initiated SharePoint link import
```

- Tauri owns the app lifecycle, native file/folder pickers, window, narrowly scoped filesystem permissions and launching one bundled Python sidecar. Python owns validation, import, local HTTP API, jobs, analysis, exports and all DuckDB read/write access. The frontend must not open DuckDB directly. DuckDB is embedded in the Python process; it is not a separately installed DB service.
- Ship platform/architecture-specific Python binaries and dependencies as Tauri sidecars. Pin supported versions and exact build targets in the implementation's lockfiles and release matrix. Do not assume a Python interpreter or system PATH on the target machine. See [Tauri sidecars](https://tauri.app/develop/sidecar/).
- Start: obtain an exclusive per-workspace instance lock; ensure writable application-data directories and sufficient space; remove prior session data; start sidecar; create the session DuckDB; probe authenticated health/readiness; then enable actions. A visible startup state shows progress and a recoverable error with diagnostics. No partial schema may be declared ready.
- Bind only to `127.0.0.1` on an OS-assigned port. Generate a cryptographically random per-launch session secret, pass it over a protected parent-child channel and require it on all non-health requests; never place it in a URL, logs, or persistent UI storage. Limit CORS and allowed origin, use strict CSP/Tauri capabilities, validate Host and requests, and do not expose arbitrary file or shell access. The readiness handshake must identify the launched child; another local process must not be mistaken for the service. Threat-model and test local-origin attacks; localhost alone is not authentication.
- Sidecar supervises a single DuckDB database owner process, with bounded work queues/threads and separate thread-local connections where needed. Serialize conflicting mutations. Do not spawn multiple writer processes against the file; see [DuckDB concurrency](https://duckdb.org/docs/1.4/connect/concurrency). Per-run input selection and output publication must have consistent snapshot/version semantics.
- On close, warn that session data and results will be cleared; offer export first. If work is active, allow waiting or cancellation; stop jobs, roll back incomplete transactions, close DuckDB, release the lock and exit the child. On next launch discard the previous session database and staging, including after a crash; users reimport. Never delete or modify original files or user-selected exports. Prevent orphan processes and recover stale locks safely.
- Store session DB, staging, downloaded files and logs in per-user OS application-data directories, not the installation directory. Clear session inputs, database and staging before the next session; retain only non-sensitive preferences and redacted diagnostics. Import sources are read-only. Show storage location, used/free space and export controls. Protect local PII with OS user permissions; encryption at rest and secure erasure are not promised.

## D5. End-to-end workflow

1. Launch installed app; readiness checks complete; start a new empty session and show the import action and empty Dashboard.
2. Choose **File** (one or multiple CSV/XLSX) or **Folder** via native picker. Scan recursively with progress; show all discovered candidates and per-file skip/error reasons. Do not process unsupported extensions, hidden system/temporary Office lock files, inaccessible paths, or symlinks by default. Do not follow cycles; do not scan outside the selected root through links.
3. Show relative path, detected type, size, hash/status, inferred period and operator, duplicates and validation outcome for every candidate. User can deselect any file, set/confirm platform and period, select sheets and mapping where needed, and correct ambiguous metadata. Batch defaults may be applied explicitly; never silently map multiple files to an unverified platform.
4. Preview and validate; identify per-file blocking issues and warnings. User confirms the batch. Valid confirmed files proceed independently; failed files remain retryable and are not partly committed. Preserve each file's source identity and selected options.
5. After each successful commit, queue scenario analysis for affected reporting months and selected/available current platforms. Coalesce pending triggers for the same scope to avoid repeated full runs; do not interrupt an active run. When a batch has finished committing, run against a stable committed input set. Rerun when data changes during analysis and label earlier results stale. Show job progress, input scope, completion/error and timestamp; users may also start analysis manually and select period/platforms.
6. Open Dashboard and scenario evidence, inspect/filter drilldowns, compare periods, and export results. After reopening, import files or a SharePoint link again; previous session data and results are not restored.

## D6. File discovery, ingestion and version rules

### D6.1 Discovery and identification

- File input supports `.csv` and `.xlsx`, case-insensitive extension, including names with spaces, Unicode and long paths permitted by OS. Check content, readability and file stability before ingestion; extension alone is insufficient. Unsupported, corrupt, encrypted/password-protected or locked files receive actionable per-file status; no hidden skipping.
- Folder scan covers nested directories; display scanned directories, candidates, skipped files, access failures and totals. Batch jobs remain usable when one file fails. Before reading a file, record size and modification time; if the source changes during scan/import, stop that file and require a fresh scan. Import from the chosen file only, never delete or modify it.
- Optional filename hint follows `<KodePenyelenggara>_<MMMYY>[_suffix].csv|xlsx`: preserve the prefix as text with leading zeroes. Decode Indonesian month abbreviations only with an explicit mapping. Prefix is not automatically a platform name without a verified reference mapping. Ambiguous/missing code or date requires user selection. File name is a hint, not proof of identity or period.
- SHA-256 content hash and size identify duplicate candidates. Report same bytes in batch or existing committed submissions. No duplicate is silently imported; user chooses skip or explicit replacement/new version. Same hash across different platform/period is flagged for review, not assumed identical business data.

### D6.1a SharePoint link import

- Provide a manual link field for a SharePoint file or folder. Accept links accessible without signing in; do not request Microsoft credentials. Report expired, private, invalid, inaccessible or unsupported links. Never log link tokens.
- For a folder, discover CSV/XLSX files in nested folders and show candidates and per-file errors. Apply the same selection, metadata review, validation and commit flow as local files. Copy downloads into session staging; check file size and content, and reject incomplete downloads.
- Fetch only upon user action. No scheduled sync or background monitoring. Network errors do not block local import or analysis. After reopening, users enter a link again or select local files.

### D6.2 Parsing and validation

- XLSX: list worksheets; select the appropriate Outstanding Pendanaan and optionally Hapus Buku sheet; detect and allow correction of header row; do not treat a write-off sheet as active outstanding. CSV: detect and confirm encoding, separator, quoting, header and locale where ambiguous. Reject malformed input with file and row context. Stream/chunk parsing; never load full large input solely for preview.
- Map known source aliases to canonical fields, show unmapped columns and missing required fields, allow per-platform templates and user correction. Preserve original text/values and row provenance. IDs, NIK and codes remain text: warn if Excel stored them as numeric and original leading zeroes cannot be recovered. Strictly parse dates, monetary decimals, DPD and KOL; invalid values remain invalid/null, not silently converted to zero or valid KOL.
- User sees row counts: source data rows = accepted + rejected + explicitly excluded; blank/header rows counted separately and formula stated. Report row/column, severity, reason and correction, masking PII. Required identity/period/platform/schema failures block only affected file; configurable warnings and unusable values must expose metric coverage. Provide downloadable validation report.
- Each file is a separate submission. Multiple valid parts for the same platform/month are included together; replacement must target an explicit logical part, never replace all other parts. Track version lineage and current status **per logical part**, not one current file per entire platform/month. Where part identity cannot be determined, require user choice. Prevent double counting of repeated parts without dropping distinct loan rows; identify suspicious duplicates for review.
- Before commit show platform, month, sheet, mapping, counts and duplicates. A commit is atomic per file: either all accepted rows and metadata become current together, or the prior state remains current. Failures and retries are idempotent. Batch progress reports files discovered, awaiting review, queued, committed, failed, skipped and analysis queued/completed separately.
- Baseline target: at least 500 MB per input file and large batches with bounded memory/disk usage; larger sizes supported only after benchmarks. XLSX's worksheet row limit applies per sheet; files must not be falsely rejected solely due to batch size. Measure limits on defined reference hardware before making a release guarantee.

## D7. Data model and integrity

Use a file-backed DuckDB session database with a versioned schema. Discard the database on the next application launch. Keep non-sensitive application preferences separately; do not automatically restore prior input data or results. Minimum logical entities: operator/platform; mapping/reference data; source file and logical part; submission/version; import job and validation issue; loan snapshot and write-off snapshot; borrower identity/link; scenario/version/parameters; analysis run and exact included submissions; findings and evidence rows; cached aggregates; audit event; SharePoint import metadata. Store IDs as stable keys, money as fixed-precision decimal, dates as dates, timestamps as UTC; render timestamps in the user's local timezone. A loan record preserves provenance and remains separate even when a borrower has multiple loans.

Each run stores ID, reporting month, selected platforms, exact current part versions and hashes, scenario version/parameters, application/schema version, start/end, status, coverage/exclusions and input fingerprint. Identical fingerprint may reuse a completed result, but any relevant input/mapping/rule change invalidates reuse. Use short transactions and explicit publish status so reads never consume incomplete data. Deletion/replacement invalidates dependent cache/results or marks them stale; never silently rewrite prior run evidence.

Exports are the durable output of a session; prompt users to export before closing if they need results later. Session database backup/restore and web-data migration are out of scope. DuckDB SQL, data types, locks, indexes and JSON behavior require porting from PostgreSQL; parity cannot be assumed by renaming the connection driver.

## D8. Analysis contract — the four requested scenarios

### D8.1 Shared scope and coverage

- Each calculation is for **one reporting month** and selected platforms' committed current parts. Selecting a range produces independent monthly results; a single displayed position uses the latest selected month with available data, and must clearly show that choice. Do not sum recurring monthly snapshots together. Show included and missing platforms/parts and the exact scope.
- Sum row-level outstanding without unintended borrower or loan deduplication. Missing/invalid/negative amounts are reported separately; proposed default excludes negative amounts pending owner policy. Do not turn missing values into zero. Use decimal arithmetic; round only on display. For zero/unknown denominator return `N/A`, not 0%.
- Borrower matching uses valid normalized NIK/approved identity key as in the web application. Preserve leading zeroes and mask in UI/export. Never automatically merge across platforms on name alone. Missing/invalid/unmatched IDs are counted and marked not comparable; results cannot be described as comprehensive when coverage is incomplete. Retain multiple loan/KOL values per borrower and platform.
- Scenarios are indicators requiring human review, not findings of legal breach. Show calculation definitions, available evidence, coverage, filters and result freshness.

### D8.2 Scenario 1 — TWP 90 and NPF

For included rows in the selected platform scope and one month, define:

```text
portfolio_outstanding = SUM(valid included outstanding)
TWP90_amount = SUM(outstanding WHERE valid DPD > 90 days)
TWP90_percent = 100 * TWP90_amount / portfolio_outstanding
valid_KOL_outstanding = SUM(outstanding WHERE KOL IN (1,2,3,4,5))
NPF_gross_amount = SUM(outstanding WHERE KOL IN (3,4,5))
NPF_gross_percent = 100 * NPF_gross_amount / valid_KOL_outstanding
```

Filter by platform and show aggregate and per-platform figures, numerator, denominator, DPD/KOL distribution, unknown/invalid counts and amounts. Exactly DPD 90 is not >90. Display `N/A` when denominator is zero; show coverage for missing DPD and invalid KOL. Definition is the existing project convention, not a regulatory interpretation; reconcile against validated web results and obtain domain approval before operational use.

### D8.3 Scenario 2 — lender share and borrower KOL composition

For each `(month, platform, lender)`:

```text
lender_share = 100 * lender_outstanding / platform_outstanding
KOL_k_amount = SUM(outstanding of that lender's loans with KOL k)
KOL_k_share = 100 * KOL_k_amount / lender_outstanding, k = 1..5
```

Platform denominator includes valid outstanding even if lender identity is missing; show an unassigned-lender category. Show each lender's amount/share, KOL 1–5 amount/share, unclassified KOL amount/share, number of loans and distinct matched borrowers, and coverage. Borrower counts per KOL can overlap where a borrower has multiple KOL; never sum them as unique borrowers. A lender ID is scoped to its platform; if missing, expose the key/fallback used and potential ambiguity rather than silently merging similarly named lenders. On drilldown show platform, lender, masked borrower, loan ID, KOL, outstanding and source evidence.

When a platform has >50 lenders, display lenders with platform share strictly >1% and aggregate the rest as **Lender lainnya**; at <=50 show all. Export full lender rows including those grouped on screen. All denominator and grouping behavior is a proposed compatibility default and must be reconciled against the baseline.

### D8.4 Scenarios 3 and 4 — borrower exposure and differing KOL

For each reliably matched borrower in the month and selected platforms, produce one dashboard row if **any** flag is true:

- **A:** number of distinct platforms whose borrower-level sum of valid outstanding is >0 is >3 (at least 4).
- **B:** sum of valid outstanding across included platforms is strictly > IDR 100,000,000.
- **C:** at least one included loan has KOL 3, 4 or 5.
- **D:** at least two different valid KOL codes are reported for the borrower, either within one platform or across selected platforms. Show within-platform and across-platform indicators separately. This independent inclusion rule was confirmed by the user.

For a same-platform difference, at least two distinct valid KOL codes exist among that platform's loans. For across-platform differences, at least two platforms must have valid KOL, and at least one pair of codes from different platforms differs; display all per-platform sets and loans. Unknown KOL does not itself create a difference. Same KOL repeated is not a difference. Display all matching flags, amount, number of qualifying platforms, KOL sets, platform/lender/loan details, full NIK and source links. Add filters for each flag, within/across differences, platform, search and paginated results to the existing Dashboard, not a new sidebar menu. Distinguish a missing/unmatched identity from zero matches. Borrower names are display attributes, not cross-platform join keys.

## D9. Existing web parity and feature mapping

A release-blocking parity inventory must be produced before implementation: enumerate every current route, visible screen/action, API behavior, supported format, export and role; record `implemented`, `ported`, `tested`, `deferred with explicit approval` and evidence. An item is not complete merely because a screen is present. At minimum:

| Surface | Desktop requirement | Verification |
|---|---|---|
| Dashboard | Existing metrics, selectors, period and platform controls, requested four scenarios, drilldowns, latest-run state and full exports | Same input and scope yield equal values/evidence, subject to documented approved differences |
| Borrower exposure and KOL differences | Scenario 3/4 filters, pagination, full NIK display, loan evidence, export flags | Only KOL differences are in the four-scenario desktop analysis; credit-grade mismatch comparison is excluded by the user's 6 December instruction |
| Data pinjaman | Search, filters, columns, pagination, details and existing create/edit/delete behavior | Verify authorization, audit, downstream invalidation and results after mutation |
| SharePoint link import | User pastes an accessible public SharePoint file or folder link; no sign-in, Monitoring page, scheduled sync or background polling | Discover CSV/XLSX in linked folder and subfolders, review and import explicitly; test private links and offline errors |
| Pengaturan | Existing settings, reference/configuration controls and available operator functions | Preserve values, validation and safe storage |
| Import/submissions | Existing preview, validation, status, history, delete/reupload and source provenance plus folder batching | Compare counts, errors and history; preserve multi-part reports |
| Other analytical functions | Exclude credit-grade mismatch and month-to-month loan comparisons from desktop analysis | Do not calculate or expose analyses outside the four supplied scenarios |
| Export | Preserve existing supported formats and filtered/full semantics; dashboard XLSX includes all rows even if UI paginated/grouped | Reconcile workbook counts, values and scope |
| Authentication/access | No application login; access follows the current OS user account and local file permissions | Verify no login screen or login dependency; retain local API protection and do not log NIK |

The current source and existing web behavior, not historical intent alone, define parity. If web behavior is buggy or contradictory, record the discrepancy with reproducible inputs and request owner decision; do not encode a silent change. Copy no production identities into test fixtures.

## D10. Jobs, status and failure contracts

- File states: `discovered -> needs_review -> queued -> validating -> ready_to_commit -> committing -> committed`, with `skipped`, `failed`, and `cancelled` terminal alternatives; a replacement marks its previous logical-part version superseded only after commit. Persist state within the current session; after process termination the next launch starts a new session. Approval is per reviewed file/batch.
- Analysis: `queued -> running -> completed | failed | cancelled | interrupted`; record reason, progress stage, timestamps, scope and input fingerprint. The UI must distinguish “no matches”, “not run”, “incomplete coverage”, “failed”, and “stale”. Cancellation is cooperative with transaction rollback; it never deletes committed data. Retry is explicit and idempotent.
- Job progress displays stage and counts; percentages are optional when total is unknown. UI stays responsive, supports pagination and prevents duplicate actions. A failure on one input does not hide success/failure of others. A run uses only a complete, consistent set; results publish atomically on success.
- Error messages provide file, job ID, safe reason and suggested action; diagnostics never include full NIK, tokens, raw rows or sensitive path data without user consent.

## D11. Interface and accessibility

Retain the current visual identity, navigation labels and interaction patterns where feasible within the native window. Provide an obvious Import files / Import folder action, scan preview, batch review, background progress, retry, cancel, and results on the existing Dashboard. Show local-service status and storage usage in Settings. Place the four scenario outputs together on Dashboard with clear period and platform context. Each metric has a definition/denominator; details support sorting, search, filter, paging, loading/empty/error states, keyboard navigation and screen-reader labels. Minimum supported window size and OS display scaling are to be measured and documented. Long-running tasks must not freeze the window.

## D12. Export, privacy, security and network

- Keep existing exports and produce dashboard XLSX with summary, per-platform TWP/NPF, all lender/KOL rows, matching borrowers, detailed loan evidence and scope/definitions/coverage. Pagination or “Lender lainnya” display must not truncate exports. Handle Excel's 1,048,576-row per-sheet limit by splitting sheets and reporting explicit counts; do not silently truncate. Stream large exports, write to a temporary file then atomically finalize, and report destination/failure.
- Per the later user instruction, all application export actions produce formatted XLSX workbooks, including dashboard, loans, filtered borrowers, lender-popup evidence and validation reports. Display full NIK in application views and include it in borrower/lender filtered exports. Use styled headers, filters, frozen headers and readable widths; split sheets at Excel's row limit. This is a deliberate privacy-sensitive exception: keep NIK out of logs and diagnostics, protect local session files, warn users to protect exports, and escape spreadsheet formula prefixes for untrusted text. Audit import, replacement, analysis, edit/delete and export without logging PII or secrets.
- Data stays local during core offline operations. No analytics, CDN, telemetry, cloud upload or update request without explicit configuration/consent. SharePoint link import is user-initiated and network-dependent; no scheduled online monitoring runs. Store tokens using OS-provided secure storage where possible, never hard-code credentials; redact logs. Clear session data on the next launch; users must retain source files and exports if needed later.
- App updates must be signed and verified; do not force update or require internet to open existing local data. Migrations require compatible backup/rollback policy; do not downgrade-write a newer schema. Apply least-privilege native APIs and no arbitrary command execution.

## D13. Performance and capacity acceptance

Targets below are **proposed release gates**, not measured facts. Run on documented macOS and Windows reference machines (CPU, RAM, storage, OS and app/build versions recorded), representative synthetic/masked 100k and 1m row CSV/XLSX, >50 lenders, multi-part and multi-platform datasets. Include 500 MB input tests. Record file size, row count, data distribution, cold/warm start, CPU, peak memory, disk/temp space, durations and failure rates.

| Test | Proposed target / required outcome |
|---|---|
| Cold startup with a new session | Ready <=15 s on reference hardware, excluding recovery/migration; otherwise show explicit stage |
| Import 100k valid rows | <=60 s from confirmed commit to committed, excluding manual review; benchmark CSV and XLSX separately |
| 1m rows / 500 MB per file | Successfully import, analyze and export on reference hardware with no unbounded memory or silent truncation; record measured times before agreeing numerical SLA |
| Dashboard first page | <=2 s after cached result is ready for 100k rows; uncached analysis reports progress rather than freezing |
| Failure/restart | No incomplete result shown; next launch starts empty and the user can reimport |

If benchmarks miss a proposed target, release gate remains open; do not claim unsupported throughput. Limit concurrent jobs and configure DuckDB memory/temp directory; check free space before stages with a conservative estimate and fail gracefully if it runs out.

## D14. Verification and acceptance matrix

| ID | Test | Expected result |
|---|---|---|
| AC-01 | Install and open on clean supported macOS and Windows without Python, PostgreSQL, Docker or internet | UI, sidecar and local session DB start; close stops child; reopen starts empty and asks for import |
| AC-02 | Select folder with nested valid CSV/XLSX, unsupported, unreadable and Office temp file | Candidates and individual skips/errors visible; no path escape or unintended file edits |
| AC-03 | Mixed batch, one valid and one corrupt | Valid file commits after review; corrupt file fails independently; counts reconcile |
| AC-04 | Two parts for same platform/month, replace one | Both current parts included; only target part superseded; no duplicate or lost data |
| AC-05 | DPD 90 vs 91; KOL 1/2/3/4/5 and missing; zero denominator | Strict >90; NPF only 3–5 over valid 1–5; missing coverage visible; zero gives N/A |
| AC-06 | Two lenders and unknown lender/KOL on one platform | Correct platform and lender denominators; unclassified amounts visible; full export reconciles |
| AC-07 | Borrower on 3 vs 4 positive platforms; exactly 100m vs 100m + 0.01; KOL 3 only | Strict thresholds; each independently qualifies via OR; one row shows all flags |
| AC-08 | Same borrower KOL 1 and 2 within one platform, and across two platforms; missing KOL | Distinct within/across indicators; D-only row appears under confirmed D-06; missing KOL does not create variation |
| AC-09 | Same name with different/invalid NIK; valid same NIK across platforms | No name-only merge; valid match combines evidence; unmatched coverage visible |
| AC-10 | Import two months or change selected platforms | No cross-month summation; run scopes and evidence match selection; old results become stale where required |
| AC-11 | Kill sidecar during commit and analysis; restart | No partial completion; after restart the prior session is cleared and the user can reimport |
| AC-12 | Run baseline web vs desktop with same masked fixture | Reconcile row counts, denominators, metrics, flags, evidence, filters, exports, and CRUD outcomes; document any approved difference |
| AC-13 | Huge export exceeding Excel sheet row limit | No silent loss; user sees split/count and valid files |
| AC-14 | Wrong token/origin, external interface and arbitrary-path attempt | Request rejected; no secrets or PII in logs; offline core still works |
| AC-15 | Export results, close and reopen | Exported files remain intact; previous session data is absent; source files are unchanged |
| AC-16 | Manually import using a SharePoint link; then disconnect network | User-initiated link import reports its outcome; no background monitoring; local file import and analysis remain usable offline |

Add automated unit tests for formula boundaries and identity/coverage; integration tests for discovery, ingestion, atomicity, concurrency, migration and jobs; native end-to-end tests per supported OS for install/start/import/results/export/restart. Test data must be synthetic or authorized masked fixtures. Include source-to-result reconciliation, OS path encoding, low disk, locked files and XLSX/CSV encoding/locale cases.

## D15. Implementation and release

1. **Discovery and parity baseline:** inventory all screens/APIs, current deployed behavior where access exists, schemas, supported file formats, existing web dataset and golden fixtures. Apply D17 assumptions; preserve previous PRD as reference.
2. **Desktop foundation:** Tauri shell, packaged Python sidecar, secure lifecycle, per-user storage, DuckDB migrations, app startup/recovery and offline installer smoke tests on both OSes.
3. **DuckDB port:** port PostgreSQL-specific queries, persistence and analytics; prove decimal, null, date, ordering, concurrency and transactional parity with golden fixtures.
4. **Ingestion:** native file/folder picker, discovery, batch review, mappings, validation, parts/versioning, safe commit and recovery.
5. **Analysis and web parity:** implement the four scenarios and existing screens, evidence, filters, jobs, CRUD and user-initiated SharePoint imports. Do not duplicate existing scenario metrics. Verify all inventory items.
6. **Hardening:** large-data benchmarks, security, offline tests, crash/restart, export limits, session cleanup, accessibility and native packaging. Signed macOS app/DMG with notarization for direct distribution and Windows signed installer; establish certificates, architecture support and update policy. See [Tauri distribution](https://tauri.app/distribute/) and [Windows signing](https://tauri.app/distribute/sign/windows/).
7. **Data transition:** start with a fresh desktop workspace. Do not migrate existing web database, user accounts or monitoring settings. Users provide source files or a SharePoint link for desktop analysis.
8. **Release gate:** all P0 acceptance tests pass on supported macOS and Windows; parity matrix has no unapproved gaps; business definitions and material risks reviewed; installation, recovery and rollback documented. Source delivery is not proof of desktop runtime or deployment.

## D16. Risks and mitigation

| Risk | Required mitigation |
|---|---|
| PostgreSQL-specific SQL or data semantics differ in DuckDB | Query-by-query port, golden datasets and reconciliation; no driver-only substitution |
| Same borrower/part counted twice | Strong identity and explicit part/version rules, duplicate review and traceable source rows |
| Incorrect platform/period inferred from file | Verified mapping and explicit review; show unknown/ambiguous state |
| Local data and credentials exposed | OS permissions, full-NIK exposure warnings, no PII in logs, secure secret storage, loopback authorization, threat tests and approved encryption policy |
| Huge XLSX, folder or export exhausts disk/RAM | Streaming, queues, benchmarks, resource budgets, full error and recovery; no silent truncation |
| Auto-analysis uses partial batch | Stable input fingerprint, coalesced job trigger, coverage display and stale/re-run handling |
| SharePoint link access fails or expires | Show actionable per-link errors; let user retry or choose local files; never run background monitoring |
| RADAR formula interpreted as official rule | Version and review rules; no unsupported compliance conclusions |
| Sidecar startup/signing differences on OSes | Native clean-machine installation tests and release signing/notarization gates |

## D17. Confirmed decisions and implementation assumptions

1. **Scenario 4 inclusion:** confirmed: KOL difference alone includes the borrower.
2. **Existing web data:** confirmed: start fresh; no web-data migration.
3. **Desktop access model:** confirmed: no application login. Use OS account permissions, full NIK in user-facing views, no NIK in logs, and local service protection.
4. **Data protection:** session data is local, protected by OS permissions and cleared at next launch. Secure erasure and database encryption are not promised; use a protected device and protect exported results.
5. **Business policy:** implement D8 defaults and test against web golden results; record discrepancies before release.
6. **Platform support:** target macOS Apple Silicon and Intel, and Windows x64; document and test minimum OS versions, signing credentials and benchmark hardware. Windows ARM is not a committed target.
7. **SharePoint access:** manually import links accessible without sign-in; private links requiring Microsoft authentication are unsupported. No monitoring or scheduled sync.
8. **Automatic run scope:** use all available current platforms in each affected month; missing platforms remain visible. Users can manually select a subset.

## D18. Update Scenario follow-up

The later “Update Scenario” requirement supersedes conflicting earlier presentation/privacy defaults:

1. Store/display Credit Grade, Installment Type, Platform Fee, Lender Interest, Principal and Tenor as mapped loan fields. For installment codes `10/20/30/40/99`, display `Flat Installment/Bullet Payment/Tadpole/Non Installment/Lainnya`; pass unknown values through unchanged.
2. Replace the combined first-section comparison with a single-platform selector. Show Grade A–E ME/KOL composition and per-grade TWP 90/NPF tables. KOL percentages use the Grade’s total outstanding as denominator.
3. ME per contract follows `(platform fee + lender interest) / (principal × tenor days) × 100%`, then the table shows the arithmetic average of contract values. Preserve the requested `% p.a.` label. **The formula lacks an annualization multiplier, so this label/formula unit mismatch is known and requires domain review.** Tenor must be supplied in days for this calculation.
4. Add borrower-table export for all rows matching active search, filters, period and platform scope, and lender-popup export for all rows in that lender scope, not only the displayed page.
5. Display full NIK in user-facing views and borrower/lender filtered exports. This is a deliberate privacy-sensitive exception; keep NIK out of logs and diagnostics and warn users to protect exported data.
6. Replace raw storage-path text in the UI with a neutral label. Keep the Tauri bundle identifier unchanged to avoid changing app-data/update identity.

---

# Historical web PRD — retained reference

The material below predates the desktop request. It is useful for domain details, but its status, scope, architecture and technical decisions are superseded wherever they conflict with D1–D18 above.

# PRD — Nominatif Analyst

**Nama kerja:** Nominatif Analyst  
**Status:** Draft v0.3 — kebutuhan file besar dan sumber OneDrive ditambahkan; menunggu validasi sebelum implementasi
**Tanggal:** 29 November 2026
**Pengguna utama:** Pemeriksa/pengawas penyelenggara LPBBTI (Pindar)  
**Lokasi proyek:** /Users/bagasta/Odoo/git_addons/data-analyze

> Dokumen ini menyatukan percakapan kebutuhan, workbook contoh, dan pemeriksaan statis RADAR.exe. Nilai identitas dari workbook tidak dicantumkan. Skenario yang ditemukan pada RADAR menjadi referensi kandidat; belum dianggap benar secara regulasi sebelum ditinjau pemilik proses.

---

## 1. Ringkasan produk

Nominatif Analyst adalah aplikasi web lokal untuk menerima, memvalidasi, menyimpan, membandingkan, dan menganalisis snapshot nominatif bulanan dari beberapa penyelenggara **secara bersamaan**. Kebutuhan inti yang membedakannya dari RADAR adalah menemukan borrower yang sama pada periode pelaporan yang sama, lalu menampilkan perbedaan credit rating yang diberikan penyelenggara berbeda. Satu baris pada sheet Outstanding Pendanaan menggambarkan satu pinjaman aktif. Seorang borrower dapat memiliki beberapa pinjaman di satu atau beberapa penyelenggara; seluruh pinjaman dipertahankan sebagai bukti, bukan dilebur menjadi satu baris.

Aplikasi berjalan di komputer pemeriksa melalui browser pada alamat loopback. Berkas dan basis data tetap lokal. Untuk tahap sekarang, pengguna memilih dan mengunggah satu file secara manual per proses, lalu memilih format XLSX atau CSV. Ukuran file yang didukung 100–500 MB dengan batas maksimum 500 MB per file. Integrasi tautan folder OneDrive dijadwalkan setelah alur manual siap. Pengguna menetapkan penyelenggara dan periode, memvalidasi file, lalu dapat menjalankan analisis untuk rentang bulan dan beberapa penyelenggara sekaligus. Sistem membuat satu run per bulan agar perubahan grade lintas waktu tidak tercampur; semua pecahan file current untuk penyelenggara dan bulan itu digabungkan dalam run yang sama. Hasil mengelompokkan pinjaman menurut borrower yang berhasil dicocokkan dan memperlihatkan grade tiap penyelenggara, jumlah pinjaman, serta baris sumber pendukungnya. Snapshot lama dipertahankan dan hasil dapat ditelusuri ke submission serta file asal.

Produk mengikuti alur referensi RADAR yang teramati: upload, ringkasan eksekutif, skenario, detail temuan, perbandingan periode, dan ekspor. Aplikasi memakai nama, aset visual, dan implementasi sendiri.

---

## 2. Latar belakang dan masalah

Penyelenggara mengirim data nominatif bulanan yang berisi pinjaman yang masih aktif pada periode itu. Antara dua periode, pinjaman dapat berlanjut, berubah, bertambah, atau tidak tercantum lagi. Pemeriksa harus menerima banyak file, menjaga riwayat, menemukan anomali kualitas data, menganalisis portofolio, dan menyiapkan hasil tindak lanjut.

Masalah yang perlu diselesaikan:

- Struktur dan tipe kolom Excel bisa berubah atau memiliki nilai campuran.
- File nominatif berukuran besar (100–500 MB) perlu diunggah dan dibaca tanpa memuat seluruh file ke memori sekaligus.
- Kode dan nomor identitas yang disimpan sebagai angka berisiko kehilangan nol di depan.
- Perbedaan antara penyelenggara pelapor dan pemberi dana pada baris dapat menyebabkan pengelompokan yang keliru.
- Deduplikasi berdasarkan borrower dapat menghapus pinjaman valid karena satu borrower bisa memiliki beberapa pinjaman.
- Tanpa versi file dan snapshot, hasil bulanan sulit direproduksi.
- Pinjaman yang tidak ada di periode berikutnya belum tentu lunas; alasannya tidak diketahui dari snapshot saja.
- RADAR saat ini tidak membandingkan nominatif beberapa penyelenggara sekaligus; pemeriksa sulit menemukan borrower yang sama dengan credit rating berbeda pada periode yang sama.
- ID borrower dalam file dapat bersifat lokal per penyelenggara. Pencocokan lintas penyelenggara memerlukan kunci identitas konsisten dan perlindungan PII.
- Beberapa pinjaman milik borrower yang sama dapat memiliki grade berbeda, termasuk di penyelenggara yang sama; memilih satu grade secara sewenang-wenang akan menyembunyikan kondisi tersebut.

### Istilah domain

- **Penyelenggara:** entitas yang menyampaikan file nominatif kepada pemeriksa.
- **Pemberi Dana:** lender yang tercatat pada baris pinjaman; dapat berbeda dari penyelenggara pelapor.
- **Penerima Dana:** borrower pada baris pinjaman.
- **Data laporan:** seluruh pinjaman aktif yang dilaporkan oleh satu penyelenggara untuk satu periode. Istilah ini digunakan pada layar aplikasi; kode internal masih memakai nama `snapshot`.
- **Submission:** satu versi file yang diunggah untuk satu penyelenggara dan periode; satu laporan bulanan dapat terdiri dari beberapa submission/pecahan file.
- **Borrower bersama:** entitas aplikasi yang merepresentasikan borrower yang berhasil dicocokkan lintas submission menggunakan kunci identitas terlindungi.
- **Analysis run lintas penyelenggara:** proses analisis untuk satu periode pelaporan yang mengikutsertakan seluruh submission current terpilih dari dua atau lebih penyelenggara. Aksi rentang membuat run bulanan yang terpisah.
- **Credit grade mentah:** label rating sebagaimana dilaporkan penyelenggara. Normalisasi awal hanya merapikan spasi dan kapitalisasi; ini belum menyatakan kesetaraan atau urutan risiko antar skala.
- **Pinjaman tidak tercantum:** pinjaman tidak ditemukan pada data laporan periode yang dibandingkan; bukan kesimpulan bahwa pinjaman lunas/selesai.

---

## 3. Visi, tujuan, dan ukuran keberhasilan

### Visi

Memberi pemeriksa satu tempat lokal untuk memeriksa kualitas, posisi, perubahan, dan temuan data pinjaman dengan hasil yang dapat dilacak kembali ke file dan baris sumber.

### Tujuan

1. Menyimpan snapshot bulanan per penyelenggara tanpa menimpa periode terdahulu.
2. Menganalisis submission beberapa penyelenggara secara bersamaan untuk periode yang sama.
3. Menemukan borrower yang sama lintas penyelenggara dan menunjukkan perbedaan credit grade yang dilaporkan tanpa menyimpulkan urutan risiko jika skala belum dipetakan.
4. Mencegah baris hilang atau berubah diam-diam ketika file diimpor.
5. Memungkinkan pemeriksa mengonfirmasi kolom, periode, identitas, dan hasil validasi sebelum commit.
6. Mendukung analisis per pinjaman, borrower, pemberi dana, kualitas, dan keterlambatan.
7. Menyediakan temuan yang menjelaskan skenario serta data pendukungnya.
8. Menghasilkan ekspor yang dapat direproduksi berdasarkan periode, penyelenggara, file, dan filter.
9. Menjaga seluruh file nominatif pada perangkat lokal tanpa request runtime keluar.

### Ukuran keberhasilan MVP

| Ukuran | Kriteria |
|---|---|
| Rekonsiliasi baris | Setiap impor menampilkan jumlah sumber, diterima, ditolak, dan dikecualikan; seluruh selisih memiliki alasan. |
| Reproducibility | Hasil menyimpan ID snapshot, periode, versi skenario, waktu proses, dan versi aplikasi. |
| Perbandingan | Pinjaman yang tidak ditemukan pada periode berikutnya diberi label “tidak tercantum”, bukan “lunas”. |
| Jejak temuan | Setiap temuan terhubung ke skenario, submission, periode, dan satu atau lebih baris sumber. |
| Analisis lintas penyelenggara | Satu run per bulan mengikutsertakan semua pecahan current dari minimal dua penyelenggara; mismatch menunjukkan grade dan semua pinjaman pendukung per penyelenggara. |
| Batas interpretasi grade | MVP hanya menandai perbedaan label yang dinormalisasi; tidak menyatakan grade lebih baik/buruk sebelum skala bersama disetujui dan dipetakan. |
| Match borrower | Hanya identitas yang memenuhi aturan pencocokan yang disetujui dapat dicocokkan otomatis; nama saja tidak cukup. |
| Kinerja awal | Sistem menerima file sampai 500 MB per file dengan pemrosesan bertahap. Target sementara: 100.000 baris diproses ≤60 detik dan halaman pertama tabel 100.000 baris ≤2 detik pada mesin acuan. Wajib diukur pada file besar sebelum dijadikan komitmen rilis. |
| Privasi | Aplikasi berfungsi tanpa internet setelah terpasang; tidak ada telemetri atau CDN runtime. |
| Ekspor | Periode, penyelenggara, filter, jumlah baris, dan waktu ekspor jelas bagi pengguna. |

---

## 4. Pengguna dan kebutuhan

### Pemeriksa/Pengawas — pengguna utama

Bertugas menerima dan menelaah laporan nominatif bulanan dari penyelenggara. Bekerja dengan workbook besar, banyak periode, variasi format, serta kode/identitas yang perlu dipertahankan.

Kebutuhan:

- mengetahui file masuk dan periode yang belum tersedia;
- melihat masalah data sebelum analisis;
- membandingkan dua periode tanpa mencampur penyelenggara;
- mencari pinjaman, borrower, pemberi dana, atau temuan;
- memahami alasan suatu baris ditandai;
- mengekspor data dengan cakupan yang jelas.

### Pengelola konfigurasi lokal — pengguna sekunder

Mengelola penyelenggara, alias kolom, data master, dan skenario. Untuk MVP peran ini dapat dijalankan pemeriksa yang sama; multi-user menjadi keputusan lanjutan.

### Jobs to be done

- Saat menerima file, saya ingin melihat apakah penyelenggara, periode, struktur, dan isinya tepat sebelum menyimpan snapshot.
- Saat menelaah data, saya ingin mengetahui metrik dan temuan dengan filter serta definisi yang jelas.
- Saat membandingkan bulan, saya ingin melihat pinjaman baru, berlanjut, berubah, atau tidak tercantum.
- Saat menelaah beberapa penyelenggara pada bulan yang sama, saya ingin menemukan borrower bersama dan melihat grade yang dilaporkan masing-masing beserta pinjaman pendukung.
- Saat mengunduh hasil, saya ingin memastikan periode, penyelenggara, filter, dan formatnya sesuai.

---

## 5. Ruang lingkup

### Termasuk MVP

- Web lokal, satu pengguna aktif pada satu komputer.
- Daftar penyelenggara dan periode.
- Tahap implementasi sekarang memakai upload manual. Pengguna memilih jenis file XLSX atau CSV secara eksplisit sebelum memilih satu file per proses import.
- Maksimum 500 MB untuk setiap file XLSX/CSV; file 100–500 MB harus didukung dengan upload dan ingestion bertahap, status proses, serta pesan kegagalan yang dapat ditindaklanjuti.
- Integrasi tautan folder OneDrive ditunda sampai kebutuhan upload manual dan pemrosesan file besar stabil. Tautan folder dapat dibuka tanpa login dan cakupannya mencakup subfolder; setiap file tetap diproses sebagai submission tersendiri.
- Preview worksheet, header, pemetaan alias, dan data terstruktur.
- Sheet Outstanding Pendanaan dan Hapus Buku sebagai dataset berbeda.
- Validasi kualitas data dan konfirmasi sebelum commit.
- Versi file dan riwayat snapshot.
- Dashboard, penjelajah pinjaman, layar perbandingan borrower/credit grade lintas penyelenggara, pustaka skenario, daftar temuan, dan perbandingan periode.
- Ekspor CSV/XLSX berdasarkan filter eksplisit.
- Audit lokal dan penghapusan snapshot/berkas secara eksplisit.

### Tidak termasuk MVP

- Pengiriman otomatis ke OJK/sistem regulator atau SaaS publik.
- Sinkronisasi cloud, multi-tenant, atau database jarak jauh.
- Pengambilan file dari OneDrive pada tahap implementasi saat ini; integrasi tersebut dijadwalkan setelah alur manual siap.
- Pencocokan otomatis lintas penyelenggara menggunakan nama saja atau identitas yang tidak valid/tidak tersedia.
- Penentuan urutan risiko credit grade lintas penyelenggara tanpa pemetaan skala yang disetujui.
- Kesimpulan otomatis bahwa pinjaman fraud, melanggar hukum, lunas, atau selesai.
- Model machine learning pemberi skor fraud.
- Pengeditan data sumber melalui aplikasi.
- Penjadwalan proses bulanan tanpa tindakan pemeriksa.
- Penyalinan logo, merek, atau source code RADAR.

---

## 6. Asumsi dan keputusan sementara

| ID | Asumsi/keputusan | Status |
|---|---|---|
| A-01 | Satu file adalah satu pecahan laporan dari satu penyelenggara dan satu periode; beberapa file dengan kode penyelenggara sama merupakan bagian laporan yang sama. Periode dikonfirmasi pengguna. | Diterapkan |
| A-02 | Satu baris Outstanding Pendanaan adalah satu pinjaman aktif. | Sesuai percakapan |
| A-03 | Borrower boleh memiliki banyak pinjaman; baris pinjaman tidak dideduplikasi. Baris boleh ditautkan ke satu borrower bersama melalui kunci identitas terlindungi. | Sesuai percakapan |
| A-04 | Aplikasi bind ke loopback dan satu akun OS. | Usulan MVP |
| A-05 | ID dan kode disimpan sebagai teks untuk mempertahankan nol di depan. | Keputusan desain |
| A-06 | Tidak muncul di snapshot berikutnya berarti “tidak tercantum”, bukan “lunas”. | Keputusan domain |
| A-07 | Skenario RADAR perlu persetujuan pemilik proses sebelum aktif. | Perlu sign-off |
| A-08 | Nama kerja produk Nominatif Analyst. | Perlu konfirmasi |
| A-09 | Tahap sekarang memakai upload manual; integrasi berikutnya menerima tautan folder OneDrive tanpa login dan mencakup subfolder. Setiap file tetap memerlukan preview, validasi, dan konfirmasi import. | Keputusan meeting; integrasi OneDrive ditunda |
| A-10 | Unit kolom Tenor harus dikonfirmasi per template sebelum dipakai untuk kalkulasi. | Perlu konfirmasi |
| A-11 | Perbandingan credit grade lintas penyelenggara adalah tujuan inti MVP; tiap run memuat satu periode, minimal dua penyelenggara, dan semua submission current terpilih. UI dapat memproses beberapa bulan dalam satu aksi dengan run terpisah per bulan. | Diterapkan; data setiap bulan wajib lengkap |
| A-12 | Pencocokan otomatis lintas penyelenggara menggunakan NIK/nomor identitas penerima dana yang dinormalisasi dan HMAC dengan secret lokal; borrower ID internal penyelenggara dan nama bukan kunci global. | Usulan; perlu persetujuan keamanan/pemilik proses |
| A-13 | Jika satu borrower memiliki beberapa pinjaman/grade pada satu penyelenggara, seluruh grade unik, jumlah, dan baris pinjaman ditampilkan; aplikasi tidak memilih satu grade sebagai representasi tanpa aturan yang disetujui. | Keputusan desain awal |
| A-14 | Credit grade dibandingkan sebagai label mentah yang dirapikan (trim dan case-fold) sampai mapping skala lintas penyelenggara disetujui. | Keputusan MVP |

---

## 7. Kebutuhan fungsional

Prioritas **P0** = wajib untuk MVP; **P1** = fase setelah alur utama stabil.

### FR-001 — Penyelenggara (P0)

- Buat, ubah nama, aktifkan, dan nonaktifkan penyelenggara.
- Kode internal unik dan nama tampilan.
- Pemberi dana pada data pinjaman tidak disamakan dengan penyelenggara.
- Penyelenggara yang memiliki snapshot tidak bisa dihapus; hanya bisa dinonaktifkan.

### FR-002 — Upload dan identifikasi periode (P0)

- Terima XLSX/CSV; format lain ditolak dengan pesan tindakan.
- Pada upload manual, pengguna memilih format XLSX atau CSV secara eksplisit; pemilih file memfilter ke format pilihan. Sistem tetap memvalidasi isi file, bukan hanya ekstensinya.
- Batas maksimum 500 MB per file. Upload, hashing, parsing, staging, dan commit menggunakan alur bertahap agar tidak membaca seluruh file ke memori sekaligus; tampilkan status proses dan kegagalan.
- Pengguna memilih penyelenggara dan periode pelaporan bulanan.
- Catat nama asli, ukuran, SHA-256, kemungkinan duplikat, dan waktu masuk.
- Nama fisik tersimpan dibuat oleh aplikasi, bukan dari nama unggahan.
- File yang sama untuk penyelenggara/periode yang sama tidak diproses dua kali diam-diam.
- Satu proses upload manual hanya memuat satu file dan menghasilkan satu submission. Untuk mengimpor file lain, pengguna memulai proses upload baru.
- Pada tahap OneDrive nanti, setiap file dalam folder/subfolder diproses sebagai submission tersendiri dan tetap melalui pemeriksaan, preview, validasi, serta konfirmasi; tidak ada commit otomatis.

### FR-003 — Sheet dan pemetaan kolom (P0)

- XLSX menampilkan daftar sheet.
- Pilih sheet Outstanding Pendanaan dan sheet Hapus Buku bila tersedia.
- Deteksi header, tetapi pengguna dapat mengganti baris header.
- Mapping nama kolom memakai alias yang disetujui dan normalisasi kapitalisasi/spasi/baris baru.
- Kolom tak dikenal ditampilkan; tidak dibuang diam-diam.
- Simpan template pemetaan per penyelenggara.
- Simpan berkas asli untuk audit dan reproduce.

### FR-004 — Validasi dan preview (P0)

- Tampilkan jumlah baris/kolom, baris kosong, duplikasi kandidat, field tak terpetakan, nilai gagal parse, dan format campuran.
- Error/warning berisi nomor baris serta field, tanpa menyalin identitas lengkap ke pesan.
- Pisahkan error blocking dari warning yang bisa diterima.
- Bisa unduh laporan validasi.
- Tidak ada snapshot resmi sebelum tombol Konfirmasi Impor.
- Semua baris dihitung sebagai diterima, ditolak, atau dikecualikan dengan alasan.

### FR-005 — Versi submission (P0)

- Status: Uploaded, Validating, Needs Mapping, Validated, Committed, Analyzing, Complete, Failed, Superseded, Deleted.
- Upload ulang membuat versi baru; tidak menimpa versi lama.
- Sebelum commit, tampilkan selisih jumlah baris dan ringkasan agregat.
- Hanya satu versi current per penyelenggara/periode.
- Versi lama tetap dapat ditinjau sampai dihapus eksplisit.

### FR-006 — Dashboard (P0)

Per penyelenggara/periode tampilkan:

- jumlah baris sumber dan ID pinjaman unik;
- borrower unik yang berhasil dicocokkan;
- total sisa pendanaan jika field tersedia;
- jumlah/nilai pinjaman dengan hari keterlambatan > 0 jika field tersedia;
- distribusi kode kualitas;
- jumlah temuan per skenario;
- status kualitas data dan perbandingan periode sebelumnya.

Setiap metrik menjelaskan satuan, formula, periode, filter, serta jumlah nilai kosong yang tidak dapat dihitung. Angka Hapus Buku tidak dijumlahkan ke outstanding aktif.

Pada ringkasan lintas penyelenggara untuk satu periode, tampilkan penyelenggara yang sudah/belum memiliki submission current, jumlah borrower cocok lintas penyelenggara, jumlah borrower dengan grade berbeda antar penyelenggara, jumlah borrower dengan variasi grade dalam penyelenggara, serta jumlah yang belum dapat dibandingkan beserta alasannya. Angka ini wajib menunjukkan cakupan penyelenggara dan baris yang dikeluarkan.

#### Dashboard TWP 90, NPF, lender, dan borrower exposure

- TWP 90 dan NPF dapat difilter dengan memilih platform. TWP 90 memakai outstanding DPD lebih dari 90 hari dibagi total outstanding platform terpilih. NPF Gross memakai outstanding Kol 3–5 dibagi outstanding Kol 1–5 valid pada platform terpilih. Matriks rinci memakai penyebut yang sama.
- Porsi lender dihitung sebagai outstanding lender dibagi total outstanding platform. Jika sebuah platform memiliki lebih dari 50 lender, dashboard menampilkan lender dengan porsi di atas 1% dan menggabungkan lender lain sebagai “Lender lainnya”. Jika jumlah lender 50 atau kurang, semua lender ditampilkan.
- Untuk setiap lender, tampilkan jumlah borrower dan pinjaman menurut KOL, porsi borrower KOL terhadap borrower unik pada lender, serta porsi outstanding KOL terhadap outstanding lender. Pengguna dapat membuka daftar pinjaman dengan Platform, Loan ID, dan KOL. Label menyebutkan penyebut tiap persentase.
- Daftar borrower memuat borrower yang memenuhi minimal satu kondisi: outstanding positif pada lebih dari 3 platform; total outstanding lintas platform di atas Rp100 juta; atau memiliki pinjaman Kol 3, 4, atau 5. Setiap baris menampilkan semua flag yang berlaku, total outstanding, platform, Loan ID, lender, dan KOL.
- Daftar yang sama menyediakan filter variasi KOL dalam suatu platform atau antarplatform. Perhitungan lintas platform hanya menggabungkan borrower dengan pencocokan identitas yang tersedia; identitas yang tampil tetap dimasking.
- Daftar borrower memakai pencarian dan pagination. Ekspor Excel dashboard menyertakan ringkasan, rincian platform TWP/NPF, semua lender/KOL, seluruh borrower yang memenuhi kondisi, dan rincian pinjamannya, termasuk lender yang dikelompokkan di layar.
- Semua analisis memakai submission current pada posisi periode laporan terpilih. Snapshot dari bulan berbeda tidak dijumlahkan sebagai satu posisi.

### FR-007 — Penjelajah pinjaman (P0)

- Pagination server-side, sort, cari, filter, atur visibilitas kolom.
- Kolom awal: ID Pinjaman, Nomor Kontrak, borrower, pemberi dana, tanggal, saldo, DPD, kualitas, status perbandingan.
- NIK/nomor identitas dimasking di tabel dan detail. Tampilan nilai mentah penuh tidak tersedia pada MVP kecuali kebijakan akses dan auditnya disetujui.
- Detail menampilkan submission, periode, nomor baris sumber, field mentah/ternormalisasi, dan status perbandingan.
- Filter aktif terlihat dan dapat dibersihkan sekaligus.

### FR-008 — Riwayat dan banding bulan (P0)

Bandingkan dua snapshot dari penyelenggara yang sama. Kunci pencocokan:

1. ID Pinjaman bila terisi dan disepakati stabil;
2. Nomor Kontrak sebagai fallback yang disepakati;
3. tanpa keduanya, tidak dicocokkan lintas periode.

Status: Baru tercantum, Berlanjut, Berubah, Tidak tercantum, Tidak dapat dicocokkan, Pembanding belum ada, atau Ada jeda periode. Jeda ditandai dan bukan dianggap perbandingan bulanan lengkap. Aplikasi tidak menyatakan suatu pinjaman lunas karena ketiadaan baris.

### FR-009 — Katalog skenario dan versi (P0)

- Definisi: ID, nama, kelompok, uraian, formula, field prasyarat, parameter, sumber, versi, persetujuan, dan waktu berlaku.
- Draft tidak aktif.
- Pengguna memilih skenario yang approved/active untuk run.
- Perubahan rule/parameter membuat versi baru; run lama menunjuk versi lama.
- Detail menjelaskan alasan hasil dan data yang digunakan.
- Gunakan “indikasi untuk ditelaah” atau “temuan skenario”, bukan vonis.

### FR-010 — Analysis run dan temuan (P0)

- Satu run lintas penyelenggara terikat pada satu reporting period dan dua atau lebih submission current yang telah committed, masing-masing dari penyelenggara berbeda.
- Pengguna memilih submission current yang diikutsertakan; UI menampilkan penyelenggara yang belum mengirim serta mengecualikan file/periode lain. Tidak ada pencampuran periode secara diam-diam.
- Simpan reporting period, daftar submission, skenario/version, status, durasi, dan waktu. Perbandingan dua periode tetap merupakan mode terpisah.
- Satu run dapat menampilkan hasil parsial jika sebagian rule gagal.
- Temuan borrower lintas penyelenggara menyimpan referensi ke seluruh pinjaman pendukung untuk tiap penyelenggara dan grade yang dibandingkan.
- Run dapat diulang atas snapshot dan ruleset yang sama untuk reproduksi.
- Kegagalan menjelaskan rule/field yang gagal tanpa traceback atau identitas mentah.

### FR-011 — Ekspor (P0)

- CSV/XLSX untuk data, temuan, summary, dan perbandingan.
- Filter current digunakan dengan opsi eksplisit “seluruh data”.
- Konfirmasi menampilkan penyelenggara, periode, filter, jumlah baris, dan peringatan kerahasiaan.
- Nama file tidak berisi NIK/nama pribadi.
- Tidak ada pengiriman otomatis atau salinan ekspor persisten kecuali pengguna memilihnya.

### FR-012 — Hapus Buku (P1)

- Parse sheet Hapus Buku secara terpisah.
- Kolom contoh: pemberi dana, nomor dokumen, tanggal persetujuan, jumlah penerima, nilai pendanaan awal, nilai hapus buku.
- Ringkasan tidak dicampur dengan saldo outstanding.
- Sheet kosong/tidak tersedia diberi status “tidak disediakan”.

### FR-013 — Master dan kode referensi (P1)

- Pemberi dana, kode provinsi, sektor, dan kode lainnya dapat dimuat sebagai referensi berversi.
- Simpan sumber dan tanggal berlaku.
- Kode tidak dikenal ditandai tanpa mengubah nilai sumber.
- Referensi bisa dinonaktifkan agar master lama tidak memberi label salah.

### FR-014 — Audit dan pemeliharaan (P0)

- Catat import, konfirmasi, supersede, analisis, ekspor, perubahan rule, deletion.
- Audit menyimpan metadata, bukan salinan identitas mentah.
- Tampilkan penggunaan disk dan daftar sumber.
- Hapus snapshot dengan konfirmasi penyelenggara/periode; hapus berkas dan turunannya sesuai retensi.
- Backup/restore masuk P1 setelah retensi dan proteksi backup diputuskan.

### FR-015 — Perbandingan credit grade lintas penyelenggara (P0)

- Sediakan skenario inti `cross_operator_credit_grade_mismatch`, terpisah dari 15 skenario referensi RADAR.
- Untuk reporting period yang sama, kelompokkan pinjaman dari submission yang dipilih menurut borrower yang cocok secara aman, lalu tampilkan himpunan credit grade per penyelenggara.
- Untuk setiap borrower dan penyelenggara, bentuk set grade unik dari seluruh loan rows dengan grade terisi. Normalisasi hanya memangkas spasi pinggir dan menyamakan kapitalisasi; simpan dan tampilkan juga label sumber asli.
- Bandingkan set pada minimal dua penyelenggara yang memiliki baris dan grade valid: semua set sama menghasilkan “Konsisten pada label mentah”; ada set yang berbeda menghasilkan “Perbedaan antar penyelenggara”. Hasil tidak menyatakan grade lebih tinggi/rendah risikonya.
- Jika satu penyelenggara melaporkan lebih dari satu grade bagi borrower yang sama, tampilkan “Variasi dalam penyelenggara” bersamaan dengan hasil lintas penyelenggara; pertahankan seluruh grade dan pinjaman.
- Tampilkan jumlah loan rows per grade dan jumlah row tanpa grade; row tanpa grade tidak dimasukkan ke perbandingan set.
- Jika identitas borrower tidak valid/kosong atau borrower memiliki grade valid pada kurang dari dua penyelenggara, tampilkan “Belum bisa dibandingkan” beserta alasan. Jika ada penyelenggara terpilih yang submission/record/grade-nya tidak tersedia tetapi dua atau lebih penyelenggara lain dapat dibandingkan, hasil antar yang tersedia boleh ditampilkan dengan label cakupan parsial.
- Ketiadaan submission atau baris borrower tidak dianggap grade sama/berbeda dan tidak membuktikan borrower tidak meminjam di penyelenggara itu.
- Kesimpulan per borrower hanya membandingkan penyelenggara yang dipilih dan memiliki baris valid untuk borrower tersebut. Jangan menyatakan borrower tidak meminjam di penyelenggara yang tidak tercantum atau belum mengirim.
- Detail temuan menampilkan borrower dalam masked ID, periode, penyelenggara, himpunan grade mentah, jumlah pinjaman, link ke seluruh baris sumber, dan alasan ketidakpastian.
- Mapping skala tiap penyelenggara ke skala bersama tidak aktif pada MVP kecuali definisi, versi, persetujuan owner, dan audit trail telah tersedia.

---

## 8. UX dan desain

### Arah visual

- Dashboard back-office padat informasi dengan hierarki KPI, tabel, dan filter yang jelas.
- Palet: latar #F8FAFC, kartu putih, teks navy/slate, primary #1E40AF, aksen amber #D97706; merah khusus error/risiko.
- Status selalu punya teks/ikon, tidak hanya warna.
- Sans seperti Fira Sans untuk UI; angka/ID dapat memakai monospace seperti Fira Code.
- Ikon SVG konsisten; tanpa emoji sebagai ikon.
- Animasi ringan 150–250 ms, mengikuti reduced motion.
- Kontras teks minimal 4.5:1; fokus keyboard jelas; semua kontrol berlabel.
- Desktop-first untuk tabel. Target lebar 1440, 1024, 768, 375 px tanpa scroll horizontal untuk seluruh halaman. Tabel boleh punya scroll internal dan kolom identitas dipin.

### Navigasi

1. Ringkasan
2. Submission
3. Data Pinjaman
4. Temuan Skenario
5. Perbandingan Lintas Penyelenggara
6. Bandingkan Bulan
7. Konfigurasi

Header menampilkan nama workspace, penyelenggara/periode aktif, status aplikasi, dan tombol Impor.

### Layar impor

Stepper: pilih berkas → pilih penyelenggara/periode untuk setiap file → pilih sheet/header → mapping → validasi → konfirmasi.

Komponen: dropzone, file metadata/hash, duplikat potensial, operator/bulan, sheet selector, mapping, preview baris, ringkasan error/warning, laporan validasi. Konfirmasi disabled bila ada error blocking.

States: awal, membaca, mapping belum lengkap, validating, siap commit, gagal format, ukuran berlebih, duplicate.

### Layar ringkasan

- KPI: loan count, borrower unik, outstanding, saldo terlambat, temuan.
- Tren periodik, distribusi kualitas, keterlambatan, status perubahan.
- Bagian bawah: temuan prioritas, kelengkapan data, submission terakhir.
- Pemilih periode dan penyelenggara menunjukkan cakupan data. Ringkasan lintas penyelenggara menampilkan borrower cocok, mismatch grade, variasi grade di dalam satu penyelenggara, serta cakupan yang tidak tersedia.
- Klik KPI menerapkan filter menuju tabel.
- Tooltip menampilkan formula, satuan, nilai kosong, periode.

### Layar submission

Tabel operator, periode, versi, tanggal masuk, baris, isu, status current, hash singkat, aksi. Detail memuat metadata, validasi, dan perbedaan re-upload.

### Layar data pinjaman

Toolbar filter operator/periode, kualitas, DPD, lender, produk, status perubahan, pencarian. Tabel memakai pagination/server filtering. Panel detail menunjukkan nomor baris sumber dan perubahan. Identitas dimasking di grid.

### Layar temuan

Kelompok: validasi/kualitas, kepatuhan, penyimpangan. Kartu menunjukkan nama, status approval, versi, jumlah, field wajib, formula ringkas. Detail menampilkan evidence dan baris sumber. Skenario draft terlihat namun tidak dijalankan.

### Layar perbandingan lintas penyelenggara

Pilih satu periode dan minimal dua submission current dari penyelenggara berbeda. Tampilkan jumlah submission/cakupan dan status validitas identitas. Tabel per borrower memuat masked ID, jumlah pinjaman, serta satu kolom per penyelenggara berisi seluruh grade unik dan jumlah pinjaman yang melaporkan tiap grade. Status temuan: “Perbedaan antar penyelenggara”, “Konsisten pada label mentah”, “Variasi dalam penyelenggara”, atau “Belum bisa dibandingkan” beserta alasan. Klik baris membuka seluruh pinjaman dan nomor baris sumber. Label tidak menunjukkan grade mana yang lebih berisiko kecuali mapping skala bersama yang disetujui diaktifkan.

### Layar banding bulan

Pilih operator, snapshot awal, snapshot pembanding. Tampilkan jeda, ringkasan baru/lanjut/berubah/tidak tercantum/tidak tercocokkan, tabel before-after, dan ekspor.

### Layar konfigurasi

Operator, mapping kolom, unit, skenario/approval, lokasi data, retensi, kapasitas disk, backup, dan versi.

### Pesan state

- Kosong: “Belum ada submission. Impor laporan bulanan untuk memulai.”
- Tidak ada temuan: nyatakan skenario aktif dan baris yang diperiksa.
- Error format: format yang didukung dan cara memperbaiki.
- Field kurang: field yang belum terpetakan dan dampaknya.
- Proses lama: tahap, jumlah baris selesai, progress, aksi batal aman.
- Tidak ada pembanding: jangan gambarkan nilai nol.

---

## 9. Alur utama

```mermaid
flowchart TD
  A[Mulai aplikasi lokal] --> B{Ada submission?}
  B -- Tidak --> C[Pilih XLSX atau CSV]
  B -- Ya --> D[Pilih ringkasan atau impor]
  D --> C
  C --> E[Pilih penyelenggara dan periode per file]
  E --> F[Pilih sheet dan header]
  F --> G[Mapping kolom]
  G --> H[Validasi dan preview tiap file]
  H --> I{Error blocking?}
  I -- Ya --> J[Perbaiki mapping atau batal]
  J --> G
  I -- Tidak --> K[Konfirmasi commit tiap submission]
  K --> L[Simpan versi snapshot current]
  L --> M[Pilih periode dan submission dari beberapa penyelenggara]
  M --> N{Minimal dua submission valid?}
  N -- Tidak --> O[Tampilkan cakupan kurang]
  N -- Ya --> P[Match borrower dengan kunci identitas terlindungi]
  P --> Q[Bandingkan himpunan credit grade per penyelenggara]
  Q --> R[Tampilkan mismatch, variasi internal, atau belum bisa dibandingkan]
  R --> S[Drill-down baris sumber dan ekspor]
  L --> T[Analisis satu penyelenggara dan skenario lain]
```

### Re-upload

1. Pilih penyelenggara/periode yang telah memiliki snapshot.
2. Lihat versi saat ini dan ringkasan file baru.
3. Validasi file sebagai versi draft baru.
4. Tampilkan jumlah baris, isu, mapping, metrik sebelum/sesudah.
5. Setelah konfirmasi, versi baru menjadi current dan versi sebelumnya superseded.
6. Run versi lama tetap dapat dilihat.

---

## 10. Arsitektur sistem

```mermaid
flowchart LR
  U[Browser pengguna] -->|HTTP same-origin| FE[Svelte 5 + TypeScript + Vite]
  FE -->|JSON same-origin| API[FastAPI]
  FE -->|/api/auth same-origin| API
  API -->|proxy + validasi sesi| AUTH[Better Auth Node lokal]
  AUTH --> PG[(PostgreSQL transactional store)]
  API --> UP[Ingestion dan validasi]
  UP --> XLSX[openpyxl / CSV reader]
  UP --> POL[Polars Parquet writer]
  POL --> PG[(PostgreSQL transactional store)]
  POL --> PQ[(Apache Parquet analytical snapshots)]
  PQ --> DUCK[DuckDB analytical engine]
  PG --> API
  DUCK --> API
  API --> EXP[Ekspor CSV/XLSX]
  API --> STATIC[Aset frontend hasil build]
  API -. read-only prototype API .-> ST[Streamlit rapid-prototyping app]
  RAW[(File sumber di folder privat)] --> UP
  UP --> RAW
```

### Batas sistem

- PostgreSQL menjadi system of record untuk metadata transaksi, submission, hasil validasi, audit, dimensi teknis penyelenggara, dan baris pinjaman yang perlu diedit atau ditelusuri lewat API. Data domain sumber tidak memerlukan tabel master yang dikelola pengguna.
- Snapshot pinjaman committed juga ditulis ke Parquet terpartisi per periode/submission. DuckDB membaca Parquet untuk query analitis; PostgreSQL tetap melayani transaksi dan API utama.
- Commit menerbitkan Parquet lewat file sementara dan atomic rename, lalu mencatat path dan checksum pada PostgreSQL. Jika transaksi database gagal, file baru yang diterbitkan dibersihkan.
- FastAPI melayani API dan aset SPA pada origin yang sama. Request autentikasi dari browser masuk melalui proxy `/api/auth`; layanan Better Auth hanya menerima koneksi loopback.
- Better Auth menangani login username/password dan menyimpan akun serta sesi pada PostgreSQL yang sama. Pendaftaran publik dimatikan; akun administrator pertama dibuat melalui perintah setup dengan password yang ditentukan pemilik sistem.
- Browser menyimpan sesi dalam cookie HttpOnly. Middleware FastAPI memeriksa sesi ke Better Auth sebelum memberikan akses ke API data. Streamlit memakai mekanisme login yang sama.
- MVP memeriksa identitas login, tetapi belum membatasi data berdasarkan role atau hak akses per pengguna. Setiap akun yang berhasil login memiliki akses API yang sama.
- Svelte 5 + TypeScript menjadi frontend utama; Apache ECharts digunakan untuk grafik interaktif.
- Streamlit adalah aplikasi prototipe lokal yang mengonsumsi API; tidak menulis langsung ke PostgreSQL atau Parquet.
- Kredensial PostgreSQL berasal dari environment/secret lokal; database tidak dibundel bersama file aplikasi.
- File sumber dan Parquet berada di folder data privat dan tidak disajikan sebagai aset web.
- Tahap sekarang menggunakan upload manual. Integrasi nanti membaca tautan folder OneDrive yang dapat diakses tanpa login, termasuk subfolder; setiap file disalin ke penyimpanan lokal privat dan diproses sebagai submission tersendiri setelah konfirmasi pemeriksa.

### Modul

- api: route, schema, error handling.
- domain: operator, submission, snapshot, status perubahan, rules.
- ingestion: reader, sheet/header, mapping, normalisasi, validasi.
- analytics: rule catalog, runner, query, agregat, penjelasan.
- storage: PostgreSQL, migrasi schema, katalog Parquet, file store, transaction.
- analytics: DuckDB membaca Parquet, Polars untuk transformasi tabular.
- exports: CSV/XLSX.
- frontend: halaman, tabel, chart, client API.
- tests: unit, integration, contract, e2e, fixture sintetis.

---

## 11. Skema data

### Prinsip

- Data disimpan per submission/snapshot, bukan satu record mutable per borrower.
- Identitas teknis: ID submission + nomor baris.
- ID eksternal dan kode sebagai VARCHAR agar nol depan/tanda baca terjaga.
- Nominal sebagai DECIMAL, bukan floating point.
- Kunci pinjaman lintas bulan mengutamakan ID Pinjaman, nomor kontrak fallback hanya jika stabil.
- Pinjaman selalu menjadi baris snapshot tersendiri walaupun borrower sama; relasi ke borrower bersama tidak menghapus/menggabungkan loan row.
- Kunci lintas penyelenggara memakai HMAC-SHA-256 dari NIK/nomor identitas penerima dana yang telah dinormalisasi dengan secret lokal; jangan gunakan hash tanpa secret atau nama. ID borrower internal penyelenggara hanya boleh dipakai dalam lingkup penyelenggara.
- `reporting_period` dinormalisasi ke bulan kalender yang sama (tanggal hari pertama bulan); server menolak atau meminta konfirmasi untuk submission dengan periode berbeda sebelum menyimpan kaitan ke run.
- Nilai identitas sumber dipertahankan hanya pada raw snapshot yang terlindungi; log dan UI memakai masked ID. Kunci HMAC disimpan sekali pada entitas borrower bersama dengan versi kunci agar rotasi dapat dikelola.
- Perbandingan lintas penyelenggara mensyaratkan satu reporting period dan submission current dari minimal dua penyelenggara. Submission yang tidak ada berarti coverage tidak tersedia, bukan borrower tidak ada.
- File asli dipertahankan untuk audit dan konversi ulang.

### ERD

```mermaid
erDiagram
  OPERATOR ||--o{ SUBMISSION : mengirim
  SUBMISSION ||--o{ LOAN_SNAPSHOT : memiliki
  SUBMISSION ||--o{ CHARGEOFF_SNAPSHOT : memiliki
  SUBMISSION ||--o{ VALIDATION_ISSUE : menghasilkan
  SUBMISSION ||--o{ ANALYSIS_RUN_SUBMISSION : diikutkan
  ANALYSIS_RUN ||--|{ ANALYSIS_RUN_SUBMISSION : memakai
  ANALYSIS_RUN ||--o{ FINDING : menghasilkan
  SCENARIO_DEFINITION ||--o{ FINDING : menjelaskan
  FINDING ||--o{ FINDING_ROW : merujuk
  LOAN_SNAPSHOT ||--o{ FINDING_ROW : mendukung
  BORROWER_SUBJECT ||--o{ LOAN_SNAPSHOT : dicocokkan
  BORROWER_SUBJECT ||--o{ FINDING : subjek

  OPERATOR {
    UUID operator_id PK
    VARCHAR operator_code UK
    VARCHAR name
    BOOLEAN is_active
  }
  SUBMISSION {
    UUID submission_id PK
    UUID operator_id FK
    DATE reporting_period
    INTEGER version_no
    VARCHAR status
    VARCHAR source_sha256
    BIGINT source_rows
    BOOLEAN is_current
  }
  LOAN_SNAPSHOT {
    UUID submission_id PK,FK
    BIGINT source_row_no PK
    VARCHAR loan_id
    UUID borrower_subject_id FK
    VARCHAR credit_grade
    VARCHAR credit_grade_normalized
    DECIMAL outstanding_amount
    VARCHAR quality_code
  }
  BORROWER_SUBJECT {
    UUID borrower_subject_id PK
    VARCHAR match_key UK
    VARCHAR match_key_version
    VARCHAR masked_reference
  }
  CHARGEOFF_SNAPSHOT {
    UUID submission_id PK,FK
    BIGINT source_row_no PK
    VARCHAR approval_document_no
    DATE approval_date
    DECIMAL written_off_amount
  }
  VALIDATION_ISSUE {
    UUID issue_id PK
    UUID submission_id FK
    BIGINT source_row_no
    VARCHAR severity
    VARCHAR issue_code
  }
  ANALYSIS_RUN {
    UUID analysis_run_id PK
    DATE reporting_period
    VARCHAR ruleset_version
    VARCHAR status
  }
  ANALYSIS_RUN_SUBMISSION {
    UUID analysis_run_id PK,FK
    UUID submission_id PK,FK
    UUID operator_id FK
  }
  SCENARIO_DEFINITION {
    VARCHAR scenario_id PK
    VARCHAR version
    VARCHAR approval_status
  }
  FINDING {
    UUID finding_id PK
    UUID analysis_run_id FK
    VARCHAR scenario_id FK
    VARCHAR subject_type
    UUID borrower_subject_id FK
    JSON evidence_summary
  }
  FINDING_ROW {
    UUID finding_id PK,FK
    UUID submission_id PK,FK
    BIGINT source_row_no PK,FK
  }
```

### Entitas

| Entitas | Isi |
|---|---|
| Operator | Penyelenggara pelapor, kode unik, nama, status aktif. |
| Submission | File/versi per penyelenggara dan bulan, hash, ukuran, sheet, status, jumlah baris, current flag. |
| Loan snapshot | Satu baris Outstanding Pendanaan dengan row number, field kanonis, dan borrower match key. |
| Borrower subject | Kunci HMAC lintas penyelenggara, versi secret, dan masked reference; tidak menyimpan NIK ternormalisasi. Identitas raw hanya tersedia di baris sumber dengan perlindungan akses. |
| Charge-off snapshot | Satu baris Hapus Buku; terpisah dari outstanding. |
| Validation issue | Error/warning, kode, lokasi field/baris, pesan aman tanpa PII. |
| Scenario definition | Formula, parameter, field wajib, versi, sumber, status approval. |
| Analysis run | Satu reporting period, ruleset, status/durasi/waktu. Tabel analysis_run_submissions mengaitkan minimal dua submission current dari penyelenggara berbeda untuk run lintas penyelenggara; service memvalidasi period dan bahwa operator_id sesuai operator pemilik submission. |
| Finding | Hasil skenario, subject, prioritas usulan, penjelasan, ringkasan evidence. |
| Finding row | Relasi temuan ke semua baris pinjaman yang mendukungnya. |
| Audit event | Aksi proses dengan metadata aman. |

### DDL konseptual

DDL berikut skema desain; migration final ditujukan untuk PostgreSQL. Hanya satu submission current per operator/periode dijaga dalam transaksi service layer. PostgreSQL menyimpan metadata, audit, dan baris snapshot untuk transaksi/API. Parquet menyimpan salinan snapshot kolumnar untuk query analitis DuckDB.

```sql
CREATE TABLE operators (
  operator_id UUID PRIMARY KEY,
  operator_code VARCHAR NOT NULL UNIQUE,
  name VARCHAR NOT NULL,
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE submissions (
  submission_id UUID PRIMARY KEY,
  operator_id UUID NOT NULL REFERENCES operators(operator_id),
  reporting_period DATE NOT NULL,
  version_no INTEGER NOT NULL CHECK (version_no > 0),
  status VARCHAR NOT NULL,
  source_filename VARCHAR NOT NULL,
  stored_filename VARCHAR NOT NULL,
  source_sha256 VARCHAR NOT NULL,
  source_bytes BIGINT NOT NULL CHECK (source_bytes >= 0),
  data_sheet_name VARCHAR,
  chargeoff_sheet_name VARCHAR,
  source_rows BIGINT NOT NULL DEFAULT 0,
  accepted_rows BIGINT NOT NULL DEFAULT 0,
  rejected_rows BIGINT NOT NULL DEFAULT 0,
  is_current BOOLEAN NOT NULL DEFAULT FALSE,
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  committed_at TIMESTAMP,
  UNIQUE (operator_id, reporting_period, version_no)
);

CREATE TABLE borrower_subjects (
  borrower_subject_id UUID PRIMARY KEY,
  match_key VARCHAR NOT NULL UNIQUE,
  match_key_version VARCHAR NOT NULL,
  masked_reference VARCHAR NOT NULL,
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE loan_snapshots (
  submission_id UUID NOT NULL REFERENCES submissions(submission_id),
  source_row_no BIGINT NOT NULL,
  lender_id VARCHAR,
  lender_identity_no VARCHAR,
  lender_name VARCHAR,
  lender_country_code VARCHAR,
  lender_status_code VARCHAR,
  lender_type_code VARCHAR,
  borrower_id VARCHAR,
  borrower_identity_no VARCHAR,
  borrower_subject_id UUID REFERENCES borrower_subjects(borrower_subject_id),
  borrower_name VARCHAR,
  borrower_birth_date DATE,
  borrower_gender_code VARCHAR,
  borrower_director_name VARCHAR,
  economic_sector_code VARCHAR,
  province_code VARCHAR,
  loan_id VARCHAR,
  contract_no VARCHAR,
  product_name VARCHAR,
  loan_purpose_code VARCHAR,
  credit_grade VARCHAR,
  credit_grade_normalized VARCHAR,
  contract_date DATE,
  disbursement_date DATE,
  maturity_date DATE,
  tenor_value DECIMAL(18,4),
  tenor_unit VARCHAR,
  principal_amount DECIMAL(20,2),
  transfer_amount DECIMAL(20,2),
  repayment_amount DECIMAL(20,2),
  platform_fee_amount DECIMAL(20,2),
  lender_interest_amount DECIMAL(20,2),
  borrower_interest_amount DECIMAL(20,2),
  daily_late_fee_amount DECIMAL(20,2),
  other_fee_amount DECIMAL(20,2),
  insurance_code VARCHAR,
  installment_type_code VARCHAR,
  installment_frequency VARCHAR,
  collateral_code VARCHAR,
  next_payment_date DATE,
  next_payment_amount DECIMAL(20,2),
  days_past_due DECIMAL(12,3),
  outstanding_amount DECIMAL(20,2),
  quality_code VARCHAR,
  loan_nature_code VARCHAR,
  unmapped_values JSON,
  PRIMARY KEY (submission_id, source_row_no)
);

CREATE TABLE chargeoff_snapshots (
  submission_id UUID NOT NULL REFERENCES submissions(submission_id),
  source_row_no BIGINT NOT NULL,
  lender_name VARCHAR,
  approval_document_no VARCHAR,
  approval_date DATE,
  borrower_count BIGINT,
  initial_funding_amount DECIMAL(20,2),
  written_off_amount DECIMAL(20,2),
  PRIMARY KEY (submission_id, source_row_no)
);

CREATE TABLE validation_issues (
  issue_id UUID PRIMARY KEY,
  submission_id UUID NOT NULL REFERENCES submissions(submission_id),
  source_row_no BIGINT,
  field_name VARCHAR,
  severity VARCHAR NOT NULL,
  issue_code VARCHAR NOT NULL,
  safe_message VARCHAR NOT NULL,
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE scenario_definitions (
  scenario_id VARCHAR NOT NULL,
  version VARCHAR NOT NULL,
  name VARCHAR NOT NULL,
  group_name VARCHAR NOT NULL,
  status VARCHAR NOT NULL,
  required_fields JSON NOT NULL,
  formula_definition JSON NOT NULL,
  parameters JSON NOT NULL,
  source_reference VARCHAR,
  approved_by VARCHAR,
  approved_at TIMESTAMP,
  PRIMARY KEY (scenario_id, version)
);

CREATE TABLE analysis_runs (
  analysis_run_id UUID PRIMARY KEY,
  reporting_period DATE NOT NULL,
  ruleset_version VARCHAR NOT NULL,
  status VARCHAR NOT NULL,
  result_summary JSON,
  error_summary VARCHAR,
  started_at TIMESTAMP NOT NULL,
  completed_at TIMESTAMP,
  duration_ms BIGINT
);

CREATE TABLE analysis_run_submissions (
  analysis_run_id UUID NOT NULL REFERENCES analysis_runs(analysis_run_id),
  submission_id UUID NOT NULL REFERENCES submissions(submission_id),
  operator_id UUID NOT NULL REFERENCES operators(operator_id),
  PRIMARY KEY (analysis_run_id, submission_id),
  UNIQUE (analysis_run_id, operator_id)
);

CREATE TABLE findings (
  finding_id UUID PRIMARY KEY,
  analysis_run_id UUID NOT NULL REFERENCES analysis_runs(analysis_run_id),
  scenario_id VARCHAR NOT NULL,
  scenario_version VARCHAR NOT NULL,
  subject_type VARCHAR NOT NULL,
  borrower_subject_id UUID REFERENCES borrower_subjects(borrower_subject_id),
  severity VARCHAR NOT NULL,
  headline VARCHAR NOT NULL,
  explanation VARCHAR NOT NULL,
  evidence_summary JSON NOT NULL,
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (scenario_id, scenario_version)
    REFERENCES scenario_definitions(scenario_id, version)
);

CREATE TABLE finding_rows (
  finding_id UUID NOT NULL REFERENCES findings(finding_id),
  submission_id UUID NOT NULL,
  source_row_no BIGINT NOT NULL,
  PRIMARY KEY (finding_id, submission_id, source_row_no),
  FOREIGN KEY (submission_id, source_row_no)
    REFERENCES loan_snapshots(submission_id, source_row_no)
);

CREATE TABLE audit_events (
  audit_event_id UUID PRIMARY KEY,
  event_type VARCHAR NOT NULL,
  submission_id UUID,
  analysis_run_id UUID,
  safe_details JSON,
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

Field nullable/mandatory dan constraint validasi harus ditentukan dari template resmi, bukan ditebak dari contoh.

### Kamus 42 kolom Outstanding Pendanaan

Template Outstanding Pendanaan bersifat tetap: urutan dan nama 42 header tidak berubah. CSV dibaca langsung berurutan sesuai template; XLSX mengikuti kamus field yang sama. Baris setiap pinjaman disimpan sebagai teks/VARCHAR agar ID, nol di depan, format nilai sumber, dan data yang tampak seperti notasi ilmiah tidak dikonversi diam-diam. Hanya nomor baris sumber dan ID teknis relasi yang memakai tipe numerik/UUID.

Tabel snapshot tidak membuat relasi M2O/master untuk pemberi dana, penerima dana, produk, atau kontrak. Setiap baris menyimpan nilai sumbernya sendiri; PostgreSQL memakai VARCHAR untuk kolom domain dan Parquet menjadi salinan kolumnar untuk pembacaan analitik. Operator/penyelenggara hanya dimensi teknis untuk mengelompokkan submission, dibuat dari data impor dan tidak dikelola melalui layar Master Data.

| Kelompok | Kolom sumber → field kanonis |
|---|---|
| Baris | No → source_row_no |
| Pemberi Dana | ID Pemberi Dana → lender_id; Nomor Identitas Pemberi Dana → lender_identity_no; Nama Pemberi Dana → lender_name; Kode Negara → lender_country_code; Kode Status Pemberi Dana → lender_status_code; Kode Jenis Pemberi Dana → lender_type_code |
| Penerima Dana | ID Penerima Dana → borrower_id; Nomor Identitas Penerima Dana → borrower_identity_no; Nama Penerima Dana → borrower_name; Tanggal Lahir → borrower_birth_date; Kode Jenis Kelamin → borrower_gender_code; Nama Direksi Penerima Dana → borrower_director_name; Kode Sektor Ekonomi → economic_sector_code; Kode Provinsi → province_code |
| Pendanaan | ID Pinjaman → loan_id; Nomor Kontrak → contract_no; Nama Produk Pendanaan → product_name; Kode Tujuan Penggunaan Pendanaan → loan_purpose_code; Credit Grade → credit_grade; Tanggal Kontrak → contract_date; Tanggal Pencairan → disbursement_date; Tanggal Jatuh Tempo → maturity_date; Tenor → tenor_value + tenor_unit |
| Ekonomi | Pokok Pendanaan → principal_amount; Nominal Pendanaan Yang Ditransfer → transfer_amount; Nominal Pengembalian → repayment_amount; Nominal Biaya Platform → platform_fee_amount; Nominal Bunga Yang Diterima Pemberi Dana → lender_interest_amount; Nominal Bunga Yang Dikenakan Kepada Penerima Dana → borrower_interest_amount; Denda Keterlambatan Per Hari → daily_late_fee_amount; Biaya Lainnya → other_fee_amount |
| Risiko/pembayaran | Kode Asuransi/Penjaminan → insurance_code; Kode Tipe Angsuran → installment_type_code; Frekuensi Cicilan → installment_frequency; Kode Agunan → collateral_code; Tanggal Pembayaran Berikutnya → next_payment_date; Nominal Pembayaran Berikutnya → next_payment_amount; Hari Keterlambatan → days_past_due; Nominal Sisa Pendanaan Berjalan → outstanding_amount; Kode Kualitas Pendanaan → quality_code; Kode Sifat Pendanaan → loan_nature_code |

Tipe usulan: ID/kode VARCHAR; tanggal DATE; uang DECIMAL(20,2); tenor DECIMAL dengan unit eksplisit. Hari keterlambatan dipertahankan decimal saat ingest supaya pecahan tidak hilang sebelum aturan nilai fractional disepakati. Nilai yang tidak dipetakan ditampilkan dan tidak dibuang.

### Sheet Hapus Buku

Kolom yang teramati: No, Nama Pemberi Dana, Nomor Dokumen, Tanggal Persetujuan, Jumlah Penerima Dana, Nilai Pendanaan Awal, Nilai Hapus Buku. Sheet agregat/dokumen ini disimpan dan ditampilkan terpisah.

---

## 12. Skenario referensi RADAR

Pemeriksaan statis menemukan 15 ID aktif pada konfigurasi RADAR. Petunjuk formula di bawah berasal dari konstanta konfigurasi/bytecode. Ini bukan pengujian hasil runtime atau validasi aturan resmi. Ambang, denominator, periode, kategori lembaga, pengecualian, dan sumber aturan harus disetujui sebelum aktivasi.

| ID | Nama yang teramati | Petunjuk formula tertanam | Harus diverifikasi |
|---|---|---|---|
| anomali_kualitas | Anomali Kualitas Pendanaan | Kualitas >1 pada kontrak <60 hari. | Definisi kualitas, awal umur kontrak, penerapan 60 hari. |
| borrower_is_lender | Borrower Merupakan Lender Perusahaan | Similarity nama ≥94% atau NIK sama. | Normalisasi nama dan risiko false positive. |
| kolektibilitas_keterlambatan | Pengecekan Kualitas dengan Hari Keterlambatan | Kualitas tidak selaras dengan kategori DPD. | Tabel kategori, grace period, nilai null, sumber aturan. |
| sisa_pendanaan_kolektibilitas | Rasio Sisa Pendanaan pada Kualitas Bermasalah | Sisa pendanaan pada kode kualitas bermasalah dan tipe 10/20/30. | Kelompok kode, rasio, denominator, materialitas. |
| pengurus_borrower_over_2m | Pengurus sebagai Borrower > Rp2 miliar | Total pendanaan pengurus penerima dana > Rp2 miliar. | Identitas pengurus, agregasi, periode, dasar ambang. |
| borrower_npl_high_grade_aplus | Borrower NPL Tinggi dengan Grade A/A+ | Rasio NPL borrower >5% dan grade A/A+. | Definisi NPL/rasio, horizon, sampel minimum, arti grade. |
| suku_bunga_outlier_pindar | Suku Bunga Outlier | Suku bunga tahunan <30% rata-rata portofolio penyelenggara. | Formula annualisasi, rata-rata berbobot, populasi pembanding. |
| tenor_exceeds_date_diff | Tenor Melebihi Selisih Tanggal | Tenor dibanding selisih kontrak dan jatuh tempo. | **Unit belum jelas:** contoh data tampak seperti hari, petunjuk rule menyebut bulan. Jangan aktifkan sebelum dikonfirmasi. |
| pengembalian_sama_pokok | Pengembalian Sama atau Lebih Kecil dari Pokok | Pengembalian ≤ pokok pada umur pencairan >30 hari. | Komponen pengembalian, umur dari tanggal apa, pelunasan parsial. |
| nik_tanggal_lahir_mismatch | Kesesuaian NIK dengan Tanggal Lahir | Digit 7–12 NIK tidak sama dengan tanggal lahir. | Format NIK, variasi, badan usaha, data kosong. |
| kontrak_baru_setelah_npl | Kontrak Baru Setelah Kredit Bermasalah | Kualitas >1 dan kontrak baru setelah pembayaran berikutnya. | Definisi kontrak baru, tanggal, kategori kualitas terkait. |
| jatuh_tempo_masih_lancar | Kualitas Lancar setelah Jatuh Tempo | Periode melewati tanggal pembayaran berikutnya dan kualitas=1. | Tanggal periode, grace period, next payment null. |
| pelanggaran_bmpp_individu | BMPP Borrower | Total saldo borrower > Rp2 miliar. | Apakah individu saja, cakupan agregasi, tanggal ukur, dasar. |
| pelanggaran_batas_manfaat_ekonomi | Batas Maksimum Manfaat Ekonomi | Menguji biaya platform dan bunga lender. | Ambang, tenor, annualisasi, sumber ketentuan belum diketahui. |
| batas_maksimum_lender | Batas Maksimum Pendanaan Lender | Proporsi outstanding >25% non-LJK/individu atau >75% LJK diawasi OJK. | Kelompok lender, denominator, agregasi, tanggal efektif, sumber. |

ID outlier_frekuensi terdapat pada string modul tetapi tidak ada di daftar aktif konfigurasi yang diperiksa; tidak dimasukkan ke set 15 awal tanpa keputusan eksplisit.

Perbandingan `cross_operator_credit_grade_mismatch` adalah skenario baru untuk kebutuhan produk ini, bukan salah satu dari 15 skenario RADAR yang teramati. Skenario ini menjadi P0 MVP. Definisi awalnya membandingkan himpunan label grade mentah yang dinormalisasi per borrower dan penyelenggara pada periode yang sama. Temuan mismatch muncul ketika himpunan label antar penyelenggara berbeda; variasi dalam satu penyelenggara ditandai terpisah. Sampai owner menyetujui mapping skala, hasil hanya menyatakan label berbeda dan tidak mengurutkan risiko.

### Syarat definisi rule

Setiap rule aktif harus mencatat ID, versi, pemilik/reviewer, sumber, formula deterministik, field dan unit, parameter, populasi/agregasi, perlakuan null, pengecualian, contoh sintetis positif/negatif, label prioritas operasional, dan uraian hasil yang dapat direproduksi.

---

## 13. Rancangan API lokal

Prefix API: /api/v1. Origin sama; JSON untuk ringkasan/tabel, streaming untuk upload/ekspor.

| Method | Route | Fungsi |
|---|---|---|
| GET | /api/v1/health | Status aplikasi/database tanpa isi file. |
| GET/POST | /api/v1/operators | Daftar dan membuat operator. |
| PATCH | /api/v1/operators/{operator_id} | Mengubah nama/status. |
| GET | /api/v1/submissions | Daftar dengan filter operator/periode/status. |
| POST | /api/v1/submissions | Upload dan membuat submission draft. |
| GET | /api/v1/submissions/{id}/preview | Sheet, mapping, preview tersanitasi. |
| POST | /api/v1/submissions/{id}/validate | Validasi tanpa commit. |
| POST | /api/v1/submissions/{id}/commit | Konfirmasi import dan jadikan current. |
| GET | /api/v1/submissions/{id}/issues | Halaman error/warning. |
| POST | /api/v1/analysis-runs | Jalankan ruleset untuk satu periode dan daftar submission current dari beberapa penyelenggara. Beberapa file per penyelenggara diizinkan; UI menjalankan request terpisah per bulan pada rentang terpilih. |
| GET | /api/v1/analysis-runs/{id} | Status/ringkasan run. |
| GET | /api/v1/analysis-runs/{id}/coverage | Daftar penyelenggara/submission yang disertakan, tidak tersedia, dikecualikan, dan alasan. |
| GET | /api/v1/findings | Temuan dengan filter run/skenario/prioritas. |
| GET | /api/v1/findings/credit-grade-mismatches | Temuan borrower dengan himpunan credit grade per penyelenggara dan periode. |
| GET | /api/v1/loans | Pagination, sort, filter server-side. |
| GET | /api/v1/loans/{submission_id}/{row_no} | Detail baris dengan kebijakan masking. |
| GET | /api/v1/comparisons | Perbandingan dua snapshot. |
| GET | /api/v1/exports/{type} | Streaming ekspor berdasarkan filter eksplisit. |
| GET/PUT | /api/v1/scenarios | Daftar dan konfigurasi rule. |

Semua endpoint membatasi ukuran/panjang input, memakai query parameter terikat, menghindari SQL dari string pengguna, serta tidak mengembalikan identitas mentah dalam error/log.

Payload create analysis run menyertakan `reporting_period`, `submission_ids`, dan versi skenario/ruleset; server memverifikasi periode sama, status current/committed, operator unik, dan minimal dua penyelenggara sebelum menjalankan rule lintas penyelenggara.

---

## 14. Stack teknologi yang direkomendasikan

| Lapisan | Pilihan | Alasan |
|---|---|---|
| Bahasa | Python 3.14 jika semua wheel cocok; Python 3.13 fallback | RADAR teramati dibangun Python 3.14. Kunci pilihan setelah verifikasi build pada OS target. |
| Environment | uv, pyproject.toml, uv.lock | Environment dan versi dependency dapat dikunci. |
| API | FastAPI, Pydantic, Uvicorn | API bertipe, validasi, OpenAPI; polanya sesuai backend RADAR yang teramati. |
| Authentication | Better Auth pada layanan Node lokal | Login username/password untuk aplikasi; akun dan sesi disimpan di PostgreSQL; layanan diproksi oleh FastAPI pada origin yang sama; pendaftaran publik dimatikan. Tautan OneDrive sumber pada tahap berikutnya harus dapat dibaca tanpa login. |
| File/tabular | openpyxl + CSV reader; Polars untuk penulisan Parquet | XLSX/CSV dibaca pada proses ingestion; Polars menulis snapshot bertipe ke Parquet terkompresi. |
| Database transaksi | PostgreSQL | Konsistensi metadata/submission, constraint teknis, audit, dan snapshot teks. Tidak ada master data domain yang dikelola manual. |
| Penyimpanan analitis | Apache Parquet | Snapshot pinjaman kolumnar, terkompresi, dan dipartisi menurut periode/submission. |
| Engine analitik | DuckDB + Polars | DuckDB membaca dan mengagregasi Parquet; Polars menangani normalisasi tabular. |
| UI utama | Svelte 5 + TypeScript + Vite | SPA yang dibangun sebagai aset statis dan disajikan FastAPI. |
| Tabel | TanStack Table + TanStack Virtual | Filter/sort/pagination dengan kontrol markup; gunakan server pagination dan virtualization. |
| Grafik | Apache ECharts | Grafik interaktif untuk tren/kualitas/DPD; status tetap disertai teks. |
| Rapid prototyping | Streamlit | Prototipe data terpisah yang memakai API yang sama, bukan jalur produksi utama. |
| Styling | Tailwind CSS + komponen aksesibel berbasis Radix/shadcn | Design system konsisten dan mudah disesuaikan untuk dashboard padat. |
| Ekspor | CSV writer + XlsxWriter | CSV/XLSX dengan format kolom dan laporan. |
| Quality tools | pytest, Ruff, mypy/pyright, Vitest, Playwright | Unit, integrasi, static checks, UI, dan alur e2e. Rencana QA, belum dijalankan. |
| Distribusi | Jalankan lokal dahulu; bundler desktop/PyInstaller tahap lanjutan | OS target belum dikunci; tidak mencampur pekerjaan bundling ke fase parser awal. |

PostgreSQL dan Parquet tidak memiliki satu transaksi bersama. Commit snapshot menerbitkan file melalui staging dan atomic rename sebelum transaksi PostgreSQL di-commit; hash file dicatat pada submission. Jika proses berhenti di tengah alur, file sementara atau orphan perlu dapat ditemukan dan direkonsiliasi dari katalog PostgreSQL. Perubahan skema dikelola dengan migrasi berurutan; Parquet menyertakan versi skema.

---

## 15. Keamanan, privasi, dan tata kelola

Data mencakup identitas pribadi serta nilai pendanaan.

### Requirement P0

- Bind hanya pada 127.0.0.1; tidak expose ke LAN secara default.
- Better Auth sebagai satu-satunya penyedia login aplikasi: layanan Node hanya bind pada loopback port 8001 dan endpoint-nya diproksi FastAPI melalui `/api/auth`.
- Akun dan sesi Better Auth disimpan di PostgreSQL yang sama dengan data aplikasi. Schema Auth diterapkan melalui migrasi; secret Auth dan password admin awal disediakan pemilik di environment privat, bukan di repo.
- Pendaftaran publik dinonaktifkan. Admin awal dibuat secara eksplisit melalui setup; MVP belum memiliki pembatasan akses berdasarkan role, sehingga semua akun yang berhasil login dapat memakai API data.
- Sesi browser menggunakan cookie HttpOnly. FastAPI memeriksa cookie ke endpoint sesi Better Auth sebelum melayani API data; endpoint health tetap dapat diperiksa tanpa login.
- Cek Origin/Host dan proteksi CSRF pada perubahan data; trusted origins dibatasi ke alamat lokal yang dikonfigurasi.
- Tidak ada telemetri. Upload manual tetap lokal; hanya integrasi OneDrive yang diaktifkan pengguna boleh membuat koneksi keluar terbatas untuk membaca tautan/folder yang diberikan.
- Aset frontend/font/icon/chart dibundle; tanpa CDN runtime.
- File disimpan di folder privat di luar web root dengan nama fisik acak.
- Allowlist XLSX/CSV, cek isi selain ekstensi, batas maksimum 500 MB per file, serta limit sheet/row/resource/time. Batas pemrosesan harus mendukung file besar dan diuji pada mesin acuan.
- Tidak menjalankan macro atau formula workbook.
- Lindungi ekspor spreadsheet dari formula injection.
- Jangan log NIK/nama atau nilai mentah.
- Untuk matching lintas penyelenggara, normalisasi NIK/nomor identitas secara deterministik di memori, buat HMAC-SHA-256 memakai secret acak lokal, lalu buang nilai normalisasi sementara. Hash tanpa secret dilarang karena ruang identitas dapat ditebak.
- Secret HMAC berada di lokasi privat dengan permission OS terbatas, bukan di database, konfigurasi repo, log, atau ekspor. Catat versi kunci agar rotasi dapat dikelola; dampak rotasi terhadap histori harus diputuskan sebelum operasional.
- Baris dengan identitas hilang/tidak valid tidak dibuatkan match key dan masuk status “Belum bisa dibandingkan”. Nama/tanggal lahir saja tidak memicu auto-match.
- Mask identitas pada tabel; buka nilai lengkap secara eksplisit di detail.
- OS permissions dan full-disk encryption dianjurkan.
- Ekspor hanya atas tindakan eksplisit.
- Audit ekspor, perubahan rule, commit, dan deletion.

Prinsip upload OWASP yang relevan: allowlist tipe, periksa isi, nama simpanan terkontrol, batas ukuran, simpan di luar web root, dan proteksi CSRF. ZIP tidak diterima pada MVP.

### Keputusan keamanan sebelum rilis operasional

- Apakah enkripsi database aplikasi dibutuhkan atau OS disk encryption memadai.
- Pengelolaan, backup, dan rotasi secret HMAC lintas macOS/Windows; serta dampak rotasi pada pencocokan histori.
- Apakah nilai identitas penuh perlu ditampilkan pada detail; jika perlu, siapa yang berhak membukanya dan apakah tindakan itu diaudit.
- Retensi raw file, snapshot, ekspor, backup, dan audit.
- Apakah perlu passphrase saat aplikasi dibuka.
- Backup terenkripsi dan pemulihan perangkat.
- Kewajiban pencatatan/retensi internal yang berlaku.

---

## 16. Non-functional requirements

| ID | Kebutuhan | Kriteria |
|---|---|---|
| NFR-01 Privasi jaringan | Analisis berjalan tanpa internet setelah setup. | Tidak ada request runtime keluar, dibuktikan saat QA. |
| NFR-02 Kinerja | 100k rows ≤60 detik; halaman pertama tabel ≤2 detik pada mesin acuan. | Target sementara dan wajib benchmark. |
| NFR-03 Memori | Browser tidak memuat seluruh dataset; gunakan chunk/stream untuk input besar. | Ukur dataset baseline dan stress. |
| NFR-04 Integritas | Import atomic; rollback tidak meninggalkan snapshot setengah jadi. | Uji error sebelum/saat commit. |
| NFR-05 Auditability | Hasil terkait hash file, versi, mapping, ruleset, versi aplikasi. | Muncul pada detail run/ekspor. |
| NFR-06 Konsistensi | Angka UI dan ekspor berasal dari query/filter sama. | QA cocokkan keduanya. |
| NFR-07 Aksesibilitas | Keyboard/fokus, label, kontras, chart/table, reduced motion. | Target WCAG 2.2 AA untuk alur utama. |
| NFR-08 Portabilitas | Backend, frontend, dan PostgreSQL lokal berjalan pada OS yang ditentukan; Parquet disimpan di folder data privat. | OS dipilih pada discovery. |
| NFR-09 Pemulihan | Korupsi DB terdeteksi; error memberi instruksi; file tidak dihapus otomatis. | Simulasikan backup/restore. |
| NFR-10 Maintainability | Dependency lock, migration berurutan, domain/parser/API terpisah. | CI dan review. |
| NFR-11 PII | Tidak ada identitas di URL, log, console, telemetry, atau nama file otomatis. | Inspeksi network/log/ekspor. |

---

## 17. Strategi QA

Ini rencana pengujian untuk implementasi; belum ada test dijalankan.

### Unit

- normalisasi alias/header dan baris header;
- parsing tanggal, decimal, kode, leading zero, tenor/unit;
- pencocokan loan dan status perubahan;
- normalisasi NIK, HMAC match lintas penyelenggara, identitas hilang/invalid, grouping multi-loan, dan rotasi key;
- perbandingan grade mentah: grade sama/beda, multi-grade dalam provider, grade null, coverage parsial, dan submission beda periode;
- rules menggunakan contoh sintetis positif dan negatif;
- CSV/XLSX formatting dan formula injection.

### Integration

- upload, sheet, mapping, validasi, commit/rollback;
- duplicate file dan versi submission;
- PostgreSQL transaction integrity, DuckDB Parquet query, and PostgreSQL pagination/filter;
- hasil analisis dan finding row references;
- ekspor sama dengan filter/angka di UI;
- backup, restore, delete.

### E2E

1. Import beberapa penyelenggara untuk periode yang sama, preview setiap file, commit, jalankan analysis run, buka detail temuan, drill-down ke baris sumber, dan ekspor.
2. Import periode berikutnya; banding baru/lanjut/ubah/tidak tercantum.
3. Reimport periode sama; versi lama tetap dan versi baru perlu konfirmasi.
4. Satu NIK pada banyak loan rows dan beberapa penyelenggara membentuk satu borrower subject tetapi semua loan rows tetap tersedia.
5. Grade beda antar penyelenggara memunculkan mismatch; label grade set yang sama tidak; banyak grade dalam satu penyelenggara ditandai sebagai variasi internal.
6. NIK hilang/invalid, grade kosong, submission tidak ada, atau periode campur tidak menghasilkan false match/mismatch dan menjelaskan coverage.
7. Penyelenggara yang tidak dipilih/tidak mengirim ditandai sebagai tidak tercakup, dan borrower tidak dilaporkan seolah tidak ada di sana.
8. Uji header berubah, unit tenor belum pasti, angka string, tanggal invalid, dan kode campuran.
9. Tidak ada label fraud/lunas dari aplikasi.
10. Hanya loopback; file tidak accessible melalui static serving.
11. Keyboard dan pembaca layar untuk alur impor/tabel.

### Dataset

- Workbook masked yang tersedia dipakai lokal sebagai fixture; jangan commit file ke Git.
- Tambahkan dataset sintetis berisi leading zero, multi-loan borrower, multi-provider, duplikasi, missing month, null/invalid.
- Benchmark tidak memuat identitas asli.

---

## 18. Rencana pengerjaan

Estimasi waktu belum ditetapkan sampai OS, definisi file, rule, dan skala diketahui.

### Status implementasi saat ini

- **Fondasi: tersedia.** FastAPI, Svelte 5, PostgreSQL, migrasi salinan database DuckDB lama, skema Better Auth lokal, dan penyajian frontend dalam satu origin. Pembuatan akun admin awal masih membutuhkan password yang dipilih pemilik sistem.
- **Ingestion: tersedia.** Upload manual XLSX/CSV satu file per proses, dengan preview, validasi, versioning, commit ke PostgreSQL, serta salinan snapshot Parquet dengan checksum. Batas aplikasi 500 MiB per file. Di mesin pengembangan, parser menyelesaikan CSV contoh 113 MiB/361.761 baris dalam 6,15 detik dan fixture sintetis sekitar 500 MiB/1.598.917 baris dalam 23,3 detik, tanpa baris ditolak; staging Parquet fixture sekitar 117,5 MB. Ini mengukur parsing, validasi, dan penulisan staging Parquet, belum upload jaringan, salin ke PostgreSQL, atau commit penuh pada mesin target.
- **Analitik: tersedia sebagian.** DuckDB membaca ringkasan Parquet; dashboard, perbandingan credit grade, penelusuran pinjaman, ekspor, dan aksi analisis batch per bulan tersedia. Perluasan penuh seluruh skenario RADAR belum selesai.
- **Skala data: ditingkatkan, belum terukur.** Parser mengiterasi sumber XLSX/CSV, commit memakai insert berkelompok dan cache borrower lokal, sementara endpoint perbandingan mengagregasi grade di database dan hanya memuat bukti untuk halaman hasil. Benchmark target 300–400 ribu baris per file dan 4 file per bulan masih wajib dilakukan.
- **Antarmuka dan prototipe: tersedia.** Grafik dashboard utama memakai Apache ECharts; aplikasi prototipe Streamlit memakai API dan login Better Auth.
- **Hardening/distribusi: masih perlu dikerjakan.** Pemulihan konsistensi PostgreSQL/Parquet, backup/restore, benchmark, dan paket desktop belum selesai.

### Tahap 0 — Discovery/sign-off

- Tutup keputusan terbuka.
- Finalisasi kamus field, mandatory, alias, unit, kode.
- Review 15 rule beserta contoh dan sumber.
- Putuskan OS, retensi, keamanan, backup.
- Setujui wireframe.

**Keluar bila:** tidak ada kalkulasi yang bergantung pada unit/ambang belum jelas.

### Tahap 1 — Fondasi

FastAPI + Svelte 5/Vite, PostgreSQL schema migration, Parquet staging/catalog, DuckDB query, error/logging aman, layout dan design tokens.

**Keluar bila:** aplikasi start/stop, migration berjalan, network runtime tidak keluar.

### Tahap 2 — Ingestion/validasi

Reader XLSX/CSV, mapping, preview, laporan isu, hash, duplicate detection, versi, transaction commit/rollback.

**Keluar bila:** tidak ada baris hilang diam-diam; workbook baseline berhasil setelah mapping disetujui.

### Tahap 3 — Snapshot/eksplorasi

Loan/chargeoff snapshot, daftar submission, entitas borrower bersama dan HMAC match key, tabel data, ringkasan coverage lintas penyelenggara, compare bulan.

**Keluar bila:** multi-loan borrower tetap tersimpan per baris; borrower yang sama lintas penyelenggara dapat dicocokkan dengan aman; identitas tak valid tidak di-auto-match; coverage periode/provider terlihat.

### Tahap 4 — Rules/temuan

Rule catalog dan approval, runner versioned, skenario P0 perbedaan credit grade lintas penyelenggara, variasi grade dalam satu penyelenggara, findings/evidence rows, pagination, status parsial.

**Keluar bila:** hanya rule approved yang dapat berjalan; run mengunci satu periode dan beberapa submission; mismatch, grade multi-nilai, null dan incomplete coverage memiliki hasil yang benar dan terlacak.

### Tahap 5 — Dashboard/ekspor

KPI/tren/distribusi, filter, ekspor CSV/XLSX, peringatan kerahasiaan.

**Keluar bila:** angka UI = ekspor untuk filter sama.

### Tahap 6 — Hardening/distribusi

Resource limits, Origin/CSRF, file permissions, backup/restore, benchmark, uji install OS target, paket offline.

**Keluar bila:** loopback-only, restore teruji, QA selesai, owner menerima kebijakan data/rule.

---

## 19. Risiko dan mitigasi

| Risiko | Dampak | Mitigasi |
|---|---|---|
| Unit Tenor atau periode beda per template | Perhitungan tanggal salah | Simpan nilai/unit mentah, mapping per template, nonaktifkan rule sebelum sign-off. |
| ID/kode otomatis jadi angka | Nol depan hilang | Simpan sebagai VARCHAR dan fixture leading zero. |
| Dedupe borrower menghapus pinjaman sah | Portofolio kurang hitung | PK submission+row; duplikasi loan ID hanya issue untuk review. |
| Salah match borrower antar penyelenggara | Perbandingan credit grade salah dan sensitif | Gunakan hanya identifier exact yang disetujui via HMAC; nama fuzzy tidak dipakai; nilai invalid tidak dicocokkan; tampilkan evidence masked dan sumber tiap pinjaman. |
| Grade dari skala berbeda dianggap sebanding secara ordinal | Penafsiran risiko keliru | MVP membandingkan label mentah saja; mapping common scale harus berversi dan disetujui owner sebelum menilai lebih tinggi/rendah. |
| File penyelenggara/periode tidak lengkap | False conclusion dari cakupan parsial | Run mengunci period dan submission eksplisit; tampilkan provider yang ikut/tidak ada/tidak dipilih, jangan tafsirkan tidak ada baris sebagai tidak ada borrower. |
| Secret HMAC hilang atau dirotasi | Borrower histori tidak lagi dapat ditautkan | Tetapkan backup/rotasi key dan prosedur rebuild dari raw yang masih berada dalam retensi sebelum rilis operasional. |
| Missing loan dianggap lunas | Kesimpulan salah | Status “tidak tercantum”; tampilkan gap periode. |
| Penyelenggara dicampur lender | Filter/aggregasi salah | Konsep/domain dipisahkan. |
| Rule referensi dianggap resmi | False positive dan risiko salah label | Draft, pemilik, sumber, test case, approval, istilah indikasi. |
| PII bisa diakses pengguna perangkat lain | Kebocoran | Loopback, token, OS private folder, disk encryption, masking, retensi. |
| Template Excel berubah | Parser salah | Preview, mapping berversi, row accounting, original+hash. |
| PostgreSQL/Parquet tidak konsisten setelah proses berhenti | Submission berstatus commit dengan file Parquet hilang/sebagian | Staging + checksum + atomic rename + recovery dari katalog PostgreSQL. |
| File 100–500 MB atau volume melebihi kapasitas perangkat | Lambat/kehabisan memori atau ruang disk | Pecah upload menjadi request 16 MiB agar tetap lewat proxy/CDN dengan batas 100 MB per request; gabungkan ke file privat di server, proses streaming, batasi 500 MiB per file, tampilkan progres transfer nyata dan animasi selama parsing, pagination, benchmark. |
| Tautan folder OneDrive tidak dapat diakses atau cakupannya tidak jelas | File tidak ditemukan atau diambil di luar cakupan yang dimaksud | Tentukan autentikasi/izin, cakupan folder, pemilihan file, dan perlakuan file baru/berubah sebelum implementasi; tampilkan daftar file sebelum import. |
| Master kode sudah lama | Label salah | Source/effective date, version, tampilkan unknown code. |

---

## 20. Keputusan terbuka sebelum coding

| # | Pertanyaan | Dampak |
|---|---|---|
| 1 | Identifier apa yang sah dan stabil untuk match lintas penyelenggara: apakah NIK/nomor identitas penerima dana dapat digunakan? Apa perlakuan NIK hilang, invalid, badan usaha, dan identifier bermask atau kehilangan nol depan? | False match, coverage, kebijakan privasi dan secret HMAC. |
| 2 | Apakah skala credit grade tiap penyelenggara sama? Jika tidak, apakah tersedia mapping resmi dan berversi ke skala bersama? Tanpa mapping MVP hanya membandingkan label mentah. | Makna hasil, urutan risiko, dan scope rule. |
| 3 | Apakah run memakai semua submission current yang tersedia atau pilihan pemeriksa? Bagaimana label coverage parsial dan penyelenggara yang belum melapor? | Cakupan agregasi dan interpretasi hasil. |
| 4 | Apakah semua grade unik per borrower dan penyelenggara perlu ditampilkan? Usulan MVP: tampilkan seluruh set dan tandai variasi internal. | Definisi mismatch dan agregasi borrower. |
| 5 | Bagaimana secret HMAC disimpan, dicadangkan, dirotasi, dan dipulihkan; berapa retensi raw file/snapshot/export/log? | Keberlanjutan identitas, privasi, dan recovery. |
| 6 | OS: macOS, Windows, atau keduanya? Local web saja atau installer .exe? | Build, dependencies, permission, startup. |
| 7 | Header dan mandatory resmi? Apakah header selalu baris 3? | Parser/mapping/error blocking. |
| 8 | Unit tenor hari atau bulan per penyelenggara? | Tipe data dan rule tenor. |
| 9 | ID Pinjaman/Nomor Kontrak unik dan stabil lintas bulan? | Matching snapshot. |
| 10 | 15 skenario RADAR harus ditiru, disesuaikan, atau jadi inspirasi? Siapa owner/reviewer dan apa sumber resmi definisi tiap rule? | Aktivasi serta validitas rule. |
| 11 | Definisi/sumber resmi BMPP, NPL/TWP, manfaat ekonomi, denominator dan kategori lender? | Rumus/label temuan. |
| 12 | Jumlah penyelenggara, baris bulanan, ukuran maksimum, dan histori tahun? | Limit, kinerja, storage. |
| 13 | Satu orang satu perangkat atau beberapa pemeriksa berbagi data? | Auth, audit, local architecture. |
| 14 | Output wajib: template XLSX, CSV, ringkasan pimpinan? | Desain ekspor. |
| 15 | OneDrive (tahap berikutnya): tautan folder dapat dibuka tanpa login dan file di subfolder ikut disertakan. Satu file diproses sebagai satu submission. | Dikonfirmasi pada meeting; implementasi ditunda sampai alur manual siap. |
| 16 | Batas upload manual adalah 500 MB per file; satu proses import hanya memuat satu file. | Dikonfirmasi pada meeting. |
| 17 | Pengguna memilih format XLSX atau CSV sebelum memilih satu file. | Dikonfirmasi pada meeting. |
| 18 | Template Outstanding Pendanaan tidak berubah: 42 nama dan urutan kolom tetap. Satu batch hanya memuat satu file. | Dikonfirmasi pengguna; jalur impor khusus boleh mengandalkan skema tetap dan menolak jumlah kolom yang menyimpang. |
| 19 | Field domain pada tabel pinjaman disimpan sebagai teks/VARCHAR. Tidak ada M2O atau master data domain yang harus dipelihara pengguna; operator/penyelenggara hanya dimensi teknis hasil impor. | Keputusan implementasi: hindari konversi nilai sumber dan kerja join/sinkronisasi master yang tidak dibutuhkan. |
| 20 | Tahap saat ini fokus upload manual untuk file 100–500 MB. Impor tautan OneDrive, tanpa login, termasuk subfolder, dikerjakan belakangan. | Dikonfirmasi pengguna; satu file dari folder menjadi satu batch. |
| 21 | Domain publik tetap melewati Cloudflare; upload file besar menggunakan request terpisah di bawah batas Cloudflare dan dirangkai kembali pada server. | Pilihan gratis agar upload 100–500 MiB tetap dapat berjalan tanpa membuka origin langsung atau menaikkan paket. |

### Sesi validasi

1. Tegaskan istilah dan kunci pinjaman.
2. Walkthrough workbook: header, kolom, unit, kode, date/number formats, sheet.
3. Setujui identifier untuk match borrower lintas penyelenggara, perlakuan data kosong/invalid, serta kebijakan secret.
4. Setujui interpretasi credit grade: kesamaan label mentah versus mapping resmi skala bersama.
5. Review 15 skenario RADAR dengan owner; tulis formula, sumber, dan contoh.
6. Setujui layar upload, dashboard, detail, perbandingan lintas penyelenggara.
7. Putuskan OS, retensi, keamanan, backup, skala dan cakupan submission.
8. Terbitkan PRD v1.0 setelah butir yang memengaruhi pencocokan dan interpretasi ditutup.

---

## 21. Temuan referensi dan batas pemeriksaan

### Teramati

- RADAR.exe adalah paket PyInstaller. Inventory statis mengidentifikasi Python 3.14, backend FastAPI, frontend HTML/CSS/JavaScript, webview assets, parser multi-sheet, dan engine analisis berbasis DuckDB.
- UI memperlihatkan upload, ringkasan eksekutif, 15 skenario, resume TWP vs NPF, detail temuan, dan ekspor nominatif.
- File konfigurasi menyebut 15 ID skenario aktif.
- Modul parser memiliki fungsi untuk membaca beberapa format Excel/CSV dan menormalisasi header/kolom.
- Workbook contoh berisi Outstanding Pendanaan dan Hapus Buku; sheet utama memiliki 42 kolom bernama dan dua kolom trailing kosong.

### Batas pemeriksaan

- RADAR.exe tidak dijalankan.
- Bytecode Python 3.14 dilihat melalui metadata, nama fungsi, dan ringkasan konstanta. Source code tidak dipulihkan.
- Petunjuk formula statis tidak membuktikan query runtime, hasil, behavior error, atau kepatuhan.
- Baris ini mencatat batas pemeriksaan pada tahap discovery PRD; implementasi project dilakukan setelah tahap tersebut.

### Artefak bukti

- RADAR.exe — SHA-256: 691120e20ab7e7ddb097fc3dc361f78910ebe75c16998344e099539d9b66bed9.
- Inventory REA: ev_3fd5eafc4a8df1a2bc210f294f8742858a3a12d4fa7e98c46d62a7b2a0cc921b.
- Konfigurasi 15 skenario (ekstraksi statis): ev_731c3361c8c78db5536d81b169bc2130c5a594905fec95151d14088f4ee5d313.
- Bytecode engine skenario: ev_871710b8343f5e56277491da9c3054301f696b8229a70ad5ceeb41315c0a07f0.
- Bytecode parser: ev_d42527c0c4bf4d84c59e999e9b3a7f22ac100e221e51fea3a3a5e0c92516d607.
- Workbook: Data Nominatof Periode - Juni26 (Masking).xlsx.

---

## 22. Referensi

### Produk rujukan

- [NgodingPakeAI](https://www.ngodingpakeai.com/) — halaman yang diperiksa menampilkan alur plan/desain, template/showcase, dan sync codebase. PRD ini mengikuti alur plan → desain → kebutuhan/data → implementasi bertahap.

### Dokumentasi teknologi

- [FastAPI](https://fastapi.tiangolo.com/) — API bertipe, OpenAPI, dan docs interaktif.
- [Svelte 5](https://svelte.dev/docs/svelte/overview) — frontend SPA utama.
- [PostgreSQL Documentation](https://www.postgresql.org/docs/) — database transaksi.
- [Apache Parquet](https://parquet.apache.org/docs/) — format penyimpanan kolumnar.
- [Apache ECharts](https://echarts.apache.org/handbook/en/) — grafik interaktif.
- [Streamlit](https://docs.streamlit.io/) — aplikasi prototipe.
- [Vite Guide](https://vite.dev/guide/) — dev server dan build aset statis.
- [DuckDB Python API](https://duckdb.org/docs/current/clients/python/overview).
- [Polars User Guide](https://docs.pola.rs/user-guide/getting-started/).
- [TanStack Table](https://tanstack.com/table/latest/docs/overview).
- [Apache ECharts Handbook](https://echarts.apache.org/handbook/en/).
- [uv Projects](https://docs.astral.sh/uv/guides/projects/).
- [OWASP File Upload Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html).


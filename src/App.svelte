<script lang="ts">
  import { onMount } from 'svelte'
  import { getCurrentWindow } from '@tauri-apps/api/window'
  import { listen } from '@tauri-apps/api/event'
  import { invoke } from '@tauri-apps/api/core'
  import { ask } from '@tauri-apps/plugin-dialog'
  import { check } from '@tauri-apps/plugin-updater'
  import { relaunch } from '@tauri-apps/plugin-process'
  import { api, selectExportDestination, selectImportSource, type Candidate } from './lib/desktop'

  let serviceReady = false
  let serviceError = ''
  let updateStatus: 'checking' | 'available' | 'installing' | 'error' | 'ready' = 'checking'
  let pendingUpdate: Awaited<ReturnType<typeof check>> = null
  let updateVersion = ''
  let updateProgress = ''
  let updateError = ''
  let candidates: Candidate[] = []
  let reviewOpen = false
  let reviewRows: { path: string; file_name: string; sheet_name?: string | null; header_row?: number; mapping?: { field: string; column: string; index: number }[]; unmapped_columns?: string[]; valid: boolean; source_rows: number; accepted_rows: number; skipped_rows: number; warning_count: number; warnings: { row: number; field: string; reason: string }[]; errors: string[] }[] = []
  let busy = false
  let importJobId: string | null = null
  let importProgress = ''
  let cancelRequested = false
  let exitPromptOpen = false
  let mappingItem: Candidate | null = null
  let mappingRow = '1'
  let mappingHeaders: string[] = []
  let mappingFields: Record<string, string> = {}
  let mappingDraft: Record<string, string> = {}
  let mappingFormat = { csv_encoding: 'auto', csv_delimiter: 'auto', number_locale: 'auto' }

  function openMapping(item: Candidate) {
    mappingItem = item
    mappingRow = String(item.header_row ?? 1)
    mappingHeaders = []
    mappingFields = {}
    mappingDraft = {}
    mappingFormat = item.import_format ? { ...item.import_format } : { csv_encoding: 'auto', csv_delimiter: 'auto', number_locale: 'auto' }
  }

  async function inspectMapping() {
    if (!mappingItem || !/^\d+$/.test(mappingRow) || Number(mappingRow) < 1 || Number(mappingRow) > 10000) { serviceError = 'Baris header harus antara 1 dan 10000.'; return }
    try {
      const result = await api<{ headers: string[]; mapping: Record<string, number>; fields: Record<string, string> }>('/imports/columns', {
        method: 'POST', body: JSON.stringify({ path: mappingItem.path, sheet_name: mappingItem.selected_sheet || null, header_row: Number(mappingRow), format: mappingFormat }),
      })
      mappingHeaders = result.headers
      mappingFields = Object.fromEntries(Object.entries(result.fields).map(([label, field]) => [field, label]))
      mappingDraft = Object.fromEntries(Object.keys(mappingFields).map(field => [field, String(result.mapping[field] ?? -1)]))
      serviceError = ''
    } catch (error) { serviceError = error instanceof Error ? error.message : 'Header tidak dapat diperiksa.' }
  }

  function saveMapping() {
    if (!mappingItem || !mappingHeaders.length) return
    mappingItem.header_row = Number(mappingRow)
    mappingItem.column_mapping = Object.fromEntries(Object.entries(mappingDraft).map(([field, index]) => [field, Number(index)]))
    mappingItem.import_format = { ...mappingFormat }
    mappingItem = null
  }
  let hasSessionData = false
  let statusMessage = ''
  let selected = new Set<string>()
  let storage: { location: string; used_bytes: number; free_bytes: number } | null = null
  let dashboardMonth = `${new Date().getFullYear()}-${String(new Date().getMonth() + 1).padStart(2, '0')}`
  const monthValue = (value: string | null | undefined) => value && /^\d{4}-\d{2}/.test(value) ? value.slice(0, 7) : ''
  type Summary = { reporting_period: string; platforms: { platform_name: string; loan_rows: number; outstanding_amount: number | null; twp90_amount: number | null; twp90_percent: number | null; npf_gross_amount: number | null; npf_valid_outstanding: number | null; npf_gross_percent: number | null; missing_dpd_rows: number; missing_kol_rows: number; missing_amount_rows: number; negative_amount_rows: number }[] }
  let dashboard: Summary | null = null
  type Lender = { platform_name: string; lender_ref: string; lender_name: string; lender_key_type: string; grouped_count?: number; outstanding_amount: number; platform_outstanding: number; lender_share_percent: number | null; loan_count: number; borrower_count: number; quality_codes: { code: string | null; outstanding_amount: number; outstanding_share_percent: number | null; loan_count: number; borrower_count: number }[] }
  type LenderEvidence = { borrower_name: string | null; borrower_ref: string | null; loan_id: string | null; contract_no: string | null; quality_code: number | null; outstanding_amount: string | null; source_file: string; source_row_no: number }
  type Borrower = { borrower_key: string; borrower_ref: string; borrower_name: string; total_outstanding: number | null; platform_count: number; criteria_flags: { platforms_gt3: boolean; outstanding_gt_100m: boolean; kol_3_5: boolean; quality_different: boolean; within_platform_difference: boolean; across_platform_difference: boolean }; within_platform_difference: boolean; across_platform_difference: boolean; platforms: { platform_name: string; outstanding_amount: number | null; quality_codes: number[] }[] }
  let lenders: Lender[] = []
  let lenderCoverage = { missing_lender_rows: 0, unassigned_outstanding: 0, missing_outstanding_rows: 0 }
  let lenderEvidence: { lender: Lender; items: LenderEvidence[]; total: number; offset: number } | null = null
  let borrowers: Borrower[] = []
  let borrowerTotal = 0
  let missingIdentityRows = 0
  let borrowerSearch = ''
  let borrowerCriterion = 'all'
  let borrowerOffset = 0
  let selectedPlatforms: string[] = []
  let availablePlatforms: string[] = []
  let dashboardRequest = 0
  let latestRun: { run_id: string; status: string; completed_at: string | null } | null = null
  let analysisDetail: { status: string; reporting_period: string; inputs: { submission_id: string; platform_name: string; sha256: string; file_name: string; mutation_seq: number }[] } | null = null

  async function showAnalysisDetail() {
    if (!latestRun) return
    try { analysisDetail = await api<typeof analysisDetail>(`/analysis-runs/${latestRun.run_id}`) }
    catch (error) { serviceError = error instanceof Error ? error.message : 'Rincian analisis tidak dapat dimuat.' }
  }
  async function showLenderEvidence(lender: Lender, offset = 0) {
    try {
      const params = new URLSearchParams({ reporting_period: `${dashboardMonth}-01`, platform_name: lender.platform_name,
        lender_ref: lender.lender_ref, offset: String(offset), limit: '50' })
      const result = await api<{ items: LenderEvidence[]; total: number }>(`/dashboard/lender-kol-loans?${params}`)
      lenderEvidence = { lender, items: result.items, total: result.total, offset }
    } catch (error) { serviceError = error instanceof Error ? error.message : 'Bukti pinjaman lender tidak dapat dimuat.' }
  }
  type Evidence = { platform_name: string; lender_name: string | null; loan_id: string | null; contract_no: string | null; quality_code: number | null; days_past_due: number | null; outstanding_amount: string | null; source_file: string; source_row_no: number }
  type EvidencePerson = Pick<Borrower, 'borrower_key' | 'borrower_name' | 'borrower_ref'>
  let evidenceBorrower: EvidencePerson | null = null
  let evidenceItems: Evidence[] = []
  let evidenceTotal = 0
  let evidenceOffset = 0
  let evidenceMonth = ''
  let evidencePlatforms: string[] = []

  async function showEvidence(borrower: EvidencePerson, offset = 0) {
    evidenceBorrower = borrower
    evidenceOffset = offset
    const params = new URLSearchParams({ reporting_period: `${evidenceMonth}-01`, borrower_key: borrower.borrower_key,
      platforms_json: JSON.stringify(evidencePlatforms), limit: '50', offset: String(offset) })
    try {
      const result = await api<{ items: Evidence[]; total: number }>(`/dashboard/borrower-loans?${params}`)
      evidenceItems = result.items
      evidenceTotal = result.total
    } catch (error) { serviceError = error instanceof Error ? error.message : 'Rincian pinjaman gagal dimuat.' }
  }

  function openEvidence(borrower: EvidencePerson) {
    serviceError = ''
    evidenceMonth = dashboardMonth
    evidencePlatforms = [...selectedPlatforms]
    evidenceItems = []
    evidenceTotal = 0
    void showEvidence(borrower)
  }

  async function startAnalysis() {
    busy = true
    serviceError = ''
    try {
      const result = await api<{ reused: boolean }>('/analysis-runs', { method: 'POST', body: JSON.stringify({ reporting_period: `${dashboardMonth}-01`, platforms: selectedPlatforms }) })
      await refreshDashboard()
      statusMessage = result.reused ? 'Hasil analisis yang sama digunakan kembali.' : 'Analisis selesai.'
    } catch (error) { serviceError = error instanceof Error ? error.message : 'Analisis gagal.' }
    finally { busy = false }
  }

  async function exportDashboard(format: 'xlsx' | 'csv') {
    try {
      const path = await selectExportDestination(dashboardMonth, format)
      if (!path) return
      busy = true
      serviceError = ''
      const result = await api<{ loan_rows: number; borrower_rows?: number }>(format === 'xlsx' ? '/exports/dashboard' : '/exports/loans-csv', {
        method: 'POST', body: JSON.stringify({ path, reporting_period: `${dashboardMonth}-01`, platforms: selectedPlatforms }),
      })
      statusMessage = `Ekspor selesai: ${result.loan_rows.toLocaleString('id-ID')} pinjaman${result.borrower_rows == null ? '' : ` dan ${result.borrower_rows.toLocaleString('id-ID')} borrower`}.`
    } catch (error) {
      serviceError = error instanceof Error ? error.message : 'Ekspor gagal.'
    } finally { busy = false }
  }

  async function requestClose() {
    if (exitPromptOpen) return
    exitPromptOpen = true
    try {
      if (!hasSessionData && !busy || await ask(busy
        ? 'Proses masih berlangsung. Menutup aplikasi dapat membatalkan proses. Tetap tutup?'
        : 'Data dan hasil sesi akan dibersihkan saat aplikasi dibuka kembali. Pastikan hasil sudah diekspor. Tutup aplikasi?',
        { title: 'Tutup Nominatif Analyst', kind: 'warning' })) await invoke('confirm_exit')
    } catch (error) { serviceError = error instanceof Error ? error.message : 'Aplikasi tidak dapat ditutup dengan aman.' }
    finally { exitPromptOpen = false }
  }

  async function checkForUpdates() {
    updateStatus = 'checking'
    updateError = ''
    updateProgress = ''
    pendingUpdate = null
    updateVersion = ''
    try {
      if (import.meta.env.DEV) {
        updateStatus = 'ready'
        return
      }
      const update = await check({ timeout: 15000 })
      if (update) {
        pendingUpdate = update
        updateVersion = update.version
        updateStatus = 'available'
        return
      }
      updateStatus = 'ready'
    } catch (error) {
      updateError = error instanceof Error ? error.message : 'Pembaruan tidak dapat diperiksa.'
      updateStatus = 'error'
    }
  }

  async function installRequiredUpdate() {
    if (!pendingUpdate || updateStatus === 'installing') return
    updateStatus = 'installing'
    updateError = ''
    updateProgress = `Mengunduh dan memasang versi ${updateVersion}`
    try {
      await pendingUpdate.downloadAndInstall(event => {
        if (event.event === 'Finished') updateProgress = 'Pembaruan siap dipasang'
      })
      updateProgress = 'Memulai ulang aplikasi'
      await relaunch()
    } catch (error) {
      updateError = error instanceof Error ? error.message : 'Pembaruan tidak dapat dipasang.'
      updateStatus = 'error'
    }
  }

  onMount(() => {
    let unlisten: (() => void) | undefined
    let unlistenExit: (() => void) | undefined
    const window = getCurrentWindow()
    window.onCloseRequested(async event => {
      event.preventDefault()
      void requestClose()
    }).then(stop => { unlisten = stop }).catch(error => { serviceError = String(error) })
    void listen('app-exit-requested', () => { void requestClose() }).then(stop => { unlistenExit = stop }).catch(error => { serviceError = String(error) })
    void (async () => {
      try {
        await checkForUpdates()
        if (updateStatus !== 'ready') return
        const state = await api<{ status: string; storage: typeof storage }>('/session/status')
        serviceReady = state.status === 'ready'
        storage = state.storage
        await refreshDashboard()
      } catch (error) {
        serviceError = error instanceof Error ? error.message : 'Layanan analisis lokal belum siap.'
      }
    })()
    return () => { unlisten?.(); unlistenExit?.() }
  })

  async function refreshDashboard() {
    if (!serviceReady) return
    const request = ++dashboardRequest
    const month = dashboardMonth
    const scopeSelection = [...selectedPlatforms]
    const offset = borrowerOffset
    const search = borrowerSearch
    const criterion = borrowerCriterion
    try {
      const period = `reporting_period=${month}-01`
      const all = await api<Summary>(`/dashboard/summary?${period}`)
      const scope = `&platforms_json=${encodeURIComponent(JSON.stringify(scopeSelection))}`
      const [summary, lenderResult, borrowerResult, history] = await Promise.all([
        scopeSelection.length ? api<Summary>(`/dashboard/summary?${period}${scope}`) : Promise.resolve(all),
        api<{ display_items: Lender[]; coverage: typeof lenderCoverage }>(`/dashboard/lender-kol-distribution?${period}${scope}`),
        loadBorrowers(month, scopeSelection, offset, search, criterion),
        api<{ items: { run_id: string; status: string; completed_at: string | null }[] }>(`/analysis-runs?${period}${scope}`),
      ])
      if (request !== dashboardRequest) return
      availablePlatforms = all.platforms.map(item => item.platform_name)
      dashboard = summary
      lenders = lenderResult.display_items
      lenderCoverage = lenderResult.coverage
      borrowers = borrowerResult.items
      borrowerTotal = borrowerResult.total
      missingIdentityRows = borrowerResult.missing_identity_rows
      latestRun = history.items[0] ?? null
    }
    catch (error) { if (request === dashboardRequest) { dashboard = null; serviceError = error instanceof Error ? error.message : 'Ringkasan belum dapat dimuat.' } }
  }

  async function changeDashboardMonth() {
    borrowerOffset = 0
    selectedPlatforms = []
    await refreshDashboard()
  }

  function stepDashboardMonth(offset: number) {
    const [year, month] = dashboardMonth.split('-').map(Number)
    const next = new Date(year, month - 1 + offset, 1)
    dashboardMonth = `${next.getFullYear()}-${String(next.getMonth() + 1).padStart(2, '0')}`
    void changeDashboardMonth()
  }

  async function loadBorrowers(month = dashboardMonth, platforms = selectedPlatforms, offset = borrowerOffset, search = borrowerSearch, criterion = borrowerCriterion) {
    const params = new URLSearchParams({
      reporting_period: `${month}-01`, limit: '50', offset: String(offset),
      search, criterion, platforms_json: JSON.stringify(platforms),
    })
    return api<{ items: Borrower[]; total: number; missing_identity_rows: number }>(`/dashboard/borrower-exposures?${params}`)
  }

  async function applyBorrowerFilters() {
    borrowerOffset = 0
    try {
      const result = await loadBorrowers()
      borrowers = result.items
      borrowerTotal = result.total
      missingIdentityRows = result.missing_identity_rows
      serviceError = ''
    } catch (error) {
      serviceError = error instanceof Error ? error.message : 'Pencarian borrower gagal.'
    }
  }

  async function moveBorrowerPage(step: number) {
    borrowerOffset = Math.max(0, Math.min(borrowerOffset + step * 50, Math.max(0, borrowerTotal - 1)))
    try {
      const result = await loadBorrowers()
      borrowers = result.items
      borrowerTotal = result.total
      missingIdentityRows = result.missing_identity_rows
    } catch (error) {
      serviceError = error instanceof Error ? error.message : 'Halaman borrower gagal dimuat.'
    }
  }

  let view: 'upload' | 'dashboard' | 'loans' | 'submissions' | 'settings' = 'upload'
  type Loan = { platform_name: string; lender_name: string | null; borrower_name: string | null; borrower_ref: string | null; loan_id: string | null; outstanding_amount: string | null; quality_code: number | null; days_past_due: number | null; source_file: string; source_row_no: number; submission_id: string; contract_no: string | null; credit_grade: string | null }
  type Submission = { submission_id: string; platform_name: string; reporting_period: string; file_name: string; accepted_rows: number; created_at: string; status: string; replaces_submission_id: string | null }
  let loans: Loan[] = []
  let loanTotal = 0
  let loanOffset = 0
  let loanSearch = ''
  let submissions: Submission[] = []
  async function loadLoans() {
    try {
      const params = new URLSearchParams({ reporting_period: `${dashboardMonth}-01`, search: loanSearch, limit: '50', offset: String(loanOffset) })
      const result = await api<{items: Loan[]; total: number}>(`/loans?${params}`)
      loans = result.items
      loanTotal = result.total
    } catch (error) { serviceError = error instanceof Error ? error.message : 'Data pinjaman gagal dimuat.' }
  }

  async function loadSubmissions() {
    try { submissions = (await api<{items: Submission[]}>('/submissions')).items }
    catch (error) { serviceError = error instanceof Error ? error.message : 'Submission gagal dimuat.' }
  }

  function chooseReplacement(item: Candidate) {
    const target = submissions.find(sub => sub.submission_id === item.replaces_submission_id)
    if (target) {
      item.platform_name = target.platform_name
      item.reporting_period = target.reporting_period.slice(0, 7)
    }
  }

  async function setView(next: typeof view) {
    view = next
    serviceError = ''
    if (next === 'loans') { loanOffset = 0; await Promise.all([loadLoans(), loadSubmissions()]) }
    if (next === 'submissions') await loadSubmissions()
    if (next === 'dashboard') await refreshDashboard()
    if (next === 'settings') {
      try { storage = (await api<{ storage: typeof storage }>('/session/status')).storage }
      catch (error) { serviceError = error instanceof Error ? error.message : 'Penyimpanan tidak dapat dimuat.' }
    }
  }

  async function deleteSubmission(item: Submission) {
    if (!await ask(`Hapus data sesi dari ${item.file_name}? File sumber tidak diubah.`, { title: 'Hapus submission', kind: 'warning' })) return
    busy = true
    try {
      await api(`/submissions/${item.submission_id}`, { method: 'DELETE' })
      await loadSubmissions()
      statusMessage = 'Submission dihapus dari sesi dan ringkasan diperbarui.'
    } catch (error) { serviceError = error instanceof Error ? error.message : 'Penghapusan gagal.' }
    finally { busy = false }
  }

  let loanDialog = false
  let sourceDetail: { loan: Loan; items: [string, string | null][]; canonical_values: Record<string, string | null>; source_available: boolean; sheet_name: string | null } | null = null
  let editingLoan: Loan | null = null
  let loanForm = { submission_id: '', lender_name: '', borrower_name: '', borrower_identity_no: '', loan_id: '', contract_no: '', credit_grade: '', days_past_due: '', outstanding_amount: '', quality_code: '' }

  async function showSource(loan: Loan) {
    try {
      const result = await api<{ items: [string, string | null][]; canonical_values: Record<string, string | null>; source_available: boolean; sheet_name: string | null }>(`/loans/${loan.submission_id}/${loan.source_row_no}/source`)
      sourceDetail = { loan, ...result }
    } catch (error) { serviceError = error instanceof Error ? error.message : 'Sumber pinjaman tidak dapat dimuat.' }
  }

  function editLoan(loan?: Loan) {
    editingLoan = loan ?? null
    loanForm = { submission_id: loan?.submission_id ?? submissions.find(item => item.status === 'committed')?.submission_id ?? '', lender_name: loan?.lender_name ?? '', borrower_name: loan?.borrower_name ?? '', borrower_identity_no: '', loan_id: loan?.loan_id ?? '', contract_no: loan?.contract_no ?? '', credit_grade: loan?.credit_grade ?? '', days_past_due: loan?.days_past_due?.toString() ?? '', outstanding_amount: loan?.outstanding_amount?.toString() ?? '', quality_code: loan?.quality_code?.toString() ?? '' }
    loanDialog = true
  }

  async function saveLoan() {
    if (!loanForm.submission_id || !(loanForm.loan_id.trim() || loanForm.contract_no.trim())) { serviceError = 'Pilih submission dan isi ID pinjaman atau nomor kontrak.'; return }
    busy = true
    serviceError = ''
    try {
      const payload = Object.fromEntries(Object.entries(loanForm).map(([key, value]) => [key, value.trim() || null]))
      const path = editingLoan ? `/loans/${editingLoan.submission_id}/${editingLoan.source_row_no}` : '/loans'
      await api(path, { method: editingLoan ? 'PUT' : 'POST', body: JSON.stringify(payload) })
      loanDialog = false
      hasSessionData = true
      await loadLoans()
      statusMessage = 'Pinjaman tersimpan dan analisis diperbarui.'
    } catch (error) { serviceError = error instanceof Error ? error.message : 'Pinjaman gagal disimpan.' }
    finally { busy = false }
  }

  async function deleteLoan(loan: Loan) {
    if (!await ask('Hapus pinjaman ini dari sesi? File sumber tidak diubah.', { title: 'Hapus pinjaman', kind: 'warning' })) return
    busy = true
    try {
      await api(`/loans/${loan.submission_id}/${loan.source_row_no}`, { method: 'DELETE' })
      await loadLoans()
      statusMessage = 'Pinjaman dihapus dan analisis diperbarui.'
    } catch (error) { serviceError = error instanceof Error ? error.message : 'Pinjaman gagal dihapus.' }
    finally { busy = false }
  }

  let sharepointUrl = ''

  async function discoverSharePoint() {
    if (!sharepointUrl.trim()) return
    busy = true
    serviceError = ''
    statusMessage = ''
    try {
      const result = await api<{ items: Candidate[]; scanned_directories: number; skipped: number }>('/imports/sharepoint', { method: 'POST', body: JSON.stringify({ url: sharepointUrl.trim() }) })
      await loadSubmissions()
      candidates = result.items.map(item => ({ ...item, reporting_period: monthValue(item.period_hint), platform_name: '' }))
      selected = new Set(result.items.filter(item => item.status === 'ready').map(item => item.path))
      statusMessage = `${result.items.length} file ditemukan dari folder publik.`
      sharepointUrl = ''
    } catch (error) { serviceError = error instanceof Error ? error.message : 'Folder tidak dapat diakses.' }
    finally { busy = false }
  }

  async function discover(kind: 'files' | 'folder') {
    serviceError = ''
    statusMessage = ''
    const paths = await selectImportSource(kind)
    if (!paths.length) return
    busy = true
    try {
      const result = await api<{ items: Candidate[]; scanned_directories: number; skipped: number }>('/imports/discover', {
        method: 'POST', body: JSON.stringify({ paths }),
      })
      await loadSubmissions()
      candidates = result.items
      candidates = candidates.map(item => ({ ...item, reporting_period: monthValue(item.period_hint), platform_name: '' }))
      selected = new Set(result.items.filter(item => item.status === 'ready').map(item => item.path))
      statusMessage = `${result.items.length} file ditemukan · ${result.scanned_directories} folder diperiksa · ${result.skipped} dilewati.`
    } catch (error) {
      serviceError = error instanceof Error ? error.message : 'Pemindaian file gagal.'
    } finally { busy = false }
  }

  function toggle(path: string) {
    const next = new Set(selected)
    next.has(path) ? next.delete(path) : next.add(path)
    selected = next
  }

  async function prepareImport() {
    busy = true
    try {
      const result = await api<{ accepted: number; message: string; items: typeof reviewRows }>('/imports/review', {
        method: 'POST', body: JSON.stringify({ paths: [...selected], sheets: Object.fromEntries(candidates.filter(item => selected.has(item.path) && item.selected_sheet).map(item => [item.path, item.selected_sheet])), header_rows: Object.fromEntries(candidates.filter(item => selected.has(item.path) && item.header_row).map(item => [item.path, item.header_row])), column_mappings: Object.fromEntries(candidates.filter(item => selected.has(item.path) && item.column_mapping).map(item => [item.path, item.column_mapping])), formats: Object.fromEntries(candidates.filter(item => selected.has(item.path) && item.import_format).map(item => [item.path, item.import_format])) }),
      })
      statusMessage = result.message
      reviewRows = result.items
      const invalid = result.items.filter(item => !item.valid)
      serviceError = ''
      statusMessage = invalid.length ? `${invalid.length} file tidak dapat diimpor dan dilewati; file lain tetap bisa dilanjutkan.` : result.message
      selected = new Set(result.items.filter(item => item.valid).map(item => item.path))
      reviewOpen = result.items.length > 0
    } catch (error) {
      serviceError = error instanceof Error ? error.message : 'Validasi file gagal.'
    } finally { busy = false }
  }

  async function exportValidationReport() {
    try {
      const path = await selectExportDestination(dashboardMonth, 'validation')
      if (!path) return
      busy = true
      serviceError = ''
      const items = reviewRows.map(row => {
        const candidate = candidates.find(item => item.path === row.path)
        return {
          file_name: row.file_name,
          platform_name: candidate?.platform_name ?? '',
          reporting_period: candidate?.reporting_period ?? '',
          valid: row.valid,
          source_rows: row.source_rows,
          accepted_rows: row.accepted_rows,
          skipped_rows: row.skipped_rows,
          warning_count: row.warning_count,
          warnings: row.warnings,
          errors: row.errors,
        }
      })
      await api('/exports/validation-report', { method: 'POST', body: JSON.stringify({ path, items }) })
      statusMessage = 'Laporan validasi tersimpan.'
    } catch (error) { serviceError = error instanceof Error ? error.message : 'Laporan validasi gagal disimpan.' }
    finally { busy = false }
  }

  async function commitImport() {
    const files = candidates.filter(item => selected.has(item.path))
    if (files.some(item => !item.platform_name?.trim() || !/^\d{4}-\d{2}$/.test(item.reporting_period ?? ''))) {
      serviceError = 'Lengkapi platform dan periode (YYYY-MM) untuk setiap file yang dipilih.'
      return
    }
    busy = true
    serviceError = ''
    try {
      const started = await api<{ job_id: string }>('/jobs/import', {
        method: 'POST', body: JSON.stringify({ files: files.map(item => ({
          path: item.path, expected_sha256: item.sha256, platform_name: item.platform_name?.trim(), reporting_period: `${item.reporting_period}-01`, sheet_name: item.selected_sheet || null, replaces_submission_id: item.replaces_submission_id || null, header_row: item.header_row || null, column_mapping: item.column_mapping ?? {}, format: item.import_format ?? {},
        })) }),
      })
      importJobId = started.job_id
      hasSessionData = true
      cancelRequested = false
      reviewOpen = false
      type ImportResult = { committed: number; failed: number; cancelled: number; items: { file_name: string; status: string; message?: string; rows?: number }[] }
      let result: ImportResult
      while (true) {
        const job = await api<{ status: string; completed: number; total: number; current_file: string | null; error: string | null; result: ImportResult | null }>(`/jobs/${started.job_id}`)
        importProgress = `${job.status === 'queued' ? 'Menunggu giliran' : cancelRequested ? 'Membatalkan' : 'Mengimpor'} · ${job.completed}/${job.total} file${job.current_file ? ` · ${job.current_file}` : ''}`
        if (job.status === 'failed') throw new Error(job.error ?? 'Job impor gagal.')
        if ((job.status === 'completed' || job.status === 'cancelled') && job.result) { result = job.result; break }
        await new Promise(resolve => setTimeout(resolve, 500))
      }
      if (result.committed) hasSessionData = true
      statusMessage = `${result.committed} file tersimpan · ${result.failed} file dilewati · ${result.cancelled} dibatalkan. ${result.items.filter(item => item.status === 'committed').map(item => `${item.file_name}: ${item.rows} baris`).join(' · ')}`
      const committedPaths = new Set(files.filter((_, index) => result.items[index]?.status === 'committed').map(item => item.path))
      candidates = candidates.filter(item => !committedPaths.has(item.path))
      selected = new Set(candidates.filter(item => item.status === 'ready').map(item => item.path))
      reviewOpen = false
      if (result.failed) statusMessage += ` File yang gagal dilewati: ${result.items.filter(item => item.status === 'failed').map(item => `${item.file_name} (${item.message})`).join(' · ')}`
      await refreshDashboard()
    } catch (error) {
      serviceError = error instanceof Error ? error.message : 'Impor gagal.'
    } finally { busy = false; importJobId = null; importProgress = ''; cancelRequested = false }
  }

  async function cancelImport() {
    if (!importJobId || cancelRequested) return
    try { await api(`/jobs/${importJobId}/cancel`, { method: 'POST' }); cancelRequested = true }
    catch (error) { serviceError = error instanceof Error ? error.message : 'Pembatalan gagal.' }
  }
</script>

<svelte:head><title>Nominatif Analyst</title></svelte:head>

{#if updateStatus !== 'ready'}
  <main class="update-gate" aria-live="polite">
    <div class="update-dialog" role="dialog" aria-modal="true" aria-labelledby="update-title" aria-describedby="update-description" tabindex="-1">
    <div class="update-mark" aria-hidden="true"><svg viewBox="0 0 32 32" fill="none"><path d="M8 5.5h11l5 5V26H8z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/><path d="M18.5 5.5v5h5M12 16h8M12 20h8M12 24h5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg></div>
    <div class="eyebrow">NOMINATIF ANALYST / PEMBARUAN</div>
    {#if updateStatus === 'checking'}
      <h1 id="update-title">Memeriksa pembaruan</h1><p id="update-description">Aplikasi memastikan versi terbaru sebelum dibuka</p>
    {:else if updateStatus === 'available'}
      <div class="update-version">Versi {updateVersion} tersedia</div>
      <h1 id="update-title">Pembaruan wajib</h1>
      <p id="update-description">Pasang versi terbaru sebelum menggunakan Nominatif Analyst. Aplikasi akan dibuka kembali setelah pembaruan selesai.</p>
      <button class="primary update-action" onclick={installRequiredUpdate}>Perbarui aplikasi</button>
    {:else if updateStatus === 'installing'}
      <h1 id="update-title">Pembaruan wajib sedang dipasang</h1><p id="update-description">{updateProgress || `Mengunduh dan memasang versi ${updateVersion}`}</p>
    {:else}
      <h1 id="update-title">{pendingUpdate ? 'Pemasangan pembaruan gagal' : 'Pemeriksaan pembaruan gagal'}</h1><p id="update-description">{updateError}</p><p>Aplikasi tetap terkunci sampai pembaruan selesai atau versi terbaru berhasil dipastikan.</p><button class="primary update-action" onclick={checkForUpdates}>Coba lagi</button>
    {/if}
    </div>
  </main>
{:else}
<div class="shell">
  <aside class="rail">
    <div class="brand-mark" aria-label="Nominatif Analyst"><svg viewBox="0 0 32 32" fill="none" aria-hidden="true"><path d="M8 5.5h11l5 5V26H8z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/><path d="M18.5 5.5v5h5M12 16h8M12 20h8M12 24h5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg></div>
    <div class="rail-label">WORKSPACE</div>
    <button class:active={view === "upload"} class="nav" onclick={() => setView("upload")}><svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M12 16V4m0 0L7.5 8.5M12 4l4.5 4.5M5 15.5V20h14v-4.5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg><span>Impor data</span></button>
    <button class:active={view === "dashboard"} class="nav" onclick={() => setView("dashboard")}><svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><rect x="3.5" y="3.5" width="7" height="7" rx="1" stroke="currentColor" stroke-width="1.8"/><rect x="13.5" y="3.5" width="7" height="7" rx="1" stroke="currentColor" stroke-width="1.8"/><rect x="3.5" y="13.5" width="7" height="7" rx="1" stroke="currentColor" stroke-width="1.8"/><path d="M15 14h4m-4 3h4m-4 3h4" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg><span>Dashboard</span></button>
    <button class:active={view === "loans"} class="nav" onclick={() => setView("loans")}><svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M6 3.5h9l4 4V20.5H6z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/><path d="M14.5 3.5v4h4M9 12h7M9 15.5h7" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg><span>Data pinjaman</span></button>
    <button class:active={view === "submissions"} class="nav" onclick={() => setView("submissions")}><svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M5 5.5h14v15H5zM8 3.5h14v15" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/><path d="M8 10h8M8 13.5h8M8 17h5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg><span>Submission</span></button>
    <button class:active={view === "settings"} class="nav" onclick={() => setView("settings")}><svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M12 8.5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7Z" stroke="currentColor" stroke-width="1.8"/><path d="m19 13.4 1.1.8-1.2 2.1-1.3-.5a7.4 7.4 0 0 1-1.5.9l-.2 1.4h-2.4l-.3-1.4a7.4 7.4 0 0 1-1.5-.9l-1.3.5-1.2-2.1 1.1-.8a7.6 7.6 0 0 1 0-1.8l-1.1-.8 1.2-2.1 1.3.5a7.4 7.4 0 0 1 1.5-.9l.3-1.4h2.4l.2 1.4a7.4 7.4 0 0 1 1.5.9l1.3-.5 1.2 2.1-1.1.8a7.6 7.6 0 0 1 0 1.8Z" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/></svg><span>Pengaturan</span></button>
    <div class="rail-bottom"><span class:online={serviceReady}></span> {serviceReady ? 'Layanan lokal siap' : 'Menghubungkan'}</div>
  </aside>

  <main>
    <header><div><div class="eyebrow">NOMINATIF ANALYST / DESKTOP</div><h1>{view === "upload" ? "Impor data" : view === "dashboard" ? "Dashboard" : view === "loans" ? "Data pinjaman" : view === "submissions" ? "Submission" : "Pengaturan"}</h1></div><div class="period">Sesi analisis lokal <span>·</span> Data dibersihkan saat aplikasi dibuka kembali</div></header>
    {#if serviceError}<div class="alert">{serviceError}</div>{/if}
    {#if statusMessage}<div class="notice">{statusMessage}</div>{/if}
    {#if importJobId}<div class="notice">{importProgress || 'Menyiapkan impor…'} <button class="secondary" onclick={cancelImport} disabled={cancelRequested}>{cancelRequested ? 'Membatalkan…' : 'Batalkan impor'}</button></div>{/if}

    {#if view === "upload"}
    <section class="upload-welcome"><div><div class="eyebrow">MULAI DI SINI</div><h2>Tambahkan data nominatif</h2><p>Pilih file, folder beserta subfoldernya, atau tautan folder publik SharePoint. Data diproses lokal di perangkat ini.</p></div><div class="actions"><button class="secondary" onclick={() => discover('files')} disabled={busy}>Pilih file</button><button class="primary" onclick={() => discover('folder')} disabled={busy}>{busy ? 'Memindai…' : 'Pilih folder'}</button></div></section>
    <section class="sharepoint-entry"><label for="sharepoint-url">Tautan folder SharePoint / OneDrive</label><div class="actions"><input id="sharepoint-url" type="url" bind:value={sharepointUrl} placeholder="Tempel tautan Anyone di sini" /><button class="primary" onclick={discoverSharePoint} disabled={busy || !sharepointUrl.trim()}>{busy ? 'Mengambil…' : 'Ambil file'}</button></div><small>Gunakan tautan folder publik Anyone HTTPS</small></section>
    {#if candidates.length}
      <section class="card"><div class="card-head"><div><h3>Tinjau file yang ditemukan</h3><p>Pilih file untuk melanjutkan. Platform dan periode diperiksa sebelum data disimpan.</p></div><button class="primary" onclick={prepareImport} disabled={busy || selected.size === 0}>{busy ? 'Memproses…' : `Tinjau ${selected.size} file`}</button></div>
        <div class="table-wrap"><table><thead><tr><th></th><th>File</th><th>Sheet</th><th>Header / pemetaan</th><th>Bagian yang diganti</th><th>Perkiraan platform</th><th>Periode</th><th>Ukuran</th><th>Status</th></tr></thead><tbody>
          {#each candidates as item (item.path)}<tr><td><input type="checkbox" checked={selected.has(item.path)} disabled={item.status !== 'ready'} onchange={() => toggle(item.path)} aria-label={`Pilih ${item.file_name}`} /></td><td><strong>{item.file_name}</strong><small>{item.relative_path}</small></td><td>{#if item.sheets?.length}<select class="meta-input" bind:value={item.selected_sheet} onchange={() => { item.header_row = undefined; item.column_mapping = undefined }} aria-label={`Sheet ${item.file_name}`}><option value="">Otomatis</option>{#each item.sheets as sheet}<option value={sheet}>{sheet}</option>{/each}</select>{:else}—{/if}</td><td><button class="secondary" onclick={() => openMapping(item)} disabled={busy || item.status !== "ready"}>{item.header_row ? `Header ${item.header_row}` : "Otomatis / atur"}</button></td><td><select class="meta-input" bind:value={item.replaces_submission_id} onchange={() => chooseReplacement(item)} aria-label={`Bagian yang diganti ${item.file_name}`}><option value="">Bagian baru</option>{#each submissions.filter(sub => sub.status === "committed") as sub}<option value={sub.submission_id}>{sub.file_name} · {sub.platform_name} · {sub.reporting_period.slice(0,7)}</option>{/each}</select></td><td><input class="meta-input" bind:value={item.platform_name} placeholder={item.platform_hint ?? 'Pilih platform'} aria-label={`Platform ${item.file_name}`} /></td><td><input class="meta-input month" type="month" bind:value={item.reporting_period} aria-label={`Periode ${item.file_name}`} /></td><td>{(item.size_bytes / 1024 / 1024).toFixed(1)} MB</td><td><span class:good={item.status === 'ready'} class="pill">{item.message ?? item.status}</span></td></tr>{/each}
        </tbody></table></div>
      </section>
    {:else}<section class="upload-options"><article><span>01</span><h3>File nominatif</h3><p>Pilih satu atau beberapa CSV/XLSX</p><button class="secondary" onclick={() => discover('files')} disabled={busy}>Jelajahi file</button></article><article><span>02</span><h3>Folder laporan</h3><p>Pindai folder dan subfolder</p><button class="secondary" onclick={() => discover('folder')} disabled={busy}>Pilih folder</button></article><article><span>03</span><h3>SharePoint</h3><p>Masukkan tautan folder Anyone HTTPS</p></article></section>{/if}
    {:else if view === "dashboard"}
    <section class="dashboard-scope" aria-label="Cakupan analisis"><div class="scope-period"><span class="eyebrow">PERIODE LAPORAN</span><div class="period-control"><button class="period-step" aria-label="Bulan sebelumnya" onclick={() => stepDashboardMonth(-1)} disabled={busy}><svg viewBox="0 0 20 20" fill="none" aria-hidden="true"><path d="m12.5 4.5-5 5.5 5 5.5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg></button><label class="month-label"><svg viewBox="0 0 20 20" fill="none" aria-hidden="true"><rect x="3" y="5" width="14" height="12" rx="2" stroke="currentColor" stroke-width="1.5"/><path d="M6.5 3v4M13.5 3v4M3 8.5h14" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg><input type="month" bind:value={dashboardMonth} onchange={changeDashboardMonth} aria-label="Periode laporan" /></label><button class="period-step" aria-label="Bulan berikutnya" onclick={() => stepDashboardMonth(1)} disabled={busy}><svg viewBox="0 0 20 20" fill="none" aria-hidden="true"><path d="m7.5 4.5 5 5.5-5 5.5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg></button></div><div class="scope-meta"><span>Tiap bulan dihitung terpisah</span><small>{latestRun?.status === 'stale' ? 'Hasil lama kedaluwarsa; jalankan analisis kembali.' : latestRun?.completed_at ? `Analisis terakhir: ${new Date(latestRun.completed_at).toLocaleString('id-ID')}` : 'Belum ada analisis untuk cakupan terpilih'}</small>{#if latestRun}<button class="link-button" onclick={showAnalysisDetail}>Lihat input</button>{/if}</div></div><div class="actions"><button class="primary" onclick={startAnalysis} disabled={busy || !serviceReady} aria-busy={busy}>{busy ? 'Menganalisis…' : 'Jalankan analisis'}</button><button class="secondary" onclick={() => exportDashboard('xlsx')} disabled={busy || !serviceReady}>Ekspor XLSX</button><button class="secondary" onclick={() => exportDashboard('csv')} disabled={busy || !serviceReady}>Ekspor pinjaman CSV</button></div></section>
    <section class="analysis-section"><div class="section-heading"><div><h2>Platform dalam tampilan dan ekspor</h2><p>Tanpa pilihan, semua platform ditampilkan. Pilih satu atau beberapa platform untuk membatasi hasil empat skenario.</p></div><button class="secondary" onclick={() => { selectedPlatforms = []; borrowerOffset = 0; refreshDashboard() }} disabled={!availablePlatforms.length}>Pilih semua</button></div><div class="borrower-filters">{#if availablePlatforms.length}<select multiple bind:value={selectedPlatforms} onchange={() => { borrowerOffset = 0; refreshDashboard() }} aria-label="Pilih platform">{#each availablePlatforms as platform}<option value={platform}>{platform}</option>{/each}</select>{:else}<p class="filter-empty">Belum ada platform untuk periode {dashboardMonth}.</p>{/if}</div></section>
    {#if dashboard?.platforms.length}
      <section class="metric-grid">{#each dashboard.platforms as platform (platform.platform_name)}
        <article class="metric-card"><div class="metric-title">{platform.platform_name}</div><div class="metric-sub">{platform.loan_rows.toLocaleString('id-ID')} pinjaman · total outstanding Rp {platform.outstanding_amount?.toLocaleString('id-ID') ?? 'N/A'}</div><div class="metric-pair"><div><small>TWP 90 · DPD &gt; 90 / total outstanding</small><strong>{platform.twp90_percent == null ? 'N/A' : `${platform.twp90_percent.toFixed(2)}%`}</strong><span>Rp {platform.twp90_amount?.toLocaleString('id-ID') ?? 'N/A'}</span></div><div><small>NPF Gross · KOL 3–5 / KOL valid 1–5</small><strong>{platform.npf_gross_percent == null ? 'N/A' : `${platform.npf_gross_percent.toFixed(2)}%`}</strong><span>Rp {platform.npf_gross_amount?.toLocaleString('id-ID') ?? 'N/A'} / Rp {platform.npf_valid_outstanding?.toLocaleString('id-ID') ?? 'N/A'}</span></div></div><div class="metric-sub">DPD kosong {platform.missing_dpd_rows} · KOL kosong {platform.missing_kol_rows} · Outstanding kosong {platform.missing_amount_rows} · Outstanding negatif {platform.negative_amount_rows}</div></article>
      {/each}</section>
    {/if}

    <section class="analysis-section"><div class="section-heading"><div><div class="eyebrow">SKENARIO 2</div><h2>Porsi lender & komposisi KOL borrower</h2><p>Porsi lender = outstanding lender ÷ total outstanding platform. Porsi KOL = outstanding borrower pada KOL tersebut ÷ total outstanding lender. Nilai rupiah, porsi, jumlah pinjaman, dan borrower ditampilkan terpisah.</p></div><span>{dashboardMonth}</span></div>
      {#if lenders.length}<div class="table-wrap"><table><thead><tr><th>Platform</th><th>Pemberi dana</th><th>Porsi platform</th><th>Outstanding</th><th>KOL 1–5 dan tidak terklasifikasi</th><th>Pinjaman / borrower</th></tr></thead><tbody>
        {#each lenders as lender (`${lender.platform_name}:${lender.lender_ref}`)}<tr><td>{lender.platform_name}</td><td><strong>{lender.lender_name}</strong><small>{lender.lender_key_type === 'grouped' ? `${lender.grouped_count} lender dengan porsi masing-masing ≤1%` : lender.lender_key_type === 'identity' ? 'Dikelompokkan menurut nomor identitas lender' : lender.lender_key_type === 'name' ? 'Fallback nama ternormalisasi; dapat ambigu' : lender.lender_key_type === 'unassigned' ? 'Lender tidak teridentifikasi' : 'ID lender'}</small></td><td>{lender.lender_share_percent == null ? 'N/A' : `${lender.lender_share_percent.toFixed(2)}%`}</td><td>Rp {lender.outstanding_amount.toLocaleString('id-ID')}</td><td>{#each lender.quality_codes as quality, i (`${quality.code}-${i}`)}<span class="kol-chip">KOL {quality.code ?? 'Tidak diketahui'} · Rp {quality.outstanding_amount.toLocaleString('id-ID')} · {quality.outstanding_share_percent == null ? 'N/A' : `${quality.outstanding_share_percent.toFixed(1)}%`}{#if quality.borrower_count != null} · {quality.borrower_count} borrower{/if}</span>{/each}</td><td>{lender.loan_count} pinjaman / {lender.borrower_count} borrower <button class="secondary" onclick={() => showLenderEvidence(lender)}>Lihat bukti</button></td></tr>{/each}
      </tbody></table></div>{:else}<p class="empty-inline">Belum ada data lender pada periode ini.</p>{/if}
      {#if lenders.length && (lenderCoverage.missing_lender_rows || lenderCoverage.missing_outstanding_rows)}<p class="empty-inline">Cakupan: {lenderCoverage.missing_lender_rows.toLocaleString('id-ID')} baris tanpa lender · outstanding tanpa lender Rp {lenderCoverage.unassigned_outstanding.toLocaleString('id-ID')} · {lenderCoverage.missing_outstanding_rows.toLocaleString('id-ID')} baris tanpa outstanding. Baris tanpa lender tidak dibagi ke lender mana pun.</p>{/if}
    </section>

    <section class="analysis-section"><div class="section-heading"><div><div class="eyebrow">SKENARIO 3 & 4</div><h2>Eksposur borrower dan perbedaan KOL</h2><p>Masuk bila ada sedikitnya 4 platform positif, total di atas Rp100 juta, KOL 3–5, atau KOL berbeda. Identitas tidak valid/tidak tersedia: {missingIdentityRows.toLocaleString('id-ID')} baris.</p></div><span>{borrowerTotal.toLocaleString('id-ID')} borrower cocok</span></div>
      <div class="borrower-filters"><input bind:value={borrowerSearch} onkeydown={(event) => event.key === 'Enter' && applyBorrowerFilters()} placeholder="Cari nama, identitas tersamarkan, atau platform" aria-label="Cari borrower" /><select bind:value={borrowerCriterion} aria-label="Filter kriteria"><option value="all">Semua kriteria</option><option value="platforms_gt3">Lebih dari 3 platform</option><option value="outstanding_gt_100m">Di atas Rp100 juta</option><option value="kol_3_5">KOL 3–5</option><option value="within_platform_difference">KOL berbeda dalam platform</option><option value="across_platform_difference">KOL berbeda lintas platform</option><option value="quality_different">Semua borrower dengan KOL berbeda</option></select><button class="secondary" onclick={applyBorrowerFilters}>Cari / filter</button></div>
      {#if borrowers.length}<div class="table-wrap"><table><thead><tr><th>Borrower</th><th>Total / platform</th><th>Flag</th><th>Rincian platform dan KOL</th></tr></thead><tbody>
        {#each borrowers as borrower (borrower.borrower_key)}<tr><td><button class="secondary" onclick={() => openEvidence(borrower)}>{borrower.borrower_name || 'Nama tidak tersedia'}</button><small>{borrower.borrower_ref}</small></td><td>Rp {borrower.total_outstanding?.toLocaleString('id-ID') ?? 'N/A'}<small>{borrower.platform_count} platform positif</small></td><td>{#if borrower.criteria_flags.platforms_gt3}<span class="flag">&gt;3 platform</span>{/if}{#if borrower.criteria_flags.outstanding_gt_100m}<span class="flag">&gt;Rp100 jt</span>{/if}{#if borrower.criteria_flags.kol_3_5}<span class="flag">KOL 3–5</span>{/if}{#if borrower.criteria_flags.quality_different}<span class="flag">KOL berbeda</span>{/if}{#if borrower.within_platform_difference}<small>Berbeda dalam platform</small>{/if}{#if borrower.across_platform_difference}<small>Berbeda lintas platform</small>{/if}</td><td>{#each borrower.platforms as platform (platform.platform_name)}<span class="kol-chip">{platform.platform_name} · {platform.quality_codes.join(', ') || 'KOL tidak diketahui'}</span>{/each}</td></tr>{/each}
      </tbody></table></div>{:else}<p class="empty-inline">Tidak ada borrower untuk filter ini.</p>{/if}
      <div class="pagination"><span>Menampilkan {borrowerTotal ? borrowerOffset + 1 : 0}–{Math.min(borrowerOffset + 50, borrowerTotal)} dari {borrowerTotal.toLocaleString('id-ID')}</span><div><button class="secondary" onclick={() => moveBorrowerPage(-1)} disabled={borrowerOffset === 0}>Sebelumnya</button><button class="secondary" onclick={() => moveBorrowerPage(1)} disabled={borrowerOffset + 50 >= borrowerTotal}>Berikutnya</button></div></div>
    </section>


    {:else if view === 'loans'}
      <section class="analysis-section"><div class="section-heading"><div><h2>Data pinjaman</h2><p>Pencarian dan rincian berdasarkan periode, identitas ditampilkan tersamarkan.</p></div><button class="primary" onclick={() => editLoan()} disabled={!submissions.some(item => item.status === 'committed') || busy}>Tambah pinjaman</button></div>
        <div class="borrower-filters"><input type="month" bind:value={dashboardMonth} onchange={() => { loanOffset = 0; loadLoans() }} aria-label="Periode pinjaman" /><input bind:value={loanSearch} placeholder="Cari platform, lender, borrower atau ID pinjaman" aria-label="Cari pinjaman" onkeydown={(event) => { if (event.key === 'Enter') { loanOffset = 0; loadLoans() } }} /><button class="secondary" onclick={() => { loanOffset = 0; loadLoans() }}>Cari</button></div>
        <div class="table-wrap"><table><thead><tr><th>Platform</th><th>Lender</th><th>Borrower</th><th>ID pinjaman</th><th>Outstanding</th><th>KOL / DPD</th><th>Sumber</th><th>Aksi</th></tr></thead><tbody>{#each loans as loan}<tr><td>{loan.platform_name}</td><td>{loan.lender_name ?? '—'}</td><td>{loan.borrower_name ?? '—'}<small>{loan.borrower_ref ?? 'Tidak dapat dicocokkan'}</small></td><td>{loan.loan_id ?? '—'}</td><td>{loan.outstanding_amount == null ? 'N/A' : `Rp ${Number(loan.outstanding_amount).toLocaleString('id-ID')}`}</td><td>{loan.quality_code ?? '—'} / {loan.days_past_due ?? '—'}</td><td>{loan.source_file}<small>Baris {loan.source_row_no}</small></td><td><button class="secondary" onclick={() => showSource(loan)} disabled={busy}>Sumber</button> <button class="secondary" onclick={() => editLoan(loan)} disabled={busy}>Ubah</button> <button class="secondary" onclick={() => deleteLoan(loan)} disabled={busy}>Hapus</button></td></tr>{/each}</tbody></table></div>
        <div class="pagination"><span>{loanTotal.toLocaleString('id-ID')} pinjaman</span><div><button class="secondary" disabled={loanOffset === 0} onclick={() => { loanOffset = Math.max(0, loanOffset - 50); loadLoans() }}>Sebelumnya</button><button class="secondary" disabled={loanOffset + 50 >= loanTotal} onclick={() => { loanOffset += 50; loadLoans() }}>Berikutnya</button></div></div>
      </section>
    {:else if view === 'submissions'}
      <section class="analysis-section"><div class="section-heading"><div><h2>Submission sesi ini</h2><p>Menghapus submission hanya menghapus data dari sesi, bukan file sumber.</p></div></div>
        <div class="table-wrap"><table><thead><tr><th>File</th><th>Platform</th><th>Periode</th><th>Baris</th><th>Status</th><th>Diimpor</th><th></th></tr></thead><tbody>{#each submissions as item (item.submission_id)}<tr><td>{item.file_name}</td><td>{item.platform_name}</td><td>{item.reporting_period.slice(0,7)}</td><td>{item.accepted_rows.toLocaleString('id-ID')}</td><td>{item.status === 'committed' ? 'Aktif' : 'Digantikan'}</td><td>{new Date(item.created_at).toLocaleString('id-ID')}</td><td><button class="secondary" disabled={busy || item.status !== 'committed'} onclick={() => deleteSubmission(item)}>Hapus</button></td></tr>{/each}</tbody></table></div>
      </section>
    {:else}
      <section class="analysis-section"><div class="section-heading"><div><h2>Privasi dan koneksi</h2><p>Analisis lokal berjalan di perangkat. Tautan SharePoint diakses hanya ketika diminta.</p></div></div><div class="table-wrap"><table><tbody><tr><td>Identitas borrower</td><td>Disamarkan pada tampilan dan ekspor.</td></tr><tr><td>Pencocokan lintas platform</td><td>Aktif untuk identitas yang valid, menggunakan kunci HMAC sesi.</td></tr><tr><td>Layanan lokal</td><td>{serviceReady ? 'Siap · 127.0.0.1' : 'Belum siap'}</td></tr><tr><td>Sesi</td><td>Database dan staging dibersihkan pada pembukaan aplikasi berikutnya. Ekspor hasil sebelum menutup.</td></tr></tbody></table></div></section>
      <section class="analysis-section"><div class="section-heading"><div><h2>Penyimpanan lokal</h2><p>Direktori data sesi dan ruang yang tersedia pada perangkat.</p></div></div><div class="table-wrap"><table><tbody><tr><td>Direktori</td><td>{storage?.location ?? 'Tidak tersedia'}</td></tr><tr><td>Data sesi</td><td>{storage ? `${(storage.used_bytes / 1024 / 1024).toFixed(1)} MB` : 'Tidak tersedia'}</td></tr><tr><td>Ruang kosong</td><td>{storage ? `${(storage.free_bytes / 1024 / 1024 / 1024).toFixed(2)} GB` : 'Tidak tersedia'}</td></tr></tbody></table></div></section>
    {/if}

    <footer>{#if storage}<span>Penyimpanan sesi: {storage.location} · {(storage.used_bytes / 1024 / 1024).toFixed(0)} MB terpakai</span>{/if}<span>Analisis memerlukan pemeriksaan cakupan dan sumber data.</span></footer>
  </main>
</div>

{#if reviewOpen}
  <div class="modal-backdrop" role="presentation">
    <dialog open class="confirm-modal" aria-labelledby="confirm-title">
      <div class="eyebrow">KONFIRMASI IMPOR</div><h2 id="confirm-title">Simpan file terpilih?</h2>
      <p>{selected.size} file terpilih akan diproses ke sesi lokal. Baris beridentitas tidak valid dilewati; file sumber tidak diubah.</p>
      <ul class="review-list">{#each reviewRows as row (row.path)}<li><strong>{row.file_name}{row.sheet_name ? ` · ${row.sheet_name}` : ''}</strong><span>{candidates.find(item => item.path === row.path)?.platform_name || 'Platform belum diisi'} · {candidates.find(item => item.path === row.path)?.reporting_period || 'Periode belum diisi'} · {row.valid ? `${row.accepted_rows.toLocaleString('id-ID')} baris diterima · ${row.skipped_rows.toLocaleString('id-ID')} dilewati${selected.has(row.path) ? ' · dipilih' : ' · tidak dipilih'}` : 'File tidak valid'} · header baris {row.header_row ?? '—'}</span>{#if candidates.find(item => item.path === row.path)?.replaces_submission_id}<small>Mengganti: {submissions.find(sub => sub.submission_id === candidates.find(item => item.path === row.path)?.replaces_submission_id)?.file_name ?? 'submission tidak ditemukan'}</small>{:else}<small>Bagian baru</small>{/if}{#if row.errors.length}<small>Error file: {row.errors.join('; ')}</small>{/if}{#if row.valid}<details><summary>Periksa pemetaan · {row.unmapped_columns?.length ?? 0} kolom belum dipetakan</summary><small>{row.mapping?.map(item => `${item.field} ← ${item.column || `kolom ${item.index}`}`).join('; ')}</small>{#if row.unmapped_columns?.length}<small>Belum dipetakan: {row.unmapped_columns.join(', ')}</small>{/if}</details>{/if}{#if row.warnings.length}<small>{row.warning_count} catatan{row.warning_count > row.warnings.length ? ` (menampilkan ${row.warnings.length} pertama)` : ''} · {row.warnings.map(warning => `baris ${warning.row}: ${warning.reason}`).join('; ')}</small>{/if}</li>{/each}</ul>
      <div class="confirm-actions"><button class="secondary" onclick={() => reviewOpen = false} disabled={busy}>Kembali</button><button class="secondary" onclick={exportValidationReport} disabled={busy}>Simpan laporan validasi</button><button class="primary" onclick={commitImport} disabled={busy || selected.size === 0}>{busy ? 'Menyimpan…' : `Konfirmasi & impor (${selected.size})`}</button></div>
    </dialog>
  </div>
{/if}

{#if evidenceBorrower}
  <div class="modal-backdrop" role="presentation"><dialog open class="confirm-modal evidence-modal" aria-labelledby="evidence-title">
    <h2 id="evidence-title">Rincian pinjaman borrower</h2><p>{evidenceBorrower.borrower_name || 'Nama tidak tersedia'} · {evidenceBorrower.borrower_ref} · {evidenceMonth}</p>
    {#if serviceError}<div class="alert">{serviceError}</div>{/if}
    <div class="table-wrap"><table><thead><tr><th>Platform / lender</th><th>Pinjaman</th><th>KOL / DPD</th><th>Outstanding</th><th>Sumber</th></tr></thead><tbody>{#each evidenceItems as item}<tr><td>{item.platform_name}<small>{item.lender_name ?? 'Tidak tersedia'}</small></td><td>{item.loan_id ?? item.contract_no ?? '—'}</td><td>{item.quality_code ?? '—'} / {item.days_past_due ?? '—'}</td><td>{item.outstanding_amount == null ? 'N/A' : `Rp ${Number(item.outstanding_amount).toLocaleString('id-ID')}`}</td><td>{item.source_file}<small>Baris {item.source_row_no}</small></td></tr>{/each}</tbody></table></div>
    <div class="pagination"><span>{evidenceTotal.toLocaleString('id-ID')} pinjaman</span><div><button class="secondary" disabled={evidenceOffset === 0} onclick={() => evidenceBorrower && showEvidence(evidenceBorrower, Math.max(0, evidenceOffset - 50))}>Sebelumnya</button><button class="secondary" disabled={evidenceOffset + 50 >= evidenceTotal} onclick={() => evidenceBorrower && showEvidence(evidenceBorrower, evidenceOffset + 50)}>Berikutnya</button></div></div><div class="confirm-actions"><button class="secondary" onclick={() => evidenceBorrower = null}>Tutup</button></div>
  </dialog></div>
{/if}

{#if loanDialog}
  <div class="modal-backdrop" role="presentation">
    <dialog open class="confirm-modal" aria-labelledby="loan-title">
      <h2 id="loan-title">{editingLoan ? 'Ubah pinjaman' : 'Tambah pinjaman'}</h2>
      <p>Data berubah hanya pada sesi lokal. NIK kosong saat mengubah berarti identitas lama tetap digunakan.</p>
      {#if serviceError}<div class="alert">{serviceError}</div>{/if}
      <div class="loan-form">
        <label>Submission<select bind:value={loanForm.submission_id} disabled={!!editingLoan}>{#each submissions.filter(item => item.status === 'committed') as item}<option value={item.submission_id}>{item.file_name} · {item.platform_name} · {item.reporting_period.slice(0,7)}</option>{/each}</select></label>
        <label>Nama lender<input bind:value={loanForm.lender_name} /></label><label>Nama borrower<input bind:value={loanForm.borrower_name} /></label>
        <label>NIK<input bind:value={loanForm.borrower_identity_no} inputmode="numeric" maxlength="16" /></label>
        <label>ID pinjaman<input bind:value={loanForm.loan_id} /></label><label>Nomor kontrak<input bind:value={loanForm.contract_no} /></label>
        <label>Credit grade<input bind:value={loanForm.credit_grade} /></label><label>DPD<input type="text" inputmode="numeric" bind:value={loanForm.days_past_due} /></label>
        <label>Outstanding<input type="text" inputmode="decimal" bind:value={loanForm.outstanding_amount} /></label><label>KOL<select bind:value={loanForm.quality_code}><option value="">Tidak diketahui</option>{#each [1,2,3,4,5] as kol}<option value={String(kol)}>{kol}</option>{/each}</select></label>
      </div>
      <div class="confirm-actions"><button class="secondary" onclick={() => loanDialog = false} disabled={busy}>Batal</button><button class="primary" onclick={saveLoan} disabled={busy}>Simpan</button></div>
    </dialog>
  </div>
{/if}

{#if sourceDetail}
  <div class="modal-backdrop" role="presentation"><dialog open class="confirm-modal evidence-modal" aria-labelledby="source-title">
    <h2 id="source-title">Nilai sumber pinjaman</h2><p>{sourceDetail.loan.source_file}{sourceDetail.sheet_name ? ` · sheet ${sourceDetail.sheet_name}` : ''} · baris {sourceDetail.loan.source_row_no}. Nilai berikut berasal dari file saat impor; perubahan manual tidak mengubah file sumber.</p>
    {#if sourceDetail.source_available}<div class="table-wrap"><table><thead><tr><th>Field kanonis</th><th>Nilai tersimpan</th></tr></thead><tbody>{#each Object.entries(sourceDetail.canonical_values) as [field, value]}<tr><td>{field}</td><td>{value ?? '—'}</td></tr>{/each}</tbody></table></div><details><summary>Semua kolom sumber ({sourceDetail.items.length})</summary><div class="table-wrap"><table><thead><tr><th>Kolom sumber</th><th>Nilai</th></tr></thead><tbody>{#each sourceDetail.items as item}<tr><td>{item[0]}</td><td>{item[1] ?? '—'}</td></tr>{/each}</tbody></table></div></details>{:else}<p>Pinjaman dibuat manual; tidak ada baris sumber.</p>{/if}
    <div class="confirm-actions"><button class="secondary" onclick={() => sourceDetail = null}>Tutup</button></div>
  </dialog></div>
{/if}

{#if lenderEvidence}
  <div class="modal-backdrop" role="presentation"><dialog open class="confirm-modal evidence-modal" aria-labelledby="lender-evidence-title">
    <h2 id="lender-evidence-title">Bukti lender · {lenderEvidence.lender.lender_name}</h2><p>{lenderEvidence.lender.platform_name} · periode {dashboardMonth}. Identitas borrower tetap tersamarkan; setiap baris menunjukkan KOL, outstanding, dan asal data.</p>
    <div class="table-wrap"><table><thead><tr><th>Borrower</th><th>Pinjaman</th><th>KOL</th><th>Outstanding</th><th>Sumber</th></tr></thead><tbody>{#each lenderEvidence.items as item (`${item.source_file}:${item.source_row_no}`)}<tr><td>{item.borrower_name ?? 'Nama tidak tersedia'}<small>{item.borrower_ref ?? 'Tidak dapat dicocokkan'}</small></td><td>{item.loan_id ?? item.contract_no ?? '—'}</td><td>{item.quality_code ?? 'Tidak diketahui'}</td><td>{item.outstanding_amount == null ? 'N/A' : `Rp ${Number(item.outstanding_amount).toLocaleString('id-ID')}`}</td><td>{item.source_file}<small>Baris {item.source_row_no}</small></td></tr>{/each}</tbody></table></div>
    <div class="pagination"><span>{lenderEvidence.total.toLocaleString('id-ID')} pinjaman</span><div><button class="secondary" disabled={!lenderEvidence.offset} onclick={() => lenderEvidence && showLenderEvidence(lenderEvidence.lender, lenderEvidence.offset - 50)}>Sebelumnya</button><button class="secondary" disabled={lenderEvidence.offset + 50 >= lenderEvidence.total} onclick={() => lenderEvidence && showLenderEvidence(lenderEvidence.lender, lenderEvidence.offset + 50)}>Berikutnya</button></div></div>
    <div class="confirm-actions"><button class="secondary" onclick={() => lenderEvidence = null}>Tutup</button></div>
  </dialog></div>
{/if}

{#if analysisDetail}
  <div class="modal-backdrop" role="presentation"><dialog open class="confirm-modal evidence-modal" aria-labelledby="analysis-detail-title">
    <h2 id="analysis-detail-title">Input analisis</h2><p>Periode {analysisDetail.reporting_period.slice(0,7)} · {analysisDetail.status === 'stale' ? 'Hasil kedaluwarsa karena data berubah' : analysisDetail.status}</p>
    <div class="table-wrap"><table><thead><tr><th>Platform</th><th>File</th><th>Perubahan manual</th><th>SHA-256 file asal</th></tr></thead><tbody>{#each analysisDetail.inputs as input (input.submission_id)}<tr><td>{input.platform_name}</td><td>{input.file_name}</td><td>{input.mutation_seq}</td><td>{input.sha256}</td></tr>{/each}</tbody></table></div>
    <div class="confirm-actions"><button class="secondary" onclick={() => analysisDetail = null}>Tutup</button></div>
  </dialog></div>
{/if}

{#if mappingItem}
  <div class="modal-backdrop" role="presentation"><dialog open class="confirm-modal evidence-modal" aria-labelledby="mapping-title">
    <h2 id="mapping-title">Pemetaan kolom</h2><p>{mappingItem.file_name}{mappingItem.selected_sheet ? ` · ${mappingItem.selected_sheet}` : ''}. Pilih baris header dan pasangan kolom. Satu kolom tidak boleh digunakan untuk beberapa field.</p>
    {#if serviceError}<div class="alert">{serviceError}</div>{/if}
    <div class="loan-form"><label>Format angka<select bind:value={mappingFormat.number_locale}><option value="auto">Otomatis</option><option value="id">Indonesia (1.234,56)</option><option value="en">Internasional (1,234.56)</option></select></label>
      {#if mappingItem.file_name.toLowerCase().endsWith('.csv')}<label>Encoding CSV<select bind:value={mappingFormat.csv_encoding} onchange={() => mappingHeaders = []}><option value="auto">Otomatis</option><option value="utf-8-sig">UTF-8</option><option value="cp1252">Windows-1252</option></select></label><label>Pemisah CSV<select bind:value={mappingFormat.csv_delimiter} onchange={() => mappingHeaders = []}><option value="auto">Otomatis</option><option value=",">Koma</option><option value=";">Titik koma</option><option value={'\t'}>Tab</option><option value="|">Pipe</option></select></label>{/if}
    </div>
    <div class="borrower-filters"><label>Baris header <input type="text" inputmode="numeric" bind:value={mappingRow} oninput={() => { mappingHeaders = []; mappingDraft = {} }} aria-label="Nomor baris header" /></label><button class="secondary" onclick={inspectMapping}>Baca header</button></div>
    {#if mappingHeaders.length}<div class="table-wrap"><table><thead><tr><th>Field</th><th>Kolom sumber</th></tr></thead><tbody>{#each Object.entries(mappingFields) as [field, label]}<tr><td>{label}{['lender_name','borrower_identity_no','outstanding_amount'].includes(field) ? ' *' : ''}</td><td><select class="meta-input" bind:value={mappingDraft[field]}><option value="-1">Tidak dipetakan</option>{#each mappingHeaders as header, index}<option value={String(index)}>{index + 1}. {header || '(kosong)'}</option>{/each}</select></td></tr>{/each}</tbody></table></div>{/if}
    <div class="confirm-actions"><button class="secondary" onclick={() => mappingItem = null}>Batal</button><button class="primary" onclick={saveMapping} disabled={!mappingHeaders.length}>Gunakan pemetaan</button></div>
  </dialog></div>
{/if}
{/if}

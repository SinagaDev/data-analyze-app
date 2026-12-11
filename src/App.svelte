<script lang="ts">
  import { onMount } from 'svelte'
  import { getVersion } from '@tauri-apps/api/app'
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
  let appVersion = 'Memuat…'
  let sidebarCollapsed = false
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

  function modalDialog(node: HTMLDialogElement) {
    if (!node.open) node.showModal()
    return {
      destroy() {
        if (node.open) node.close()
      },
    }
  }

  function handleGlobalKeydown(event: KeyboardEvent) {
    if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'b') {
      event.preventDefault()
      sidebarCollapsed = !sidebarCollapsed
    }
  }

  function saveMapping() {
    if (!mappingItem || !mappingHeaders.length) return
    const target = mappingItem
    const headerRow = Number(mappingRow)
    const columnMapping = Object.fromEntries(Object.entries(mappingDraft).map(([field, index]) => [field, Number(index)]))
    const importFormat = { ...mappingFormat }
    candidates = candidates.map(item => item === target
      ? { ...item, header_row: headerRow, column_mapping: columnMapping, import_format: importFormat }
      : item)
    mappingItem = null
  }
  let hasSessionData = false
  let statusMessage = ''
  let selected = new Set<string>()
  let storage: { location: string; used_bytes: number; free_bytes: number } | null = null
  let dashboardMonth = `${new Date().getFullYear()}-${String(new Date().getMonth() + 1).padStart(2, '0')}`
  let periodPickerOpen = false
  let periodPickerYear = new Date().getFullYear()
  const monthNames = ['Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni', 'Juli', 'Agustus', 'September', 'Oktober', 'November', 'Desember']
  const selectedMonthNumber = () => Number(dashboardMonth.split('-')[1]) - 1
  const selectedMonthLabel = () => `${monthNames[selectedMonthNumber()]} ${dashboardMonth.slice(0, 4)}`
  const monthValue = (value: string | null | undefined) => value && /^\d{4}-\d{2}/.test(value) ? value.slice(0, 7) : ''
  const money = (amount: number | null | undefined) => `Rp ${Number(amount ?? 0).toLocaleString('id-ID')}`
  const durationLabel = (run: typeof latestRun) => {
    if (!run) return '—'
    if (run.status === 'running') return 'Sedang berjalan'
    if (run.status === 'queued') return 'Menunggu antrean'
    if (!run.started_at || !run.completed_at) return '—'
    const duration = Math.max(0, new Date(run.completed_at).getTime() - new Date(run.started_at).getTime())
    return `${(duration / 60_000).toFixed(1)}m`
  }
  const lenderChartColors = ['#A51E25', '#262A33', '#C45B28', '#4C6B8A', '#7C8594', '#C5CBD6']
  const donutRadius = 56
  const donutCircumference = 2 * Math.PI * donutRadius
  function lenderChartData(items: Lender[], total: number) {
    const positive = [...items].filter(item => item.outstanding_amount > 0).sort((a, b) => b.outstanding_amount - a.outstanding_amount)
    const top = positive.slice(0, 5)
    const rest = positive.slice(5)
    const entries = rest.length
      ? [...top.map(item => ({ id: item.lender_ref, name: item.lender_name, amount: item.outstanding_amount })),
         { id: '__others__', name: `Lainnya (${rest.length})`, amount: rest.reduce((sum, item) => sum + item.outstanding_amount, 0) }]
      : top.map(item => ({ id: item.lender_ref, name: item.lender_name, amount: item.outstanding_amount }))
    let angle = 0
    let cumulativeFraction = 0
    const slices = entries.map((item, index) => {
      const percent = total > 0 ? item.amount * 100 / total : 0
      const fraction = total > 0 ? item.amount / total : 0
      const start = angle
      angle += percent * 3.6
      const dashLength = fraction * donutCircumference
      const dashOffset = -cumulativeFraction * donutCircumference
      cumulativeFraction += fraction
      return {
        id: item.id, name: item.name, amount: item.amount, percent, start, end: angle,
        dashArray: `${dashLength} ${donutCircumference}`, dashOffset,
        color: lenderChartColors[index % lenderChartColors.length],
      }
    })
    return { slices }
  }
  function setHoveredLender(platformName: string, lenderRef: string | null) {
    hoveredLenderByPlatform = { ...hoveredLenderByPlatform, [platformName]: lenderRef }
  }
  function hoverLenderPie(event: MouseEvent, platformName: string, slices: { id: string; start: number; end: number }[]) {
    const rect = (event.currentTarget as HTMLElement).getBoundingClientRect()
    const dx = event.clientX - rect.left - rect.width / 2
    const dy = event.clientY - rect.top - rect.height / 2
    if (Math.hypot(dx, dy) < Math.min(rect.width, rect.height) / 2 * 0.66) return
    const angle = (Math.atan2(dy, dx) * 180 / Math.PI + 90 + 360) % 360
    const slice = slices.find(item => angle >= item.start && angle < item.end)
    setHoveredLender(platformName, slice?.id ?? null)
  }
  function navigateLenderPie(event: KeyboardEvent, platformName: string, slices: { id: string }[]) {
    if (event.key === 'Escape') { setHoveredLender(platformName, null); return }
    if (!['ArrowRight', 'ArrowLeft'].includes(event.key) || !slices.length) return
    event.preventDefault()
    const current = slices.findIndex(item => item.id === hoveredLenderByPlatform[platformName])
    const next = current < 0
      ? (event.key === 'ArrowLeft' ? slices.length - 1 : 0)
      : (current + (event.key === 'ArrowRight' ? 1 : -1) + slices.length) % slices.length
    setHoveredLender(platformName, slices[next].id)
  }
  type Summary = { reporting_period: string; platforms: { platform_name: string; loan_rows: number; outstanding_amount: number | null; twp90_amount: number | null; twp90_percent: number | null; npf_gross_amount: number | null; npf_valid_outstanding: number | null; npf_gross_percent: number | null; quality_codes: { label: string; outstanding_amount: number }[]; dpd_buckets: { bucket: string; outstanding_amount: number }[]; missing_dpd_rows: number; missing_kol_rows: number; missing_amount_rows: number; negative_amount_rows: number }[] }
  let dashboard: Summary | null = null
  let allDashboard: Summary | null = null
  let dashboardLoading = false
  let lenderDetailsLoading = false
  let lenderEvidenceLoading = false
  let lenderEvidenceError = ''
  let lenderEvidenceRequest = 0
  let borrowerDetailsLoading = false
  let lenderDetailsError = ''
  let borrowerDetailsError = ''
  type Lender = { platform_name: string; lender_ref: string; lender_name: string; lender_key_type: string; grouped_count?: number; outstanding_amount: number; platform_outstanding: number; lender_share_percent: number | null; loan_count: number; borrower_count: number; quality_codes: { code: string | null; outstanding_amount: number; outstanding_share_percent: number | null; loan_count: number; borrower_count: number }[] }
  type LenderEvidence = { borrower_name: string | null; borrower_ref: string | null; borrower_identity_no: string | null; loan_id: string | null; contract_no: string | null; quality_code: number | null; outstanding_amount: string | null; source_file: string; source_row_no: number; installment_type_code: string | null; credit_grade: string | null; platform_fee_amount: string | null; lender_interest_amount: string | null; principal_amount: string | null; tenor_value: string | null }
  type Borrower = { borrower_key: string; borrower_ref: string; borrower_identity_no: string | null; borrower_name: string; total_outstanding: number | null; platform_count: number; criteria_flags: { platforms_gt3: boolean; outstanding_gt_100m: boolean; kol_3_5: boolean; quality_different: boolean; within_platform_difference: boolean; across_platform_difference: boolean }; within_platform_difference: boolean; across_platform_difference: boolean; platforms: { platform_name: string; outstanding_amount: number | null; quality_codes: number[] }[] }
  let lenders: Lender[] = []
  let lenderCoverage = { missing_lender_rows: 0, unassigned_outstanding: 0, missing_outstanding_rows: 0 }
  let lenderEvidence: { lender: Lender; items: LenderEvidence[]; total: number; offset: number } | null = null
  let borrowers: Borrower[] = []
  let borrowerTotal = 0
  let borrowerMatchedTotal = 0
  let missingIdentityRows = 0
  let borrowerSearch = ''
  let borrowerCriteria: string[] = []
  let borrowerOffset = 0
  let borrowerPageSize = 20
  let hoveredLenderByPlatform: Record<string, string | null> = {}
  let selectedPlatforms: string[] = []
  let dashboardMatrixPlatforms: string[] = []
  type GradeMe = { grade: string; average_me_percent: number | null; me_contract_count: number; total_outstanding: number; kol_shares: Record<string, number | null>; twp90_amount: number; twp90_percent: number | null; npf_amount: number; npf_percent: number | null }
  let gradeMeItems: GradeMe[] = []
  let availablePlatforms: string[] = []
  let dashboardRequest = 0
  let latestRun: { run_id: string; status: string; started_at: string | null; completed_at: string | null } | null = null
  let analysisDetail: { status: string; reporting_period: string; inputs: { submission_id: string; platform_name: string; sha256: string; file_name: string; mutation_seq: number }[] } | null = null

  async function showAnalysisDetail() {
    if (!latestRun) return
    try { analysisDetail = await api<typeof analysisDetail>(`/analysis-runs/${latestRun.run_id}`) }
    catch (error) { serviceError = error instanceof Error ? error.message : 'Rincian analisis tidak dapat dimuat.' }
  }
  async function showLenderEvidence(lender: Lender, offset = 0) {
    const request = ++lenderEvidenceRequest
    lenderEvidenceLoading = true
    lenderEvidenceError = ''
    lenderEvidence = { lender, items: [], total: 0, offset }
    try {
      const params = new URLSearchParams({ reporting_period: `${dashboardMonth}-01`, platform_name: lender.platform_name,
        lender_ref: lender.lender_ref, offset: String(offset), limit: '50' })
      const result = await api<{ items: LenderEvidence[]; total: number }>(`/dashboard/lender-kol-loans?${params}`)
      if (request === lenderEvidenceRequest) lenderEvidence = { lender, items: result.items, total: result.total, offset }
    } catch (error) {
      if (request === lenderEvidenceRequest) lenderEvidenceError = error instanceof Error ? error.message : 'Bukti pinjaman lender tidak dapat dimuat.'
    } finally {
      if (request === lenderEvidenceRequest) lenderEvidenceLoading = false
    }
  }
  type Evidence = { platform_name: string; lender_name: string | null; borrower_identity_no: string | null; loan_id: string | null; contract_no: string | null; quality_code: number | null; days_past_due: number | null; outstanding_amount: string | null; source_file: string; source_row_no: number; installment_type_code: string | null; credit_grade: string | null; platform_fee_amount: string | null; lender_interest_amount: string | null; principal_amount: string | null; tenor_value: string | null }
  type EvidencePerson = Pick<Borrower, 'borrower_key' | 'borrower_name' | 'borrower_ref' | 'borrower_identity_no'>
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

  async function exportDashboard(format: 'dashboard' | 'loans') {
    try {
      const path = await selectExportDestination(dashboardMonth, format)
      if (!path) return
      busy = true
      serviceError = ''
      const result = await api<{ loan_rows?: number; lender_kol_rows?: number }>(format === 'dashboard' ? '/exports/dashboard' : '/exports/loans-xlsx', {
        method: 'POST', body: JSON.stringify({ path, reporting_period: `${dashboardMonth}-01`, platforms: selectedPlatforms, matrix_platforms: dashboardMatrixPlatforms }),
      })
      statusMessage = format === 'dashboard'
        ? `Ekspor selesai: ${result.lender_kol_rows?.toLocaleString('id-ID') ?? 0} baris lender/KOL.`
        : `Ekspor selesai: ${result.loan_rows?.toLocaleString('id-ID') ?? 0} pinjaman.`
    } catch (error) {
      serviceError = error instanceof Error ? error.message : 'Ekspor gagal.'
    } finally { busy = false }
  }

  async function exportBorrowers() {
    try {
      const path = await selectExportDestination(dashboardMonth, 'borrowers')
      if (!path) return
      busy = true
      serviceError = ''
      const result = await api<{ borrower_rows: number }>('/exports/borrowers-xlsx', {
        method: 'POST',
        body: JSON.stringify({ path, reporting_period: `${dashboardMonth}-01`, platforms: selectedPlatforms,
          search: borrowerSearch, criteria: borrowerCriteria }),
      })
      statusMessage = `Ekspor borrower selesai: ${result.borrower_rows.toLocaleString('id-ID')} baris sesuai filter.`
    } catch (error) { serviceError = error instanceof Error ? error.message : 'Ekspor borrower gagal.' }
    finally { busy = false }
  }

  async function exportLenderBorrowers() {
    if (!lenderEvidence) return
    try {
      const path = await selectExportDestination(dashboardMonth, 'lender-borrowers')
      if (!path) return
      busy = true
      serviceError = ''
      const result = await api<{ loan_rows: number }>('/exports/lender-borrowers-xlsx', {
        method: 'POST',
        body: JSON.stringify({ path, reporting_period: `${dashboardMonth}-01`,
          platform_name: lenderEvidence.lender.platform_name, lender_ref: lenderEvidence.lender.lender_ref }),
      })
      statusMessage = `Ekspor borrower lender selesai: ${result.loan_rows.toLocaleString('id-ID')} baris.`
    } catch (error) { serviceError = error instanceof Error ? error.message : 'Ekspor borrower lender gagal.' }
    finally { busy = false }
  }

  async function requestClose() {
    if (exitPromptOpen) return
    exitPromptOpen = true
    try {
      if (!hasSessionData && !busy || await ask(busy
        ? 'Proses masih berlangsung. Menutup aplikasi dapat membatalkan proses. Tetap tutup?'
        : 'Data sesi dan file impor akan dihapus saat aplikasi ditutup. Ekspor hasil yang ingin disimpan terlebih dahulu. Tutup aplikasi?',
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
    let serviceStopped = false
    try {
      await pendingUpdate.download(event => {
        if (event.event === 'Finished') updateProgress = 'Pembaruan siap dipasang'
      })
      serviceStopped = true
      await invoke('prepare_update')
      await pendingUpdate.install()
      updateProgress = 'Memulai ulang aplikasi'
      await relaunch()
    } catch (error) {
      if (serviceStopped) {
        try { await relaunch(); return } catch { /* tampilkan error jika aplikasi gagal dimulai ulang */ }
      }
      updateError = error instanceof Error ? error.message : 'Pembaruan tidak dapat dipasang.'
      updateStatus = 'error'
    }
  }

  onMount(() => {
    let unlisten: (() => void) | undefined
    let unlistenExit: (() => void) | undefined
    const window = getCurrentWindow()
    void getVersion().then(version => { appVersion = version }).catch(() => { appVersion = 'Tidak tersedia' })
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
    const criteria = [...borrowerCriteria]
    const period = `reporting_period=${month}-01`
    const scope = `&platforms_json=${encodeURIComponent(JSON.stringify(scopeSelection))}`
    dashboardLoading = true
    try {
      const all = await api<Summary>(`/dashboard/summary?${period}`)
      if (request !== dashboardRequest) return
      availablePlatforms = all.platforms.map(item => item.platform_name)
      allDashboard = all
      dashboard = scopeSelection.length
        ? { ...all, platforms: all.platforms.filter(item => scopeSelection.includes(item.platform_name)) }
        : all
      const scopedNames = dashboard.platforms.map(item => item.platform_name)
      dashboardMatrixPlatforms = dashboardMatrixPlatforms.filter(name => scopedNames.includes(name)).slice(0, 1)
      if (!dashboardMatrixPlatforms.length) {
        dashboardMatrixPlatforms = scopedNames.length ? [scopedNames[0]] : []
      }
      void refreshGradeMe(request, month, dashboardMatrixPlatforms[0] ?? '')
      dashboardLoading = false
      lenders = []
      lenderDetailsError = ''
      borrowerDetailsError = ''
      lenderDetailsLoading = true
      borrowerDetailsLoading = true
      lenderCoverage = { missing_lender_rows: 0, unassigned_outstanding: 0, missing_outstanding_rows: 0 }
      borrowers = []
      borrowerTotal = 0
      borrowerMatchedTotal = 0
      missingIdentityRows = 0
      latestRun = null
      void refreshDashboardDetails(request, month, scopeSelection, offset, search, criteria, period, scope)
    }
    catch (error) {
      if (request === dashboardRequest) {
        dashboard = null
        allDashboard = null
        dashboardLoading = false
        serviceError = error instanceof Error ? error.message : 'Ringkasan belum dapat dimuat.'
      }
    }
  }

  async function refreshDashboardDetails(request: number, month: string, scopeSelection: string[], offset: number, search: string, criteria: string[], period: string, scope: string) {
    const lenderRequest = api<{ display_items: Lender[]; coverage: typeof lenderCoverage }>(`/dashboard/lender-kol-distribution?${period}${scope}&compact=true`)
      .then(result => {
        if (request !== dashboardRequest) return
        lenders = result.display_items
        lenderCoverage = result.coverage
      })
      .catch(() => {
        if (request === dashboardRequest) lenderDetailsError = 'Rincian lender gagal dihitung. Perbarui dashboard untuk mencoba lagi.'
      })
      .finally(() => { if (request === dashboardRequest) lenderDetailsLoading = false })
    const borrowerRequest = loadBorrowers(month, scopeSelection, offset, search, criteria)
      .then(result => {
        if (request !== dashboardRequest) return
        borrowers = result.items
        borrowerTotal = result.total
        borrowerMatchedTotal = result.matched_total
        missingIdentityRows = result.missing_identity_rows
      })
      .catch(() => {
        if (request === dashboardRequest) borrowerDetailsError = 'Rincian borrower gagal dihitung. Perbarui dashboard untuk mencoba lagi.'
      })
      .finally(() => { if (request === dashboardRequest) borrowerDetailsLoading = false })
    const historyRequest = api<{ items: { run_id: string; status: string; started_at: string | null; completed_at: string | null }[] }>(`/analysis-runs?${period}${scope}`)
      .then(history => { if (request === dashboardRequest) latestRun = history.items[0] ?? null })
      .catch(() => { if (request === dashboardRequest) latestRun = null })
    await Promise.all([lenderRequest, borrowerRequest, historyRequest])
  }

  async function refreshGradeMe(request: number, month: string, platformName: string) {
    if (!platformName) { gradeMeItems = []; return }
    const params = new URLSearchParams({ reporting_period: `${month}-01`, platform_name: platformName })
    try {
      const result = await api<{ items: GradeMe[] }>(`/dashboard/grade-me?${params}`)
      if (request === dashboardRequest) gradeMeItems = result.items
    } catch (error) {
      if (request === dashboardRequest) serviceError = error instanceof Error ? error.message : 'Tabel Grade dan ME gagal dimuat.'
    }
  }

  async function changeDashboardMonth() {
    borrowerOffset = 0
    selectedPlatforms = []
    dashboardMatrixPlatforms = []
    await refreshDashboard()
  }

  function togglePeriodPicker() {
    if (!periodPickerOpen) periodPickerYear = Number(dashboardMonth.slice(0, 4))
    periodPickerOpen = !periodPickerOpen
  }

  function selectDashboardMonth(monthIndex: number) {
    dashboardMonth = `${periodPickerYear}-${String(monthIndex + 1).padStart(2, '0')}`
    periodPickerOpen = false
    void changeDashboardMonth()
  }

  function selectCurrentMonth() {
    const now = new Date()
    periodPickerYear = now.getFullYear()
    selectDashboardMonth(now.getMonth())
  }

  function closePeriodPickerOutside(event: PointerEvent) {
    if (periodPickerOpen && event.target instanceof Element && !event.target.closest('.period-picker-wrap')) periodPickerOpen = false
  }

  async function loadBorrowers(month = dashboardMonth, platforms = selectedPlatforms, offset = borrowerOffset, search = borrowerSearch, criteria = borrowerCriteria, limit = borrowerPageSize) {
    const params = new URLSearchParams({
      reporting_period: `${month}-01`, limit: String(limit), offset: String(offset),
      search, criteria_json: JSON.stringify(criteria), platforms_json: JSON.stringify(platforms),
    })
    return api<{ items: Borrower[]; total: number; matched_total: number; missing_identity_rows: number }>(`/dashboard/borrower-exposures?${params}`)
  }

  async function changeBorrowerCriterion(criterion: string, checked: boolean) {
    borrowerCriteria = checked ? [...new Set([...borrowerCriteria, criterion])] : borrowerCriteria.filter(item => item !== criterion)
    borrowerOffset = 0
    await applyBorrowerFilters()
  }

  async function applyBorrowerFilters() {
    borrowerOffset = 0
    try {
      const result = await loadBorrowers()
      borrowers = result.items
      borrowerTotal = result.total
      borrowerMatchedTotal = result.matched_total
      missingIdentityRows = result.missing_identity_rows
      serviceError = ''
    } catch (error) {
      serviceError = error instanceof Error ? error.message : 'Pencarian borrower gagal.'
    }
  }

  async function changeBorrowerPageSize(event: Event) {
    const value = Number((event.currentTarget as HTMLSelectElement).value)
    if (![20, 50, 100].includes(value)) return
    borrowerPageSize = value
    borrowerOffset = 0
    await applyBorrowerFilters()
  }

  async function moveBorrowerPage(step: number) {
    borrowerOffset = Math.max(0, Math.min(borrowerOffset + step * borrowerPageSize, Math.max(0, borrowerTotal - 1)))
    try {
      const result = await loadBorrowers()
      borrowers = result.items
      borrowerTotal = result.total
      borrowerMatchedTotal = result.matched_total
      missingIdentityRows = result.missing_identity_rows
    } catch (error) {
      serviceError = error instanceof Error ? error.message : 'Halaman borrower gagal dimuat.'
    }
  }

  let view: 'upload' | 'dashboard' | 'submissions' | 'settings' = 'upload'
  type Submission = { submission_id: string; platform_name: string; reporting_period: string; file_name: string; accepted_rows: number; created_at: string; status: string; replaces_submission_id: string | null }
  let submissions: Submission[] = []

  async function loadSubmissions() {
    try { submissions = (await api<{items: Submission[]}>('/submissions')).items }
    catch (error) { serviceError = error instanceof Error ? error.message : 'Submission gagal dimuat.' }
  }

  function chooseReplacement(item: Candidate) {
    const target = submissions.find(sub => sub.submission_id === item.replaces_submission_id)
    if (target) {
      const nextPeriod = target.reporting_period.slice(0, 7)
      candidates = candidates.map(c => c === item
        ? { ...c, platform_name: target.platform_name, reporting_period: nextPeriod }
        : c)
    }
  }

  async function setView(next: typeof view) {
    view = next
    serviceError = ''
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
      hasSessionData = submissions.some(sub => sub.status === 'committed')
      statusMessage = 'Submission dihapus dari sesi dan ringkasan diperbarui.'
    } catch (error) { serviceError = error instanceof Error ? error.message : 'Penghapusan gagal.' }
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
      sharepointUrl = ''
      statusMessage = selected.size
        ? `${result.items.length} file ditemukan dari folder publik. Lengkapi platform dan periode, lalu klik Validasi & tinjau.`
        : `${result.items.length} file ditemukan, tetapi tidak ada file yang siap diproses.`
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
      candidates = result.items.map(item => ({ ...item, reporting_period: monthValue(item.period_hint), platform_name: '' }))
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
    const files = candidates.filter(item => selected.has(item.path))
    const missingPlatform = files.some(item => !item.platform_name?.trim())
    const missingPeriod = files.some(item => !/^\d{4}-\d{2}$/.test(item.reporting_period ?? ''))
    if (missingPlatform || missingPeriod) {
      serviceError = [
        missingPlatform ? 'Pilih platform (mis. AdaKami atau Easycash) untuk setiap file.' : '',
        missingPeriod ? 'Lengkapi periode (YYYY-MM) untuk setiap file.' : '',
      ].filter(Boolean).join(' ')
      return
    }
    busy = true
    try {
      const result = await api<{ accepted: number; message: string; items: typeof reviewRows }>('/imports/review', {
        method: 'POST', body: JSON.stringify({ paths: [...selected], sheets: Object.fromEntries(candidates.filter(item => selected.has(item.path) && item.selected_sheet).map(item => [item.path, item.selected_sheet])), header_rows: Object.fromEntries(candidates.filter(item => selected.has(item.path) && item.header_row).map(item => [item.path, item.header_row])), column_mappings: Object.fromEntries(candidates.filter(item => selected.has(item.path) && item.column_mapping).map(item => [item.path, item.column_mapping])), formats: Object.fromEntries(candidates.filter(item => selected.has(item.path) && item.import_format).map(item => [item.path, item.import_format])) }),
      })
      statusMessage = result.message
      reviewRows = result.items
      const invalid = result.items.filter(item => !item.valid)
      serviceError = ''
      selected = new Set(result.items.filter(item => item.valid).map(item => item.path))
      candidates = candidates.map(item => {
        const failed = invalid.find(row => row.path === item.path)
        return failed ? { ...item, status: 'error', message: failed.errors.join('; ') || 'Validasi file gagal.' } : item
      })
      reviewOpen = true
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
    const missingPlatform = files.some(item => !item.platform_name?.trim())
    const missingPeriod = files.some(item => !/^\d{4}-\d{2}$/.test(item.reporting_period ?? ''))
    if (missingPlatform || missingPeriod) {
      serviceError = [
        missingPlatform ? 'Pilih platform (mis. AdaKami atau Easycash) untuk setiap file.' : '',
        missingPeriod ? 'Lengkapi periode (YYYY-MM) untuk setiap file.' : '',
      ].filter(Boolean).join(' ')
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
      cancelRequested = false
      reviewOpen = false
      type ImportResult = { committed: number; failed: number; cancelled: number; analysis_periods?: string[]; items: { file_name: string; status: string; message?: string; rows?: number }[] }
      let result: ImportResult
      while (true) {
        const job = await api<{ status: string; completed: number; total: number; current_file: string | null; error: string | null; result: ImportResult | null }>(`/jobs/${started.job_id}`)
        importProgress = `${job.status === 'queued' ? 'Menunggu giliran' : cancelRequested ? 'Membatalkan' : 'Mengimpor'} · ${job.completed}/${job.total} file${job.current_file ? ` · ${job.current_file}` : ''}`
        if (job.status === 'failed') throw new Error(job.error ?? 'Job impor gagal.')
        if ((job.status === 'completed' || job.status === 'cancelled') && job.result) { result = job.result; break }
        await new Promise(resolve => setTimeout(resolve, 500))
      }
      if (result.committed) {
        hasSessionData = true
        const importedMonth = (result.analysis_periods ?? []).map(monthValue).filter(Boolean).sort().pop()
        if (importedMonth) {
          dashboardMonth = importedMonth
          selectedPlatforms = []
          dashboardMatrixPlatforms = []
          borrowerOffset = 0
        }
      }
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
<svelte:window onpointerdown={closePeriodPickerOutside} onkeydown={handleGlobalKeydown} />

{#if updateStatus !== 'ready'}
  <main class="update-gate" aria-live="polite">
    <div class="update-dialog" role="dialog" aria-modal="true" aria-labelledby="update-title" aria-describedby="update-description" tabindex="-1">
    <div class="update-mark" aria-hidden="true"><svg viewBox="0 0 32 32" fill="none"><path d="M8 5.5h11l5 5V26H8z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/><path d="M18.5 5.5v5h5M12 16h8M12 20h8M12 24h5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg></div>
    <div class="section-kicker">Nominatif Analyst · Pembaruan</div>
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
<div class="shell" class:sidebar-collapsed={sidebarCollapsed}>
  <aside id="primary-sidebar" class="rail" aria-label="Navigasi utama" inert={sidebarCollapsed}>
    <div class="rail-inner">
      <div class="brand-row">
        <div class="brand-mark" aria-hidden="true"><svg viewBox="0 0 32 32" fill="none"><path d="M8 5.5h11l5 5V26H8z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/><path d="M18.5 5.5v5h5M12 16h8M12 20h8M12 24h5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg></div>
        <div class="brand-title"><strong>Nominatif</strong><span>Pengawasan Pindar</span></div>
      </div>
      <div class="rail-label">Navigasi</div>
      <button class:active={view === "upload"} class="nav" onclick={() => setView("upload")}><svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M12 16V4m0 0L7.5 8.5M12 4l4.5 4.5M5 15.5V20h14v-4.5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg><span>Impor data</span></button>
      <button class:active={view === "dashboard"} class="nav" onclick={() => setView("dashboard")}><svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><rect x="3.5" y="3.5" width="7" height="7" rx="1" stroke="currentColor" stroke-width="1.8"/><rect x="13.5" y="3.5" width="7" height="7" rx="1" stroke="currentColor" stroke-width="1.8"/><rect x="3.5" y="13.5" width="7" height="7" rx="1" stroke="currentColor" stroke-width="1.8"/><path d="M15 14h4m-4 3h4m-4 3h4" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg><span>Dashboard</span></button>
      <button class:active={view === "submissions"} class="nav" onclick={() => setView("submissions")}><svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M5 5.5h14v15H5zM8 3.5h14v15" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/><path d="M8 10h8M8 13.5h8M8 17h5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg><span>Submission</span></button>
      <button class:active={view === "settings"} class="nav" onclick={() => setView("settings")}><svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M12 8.5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7Z" stroke="currentColor" stroke-width="1.8"/><path d="m19 13.4 1.1.8-1.2 2.1-1.3-.5a7.4 7.4 0 0 1-1.5.9l-.2 1.4h-2.4l-.3-1.4a7.4 7.4 0 0 1-1.5-.9l-1.3.5-1.2-2.1 1.1-.8a7.6 7.6 0 0 1 0-1.8l-1.1-.8 1.2-2.1 1.3.5a7.4 7.4 0 0 1 1.5-.9l.3-1.4h2.4l.2 1.4a7.4 7.4 0 0 1 1.5.9l1.3-.5 1.2 2.1-1.1.8a7.6 7.6 0 0 1 0 1.8Z" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/></svg><span>Pengaturan</span></button>
      <div class="rail-bottom"><span class:online={serviceReady}></span> {serviceReady ? 'Layanan lokal siap' : 'Menghubungkan'}</div>
    </div>
  </aside>

  <main>
    <header>
      <div class="header-leading">
        <button
          class="sidebar-toggle"
          type="button"
          aria-label={sidebarCollapsed ? 'Tampilkan sidebar (Ctrl/Cmd+B)' : 'Sembunyikan sidebar (Ctrl/Cmd+B)'}
          aria-expanded={!sidebarCollapsed}
          aria-controls="primary-sidebar"
          title={sidebarCollapsed ? 'Tampilkan sidebar (Ctrl/Cmd+B)' : 'Sembunyikan sidebar (Ctrl/Cmd+B)'}
          onclick={() => sidebarCollapsed = !sidebarCollapsed}
        >
          <svg viewBox="0 0 24 24" fill="none" aria-hidden="true">
            <rect x="3.5" y="4" width="17" height="16" rx="2.5" stroke="currentColor" stroke-width="1.6" />
            <path d="M9 4.5v15" stroke="currentColor" stroke-width="1.6" />
            <path d={sidebarCollapsed ? 'm13 9 3 3-3 3' : 'm16 9-3 3 3 3'} stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" />
          </svg>
        </button>
        {#if view === 'dashboard'}
          <div class="dashboard-breadcrumb"><span>Pengawasan Pindar</span><b>/</b><strong>Dashboard</strong></div>
        {:else}
          <div><h1>{view === "upload" ? "Impor data" : view === "submissions" ? "Submission" : "Pengaturan"}</h1></div>
        {/if}
      </div>
      {#if view === 'dashboard'}
        <div class="dashboard-shell-status"><span class:online={serviceReady}></span>{serviceReady ? 'Layanan lokal siap' : 'Menghubungkan'}</div>
      {:else}
        <div class="period">Sesi analisis lokal <span>·</span> Data dibersihkan saat aplikasi dibuka kembali</div>
      {/if}
    </header>
    {#if serviceError}<div class="alert" role="alert">{serviceError}</div>{/if}
    {#if statusMessage}<div class="notice" role="status" aria-live="polite">{statusMessage}</div>{/if}
    {#if importJobId}<div class="notice" role="status" aria-live="polite">{importProgress || 'Menyiapkan impor…'} <button class="secondary" onclick={cancelImport} disabled={cancelRequested}>{cancelRequested ? 'Membatalkan…' : 'Batalkan impor'}</button></div>{/if}

    {#if view === "upload"}
    <section class="upload-welcome"><div><h2>Tambahkan data nominatif</h2><p>Pilih file, folder beserta subfoldernya, atau tautan folder publik SharePoint. Data diproses lokal di perangkat ini.</p></div><div class="actions"><button class="secondary" onclick={() => discover('files')} disabled={busy}>Pilih file</button><button class="primary" onclick={() => discover('folder')} disabled={busy}>{busy ? 'Memindai…' : 'Pilih folder'}</button></div></section>
    <section class="sharepoint-entry"><label for="sharepoint-url">Tautan folder SharePoint / OneDrive</label><div class="actions"><input id="sharepoint-url" type="url" bind:value={sharepointUrl} placeholder="Tempel tautan Anyone di sini" /><button class="primary" onclick={discoverSharePoint} disabled={busy || !sharepointUrl.trim()}>{busy ? 'Memproses…' : 'Ambil folder'}</button></div><small>Gunakan tautan folder publik Anyone HTTPS</small></section>
    {#if candidates.length}
      <section class="card"><div class="card-head"><div><h3>File siap diproses</h3><p>Lengkapi platform dan periode, lalu lanjutkan ke tahap validasi sebelum penyimpanan.</p></div><button class="primary" onclick={prepareImport} disabled={busy || selected.size === 0}>{busy ? 'Memvalidasi…' : `Validasi & tinjau (${selected.size})`}</button></div>
        <div class="table-wrap"><table><thead><tr><th></th><th>File</th><th>Sheet</th><th>Header & pemetaan</th><th>Bagian yang diganti</th><th>Platform (wajib)</th><th>Periode</th><th class="num">Ukuran</th><th>Status</th></tr></thead><tbody>
          {#each candidates as item (item.path)}<tr><td><input type="checkbox" checked={selected.has(item.path)} disabled={item.status !== 'ready'} onchange={() => toggle(item.path)} aria-label={`Pilih ${item.file_name}`} /></td><td><strong>{item.file_name}</strong><small>{item.relative_path}</small></td><td>{#if item.sheets?.length}<select class="meta-input" bind:value={item.selected_sheet} onchange={() => { item.header_row = undefined; item.column_mapping = undefined }} aria-label={`Sheet ${item.file_name}`}><option value="">Otomatis</option>{#each item.sheets as sheet}<option value={sheet}>{sheet}</option>{/each}</select>{:else}-{/if}</td><td><button class="secondary" onclick={() => openMapping(item)} disabled={busy || item.status !== "ready"}>{item.header_row ? `Header ${item.header_row}` : "Otomatis / atur"}</button></td><td><select class="meta-input" bind:value={item.replaces_submission_id} onchange={() => chooseReplacement(item)} aria-label={`Bagian yang diganti ${item.file_name}`}><option value="">Bagian baru</option>{#each submissions.filter(sub => sub.status === "committed") as sub}<option value={sub.submission_id}>{sub.file_name} · {sub.platform_name} · {sub.reporting_period.slice(0,7)}</option>{/each}</select></td><td><input class="meta-input" bind:value={item.platform_name} placeholder="Pilih platform" aria-label={`Platform ${item.file_name}`} />{#if item.lender_hint}<small>Kode lender dari nama file: {item.lender_hint}</small>{/if}</td><td><input class="meta-input month" type="month" bind:value={item.reporting_period} aria-label={`Periode ${item.file_name}`} /></td><td class="num">{(item.size_bytes / 1024 / 1024).toFixed(1)} MB</td><td><span class:good={item.status === 'ready'} class="pill">{item.message ?? item.status}</span></td></tr>{/each}
        </tbody></table></div>
      </section>
    {:else}
      <section class="card upload-guide">
        <div class="card-head"><div><h3>Ketentuan impor nominatif</h3><p>Format didukung: CSV dan XLSX maksimal 500 MiB per file. Sheet Hapus Buku otomatis dilewati.</p></div></div>
        <div class="guide-grid">
          <div class="guide-item"><strong>Kolom wajib terdeteksi</strong><p>Nama Pemberi Dana, Nomor Identitas Penerima Dana, dan Nominal Sisa Pendanaan Berjalan.</p></div>
          <div class="guide-item"><strong>Validasi sebelum simpan</strong><p>Setiap file diperiksa terlebih dahulu sehingga peringatan nilai, sheet, dan pemetaan dapat ditinjau.</p></div>
          <div class="guide-item"><strong>Keamanan sesi lokal</strong><p>File sumber tidak pernah dimodifikasi; database sesi lokal dibersihkan saat aplikasi dibuka ulang.</p></div>
        </div>
      </section>
    {/if}
    {:else if view === "dashboard"}
      {@const matrixPlatforms = (dashboard?.platforms ?? []).filter(platform => dashboardMatrixPlatforms.includes(platform.platform_name))}
      {@const matrixOutstanding = matrixPlatforms.reduce((sum, platform) => sum + (platform.outstanding_amount ?? 0), 0)}
      {@const matrixQualityRows = matrixPlatforms.flatMap(platform => platform.quality_codes)}
      {@const matrixNpfGross = matrixQualityRows.filter(row => ['3', '4', '5'].includes(row.label)).reduce((sum, row) => sum + row.outstanding_amount, 0)}
      {@const matrixNpfValid = matrixQualityRows.reduce((sum, row) => sum + row.outstanding_amount, 0)}
      {@const matrixTwp90 = matrixPlatforms.reduce((sum, platform) => sum + (platform.twp90_amount ?? 0), 0)}
      {@const matrixLabel = dashboardMatrixPlatforms.length === 1 ? dashboardMatrixPlatforms[0] : `${dashboardMatrixPlatforms.length} platform dipilih`}
      <div class="dashboard-heading">
        <div><h1>Dashboard</h1><p>Empat analisis utama · posisi data {selectedMonthLabel()}</p></div>
        <div class="dashboard-heading-controls">
          <div class="period-picker-wrap"><button class="dashboard-month" aria-label="Bulan laporan dashboard" aria-expanded={periodPickerOpen} aria-haspopup="dialog" onclick={togglePeriodPicker}><span>Bulan laporan</span><b>{selectedMonthLabel()}</b></button>
            {#if periodPickerOpen}<div class="month-picker" role="dialog" aria-label="Pilih periode"><div class="month-picker-head"><div><span class="section-kicker">Pilih periode</span><strong>{periodPickerYear}</strong></div><div class="month-year-actions"><button aria-label="Tahun sebelumnya" onclick={() => periodPickerYear -= 1}><svg viewBox="0 0 20 20" fill="none" aria-hidden="true"><path d="m12 4-6 6 6 6" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg></button><button aria-label="Tahun berikutnya" onclick={() => periodPickerYear += 1}><svg viewBox="0 0 20 20" fill="none" aria-hidden="true"><path d="m8 4 6 6-6 6" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg></button></div></div><div class="month-grid">{#each monthNames as month, index}<button class:selected={periodPickerYear === Number(dashboardMonth.slice(0, 4)) && index === selectedMonthNumber()} aria-pressed={periodPickerYear === Number(dashboardMonth.slice(0, 4)) && index === selectedMonthNumber()} onclick={() => selectDashboardMonth(index)}>{month}</button>{/each}</div><div class="month-picker-foot"><span>{selectedMonthLabel()}</span><button onclick={selectCurrentMonth}>Bulan ini</button></div></div>{/if}
          </div>
          <button class="web-secondary" onclick={() => exportDashboard('dashboard')} disabled={busy || !serviceReady}>↓ <span>Ekspor hasil</span></button>
          <button class="web-outline" onclick={startAnalysis} disabled={busy || !serviceReady} aria-busy={busy}>↻ <span>{busy ? 'Menganalisis…' : 'Perbarui analisis'}</span></button>
        </div>
      </div>
      {#if dashboardLoading}<p class="dashboard-run-meta" role="status">Memuat ringkasan dashboard…</p>{/if}
      {#if latestRun}<p class="dashboard-run-meta">Tiap bulan dihitung terpisah · Analisis terakhir: {latestRun.completed_at ? new Date(latestRun.completed_at).toLocaleString('id-ID') : latestRun.status}</p>{/if}
      <details class="dashboard-local-scope"><summary>Cakupan skenario lokal · {selectedPlatforms.length ? `${selectedPlatforms.length} platform dipilih` : 'Semua platform'}</summary>
        <div class="dashboard-local-scope-body"><p>Pilih platform untuk membatasi KPI, tabel lender, borrower, dan ekspor lokal.</p>
          {#if availablePlatforms.length}<div class="scope-platform-list">{#each availablePlatforms as platform}<label><input type="checkbox" checked={selectedPlatforms.includes(platform)} onchange={(event) => { selectedPlatforms = event.currentTarget.checked ? [...selectedPlatforms, platform] : selectedPlatforms.filter(name => name !== platform); borrowerOffset = 0; refreshDashboard() }} />{platform}</label>{/each}<button class="link-button" onclick={() => { selectedPlatforms = []; borrowerOffset = 0; refreshDashboard() }}>Pilih semua</button></div>{:else}<p>Belum ada platform untuk periode ini.</p>{/if}
          <div class="dashboard-local-actions"><button class="secondary" onclick={() => exportDashboard('loans')} disabled={busy || !serviceReady}>Ekspor pinjaman XLSX</button><button class="link-button" onclick={showAnalysisDetail} disabled={!latestRun}>Lihat input</button></div>
        </div>
      </details>
      {#if !dashboardLoading && !allDashboard?.platforms.length}<div class="empty-inline">Data belum tersedia. Impor dan simpan file nominatif untuk menampilkan analisis.</div>{/if}

      <section class="radar-kpi-grid" aria-label="Ringkasan KPI">
        <article class="radar-kpi"><span>Total Portfolio · {matrixLabel || 'Pilih platform'}</span><b>{money(matrixOutstanding)}</b><small>Total outstanding pada platform terpilih</small></article>
        <article class="radar-kpi radar-kpi-twp"><span>TWP 90 · {matrixLabel || 'Pilih platform'}</span><b>{matrixOutstanding ? `${(matrixTwp90 * 100 / matrixOutstanding).toFixed(2)}%` : '-'} <small>({money(matrixTwp90)})</small></b><small>DPD &gt; 90 hari dibagi total outstanding</small></article>
        <article class="radar-kpi radar-kpi-npf"><span>NPF Gross · {matrixLabel || 'Pilih platform'}</span><b>{matrixNpfValid ? `${(matrixNpfGross * 100 / matrixNpfValid).toFixed(2)}%` : '-'} <small>({money(matrixNpfGross)})</small></b><small>KOL 3-5 dibagi KOL 1-5 valid</small></article>
        <article class="radar-kpi"><span>Total Proses Loading</span><b>{durationLabel(latestRun)}</b><small>Durasi analisis pada periode terpilih</small></article>
      </section>

      <section class="analysis-section dashboard-card radar-matrix" aria-label="Grade, Manfaat Ekonomi, dan Kualitas Pendanaan">
        <div class="dashboard-card-heading"><div><h3>Grade, Manfaat Ekonomi, dan Kualitas Pendanaan</h3><p>KPI dan rincian Grade ditampilkan per platform sesuai pilihan dropdown. ME dihitung sebagai rata-rata harian.</p></div>
          <label class="matrix-platform-picker">Platform
            <select class="meta-input" value={dashboardMatrixPlatforms[0] ?? ''} onchange={(event) => { const value = event.currentTarget.value; dashboardMatrixPlatforms = value ? [value] : []; void refreshGradeMe(dashboardRequest, dashboardMonth, value) }}>
              {#each (dashboard?.platforms ?? []).filter(platform => platform.loan_rows > 0) as platform}<option value={platform.platform_name}>{platform.platform_name}</option>{/each}
            </select>
          </label>
        </div>
        <div class="table-wrap matrix-scroll"><table class="head-to-head-table"><thead><tr><th>Grade</th><th class="num">Rata-rata ME (%/hari)</th><th class="num">Total OS</th><th class="num">KOL 1</th><th class="num">KOL 2</th><th class="num">KOL 3</th><th class="num">KOL 4</th><th class="num">KOL 5</th></tr></thead><tbody>
          {#each gradeMeItems as item (item.grade)}<tr><th>{item.grade}</th><td class="num">{item.average_me_percent === null ? 'N/A' : `${item.average_me_percent.toFixed(4)}%`}</td><td class="num">{money(item.total_outstanding)}</td>{#each ['1','2','3','4','5'] as kol}<td class="num">{item.kol_shares[kol] === null ? 'N/A' : `${item.kol_shares[kol]?.toFixed(2)}%`}</td>{/each}</tr>{/each}
        </tbody></table></div>
        <div class="table-wrap matrix-scroll"><table class="head-to-head-table compact-matrix"><thead><tr><th>Grade</th><th class="num">TWP 90</th><th class="num">Rasio TWP 90</th><th class="num">NPF</th><th class="num">Rasio NPF</th></tr></thead><tbody>
          {#each gradeMeItems as item (item.grade)}<tr><th>{item.grade}</th><td class="num">{money(item.twp90_amount)}</td><td class="num">{item.twp90_percent === null ? 'N/A' : `${item.twp90_percent.toFixed(2)}%`}</td><td class="num">{money(item.npf_amount)}</td><td class="num">{item.npf_percent === null ? 'N/A' : `${item.npf_percent.toFixed(2)}%`}</td></tr>{/each}
        </tbody></table></div>
        <p class="dashboard-note">KOL 1-5 adalah persentase outstanding dalam Grade tersebut. TWP 90 memakai DPD &gt;90 hari; NPF memakai KOL 3-5 dibanding outstanding KOL 1-5 valid.</p>
      </section>

      <section class="analysis-section dashboard-card" aria-label="Persentase pendanaan per lender">
        <div class="dashboard-card-heading"><div><h3>Persentase Pendanaan Tiap Lender</h3><p>Porsi outstanding setiap lender dibandingkan total outstanding pada platform yang sama.</p></div></div>
        {#if dashboard?.platforms.some(platform => platform.loan_rows > 0)}
          {#each dashboard.platforms.filter(platform => platform.loan_rows > 0) as platform (platform.platform_name)}
            {@const platformLenders = lenders.filter(lender => lender.platform_name === platform.platform_name).sort((a, b) => b.outstanding_amount - a.outstanding_amount)}
            {@const chart = lenderChartData(platformLenders, platform.outstanding_amount ?? 0)}
            {@const hoveredLender = chart.slices.find(item => item.id === hoveredLenderByPlatform[platform.platform_name])}
            <div class="platform-lender-block"><div class="platform-lender-heading"><b>{platform.platform_name}</b><small>Total outstanding platform {money(platform.outstanding_amount)}</small></div>
              {#if platformLenders.length}
                <div class="lender-summary-chart">
                  <button type="button" class="lender-pie" class:is-active={Boolean(hoveredLender)} aria-label={`Grafik porsi pendanaan lender di ${platform.platform_name}. Gunakan tombol panah untuk memilih lender.`} aria-pressed={Boolean(hoveredLender)} onmousemove={(event) => hoverLenderPie(event, platform.platform_name, chart.slices)} onmouseleave={() => setHoveredLender(platform.platform_name, null)} onkeydown={(event) => navigateLenderPie(event, platform.platform_name, chart.slices)} onclick={() => setHoveredLender(platform.platform_name, hoveredLender ? null : chart.slices[0]?.id ?? null)}>
                    <svg class="lender-donut-svg" viewBox="0 0 148 148" aria-hidden="true">
                      <circle cx="74" cy="74" r={donutRadius} fill="none" stroke="#ECEEF3" stroke-width="24" />
                      <g transform="rotate(-90 74 74)">
                        {#each chart.slices as slice (slice.id)}
                          <circle cx="74" cy="74" r={donutRadius} fill="none" stroke={slice.color} stroke-width="24" stroke-dasharray={slice.dashArray} stroke-dashoffset={slice.dashOffset} />
                        {/each}
                      </g>
                    </svg>
                    {#if hoveredLender}<span class="lender-pie-active" title={hoveredLender.name}><small>{hoveredLender.name}</small><b>{hoveredLender.percent.toFixed(1)}%</b></span>{:else}<span><small>Total lender</small><b>{platformLenders.length}</b></span>{/if}
                  </button>
                  <div class="lender-chart-legend" aria-label={`Ringkasan porsi lender ${platform.platform_name}`}>{#each chart.slices as slice (slice.id)}<div class="lender-chart-legend-item"><i style={`background:${slice.color}`}></i><span>{slice.name}</span><b>{slice.percent.toFixed(1)}%</b></div>{/each}</div>
                </div>
                <div class="table-wrap matrix-scroll"><table class="lender-detail-table"><thead><tr><th>Lender</th><th class="num">Outstanding</th><th class="num">Porsi platform</th><th>Porsi KOL borrower di lender</th></tr></thead><tbody>
                  {#each platformLenders as lender (`${lender.platform_name}:${lender.lender_ref}`)}<tr><td><strong>{lender.lender_name}</strong>{#if lender.lender_key_type !== 'id' && lender.lender_key_type !== 'name'}<small>{lender.lender_key_type === 'grouped' ? `${lender.grouped_count} lender dengan porsi masing-masing ≤1%` : lender.lender_key_type === 'identity' ? 'Dikelompokkan menurut nomor identitas lender' : lender.lender_key_type === 'unassigned' ? 'Lender tidak teridentifikasi' : ''}</small>{/if}</td><td class="num">{money(lender.outstanding_amount)}</td><td class="num">{lender.platform_outstanding ? `${(lender.outstanding_amount * 100 / lender.platform_outstanding).toFixed(2)}%` : '-'}</td><td><div class="grade-list">{#each lender.quality_codes as quality, i (`${quality.code}-${i}`)}<span class="grade">{quality.code === null ? 'Tidak diketahui' : `Kol ${quality.code}`}<small>{lender.borrower_count ? `${(quality.borrower_count * 100 / lender.borrower_count).toFixed(2)}% borrower · ${quality.borrower_count.toLocaleString('id-ID')} borrower · ` : ''}{quality.outstanding_share_percent?.toFixed(2) ?? '0.00'}% outstanding · {quality.loan_count.toLocaleString('id-ID')} pinjaman</small></span>{/each}</div><button class="link-button" onclick={() => showLenderEvidence(lender)}>Lihat bukti</button></td></tr>{/each}
                </tbody></table></div>
              {:else}<p class="empty-inline">{lenderDetailsLoading ? 'Memuat rincian lender…' : lenderDetailsError || 'Rincian lender belum tersedia.'}</p>{/if}
            </div>
          {/each}
          {#if lenderCoverage.missing_lender_rows || lenderCoverage.missing_outstanding_rows}<p class="dashboard-note">Cakupan: {lenderCoverage.missing_lender_rows.toLocaleString('id-ID')} baris tanpa lender · outstanding tanpa lender {money(lenderCoverage.unassigned_outstanding)} · {lenderCoverage.missing_outstanding_rows.toLocaleString('id-ID')} baris tanpa outstanding. Baris tanpa lender tidak dibagi ke lender mana pun.</p>{/if}
        {:else}<p class="empty-inline">{dashboardLoading || lenderDetailsLoading ? 'Memuat rincian lender…' : lenderDetailsError || 'Data lender belum tersedia pada posisi ini.'}</p>{/if}
      </section>

      <section class="analysis-section dashboard-card" aria-label="Borrower berdasarkan exposure dan kualitas KOL">
        <div class="dashboard-card-heading"><div><h3>Borrower dengan exposure dan KOL terpilih</h3><p>{borrowerTotal.toLocaleString('id-ID')} borrower {borrowerCriteria.length ? 'memenuhi semua kriteria terpilih' : 'memenuhi minimal satu kriteria'} · data {selectedMonthLabel()}.</p></div></div>
        <div class="borrower-filters web-borrower-filters">
          <label class="borrower-search"><input bind:value={borrowerSearch} onkeydown={(event) => event.key === 'Enter' && applyBorrowerFilters()} placeholder="Cari nama atau NIK" aria-label="Cari borrower berdasarkan nama atau NIK" /></label>
          <div class="borrower-criteria-group">
            <label><input type="checkbox" checked={borrowerCriteria.includes('platforms_gt3')} onchange={(event) => changeBorrowerCriterion('platforms_gt3', event.currentTarget.checked)} />Lebih dari 3 platform</label>
            <label><input type="checkbox" checked={borrowerCriteria.includes('outstanding_gt_100m')} onchange={(event) => changeBorrowerCriterion('outstanding_gt_100m', event.currentTarget.checked)} />Outstanding &gt; Rp100 juta</label>
            <label><input type="checkbox" checked={borrowerCriteria.includes('kol_3_5')} onchange={(event) => changeBorrowerCriterion('kol_3_5', event.currentTarget.checked)} />Memiliki Kol 3-5</label>
            <label><input type="checkbox" checked={borrowerCriteria.includes('quality_different')} onchange={(event) => changeBorrowerCriterion('quality_different', event.currentTarget.checked)} />KOL berbeda</label>
          </div>
          <div class="borrower-filter-actions">
            <button class="secondary" onclick={applyBorrowerFilters}>Cari / filter</button>
            <button class="secondary" onclick={exportBorrowers} disabled={busy}>Ekspor hasil filter</button>
          </div>
        </div>
        {#if borrowers.length}<div class="table-wrap matrix-scroll"><table class="borrower-detail-table"><thead><tr><th>Borrower</th><th class="num">Total outstanding</th><th>Platform dan KOL</th><th>Kriteria terpenuhi</th></tr></thead><tbody>
          {#each borrowers as borrower (borrower.borrower_key)}<tr><td><button class="borrower-name" onclick={() => openEvidence(borrower)}>{borrower.borrower_name || 'Nama tidak tersedia'}</button><small class="borrower-nik">NIK KTP: {borrower.borrower_identity_no ?? 'Tidak tersedia'}</small></td><td class="num"><b>{money(borrower.total_outstanding)}</b></td><td><div class="grade-list">{#each borrower.platforms as item (`${borrower.borrower_key}:${item.platform_name}`)}<span class="grade">{item.platform_name}<small>{item.quality_codes.join(', ') || 'KOL tidak tersedia'}</small></span>{/each}</div></td><td>{#if borrower.criteria_flags.platforms_gt3}<span class="flag">&gt;3 platform</span>{/if}{#if borrower.criteria_flags.outstanding_gt_100m}<span class="flag">&gt;Rp100 jt</span>{/if}{#if borrower.criteria_flags.kol_3_5}<span class="flag">KOL 3-5</span>{/if}{#if borrower.criteria_flags.quality_different}<span class="flag">KOL berbeda</span>{/if}{#if borrower.within_platform_difference}<small class="cell-note">Berbeda dalam platform</small>{/if}{#if borrower.across_platform_difference}<small class="cell-note">Berbeda lintas platform</small>{/if}</td></tr>{/each}
        </tbody></table></div>{:else}<div class="dashboard-empty"><b>{borrowerDetailsLoading ? 'Memuat data borrower…' : borrowerDetailsError || (borrowerMatchedTotal && !borrowerTotal ? 'Tidak ada borrower yang memenuhi kriteria terpilih' : 'Belum ada borrower yang berhasil dicocokkan')}</b><span>{borrowerDetailsLoading ? 'Ringkasan platform sudah tersedia; rincian borrower sedang dihitung.' : borrowerDetailsError ? 'Perbarui dashboard setelah memeriksa cakupan data lokal.' : 'Periksa cakupan dan kelengkapan identitas pada data lokal.'}</span></div>{/if}
        <div class="pagination borrower-pagination"><span>Menampilkan {borrowerTotal ? borrowerOffset + 1 : 0}-{Math.min(borrowerOffset + borrowerPageSize, borrowerTotal)} dari {borrowerTotal.toLocaleString('id-ID')} · identitas tidak tersedia: {missingIdentityRows.toLocaleString('id-ID')} baris</span><div class="borrower-pagination-controls"><label>Baris <select aria-label="Jumlah borrower per halaman" value={String(borrowerPageSize)} onchange={changeBorrowerPageSize}><option value="20">20</option><option value="50">50</option><option value="100">100</option></select></label><button class="secondary" onclick={() => moveBorrowerPage(-1)} disabled={borrowerOffset === 0}>Sebelumnya</button><button class="secondary" onclick={() => moveBorrowerPage(1)} disabled={borrowerOffset + borrowerPageSize >= borrowerTotal}>Berikutnya</button></div></div>
      </section>


    {:else if view === 'submissions'}
      <section class="analysis-section"><div class="section-heading"><div><h2>Submission sesi ini</h2><p>Menghapus submission hanya menghapus data dari sesi, bukan file sumber.</p></div></div>
        <div class="table-wrap"><table><thead><tr><th>File</th><th>Platform</th><th>Periode</th><th class="num">Baris</th><th>Status</th><th>Diimpor</th><th></th></tr></thead><tbody>{#each submissions as item (item.submission_id)}<tr><td>{item.file_name}</td><td>{item.platform_name}</td><td>{item.reporting_period.slice(0,7)}</td><td class="num">{item.accepted_rows.toLocaleString('id-ID')}</td><td>{item.status === 'committed' ? 'Aktif' : 'Digantikan'}</td><td>{new Date(item.created_at).toLocaleString('id-ID')}</td><td><button class="secondary" disabled={busy || item.status !== 'committed'} onclick={() => deleteSubmission(item)}>Hapus</button></td></tr>{/each}</tbody></table></div>
      </section>
    {:else}
      <section class="analysis-section"><div class="section-heading"><div><h2>Privasi dan koneksi</h2><p>Analisis lokal berjalan di perangkat. Tautan SharePoint diakses hanya ketika diminta.</p></div></div><div class="table-wrap"><table><tbody><tr><td>Versi aplikasi</td><td>{appVersion}</td></tr><tr><td>Identitas borrower</td><td>NIK lengkap ditampilkan pada seluruh tampilan dan ekspor yang memuat identitas. Lindungi file ekspor dan akses perangkat karena NIK merupakan data pribadi. Database sesi dilindungi izin file privat dan dihapus saat aplikasi dibuka kembali.</td></tr><tr><td>Pencocokan lintas platform</td><td>Aktif untuk identitas yang valid, menggunakan kunci HMAC sesi.</td></tr><tr><td>Layanan lokal</td><td>{serviceReady ? 'Siap · 127.0.0.1' : 'Belum siap'}</td></tr><tr><td>Sesi</td><td>Database dan staging dibersihkan pada pembukaan aplikasi berikutnya. Ekspor hasil sebelum menutup.</td></tr></tbody></table></div></section>
      <section class="analysis-section"><div class="section-heading"><div><h2>Penyimpanan lokal</h2><p>Direktori data sesi dan ruang yang tersedia pada perangkat.</p></div></div><div class="table-wrap"><table><tbody><tr><td>Direktori</td><td>Direktori data aplikasi pengguna (nama sistem disembunyikan)</td></tr><tr><td>Data sesi</td><td>{storage ? `${(storage.used_bytes / 1024 / 1024).toFixed(1)} MB` : 'Tidak tersedia'}</td></tr><tr><td>Ruang kosong</td><td>{storage ? `${(storage.free_bytes / 1024 / 1024 / 1024).toFixed(2)} GB` : 'Tidak tersedia'}</td></tr></tbody></table></div></section>
    {/if}

    <footer>{#if storage}<span>Penyimpanan sesi lokal · {(storage.used_bytes / 1024 / 1024).toFixed(0)} MB terpakai</span>{/if}<span>Analisis memerlukan pemeriksaan cakupan dan sumber data.</span></footer>
  </main>
</div>

{#if reviewOpen}
  <dialog use:modalDialog class="confirm-modal" aria-labelledby="confirm-title" oncancel={(e) => { e.preventDefault(); if (!busy) reviewOpen = false }}>
    <div class="section-kicker">Konfirmasi impor</div><h2 id="confirm-title">Simpan file terpilih?</h2>
    <p>{selected.size} file terpilih akan diproses ke sesi lokal. Baris beridentitas tidak valid tetap diimpor namun tidak dicocokkan lintas platform; file sumber tidak diubah.</p>
    <ul class="review-list">{#each reviewRows as row (row.path)}<li><strong>{row.file_name}{row.sheet_name ? ` · ${row.sheet_name}` : ''}</strong><span>{candidates.find(item => item.path === row.path)?.platform_name || 'Platform belum diisi'} · {candidates.find(item => item.path === row.path)?.reporting_period || 'Periode belum diisi'} · {row.valid ? `${row.accepted_rows.toLocaleString('id-ID')} baris diterima · ${row.skipped_rows.toLocaleString('id-ID')} dilewati${selected.has(row.path) ? ' · dipilih' : ' · tidak dipilih'}` : 'File tidak valid'} · header baris {row.header_row ?? '-'}</span>{#if candidates.find(item => item.path === row.path)?.replaces_submission_id}<small>Mengganti: {submissions.find(sub => sub.submission_id === candidates.find(item => item.path === row.path)?.replaces_submission_id)?.file_name ?? 'submission tidak ditemukan'}</small>{:else}<small>Bagian baru</small>{/if}{#if row.errors.length}<small>Error file: {row.errors.join('; ')}</small>{/if}{#if row.valid}<details><summary>Periksa pemetaan · {row.unmapped_columns?.length ?? 0} kolom belum dipetakan</summary><small>{row.mapping?.map(item => `${item.field} ← ${item.column || `kolom ${item.index}`}`).join('; ')}</small>{#if row.unmapped_columns?.length}<small>Belum dipetakan: {row.unmapped_columns.join(', ')}</small>{/if}</details>{/if}{#if row.warnings.length}<small>{row.warning_count} catatan{row.warning_count > row.warnings.length ? ` (menampilkan ${row.warnings.length} pertama)` : ''} · {row.warnings.map(warning => `baris ${warning.row}: ${warning.reason}`).join('; ')}</small>{/if}</li>{/each}</ul>
    <div class="confirm-actions"><button class="secondary" onclick={() => reviewOpen = false} disabled={busy}>Kembali</button><button class="secondary" onclick={exportValidationReport} disabled={busy}>Simpan laporan validasi</button><button class="primary" onclick={commitImport} disabled={busy || selected.size === 0}>{busy ? 'Menyimpan…' : `Konfirmasi & impor (${selected.size})`}</button></div>
  </dialog>
{/if}

{#if evidenceBorrower}
  <dialog use:modalDialog class="confirm-modal evidence-modal" aria-labelledby="evidence-title" oncancel={(e) => { e.preventDefault(); evidenceBorrower = null }}>
    <h2 id="evidence-title">Rincian pinjaman borrower</h2><p>{evidenceBorrower.borrower_name || 'Nama tidak tersedia'} · NIK {evidenceBorrower.borrower_identity_no ?? 'Tidak tersedia'} · {evidenceMonth}</p>
    {#if serviceError}<div class="alert" role="alert">{serviceError}</div>{/if}
    <div class="table-wrap"><table><thead><tr><th>Platform / lender</th><th>Pinjaman</th><th>Credit Grade</th><th>Tipe angsuran</th><th class="num">Biaya platform</th><th class="num">Bunga pemberi dana</th><th class="num">Pokok pendanaan</th><th class="num">Tenor</th><th>KOL / DPD</th><th class="num">Outstanding</th><th>Sumber</th></tr></thead><tbody>{#each evidenceItems as item}<tr><td>{item.platform_name}<small>{item.lender_name ?? 'Tidak tersedia'}</small></td><td>{item.loan_id ?? item.contract_no ?? '-'}</td><td>{item.credit_grade ?? '-'}</td><td>{item.installment_type_code ?? '-'}</td><td class="num">{item.platform_fee_amount == null ? '-' : `Rp ${Number(item.platform_fee_amount).toLocaleString('id-ID')}`}</td><td class="num">{item.lender_interest_amount == null ? '-' : `Rp ${Number(item.lender_interest_amount).toLocaleString('id-ID')}`}</td><td class="num">{item.principal_amount == null ? '-' : `Rp ${Number(item.principal_amount).toLocaleString('id-ID')}`}</td><td class="num">{item.tenor_value ?? '-'}</td><td>{item.quality_code ?? '-'} / {item.days_past_due ?? '-'}</td><td class="num">{item.outstanding_amount == null ? 'N/A' : `Rp ${Number(item.outstanding_amount).toLocaleString('id-ID')}`}</td><td>{item.source_file}<small>Baris {item.source_row_no}</small></td></tr>{/each}</tbody></table></div>
    <div class="pagination"><span>{evidenceTotal.toLocaleString('id-ID')} pinjaman</span><div><button class="secondary" disabled={evidenceOffset === 0} onclick={() => evidenceBorrower && showEvidence(evidenceBorrower, Math.max(0, evidenceOffset - 50))}>Sebelumnya</button><button class="secondary" disabled={evidenceOffset + 50 >= evidenceTotal} onclick={() => evidenceBorrower && showEvidence(evidenceBorrower, evidenceOffset + 50)}>Berikutnya</button></div></div><div class="confirm-actions"><button class="secondary" onclick={() => evidenceBorrower = null}>Tutup</button></div>
  </dialog>
{/if}

{#if lenderEvidence}
  <dialog use:modalDialog class="confirm-modal evidence-modal" aria-labelledby="lender-evidence-title" oncancel={(e) => { e.preventDefault(); lenderEvidenceRequest += 1; lenderEvidence = null; lenderEvidenceLoading = false }}>
    <h2 id="lender-evidence-title">Borrower lender · {lenderEvidence.lender.lender_name}</h2><p>{lenderEvidence.lender.platform_name} · periode {dashboardMonth}. NIK ditampilkan lengkap; setiap baris menunjukkan KOL, outstanding, dan asal data.</p>
    {#if lenderEvidenceLoading}<p class="dashboard-run-meta" role="status">Memuat daftar borrower lender…</p>
    {:else if lenderEvidenceError}<div class="alert" role="alert">{lenderEvidenceError}</div>
    {:else}<div class="table-wrap"><table><thead><tr><th>Borrower / NIK</th><th>Pinjaman</th><th>Credit Grade</th><th>Tipe angsuran</th><th class="num">Biaya platform</th><th class="num">Bunga pemberi dana</th><th class="num">Pokok pendanaan</th><th class="num">Tenor</th><th>KOL</th><th class="num">Outstanding</th><th>Sumber</th></tr></thead><tbody>{#each lenderEvidence.items as item (`${item.source_file}:${item.source_row_no}`)}<tr><td>{item.borrower_name ?? 'Nama tidak tersedia'}<small>{item.borrower_identity_no ?? 'NIK tidak tersedia'}</small></td><td>{item.loan_id ?? item.contract_no ?? '-'}</td><td>{item.credit_grade ?? '-'}</td><td>{item.installment_type_code ?? '-'}</td><td class="num">{item.platform_fee_amount == null ? '-' : `Rp ${Number(item.platform_fee_amount).toLocaleString('id-ID')}`}</td><td class="num">{item.lender_interest_amount == null ? '-' : `Rp ${Number(item.lender_interest_amount).toLocaleString('id-ID')}`}</td><td class="num">{item.principal_amount == null ? '-' : `Rp ${Number(item.principal_amount).toLocaleString('id-ID')}`}</td><td class="num">{item.tenor_value ?? '-'}</td><td>{item.quality_code ?? 'Tidak diketahui'}</td><td class="num">{item.outstanding_amount == null ? 'N/A' : `Rp ${Number(item.outstanding_amount).toLocaleString('id-ID')}`}</td><td>{item.source_file}<small>Baris {item.source_row_no}</small></td></tr>{/each}</tbody></table></div>
    <div class="pagination"><span>{lenderEvidence.total.toLocaleString('id-ID')} pinjaman</span><div><button class="secondary" disabled={!lenderEvidence.offset || lenderEvidenceLoading} onclick={() => lenderEvidence && showLenderEvidence(lenderEvidence.lender, lenderEvidence.offset - 50)}>Sebelumnya</button><button class="secondary" disabled={lenderEvidence.offset + 50 >= lenderEvidence.total || lenderEvidenceLoading} onclick={() => lenderEvidence && showLenderEvidence(lenderEvidence.lender, lenderEvidence.offset + 50)}>Berikutnya</button></div></div>{/if}
    <div class="confirm-actions"><button class="secondary" onclick={exportLenderBorrowers} disabled={busy || lenderEvidenceLoading}>Ekspor seluruh borrower lender</button><button class="secondary" onclick={() => { lenderEvidenceRequest += 1; lenderEvidence = null; lenderEvidenceLoading = false }}>Tutup</button></div>
  </dialog>
{/if}

{#if analysisDetail}
  <dialog use:modalDialog class="confirm-modal evidence-modal" aria-labelledby="analysis-detail-title" oncancel={(e) => { e.preventDefault(); analysisDetail = null }}>
    <h2 id="analysis-detail-title">Input analisis</h2><p>Periode {analysisDetail.reporting_period.slice(0,7)} · {analysisDetail.status === 'stale' ? 'Hasil kedaluwarsa karena data berubah' : analysisDetail.status}</p>
    <div class="table-wrap"><table><thead><tr><th>Platform</th><th>File</th><th class="num">Perubahan manual</th><th>SHA-256 file asal</th></tr></thead><tbody>{#each analysisDetail.inputs as input (input.submission_id)}<tr><td>{input.platform_name}</td><td>{input.file_name}</td><td class="num">{input.mutation_seq}</td><td>{input.sha256}</td></tr>{/each}</tbody></table></div>
    <div class="confirm-actions"><button class="secondary" onclick={() => analysisDetail = null}>Tutup</button></div>
  </dialog>
{/if}

{#if mappingItem}
  <dialog use:modalDialog class="confirm-modal evidence-modal" aria-labelledby="mapping-title" oncancel={(e) => { e.preventDefault(); mappingItem = null }}>
    <h2 id="mapping-title">Pemetaan kolom</h2><p>{mappingItem.file_name}{mappingItem.selected_sheet ? ` · ${mappingItem.selected_sheet}` : ''}. Pilih baris header dan pasangan kolom. Satu kolom tidak boleh digunakan untuk beberapa field.</p>
    {#if serviceError}<div class="alert" role="alert">{serviceError}</div>{/if}
    <div class="loan-form"><label>Format angka<select bind:value={mappingFormat.number_locale}><option value="auto">Otomatis</option><option value="id">Indonesia (1.234,56)</option><option value="en">Internasional (1,234.56)</option></select></label>
      {#if mappingItem.file_name.toLowerCase().endsWith('.csv')}<label>Encoding CSV<select bind:value={mappingFormat.csv_encoding} onchange={() => mappingHeaders = []}><option value="auto">Otomatis</option><option value="utf-8-sig">UTF-8</option><option value="cp1252">Windows-1252</option></select></label><label>Pemisah CSV<select bind:value={mappingFormat.csv_delimiter} onchange={() => mappingHeaders = []}><option value="auto">Otomatis</option><option value=",">Koma</option><option value=";">Titik koma</option><option value={'\t'}>Tab</option><option value="|">Pipe</option></select></label>{/if}
    </div>
    <div class="borrower-filters"><label>Baris header <input type="text" inputmode="numeric" bind:value={mappingRow} oninput={() => { mappingHeaders = []; mappingDraft = {} }} aria-label="Nomor baris header" /></label><button class="secondary" onclick={inspectMapping}>Baca header</button></div>
    {#if mappingHeaders.length}<div class="table-wrap"><table><thead><tr><th>Field</th><th>Kolom sumber</th></tr></thead><tbody>{#each Object.entries(mappingFields) as [field, label]}<tr><td>{label}{['lender_name','borrower_identity_no','outstanding_amount'].includes(field) ? ' *' : ''}</td><td><select class="meta-input" bind:value={mappingDraft[field]}><option value="-1">Tidak dipetakan</option>{#each mappingHeaders as header, index}<option value={String(index)}>{index + 1}. {header || '(kosong)'}</option>{/each}</select></td></tr>{/each}</tbody></table></div>{/if}
    <div class="confirm-actions"><button class="secondary" onclick={() => mappingItem = null}>Batal</button><button class="primary" onclick={saveMapping} disabled={!mappingHeaders.length}>Gunakan pemetaan</button></div>
  </dialog>
{/if}
{/if}

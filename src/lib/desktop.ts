import { invoke } from '@tauri-apps/api/core'
import { open, save } from '@tauri-apps/plugin-dialog'

export type Candidate = {
  path: string
  relative_path: string
  file_name: string
  size_bytes: number
  sha256: string | null
  status: 'ready' | 'duplicate' | 'unsupported' | 'skipped' | 'error'
  message: string | null
  period_hint: string | null
  lender_hint: string | null
  reporting_period?: string
  platform_name?: string
  sheets?: string[]
  selected_sheet?: string
  replaces_submission_id?: string
  header_row?: number
  column_mapping?: Record<string, number>
  import_format?: { csv_encoding: string; csv_delimiter: string; number_locale: string }
}

type Bootstrap = { base_url: string; token: string }

let bootstrapPromise: Promise<Bootstrap> | undefined
async function waitForBootstrap(): Promise<Bootstrap> {
  for (let attempt = 0; attempt < 120; attempt++) {
    try {
      return await invoke<Bootstrap>('local_service')
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error)
      if (!message.includes('sedang dimulai')) throw new Error(message)
      await new Promise(resolve => setTimeout(resolve, 250))
    }
  }
  throw new Error('Layanan analisis lokal tidak merespons tepat waktu.')
}

function bootstrap() {
  bootstrapPromise ??= waitForBootstrap().catch(error => {
    bootstrapPromise = undefined
    throw error
  })
  return bootstrapPromise
}

export async function selectImportSource(kind: 'files' | 'folder') {
  const selected = await open({
    multiple: kind === 'files',
    directory: kind === 'folder',
    filters: kind === 'files' ? [{ name: 'Nominatif', extensions: ['csv', 'xlsx'] }] : undefined,
  })
  if (!selected) return []
  return Array.isArray(selected) ? selected : [selected]
}

export async function selectExportDestination(month: string, format: 'dashboard' | 'loans' | 'validation' | 'borrowers' | 'lender-borrowers') {
  const defaultPath = format === 'validation'
    ? `laporan-validasi-${month}.xlsx`
    : format === 'borrowers'
      ? `borrower-terfilter-${month}.xlsx`
      : format === 'lender-borrowers'
        ? `borrower-lender-${month}.xlsx`
        : format === 'loans'
          ? `pinjaman-${month}.xlsx`
          : `nominatif-${month}.xlsx`
  return save({ defaultPath, filters: [{ name: 'Excel', extensions: ['xlsx'] }] })
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const service = await bootstrap()
  const headers = new Headers(init.headers)
  headers.set('X-Session-Token', service.token)
  if (init.body && !headers.has('Content-Type')) headers.set('Content-Type', 'application/json')
  const response = await fetch(`${service.base_url}/api/v1${path}`, { ...init, headers, cache: 'no-store' })
  if (!response.ok) {
    const payload = await response.json().catch(() => null) as { detail?: string | { msg?: string }[] } | null
    const detail = payload?.detail
    throw new Error(typeof detail === 'string' ? detail : Array.isArray(detail) ? detail.map(item => item.msg ?? 'Nilai tidak valid').join(' · ') : `Layanan lokal merespons ${response.status}.`)
  }
  return response.json() as Promise<T>
}

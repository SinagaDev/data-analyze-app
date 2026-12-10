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
function bootstrap() {
  bootstrapPromise ??= invoke<Bootstrap>('local_service')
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

export async function selectExportDestination(month: string, format: 'xlsx' | 'csv' | 'validation' | 'borrowers' | 'lender-borrowers') {
  const extension = format === 'xlsx' ? 'xlsx' : 'csv'
  const defaultPath = format === 'validation'
    ? `laporan-validasi-${month}.csv`
    : format === 'borrowers'
      ? `borrower-terfilter-${month}.csv`
      : format === 'lender-borrowers'
        ? `borrower-lender-${month}.csv`
        : `nominatif-${month}.${extension}`
  return save({ defaultPath, filters: [{ name: extension === 'xlsx' ? 'Excel' : 'CSV', extensions: [extension] }] })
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

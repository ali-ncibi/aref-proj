/** Shared display formatting helpers. */

const numberFormat = new Intl.NumberFormat()

export function formatNumber(value: number): string {
  return numberFormat.format(value)
}

export function formatMoney(value: number | null | undefined): string {
  if (value === null || value === undefined) return '—'
  if (value > 0 && value < 0.01) return '<$0.01'
  return `$${value.toFixed(2)}`
}

export function formatBytes(value: number | null | undefined): string {
  if (!value) return '0 MB'
  const mb = value / (1024 * 1024)
  return mb >= 1024 ? `${(mb / 1024).toFixed(1)} GB` : `${Math.round(mb)} MB`
}

export function formatDate(
  value: string | null | undefined,
  options?: Intl.DateTimeFormatOptions,
  fallback = '—',
): string {
  if (!value) return fallback
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return fallback
  return options ? date.toLocaleString(undefined, options) : date.toLocaleString()
}

export function formatElapsed(seconds: number): string {
  if (seconds < 60) return `${seconds} s`
  const minutes = Math.floor(seconds / 60)
  if (minutes < 60) return `${minutes} min`
  return `${Math.floor(minutes / 60)} h ${minutes % 60} min`
}

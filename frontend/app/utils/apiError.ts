import type { FetchError } from 'ofetch'

export function apiErrorMessage(error: unknown, fallback: string): string {
  const detail = (error as FetchError | undefined)?.data?.detail as
    | string
    | { message?: string; code?: string }
    | undefined
  if (typeof detail === 'string' && detail.trim()) return detail
  if (detail && typeof detail === 'object' && detail.message) return detail.message
  return fallback
}

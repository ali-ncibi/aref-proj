/** Shared badge colors for domain status values. */

export type BadgeColor = 'success' | 'warning' | 'error' | 'info' | 'neutral'

export function agentStatusColor(status?: string | null): BadgeColor {
  if (status === 'published') return 'success'
  if (status === 'archived') return 'neutral'
  return 'warning'
}

export function documentStatusColor(status?: string | null): BadgeColor {
  if (status === 'ready') return 'success'
  if (status === 'failed') return 'error'
  return 'warning'
}

export function evalStatusColor(status?: string | null): BadgeColor {
  if (status === 'completed') return 'success'
  if (status === 'running') return 'info'
  if (status === 'stopped') return 'warning'
  return 'error'
}

export function connectorStatusColor(row: {
  has_credentials: boolean
  enabled: boolean
  last_error?: string | null
}): BadgeColor {
  if (!row.has_credentials || !row.enabled) return 'neutral'
  if (row.last_error) return 'error'
  return 'success'
}

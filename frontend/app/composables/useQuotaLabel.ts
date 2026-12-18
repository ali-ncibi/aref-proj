import type { QuotaSnapshot } from './useChatStream'

/** The quota badge text used by chat and the admin playground. */
export function formatQuotaLabel(quota: QuotaSnapshot | null | undefined): string {
  if (!quota) return ''
  const parts: string[] = []
  if (quota.messages_limit) {
    parts.push(`${quota.messages_used_today ?? 0}/${quota.messages_limit} messages today`)
  }
  if (quota.tokens_limit) {
    parts.push(`${quota.tokens_used_this_month ?? 0}/${quota.tokens_limit} tokens this month`)
  }
  return parts.join(' · ')
}

function ratio(used: number | null | undefined, limit: number | null | undefined): number {
  if (!limit || !used) return 0
  return used / limit
}

type UsageLevel = 'ok' | 'near' | 'full'

function levelOf(values: number[]): UsageLevel {
  const top = Math.max(0, ...values)
  if (top >= 1) return 'full'
  if (top >= 0.8) return 'near'
  return 'ok'
}

function highest(quota: QuotaSnapshot | null | undefined) {
  if (!quota) return { level: 'none' as const, kind: '', percent: 0 }
  const rows = [
    { kind: 'daily message', value: ratio(quota.messages_used_today, quota.messages_limit) },
    { kind: 'monthly token', value: ratio(quota.tokens_used_this_month, quota.tokens_limit) },
  ].sort((a, b) => b.value - a.value)
  const top = rows[0]!
  const level = levelOf([top.value])
  if (level === 'full') return { level, kind: top.kind, percent: 100 }
  if (level === 'near') {
    return { level, kind: top.kind, percent: Math.floor(top.value * 100) }
  }
  return { level: 'ok' as const, kind: '', percent: 0 }
}

/** 'full' at the limit, 'near' from 80%, 'ok' below that, 'none' without limits. */
export function quotaLevel(
  quota: QuotaSnapshot | null | undefined,
): 'none' | 'ok' | 'near' | 'full' {
  return highest(quota).level
}

export function quotaWarning(quota: QuotaSnapshot | null | undefined): string {
  const { level, kind, percent } = highest(quota)
  if (level === 'full') return `You reached the ${kind} limit for this agent.`
  if (level === 'near') return `You used ${percent}% of the ${kind} limit for this agent.`
  return ''
}

/** Usage of one agent shown before a chat starts, e.g. "40 of 50 messages today". */
export function agentUsageLabel(
  used: { messages: number; tokens: number },
  limit: { messages: number | null; tokens: number | null },
): string {
  const parts: string[] = []
  if (limit.messages) parts.push(`${used.messages} of ${limit.messages} messages today`)
  if (limit.tokens) parts.push(`${used.tokens} of ${limit.tokens} tokens this month`)
  return parts.join(' · ')
}

export function agentUsageLevel(
  used: { messages: number; tokens: number },
  limit: { messages: number | null; tokens: number | null },
): UsageLevel {
  return levelOf([ratio(used.messages, limit.messages), ratio(used.tokens, limit.tokens)])
}

/** The full bar in percent, capped at 100. */
export function agentUsagePercent(
  used: { messages: number; tokens: number },
  limit: { messages: number | null; tokens: number | null },
): number {
  const top = Math.max(ratio(used.messages, limit.messages), ratio(used.tokens, limit.tokens))
  return Math.min(100, Math.round(top * 100))
}

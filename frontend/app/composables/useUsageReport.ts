import type { components } from '~/types/api'

type AgentOut = components['schemas']['AgentOut']
type UsageSummary = components['schemas']['UsageSummary']
type ConversationPage = components['schemas']['AdminConversationPage']
type Conversation = components['schemas']['AdminConversationOut']

type UserRow = {
  user_id: string | null
  email: string
  runs: number
  total_tokens: number
  cost_usd: number | null
}

/**
 * Usage data for the Overview page.
 * Pass `includeEvaluations` to make the flag follow a switch on the page.
 */
export function useUsageReport(options: {
  includeEvaluations?: Ref<boolean>
  conversationLimit?: number
} = {}) {
  const api = useApi()

  const loading = ref(true)
  const agents = ref<AgentOut[]>([])
  const agentId = ref('all')
  const days = ref(30)
  const includeEvaluations = options.includeEvaluations ?? ref(false)
  const conversationLimit = options.conversationLimit ?? 5
  const usage = ref<UsageSummary | null>(null)
  const conversations = ref<Conversation[]>([])
  const conversationTotal = ref(0)
  const startedTotal = ref(0)

  const numberFormat = new Intl.NumberFormat()

  function nf(value: number) {
    return numberFormat.format(value)
  }

  function isoDate(value: Date) {
    return value.toLocaleDateString('en-CA')
  }

  const agentItems = computed(() => [
    { label: 'All agents', value: 'all' },
    ...agents.value
      .filter((agent) => !agent.private_conversations)
      .map((agent) => ({ label: agent.name, value: agent.id })),
  ])

  const since = computed(() => {
    const date = new Date()
    date.setHours(0, 0, 0, 0)
    date.setDate(date.getDate() - (days.value - 1))
    return date
  })

  const rangeLabel = computed(() => {
    const start = since.value.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
    const end = new Date().toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
    return `${start} – ${end}`
  })

  const runs = computed(() => usage.value?.total_runs ?? 0)
  const tokens = computed(() => usage.value?.total_tokens ?? 0)
  const cost = computed(() => usage.value?.total_cost_usd ?? null)
  const perChat = computed(() =>
    startedTotal.value ? (runs.value / startedTotal.value).toFixed(1) : '—',
  )

  const series = computed(() => {
    const counts = new Map(
      (usage.value?.buckets ?? []).map((bucket) => [bucket.period, bucket.runs]),
    )
    const out: { label: string; runs: number }[] = []
    const day = new Date(since.value)
    const today = new Date()
    today.setHours(0, 0, 0, 0)
    while (day <= today) {
      out.push({
        label: day.toLocaleDateString(undefined, { month: 'short', day: 'numeric' }),
        runs: counts.get(isoDate(day)) ?? 0,
      })
      day.setDate(day.getDate() + 1)
    }
    return out
  })

  const agentRows = computed(() => {
    const rows = (usage.value?.by_agent ?? [])
      .map((row) => ({
        name:
          agents.value.find((agent) => agent.id === String(row.agent_id))?.name || 'Unknown agent',
        runs: Number(row.runs ?? 0),
        tokens: Number(row.total_tokens ?? 0),
        cost: row.cost_usd === null || row.cost_usd === undefined ? null : Number(row.cost_usd),
      }))
      .filter((row) => row.runs > 0)
    return rows.sort((a, b) => b.runs - a.runs)
  })

  const userRows = computed(() => {
    const rows = (usage.value?.by_user ?? []) as unknown as UserRow[]
    return rows.slice(0, 10).map((row) => ({
      email: row.email || '',
      runs: Number(row.runs ?? 0),
      tokens: Number(row.total_tokens ?? 0),
      cost: row.cost_usd === null || row.cost_usd === undefined ? null : Number(row.cost_usd),
    }))
  })

  function money(value: number | null) {
    if (value === null) return '—'
    if (value > 0 && value < 0.01) return '<$0.01'
    return `$${value.toFixed(2)}`
  }

  async function load() {
    loading.value = true
    try {
      const usageParams = new URLSearchParams({ days: String(days.value) })
      // Conversations leave evaluation runs out, so messages must follow.
      if (!includeEvaluations.value) usageParams.set('exclude_evaluations', 'true')
      const conversationParams = new URLSearchParams({
        limit: String(conversationLimit),
        since: isoDate(since.value),
      })
      if (agentId.value !== 'all') {
        usageParams.set('agent_id', agentId.value)
        conversationParams.set('agent_id', agentId.value)
      }
      const [summary, page] = await Promise.all([
        api<UsageSummary>(`/admin/usage?${usageParams}`),
        api<ConversationPage>(`/admin/conversations?${conversationParams}`),
      ])
      usage.value = summary
      conversations.value = page.items ?? []
      conversationTotal.value = page.total_including_private ?? page.total ?? 0
      startedTotal.value = page.total_with_messages ?? conversationTotal.value
    } catch {
      usage.value = null
      conversations.value = []
      conversationTotal.value = 0
      startedTotal.value = 0
    } finally {
      loading.value = false
    }
  }

  onMounted(async () => {
    try {
      agents.value = await api<AgentOut[]>('/admin/agents')
    } catch {
      agents.value = []
    }
    await load()
  })

  watch([agentId, days, includeEvaluations], load)

  return {
    loading,
    agents,
    agentId,
    days,
    includeEvaluations,
    usage,
    conversations,
    conversationTotal,
    startedTotal,
    since,
    rangeLabel,
    agentItems,
    runs,
    tokens,
    cost,
    perChat,
    series,
    agentRows,
    userRows,
    nf,
    money,
    load,
  }
}

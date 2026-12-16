<script setup lang="ts">
import { useCitationMarkdown } from '~/composables/useCitationMarkdown'
import type { QuotaSnapshot } from '~/composables/useChatStream'
import { formatQuotaLabel } from '~/composables/useQuotaLabel'
import type { components } from '~/types/api'

type AgentDetail = components['schemas']['AgentDetail']
type AgentToolOut = components['schemas']['AgentToolOut']
type KbScope = components['schemas']['KbScope']
type KnowledgeBaseOut = components['schemas']['KnowledgeBaseOut']
type CategoryOut = components['schemas']['CategoryOut']
type PlaygroundResult = components['schemas']['PlaygroundResult']
type ToolCatalog = components['schemas']['ToolCatalog']
type RunOut = components['schemas']['RunOut']
type AgentVersion = components['schemas']['AgentVersionOut']
type ApiKeyOut = components['schemas']['ApiKeyOut']
type ApiKeyCreated = components['schemas']['ApiKeyCreated']

definePageMeta({ middleware: 'admin', layout: 'admin' })

const route = useRoute()
const api = useApi()
const toast = useToast()
// The same defaults a new version gets from the API; both read the root .env.
const defaults = useRuntimeConfig().public.agentDefaults
const agentId = String(route.params.id)

const detail = ref<AgentDetail | null>(null)
const kbs = ref<KnowledgeBaseOut[]>([])
const categories = ref<Record<string, CategoryOut[]>>({})
const runs = ref<RunOut[]>([])
const loading = ref(true)
const notFound = ref(false)
const loadError = ref('')
const saving = ref(false)
const publishing = ref(false)
const privateConversations = ref(false)
const privacyBusy = ref(false)
const tab = ref('prompt')

const form = reactive({
  name: '',
  description: '',
  prompt: '',
  model: '',
  temperature: String(defaults.temperature),
  max_tokens: String(defaults.maxTokens),
  step_cap: String(defaults.stepCap),
})
const builtinSelection = ref<Record<string, boolean>>({})
const kbSearch = computed({
  get: () => builtinSelection.value.search_knowledge_base ?? false,
  set: (value: boolean) => {
    builtinSelection.value.search_knowledge_base = value
  },
})
const catalog = ref<ToolCatalog>({ builtin: [], servers: [] })
const mcpSelection = ref<Record<string, string[]>>({})
const scopes = ref<KbScope[]>([])

const deleteModal = reactive({ open: false })
const deleting = ref(false)

const playgroundInput = ref('')
const playgroundResult = ref<PlaygroundResult | null>(null)
const playgroundError = ref('')
const playgroundQuota = ref<QuotaSnapshot | null>(null)
const playgroundBusy = ref(false)
const compareLeftId = ref('')
const compareRightId = ref('')
const restoring = ref(false)

const apiKeys = ref<ApiKeyOut[]>([])
const keysLoading = ref(false)
const keysLoaded = ref(false)
const createdKey = ref<ApiKeyCreated | null>(null)
const keySecretOpen = ref(false)
const copiedField = ref('')
const keyModal = reactive({
  open: false,
  mode: 'create' as 'create' | 'edit',
  keyId: '',
  name: '',
  origins: '',
  rate: '30',
  daily: '',
  monthly: '',
  expires: '',
})
const keySaving = ref(false)
const keyDelete = reactive({ open: false, key: null as ApiKeyOut | null })
const keyDeleting = ref(false)
const keyToggling = ref('')
const keyRotate = reactive({ open: false, key: null as ApiKeyOut | null, overlap: '1440' })
const keyRotating = ref(false)
const overlapOptions = [
  { label: '1 hour', value: '60' },
  { label: '24 hours', value: '1440' },
  { label: '7 days', value: '10080' },
  { label: '30 days', value: '43200' },
]
const restoreModal = reactive({
  open: false,
  version: null as AgentVersion | null,
  publish: false,
})

// Same citation rendering as chat: [n] markers link to the numbered sources.
const {
  rendered: playgroundAnswer,
  citationNumber: playgroundCitationNumber,
  citationAnchor: playgroundCitationAnchor,
} = useCitationMarkdown(
  () => playgroundResult.value?.answer ?? '',
  () => playgroundResult.value?.citations,
)

const playgroundQuotaLabel = computed(() => formatQuotaLabel(playgroundQuota.value))

function formatDate(value: string) {
  return new Date(value).toLocaleString()
}

function appOrigin() {
  return typeof window !== 'undefined' ? window.location.origin : ''
}

function embedSnippet(key: string) {
  return `<script src="${appOrigin()}/embed.js" data-key="${key}" defer><\/script>`
}

function curlSnippet(key: string) {
  return `curl ${appOrigin()}/api/public/v1/chat \\\n  -H "Authorization: Bearer ${key}" \\\n  -H "Content-Type: application/json" \\\n  -d '{"message":"Hello"}'`
}

async function copyText(value: string, field: string) {
  try {
    await navigator.clipboard.writeText(value)
    copiedField.value = field
    setTimeout(() => {
      if (copiedField.value === field) copiedField.value = ''
    }, 1600)
    toast.add({ title: 'Copied', color: 'success' })
  } catch {
    toast.add({ title: 'Could not copy. Select the text and copy it by hand.', color: 'error' })
  }
}

function keyExpired(key: ApiKeyOut) {
  return Boolean(key.expires_at && new Date(key.expires_at).getTime() <= Date.now())
}

function keyStatus(key: ApiKeyOut) {
  if (!key.is_active) return 'disabled'
  if (keyExpired(key)) return 'expired'
  return 'active'
}

function keyStatusColor(key: ApiKeyOut): 'success' | 'neutral' | 'error' {
  const status = keyStatus(key)
  if (status === 'active') return 'success'
  if (status === 'expired') return 'error'
  return 'neutral'
}

function originsLabel(key: ApiKeyOut) {
  const origins = key.allowed_origins ?? []
  return origins.length ? origins.join(', ') : 'Any website'
}

function previousKeyLabel(key: ApiKeyOut) {
  if (!key.is_active || !key.previous_prefix || !key.previous_key_expires_at) return ''
  if (new Date(key.previous_key_expires_at).getTime() <= Date.now()) return ''
  return `Old key ${key.previous_prefix}… works until ${formatDate(key.previous_key_expires_at)}`
}

function localDateTime(value: string | null | undefined) {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  const pad = (part: number) => String(part).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`
}

function parsedOrigins(value: string) {
  return value
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean)
}

function optionalLimit(value: string | number) {
  const text = String(value).trim()
  return text === '' ? null : Number(text)
}

function errorText(err: unknown, fallback: string) {
  return (err as { data?: { detail?: { message?: string } } }).data?.detail?.message || fallback
}

async function loadApiKeys() {
  keysLoading.value = true
  try {
    apiKeys.value = await api<ApiKeyOut[]>(`/admin/agents/${agentId}/api-keys`)
    keysLoaded.value = true
  } catch {
    toast.add({ title: 'Could not load API keys', color: 'error' })
  } finally {
    keysLoading.value = false
  }
}

function openCreateKey() {
  keyModal.mode = 'create'
  keyModal.keyId = ''
  keyModal.name = ''
  keyModal.origins = ''
  keyModal.rate = '30'
  keyModal.daily = ''
  keyModal.monthly = ''
  keyModal.expires = ''
  keyModal.open = true
}

function openEditKey(key: ApiKeyOut) {
  keyModal.mode = 'edit'
  keyModal.keyId = key.id
  keyModal.name = key.name
  keyModal.origins = (key.allowed_origins ?? []).join('\n')
  keyModal.rate = String(key.rate_limit_per_minute)
  keyModal.daily = key.daily_message_limit === null ? '' : String(key.daily_message_limit)
  keyModal.monthly =
    key.monthly_token_limit === null ? '' : String(key.monthly_token_limit)
  keyModal.expires = localDateTime(key.expires_at)
  keyModal.open = true
}

async function saveKey() {
  if (!keyModal.name.trim() || keySaving.value) return
  const rate = Number(keyModal.rate)
  if (!Number.isFinite(rate) || rate < 1) {
    toast.add({ title: 'Rate limit must be 1 or more.', color: 'error' })
    return
  }
  const daily = optionalLimit(keyModal.daily)
  const monthly = optionalLimit(keyModal.monthly)
  if ((daily !== null && (!Number.isFinite(daily) || daily < 0)) ||
      (monthly !== null && (!Number.isFinite(monthly) || monthly < 0))) {
    toast.add({ title: 'Quota limits must be 0 or more, or empty.', color: 'error' })
    return
  }
  const expiresAt = keyModal.expires ? new Date(keyModal.expires).toISOString() : null
  const body = {
    name: keyModal.name.trim(),
    allowed_origins: parsedOrigins(keyModal.origins),
    rate_limit_per_minute: rate,
    daily_message_limit: daily,
    monthly_token_limit: monthly,
    expires_at: expiresAt,
  }
  keySaving.value = true
  try {
    if (keyModal.mode === 'create') {
      const result = await api<ApiKeyCreated>(`/admin/agents/${agentId}/api-keys`, {
        method: 'POST',
        body,
      })
      keyModal.open = false
      await loadApiKeys()
      createdKey.value = result
      keySecretOpen.value = true
    } else {
      await api(`/admin/agents/${agentId}/api-keys/${keyModal.keyId}`, {
        method: 'PATCH',
        body,
      })
      keyModal.open = false
      await loadApiKeys()
      toast.add({ title: 'Key saved', color: 'success' })
    }
  } catch (err: unknown) {
    toast.add({
      title: errorText(err, 'Could not save the API key'),
      color: 'error',
    })
  } finally {
    keySaving.value = false
  }
}

async function toggleKey(key: ApiKeyOut) {
  keyToggling.value = key.id
  try {
    await api(`/admin/agents/${agentId}/api-keys/${key.id}`, {
      method: 'PATCH',
      body: { is_active: !key.is_active },
    })
    await loadApiKeys()
    toast.add({
      title: key.is_active ? 'Key disabled' : 'Key enabled',
      color: 'success',
    })
  } catch (err: unknown) {
    toast.add({ title: errorText(err, 'Could not change the key'), color: 'error' })
  } finally {
    keyToggling.value = ''
  }
}

function openRotateKey(key: ApiKeyOut) {
  keyRotate.key = key
  keyRotate.overlap = '1440'
  keyRotate.open = true
}

async function rotateKey() {
  const key = keyRotate.key
  if (!key || keyRotating.value) return
  keyRotating.value = true
  try {
    const result = await api<ApiKeyCreated>(
      `/admin/agents/${agentId}/api-keys/${key.id}/rotate`,
      { method: 'POST', body: { overlap_minutes: Number(keyRotate.overlap) } },
    )
    keyRotate.open = false
    keyRotate.key = null
    await loadApiKeys()
    createdKey.value = result
    keySecretOpen.value = true
    toast.add({ title: 'Key rotated', color: 'success' })
  } catch (err: unknown) {
    toast.add({ title: errorText(err, 'Could not rotate the key'), color: 'error' })
  } finally {
    keyRotating.value = false
  }
}

async function removeKey() {
  const key = keyDelete.key
  if (!key || keyDeleting.value) return
  keyDeleting.value = true
  try {
    await api(`/admin/agents/${agentId}/api-keys/${key.id}`, { method: 'DELETE' })
    keyDelete.open = false
    keyDelete.key = null
    await loadApiKeys()
    toast.add({ title: 'Key deleted', color: 'success' })
  } catch (err: unknown) {
    toast.add({ title: errorText(err, 'Could not delete the key'), color: 'error' })
  } finally {
    keyDeleting.value = false
  }
}

function versionKind(version: AgentVersion) {
  if (version.id === detail.value?.draft_version_id) return 'current draft'
  if (version.id === detail.value?.published_version_id) return 'live'
  if (version.published_at) return 'published'
  return 'draft'
}

const versionItems = computed(() =>
  (detail.value?.versions ?? []).map((version) => ({
    label: `v${version.version} · ${versionKind(version)}`,
    value: version.id,
  })),
)

function findVersion(id: string) {
  return detail.value?.versions?.find((version) => version.id === id) ?? null
}

const compareLeft = computed(() => findVersion(compareLeftId.value))
const compareRight = computed(() => findVersion(compareRightId.value))

function scopeLabel(scope: KbScope) {
  const kb = kbs.value.find((item) => item.id === scope.knowledge_base_id)
  if (!scope.category_id) return kb?.name ?? scope.knowledge_base_id
  const category = (categories.value[scope.knowledge_base_id] ?? []).find(
    (item) => item.id === scope.category_id,
  )
  return `${kb?.name ?? scope.knowledge_base_id} · ${category?.name ?? 'category'}`
}

function toolLabel(tool: AgentToolOut) {
  if (tool.kind !== 'mcp') return tool.name
  const serverId = String((tool.config as Record<string, unknown>)?.server_id ?? '')
  const server = (catalog.value.servers ?? []).find((item) => item.id === serverId)
  return `${tool.name} (${server ? `MCP: ${server.name}` : 'MCP'})`
}

function sortedList(values: string[]) {
  return [...values].sort()
}

function sameList(left: string[], right: string[]) {
  return left.length === right.length && left.every((value, index) => value === right[index])
}

interface DiffLine {
  text: string
  kind: 'same' | 'left' | 'right'
}

function diffPrompts(
  leftText: string,
  rightText: string,
): { left: DiffLine[]; right: DiffLine[] } {
  const left = leftText.split('\n')
  const right = rightText.split('\n')
  if (leftText === rightText) {
    const lines = left.map((text) => ({ text, kind: 'same' as const }))
    return { left: lines, right: lines }
  }
  const width = right.length + 1
  const table = Array.from({ length: left.length + 1 }, () =>
    new Array<number>(width).fill(0),
  )
  for (let i = 1; i <= left.length; i += 1) {
    for (let j = 1; j <= right.length; j += 1) {
      table[i]![j]! =
        left[i - 1] === right[j - 1]
          ? table[i - 1]![j - 1]! + 1
          : Math.max(table[i - 1]![j]!, table[i]![j - 1]!)
    }
  }
  const ops: DiffLine[] = []
  let i = left.length
  let j = right.length
  while (i > 0 || j > 0) {
    if (i > 0 && j > 0 && left[i - 1] === right[j - 1]) {
      ops.push({ text: left[i - 1]!, kind: 'same' })
      i -= 1
      j -= 1
    } else if (j > 0 && (i === 0 || table[i]![j - 1]! >= table[i - 1]![j]!)) {
      ops.push({ text: right[j - 1]!, kind: 'right' })
      j -= 1
    } else {
      ops.push({ text: left[i - 1]!, kind: 'left' })
      i -= 1
    }
  }
  ops.reverse()
  const leftLines: DiffLine[] = []
  const rightLines: DiffLine[] = []
  for (const op of ops) {
    if (op.kind === 'left') leftLines.push(op)
    else if (op.kind === 'right') rightLines.push(op)
    else {
      leftLines.push(op)
      rightLines.push(op)
    }
  }
  return { left: leftLines, right: rightLines }
}

const comparison = computed(() => {
  const left = compareLeft.value
  const right = compareRight.value
  if (!left || !right) return null
  const leftTools = sortedList((left.tools ?? []).map(toolLabel))
  const rightTools = sortedList((right.tools ?? []).map(toolLabel))
  const leftScopes = sortedList((left.knowledge_bases ?? []).map(scopeLabel))
  const rightScopes = sortedList((right.knowledge_bases ?? []).map(scopeLabel))
  const rows = [
    {
      label: 'Model',
      left: left.model || 'Default model',
      right: right.model || 'Default model',
      changed: left.model !== right.model,
    },
    {
      label: 'Temperature',
      left: String(left.temperature),
      right: String(right.temperature),
      changed: left.temperature !== right.temperature,
    },
    {
      label: 'Max output tokens',
      left: String(left.max_tokens),
      right: String(right.max_tokens),
      changed: left.max_tokens !== right.max_tokens,
    },
    {
      label: 'Step cap',
      left: String(left.step_cap),
      right: String(right.step_cap),
      changed: left.step_cap !== right.step_cap,
    },
    {
      label: 'Tools',
      left: leftTools.join(', ') || 'None',
      right: rightTools.join(', ') || 'None',
      changed: !sameList(leftTools, rightTools),
    },
    {
      label: 'Knowledge',
      left: leftScopes.join(', ') || 'None',
      right: rightScopes.join(', ') || 'None',
      changed: !sameList(leftScopes, rightScopes),
    },
  ]
  const promptChanged = left.prompt !== right.prompt
  return {
    left,
    right,
    rows,
    promptChanged,
    prompt: diffPrompts(left.prompt, right.prompt),
    changedCount: rows.filter((row) => row.changed).length + (promptChanged ? 1 : 0),
  }
})

function askRestore(version: AgentVersion, publish: boolean) {
  restoreModal.version = version
  restoreModal.publish = publish
  restoreModal.open = true
}

async function confirmRestore() {
  const version = restoreModal.version
  if (!version || restoring.value) return
  const publish = restoreModal.publish
  restoring.value = true
  try {
    await api<AgentDetail>(`/admin/agents/${agentId}/versions/${version.id}/restore`, {
      method: 'POST',
      body: { publish },
    })
    restoreModal.open = false
    await load()
    toast.add({
      title: publish
        ? `Rolled back to v${version.version}`
        : `v${version.version} restored to the draft`,
      color: 'success',
    })
  } catch (err: unknown) {
    const message = (err as { data?: { detail?: { message?: string } } }).data?.detail
      ?.message
    toast.add({ title: message || 'Could not restore the version', color: 'error' })
  } finally {
    restoring.value = false
  }
}

function statusColor(status?: string): 'success' | 'neutral' | 'warning' {
  if (status === 'published') return 'success'
  if (status === 'archived') return 'neutral'
  return 'warning'
}

const tabs = [
  {
    label: 'Prompt',
    value: 'prompt',
    icon: 'i-lucide-message-square-text',
    description: "Set the agent's name, description and system prompt.",
  },
  {
    label: 'Model',
    value: 'model',
    icon: 'i-lucide-cpu',
    description: 'Pick the model and set how each run behaves.',
  },
  {
    label: 'Tools',
    value: 'tools',
    icon: 'i-lucide-wrench',
    description: 'Choose the tools the agent can use.',
  },
  {
    label: 'Knowledge',
    value: 'knowledge',
    icon: 'i-lucide-book-open',
    description: 'Attach the knowledge bases and categories the agent can search.',
  },
  {
    label: 'Access',
    value: 'access',
    icon: 'i-lucide-key-round',
    description: 'Choose which users and groups can use this agent.',
  },
  {
    label: 'Public API',
    value: 'public',
    icon: 'i-lucide-code-2',
    description: 'Create keys for websites and software. Set origins, rate limits and quotas.',
  },
  {
    label: 'Versions',
    value: 'versions',
    icon: 'i-lucide-history',
    description: 'Review the draft and the published versions.',
  },
  {
    label: 'Playground',
    value: 'playground',
    icon: 'i-lucide-flask-conical',
    description: 'Send a test message to the current draft.',
  },
]
const currentTab = computed(() => tabs.find((item) => item.value === tab.value) ?? tabs[0]!)

async function load() {
  notFound.value = false
  loadError.value = ''
  let data: AgentDetail
  try {
    data = await api<AgentDetail>(`/admin/agents/${agentId}`)
  } catch (err: unknown) {
    detail.value = null
    const status =
      (err as { statusCode?: number; status?: number; response?: { status?: number } })
        .statusCode ??
      (err as { status?: number }).status ??
      (err as { response?: { status?: number } }).response?.status
    if (status === 404) notFound.value = true
    else loadError.value = 'Try again in a moment.'
    return
  }
  detail.value = data
  privateConversations.value = data.private_conversations
  form.name = data.name
  form.description = data.description
  form.prompt = data.prompt
  form.model = data.model
  form.temperature = String(data.temperature)
  form.max_tokens = String(data.max_tokens)
  form.step_cap = String(data.step_cap)
  scopes.value = [...(data.knowledge_bases ?? [])]

  const tools = data.tools ?? []
  const selection: Record<string, string[]> = {}
  for (const tool of tools) {
    const serverId = String((tool.config as Record<string, unknown>)?.server_id ?? '')
    if (tool.kind !== 'mcp' || !serverId) continue
    selection[serverId] = [...(selection[serverId] ?? []), tool.name]
  }
  mcpSelection.value = selection
  builtinSelection.value = Object.fromEntries(
    tools
      .filter((tool) => tool.kind === 'builtin')
      .map((tool) => [tool.name, true]),
  )

  const versions = data.versions ?? []
  if (!versions.some((version) => version.id === compareLeftId.value)) {
    compareLeftId.value = data.draft_version_id ?? versions[0]?.id ?? ''
  }
  if (!versions.some((version) => version.id === compareRightId.value)) {
    const otherPublished = versions.find(
      (version) =>
        version.published_at &&
        version.id !== compareLeftId.value &&
        version.id !== data.draft_version_id,
    )
    const other = versions.find((version) => version.id !== compareLeftId.value)
    compareRightId.value = (otherPublished ?? other)?.id ?? compareLeftId.value
  }

  runs.value = await api<RunOut[]>(`/admin/agents/${agentId}/runs`)
  keysLoaded.value = false
  apiKeys.value = []
  if (tab.value === 'public') await loadApiKeys()
}

watch(tab, (value) => {
  if (value === 'public' && detail.value && !keysLoaded.value && !keysLoading.value) {
    loadApiKeys()
  }
})

async function setPrivacy(value: boolean) {
  privacyBusy.value = true
  try {
    const data = await api<AgentDetail>(`/admin/agents/${agentId}`, {
      method: 'PATCH',
      body: { private_conversations: value },
    })
    privateConversations.value = data.private_conversations
    toast.add({
      title: value ? 'Conversations are now private' : 'Admins can read conversations',
      color: 'success',
    })
  } catch {
    toast.add({ title: 'Could not change the privacy setting', color: 'error' })
  } finally {
    privacyBusy.value = false
  }
}

async function loadCatalog() {
  catalog.value = await api<ToolCatalog>('/admin/tools')
}

function mcpChecked(serverId: string, name: string): boolean {
  return (mcpSelection.value[serverId] ?? []).includes(name)
}

function toggleMcp(serverId: string, name: string, checked: boolean) {
  const current = mcpSelection.value[serverId] ?? []
  mcpSelection.value[serverId] = checked
    ? [...new Set([...current, name])]
    : current.filter((item) => item !== name)
}

const hasMcpTools = computed(() =>
  (catalog.value.servers ?? []).some((server) =>
    (server.tools ?? []).some((tool) => tool.enabled),
  ),
)

async function loadKnowledge() {
  kbs.value = await api<KnowledgeBaseOut[]>('/admin/knowledge-bases')
  for (const kb of kbs.value) {
    categories.value[kb.id] = await api<CategoryOut[]>(
      `/admin/knowledge-bases/${kb.id}/categories`,
    )
  }
}

function toolsPayload(): AgentToolOut[] {
  const tools: AgentToolOut[] = []
  for (const [name, enabled] of Object.entries(builtinSelection.value)) {
    if (enabled) tools.push({ name, kind: 'builtin', config: {} })
  }
  for (const [serverId, names] of Object.entries(mcpSelection.value)) {
    for (const name of names) {
      tools.push({ name, kind: 'mcp', config: { server_id: serverId } })
    }
  }
  return tools
}

async function save() {
  saving.value = true
  try {
    await api(`/admin/agents/${agentId}`, {
      method: 'PATCH',
      body: {
        name: form.name,
        description: form.description,
        prompt: form.prompt,
        model: form.model,
        temperature: Number(form.temperature) || 0,
        max_tokens: Number(form.max_tokens) || defaults.maxTokens,
        step_cap: Number(form.step_cap) || defaults.stepCap,
        tools: toolsPayload(),
        knowledge_bases: scopes.value,
      },
    })
    await load()
    toast.add({ title: 'Draft saved', color: 'success' })
  } catch {
    toast.add({ title: 'Could not save the draft', color: 'error' })
  } finally {
    saving.value = false
  }
}

async function setStatus(action: 'archive' | 'restore') {
  try {
    detail.value = await api<AgentDetail>(`/admin/agents/${agentId}/${action}`, {
      method: 'POST',
    })
    toast.add({
      title: action === 'archive' ? 'Agent archived' : 'Agent restored',
      color: 'success',
    })
  } catch {
    toast.add({ title: 'Could not change the agent status', color: 'error' })
  }
}

async function remove() {
  deleting.value = true
  try {
    await api(`/admin/agents/${agentId}`, { method: 'DELETE' })
    deleteModal.open = false
    await navigateTo('/admin/agents')
    toast.add({ title: 'Agent deleted', color: 'success' })
  } catch {
    toast.add({ title: 'Could not delete the agent', color: 'error' })
  } finally {
    deleting.value = false
  }
}

async function publish() {
  publishing.value = true
  try {
    detail.value = await api<AgentDetail>(`/admin/agents/${agentId}/publish`, { method: 'POST' })
    await load()
    toast.add({ title: 'Version published', color: 'success' })
  } catch (err: unknown) {
    const message =
      (err as { data?: { detail?: { message?: string } } }).data?.detail?.message ||
      'Publish failed'
    toast.add({ title: message, color: 'error' })
  } finally {
    publishing.value = false
  }
}

function togglesKb(kbId: string, checked: boolean) {
  if (checked) {
    scopes.value.push({ knowledge_base_id: kbId, category_id: null })
    // A source is useless without the search tool, so turn it on by default.
    kbSearch.value = true
  } else {
    scopes.value = scopes.value.filter((scope) => scope.knowledge_base_id !== kbId)
  }
}

function kbChecked(kbId: string) {
  return scopes.value.some((scope) => scope.knowledge_base_id === kbId)
}

function kbCategories(kbId: string): string[] {
  return scopes.value
    .filter((scope) => scope.knowledge_base_id === kbId && scope.category_id !== null)
    .map((scope) => scope.category_id as string)
}

type CategoryItem = { label: string; value: string }

function kbCategoryItems(kbId: string): CategoryItem[] {
  return (categories.value[kbId] || []).map((c) => ({ label: c.name, value: c.id }))
}

function setCategories(kbId: string, categoryIds: string[]) {
  const rest = scopes.value.filter((scope) => scope.knowledge_base_id !== kbId)
  const ids = [...new Set(categoryIds)]
  // No category means the whole base. One scope row per chosen category.
  scopes.value = ids.length
    ? [...rest, ...ids.map((id) => ({ knowledge_base_id: kbId, category_id: id }))]
    : [...rest, { knowledge_base_id: kbId, category_id: null }]
}

async function loadPlaygroundQuota() {
  try {
    playgroundQuota.value = await api<QuotaSnapshot>(`/admin/agents/${agentId}/quota`)
  } catch {
    // keep the last numbers; a run still shows the server error
  }
}

async function runPlayground() {
  if (!playgroundInput.value.trim()) return
  playgroundBusy.value = true
  playgroundError.value = ''
  playgroundResult.value = null
  try {
    playgroundResult.value = await api<PlaygroundResult>(`/admin/agents/${agentId}/playground`, {
      method: 'POST',
      body: { message: playgroundInput.value },
    })
    runs.value = await api<RunOut[]>(`/admin/agents/${agentId}/runs`)
    await loadPlaygroundQuota()
  } catch (err: unknown) {
    // Keep the server message, e.g. the daily or monthly limit refusal.
    playgroundError.value =
      (err as { data?: { detail?: { message?: string } } }).data?.detail?.message ||
      'The playground run failed'
  } finally {
    playgroundBusy.value = false
  }
}

onMounted(async () => {
  try {
    await load()
    if (!detail.value) return
    await Promise.all([loadKnowledge(), loadCatalog(), loadPlaygroundQuota()])
  } catch {
    // A failed side panel must not stop the agent editor from opening.
  } finally {
    loading.value = false
  }
})
</script>

<template>
  <UDashboardPanel>
    <template #header>
      <UDashboardNavbar :title="detail?.name || (notFound ? 'Agent not found' : 'Agent')">
        <template #leading>
          <UDashboardSidebarCollapse />
        </template>
        <template #right>
          <div class="flex items-center gap-2">
            <template v-if="detail">
              <UBadge :color="statusColor(detail.status)" variant="subtle">
                {{ detail.status }}
              </UBadge>
              <UButton
                icon="i-lucide-save"
                label="Save draft"
                color="neutral"
                variant="outline"
                :loading="saving"
                @click="save"
              />
              <UButton
                icon="i-lucide-rocket"
                label="Publish"
                :loading="publishing"
                @click="publish"
              />
              <UButton
                v-if="detail.status !== 'archived'"
                icon="i-lucide-archive"
                color="neutral"
                variant="ghost"
                aria-label="Archive"
                @click="setStatus('archive')"
              />
              <UButton
                v-else
                icon="i-lucide-archive-restore"
                color="neutral"
                variant="ghost"
                aria-label="Restore"
                @click="setStatus('restore')"
              />
              <UButton
                icon="i-lucide-trash-2"
                color="error"
                variant="ghost"
                aria-label="Delete"
                @click="deleteModal.open = true"
              />
            </template>
            <UColorModeButton size="xs" />
          </div>
        </template>
      </UDashboardNavbar>
    </template>

    <template #body>
      <div v-if="loading" class="flex justify-center py-10">
        <UIcon name="i-lucide-loader-circle" class="size-5 animate-spin text-muted" />
      </div>

      <div v-else-if="notFound || loadError" class="flex justify-center p-6">
        <div class="w-full max-w-lg rounded-lg border border-dashed p-8 text-center">
          <UIcon name="i-lucide-bot" class="mx-auto size-8 text-muted" />
          <h2 class="mt-3 text-base font-semibold">
            {{ notFound ? 'Agent not found' : 'Could not load this agent' }}
          </h2>
          <p class="mt-1 text-sm text-muted">
            {{ notFound ? 'This agent does not exist, or you cannot open it.' : loadError }}
          </p>
          <UButton
            v-if="notFound"
            class="mt-4"
            color="neutral"
            variant="soft"
            to="/admin/agents"
            label="Back to agents"
          />
        </div>
      </div>

      <div v-else-if="detail" class="w-full space-y-5 p-6">
        <UTabs v-model="tab" :items="tabs" :content="false" />

        <div class="space-y-1">
          <h2 class="text-lg font-semibold">{{ currentTab.label }}</h2>
          <p class="text-sm text-muted">{{ currentTab.description }}</p>
        </div>

        <UCard v-if="tab === 'prompt'">
          <div class="space-y-4">
            <UFormField label="Name" help="Shown in the agent list and in chat.">
              <UInput v-model="form.name" class="w-full" />
            </UFormField>
            <UFormField label="Description" help="One line that says what this agent does.">
              <UInput v-model="form.description" class="w-full" />
            </UFormField>
            <UFormField
              label="System prompt"
              help="Who the agent is, what it may use, and how to answer."
            >
              <UTextarea v-model="form.prompt" class="w-full" :rows="10" />
            </UFormField>
            <UButton label="Save draft" :loading="saving" @click="save" />
          </div>
        </UCard>

        <UCard v-if="tab === 'model'">
          <div class="grid gap-4 sm:grid-cols-2">
            <UFormField label="Model" help="Empty uses the configured LLM provider model.">
              <UInput v-model="form.model" placeholder="LLM provider model" class="w-full" />
            </UFormField>
            <UFormField label="Temperature" help="Lower is focused; higher is more creative.">
              <UInput v-model="form.temperature" type="number" step="0.1" class="w-full" />
            </UFormField>
            <UFormField label="Max output tokens" help="Longest answer the model may write.">
              <UInput v-model="form.max_tokens" type="number" class="w-full" />
            </UFormField>
            <UFormField label="Step cap" help="Most agent and tool steps in one run.">
              <UInput v-model="form.step_cap" type="number" class="w-full" />
            </UFormField>
          </div>
          <UButton class="mt-4" label="Save draft" :loading="saving" @click="save" />
        </UCard>

        <UCard v-if="tab === 'tools'">
          <div class="space-y-4">
            <div class="space-y-2">
              <div
                v-for="tool in catalog.builtin ?? []"
                :key="tool.name"
                class="rounded-lg border border-default p-3"
              >
                <UCheckbox v-model="builtinSelection[tool.name]" :label="tool.label" />
                <p class="mt-1 ps-7 text-sm text-muted">{{ tool.description }}</p>
              </div>
            </div>
            <UAlert
              v-if="scopes.length && !kbSearch"
              color="warning"
              variant="soft"
              title="Knowledge search is off"
              description="Sources are attached in the Knowledge tab, but this switch is off. The model cannot search them until you turn it on and save the draft."
            />
            <div class="space-y-2">
              <div class="flex items-center justify-between">
                <p class="text-sm font-medium">MCP tools</p>
                <UButton to="/admin/tools" size="xs" color="neutral" variant="ghost" label="Manage" />
              </div>
              <p v-if="!hasMcpTools" class="text-sm text-muted">
                No MCP tools are available. Add a server in Tools & MCP.
              </p>
              <template v-for="server in catalog.servers ?? []" :key="server.id">
                <template v-if="(server.tools ?? []).some((tool) => tool.enabled)">
                  <p class="pt-1 text-xs font-medium uppercase text-muted">{{ server.name }}</p>
                  <div
                    v-for="tool in (server.tools ?? []).filter((item) => item.enabled)"
                    :key="tool.id"
                    class="rounded-lg border border-default p-3"
                  >
                    <UCheckbox
                      :model-value="mcpChecked(server.id, tool.name)"
                      :label="tool.name"
                      @update:model-value="(value) => toggleMcp(server.id, tool.name, Boolean(value))"
                    />
                    <p class="mt-1 ps-7 text-sm text-muted">
                      {{ tool.description || 'No description.' }}
                    </p>
                  </div>
                </template>
              </template>
            </div>
            <UButton label="Save draft" :loading="saving" @click="save" />
          </div>
        </UCard>

        <UCard v-if="tab === 'knowledge'">
          <div class="space-y-3">
            <UAlert
              v-if="scopes.length && !kbSearch"
              color="warning"
              variant="soft"
              title="The search tool is off"
              description="These sources are attached, but the model cannot search them. Turn on 'Knowledge Search' in Tools and save the draft."
            />
            <div v-if="!kbs.length" class="text-sm text-muted">No knowledge bases yet.</div>
            <div v-for="kb in kbs" :key="kb.id" class="rounded-lg border border-default p-3">
              <div class="flex flex-wrap items-center justify-between gap-2">
                <UCheckbox
                  :model-value="kbChecked(kb.id)"
                  :label="kb.name"
                  @update:model-value="(value) => togglesKb(kb.id, Boolean(value))"
                />
                <USelectMenu
                  v-if="kbChecked(kb.id) && (categories[kb.id] || []).length"
                  :model-value="kbCategories(kb.id)"
                  :items="kbCategoryItems(kb.id)"
                  value-key="value"
                  multiple
                  placeholder="All categories"
                  size="xs"
                  class="min-w-40"
                  @update:model-value="(value) => setCategories(kb.id, (value as string[]) ?? [])"
                />
              </div>
              <p class="mt-1 ps-7 text-sm text-muted">
                {{ kb.description || 'No description.' }}
              </p>
            </div>
            <UButton label="Save draft" :loading="saving" @click="save" />
          </div>
        </UCard>

        <UCard v-if="tab === 'access'">
          <div
            class="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-default p-3"
          >
            <div>
              <p class="text-sm font-medium">Private conversations</p>
              <p class="text-sm text-muted">
                When on, admins cannot read conversations with this agent.
              </p>
            </div>
            <USwitch
              :model-value="privateConversations"
              :disabled="privacyBusy"
              @update:model-value="(value) => setPrivacy(Boolean(value))"
            />
          </div>
          <AgentAccess :agent-id="agentId" />
        </UCard>

        <UCard v-if="tab === 'public'">
          <div class="space-y-4">
            <div class="flex flex-wrap items-start justify-between gap-3">
              <p class="max-w-2xl text-sm text-muted">
                Each key works only with this agent. A browser call must match an allowed
                origin. Leave origins empty to allow any website and server calls. Limits apply
                to every call that uses the key.
              </p>
              <UButton icon="i-lucide-plus" label="New key" @click="openCreateKey" />
            </div>
            <UAlert
              v-if="detail.status !== 'published'"
              color="warning"
              variant="soft"
              title="This agent is not published"
              description="Public calls return 404 until you publish this agent."
            />
            <div v-if="keysLoading" class="flex justify-center py-6">
              <UIcon name="i-lucide-loader-circle" class="size-5 animate-spin text-muted" />
            </div>
            <div
              v-else-if="!apiKeys.length"
              class="rounded-lg border border-dashed p-6 text-center text-sm text-muted"
            >
              No public keys yet. Create one, then copy its script tag or call the API.
            </div>
            <div v-else class="space-y-2">
              <div
                v-for="key in apiKeys"
                :key="key.id"
                class="rounded-lg border border-default p-3"
              >
                <div class="flex flex-wrap items-start justify-between gap-3">
                  <div class="min-w-0 space-y-1">
                    <div class="flex flex-wrap items-center gap-2">
                      <span class="text-sm font-medium">{{ key.name }}</span>
                      <UBadge :color="keyStatusColor(key)" variant="subtle" size="sm">
                        {{ keyStatus(key) }}
                      </UBadge>
                    </div>
                    <p class="font-mono text-xs text-muted">{{ key.prefix }}…</p>
                    <p class="text-xs text-muted">Origins: {{ originsLabel(key) }}</p>
                    <p class="text-xs text-muted">
                      {{ key.rate_limit_per_minute }} requests/min ·
                      {{ key.daily_message_limit === null ? 'no daily limit' : `${key.daily_message_limit} messages/day` }} ·
                      {{ key.monthly_token_limit === null ? 'no token limit' : `${key.monthly_token_limit} tokens/month` }}
                    </p>
                    <p class="text-xs text-muted">
                      Today: {{ key.messages_used_today }} messages ·
                      This month: {{ key.tokens_used_this_month }} tokens
                      <span v-if="key.expires_at"> · expires {{ formatDate(key.expires_at) }}</span>
                      <span v-if="key.last_used_at"> · last used {{ formatDate(key.last_used_at) }}</span>
                    </p>
                    <p v-if="previousKeyLabel(key)" class="text-xs text-muted">
                      {{ previousKeyLabel(key) }}
                    </p>
                  </div>
                  <div class="flex flex-wrap items-center gap-1">
                    <UButton
                      size="xs"
                      color="neutral"
                      variant="soft"
                      label="Edit"
                      @click="openEditKey(key)"
                    />
                    <UButton
                      size="xs"
                      color="neutral"
                      variant="soft"
                      label="Rotate"
                      :disabled="keyStatus(key) !== 'active'"
                      @click="openRotateKey(key)"
                    />
                    <UButton
                      size="xs"
                      color="neutral"
                      variant="ghost"
                      :label="key.is_active ? 'Disable' : 'Enable'"
                      :loading="keyToggling === key.id"
                      @click="toggleKey(key)"
                    />
                    <UButton
                      size="xs"
                      color="error"
                      variant="ghost"
                      icon="i-lucide-trash-2"
                      aria-label="Delete key"
                      @click="
                        keyDelete.key = key;
                        keyDelete.open = true
                      "
                    />
                  </div>
                </div>
              </div>
            </div>
            <div class="rounded-lg border border-default p-3">
              <p class="text-sm font-medium">Embed on a website</p>
              <p class="mt-1 text-sm text-muted">
                Create a key and copy its script tag. Paste the tag before the closing body tag
                of the page. The key is shown once, so store it then.
              </p>
            </div>
          </div>
        </UCard>

        <UCard v-if="tab === 'versions'">
          <div class="space-y-4">
            <p class="text-sm text-muted">
              Each version keeps its prompt, model, tools and sources. Compare two versions,
              restore one to the draft, or roll the live agent back to it.
            </p>
            <div class="divide-y divide-default">
              <div
                v-for="version in detail?.versions || []"
                :key="version.id"
                class="flex flex-wrap items-center justify-between gap-3 py-3 text-sm"
              >
                <div class="min-w-0 space-y-1">
                  <div class="flex flex-wrap items-center gap-2">
                    <span class="font-medium">v{{ version.version }}</span>
                    <UBadge
                      v-if="version.id === detail?.draft_version_id"
                      color="warning"
                      variant="subtle"
                      size="sm"
                    >
                      current draft
                    </UBadge>
                    <UBadge
                      v-else-if="version.id === detail?.published_version_id"
                      color="success"
                      variant="subtle"
                      size="sm"
                    >
                      live
                    </UBadge>
                    <UBadge
                      v-else-if="version.published_at"
                      color="neutral"
                      variant="subtle"
                      size="sm"
                    >
                      published
                    </UBadge>
                    <UBadge v-else color="warning" variant="subtle" size="sm">draft</UBadge>
                  </div>
                  <p class="text-xs text-muted">
                    {{ version.model || 'Default model' }} ·
                    {{ (version.tools ?? []).length }} tools ·
                    {{ (version.knowledge_bases ?? []).length }} sources ·
                    {{ formatDate(version.created_at) }}
                  </p>
                </div>
                <div class="flex flex-wrap items-center gap-1">
                  <UButton
                    size="xs"
                    color="neutral"
                    variant="ghost"
                    label="Compare"
                    @click="
                      compareRightId = version.id;
                      if (compareLeftId === version.id)
                        compareLeftId = detail?.draft_version_id || version.id
                    "
                  />
                  <UButton
                    v-if="version.id !== detail?.draft_version_id"
                    size="xs"
                    color="neutral"
                    variant="soft"
                    label="Restore to draft"
                    @click="askRestore(version, false)"
                  />
                  <UButton
                    v-if="version.published_at && version.id !== detail?.published_version_id"
                    size="xs"
                    color="warning"
                    variant="soft"
                    label="Roll back"
                    @click="askRestore(version, true)"
                  />
                </div>
              </div>
            </div>

            <div
              v-if="detail && (detail.versions?.length ?? 0) > 1"
              class="space-y-3 rounded-lg border border-default p-3"
            >
              <div class="flex flex-wrap items-center justify-between gap-2">
                <p class="text-sm font-medium">Compare versions</p>
                <UBadge
                  v-if="comparison"
                  :color="comparison.changedCount ? 'warning' : 'success'"
                  variant="subtle"
                  size="sm"
                >
                  {{ comparison.changedCount ? `${comparison.changedCount} changed` : 'Same' }}
                </UBadge>
              </div>
              <div class="grid gap-3 sm:grid-cols-2">
                <UFormField label="Left version">
                  <USelect v-model="compareLeftId" :items="versionItems" class="w-full" />
                </UFormField>
                <UFormField label="Right version">
                  <USelect v-model="compareRightId" :items="versionItems" class="w-full" />
                </UFormField>
              </div>

              <template v-if="comparison">
                <div class="overflow-x-auto">
                  <table class="w-full table-fixed text-sm">
                    <thead>
                      <tr class="border-b border-default text-left text-xs uppercase text-muted">
                        <th class="w-36 py-1 pe-3 font-medium">Setting</th>
                        <th class="py-1 pe-3 font-medium">v{{ comparison.left.version }}</th>
                        <th class="py-1 font-medium">v{{ comparison.right.version }}</th>
                      </tr>
                    </thead>
                    <tbody>
                      <tr
                        v-for="row in comparison.rows"
                        :key="row.label"
                        class="border-b border-default/60 align-top"
                      >
                        <td class="py-2 pe-3 text-muted">
                          {{ row.label }}
                          <UBadge
                            v-if="row.changed"
                            color="warning"
                            variant="subtle"
                            size="sm"
                            class="ms-1"
                          >
                            changed
                          </UBadge>
                        </td>
                        <td
                          class="whitespace-pre-wrap wrap-break-word py-2 pe-3"
                          :class="row.changed ? 'bg-error/5' : ''"
                        >
                          {{ row.left }}
                        </td>
                        <td
                          class="whitespace-pre-wrap wrap-break-word py-2"
                          :class="row.changed ? 'bg-success/5' : ''"
                        >
                          {{ row.right }}
                        </td>
                      </tr>
                    </tbody>
                  </table>
                </div>

                <div class="space-y-2">
                  <div class="flex items-center gap-2">
                    <p class="text-sm font-medium">System prompt</p>
                    <UBadge
                      v-if="comparison.promptChanged"
                      color="warning"
                      variant="subtle"
                      size="sm"
                    >
                      changed
                    </UBadge>
                  </div>
                  <div class="grid gap-3 md:grid-cols-2">
                    <div>
                      <p class="mb-1 text-xs uppercase text-muted">
                        v{{ comparison.left.version }}
                      </p>
                      <div
                        class="max-h-80 overflow-auto rounded border border-default p-2 font-mono text-xs"
                      >
                        <div
                          v-for="(line, lineIndex) in comparison.prompt.left"
                          :key="`left-${lineIndex}`"
                          class="whitespace-pre-wrap wrap-break-word"
                          :class="line.kind === 'left' ? 'bg-error/15' : ''"
                        >
                          {{ line.text || ' ' }}
                        </div>
                      </div>
                    </div>
                    <div>
                      <p class="mb-1 text-xs uppercase text-muted">
                        v{{ comparison.right.version }}
                      </p>
                      <div
                        class="max-h-80 overflow-auto rounded border border-default p-2 font-mono text-xs"
                      >
                        <div
                          v-for="(line, lineIndex) in comparison.prompt.right"
                          :key="`right-${lineIndex}`"
                          class="whitespace-pre-wrap wrap-break-word"
                          :class="line.kind === 'right' ? 'bg-success/15' : ''"
                        >
                          {{ line.text || ' ' }}
                        </div>
                      </div>
                    </div>
                  </div>
                </div>
              </template>
            </div>
          </div>
        </UCard>

        <UCard v-if="tab === 'playground'">
          <div class="space-y-3">
            <UTextarea
              v-model="playgroundInput"
              class="w-full"
              :rows="3"
              placeholder="Ask the agent a question…"
            />
            <div class="flex items-center gap-2">
              <UButton
                icon="i-lucide-play"
                label="Run"
                :loading="playgroundBusy"
                @click="runPlayground"
              />
              <UBadge v-if="playgroundQuotaLabel" color="neutral" variant="subtle">
                {{ playgroundQuotaLabel }}
              </UBadge>
            </div>

            <UAlert
              v-if="playgroundError"
              color="error"
              variant="soft"
              :description="playgroundError"
            />

            <div v-if="playgroundResult" class="space-y-3 rounded border border-muted p-3">
              <p class="text-xs uppercase text-muted">Answer</p>
              <div class="prose prose-sm max-w-none dark:prose-invert" v-html="playgroundAnswer" />

              <div v-if="playgroundResult.citations.length" class="flex flex-wrap gap-1">
                <a
                  v-for="(citation, index) in playgroundResult.citations"
                  :id="playgroundCitationAnchor(playgroundCitationNumber(citation, index))"
                  :key="`${citation.document_id}-${citation.page}-${playgroundCitationNumber(citation, index)}`"
                  :href="`/api/documents/${citation.document_id}/file`"
                  target="_blank"
                  rel="noopener noreferrer"
                  class="inline-flex scroll-mt-4 items-center gap-1 rounded border border-muted px-1.5 py-0.5 text-xs text-muted transition hover:text-default target:border-primary target:text-default target:ring-2 target:ring-primary/30"
                >
                  <span class="font-semibold">[{{ playgroundCitationNumber(citation, index) }}]</span>
                  {{ citation.title }}<span v-if="citation.page"> · p.{{ citation.page }}</span>
                </a>
              </div>

              <p class="text-xs uppercase text-muted">Trace</p>
              <div class="space-y-1">
                <div
                  v-for="step in playgroundResult.run.steps ?? []"
                  :key="step.created_at + step.name"
                  class="flex items-center gap-2 text-xs"
                >
                  <UBadge size="sm" variant="subtle" color="neutral">{{ step.kind }}</UBadge>
                  <span class="font-mono">{{ step.name }}</span>
                  <span class="text-muted">{{ step.latency_ms }} ms</span>
                  <span class="text-muted">{{ step.tokens }} tokens</span>
                </div>
                <p v-if="!playgroundResult.run.steps?.length" class="text-xs text-muted">
                  No steps were recorded. Check the provider settings.
                </p>
              </div>
              <p v-if="playgroundResult.run.error" class="text-xs text-red-700 dark:text-red-400">
                {{ playgroundResult.run.error }}
              </p>
            </div>

            <div class="pt-2">
              <p class="mb-2 text-xs uppercase text-muted">Recent runs</p>
              <div class="space-y-1">
                <div
                  v-for="run in runs.slice(0, 8)"
                  :key="run.id"
                  class="flex items-center gap-2 text-xs"
                >
                  <UBadge
                    size="sm"
                    variant="subtle"
                    :color="run.status === 'succeeded' ? 'success' : run.status === 'failed' ? 'error' : 'warning'"
                  >
                    {{ run.status }}
                  </UBadge>
                  <span class="text-muted">{{ new Date(run.started_at).toLocaleString() }}</span>
                  <span class="text-muted">
                    {{ run.prompt_tokens + run.completion_tokens }} tokens · {{ run.steps?.length ?? 0 }} steps
                  </span>
                </div>
                <p v-if="!runs.length" class="text-xs text-muted">No runs yet.</p>
              </div>
            </div>
          </div>
        </UCard>
      </div>
    </template>
  </UDashboardPanel>

  <UModal
    v-model:open="restoreModal.open"
    :title="restoreModal.publish ? 'Roll back agent' : 'Restore version to draft'"
  >
    <template #body>
      <p v-if="restoreModal.version" class="text-sm">
        <template v-if="restoreModal.publish">
          Publish the prompt, model, tools and sources of
          <strong>v{{ restoreModal.version.version }}</strong> as the live version? The live agent
          changes at once.
        </template>
        <template v-else>
          Replace the current draft with the prompt, model, tools and sources of
          <strong>v{{ restoreModal.version.version }}</strong>? You can review it before
          publishing.
        </template>
      </p>
    </template>
    <template #footer>
      <div class="flex justify-end gap-2">
        <UButton
          color="neutral"
          variant="ghost"
          label="Cancel"
          @click="restoreModal.open = false"
        />
        <UButton
          :color="restoreModal.publish ? 'warning' : 'primary'"
          :label="restoreModal.publish ? 'Roll back' : 'Restore to draft'"
          :loading="restoring"
          @click="confirmRestore"
        />
      </div>
    </template>
  </UModal>

  <UModal
    v-model:open="keyModal.open"
    :title="keyModal.mode === 'create' ? 'New API key' : 'Edit API key'"
  >
    <template #body>
      <div class="space-y-4">
        <UFormField label="Name">
          <UInput
            v-model="keyModal.name"
            class="w-full"
            placeholder="e.g. Company website"
          />
        </UFormField>
        <UFormField
          label="Allowed origins"
          help="One origin per line, such as https://example.com. Leave empty to allow any website and server calls."
        >
          <UTextarea
            v-model="keyModal.origins"
            class="w-full"
            :rows="3"
            placeholder="https://example.com"
          />
        </UFormField>
        <div class="grid gap-3 sm:grid-cols-2">
          <UFormField label="Requests per minute">
            <UInput v-model="keyModal.rate" type="number" min="1" class="w-full" />
          </UFormField>
          <UFormField label="Daily message limit" help="Empty means no limit.">
            <UInput
              v-model="keyModal.daily"
              type="number"
              min="0"
              placeholder="unlimited"
              class="w-full"
            />
          </UFormField>
          <UFormField label="Monthly token limit" help="Empty means no limit.">
            <UInput
              v-model="keyModal.monthly"
              type="number"
              min="0"
              placeholder="unlimited"
              class="w-full"
            />
          </UFormField>
          <UFormField label="Expires at" help="Empty means the key does not expire.">
            <UInput v-model="keyModal.expires" type="datetime-local" class="w-full" />
          </UFormField>
        </div>
      </div>
    </template>
    <template #footer>
      <div class="flex justify-end gap-2">
        <UButton
          color="neutral"
          variant="ghost"
          label="Cancel"
          @click="keyModal.open = false"
        />
        <UButton
          :label="keyModal.mode === 'create' ? 'Create key' : 'Save key'"
          :loading="keySaving"
          :disabled="!keyModal.name.trim()"
          @click="saveKey"
        />
      </div>
    </template>
  </UModal>

  <UModal v-model:open="keyRotate.open" title="Rotate API key">
    <template #body>
      <div class="space-y-4">
        <p class="text-sm">
          Issue a new secret for <strong>{{ keyRotate.key?.name }}</strong>? The current key
          keeps working during the overlap period, so you can update your site without
          downtime.
        </p>
        <UFormField label="Overlap period" help="The old key stops working when this period ends.">
          <USelect v-model="keyRotate.overlap" :items="overlapOptions" class="w-full" />
        </UFormField>
        <p class="text-xs text-muted">
          Limits, origins and usage stay with this key. If you rotate again during an overlap,
          the older secret stops working at once.
        </p>
      </div>
    </template>
    <template #footer>
      <div class="flex justify-end gap-2">
        <UButton
          color="neutral"
          variant="ghost"
          label="Cancel"
          @click="keyRotate.open = false"
        />
        <UButton label="Rotate key" :loading="keyRotating" @click="rotateKey" />
      </div>
    </template>
  </UModal>

  <UModal v-model:open="keyDelete.open" title="Delete API key">
    <template #body>
      <p class="text-sm">
        Delete <strong>{{ keyDelete.key?.name }}</strong>? Calls with this key stop at once.
        Past conversations stay in the conversation list.
      </p>
    </template>
    <template #footer>
      <div class="flex justify-end gap-2">
        <UButton
          color="neutral"
          variant="ghost"
          label="Cancel"
          @click="keyDelete.open = false"
        />
        <UButton
          color="error"
          label="Delete"
          :loading="keyDeleting"
          @click="removeKey"
        />
      </div>
    </template>
  </UModal>

  <UModal v-model:open="keySecretOpen" title="Your new API key">
    <template #body>
      <div v-if="createdKey" class="space-y-4">
        <UAlert
          color="warning"
          variant="soft"
          title="Copy this key now"
          description="You will not see the full key again. If you lose it, create a new key and delete this one."
        />
        <p v-if="createdKey.previous_key_expires_at" class="text-xs text-muted">
          The old key still works until {{ formatDate(createdKey.previous_key_expires_at) }}.
        </p>
        <div>
          <div class="mb-1 flex items-center justify-between gap-2">
            <p class="text-sm font-medium">Key</p>
            <UButton
              size="xs"
              color="neutral"
              variant="soft"
              :label="copiedField === 'key' ? 'Copied' : 'Copy'"
              @click="copyText(createdKey.key, 'key')"
            />
          </div>
          <code class="block break-all rounded border border-default bg-muted/40 p-2 font-mono text-xs">
            {{ createdKey.key }}
          </code>
        </div>
        <div>
          <div class="mb-1 flex items-center justify-between gap-2">
            <p class="text-sm font-medium">Embed script</p>
            <UButton
              size="xs"
              color="neutral"
              variant="soft"
              :label="copiedField === 'embed' ? 'Copied' : 'Copy'"
              @click="copyText(embedSnippet(createdKey.key), 'embed')"
            />
          </div>
          <pre class="overflow-x-auto whitespace-pre-wrap break-all rounded border border-default bg-muted/40 p-2 font-mono text-xs">{{ embedSnippet(createdKey.key) }}</pre>
        </div>
        <div>
          <div class="mb-1 flex items-center justify-between gap-2">
            <p class="text-sm font-medium">API call example</p>
            <UButton
              size="xs"
              color="neutral"
              variant="soft"
              :label="copiedField === 'curl' ? 'Copied' : 'Copy'"
              @click="copyText(curlSnippet(createdKey.key), 'curl')"
            />
          </div>
          <pre class="overflow-x-auto whitespace-pre-wrap break-all rounded border border-default bg-muted/40 p-2 font-mono text-xs">{{ curlSnippet(createdKey.key) }}</pre>
        </div>
        <p class="text-xs text-muted">
          Add <code>stream: true</code> to the request body for server-sent events, or use
          <code>POST /api/public/v1/chat</code> for a JSON answer.
        </p>
      </div>
    </template>
    <template #footer>
      <div class="flex justify-end">
        <UButton label="Close" @click="keySecretOpen = false" />
      </div>
    </template>
  </UModal>

  <UModal v-model:open="deleteModal.open" title="Delete agent">
    <template #body>
      <p class="text-sm">
        Delete <strong>{{ detail?.name }}</strong>? This removes its versions, runs
        and conversations. You cannot undo this.
      </p>
    </template>
    <template #footer>
      <div class="flex justify-end gap-2">
        <UButton color="neutral" variant="ghost" label="Cancel" @click="deleteModal.open = false" />
        <UButton color="error" label="Delete" :loading="deleting" @click="remove" />
      </div>
    </template>
  </UModal>
</template>

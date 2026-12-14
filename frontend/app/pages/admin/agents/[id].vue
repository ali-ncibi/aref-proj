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
  const data = await api<AgentDetail>(`/admin/agents/${agentId}`)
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

  runs.value = await api<RunOut[]>(`/admin/agents/${agentId}/runs`)
}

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
    await Promise.all([load(), loadKnowledge(), loadCatalog(), loadPlaygroundQuota()])
  } finally {
    loading.value = false
  }
})
</script>

<template>
  <UDashboardPanel>
    <template #header>
      <UDashboardNavbar :title="detail?.name || 'Agent'">
        <template #leading>
          <UDashboardSidebarCollapse />
        </template>
        <template #right>
          <div class="flex items-center gap-2">
            <UBadge :color="statusColor(detail?.status)" variant="subtle">
              {{ detail?.status }}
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
              v-if="detail?.status !== 'archived'"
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
            <UColorModeButton size="xs" />
          </div>
        </template>
      </UDashboardNavbar>
    </template>

    <template #body>
      <div v-if="loading" class="flex justify-center py-10">
        <UIcon name="i-lucide-loader-circle" class="size-5 animate-spin text-muted" />
      </div>

      <div v-else class="w-full space-y-5 p-6">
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
            <UFormField label="Model" help="Empty uses the default LLM provider model.">
              <UInput v-model="form.model" :placeholder="defaults.model" class="w-full" />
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

        <UCard v-if="tab === 'versions'">
          <p class="mb-3 text-sm text-muted">
            Published versions are immutable. The top row is the current draft.
          </p>
          <div class="divide-y divide-default">
            <div
              v-for="version in detail?.versions || []"
              :key="version.id"
              class="flex items-center justify-between py-2 text-sm"
            >
              <span>v{{ version.version }}</span>
              <UBadge
                :color="version.published_at ? 'success' : 'warning'"
                variant="subtle"
                size="sm"
              >
                {{ version.published_at ? `published ${new Date(version.published_at).toLocaleString()}` : 'draft' }}
              </UBadge>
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

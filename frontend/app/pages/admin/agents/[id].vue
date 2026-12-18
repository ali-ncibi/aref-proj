<script setup lang="ts">
import KnowledgePanel from '~/components/admin/agent/KnowledgePanel.vue'
import PlaygroundPanel from '~/components/admin/agent/PlaygroundPanel.vue'
import PublicApiPanel from '~/components/admin/agent/PublicApiPanel.vue'
import ToolsPanel from '~/components/admin/agent/ToolsPanel.vue'
import VersionsPanel from '~/components/admin/agent/VersionsPanel.vue'
import type { components } from '~/types/api'
import { apiErrorMessage } from '~/utils/apiError'
import { agentStatusColor } from '~/utils/status'

type AgentDetail = components['schemas']['AgentDetail']
type AgentToolOut = components['schemas']['AgentToolOut']
type KbScope = components['schemas']['KbScope']
type KnowledgeBaseOut = components['schemas']['KnowledgeBaseOut']
type CategoryOut = components['schemas']['CategoryOut']
type ToolCatalog = components['schemas']['ToolCatalog']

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
const catalog = ref<ToolCatalog>({ builtin: [], servers: [] })
const mcpSelection = ref<Record<string, string[]>>({})
const scopes = ref<KbScope[]>([])

const deleteModal = reactive({ open: false })
const deleting = ref(false)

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
    toast.add({ title: apiErrorMessage(err, 'Publish failed'), color: 'error' })
  } finally {
    publishing.value = false
  }
}

onMounted(async () => {
  try {
    await load()
    if (!detail.value) return
    await Promise.all([loadKnowledge(), loadCatalog()])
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
              <UBadge :color="agentStatusColor(detail.status)" variant="subtle">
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
            <UFormField label="Step cap" help="Most model calls in one run.">
              <UInput v-model="form.step_cap" type="number" class="w-full" />
            </UFormField>
          </div>
          <UButton class="mt-4" label="Save draft" :loading="saving" @click="save" />
        </UCard>

        <ToolsPanel
          v-if="tab === 'tools'"
          v-model:builtin-selection="builtinSelection"
          v-model:mcp-selection="mcpSelection"
          :catalog="catalog"
          :scopes="scopes"
          :saving="saving"
          @save="save"
        />

        <KnowledgePanel
          v-if="tab === 'knowledge'"
          v-model:builtin-selection="builtinSelection"
          v-model:scopes="scopes"
          :kbs="kbs"
          :categories="categories"
          :saving="saving"
          @save="save"
        />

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

        <PublicApiPanel
          v-if="tab === 'public'"
          :agent-id="agentId"
          :status="detail.status"
        />

        <VersionsPanel
          v-if="tab === 'versions'"
          :agent-id="agentId"
          :detail="detail"
          :kbs="kbs"
          :categories="categories"
          :catalog="catalog"
          @changed="load"
        />

        <PlaygroundPanel v-if="tab === 'playground'" :agent-id="agentId" />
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

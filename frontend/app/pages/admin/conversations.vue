<script setup lang="ts">
import type { components } from '~/types/api'

type AgentOut = components['schemas']['AgentOut']
type UserOut = components['schemas']['UserOut']
type AdminConversation = components['schemas']['AdminConversationOut']
type AdminConversationDetail = components['schemas']['AdminConversationDetail']
type AdminConversationPage = components['schemas']['AdminConversationPage']

definePageMeta({ middleware: 'admin', layout: 'admin' })

const api = useApi()
const toast = useToast()

const agents = ref<AgentOut[]>([])
const users = ref<UserOut[]>([])
const conversations = ref<AdminConversation[]>([])
const total = ref(0)
const loading = ref(true)
const loadingMore = ref(false)
const pageSize = useRuntimeConfig().public.pageSize
const filters = reactive({ agent_id: 'all', user_id: 'all', since: '', until: '' })
const selected = ref<AdminConversationDetail | null>(null)
const transcriptOpen = computed({
  get: () => selected.value !== null,
  set: (open) => {
    if (!open) selected.value = null
  },
})
const opening = ref('')

const agentOptions = computed(() => [
  { label: 'All agents', value: 'all' },
  ...agents.value
    .filter((agent) => !agent.private_conversations)
    .map((agent) => ({ label: agent.name, value: agent.id })),
])
const userOptions = computed(() => [
  { label: 'All users', value: 'all' },
  ...users.value.map((user) => ({
    label: user.name ? `${user.name} (${user.email})` : user.email,
    value: user.id,
  })),
])
const hiddenAgents = computed(() =>
  agents.value.filter((agent) => agent.private_conversations).map((agent) => agent.name),
)

// Ignore a slow reply when a newer load has started (for example after a filter change).
let loadToken = 0

async function loadConversations(reset = true) {
  const token = ++loadToken
  if (reset) loading.value = true
  else loadingMore.value = true
  try {
    const params = new URLSearchParams({
      limit: String(pageSize),
      offset: String(reset ? 0 : conversations.value.length),
    })
    for (const [key, value] of Object.entries(filters)) {
      if (value && value !== 'all') params.set(key, value)
    }
    const page = await api<AdminConversationPage>(`/admin/conversations?${params}`)
    if (token !== loadToken) return
    const items = page.items ?? []
    conversations.value = reset ? items : [...conversations.value, ...items]
    total.value = page.total ?? 0
  } finally {
    if (token === loadToken) {
      loading.value = false
      loadingMore.value = false
    }
  }
}

function loadMore() {
  loadConversations(false)
}

async function openConversation(item: AdminConversation) {
  opening.value = item.id
  try {
    selected.value = await api<AdminConversationDetail>(`/admin/conversations/${item.id}`)
  } catch {
    toast.add({ title: 'Could not open the conversation', color: 'error' })
  } finally {
    opening.value = ''
  }
}

function formatDate(value: string): string {
  return new Date(value).toLocaleString()
}

onMounted(async () => {
  const [agentRows, userRows] = await Promise.all([
    api<AgentOut[]>('/admin/agents'),
    api<UserOut[]>('/admin/users'),
  ])
  agents.value = agentRows
  users.value = userRows
  await loadConversations()
})

watch(filters, () => loadConversations(true), { deep: true })
</script>

<template>
  <UDashboardPanel>
    <template #header>
      <UDashboardNavbar title="Conversations">
        <template #leading>
          <UDashboardSidebarCollapse />
        </template>
        <template #right>
          <UColorModeButton size="xs" />
        </template>
      </UDashboardNavbar>
    </template>

    <template #body>
      <div class="w-full space-y-5 p-6">
        <div class="space-y-1">
          <h2 class="text-lg font-semibold">Conversations</h2>
          <p class="text-sm text-muted">
            Read conversations from every user. Conversations with a private agent are hidden.
          </p>
          <p v-if="hiddenAgents.length" class="text-sm text-muted">
            Hidden agents: {{ hiddenAgents.join(', ') }}.
          </p>
        </div>

        <UCard>
          <div class="grid gap-3 md:grid-cols-4">
            <UFormField label="Agent">
              <USelect v-model="filters.agent_id" :items="agentOptions" class="w-full" />
            </UFormField>
            <UFormField label="User">
              <USelect v-model="filters.user_id" :items="userOptions" class="w-full" />
            </UFormField>
            <UFormField label="From">
              <UInput v-model="filters.since" type="date" class="w-full" />
            </UFormField>
            <UFormField label="To">
              <UInput v-model="filters.until" type="date" class="w-full" />
            </UFormField>
          </div>
        </UCard>

        <div v-if="loading" class="flex justify-center py-10">
          <UIcon name="i-lucide-loader-circle" class="size-5 animate-spin text-muted" />
        </div>

        <div
          v-else-if="!conversations.length"
          class="rounded-lg border border-dashed p-6 text-sm text-muted"
        >
          No conversations match these filters.
        </div>

        <div v-else class="space-y-2">
          <div
            v-for="item in conversations"
            :key="item.id"
            class="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-default p-3"
          >
            <div class="min-w-0">
              <p class="truncate text-sm font-medium">{{ item.title || 'Untitled conversation' }}</p>
              <p class="text-xs text-muted">
                {{ item.agent_name }} · {{ item.user_email }} · {{ formatDate(item.updated_at) }}
              </p>
            </div>
            <UButton
              label="Open"
              size="xs"
              color="neutral"
              variant="soft"
              :loading="opening === item.id"
              @click="openConversation(item)"
            />
          </div>
        </div>

        <div
          v-if="!loading && conversations.length"
          class="flex flex-wrap items-center justify-between gap-2"
        >
          <p class="text-sm text-muted">Showing {{ conversations.length }} of {{ total }}</p>
          <UButton
            v-if="conversations.length < total"
            label="Load more"
            size="sm"
            color="neutral"
            variant="soft"
            :loading="loadingMore"
            @click="loadMore"
          />
        </div>
      </div>
    </template>
  </UDashboardPanel>

  <UModal v-model:open="transcriptOpen" :title="selected?.title || 'Conversation'">
    <template #body>
      <div v-if="selected" class="space-y-4">
        <p class="text-sm text-muted">
          {{ selected.agent_name }} · {{ selected.user_email }} · {{ formatDate(selected.created_at) }}
        </p>
        <div v-if="!(selected.messages ?? []).length" class="text-sm text-muted">
          No messages yet.
        </div>
        <div v-for="message in selected.messages ?? []" :key="message.id" class="space-y-1">
          <p class="text-xs font-medium uppercase text-muted">{{ message.role }}</p>
          <p class="whitespace-pre-wrap text-sm">{{ message.content }}</p>
          <div v-if="(message.tool_calls ?? []).length" class="flex flex-wrap gap-1">
            <UBadge
              v-for="(call, index) in message.tool_calls ?? []"
              :key="index"
              color="neutral"
              variant="soft"
              size="sm"
              :label="String(call.name ?? 'tool')"
            />
          </div>
        </div>
      </div>
    </template>
    <template #footer>
      <div class="flex justify-end">
        <UButton color="neutral" variant="ghost" label="Close" @click="transcriptOpen = false" />
      </div>
    </template>
  </UModal>
</template>

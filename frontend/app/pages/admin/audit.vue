<script setup lang="ts">
import type { components } from '~/types/api'

type ConversationView = components['schemas']['ConversationViewOut']
type ConversationViewPage = components['schemas']['ConversationViewPage']
type ConversationViewFilters = components['schemas']['ConversationViewFilters']
type AuditEvent = components['schemas']['AuditEventOut']
type AuditEventPage = components['schemas']['AuditEventPage']

definePageMeta({ middleware: 'admin', layout: 'admin' })

const api = useApi()

const views = ref<ConversationView[]>([])
const total = ref(0)
const loading = ref(true)
const loadingMore = ref(false)
const pageSize = useRuntimeConfig().public.pageSize
const filters = reactive({ admin_email: 'all', agent_name: 'all', since: '', until: '' })
const actions = ref<AuditEvent[]>([])
const actionsLoading = ref(true)
const options = ref<ConversationViewFilters>({ admins: [], agents: [] })

const adminOptions = computed(() => [
  { label: 'All admins', value: 'all' },
  ...(options.value.admins ?? []).map((email) => ({ label: email, value: email })),
])
const agentOptions = computed(() => [
  { label: 'All agents', value: 'all' },
  ...(options.value.agents ?? []).map((name) => ({ label: name, value: name })),
])
const hasFilters = computed(() =>
  Object.entries(filters).some(([, value]) => value && value !== 'all'),
)

// Ignore a slow reply when a newer load has started (for example after a filter change).
let loadToken = 0

async function load(reset = true) {
  const token = ++loadToken
  if (reset) loading.value = true
  else loadingMore.value = true
  try {
    const params = new URLSearchParams({
      limit: String(pageSize),
      offset: String(reset ? 0 : views.value.length),
    })
    for (const [key, value] of Object.entries(filters)) {
      if (value && value !== 'all') params.set(key, value)
    }
    const page = await api<ConversationViewPage>(`/admin/conversation-views?${params}`)
    if (token !== loadToken) return
    const items = page.items ?? []
    views.value = reset ? items : [...views.value, ...items]
    total.value = page.total ?? 0
  } finally {
    if (token === loadToken) {
      loading.value = false
      loadingMore.value = false
    }
  }
}

function loadMore() {
  load(false)
}

function clearFilters() {
  filters.admin_email = 'all'
  filters.agent_name = 'all'
  filters.since = ''
  filters.until = ''
}

function formatDate(value: string): string {
  return new Date(value).toLocaleString()
}

async function loadActions() {
  actionsLoading.value = true
  try {
    const page = await api<AuditEventPage>('/admin/audit/actions?limit=20')
    actions.value = page.items ?? []
  } finally {
    actionsLoading.value = false
  }
}

onMounted(async () => {
  // Start both requests together, so the list does not wait for the filter options.
  const optionsRequest = api<ConversationViewFilters>('/admin/conversation-views/filters')
  loadActions()
  await load()
  options.value = await optionsRequest
})

watch(filters, () => load(true), { deep: true })
</script>

<template>
  <UDashboardPanel>
    <template #header>
      <UDashboardNavbar title="Audit log">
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
          <h2 class="text-lg font-semibold">Audit log</h2>
          <p class="text-sm text-muted">
            Every time an admin opens a conversation, it is recorded here. Conversations
            with a private agent are not shown and cannot be opened.
          </p>
        </div>

        <UCard>
          <div class="grid gap-3 md:grid-cols-4">
            <UFormField label="Admin">
              <USelect v-model="filters.admin_email" :items="adminOptions" class="w-full" />
            </UFormField>
            <UFormField label="Agent">
              <USelect v-model="filters.agent_name" :items="agentOptions" class="w-full" />
            </UFormField>
            <UFormField label="From">
              <UInput v-model="filters.since" type="date" class="w-full" />
            </UFormField>
            <UFormField label="To">
              <UInput v-model="filters.until" type="date" class="w-full" />
            </UFormField>
          </div>
          <div v-if="hasFilters" class="mt-3">
            <UButton label="Clear filters" size="sm" color="neutral" variant="soft" @click="clearFilters" />
          </div>
        </UCard>

        <div v-if="loading" class="flex justify-center py-10">
          <UIcon name="i-lucide-loader-circle" class="size-5 animate-spin text-muted" />
        </div>

        <div
          v-else-if="!views.length"
          class="rounded-lg border border-dashed p-6 text-sm text-muted"
        >
          {{ hasFilters ? 'No conversation views match these filters.' : 'No conversation views recorded yet.' }}
        </div>

        <div v-else class="space-y-2">
          <div
            v-for="view in views"
            :key="view.id"
            class="rounded-lg border border-default p-3"
          >
            <div class="flex flex-wrap items-center justify-between gap-2">
              <p class="text-sm font-medium">
                {{ view.agent_name }} · {{ view.conversation_title || 'Untitled conversation' }}
              </p>
              <p class="text-xs text-muted">{{ formatDate(view.viewed_at) }}</p>
            </div>
            <p class="text-xs text-muted">
              Opened by {{ view.admin_email }} · owner {{ view.owner_email }}
            </p>
          </div>
        </div>

        <div v-if="!loading && views.length" class="flex flex-wrap items-center justify-between gap-2">
          <p class="text-sm text-muted">Showing {{ views.length }} of {{ total }}</p>
          <UButton
            v-if="views.length < total"
            label="Load more"
            size="sm"
            color="neutral"
            variant="soft"
            :loading="loadingMore"
            @click="loadMore"
          />
        </div>

        <section class="space-y-2">
          <div class="space-y-1">
            <h2 class="text-lg font-semibold">Admin actions</h2>
            <p class="text-sm text-muted">Connector changes and other admin writes.</p>
          </div>

          <div v-if="actionsLoading" class="flex justify-center py-6">
            <UIcon name="i-lucide-loader-circle" class="size-5 animate-spin text-muted" />
          </div>

          <div
            v-else-if="!actions.length"
            class="rounded-lg border border-dashed p-6 text-sm text-muted"
          >
            No admin actions recorded yet.
          </div>

          <div v-else class="space-y-2">
            <div
              v-for="event in actions"
              :key="event.id"
              class="rounded-lg border border-default p-3"
            >
              <div class="flex flex-wrap items-center justify-between gap-2">
                <p class="text-sm font-medium">{{ event.action }} · {{ event.target || '—' }}</p>
                <p class="text-xs text-muted">{{ formatDate(event.created_at) }}</p>
              </div>
              <p class="text-xs text-muted">
                {{ event.actor_email || 'Scheduled job' }}<span v-if="event.detail"> · {{ event.detail }}</span>
              </p>
            </div>
          </div>
        </section>
      </div>
    </template>
  </UDashboardPanel>
</template>

<script setup lang="ts">
import type { components } from '~/types/api'

type AgentOut = components['schemas']['AgentOut']
type UserOut = components['schemas']['UserOut']
type AdminConversation = components['schemas']['AdminConversationOut']
type AdminConversationDetail = components['schemas']['AdminConversationDetail']
type AdminConversationPage = components['schemas']['AdminConversationPage']
type ChatMessage = components['schemas']['ChatMessageOut']
type DocumentRow = { id: string; title: string }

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
const documents = ref<DocumentRow[]>([])
const questionOpen = ref(false)
const questionBusy = ref(false)
// Reka Select forbids an empty string item value, so use a sentinel for "none".
const NO_DOCUMENT = '__none__'
const questionDraft = reactive({
  agentId: '',
  lang: 'en' as 'en' | 'fr',
  text: '',
  reference: '',
  expectedDocumentId: NO_DOCUMENT,
  expectAbsent: false,
})
const documentItems = computed(() => [
  { label: 'No expected document', value: NO_DOCUMENT },
  ...documents.value.map((doc) => ({ label: doc.title, value: doc.id })),
])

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

async function openQuestionModal(message: ChatMessage, index: number) {
  const detail = selected.value
  if (!detail) return
  if (!documents.value.length) {
    try {
      documents.value = await api<DocumentRow[]>('/admin/documents')
    } catch {
      // The admin can still create a question without an expected document.
    }
  }
  const messages = detail.messages ?? []
  const previousUser = [...messages.slice(0, index)]
    .reverse()
    .find((item) => item.role === 'user')
  const citedDocument = (message.citations ?? [])[0]?.document_id ?? ''
  questionDraft.agentId = detail.agent_id
  questionDraft.lang = 'en'
  questionDraft.text = previousUser?.content.trim() ?? ''
  questionDraft.reference = ''
  questionDraft.expectedDocumentId = documents.value.some((doc) => doc.id === citedDocument)
    ? citedDocument
    : NO_DOCUMENT
  questionDraft.expectAbsent = false
  questionOpen.value = true
}

async function createQuestion() {
  const text = questionDraft.text.trim()
  if (!text || !questionDraft.agentId || questionBusy.value) return
  questionBusy.value = true
  try {
    await api('/admin/evaluations/questions', {
      method: 'POST',
      body: {
        agent_id: questionDraft.agentId,
        lang: questionDraft.lang,
        text,
        reference_answer: questionDraft.reference.trim(),
        expected_document_id:
          questionDraft.expectedDocumentId && questionDraft.expectedDocumentId !== NO_DOCUMENT
            ? questionDraft.expectedDocumentId
            : null,
        expect_absent: questionDraft.expectAbsent,
      },
    })
    questionOpen.value = false
    toast.add({ title: 'Added to evaluation questions', color: 'success' })
  } catch {
    toast.add({ title: 'Could not add the evaluation question', color: 'error' })
  } finally {
    questionBusy.value = false
  }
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
                {{ item.agent_name }} ·
                {{ item.api_key_name ? `Public API · ${item.api_key_name}` : item.user_email || 'Public API' }} ·
                {{ formatDate(item.updated_at) }}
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
          {{ selected.agent_name }} ·
          {{ selected.api_key_name ? `Public API · ${selected.api_key_name}` : selected.user_email || 'Public API' }} ·
          {{ formatDate(selected.created_at) }}
        </p>
        <div v-if="!(selected.messages ?? []).length" class="text-sm text-muted">
          No messages yet.
        </div>
        <div
          v-for="(message, index) in selected.messages ?? []"
          :key="message.id"
          class="space-y-1"
        >
          <div class="flex flex-wrap items-center gap-2">
            <p class="text-xs font-medium uppercase text-muted">{{ message.role }}</p>
            <UBadge
              v-if="message.feedback === 'down'"
              color="error"
              variant="subtle"
              size="sm"
            >
              bad answer
            </UBadge>
            <UBadge
              v-else-if="message.feedback === 'up'"
              color="success"
              variant="subtle"
              size="sm"
            >
              good answer
            </UBadge>
          </div>
          <p class="whitespace-pre-wrap text-sm">{{ message.content }}</p>
          <p
            v-if="message.feedback === 'down' && message.feedback_note"
            class="rounded border border-error/30 bg-error/5 p-2 text-xs"
          >
            <span class="font-medium">User note:</span> {{ message.feedback_note }}
          </p>
          <UButton
            v-if="message.role === 'assistant' && message.feedback === 'down'"
            icon="i-lucide-clipboard-check"
            label="Turn into evaluation question"
            size="xs"
            color="neutral"
            variant="soft"
            @click="openQuestionModal(message, index)"
          />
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

  <UModal v-model:open="questionOpen" title="New evaluation question">
    <template #body>
      <div class="space-y-4">
        <UFormField label="Question">
          <UTextarea v-model="questionDraft.text" :rows="3" class="w-full" />
        </UFormField>
        <UFormField
          label="Reference answer"
          help="Correctness is scored against this answer. Leave it empty to check citations only."
        >
          <UTextarea v-model="questionDraft.reference" :rows="3" class="w-full" />
        </UFormField>
        <div class="grid gap-3 sm:grid-cols-2">
          <UFormField label="Expected document">
            <USelect
              v-model="questionDraft.expectedDocumentId"
              :items="documentItems"
              class="w-full"
            />
          </UFormField>
          <UFormField label="Test language">
            <USelect
              v-model="questionDraft.lang"
              :items="[
                { label: 'English', value: 'en' },
                { label: 'French', value: 'fr' },
              ]"
              class="w-full"
            />
          </UFormField>
        </div>
        <UCheckbox v-model="questionDraft.expectAbsent" label="Fact absent" />
      </div>
    </template>
    <template #footer>
      <div class="flex justify-end gap-2">
        <UButton
          color="neutral"
          variant="ghost"
          label="Cancel"
          @click="questionOpen = false"
        />
        <UButton
          label="Add question"
          :disabled="!questionDraft.text.trim()"
          :loading="questionBusy"
          @click="createQuestion"
        />
      </div>
    </template>
  </UModal>
</template>

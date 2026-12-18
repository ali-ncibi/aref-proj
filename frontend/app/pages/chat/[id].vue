<script setup lang="ts">
import type { components } from '~/types/api'
import type { Citation, QuotaSnapshot } from '~/composables/useChatStream'
import { formatQuotaLabel, quotaLevel, quotaWarning } from '~/composables/useQuotaLabel'

type ConversationDetail = components['schemas']['ConversationDetail']
type GrantedAgent = components['schemas']['GrantedAgent']

definePageMeta({ layout: 'chat' })

interface UiMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  citations?: Citation[]
  tools?: { name: string; state: 'running' | 'done'; preview?: string }[]
  feedback?: string
  feedbackNote?: string
}

interface PreviewSource {
  documentId: string
  title: string
  page: number | null
  snippet: string
  boxes: Citation['boxes']
}

const route = useRoute()
const api = useApi()
const conversationId = computed(() => String(route.params.id))
const conversation = ref<ConversationDetail | null>(null)
const agents = ref<GrantedAgent[]>([])
const messages = ref<UiMessage[]>([])
const input = ref('')
const error = ref('')
const notFound = ref(false)
const quota = ref<QuotaSnapshot | null>(null)
const loading = ref(true)
const scroller = ref<HTMLElement | null>(null)
const previewOpen = ref(false)
const preview = ref<PreviewSource | null>(null)
const { streaming, send, stop } = useChatStream()

const agent = computed(() => agents.value.find((item) => item.id === conversation.value?.agent_id))

function toUi(message: components['schemas']['ChatMessageOut']): UiMessage {
  return {
    id: message.id,
    role: message.role === 'assistant' ? 'assistant' : 'user',
    content: message.content,
    citations: message.citations,
    feedback: message.feedback,
    feedbackNote: message.feedback_note,
    tools: (message.tool_calls || []).map((call) => ({
      name: String((call as { name?: string }).name ?? 'tool'),
      state: 'done' as const,
    })),
  }
}

async function load() {
  const data = await api<ConversationDetail>(`/conversations/${conversationId.value}`)
  conversation.value = data
  // A failed run still saves the message row; do not show an empty bubble.
  messages.value = data.messages
    .filter((message) => message.role !== 'assistant' || message.content.trim().length > 0)
    .map(toUi)
  await scrollDown()
}

async function scrollDown() {
  await nextTick()
  if (scroller.value) scroller.value.scrollTop = scroller.value.scrollHeight
}

function updateFeedback(message: UiMessage, payload: { feedback: string; feedbackNote: string }) {
  message.feedback = payload.feedback
  message.feedbackNote = payload.feedbackNote
}

function openCitation(citation: Citation) {
  preview.value = {
    documentId: citation.document_id,
    title: citation.title,
    page: citation.page ?? null,
    snippet: citation.snippet ?? '',
    boxes: citation.boxes ?? [],
  }
  previewOpen.value = true
}

// The open source lives in the URL, so a reload or a shared link lands on it.
async function syncQuery() {
  const source = previewOpen.value ? preview.value?.documentId : undefined
  const page = previewOpen.value && preview.value?.page ? String(preview.value.page) : undefined
  if (
    String(route.query.source ?? '') === String(source ?? '') &&
    String(route.query.page ?? '') === String(page ?? '')
  ) {
    return
  }
  const query = { ...route.query } as Record<string, string>
  if (source) query.source = source
  else delete query.source
  if (page) query.page = page
  else delete query.page
  await navigateTo({ path: `/chat/${conversationId.value}`, query, replace: true })
}

watch(previewOpen, () => void syncQuery())

function openFromQuery() {
  const source = route.query.source
  if (typeof source !== 'string') return
  const page = Number(route.query.page) || null
  const citation = messages.value
    .flatMap((message) => message.citations || [])
    .find((item) => item.document_id === source && (!page || item.page === page))
  if (citation) {
    openCitation(citation)
    return
  }
  preview.value = { documentId: source, title: 'Document', page, snippet: '', boxes: [] }
  previewOpen.value = true
}

onMounted(async () => {
  try {
    agents.value = await api<GrantedAgent[]>('/agents')
    await load()
    // Show the limit state before the first answer arrives.
    const granted = agents.value.find((item) => item.id === conversation.value?.agent_id)
    if (granted) {
      quota.value = {
        messages_used_today: granted.messages_used_today ?? 0,
        messages_limit: granted.daily_message_limit ?? null,
        tokens_used_this_month: granted.tokens_used_this_month ?? 0,
        tokens_limit: granted.monthly_token_limit ?? null,
        expires_at: granted.expires_at ?? null,
      }
    }
  } catch {
    notFound.value = true
    loading.value = false
    return
  }
  loading.value = false
  openFromQuery()

  // The new-chat page hands the first message over as a draft.
  const draft = route.query.draft
  if (typeof draft === 'string' && draft.trim()) {
    input.value = draft.trim()
    await navigateTo(`/chat/${conversationId.value}`, { replace: true })
    await submit()
  }
})

async function submit() {
  const content = input.value.trim()
  if (!content || streaming.value) return
  if (quotaState.value === 'full') {
    error.value = quotaWarning(quota.value)
    return
  }
  error.value = ''
  input.value = ''

  messages.value.push({
    id: `local-user-${Date.now()}`,
    role: 'user',
    content,
  })
  const reply: UiMessage = {
    id: `local-assistant-${Date.now()}`,
    role: 'assistant',
    content: '',
    tools: [],
  }
  messages.value.push(reply)
  await scrollDown()

  await send(conversationId.value, content, {
    onToken: (text) => {
      reply.content += text
      void scrollDown()
    },
    onToolStart: (name) => {
      reply.tools?.push({ name, state: 'running' })
    },
    onToolEnd: (name, _ok, preview) => {
      const tool = [...(reply.tools || [])].reverse().find((item) => item.name === name && item.state === 'running')
      if (tool) {
        tool.state = 'done'
        tool.preview = preview
      }
    },
    onCitations: (items) => {
      reply.citations = items
    },
    onQuota: (snapshot) => {
      quota.value = snapshot
    },
    onDone: (payload) => {
      if (payload.message_id) reply.id = payload.message_id
    },
    onError: (code, message) => {
      error.value =
        code === 'access_revoked'
          ? 'Your access to this agent was revoked. Ask an admin for a new grant.'
          : message
    },
  })

  // A good stream is already the saved answer. A failed or empty run is what
  // the server knows better, so reload only then.
  if (error.value || !reply.content.trim()) {
    try {
      await load()
    } catch {
      // keep the streamed answer on screen
    }
  }
}

const lastQuestion = computed(
  () => [...messages.value].reverse().find((message) => message.role === 'user')?.content ?? '',
)

async function regenerate() {
  if (!lastQuestion.value || streaming.value) return
  input.value = lastQuestion.value
  await submit()
}

const quotaLabel = computed(() => formatQuotaLabel(quota.value))
const quotaState = computed(() => quotaLevel(quota.value))
const warning = computed(() => quotaWarning(quota.value))
</script>

<template>
  <UDashboardPanel>
    <template #header>
              <UDashboardNavbar :title="conversation?.title || (notFound ? 'Conversation not found' : 'Chat')">
        <template #leading>
          <UDashboardSidebarCollapse />
        </template>
        <template #right>
          <div class="flex items-center gap-2">
            <UBadge
              v-if="quotaLabel"
              :color="quotaState === 'full' ? 'error' : quotaState === 'near' ? 'warning' : 'neutral'"
              variant="subtle"
            >
              {{ quotaLabel }}
            </UBadge>
            <UBadge v-if="agent?.name" color="primary" variant="subtle">{{ agent.name }}</UBadge>
            <UColorModeButton size="xs" />
          </div>
        </template>
      </UDashboardNavbar>
    </template>

    <template #body>
      <div ref="scroller" class="h-full overflow-y-auto">
        <div class="mx-auto w-full max-w-3xl space-y-5 p-4 pb-8">
          <div v-if="loading" class="flex justify-center py-10">
            <UIcon name="i-lucide-loader-circle" class="size-5 animate-spin text-muted" />
          </div>

          <div v-else-if="notFound" class="flex justify-center py-16">
            <div class="w-full max-w-lg rounded-lg border border-dashed p-8 text-center">
              <UIcon name="i-lucide-message-square-text" class="mx-auto size-8 text-muted" />
              <h2 class="mt-3 text-base font-semibold">Conversation not found</h2>
              <p class="mt-1 text-sm text-muted">
                This conversation does not exist, or you cannot open it.
              </p>
              <UButton
                class="mt-4"
                color="neutral"
                variant="soft"
                to="/chat"
                label="Back to chat"
              />
            </div>
          </div>

          <template v-else>
            <UAlert
              v-if="warning"
              :color="quotaState === 'full' ? 'error' : 'warning'"
              variant="soft"
              icon="i-lucide-gauge"
              :description="warning"
            />

            <div
              v-if="!messages.length"
              class="rounded-lg border border-dashed p-8 text-center text-sm text-muted"
            >
              Send the first message to start.
            </div>

            <ChatMessage
              v-for="(message, index) in messages"
              :key="message.id"
              :role="message.role"
              :content="message.content"
              :citations="message.citations"
              :tools="message.tools"
              :streaming="streaming && index === messages.length - 1 && message.role === 'assistant'"
              :last="!streaming && index === messages.length - 1 && message.role === 'assistant'"
              :conversation-id="conversationId"
              :message-id="message.id"
              :feedback="message.feedback"
              :feedback-note="message.feedbackNote"
              @preview="openCitation"
              @regenerate="regenerate"
              @feedback-saved="updateFeedback(message, $event)"
            />

            <div
              v-if="error"
              class="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-error/30 bg-error/5 p-3"
            >
              <span class="text-sm text-error">{{ error }}</span>
              <UButton
                v-if="lastQuestion && !streaming"
                icon="i-lucide-rotate-ccw"
                label="Retry"
                color="error"
                variant="soft"
                size="xs"
                @click="regenerate"
              />
            </div>
          </template>
        </div>
      </div>
    </template>

    <template v-if="!notFound" #footer>
      <div class="mx-auto w-full max-w-3xl p-4">
        <UChatPrompt
          v-model="input"
          :status="streaming ? 'streaming' : 'ready'"
          placeholder="Ask a question about your documents…"
          @submit="submit"
        >
          <UChatPromptSubmit
            :status="streaming ? 'streaming' : 'ready'"
            @stop="stop"
          />
        </UChatPrompt>
      </div>
    </template>
  </UDashboardPanel>

  <ChatDocumentPreview
    v-model:open="previewOpen"
    :document-id="preview?.documentId ?? ''"
    :title="preview?.title ?? ''"
    :page="preview?.page ?? null"
    :snippet="preview?.snippet ?? ''"
    :boxes="preview?.boxes ?? []"
  />
</template>

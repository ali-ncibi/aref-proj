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
}

const route = useRoute()
const api = useApi()
const conversationId = computed(() => String(route.params.id))
const conversation = ref<ConversationDetail | null>(null)
const agents = ref<GrantedAgent[]>([])
const messages = ref<UiMessage[]>([])
const input = ref('')
const error = ref('')
const quota = ref<QuotaSnapshot | null>(null)
const loading = ref(true)
const scroller = ref<HTMLElement | null>(null)
const { streaming, send, stop } = useChatStream()

const agent = computed(() => agents.value.find((item) => item.id === conversation.value?.agent_id))

function toUi(message: components['schemas']['ChatMessageOut']): UiMessage {
  return {
    id: message.id,
    role: message.role === 'assistant' ? 'assistant' : 'user',
    content: message.content,
    citations: message.citations,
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
    error.value = 'This conversation is not available.'
  } finally {
    loading.value = false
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
    onError: (code, message) => {
      error.value =
        code === 'access_revoked'
          ? 'Your access to this agent was revoked. Ask an admin for a new grant.'
          : message
    },
  })

  // The server is the source of truth: reload instead of trusting local state.
  try {
    await load()
  } catch {
    // keep the streamed answer on screen
  }
}

const quotaLabel = computed(() => formatQuotaLabel(quota.value))
const quotaState = computed(() => quotaLevel(quota.value))
const warning = computed(() => quotaWarning(quota.value))
</script>

<template>
  <UDashboardPanel>
    <template #header>
      <UDashboardNavbar :title="conversation?.title || 'Chat'">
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
          </div>
        </template>
      </UDashboardNavbar>
    </template>

    <template #body>
      <div ref="scroller" class="h-full overflow-y-auto">
        <div class="mx-auto w-full max-w-3xl space-y-5 p-4 pb-8">
          <UAlert
            v-if="warning"
            :color="quotaState === 'full' ? 'error' : 'warning'"
            variant="soft"
            icon="i-lucide-gauge"
            :description="warning"
          />

          <div v-if="loading" class="flex justify-center py-10">
            <UIcon name="i-lucide-loader-circle" class="size-5 animate-spin text-muted" />
          </div>

          <div
            v-else-if="!messages.length"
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
          />

          <UAlert
            v-if="error"
            color="error"
            variant="soft"
            icon="i-lucide-triangle-alert"
            :description="error"
          />
        </div>
      </div>
    </template>

    <template #footer>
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
</template>

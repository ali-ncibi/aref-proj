<script setup lang="ts">
import type { components } from '~/types/api'
import {
  agentUsageLabel,
  agentUsageLevel,
  agentUsagePercent,
} from '~/composables/useQuotaLabel'

type GrantedAgent = components['schemas']['GrantedAgent']
type ConversationOut = components['schemas']['ConversationOut']

definePageMeta({ layout: 'chat' })

const api = useApi()
const agents = ref<GrantedAgent[]>([])
const selectedId = ref<string | undefined>(undefined)
const input = ref('')
const loading = ref(true)
const creating = ref(false)
const error = ref('')

const items = computed(() =>
  agents.value.map((agent) => ({
    label: agent.name,
    value: agent.id,
    description: agent.description || undefined,
    icon: 'i-lucide-bot',
  })),
)

const selected = computed(() => agents.value.find((agent) => agent.id === selectedId.value))

function usage(agent: GrantedAgent) {
  return {
    messages: agent.messages_used_today ?? 0,
    tokens: agent.tokens_used_this_month ?? 0,
  }
}

function limits(agent: GrantedAgent) {
  return {
    messages: agent.daily_message_limit ?? null,
    tokens: agent.monthly_token_limit ?? null,
  }
}

const usageLabel = computed(() =>
  selected.value ? agentUsageLabel(usage(selected.value), limits(selected.value)) : '',
)
const usageLevel = computed(() =>
  selected.value ? agentUsageLevel(usage(selected.value), limits(selected.value)) : 'ok',
)
const usagePercent = computed(() =>
  selected.value ? agentUsagePercent(usage(selected.value), limits(selected.value)) : 0,
)

onMounted(async () => {
  try {
    agents.value = await api<GrantedAgent[]>('/agents')
    // Start with the only agent selected; with more, the user chooses.
    selectedId.value = agents.value.length === 1 ? agents.value[0]?.id : undefined
  } catch {
    error.value = 'Could not load your agents.'
  } finally {
    loading.value = false
  }
})

async function submit() {
  const content = input.value.trim()
  if (!content || creating.value) return
  if (!selected.value) {
    error.value = 'Choose an agent first.'
    return
  }
  if (usageLevel.value === 'full') {
    error.value = 'You reached the limit for this agent.'
    return
  }
  error.value = ''
  creating.value = true
  try {
    const conversation = await api<ConversationOut>('/conversations', {
      method: 'POST',
      body: { agent_id: selected.value.id, title: content.slice(0, 80) },
    })
    input.value = ''
    await navigateTo({ path: `/chat/${conversation.id}`, query: { draft: content } })
  } catch (err: unknown) {
    const detail = (err as { data?: { detail?: { message?: string } } }).data?.detail
    error.value = detail?.message || 'Could not start this conversation.'
  } finally {
    creating.value = false
  }
}
</script>

<template>
  <UDashboardPanel>
    <template #header>
      <UDashboardNavbar title="New conversation">
        <template #leading>
          <UDashboardSidebarCollapse />
        </template>
        <template #right>
          <UColorModeButton size="xs" />
        </template>
      </UDashboardNavbar>
    </template>

    <template #body>
      <div class="flex h-full flex-col items-center justify-center px-4 py-6">
        <div class="w-full max-w-2xl">
          <div class="mb-6 text-center">
            <div
              class="mx-auto flex size-12 items-center justify-center rounded-2xl bg-primary/10 text-primary"
            >
              <UIcon name="i-lucide-sparkles" class="size-6" />
            </div>
            <h1 class="mt-4 text-xl font-semibold">How can I help you?</h1>
            <p class="mx-auto mt-1 max-w-md text-sm text-muted">
              Choose an agent, then ask a question about your documents.
            </p>
          </div>

          <UAlert v-if="error" color="error" variant="soft" :description="error" class="mb-3" />

          <div v-if="loading" class="flex justify-center py-10">
            <UIcon name="i-lucide-loader-circle" class="size-5 animate-spin text-muted" />
          </div>

          <div v-else-if="!agents.length" class="rounded-lg border border-dashed p-8 text-center">
            <UIcon name="i-lucide-bot" class="mx-auto size-8 text-muted" />
            <p class="mt-2 text-sm text-muted">No agents are available for you yet.</p>
            <p class="mt-1 text-sm text-muted">Ask an admin to grant you an agent.</p>
          </div>

          <template v-else>
            <UChatPrompt
              v-model="input"
              :status="creating ? 'submitted' : 'ready'"
              :rows="2"
              placeholder="Ask a question about your documents…"
              @submit="submit"
            >
              <UChatPromptSubmit :status="creating ? 'submitted' : 'ready'" />

              <template #footer>
                <div class="flex w-full flex-wrap items-center justify-between gap-2">
                  <USelect
                    v-model="selectedId"
                    :items="items"
                    placeholder="Choose an agent"
                    icon="i-lucide-bot"
                    size="sm"
                    variant="soft"
                    color="neutral"
                    class="max-w-56"
                    :content="{ align: 'start', sideOffset: 8 }"
                  />

                  <div v-if="usageLabel" class="flex min-w-0 items-center gap-2">
                    <div class="hidden h-1.5 w-16 overflow-hidden rounded bg-elevated/60 sm:block">
                      <div
                        class="h-full rounded"
                        :class="
                          usageLevel === 'full'
                            ? 'bg-error'
                            : usageLevel === 'near'
                              ? 'bg-warning'
                              : 'bg-primary'
                        "
                        :style="{ width: `${usagePercent}%` }"
                      />
                    </div>
                    <span class="truncate text-xs text-muted">{{ usageLabel }}</span>
                  </div>
                </div>
              </template>
            </UChatPrompt>

            <p class="mt-3 text-center text-xs text-muted">
              Press Enter to send. The conversation keeps the agent you choose here.
            </p>
          </template>
        </div>
      </div>
    </template>
  </UDashboardPanel>
</template>

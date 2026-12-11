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
const loading = ref(true)
const creating = ref<string | null>(null)
const error = ref('')

onMounted(async () => {
  try {
    agents.value = await api<GrantedAgent[]>('/agents')
  } catch {
    error.value = 'Could not load your agents.'
  } finally {
    loading.value = false
  }
})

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

async function start(agent: GrantedAgent) {
  creating.value = agent.id
  error.value = ''
  try {
    const conversation = await api<ConversationOut>('/conversations', {
      method: 'POST',
      body: { agent_id: agent.id, title: agent.name },
    })
    await navigateTo(`/chat/${conversation.id}`)
  } catch (err: unknown) {
    const detail = (err as { data?: { detail?: { message?: string } } }).data?.detail
    error.value = detail?.message || 'Could not start a conversation with this agent.'
  } finally {
    creating.value = null
  }
}
</script>

<template>
  <UDashboardPanel>
    <template #header>
      <UDashboardNavbar title="Agents">
        <template #leading>
          <UDashboardSidebarCollapse />
        </template>
      </UDashboardNavbar>
    </template>

    <template #body>
      <div class="mx-auto w-full max-w-3xl p-6">
        <p class="mb-4 text-sm text-muted">
          Choose an agent. You only see the agents an admin granted to you.
        </p>

        <UAlert v-if="error" color="error" variant="soft" :description="error" class="mb-4" />

        <div v-if="loading" class="flex justify-center py-10">
          <UIcon name="i-lucide-loader-circle" class="size-5 animate-spin text-muted" />
        </div>

        <div v-else-if="!agents.length" class="rounded-lg border border-dashed p-8 text-center">
          <UIcon name="i-lucide-bot" class="mx-auto size-8 text-muted" />
          <p class="mt-2 text-sm text-muted">No agents are available for you yet.</p>
        </div>

        <div v-else class="grid gap-3 sm:grid-cols-2">
          <UCard v-for="agent in agents" :key="agent.id">
            <div class="flex items-start justify-between gap-3">
              <div>
                <p class="font-medium">{{ agent.name }}</p>
                <p class="mt-1 line-clamp-3 text-sm text-muted">
                  {{ agent.description || 'No description.' }}
                </p>
              </div>
              <UIcon name="i-lucide-bot" class="size-5 shrink-0 text-primary" />
            </div>

            <div class="mt-3 flex flex-wrap gap-1">
              <UBadge v-if="agent.daily_message_limit" color="neutral" variant="subtle">
                {{ agent.daily_message_limit }} messages/day
              </UBadge>
              <UBadge v-if="agent.monthly_token_limit" color="neutral" variant="subtle">
                {{ agent.monthly_token_limit }} tokens/month
              </UBadge>
              <UBadge v-if="agent.expires_at" color="warning" variant="subtle">
                until {{ new Date(agent.expires_at).toLocaleDateString() }}
              </UBadge>
            </div>

            <div v-if="agent.daily_message_limit || agent.monthly_token_limit" class="mt-3 space-y-1">
              <div class="flex items-center justify-between gap-2 text-xs">
                <span class="truncate text-muted">
                  {{ agentUsageLabel(usage(agent), limits(agent)) }}
                </span>
                <UBadge
                  v-if="agentUsageLevel(usage(agent), limits(agent)) !== 'ok'"
                  :color="agentUsageLevel(usage(agent), limits(agent)) === 'full' ? 'error' : 'warning'"
                  variant="subtle"
                  size="sm"
                >
                  {{ agentUsageLevel(usage(agent), limits(agent)) === 'full' ? 'limit reached' : 'near limit' }}
                </UBadge>
              </div>
              <div class="h-1.5 overflow-hidden rounded bg-elevated/40">
                <div
                  class="h-full rounded"
                  :class="
                    agentUsageLevel(usage(agent), limits(agent)) === 'full'
                      ? 'bg-error'
                      : agentUsageLevel(usage(agent), limits(agent)) === 'near'
                        ? 'bg-warning'
                        : 'bg-primary'
                  "
                  :style="{ width: `${agentUsagePercent(usage(agent), limits(agent))}%` }"
                />
              </div>
            </div>

            <UButton
              class="mt-4"
              label="Start chat"
              icon="i-lucide-arrow-right"
              trailing
              :loading="creating === agent.id"
              @click="start(agent)"
            />
          </UCard>
        </div>
      </div>
    </template>
  </UDashboardPanel>
</template>

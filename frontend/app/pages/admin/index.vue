<script setup lang="ts">
import { formatDate, formatMoney, formatNumber } from '~/utils/format'

definePageMeta({ middleware: 'admin', layout: 'admin' })

const includeEvaluations = ref(false)

const {
  loading,
  agentId,
  days,
  conversations,
  conversationTotal,
  startedTotal,
  rangeLabel,
  agentItems,
  runs,
  tokens,
  cost,
  series,
  agentRows,
  userRows,
} = useUsageReport({ includeEvaluations, conversationLimit: 5 })

const tokensNote = computed(() =>
  includeEvaluations.value
    ? 'Evaluation runs included; includes embeddings'
    : 'Evaluation runs left out; includes embeddings',
)

const maxAgentRuns = computed(() => Math.max(1, ...agentRows.value.map((row) => row.runs)))

function formatShortDate(value: string) {
  return formatDate(value, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}
</script>

<template>
  <UDashboardPanel>
    <template #header>
      <UDashboardNavbar title="Overview">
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
          <h2 class="text-lg font-semibold">Overview</h2>
          <p class="text-sm text-muted">Usage, agents and users at a glance.</p>
        </div>

        <div class="flex flex-wrap items-center gap-3">
          <USelect v-model="agentId" :items="agentItems" class="w-56" aria-label="Agent" />
          <UButtonGroup>
            <UButton
              v-for="option in [7, 30, 90]"
              :key="option"
              :label="`${option}d`"
              :color="days === option ? 'primary' : 'neutral'"
              :variant="days === option ? 'solid' : 'outline'"
              @click="days = option"
            />
          </UButtonGroup>
          <span class="text-xs text-muted">{{ rangeLabel }}</span>
          <div class="flex items-center gap-2 rounded-lg border border-default px-3 py-1.5">
            <USwitch v-model="includeEvaluations" size="sm" aria-label="Include evaluation runs" />
            <span class="text-sm">Include evaluation runs</span>
          </div>
        </div>

        <div v-if="loading" class="flex justify-center py-16">
          <UIcon name="i-lucide-loader-circle" class="size-5 animate-spin text-muted" />
        </div>

        <template v-else>
          <AdminUsageCards
            :conversations="conversationTotal"
            :started="startedTotal"
            :messages="runs"
            :tokens="tokens"
            :cost="cost"
            :days="days"
            :tokens-note="tokensNote"
          />

          <AdminUsageChart :series="series" />

          <div class="grid gap-3 lg:grid-cols-5">
            <UCard class="lg:col-span-2">
              <template #header>
                <p class="text-sm font-medium">Recent conversations</p>
              </template>

              <div v-if="!conversations.length" class="py-10 text-center text-sm text-muted">
                No conversations in this period.
              </div>

              <div v-else class="space-y-3">
                <div v-for="item in conversations" :key="item.id" class="space-y-0.5">
                  <p class="truncate text-sm font-medium">
                    {{ item.title || 'Untitled conversation' }}
                  </p>
                  <p class="truncate text-xs text-muted">
                    {{ item.agent_name }} · {{ formatShortDate(item.updated_at) }}
                  </p>
                </div>
              </div>
            </UCard>

            <UCard class="lg:col-span-3">
              <template #header>
                <div class="flex flex-wrap items-center justify-between gap-2">
                  <p class="text-sm font-medium">Messages per agent</p>
                  <p class="text-xs text-muted">{{ agentRows.length }} in use</p>
                </div>
              </template>

              <div v-if="!agentRows.length" class="py-10 text-center text-sm text-muted">
                No agent answered in this period.
              </div>

              <div v-else class="space-y-3">
                <div
                  v-for="row in agentRows"
                  :key="row.name"
                  class="grid grid-cols-[9rem_1fr] items-center gap-3"
                >
                  <div class="min-w-0">
                    <p class="truncate text-xs text-muted">{{ row.name }}</p>
                    <p class="truncate text-[11px] text-muted">
                      {{ formatNumber(row.tokens) }} tokens · {{ formatMoney(row.cost) }}
                    </p>
                  </div>
                  <div class="flex items-center gap-2">
                    <div class="h-4 flex-1 overflow-hidden rounded bg-elevated/40">
                      <div
                        class="h-full rounded bg-primary"
                        :style="{ width: `${(row.runs / maxAgentRuns) * 100}%` }"
                      />
                    </div>
                    <span class="w-10 text-end text-xs text-muted">{{ formatNumber(row.runs) }}</span>
                  </div>
                </div>
              </div>
            </UCard>
          </div>

          <AdminUsageByUser :rows="userRows" />
        </template>
      </div>
    </template>
  </UDashboardPanel>
</template>

<script setup lang="ts">
import { formatMoney as money, formatNumber as nf } from '~/utils/format'

defineProps<{
  rows: { email: string; runs: number; tokens: number; cost: number | null }[]
}>()
</script>

<template>
  <UCard>
    <template #header>
      <div class="flex flex-wrap items-center justify-between gap-2">
        <p class="text-sm font-medium">Usage by user</p>
        <p class="text-xs text-muted">Top 10 by messages</p>
      </div>
    </template>

    <div v-if="!rows.length" class="py-10 text-center text-sm text-muted">
      No user sent a message in this period.
    </div>

    <div v-else class="space-y-2">
      <div
        class="grid grid-cols-[minmax(0,1fr)_4rem_6rem_5rem] items-center gap-3 text-xs text-muted"
      >
        <span>User</span>
        <span class="text-end">Messages</span>
        <span class="text-end">Tokens</span>
        <span class="text-end">Est. cost</span>
      </div>
      <div
        v-for="(row, index) in rows"
        :key="row.email || `deleted-${index}`"
        class="grid grid-cols-[minmax(0,1fr)_4rem_6rem_5rem] items-center gap-3 border-t border-default pt-2 text-sm"
      >
        <span class="truncate">{{ row.email || 'Deleted user' }}</span>
        <span class="text-end text-muted">{{ nf(row.runs) }}</span>
        <span class="text-end text-muted">{{ nf(row.tokens) }}</span>
        <span class="text-end text-muted">{{ money(row.cost) }}</span>
      </div>
    </div>
  </UCard>
</template>

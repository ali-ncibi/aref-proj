<script setup lang="ts">
defineProps<{
  conversations: number
  started: number
  messages: number
  tokens: number
  cost: number | null
  days: number
  tokensNote?: string
}>()

const numberFormat = new Intl.NumberFormat()

function nf(value: number) {
  return numberFormat.format(value)
}

function money(value: number | null) {
  if (value === null) return '—'
  if (value > 0 && value < 0.01) return '<$0.01'
  return `$${value.toFixed(2)}`
}
</script>

<template>
  <div class="grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
    <div class="rounded-xl border border-primary/30 bg-primary/5 p-4">
      <p class="text-xs font-medium uppercase tracking-wide text-muted">Conversations</p>
      <p class="mt-2 text-3xl font-semibold">{{ nf(conversations) }}</p>
      <p class="mt-1 text-xs text-muted">{{ nf(started) }} with at least one message</p>
    </div>
    <div class="rounded-xl border border-default p-4">
      <p class="text-xs font-medium uppercase tracking-wide text-muted">
        Messages per started chat
      </p>
      <p class="mt-2 text-3xl font-semibold">
        {{ started ? (messages / started).toFixed(1) : '—' }}
      </p>
      <p class="mt-1 text-xs text-muted">
        {{ nf(messages) }} messages in {{ nf(started) }} started chats
      </p>
    </div>
    <div class="rounded-xl border border-default p-4">
      <p class="text-xs font-medium uppercase tracking-wide text-muted">Messages</p>
      <p class="mt-2 text-3xl font-semibold">{{ nf(messages) }}</p>
      <p class="mt-1 text-xs text-muted">In the last {{ days }} days</p>
    </div>
    <div class="rounded-xl border border-default p-4">
      <p class="text-xs font-medium uppercase tracking-wide text-muted">Tokens</p>
      <p class="mt-2 text-3xl font-semibold">{{ nf(tokens) }}</p>
      <p class="mt-1 text-xs text-muted">{{ tokensNote ?? 'Prompt, completion and embedding' }}</p>
    </div>
    <div class="rounded-xl border border-default p-4">
      <p class="text-xs font-medium uppercase tracking-wide text-muted">Est. cost</p>
      <p class="mt-2 text-3xl font-semibold">{{ money(cost) }}</p>
      <p class="mt-1 text-xs text-muted">Set on the default LLM and embedding providers</p>
    </div>
  </div>
</template>

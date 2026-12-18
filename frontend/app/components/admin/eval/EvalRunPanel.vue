<script setup lang="ts">
import type { components } from '~/types/api'

import EvalResultCard from '~/components/admin/EvalResultCard.vue'
import { evalStatusColor } from '~/utils/status'

type EvalRun = components['schemas']['EvalRunOut']
type EvalResult = components['schemas']['EvalResultOut']

const props = defineProps<{
  run: EvalRun | null
  results: EvalResult[]
  running: boolean
  starting: boolean
  stopping: boolean
  progress: number
  canStart: boolean
  selectedCount: number
  questionCount: number
}>()

const emit = defineEmits<{
  add: []
  'download-questions': []
  start: []
  stop: []
  download: [results: EvalResult[], run: EvalRun | null]
  saved: [result: EvalResult]
}>()

function accuracyLabel(run: EvalRun | null | undefined) {
  if (!run || !run.scored) return ''
  const pct = Math.round((run.correct / run.scored) * 100)
  return `Answer accuracy ${run.correct}/${run.scored} (${pct}%)`
}

function retrievalLabel(run: EvalRun | null | undefined) {
  if (!run || !run.retrieval_total) return ''
  const pct = Math.round((run.retrieval_hits / run.retrieval_total) * 100)
  return `Retrieval hit rate (recall) ${run.retrieval_hits}/${run.retrieval_total} (${pct}%)`
}
</script>

<template>
  <div class="flex flex-wrap items-center justify-between gap-3">
    <div class="flex gap-2">
      <UButton
        icon="i-lucide-plus"
        label="Add question"
        color="neutral"
        variant="outline"
        @click="emit('add')"
      />
      <UButton
        icon="i-lucide-download"
        label="Download questions"
        color="neutral"
        variant="ghost"
        @click="emit('download-questions')"
      />
    </div>
    <div class="text-right">
      <UButton
        icon="i-lucide-play"
        :label="props.running ? 'Running…' : 'Run test'"
        :loading="props.starting || props.running"
        :disabled="!props.canStart || props.running"
        @click="emit('start')"
      />
      <p class="mt-1 text-xs text-muted">
        {{ props.selectedCount }} of {{ props.questionCount }} selected · max 50 per run
      </p>
    </div>
  </div>

  <div v-if="props.run" class="space-y-3 rounded-lg border border-default p-4">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div class="flex flex-wrap items-center gap-2 text-sm">
        <UBadge :color="evalStatusColor(props.run.status)" variant="subtle" size="sm">
          {{ props.run.status }}
        </UBadge>
        <span class="text-muted">
          {{ props.results.length }} of {{ props.run.total }} answered ·
          {{ props.run.succeeded }} passed · {{ props.run.failed }} failed
        </span>
      </div>
      <UButton
        v-if="props.running"
        icon="i-lucide-square"
        label="Stop"
        color="error"
        variant="outline"
        size="sm"
        :loading="props.stopping"
        @click="emit('stop')"
      />
      <UButton
        v-else
        icon="i-lucide-download"
        label="Download results"
        color="neutral"
        variant="ghost"
        size="sm"
        @click="emit('download', props.results, props.run)"
      />
    </div>
    <UProgress :model-value="props.progress" />
    <p
      v-if="accuracyLabel(props.run) || retrievalLabel(props.run)"
      class="text-xs text-muted"
    >
      <span v-if="accuracyLabel(props.run)">{{ accuracyLabel(props.run) }}</span>
      <span v-if="accuracyLabel(props.run) && retrievalLabel(props.run)"> · </span>
      <span v-if="retrievalLabel(props.run)">{{ retrievalLabel(props.run) }}</span>
    </p>
    <p v-if="props.run.error" class="text-sm text-red-700 dark:text-red-400">
      {{ props.run.error }}
    </p>
  </div>

  <div v-if="props.results.length" class="space-y-2">
    <div class="flex items-center justify-between">
      <p class="text-sm font-medium">Results</p>
      <UButton
        v-if="!props.running"
        icon="i-lucide-download"
        label="Download results"
        size="xs"
        color="neutral"
        variant="ghost"
        @click="emit('download', props.results, props.run)"
      />
    </div>
    <EvalResultCard
      v-for="(result, index) in props.results"
      :key="result.id"
      :result="result"
      :number="index + 1"
      @saved="emit('saved', $event)"
    />
  </div>
</template>

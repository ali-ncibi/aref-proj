<script setup lang="ts">
import type { components } from '~/types/api'

import EvalResultCard from '~/components/admin/EvalResultCard.vue'
import { formatDate } from '~/utils/format'
import { evalStatusColor } from '~/utils/status'

type EvalRun = components['schemas']['EvalRunOut']
type EvalResult = components['schemas']['EvalResultOut']

const props = defineProps<{
  histRun: EvalRun | null
  histRuns: EvalRun[]
  histResults: EvalResult[]
  histTotal: number
  histPage: number
  histPages: number
  histResultTotal: number
  histResultPage: number
  histResultPages: number
  pageRuns: number
  pageResults: number
}>()

const emit = defineEmits<{
  open: [run: EvalRun]
  back: []
  'change-page': [delta: number]
  'change-result-page': [delta: number]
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
  <div v-if="!props.histRun" class="space-y-3">
    <div
      v-if="!props.histRuns.length"
      class="rounded-lg border border-dashed p-8 text-center text-sm text-muted"
    >
      No evaluation runs yet for this agent.
    </div>
    <div v-else class="space-y-2">
      <button
        v-for="run in props.histRuns"
        :key="run.id"
        type="button"
        class="flex w-full flex-wrap items-center gap-3 rounded-lg border border-default p-3 text-start hover:bg-elevated/50"
        @click="emit('open', run)"
      >
        <UBadge :color="evalStatusColor(run.status)" variant="subtle" size="sm">
          {{ run.status }}
        </UBadge>
        <span class="flex-1 text-sm">{{ formatDate(run.started_at) }}</span>
        <span class="text-xs text-muted">{{ run.lang.toUpperCase() }}</span>
        <span class="text-xs text-muted">{{ run.total }} questions</span>
        <span class="text-xs text-success">{{ run.succeeded }} passed</span>
        <span class="text-xs text-red-700 dark:text-red-400">{{ run.failed }} failed</span>
        <span v-if="run.scored" class="text-xs text-muted">
          {{ run.correct }}/{{ run.scored }} correct
        </span>
        <span v-if="run.retrieval_total" class="text-xs text-muted">
          {{ run.retrieval_hits }}/{{ run.retrieval_total }} retrieved
        </span>
        <UIcon name="i-lucide-chevron-right" class="size-4 text-muted" />
      </button>
    </div>
    <div v-if="props.histTotal > props.pageRuns" class="flex items-center justify-between text-sm">
      <UButton
        label="Previous"
        size="xs"
        color="neutral"
        variant="ghost"
        :disabled="props.histPage === 0"
        @click="emit('change-page', -1)"
      />
      <span class="text-xs text-muted">Page {{ props.histPage + 1 }} of {{ props.histPages }}</span>
      <UButton
        label="Next"
        size="xs"
        color="neutral"
        variant="ghost"
        :disabled="props.histPage + 1 >= props.histPages"
        @click="emit('change-page', 1)"
      />
    </div>
  </div>

  <div v-else class="space-y-3">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div class="flex items-center gap-2">
        <UButton
          icon="i-lucide-arrow-left"
          label="All runs"
          size="xs"
          color="neutral"
          variant="ghost"
          @click="emit('back')"
        />
        <UBadge :color="evalStatusColor(props.histRun.status)" variant="subtle" size="sm">
          {{ props.histRun.status }}
        </UBadge>
        <span class="text-sm text-muted">{{ formatDate(props.histRun.started_at) }}</span>
      </div>
      <UButton
        icon="i-lucide-download"
        label="Download results"
        size="xs"
        color="neutral"
        variant="ghost"
        @click="emit('download', props.histResults, props.histRun)"
      />
    </div>
    <p class="text-sm text-muted">
      {{ props.histRun.total }} questions · {{ props.histRun.succeeded }} passed ·
      {{ props.histRun.failed }} failed
    </p>
    <p v-if="accuracyLabel(props.histRun) || retrievalLabel(props.histRun)" class="text-xs text-muted">
      <span v-if="accuracyLabel(props.histRun)">{{ accuracyLabel(props.histRun) }}</span>
      <span v-if="accuracyLabel(props.histRun) && retrievalLabel(props.histRun)"> · </span>
      <span v-if="retrievalLabel(props.histRun)">{{ retrievalLabel(props.histRun) }}</span>
    </p>
    <p v-if="props.histRun.error" class="text-sm text-red-700 dark:text-red-400">
      {{ props.histRun.error }}
    </p>

    <EvalResultCard
      v-for="(result, index) in props.histResults"
      :key="result.id"
      :result="result"
      :number="props.histResultPage * props.pageResults + index + 1"
      @saved="emit('saved', $event)"
    />

    <div
      v-if="props.histResultTotal > props.pageResults"
      class="flex items-center justify-between text-sm"
    >
      <UButton
        label="Previous"
        size="xs"
        color="neutral"
        variant="ghost"
        :disabled="props.histResultPage === 0"
        @click="emit('change-result-page', -1)"
      />
      <span class="text-xs text-muted">
        Page {{ props.histResultPage + 1 }} of {{ props.histResultPages }}
      </span>
      <UButton
        label="Next"
        size="xs"
        color="neutral"
        variant="ghost"
        :disabled="props.histResultPage + 1 >= props.histResultPages"
        @click="emit('change-result-page', 1)"
      />
    </div>
  </div>
</template>

<script setup lang="ts">
import type { components } from '~/types/api'

import { renderMarkdown } from '~/composables/useMarkdown'
import { apiErrorMessage } from '~/utils/apiError'

type EvalResult = components['schemas']['EvalResultOut']

const props = defineProps<{
  result: EvalResult
  number: number
}>()

const emit = defineEmits<{
  saved: [result: EvalResult]
}>()

const api = useApi()
const toast = useToast()

const open = ref(false)
const feedback = ref(props.result.feedback)
const notes = ref(props.result.notes)
const saving = ref(false)

watch(
  () => props.result.id,
  () => {
    open.value = false
    feedback.value = props.result.feedback
    notes.value = props.result.notes
  },
)

watch(
  () => [props.result.feedback, props.result.notes] as const,
  ([value, note]) => {
    if (!saving.value) {
      feedback.value = value
      notes.value = note
    }
  },
)

const rendered = computed(() => renderMarkdown(props.result.answer))
const duration = computed(() => `${(props.result.duration_ms / 1000).toFixed(1)} s`)
const referenceAnswer = computed(() => props.result.reference_answer?.trim() ?? '')
const citations = computed(() => props.result.citations ?? [])
const tools = computed(() =>
  (props.result.tools ?? [])
    .map((tool) => String((tool as { name?: string }).name ?? ''))
    .filter(Boolean),
)

function citationNumber(citation: Record<string, unknown>, index: number) {
  const number = citation.number
  return typeof number === 'number' ? number : index + 1
}

function citationLabel(citation: Record<string, unknown>) {
  return String(citation.title ?? '')
}

function citationPage(citation: Record<string, unknown>) {
  const page = citation.page
  return typeof page === 'number' ? `— page ${page}` : ''
}

function checkLabel(method: string) {
  if (method === 'exact') return 'Exact match'
  if (method === 'numeric') return 'Numeric match'
  if (method === 'model') return 'Model check'
  return method
}

async function rate(value: 'up' | 'down') {
  if (saving.value) return
  saving.value = true
  try {
    const saved = await api<EvalResult>(`/admin/evaluations/results/${props.result.id}`, {
      method: 'PATCH',
      body: { feedback: value, notes: notes.value },
    })
    feedback.value = saved.feedback
    notes.value = saved.notes
    emit('saved', saved)
  } catch (error) {
    toast.add({ title: apiErrorMessage(error, 'Could not save the feedback'), color: 'error' })
  } finally {
    saving.value = false
  }
}

async function saveNotes() {
  if (feedback.value !== 'down' || saving.value) return
  saving.value = true
  try {
    const saved = await api<EvalResult>(`/admin/evaluations/results/${props.result.id}`, {
      method: 'PATCH',
      body: { feedback: 'down', notes: notes.value },
    })
    feedback.value = saved.feedback
    notes.value = saved.notes
    emit('saved', saved)
    toast.add({ title: 'Feedback saved', color: 'success' })
  } catch (error) {
    toast.add({ title: apiErrorMessage(error, 'Could not save the notes'), color: 'error' })
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <div class="rounded-lg border border-default">
    <button
      type="button"
      class="flex w-full items-start gap-3 p-3 text-start"
      @click="open = !open"
    >
      <UIcon
        :name="open ? 'i-lucide-chevron-down' : 'i-lucide-chevron-right'"
        class="mt-0.5 size-4 shrink-0 text-muted"
      />
      <UBadge :color="props.result.ok ? 'success' : 'error'" variant="subtle" size="sm">
        {{ props.result.ok ? 'passed' : 'failed' }}
      </UBadge>
      <span class="flex-1 text-sm">{{ props.number }}. {{ props.result.question }}</span>
      <span class="shrink-0 text-xs text-muted">{{ duration }}</span>
    </button>

    <div v-if="open" class="space-y-3 border-t border-default p-3">
      <div
        v-if="props.result.answer"
        class="prose prose-sm max-w-none text-sm dark:prose-invert"
        v-html="rendered"
      />
      <p v-else class="text-sm text-muted">No answer.</p>

      <div v-if="referenceAnswer" class="rounded border border-default p-2 text-xs">
        <p class="font-medium text-muted">Reference answer</p>
        <p class="mt-1 whitespace-pre-wrap break-words">{{ referenceAnswer }}</p>
      </div>

      <div
        v-if="typeof props.result.correct === 'boolean'"
        class="flex flex-wrap items-center gap-2 text-xs"
      >
        <UBadge :color="props.result.correct ? 'success' : 'error'" variant="subtle" size="sm">
          {{ props.result.correct ? 'correct' : 'wrong' }}
        </UBadge>
        <span v-if="props.result.score_method" class="text-muted">
          {{ checkLabel(props.result.score_method) }}
        </span>
        <span v-if="props.result.score_reason" class="text-muted">
          {{ props.result.score_reason }}
        </span>
      </div>
      <p v-else-if="referenceAnswer" class="text-xs text-muted">
        Correctness was not scored for this answer.
      </p>

      <div
        v-if="typeof props.result.retrieval_hit === 'boolean'"
        class="flex flex-wrap items-center gap-2 text-xs"
      >
        <UBadge
          :color="props.result.retrieval_hit ? 'success' : 'warning'"
          variant="subtle"
          size="sm"
        >
          retrieval {{ props.result.retrieval_hit ? 'hit' : 'miss' }}
        </UBadge>
        <span class="text-muted">
          Expected document
          {{ props.result.retrieval_hit ? 'was' : 'was not' }} retrieved.
        </span>
      </div>

      <p v-if="props.result.error" class="text-sm text-red-700 dark:text-red-400">
        {{ props.result.error }}
      </p>

      <div class="flex flex-wrap gap-x-6 gap-y-1 text-xs text-muted">
        <span>Time: {{ duration }}</span>
        <span v-if="tools.length">Tools: {{ tools.join(', ') }}</span>
        <span v-if="citations.length">Sources: {{ citations.length }}</span>
      </div>

      <div v-if="citations.length" class="space-y-1 text-xs text-muted">
        <p v-for="(citation, index) in citations" :key="index" class="truncate">
          [{{ citationNumber(citation, index) }}] {{ citationLabel(citation) }}
          {{ citationPage(citation) }}
        </p>
      </div>

      <div class="flex items-center gap-1">
        <UButton
          icon="i-lucide-thumbs-up"
          size="xs"
          :color="feedback === 'up' ? 'success' : 'neutral'"
          :variant="feedback === 'up' ? 'soft' : 'ghost'"
          aria-label="Good answer"
          :loading="saving"
          @click="rate('up')"
        />
        <UButton
          icon="i-lucide-thumbs-down"
          size="xs"
          :color="feedback === 'down' ? 'error' : 'neutral'"
          :variant="feedback === 'down' ? 'soft' : 'ghost'"
          aria-label="Problem answer"
          :loading="saving"
          @click="rate('down')"
        />
        <span v-if="feedback" class="text-xs text-muted">
          {{ feedback === 'up' ? 'Marked good' : 'Marked as a problem' }}
        </span>
      </div>

      <div v-if="feedback === 'down'" class="space-y-2">
        <UTextarea
          v-model="notes"
          :rows="3"
          class="w-full"
          placeholder="What was wrong, and what did you expect?"
        />
        <UButton size="xs" label="Save notes" :loading="saving" @click="saveNotes" />
      </div>
    </div>
  </div>
</template>

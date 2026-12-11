<script setup lang="ts">
import MarkdownIt from 'markdown-it'
import type { components } from '~/types/api'

type EvalResult = components['schemas']['EvalResultOut']

const props = defineProps<{
  result: EvalResult
  number: number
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
  () => props.result.feedback,
  (value) => {
    if (!saving.value) feedback.value = value
  },
)

const md = new MarkdownIt({ html: false, linkify: true, breaks: true })
const rendered = computed(() => md.render(props.result.answer || ''))
const duration = computed(() => `${(props.result.duration_ms / 1000).toFixed(1)} s`)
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
  } catch {
    toast.add({ title: 'Could not save the feedback', color: 'error' })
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
    toast.add({ title: 'Feedback saved', color: 'success' })
  } catch {
    toast.add({ title: 'Could not save the notes', color: 'error' })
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

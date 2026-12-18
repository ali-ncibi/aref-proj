<script setup lang="ts">
import { useCitationMarkdown } from '~/composables/useCitationMarkdown'
import type { Citation } from '~/composables/useChatStream'
import { apiErrorMessage } from '~/utils/apiError'

const props = defineProps<{
  role: 'user' | 'assistant'
  content: string
  citations?: Citation[]
  tools?: { name: string; state: 'running' | 'done'; preview?: string }[]
  streaming?: boolean
  last?: boolean
  conversationId?: string
  messageId?: string
  feedback?: string
  feedbackNote?: string
}>()

const emit = defineEmits<{
  preview: [citation: Citation]
  regenerate: []
  feedbackSaved: [payload: { feedback: string; feedbackNote: string }]
}>()

const { rendered, citationNumber, citationAnchor } = useCitationMarkdown(
  () => props.content,
  () => props.citations,
)

function citationAt(number: number) {
  return (props.citations || []).find(
    (citation, index) => (citation.number ?? index + 1) === number,
  )
}

// The [n] markers are raw HTML from markdown, so catch their clicks here.
function onContentClick(event: MouseEvent) {
  const target = event.target as HTMLElement | null
  const link = target?.closest('a.citation-ref')
  if (!link) return
  event.preventDefault()
  const number = Number((link.textContent || '').replace(/\D/g, ''))
  const citation = number ? citationAt(number) : undefined
  if (citation) emit('preview', citation)
}

const copied = ref(false)
const feedback = ref(props.feedback ?? '')
const feedbackNote = ref(props.feedbackNote ?? '')
const savingFeedback = ref(false)
const api = useApi()
const toast = useToast()

const canRate = computed(
  () =>
    props.role === 'assistant' &&
    Boolean(props.conversationId && props.messageId) &&
    !props.messageId?.startsWith('local-'),
)

watch(
  () => [props.messageId, props.feedback, props.feedbackNote] as const,
  ([, value, note]) => {
    feedback.value = value ?? ''
    feedbackNote.value = note ?? ''
  },
)

async function copyAnswer() {
  try {
    await navigator.clipboard.writeText(props.content)
    copied.value = true
    setTimeout(() => (copied.value = false), 1500)
  } catch {
    // The clipboard can be blocked; the answer stays selectable.
  }
}

async function saveFeedback(value: 'up' | 'down' | 'none', successTitle?: string) {
  if (!canRate.value || savingFeedback.value) return
  savingFeedback.value = true
  try {
    const saved = await api<{ feedback: string; feedback_note: string }>(
      `/conversations/${props.conversationId}/messages/${props.messageId}/feedback`,
      {
        method: 'PATCH',
        body: {
          feedback: value,
          note: value === 'down' ? feedbackNote.value : '',
        },
      },
    )
    feedback.value = saved.feedback
    feedbackNote.value = saved.feedback_note ?? ''
    emit('feedbackSaved', {
      feedback: feedback.value,
      feedbackNote: feedbackNote.value,
    })
    if (successTitle) toast.add({ title: successTitle, color: 'success' })
  } catch (error) {
    toast.add({ title: apiErrorMessage(error, 'Could not save the feedback'), color: 'error' })
  } finally {
    savingFeedback.value = false
  }
}

function rateAnswer(value: 'up' | 'down') {
  return saveFeedback(feedback.value === value ? 'none' : value)
}

function saveFeedbackNote() {
  if (feedback.value !== 'down') return
  return saveFeedback('down', 'Feedback saved')
}
</script>

<template>
  <div class="flex gap-3" :class="role === 'user' ? 'flex-row-reverse' : ''">
    <div
      class="mt-1 flex size-7 shrink-0 items-center justify-center rounded-full"
      :class="role === 'user' ? 'bg-primary/10 text-primary' : 'bg-elevated text-muted'"
    >
      <UIcon :name="role === 'user' ? 'i-lucide-user' : 'i-lucide-bot'" class="size-4" />
    </div>

    <div class="min-w-0 max-w-[85%] space-y-2">
      <div
        class="rounded-lg px-3 py-2 text-sm"
        :class="role === 'user' ? 'bg-primary/10' : 'bg-elevated'"
      >
        <div v-if="role === 'user'" class="whitespace-pre-wrap wrap-break-word">{{ content }}</div>
        <div
          v-else
          class="prose prose-sm max-w-none dark:prose-invert"
          @click="onContentClick"
          v-html="rendered"
        />
        <span v-if="streaming" class="ml-0.5 inline-block h-4 w-1.5 animate-pulse bg-current align-middle" />
      </div>

      <details
        v-for="(tool, index) in tools || []"
        :key="`${tool.name}-${index}`"
        class="rounded border border-muted px-2 py-1 text-xs text-muted"
      >
        <summary class="flex cursor-pointer items-center gap-2">
          <UIcon
            :name="tool.state === 'running' ? 'i-lucide-loader-circle' : 'i-lucide-wrench'"
            :class="tool.state === 'running' ? 'animate-spin' : ''"
            class="size-3.5"
          />
          <span>{{ tool.name }}</span>
          <span v-if="tool.state === 'running'">running…</span>
        </summary>
        <pre v-if="tool.preview" class="mt-1 whitespace-pre-wrap wrap-break-word">{{ tool.preview }}</pre>
      </details>

      <div v-if="citations?.length" class="flex flex-wrap gap-1">
        <button
          v-for="(citation, index) in citations"
          :id="citationAnchor(citationNumber(citation, index))"
          :key="`${citation.document_id}-${citation.page}-${citationNumber(citation, index)}`"
          type="button"
          class="inline-flex scroll-mt-4 items-center gap-1 rounded border border-muted px-1.5 py-0.5 text-xs text-muted transition hover:border-primary/40 hover:text-default focus-visible:border-primary focus-visible:text-default focus-visible:ring-2 focus-visible:ring-primary/30 focus-visible:outline-none target:border-primary target:text-default target:ring-2 target:ring-primary/30"
          @click="emit('preview', citation)"
        >
          <span class="font-semibold">[{{ citationNumber(citation, index) }}]</span>
          <UIcon name="i-lucide-file-text" class="size-3" />
          {{ citation.title }}
          <span v-if="citation.page"> · page {{ citation.page }}</span>
        </button>
      </div>

      <div v-if="role === 'assistant' && content.trim() && !streaming" class="flex gap-1">
        <UButton
          :icon="copied ? 'i-lucide-check' : 'i-lucide-copy'"
          :label="copied ? 'Copied' : 'Copy'"
          color="neutral"
          variant="ghost"
          size="xs"
          @click="copyAnswer"
        />
        <UButton
          v-if="last"
          icon="i-lucide-refresh-cw"
          label="Regenerate"
          color="neutral"
          variant="ghost"
          size="xs"
          @click="emit('regenerate')"
        />
        <template v-if="canRate">
          <UButton
            icon="i-lucide-thumbs-up"
            size="xs"
            :color="feedback === 'up' ? 'success' : 'neutral'"
            :variant="feedback === 'up' ? 'soft' : 'ghost'"
            aria-label="Good answer"
            :loading="savingFeedback"
            @click="rateAnswer('up')"
          />
          <UButton
            icon="i-lucide-thumbs-down"
            size="xs"
            :color="feedback === 'down' ? 'error' : 'neutral'"
            :variant="feedback === 'down' ? 'soft' : 'ghost'"
            aria-label="Bad answer"
            :loading="savingFeedback"
            @click="rateAnswer('down')"
          />
        </template>
      </div>

      <div v-if="canRate && feedback === 'down'" class="space-y-2">
        <UTextarea
          v-model="feedbackNote"
          :rows="2"
          class="w-full text-sm"
          placeholder="What was wrong with this answer?"
        />
        <UButton
          size="xs"
          label="Save note"
          :loading="savingFeedback"
          @click="saveFeedbackNote"
        />
      </div>
    </div>
  </div>
</template>

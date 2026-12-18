<script setup lang="ts">
import { useCitationMarkdown } from '~/composables/useCitationMarkdown'
import type { Citation, QuotaSnapshot } from '~/composables/useChatStream'
import { formatQuotaLabel } from '~/composables/useQuotaLabel'
import type { components } from '~/types/api'
import { apiErrorMessage } from '~/utils/apiError'
import { formatDate } from '~/utils/format'

type PlaygroundResult = components['schemas']['PlaygroundResult']
type RunOut = components['schemas']['RunOut']

const props = defineProps<{ agentId: string }>()

const api = useApi()
const toast = useToast()

const playgroundInput = ref('')
const playgroundResult = ref<PlaygroundResult | null>(null)
const playgroundError = ref('')
const playgroundQuota = ref<QuotaSnapshot | null>(null)
const playgroundBusy = ref(false)
const runs = ref<RunOut[]>([])

// Same citation rendering as chat: [n] markers link to the numbered sources.
// Playground citations use a loose box shape, and boxes are not shown here.
const playgroundCitations = computed<Citation[]>(() =>
  (playgroundResult.value?.citations ?? []).map((citation) => ({
    document_id: citation.document_id,
    title: citation.title,
    page: citation.page,
    snippet: citation.snippet,
    number: citation.number,
  })),
)

const {
  rendered: playgroundAnswer,
  citationAnchor: playgroundCitationAnchor,
} = useCitationMarkdown(
  () => playgroundResult.value?.answer ?? '',
  () => playgroundCitations.value,
)

const playgroundQuotaLabel = computed(() => formatQuotaLabel(playgroundQuota.value))

function playgroundCitationNumber(
  citation: { number?: number | null },
  index: number,
) {
  return citation.number ?? index + 1
}

async function loadRuns() {
  try {
    runs.value = await api<RunOut[]>(`/admin/agents/${props.agentId}/runs`)
  } catch {
    // keep the panel usable; a run still shows the server error
  }
}

async function loadPlaygroundQuota() {
  try {
    playgroundQuota.value = await api<QuotaSnapshot>(`/admin/agents/${props.agentId}/quota`)
  } catch {
    // keep the last numbers; a run still shows the server error
  }
}

async function runPlayground() {
  if (!playgroundInput.value.trim()) return
  playgroundBusy.value = true
  playgroundError.value = ''
  playgroundResult.value = null
  try {
    playgroundResult.value = await api<PlaygroundResult>(
      `/admin/agents/${props.agentId}/playground`,
      {
        method: 'POST',
        body: { message: playgroundInput.value },
      },
    )
    await loadRuns()
    await loadPlaygroundQuota()
  } catch (err: unknown) {
    // Keep the server message, e.g. the daily or monthly limit refusal.
    playgroundError.value = apiErrorMessage(err, 'The playground run failed')
  } finally {
    playgroundBusy.value = false
  }
}

onMounted(() => {
  void loadRuns()
  void loadPlaygroundQuota()
})
</script>

<template>
  <UCard>
    <div class="space-y-3">
      <UTextarea
        v-model="playgroundInput"
        class="w-full"
        :rows="3"
        placeholder="Ask the agent a question…"
      />
      <div class="flex items-center gap-2">
        <UButton
          icon="i-lucide-play"
          label="Run"
          :loading="playgroundBusy"
          @click="runPlayground"
        />
        <UBadge v-if="playgroundQuotaLabel" color="neutral" variant="subtle">
          {{ playgroundQuotaLabel }}
        </UBadge>
      </div>

      <UAlert
        v-if="playgroundError"
        color="error"
        variant="soft"
        :description="playgroundError"
      />

      <div v-if="playgroundResult" class="space-y-3 rounded border border-muted p-3">
        <p class="text-xs uppercase text-muted">Answer</p>
        <div class="prose prose-sm max-w-none dark:prose-invert" v-html="playgroundAnswer" />

        <div v-if="playgroundResult.citations.length" class="flex flex-wrap gap-1">
          <a
            v-for="(citation, index) in playgroundResult.citations"
            :id="playgroundCitationAnchor(playgroundCitationNumber(citation, index))"
            :key="`${citation.document_id}-${citation.page}-${playgroundCitationNumber(citation, index)}`"
            :href="`/api/documents/${citation.document_id}/file`"
            target="_blank"
            rel="noopener noreferrer"
            class="inline-flex scroll-mt-4 items-center gap-1 rounded border border-muted px-1.5 py-0.5 text-xs text-muted transition hover:text-default target:border-primary target:text-default target:ring-2 target:ring-primary/30"
          >
            <span class="font-semibold">[{{ playgroundCitationNumber(citation, index) }}]</span>
            {{ citation.title }}<span v-if="citation.page"> · p.{{ citation.page }}</span>
          </a>
        </div>

        <p class="text-xs uppercase text-muted">Trace</p>
        <div class="space-y-1">
          <div
            v-for="step in playgroundResult.run.steps ?? []"
            :key="step.created_at + step.name"
            class="flex items-center gap-2 text-xs"
          >
            <UBadge size="sm" variant="subtle" color="neutral">{{ step.kind }}</UBadge>
            <span class="font-mono">{{ step.name }}</span>
            <span class="text-muted">{{ step.latency_ms }} ms</span>
            <span class="text-muted">{{ step.tokens }} tokens</span>
          </div>
          <p v-if="!playgroundResult.run.steps?.length" class="text-xs text-muted">
            No steps were recorded. Check the provider settings.
          </p>
        </div>
        <p v-if="playgroundResult.run.error" class="text-xs text-red-700 dark:text-red-400">
          {{ playgroundResult.run.error }}
        </p>
      </div>

      <div class="pt-2">
        <p class="mb-2 text-xs uppercase text-muted">Recent runs</p>
        <div class="space-y-1">
          <div
            v-for="run in runs.slice(0, 8)"
            :key="run.id"
            class="flex items-center gap-2 text-xs"
          >
            <UBadge
              size="sm"
              variant="subtle"
              :color="run.status === 'succeeded' ? 'success' : run.status === 'failed' ? 'error' : 'warning'"
            >
              {{ run.status }}
            </UBadge>
            <span class="text-muted">{{ formatDate(run.started_at) }}</span>
            <span class="text-muted">
              {{ (run.prompt_tokens ?? 0) + (run.completion_tokens ?? 0) }} tokens ·
              {{ run.steps?.length ?? 0 }} steps
            </span>
          </div>
          <p v-if="!runs.length" class="text-xs text-muted">No runs yet.</p>
        </div>
      </div>
    </div>
  </UCard>
</template>

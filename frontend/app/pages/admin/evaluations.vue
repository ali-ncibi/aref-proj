<script setup lang="ts">
import type { components } from '~/types/api'

type AgentOut = components['schemas']['AgentOut']
type EvalQuestion = components['schemas']['EvalQuestionOut']
type EvalRun = components['schemas']['EvalRunOut']
type EvalResult = components['schemas']['EvalResultOut']
type RunPage = components['schemas']['EvalRunPage']
type ResultPage = components['schemas']['EvalResultPage']
type DocumentRow = { id: string; title: string }

definePageMeta({ middleware: 'admin', layout: 'admin' })

const api = useApi()
const toast = useToast()
const route = useRoute()

const agents = ref<AgentOut[]>([])
const agentId = ref('')
const lang = ref<'en' | 'fr'>('en')
const tab = ref<'run' | 'history'>('run')
const loading = ref(true)

const questions = ref<EvalQuestion[]>([])
const documents = ref<DocumentRow[]>([])
const newQuestion = ref('')
const newCompany = ref('')
const newReference = ref('')
const editingId = ref('')
const editingText = ref('')
const savingQuestion = ref(false)

const currentRun = ref<EvalRun | null>(null)
const currentResults = ref<EvalResult[]>([])
const starting = ref(false)
const stopping = ref(false)

const histPage = ref(0)
const histTotal = ref(0)
const histRuns = ref<EvalRun[]>([])
const histRun = ref<EvalRun | null>(null)
const histResults = ref<EvalResult[]>([])
const histResultTotal = ref(0)
const histResultPage = ref(0)

const PAGE_RUNS = useRuntimeConfig().public.pageSize
const PAGE_RESULTS = useRuntimeConfig().public.pageSize
const POLL_MS = useRuntimeConfig().public.pollInterval

// Reka Select forbids an empty string item value, so use a sentinel for "none".
const NO_DOCUMENT = '__none__'
const agentItems = computed(() => agents.value.map((agent) => ({ label: agent.name, value: agent.id })))
const documentItems = computed(() => [
  { label: 'No expected document', value: NO_DOCUMENT },
  ...documents.value.map((doc) => ({ label: doc.title, value: doc.id })),
])
const selectedCount = computed(() => questions.value.filter((q) => q.selected).length)
const running = computed(() => currentRun.value?.status === 'running')
const progress = computed(() => {
  const run = currentRun.value
  if (!run || !run.total) return 0
  return Math.round((currentResults.value.length / run.total) * 100)
})
const histPages = computed(() => Math.max(1, Math.ceil(histTotal.value / PAGE_RUNS)))
const histResultPages = computed(() => Math.max(1, Math.ceil(histResultTotal.value / PAGE_RESULTS)))
const shownRun = computed(() => (tab.value === 'history' ? histRun.value : currentRun.value))
const shownResults = computed(() =>
  tab.value === 'history' ? histResults.value : currentResults.value,
)

let timer: ReturnType<typeof setInterval> | null = null

function statusColor(status: string) {
  if (status === 'completed') return 'success'
  if (status === 'running') return 'info'
  if (status === 'stopped') return 'warning'
  return 'error'
}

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

function formatDate(value: string | null | undefined) {
  return value ? new Date(value).toLocaleString() : '—'
}

function toolNames(result: EvalResult) {
  return (result.tools ?? [])
    .map((tool) => String((tool as { name?: string }).name ?? ''))
    .filter(Boolean)
}

async function load() {
  loading.value = true
  try {
    agents.value = await api<AgentOut[]>('/admin/agents')
    documents.value = await api<DocumentRow[]>('/admin/documents')
    const wanted = String(route.query.agent ?? '')
    const known = agents.value.some((agent) => agent.id === wanted)
    if (!agentId.value && agents.value.length) {
      agentId.value = known ? wanted : agents.value[0]!.id
    }
    if (agentId.value) await reload()
  } finally {
    loading.value = false
  }
}

async function reload() {
  if (!agentId.value) return
  stopPolling()
  currentRun.value = null
  currentResults.value = []
  histRun.value = null
  histResults.value = []
  histPage.value = 0
  await Promise.all([loadQuestions(), loadHistory(), resumeRunning()])
}

async function loadQuestions() {
  if (!agentId.value) return
  questions.value = await api<EvalQuestion[]>('/admin/evaluations/questions', {
    query: { agent_id: agentId.value, lang: lang.value },
  })
}

async function loadHistory() {
  if (!agentId.value) return
  const page = await api<RunPage>('/admin/evaluations/runs', {
    query: {
      agent_id: agentId.value,
      limit: PAGE_RUNS,
      offset: histPage.value * PAGE_RUNS,
    },
  })
  histRuns.value = page.items
  histTotal.value = page.total
}

async function resumeRunning() {
  if (!agentId.value) return
  const page = await api<RunPage>('/admin/evaluations/runs', {
    query: { agent_id: agentId.value, limit: 1 },
  })
  const latest = page.items[0]
  if (!latest) return
  // Show the last run in the Evaluation tab, and follow it while it runs.
  currentRun.value = latest
  await loadResults(latest.id)
  if (latest.status === 'running') startPolling()
}

async function loadResults(runId: string) {
  const page = await api<ResultPage>(`/admin/evaluations/runs/${runId}/results`, {
    query: { limit: PAGE_RESULTS, offset: 0 },
  })
  currentResults.value = page.items
}

function setLang(value: 'en' | 'fr') {
  if (lang.value === value) return
  lang.value = value
  reload()
}

async function addQuestion() {
  const text = newQuestion.value.trim()
  if (!text || !agentId.value) return
  savingQuestion.value = true
  try {
    const created = await api<EvalQuestion>('/admin/evaluations/questions', {
      method: 'POST',
      body: {
        agent_id: agentId.value,
        lang: lang.value,
        text,
        company: newCompany.value.trim(),
        reference_answer: newReference.value.trim(),
      },
    })
    questions.value = [...questions.value, created]
    newQuestion.value = ''
    newCompany.value = ''
    newReference.value = ''
  } catch {
    toast.add({ title: 'Could not add the question', color: 'error' })
  } finally {
    savingQuestion.value = false
  }
}

function startEdit(question: EvalQuestion) {
  editingId.value = question.id
  editingText.value = question.text
}

async function saveEdit(question: EvalQuestion) {
  const text = editingText.value.trim()
  editingId.value = ''
  if (!text || text === question.text) return
  await patchQuestion(question, { text })
}

async function toggleQuestion(question: EvalQuestion, selected: boolean) {
  question.selected = selected
  await patchQuestion(question, { selected })
}

async function setExpected(question: EvalQuestion, value: string) {
  await patchQuestion(question, {
    expected_document_id: value && value !== NO_DOCUMENT ? value : null,
  })
}

async function setAbsent(question: EvalQuestion, value: boolean) {
  await patchQuestion(question, { expect_absent: value })
}

async function saveReference(question: EvalQuestion) {
  const value = (question.reference_answer ?? '').trim()
  question.reference_answer = value
  await patchQuestion(question, { reference_answer: value })
}

async function saveCompany(question: EvalQuestion) {
  const value = (question.company ?? '').trim()
  question.company = value
  await patchQuestion(question, { company: value })
}

function documentTitle(id: string | null | undefined) {
  return documents.value.find((doc) => doc.id === id)?.title ?? ''
}

async function patchQuestion(question: EvalQuestion, body: Record<string, unknown>) {
  try {
    const saved = await api<EvalQuestion>(`/admin/evaluations/questions/${question.id}`, {
      method: 'PATCH',
      body,
    })
    Object.assign(question, saved)
  } catch {
    toast.add({ title: 'Could not save the question', color: 'error' })
    await loadQuestions()
  }
}

async function setAll(selected: boolean) {
  if (!agentId.value) return
  try {
    questions.value = await api<EvalQuestion[]>('/admin/evaluations/questions/selection', {
      method: 'PUT',
      body: { agent_id: agentId.value, lang: lang.value, selected },
    })
  } catch {
    toast.add({ title: 'Could not change the selection', color: 'error' })
  }
}

async function removeQuestion(question: EvalQuestion) {
  try {
    await api(`/admin/evaluations/questions/${question.id}`, { method: 'DELETE' })
    questions.value = questions.value.filter((item) => item.id !== question.id)
  } catch {
    toast.add({ title: 'Could not delete the question', color: 'error' })
  }
}

function download(name: string, rows: string[][]) {
  const csv = rows
    .map((row) => row.map((cell) => `"${String(cell ?? '').replace(/"/g, '""')}"`).join(','))
    .join('\r\n')
  const blob = new Blob([`\uFEFF${csv}`], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = name
  link.click()
  URL.revokeObjectURL(url)
}

function downloadQuestions() {
  const agent = agents.value.find((item) => item.id === agentId.value)
  download(`questions-${agent?.name ?? 'agent'}-${lang.value}.csv`, [
    ['Question', 'Company', 'Reference answer', 'Expected document', 'Fact absent'],
    ...questions.value.map((question) => [
      question.text,
      question.company ?? '',
      question.reference_answer ?? '',
      documentTitle(question.expected_document_id),
      question.expect_absent ? 'yes' : 'no',
    ]),
  ])
}

function downloadResults(results: EvalResult[], run: EvalRun | null) {
  if (!run) return
  const agent = agents.value.find((item) => item.id === run.agent_id)
  download(`results-${agent?.name ?? 'agent'}-${run.id.slice(0, 8)}.csv`, [
    [
      'Question',
      'Reference answer',
      'Answer',
      'Passed',
      'Correct',
      'Check',
      'Retrieval hit',
      'Reason',
      'Duration (ms)',
      'Tools',
      'Feedback',
      'Notes',
      'Error',
    ],
    ...results.map((result) => [
      result.question,
      result.reference_answer ?? '',
      result.answer,
      result.ok ? 'yes' : 'no',
      result.correct === null || result.correct === undefined ? '' : result.correct ? 'yes' : 'no',
      result.score_method ?? '',
      result.retrieval_hit === null || result.retrieval_hit === undefined
        ? ''
        : result.retrieval_hit
          ? 'hit'
          : 'miss',
      result.score_reason || result.error || '',
      String(result.duration_ms),
      toolNames(result).join(', '),
      result.feedback,
      result.notes,
      result.error ?? '',
    ]),
  ])
}

async function startRun() {
  if (!agentId.value || starting.value) return
  starting.value = true
  try {
    currentRun.value = await api<EvalRun>('/admin/evaluations/runs', {
      method: 'POST',
      body: { agent_id: agentId.value, lang: lang.value },
    })
    currentResults.value = []
    startPolling()
    await loadHistory()
  } catch (error) {
    const code = (error as { data?: { detail?: { code?: string; message?: string } } }).data
      ?.detail
    toast.add({
      title: code?.message ?? 'Could not start the evaluation',
      color: 'error',
    })
  } finally {
    starting.value = false
  }
}

function startPolling() {
  stopPolling()
  timer = setInterval(poll, POLL_MS)
}

function stopPolling() {
  if (timer) clearInterval(timer)
  timer = null
}

async function poll() {
  const run = currentRun.value
  if (!run) return
  try {
    const fresh = await api<EvalRun>(`/admin/evaluations/runs/${run.id}`)
    currentRun.value = fresh
    await loadResults(fresh.id)
    if (fresh.status !== 'running') {
      stopPolling()
      if (fresh.status === 'completed') toast.add({ title: 'Evaluation finished', color: 'success' })
      else if (fresh.status === 'stopped') toast.add({ title: 'Evaluation stopped', color: 'warning' })
      else toast.add({ title: 'The evaluation failed', description: fresh.error ?? '', color: 'error' })
      await loadHistory()
    }
  } catch {
    stopPolling()
  }
}

async function stopRun() {
  const run = currentRun.value
  if (!run) return
  stopping.value = true
  try {
    await api(`/admin/evaluations/runs/${run.id}/stop`, { method: 'POST' })
    toast.add({ title: 'Stopping after the current question', color: 'info' })
  } catch {
    toast.add({ title: 'Could not stop the evaluation', color: 'error' })
  } finally {
    stopping.value = false
  }
}

async function openHistory(run: EvalRun) {
  histRun.value = run
  histResultPage.value = 0
  histResults.value = []
  await loadHistoryResults()
}

async function loadHistoryResults() {
  if (!histRun.value) return
  const page = await api<ResultPage>(`/admin/evaluations/runs/${histRun.value.id}/results`, {
    query: { limit: PAGE_RESULTS, offset: histResultPage.value * PAGE_RESULTS },
  })
  histResults.value = page.items
  histResultTotal.value = page.total
}

async function changeHistPage(delta: number) {
  const next = histPage.value + delta
  if (next < 0 || next >= histPages.value) return
  histPage.value = next
  histRun.value = null
  await loadHistory()
}

async function changeHistResultPage(delta: number) {
  const next = histResultPage.value + delta
  if (next < 0 || next >= histResultPages.value) return
  histResultPage.value = next
  await loadHistoryResults()
}

onMounted(load)
onUnmounted(stopPolling)
</script>

<template>
  <UDashboardPanel>
    <template #header>
      <UDashboardNavbar title="Evaluation">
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
          <h2 class="text-lg font-semibold">Evaluation</h2>
          <p class="text-sm text-muted">
            Test how an agent answers a set of questions. Run evaluations, follow the results over
            time, and find what to improve.
          </p>
        </div>

        <div class="flex justify-center py-10" v-if="loading">
          <UIcon name="i-lucide-loader-circle" class="size-5 animate-spin text-muted" />
        </div>

        <template v-else>
          <div v-if="!agents.length" class="rounded-lg border border-dashed p-8 text-center text-sm text-muted">
            Create an agent first, then come back to test it.
          </div>

          <template v-else>
            <div class="flex flex-wrap items-end gap-4">
              <UFormField label="Agent">
                <USelect
                  v-model="agentId"
                  :items="agentItems"
                  class="w-64"
                  @update:model-value="reload"
                />
              </UFormField>
              <UFormField label="Test language">
                <UButtonGroup>
                  <UButton
                    label="EN"
                    :color="lang === 'en' ? 'primary' : 'neutral'"
                    :variant="lang === 'en' ? 'solid' : 'outline'"
                    @click="setLang('en')"
                  />
                  <UButton
                    label="FR"
                    :color="lang === 'fr' ? 'primary' : 'neutral'"
                    :variant="lang === 'fr' ? 'solid' : 'outline'"
                    @click="setLang('fr')"
                  />
                </UButtonGroup>
              </UFormField>
            </div>

            <UTabs
              v-model="tab"
              :items="[
                { label: 'Evaluation', value: 'run' },
                { label: 'History', value: 'history' },
              ]"
              :content="false"
              class="w-64"
            />

            <template v-if="tab === 'run'">
              <div class="flex flex-wrap items-center justify-between gap-3">
                <div class="flex gap-2">
                  <UButton
                    icon="i-lucide-plus"
                    label="Add question"
                    color="neutral"
                    variant="outline"
                    :loading="savingQuestion"
                    @click="addQuestion"
                  />
                  <UButton
                    icon="i-lucide-download"
                    label="Download questions"
                    color="neutral"
                    variant="ghost"
                    @click="downloadQuestions"
                  />
                </div>
                <div class="text-right">
                  <UButton
                    icon="i-lucide-play"
                    :label="running ? 'Running…' : 'Run test'"
                    :loading="starting || running"
                    :disabled="selectedCount === 0 || running"
                    @click="startRun"
                  />
                  <p class="mt-1 text-xs text-muted">
                    {{ selectedCount }} of {{ questions.length }} selected · max 50 per run
                  </p>
                </div>
              </div>

              <div v-if="currentRun" class="space-y-3 rounded-lg border border-default p-4">
                <div class="flex flex-wrap items-center justify-between gap-2">
                  <div class="flex flex-wrap items-center gap-2 text-sm">
                    <UBadge :color="statusColor(currentRun.status)" variant="subtle" size="sm">
                      {{ currentRun.status }}
                    </UBadge>
                    <span class="text-muted">
                      {{ currentResults.length }} of {{ currentRun.total }} answered ·
                      {{ currentRun.succeeded }} passed · {{ currentRun.failed }} failed
                    </span>
                  </div>
                  <UButton
                    v-if="running"
                    icon="i-lucide-square"
                    label="Stop"
                    color="error"
                    variant="outline"
                    size="sm"
                    :loading="stopping"
                    @click="stopRun"
                  />
                  <UButton
                    v-else
                    icon="i-lucide-download"
                    label="Download results"
                    color="neutral"
                    variant="ghost"
                    size="sm"
                    @click="downloadResults(currentResults, currentRun)"
                  />
                </div>
                <UProgress :model-value="progress" />
                <p
                  v-if="accuracyLabel(currentRun) || retrievalLabel(currentRun)"
                  class="text-xs text-muted"
                >
                  <span v-if="accuracyLabel(currentRun)">{{ accuracyLabel(currentRun) }}</span>
                  <span v-if="accuracyLabel(currentRun) && retrievalLabel(currentRun)"> · </span>
                  <span v-if="retrievalLabel(currentRun)">{{ retrievalLabel(currentRun) }}</span>
                </p>
                <p v-if="currentRun.error" class="text-sm text-red-700 dark:text-red-400">
                  {{ currentRun.error }}
                </p>
              </div>

              <div class="flex flex-wrap gap-2">
                <UInput
                  v-model="newQuestion"
                  placeholder="Type a question, then press Enter"
                  class="min-w-64 flex-1"
                  :disabled="!agentId"
                  @keyup.enter="addQuestion"
                />
                <UInput
                  v-model="newCompany"
                  placeholder="Company (optional context)"
                  class="min-w-48"
                  :disabled="!agentId"
                  @keyup.enter="addQuestion"
                />
                <UInput
                  v-model="newReference"
                  placeholder="Reference answer (optional)"
                  class="min-w-64 flex-1"
                  :disabled="!agentId"
                  @keyup.enter="addQuestion"
                />
                <UButton label="Add" :loading="savingQuestion" @click="addQuestion" />
              </div>

              <div class="flex items-center justify-between">
                <p class="text-sm font-medium">Questions ({{ questions.length }})</p>
                <UButton
                  color="neutral"
                  variant="link"
                  size="xs"
                  :label="selectedCount === questions.length ? 'Deselect all' : 'Select all'"
                  @click="setAll(selectedCount !== questions.length)"
                />
              </div>

              <div v-if="!questions.length" class="rounded-lg border border-dashed p-8 text-center text-sm text-muted">
                No questions in this language yet.
              </div>

              <div v-else class="space-y-2">
                <div
                  v-for="(question, index) in questions"
                  :key="question.id"
                  class="flex items-start gap-3 rounded-lg border border-default p-3"
                >
                  <UCheckbox
                    :model-value="question.selected"
                    class="mt-1"
                    @update:model-value="(value: boolean | 'indeterminate') => toggleQuestion(question, value === true)"
                  />
                  <span class="mt-0.5 text-xs text-muted">{{ index + 1 }}.</span>
                  <div class="min-w-0 flex-1 space-y-1">
                    <UInput
                      v-if="editingId === question.id"
                      v-model="editingText"
                      size="sm"
                      class="w-full"
                      autofocus
                      @blur="saveEdit(question)"
                      @keyup.enter="saveEdit(question)"
                      @keyup.esc="editingId = ''"
                    />
                    <button
                      v-else
                      type="button"
                      class="w-full text-start text-sm hover:underline"
                      @click="startEdit(question)"
                    >
                      {{ question.text }}
                    </button>
                    <UInput
                      v-model="question.company"
                      size="xs"
                      class="w-64"
                      placeholder="Company context (optional)"
                      @blur="saveCompany(question)"
                    />
                    <USelect
                      :model-value="question.expected_document_id || NO_DOCUMENT"
                      :items="documentItems"
                      size="xs"
                      class="w-64"
                      placeholder="Expected document"
                      @update:model-value="
                        (value) => setExpected(question, String(value ?? NO_DOCUMENT))
                      "
                    />
                    <UTextarea
                      v-model="question.reference_answer"
                      :rows="2"
                      class="w-full"
                      placeholder="Reference answer (optional, used to score correctness)"
                      @blur="saveReference(question)"
                    />
                    <UCheckbox
                      :model-value="question.expect_absent"
                      label="Fact absent"
                      size="sm"
                      @update:model-value="(value) => setAbsent(question, Boolean(value))"
                    />
                  </div>
                  <div class="flex shrink-0 gap-1">
                    <UButton
                      icon="i-lucide-pencil"
                      size="xs"
                      color="neutral"
                      variant="ghost"
                      aria-label="Edit question"
                      @click="startEdit(question)"
                    />
                    <UButton
                      icon="i-lucide-trash-2"
                      size="xs"
                      color="error"
                      variant="ghost"
                      aria-label="Delete question"
                      @click="removeQuestion(question)"
                    />
                  </div>
                </div>
              </div>

              <div v-if="shownResults.length" class="space-y-2">
                <div class="flex items-center justify-between">
                  <p class="text-sm font-medium">Results</p>
                  <UButton
                    v-if="!running"
                    icon="i-lucide-download"
                    label="Download results"
                    size="xs"
                    color="neutral"
                    variant="ghost"
                    @click="downloadResults(shownResults, shownRun)"
                  />
                </div>
                <AdminEvalResultCard
                  v-for="(result, index) in shownResults"
                  :key="result.id"
                  :result="result"
                  :number="index + 1"
                />
              </div>
            </template>

            <template v-else>
              <div v-if="!histRun" class="space-y-3">
                <div v-if="!histRuns.length" class="rounded-lg border border-dashed p-8 text-center text-sm text-muted">
                  No evaluation runs yet for this agent.
                </div>
                <div v-else class="space-y-2">
                  <button
                    v-for="run in histRuns"
                    :key="run.id"
                    type="button"
                    class="flex w-full flex-wrap items-center gap-3 rounded-lg border border-default p-3 text-start hover:bg-elevated/50"
                    @click="openHistory(run)"
                  >
                    <UBadge :color="statusColor(run.status)" variant="subtle" size="sm">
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
                <div v-if="histTotal > PAGE_RUNS" class="flex items-center justify-between text-sm">
                  <UButton
                    label="Previous"
                    size="xs"
                    color="neutral"
                    variant="ghost"
                    :disabled="histPage === 0"
                    @click="changeHistPage(-1)"
                  />
                  <span class="text-xs text-muted">Page {{ histPage + 1 }} of {{ histPages }}</span>
                  <UButton
                    label="Next"
                    size="xs"
                    color="neutral"
                    variant="ghost"
                    :disabled="histPage + 1 >= histPages"
                    @click="changeHistPage(1)"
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
                      @click="histRun = null"
                    />
                    <UBadge :color="statusColor(histRun.status)" variant="subtle" size="sm">
                      {{ histRun.status }}
                    </UBadge>
                    <span class="text-sm text-muted">{{ formatDate(histRun.started_at) }}</span>
                  </div>
                  <UButton
                    icon="i-lucide-download"
                    label="Download results"
                    size="xs"
                    color="neutral"
                    variant="ghost"
                    @click="downloadResults(histResults, histRun)"
                  />
                </div>
                <p class="text-sm text-muted">
                  {{ histRun.total }} questions · {{ histRun.succeeded }} passed ·
                  {{ histRun.failed }} failed
                </p>
                <p
                  v-if="accuracyLabel(histRun) || retrievalLabel(histRun)"
                  class="text-xs text-muted"
                >
                  <span v-if="accuracyLabel(histRun)">{{ accuracyLabel(histRun) }}</span>
                  <span v-if="accuracyLabel(histRun) && retrievalLabel(histRun)"> · </span>
                  <span v-if="retrievalLabel(histRun)">{{ retrievalLabel(histRun) }}</span>
                </p>
                <p v-if="histRun.error" class="text-sm text-red-700 dark:text-red-400">
                  {{ histRun.error }}
                </p>

                <AdminEvalResultCard
                  v-for="(result, index) in histResults"
                  :key="result.id"
                  :result="result"
                  :number="histResultPage * PAGE_RESULTS + index + 1"
                />

                <div v-if="histResultTotal > PAGE_RESULTS" class="flex items-center justify-between text-sm">
                  <UButton
                    label="Previous"
                    size="xs"
                    color="neutral"
                    variant="ghost"
                    :disabled="histResultPage === 0"
                    @click="changeHistResultPage(-1)"
                  />
                  <span class="text-xs text-muted">
                    Page {{ histResultPage + 1 }} of {{ histResultPages }}
                  </span>
                  <UButton
                    label="Next"
                    size="xs"
                    color="neutral"
                    variant="ghost"
                    :disabled="histResultPage + 1 >= histResultPages"
                    @click="changeHistResultPage(1)"
                  />
                </div>
              </div>
            </template>
          </template>
        </template>
      </div>
    </template>
  </UDashboardPanel>
</template>

<script setup lang="ts">
import type { components } from '~/types/api'
import EvalQuestions from '~/components/admin/eval/EvalQuestions.vue'
import EvalRunPanel from '~/components/admin/eval/EvalRunPanel.vue'
import EvalHistory from '~/components/admin/eval/EvalHistory.vue'
import { NO_DOCUMENT, useEvalQuestionDraft } from '~/composables/useEvalQuestionDraft'
import { apiErrorMessage } from '~/utils/apiError'

type AgentOut = components['schemas']['AgentOut']
type EvalQuestion = components['schemas']['EvalQuestionOut']
type EvalRun = components['schemas']['EvalRunOut']
type EvalResult = components['schemas']['EvalResultOut']
type RunPage = components['schemas']['EvalRunPage']
type ResultPage = components['schemas']['EvalResultPage']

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
const newQuestion = ref('')
const newCompany = ref('')
const newReference = ref('')
const editingId = ref('')
const editingText = ref('')
const { documents, questionBusy: savingQuestion, documentItems, ensureDocuments, submitQuestion } =
  useEvalQuestionDraft()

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

const agentItems = computed(() => agents.value.map((agent) => ({ label: agent.name, value: agent.id })))
const selectedCount = computed(() => questions.value.filter((q) => q.selected).length)
const running = computed(() => currentRun.value?.status === 'running')
const progress = computed(() => {
  const run = currentRun.value
  if (!run || !run.total) return 0
  return Math.round((currentResults.value.length / run.total) * 100)
})
const histPages = computed(() => Math.max(1, Math.ceil(histTotal.value / PAGE_RUNS)))
const histResultPages = computed(() => Math.max(1, Math.ceil(histResultTotal.value / PAGE_RESULTS)))

let timer: ReturnType<typeof setInterval> | null = null

function toolNames(result: EvalResult) {
  return (result.tools ?? [])
    .map((tool) => String((tool as { name?: string }).name ?? ''))
    .filter(Boolean)
}

async function load() {
  loading.value = true
  try {
    agents.value = await api<AgentOut[]>('/admin/agents')
    await ensureDocuments()
    const wanted = String(route.query.agent ?? '')
    const known = agents.value.some((agent) => agent.id === wanted)
    if (!agentId.value && agents.value.length) {
      agentId.value = known ? wanted : agents.value[0]!.id
    }
    if (agentId.value) await reload()
  } catch (error) {
    toast.add({ title: apiErrorMessage(error, 'Could not load the evaluation page'), color: 'error' })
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
  if (!agentId.value) return
  const created = await submitQuestion({
    agentId: agentId.value,
    lang: lang.value,
    text: newQuestion.value,
    company: newCompany.value,
    reference: newReference.value,
  })
  if (!created) return
  questions.value = [...questions.value, created]
  newQuestion.value = ''
  newCompany.value = ''
  newReference.value = ''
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
  } catch (error) {
    toast.add({ title: apiErrorMessage(error, 'Could not save the question'), color: 'error' })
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
  } catch (error) {
    toast.add({ title: apiErrorMessage(error, 'Could not change the selection'), color: 'error' })
  }
}

async function removeQuestion(question: EvalQuestion) {
  try {
    await api(`/admin/evaluations/questions/${question.id}`, { method: 'DELETE' })
    questions.value = questions.value.filter((item) => item.id !== question.id)
  } catch (error) {
    toast.add({ title: apiErrorMessage(error, 'Could not delete the question'), color: 'error' })
  }
}

function applySaved(result: EvalResult) {
  for (const list of [currentResults.value, histResults.value]) {
    const index = list.findIndex((item) => item.id === result.id)
    if (index !== -1) list[index] = result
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
    toast.add({ title: apiErrorMessage(error, 'Could not start the evaluation'), color: 'error' })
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
  } catch (error) {
    toast.add({ title: apiErrorMessage(error, 'Could not stop the evaluation'), color: 'error' })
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

        <div v-if="loading" class="flex justify-center py-10">
          <UIcon name="i-lucide-loader-circle" class="size-5 animate-spin text-muted" />
        </div>

        <template v-else>
          <div
            v-if="!agents.length"
            class="rounded-lg border border-dashed p-8 text-center text-sm text-muted"
          >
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
              <EvalRunPanel
                :run="currentRun"
                :results="currentResults"
                :running="running"
                :starting="starting"
                :stopping="stopping"
                :progress="progress"
                :can-start="selectedCount > 0"
                :selected-count="selectedCount"
                :question-count="questions.length"
                @add="addQuestion"
                @download-questions="downloadQuestions"
                @start="startRun"
                @stop="stopRun"
                @download="downloadResults"
                @saved="applySaved"
              />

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

              <EvalQuestions
                v-model:editing-text="editingText"
                :questions="questions"
                :document-items="documentItems"
                :editing-id="editingId"
                :selected-count="selectedCount"
                @set-all="setAll"
                @start-edit="startEdit"
                @save-edit="saveEdit"
                @cancel-edit="editingId = ''"
                @toggle="toggleQuestion"
                @set-expected="setExpected"
                @set-absent="setAbsent"
                @save-reference="saveReference"
                @save-company="saveCompany"
                @remove="removeQuestion"
              />
            </template>

            <template v-else>
              <EvalHistory
                :hist-run="histRun"
                :hist-runs="histRuns"
                :hist-results="histResults"
                :hist-total="histTotal"
                :hist-page="histPage"
                :hist-pages="histPages"
                :hist-result-total="histResultTotal"
                :hist-result-page="histResultPage"
                :hist-result-pages="histResultPages"
                :page-runs="PAGE_RUNS"
                :page-results="PAGE_RESULTS"
                @open="openHistory"
                @back="histRun = null"
                @change-page="changeHistPage"
                @change-result-page="changeHistResultPage"
                @download="downloadResults"
                @saved="applySaved"
              />
            </template>
          </template>
        </template>
      </div>
    </template>
  </UDashboardPanel>
</template>

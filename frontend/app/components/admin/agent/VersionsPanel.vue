<script setup lang="ts">
import type { components } from '~/types/api'

import { apiErrorMessage } from '~/utils/apiError'
import { formatDate } from '~/utils/format'

type AgentDetail = components['schemas']['AgentDetail']
type AgentToolOut = components['schemas']['AgentToolOut']
type KbScope = components['schemas']['KbScope']
type KnowledgeBaseOut = components['schemas']['KnowledgeBaseOut']
type CategoryOut = components['schemas']['CategoryOut']
type ToolCatalog = components['schemas']['ToolCatalog']
type AgentVersion = components['schemas']['AgentVersionOut']

const props = defineProps<{
  agentId: string
  detail: AgentDetail | null
  kbs: KnowledgeBaseOut[]
  categories: Record<string, CategoryOut[]>
  catalog: ToolCatalog
}>()

const emit = defineEmits<{ changed: [] }>()

const api = useApi()
const toast = useToast()

const compareLeftId = ref('')
const compareRightId = ref('')
const restoring = ref(false)
const restoreModal = reactive({
  open: false,
  version: null as AgentVersion | null,
  publish: false,
})

function versionKind(version: AgentVersion) {
  if (version.id === props.detail?.draft_version_id) return 'current draft'
  if (version.id === props.detail?.published_version_id) return 'live'
  if (version.published_at) return 'published'
  return 'draft'
}

const versionItems = computed(() =>
  (props.detail?.versions ?? []).map((version) => ({
    label: `v${version.version} · ${versionKind(version)}`,
    value: version.id,
  })),
)

function findVersion(id: string) {
  return props.detail?.versions?.find((version) => version.id === id) ?? null
}

const compareLeft = computed(() => findVersion(compareLeftId.value))
const compareRight = computed(() => findVersion(compareRightId.value))

function syncCompareSelection() {
  const versions = props.detail?.versions ?? []
  if (!versions.some((version) => version.id === compareLeftId.value)) {
    compareLeftId.value = props.detail?.draft_version_id ?? versions[0]?.id ?? ''
  }
  if (!versions.some((version) => version.id === compareRightId.value)) {
    const otherPublished = versions.find(
      (version) =>
        version.published_at &&
        version.id !== compareLeftId.value &&
        version.id !== props.detail?.draft_version_id,
    )
    const other = versions.find((version) => version.id !== compareLeftId.value)
    compareRightId.value = (otherPublished ?? other)?.id ?? compareLeftId.value
  }
}

watch(() => props.detail, syncCompareSelection, { immediate: true })

function scopeLabel(scope: KbScope) {
  const kb = props.kbs.find((item) => item.id === scope.knowledge_base_id)
  if (!scope.category_id) return kb?.name ?? scope.knowledge_base_id
  const category = (props.categories[scope.knowledge_base_id] ?? []).find(
    (item) => item.id === scope.category_id,
  )
  return `${kb?.name ?? scope.knowledge_base_id} · ${category?.name ?? 'category'}`
}

function toolLabel(tool: AgentToolOut) {
  if (tool.kind !== 'mcp') return tool.name
  const serverId = String((tool.config as Record<string, unknown>)?.server_id ?? '')
  const server = (props.catalog.servers ?? []).find((item) => item.id === serverId)
  return `${tool.name} (${server ? `MCP: ${server.name}` : 'MCP'})`
}

function sortedList(values: string[]) {
  return [...values].sort()
}

function sameList(left: string[], right: string[]) {
  return left.length === right.length && left.every((value, index) => value === right[index])
}

interface DiffLine {
  text: string
  kind: 'same' | 'left' | 'right'
}

function diffPrompts(
  leftText: string,
  rightText: string,
): { left: DiffLine[]; right: DiffLine[] } {
  const left = leftText.split('\n')
  const right = rightText.split('\n')
  if (leftText === rightText) {
    const lines = left.map((text) => ({ text, kind: 'same' as const }))
    return { left: lines, right: lines }
  }
  const width = right.length + 1
  const table = Array.from({ length: left.length + 1 }, () =>
    new Array<number>(width).fill(0),
  )
  for (let i = 1; i <= left.length; i += 1) {
    for (let j = 1; j <= right.length; j += 1) {
      table[i]![j]! =
        left[i - 1] === right[j - 1]
          ? table[i - 1]![j - 1]! + 1
          : Math.max(table[i - 1]![j]!, table[i]![j - 1]!)
    }
  }
  const ops: DiffLine[] = []
  let i = left.length
  let j = right.length
  while (i > 0 || j > 0) {
    if (i > 0 && j > 0 && left[i - 1] === right[j - 1]) {
      ops.push({ text: left[i - 1]!, kind: 'same' })
      i -= 1
      j -= 1
    } else if (j > 0 && (i === 0 || table[i]![j - 1]! >= table[i - 1]![j]!)) {
      ops.push({ text: right[j - 1]!, kind: 'right' })
      j -= 1
    } else {
      ops.push({ text: left[i - 1]!, kind: 'left' })
      i -= 1
    }
  }
  ops.reverse()
  const leftLines: DiffLine[] = []
  const rightLines: DiffLine[] = []
  for (const op of ops) {
    if (op.kind === 'left') leftLines.push(op)
    else if (op.kind === 'right') rightLines.push(op)
    else {
      leftLines.push(op)
      rightLines.push(op)
    }
  }
  return { left: leftLines, right: rightLines }
}

const comparison = computed(() => {
  const left = compareLeft.value
  const right = compareRight.value
  if (!left || !right) return null
  const leftTools = sortedList((left.tools ?? []).map(toolLabel))
  const rightTools = sortedList((right.tools ?? []).map(toolLabel))
  const leftScopes = sortedList((left.knowledge_bases ?? []).map(scopeLabel))
  const rightScopes = sortedList((right.knowledge_bases ?? []).map(scopeLabel))
  const rows = [
    {
      label: 'Model',
      left: left.model || 'Default model',
      right: right.model || 'Default model',
      changed: left.model !== right.model,
    },
    {
      label: 'Temperature',
      left: String(left.temperature),
      right: String(right.temperature),
      changed: left.temperature !== right.temperature,
    },
    {
      label: 'Max output tokens',
      left: String(left.max_tokens),
      right: String(right.max_tokens),
      changed: left.max_tokens !== right.max_tokens,
    },
    {
      label: 'Step cap',
      left: String(left.step_cap),
      right: String(right.step_cap),
      changed: left.step_cap !== right.step_cap,
    },
    {
      label: 'Tools',
      left: leftTools.join(', ') || 'None',
      right: rightTools.join(', ') || 'None',
      changed: !sameList(leftTools, rightTools),
    },
    {
      label: 'Knowledge',
      left: leftScopes.join(', ') || 'None',
      right: rightScopes.join(', ') || 'None',
      changed: !sameList(leftScopes, rightScopes),
    },
  ]
  const promptChanged = left.prompt !== right.prompt
  return {
    left,
    right,
    rows,
    promptChanged,
    prompt: diffPrompts(left.prompt, right.prompt),
    changedCount: rows.filter((row) => row.changed).length + (promptChanged ? 1 : 0),
  }
})

function askRestore(version: AgentVersion, publish: boolean) {
  restoreModal.version = version
  restoreModal.publish = publish
  restoreModal.open = true
}

async function confirmRestore() {
  const version = restoreModal.version
  if (!version || restoring.value) return
  const publish = restoreModal.publish
  restoring.value = true
  try {
    await api<AgentDetail>(`/admin/agents/${props.agentId}/versions/${version.id}/restore`, {
      method: 'POST',
      body: { publish },
    })
    restoreModal.open = false
    emit('changed')
    toast.add({
      title: publish
        ? `Rolled back to v${version.version}`
        : `v${version.version} restored to the draft`,
      color: 'success',
    })
  } catch (err: unknown) {
    toast.add({
      title: apiErrorMessage(err, 'Could not restore the version'),
      color: 'error',
    })
  } finally {
    restoring.value = false
  }
}
</script>

<template>
  <UCard>
    <div class="space-y-4">
      <p class="text-sm text-muted">
        Each version keeps its prompt, model, tools and sources. Compare two versions,
        restore one to the draft, or roll the live agent back to it.
      </p>
      <div class="divide-y divide-default">
        <div
          v-for="version in detail?.versions || []"
          :key="version.id"
          class="flex flex-wrap items-center justify-between gap-3 py-3 text-sm"
        >
          <div class="min-w-0 space-y-1">
            <div class="flex flex-wrap items-center gap-2">
              <span class="font-medium">v{{ version.version }}</span>
              <UBadge
                v-if="version.id === detail?.draft_version_id"
                color="warning"
                variant="subtle"
                size="sm"
              >
                current draft
              </UBadge>
              <UBadge
                v-else-if="version.id === detail?.published_version_id"
                color="success"
                variant="subtle"
                size="sm"
              >
                live
              </UBadge>
              <UBadge
                v-else-if="version.published_at"
                color="neutral"
                variant="subtle"
                size="sm"
              >
                published
              </UBadge>
              <UBadge v-else color="warning" variant="subtle" size="sm">draft</UBadge>
            </div>
            <p class="text-xs text-muted">
              {{ version.model || 'Default model' }} ·
              {{ (version.tools ?? []).length }} tools ·
              {{ (version.knowledge_bases ?? []).length }} sources ·
              {{ formatDate(version.created_at) }}
            </p>
          </div>
          <div class="flex flex-wrap items-center gap-1">
            <UButton
              size="xs"
              color="neutral"
              variant="ghost"
              label="Compare"
              @click="
                compareRightId = version.id;
                if (compareLeftId === version.id)
                  compareLeftId = detail?.draft_version_id || version.id
              "
            />
            <UButton
              v-if="version.id !== detail?.draft_version_id"
              size="xs"
              color="neutral"
              variant="soft"
              label="Restore to draft"
              @click="askRestore(version, false)"
            />
            <UButton
              v-if="version.published_at && version.id !== detail?.published_version_id"
              size="xs"
              color="warning"
              variant="soft"
              label="Roll back"
              @click="askRestore(version, true)"
            />
          </div>
        </div>
      </div>

      <div
        v-if="detail && (detail.versions?.length ?? 0) > 1"
        class="space-y-3 rounded-lg border border-default p-3"
      >
        <div class="flex flex-wrap items-center justify-between gap-2">
          <p class="text-sm font-medium">Compare versions</p>
          <UBadge
            v-if="comparison"
            :color="comparison.changedCount ? 'warning' : 'success'"
            variant="subtle"
            size="sm"
          >
            {{ comparison.changedCount ? `${comparison.changedCount} changed` : 'Same' }}
          </UBadge>
        </div>
        <div class="grid gap-3 sm:grid-cols-2">
          <UFormField label="Left version">
            <USelect v-model="compareLeftId" :items="versionItems" class="w-full" />
          </UFormField>
          <UFormField label="Right version">
            <USelect v-model="compareRightId" :items="versionItems" class="w-full" />
          </UFormField>
        </div>

        <template v-if="comparison">
          <div class="overflow-x-auto">
            <table class="w-full table-fixed text-sm">
              <thead>
                <tr class="border-b border-default text-left text-xs uppercase text-muted">
                  <th class="w-36 py-1 pe-3 font-medium">Setting</th>
                  <th class="py-1 pe-3 font-medium">v{{ comparison.left.version }}</th>
                  <th class="py-1 font-medium">v{{ comparison.right.version }}</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="row in comparison.rows"
                  :key="row.label"
                  class="border-b border-default/60 align-top"
                >
                  <td class="py-2 pe-3 text-muted">
                    {{ row.label }}
                    <UBadge
                      v-if="row.changed"
                      color="warning"
                      variant="subtle"
                      size="sm"
                      class="ms-1"
                    >
                      changed
                    </UBadge>
                  </td>
                  <td
                    class="whitespace-pre-wrap wrap-break-word py-2 pe-3"
                    :class="row.changed ? 'bg-error/5' : ''"
                  >
                    {{ row.left }}
                  </td>
                  <td
                    class="whitespace-pre-wrap wrap-break-word py-2"
                    :class="row.changed ? 'bg-success/5' : ''"
                  >
                    {{ row.right }}
                  </td>
                </tr>
              </tbody>
            </table>
          </div>

          <div class="space-y-2">
            <div class="flex items-center gap-2">
              <p class="text-sm font-medium">System prompt</p>
              <UBadge
                v-if="comparison.promptChanged"
                color="warning"
                variant="subtle"
                size="sm"
              >
                changed
              </UBadge>
            </div>
            <div class="grid gap-3 md:grid-cols-2">
              <div>
                <p class="mb-1 text-xs uppercase text-muted">
                  v{{ comparison.left.version }}
                </p>
                <div
                  class="max-h-80 overflow-auto rounded border border-default p-2 font-mono text-xs"
                >
                  <div
                    v-for="(line, lineIndex) in comparison.prompt.left"
                    :key="`left-${lineIndex}`"
                    class="whitespace-pre-wrap wrap-break-word"
                    :class="line.kind === 'left' ? 'bg-error/15' : ''"
                  >
                    {{ line.text || ' ' }}
                  </div>
                </div>
              </div>
              <div>
                <p class="mb-1 text-xs uppercase text-muted">
                  v{{ comparison.right.version }}
                </p>
                <div
                  class="max-h-80 overflow-auto rounded border border-default p-2 font-mono text-xs"
                >
                  <div
                    v-for="(line, lineIndex) in comparison.prompt.right"
                    :key="`right-${lineIndex}`"
                    class="whitespace-pre-wrap wrap-break-word"
                    :class="line.kind === 'right' ? 'bg-success/15' : ''"
                  >
                    {{ line.text || ' ' }}
                  </div>
                </div>
              </div>
            </div>
          </div>
        </template>
      </div>
    </div>
  </UCard>

  <UModal
    v-model:open="restoreModal.open"
    :title="restoreModal.publish ? 'Roll back agent' : 'Restore version to draft'"
  >
    <template #body>
      <p v-if="restoreModal.version" class="text-sm">
        <template v-if="restoreModal.publish">
          Publish the prompt, model, tools and sources of
          <strong>v{{ restoreModal.version.version }}</strong> as the live version? The live agent
          changes at once.
        </template>
        <template v-else>
          Replace the current draft with the prompt, model, tools and sources of
          <strong>v{{ restoreModal.version.version }}</strong>? You can review it before
          publishing.
        </template>
      </p>
    </template>
    <template #footer>
      <div class="flex justify-end gap-2">
        <UButton
          color="neutral"
          variant="ghost"
          label="Cancel"
          @click="restoreModal.open = false"
        />
        <UButton
          :color="restoreModal.publish ? 'warning' : 'primary'"
          :label="restoreModal.publish ? 'Roll back' : 'Restore to draft'"
          :loading="restoring"
          @click="confirmRestore"
        />
      </div>
    </template>
  </UModal>
</template>

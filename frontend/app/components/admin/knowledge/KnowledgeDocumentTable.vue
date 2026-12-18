<script setup lang="ts">
import type { components } from '~/types/api'
import { formatDate, formatElapsed } from '~/utils/format'
import { documentStatusColor } from '~/utils/status'

type DocumentOut = components['schemas']['DocumentOut']
type DocumentProgress = components['schemas']['DocumentProgress']

defineProps<{ documents: DocumentOut[] }>()

const emit = defineEmits<{
  reindex: [document: DocumentOut]
  remove: [document: DocumentOut]
  preview: [document: DocumentOut]
}>()

const columns = [
  { accessorKey: 'title', header: 'Title' },
  { accessorKey: 'status', header: 'Status' },
  { accessorKey: 'source', header: 'Source' },
  { accessorKey: 'created_at', header: 'Added' },
  { id: 'actions', header: '' },
]

function progressLabel(progress: DocumentProgress | null | undefined) {
  if (!progress) return 'Waiting for the worker'
  if (progress.stage === 'reading') {
    if (progress.page && progress.total_pages) {
      const last = progress.page
      return progress.page_from && progress.page_from !== last
        ? `Reading pages ${progress.page_from}–${last} of ${progress.total_pages}`
        : `Reading page ${last} of ${progress.total_pages}`
    }
    return 'Reading the file'
  }
  if (progress.stage === 'marking') {
    return `Marking passages ${progress.done ?? 0} of ${progress.total ?? 0}`
  }
  if (progress.stage === 'indexing') {
    return `Indexing passages ${progress.done ?? 0} of ${progress.total ?? 0}`
  }
  return 'Waiting for the worker'
}

function waitLine(document: DocumentOut) {
  const progress = document.progress
  // Before the worker starts there is no saved state; count from the queue time.
  const seconds = progress
    ? progress.elapsed_seconds
    : Math.max(0, Math.round((Date.now() - new Date(document.updated_at).getTime()) / 1000))
  return `${progressLabel(progress)} · ${formatElapsed(seconds)}`
}
</script>

<template>
  <UTable :data="documents" :columns="columns">
    <template #title-cell="{ row }">
      <button
        type="button"
        class="max-w-full truncate text-start text-sm text-primary hover:underline"
        :title="row.original.title"
        @click="emit('preview', row.original)"
      >
        {{ row.original.title }}
      </button>
    </template>
    <template #status-cell="{ row }">
      <UBadge :color="documentStatusColor(row.original.status)" variant="subtle" size="sm">
        {{ row.original.status }}
      </UBadge>
      <p v-if="row.original.status === 'pending'" class="mt-1 text-xs text-muted">
        {{ waitLine(row.original) }}
      </p>
      <p
        v-if="row.original.error"
        class="mt-1 max-w-xs text-xs text-red-700 dark:text-red-400"
      >
        {{ row.original.error }}
      </p>
    </template>
    <template #source-cell="{ row }">
      <span class="text-xs capitalize">{{ row.original.source }}</span>
    </template>
    <template #created_at-cell="{ row }">
      <span class="text-xs text-muted">{{ formatDate(row.original.created_at) }}</span>
    </template>
    <template #actions-cell="{ row }">
      <div class="flex justify-end gap-1">
        <UButton
          icon="i-lucide-refresh-cw"
          size="xs"
          color="neutral"
          variant="ghost"
          aria-label="Re-index"
          @click="emit('reindex', row.original)"
        />
        <UButton
          icon="i-lucide-trash-2"
          size="xs"
          color="error"
          variant="ghost"
          aria-label="Delete"
          @click="emit('remove', row.original)"
        />
      </div>
    </template>
  </UTable>
  <p v-if="!documents.length" class="text-sm text-muted">No documents yet.</p>
</template>

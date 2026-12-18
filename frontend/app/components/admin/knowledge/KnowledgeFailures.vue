<script setup lang="ts">
import type { components } from '~/types/api'

import { formatDate } from '~/utils/format'

type DocumentOut = components['schemas']['DocumentOut']
type KnowledgeBaseOut = components['schemas']['KnowledgeBaseOut']

const props = defineProps<{
  documents: DocumentOut[]
  kbs: KnowledgeBaseOut[]
}>()

const emit = defineEmits<{
  reindex: [document: DocumentOut]
  select: [knowledgeBaseId: string]
  preview: [document: DocumentOut]
}>()

function kbName(id: string) {
  return props.kbs.find((kb) => kb.id === id)?.name ?? 'Unknown knowledge base'
}
</script>

<template>
  <UCard v-if="documents.length">
    <template #header>
      <div class="flex items-center justify-between gap-3">
        <p class="text-sm font-medium">Indexing failures</p>
        <UBadge color="error" variant="subtle" size="sm">
          {{ documents.length }}
        </UBadge>
      </div>
    </template>

    <div class="space-y-2">
      <div
        v-for="doc in documents"
        :key="doc.id"
        class="flex flex-wrap items-start gap-3 rounded-lg border border-default p-3"
      >
        <div class="min-w-0 flex-1">
          <button
            type="button"
            class="max-w-full truncate text-start text-sm font-medium text-primary hover:underline"
            :title="doc.title"
            @click="emit('preview', doc)"
          >
            {{ doc.title }}
          </button>
          <p class="truncate text-xs text-muted">
            {{ kbName(doc.knowledge_base_id) }} · {{ formatDate(doc.created_at) }}
          </p>
          <p
            v-if="doc.error"
            class="mt-1 line-clamp-2 text-xs text-red-700 dark:text-red-400"
            :title="doc.error"
          >
            {{ doc.error }}
          </p>
        </div>
        <div class="flex shrink-0 gap-1">
          <UButton
            size="xs"
            color="neutral"
            variant="outline"
            icon="i-lucide-refresh-cw"
            label="Re-index"
            @click="emit('reindex', doc)"
          />
          <UButton
            size="xs"
            color="neutral"
            variant="ghost"
            label="Open"
            @click="emit('select', doc.knowledge_base_id)"
          />
        </div>
      </div>
    </div>
  </UCard>
</template>

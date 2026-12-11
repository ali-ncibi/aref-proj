<script setup lang="ts">
import { useCitationMarkdown } from '~/composables/useCitationMarkdown'
import type { Citation } from '~/composables/useChatStream'

const props = defineProps<{
  role: 'user' | 'assistant'
  content: string
  citations?: Citation[]
  tools?: { name: string; state: 'running' | 'done'; preview?: string }[]
  streaming?: boolean
}>()

const { rendered, citationNumber, citationAnchor } = useCitationMarkdown(
  () => props.content,
  () => props.citations,
)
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
        <div v-else class="prose prose-sm max-w-none dark:prose-invert" v-html="rendered" />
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
        <a
          v-for="(citation, index) in citations"
          :id="citationAnchor(citationNumber(citation, index))"
          :key="`${citation.document_id}-${citation.page}-${citationNumber(citation, index)}`"
          :href="`/api/documents/${citation.document_id}/file`"
          target="_blank"
          rel="noopener noreferrer"
          class="inline-flex scroll-mt-4 items-center gap-1 rounded border border-muted px-1.5 py-0.5 text-xs text-muted transition hover:text-default target:border-primary target:text-default target:ring-2 target:ring-primary/30"
        >
          <span class="font-semibold">[{{ citationNumber(citation, index) }}]</span>
          <UIcon name="i-lucide-file-text" class="size-3" />
          {{ citation.title }}<span v-if="citation.page"> · p.{{ citation.page }}</span>
        </a>
      </div>
    </div>
  </div>
</template>

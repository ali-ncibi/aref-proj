<script setup lang="ts">
import MarkdownIt from 'markdown-it'
import type { components } from '~/types/api'
import type { Citation } from '~/composables/useChatStream'

type DocumentPageOut = components['schemas']['DocumentPageOut']
type Box = components['schemas']['PageHighlight']

const open = defineModel<boolean>('open', { default: false })
const props = defineProps<{
  documentId: string
  title: string
  contentType?: string
  page: number | null
  snippet?: string
  boxes?: Box[]
}>()

const api = useApi()
const data = ref<DocumentPageOut | null>(null)
const text = ref<string | null>(null)
const kind = ref('')
const loading = ref(false)
const error = ref('')
const unsupported = ref(false)
const currentPage = ref(1)
const zoom = ref(1)
const copied = ref(false)
const copyFailed = ref(false)
const scroller = ref<HTMLElement | null>(null)

const citedPage = computed(() => props.page)
// A deep link has no citation, so the file name comes from the page itself.
const heading = computed(() => props.title || data.value?.filename || 'Document')
// Without a cited page, the heading or content type still tells a PDF apart.
const isPdf = computed(
  () =>
    citedPage.value !== null ||
    (props.contentType ?? '').toLowerCase().includes('pdf') ||
    /\.pdf$/i.test(heading.value),
)

// The saved boxes belong to the cited page only.
const boxes = computed<Box[]>(() => {
  if (citedPage.value === null) return []
  if (currentPage.value !== citedPage.value) return []
  if (props.boxes?.length) return props.boxes
  return data.value?.highlights ?? []
})
const isMarkdown = computed(() => /\.(md|markdown)$/i.test(heading.value))
const isText = computed(() => kind.value === 'text')

const description = computed(() => {
  if (isPdf.value) {
    const total = data.value?.page_count
    return total ? `Page ${currentPage.value} of ${total}` : `Page ${currentPage.value}`
  }
  if (kind.value === 'document') return 'Word document'
  if (kind.value === 'spreadsheet') return 'Spreadsheet'
  if (kind.value === 'presentation') return 'Presentation'
  return 'Document'
})

const noHighlight = computed(() => {
  if (!isPdf.value || loading.value || error.value) return ''
  if (citedPage.value === null || currentPage.value !== citedPage.value) return ''
  if (data.value && !data.value.has_text) {
    return 'This page is a scan with no text layer, so the passage cannot be marked.'
  }
  if (data.value && boxes.value.length === 0) {
    return 'The passage is not marked on this page.'
  }
  return ''
})

const copyText = computed(() => props.snippet?.trim() || text.value?.trim() || '')
const canCopy = computed(() => copyText.value.length > 0)

const md = new MarkdownIt({ html: false, linkify: true, breaks: true })
const renderLink =
  md.renderer.rules.link_open ??
  ((tokens, idx, options, _env, self) => self.renderToken(tokens, idx, options))
md.renderer.rules.link_open = (tokens, idx, options, env, self) => {
  if (!/^https?:\/\//i.test(tokens[idx]?.attrGet('href') ?? '')) tokens[idx]?.attrSet('href', '#')
  tokens[idx]?.attrSet('target', '_blank')
  tokens[idx]?.attrSet('rel', 'noopener noreferrer nofollow')
  return renderLink(tokens, idx, options, env, self)
}
const rendered = computed(() =>
  isMarkdown.value && text.value ? md.render(text.value) : '',
)

async function load() {
  data.value = null
  text.value = null
  kind.value = ''
  error.value = ''
  unsupported.value = false
  if (!props.documentId) return
  loading.value = true
  try {
    if (isPdf.value) {
      const page = currentPage.value || citedPage.value || 1
      // With saved boxes the page is only a picture; older citations still search.
      const useSearch =
        citedPage.value !== null && page === citedPage.value && !props.boxes?.length
      data.value = await api<DocumentPageOut>(`/documents/${props.documentId}/page`, {
        query: useSearch ? { page, text: props.snippet ?? '' } : { page },
      })
      await scrollToHighlight()
    } else {
      const result = await api<{ kind: string; text: string }>(
        `/documents/${props.documentId}/text`,
      )
      kind.value = result.kind
      text.value = result.text
    }
  } catch (err: unknown) {
    const detail = (err as { data?: { detail?: { message?: string } } }).data?.detail
    if (isPdf.value) {
      error.value = detail?.message || 'Could not show this page.'
    } else {
      unsupported.value = true
      error.value = detail?.message || 'This file type cannot be shown in the preview.'
    }
  } finally {
    loading.value = false
  }
}

async function scrollToHighlight() {
  await nextTick()
  const el = scroller.value
  const size = data.value
  const first = boxes.value[0]
  if (!el || !size || !first) return
  const image = el.querySelector('img')
  if (!image) return
  const imageHeight = image.getBoundingClientRect().height
  const target = (first.y / size.height) * imageHeight
  el.scrollTop = Math.max(0, target - el.clientHeight / 3)
}

function go(delta: number) {
  const total = data.value?.page_count ?? currentPage.value
  const next = Math.min(Math.max(1, currentPage.value + delta), total)
  if (next === currentPage.value) return
  currentPage.value = next
  void load()
}

async function copyPassage() {
  if (!canCopy.value) return
  try {
    await navigator.clipboard.writeText(copyText.value)
    copied.value = true
    setTimeout(() => (copied.value = false), 1500)
  } catch {
    // A blocked clipboard must not replace the document with an error box.
    copyFailed.value = true
    setTimeout(() => (copyFailed.value = false), 2500)
  }
}

function boxStyle(box: Box) {
  const size = data.value
  if (!size) return {}
  return {
    left: `${(box.x / size.width) * 100}%`,
    top: `${(box.y / size.height) * 100}%`,
    width: `${(box.width / size.width) * 100}%`,
    height: `${(box.height / size.height) * 100}%`,
  }
}

watch(open, (value) => {
  if (!value) return
  zoom.value = 1
  currentPage.value = citedPage.value ?? 1
  void load()
})

// A larger page can push the passage below the fold, so follow it again.
watch(zoom, () => {
  if (!open.value) return
  setTimeout(() => void scrollToHighlight(), 60)
})
</script>

<template>
  <USlideover
    v-model:open="open"
    side="right"
    :title="heading"
    :description="description"
    :ui="{ content: 'w-full sm:max-w-2xl' }"
  >
    <template #body>
      <div class="flex h-full flex-col gap-3">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div v-if="isPdf" class="flex items-center gap-1">
            <UButton
              icon="i-lucide-chevron-left"
              color="neutral"
              variant="soft"
              size="xs"
              :disabled="currentPage <= 1"
              aria-label="Previous page"
              @click="go(-1)"
            />
            <span class="min-w-16 text-center text-xs tabular-nums">
              {{ currentPage }} / {{ data?.page_count ?? '…' }}
            </span>
            <UButton
              icon="i-lucide-chevron-right"
              color="neutral"
              variant="soft"
              size="xs"
              :disabled="!!data && currentPage >= data.page_count"
              aria-label="Next page"
              @click="go(1)"
            />
          </div>
          <div v-else />

          <div class="flex items-center gap-1">
            <template v-if="isPdf">
              <UButton
                icon="i-lucide-zoom-out"
                color="neutral"
                variant="ghost"
                size="xs"
                :disabled="zoom <= 1"
                aria-label="Zoom out"
                @click="zoom = Math.max(1, zoom - 0.5)"
              />
              <span class="w-10 text-center text-xs tabular-nums">{{ Math.round(zoom * 100) }}%</span>
              <UButton
                icon="i-lucide-zoom-in"
                color="neutral"
                variant="ghost"
                size="xs"
                :disabled="zoom >= 3"
                aria-label="Zoom in"
                @click="zoom = Math.min(3, zoom + 0.5)"
              />
            </template>
            <UButton
              v-if="citedPage !== null || snippet"
              :icon="copied ? 'i-lucide-check' : 'i-lucide-copy'"
              :label="copied ? 'Copied' : 'Copy passage'"
              color="neutral"
              variant="soft"
              size="xs"
              :disabled="!canCopy"
              @click="copyPassage"
            />
          </div>
        </div>

        <p v-if="copyFailed" class="text-xs text-muted">
          The browser blocked the clipboard. Select the text and copy it by hand.
        </p>

        <div v-if="loading" class="flex justify-center py-10">
          <UIcon name="i-lucide-loader-circle" class="size-5 animate-spin text-muted" />
        </div>

        <div
          v-else-if="error && !unsupported"
          class="rounded-lg border border-dashed p-6 text-center text-sm text-muted"
        >
          {{ error }}
        </div>

        <div v-else-if="unsupported" class="rounded-lg border border-dashed p-8 text-center">
          <UIcon name="i-lucide-file" class="mx-auto size-8 text-muted" />
          <p class="mt-3 font-medium break-all">{{ heading }}</p>
          <p class="mx-auto mt-1 max-w-md text-sm text-muted">
            {{ error }}
          </p>
        </div>

        <template v-else-if="isPdf && data">
          <UAlert
            v-if="noHighlight"
            color="neutral"
            variant="soft"
            icon="i-lucide-info"
            :description="noHighlight"
          />
          <div ref="scroller" class="max-h-[calc(100vh-14rem)] overflow-auto rounded-lg border border-muted bg-white p-1">
            <div class="relative mx-auto" :style="{ width: `${zoom * 100}%` }">
              <img
                :src="data.image"
                :alt="`${title}, page ${data.page}`"
                class="block h-auto w-full"
              />
              <div
                v-for="(box, index) in boxes"
                :key="index"
                class="pointer-events-none absolute rounded-sm bg-yellow-300/45 ring-1 ring-yellow-500/50"
                :style="boxStyle(box)"
              />
            </div>
          </div>
        </template>

        <div
          v-else-if="text !== null"
          class="max-h-[calc(100vh-14rem)] overflow-auto rounded-lg border p-4"
        >
          <div
            v-if="isMarkdown"
            class="prose prose-sm max-w-none dark:prose-invert"
            v-html="rendered"
          />
          <pre v-else class="font-mono text-xs whitespace-pre-wrap wrap-break-word text-default">{{
            text
          }}</pre>
          <p v-if="isText && !isMarkdown" class="mt-3 text-xs text-muted">Plain text file.</p>
        </div>
      </div>
    </template>
  </USlideover>
</template>

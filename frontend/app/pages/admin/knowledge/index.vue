<script setup lang="ts">
import type { components } from '~/types/api'

type KnowledgeBaseOut = components['schemas']['KnowledgeBaseOut']
type CategoryOut = components['schemas']['CategoryOut']
type DocumentOut = components['schemas']['DocumentOut']
type DocumentProgress = components['schemas']['DocumentProgress']
type ReindexOut = components['schemas']['ReindexOut']

definePageMeta({ middleware: 'admin', layout: 'admin' })

const api = useApi()
const toast = useToast()
const route = useRoute()
const kbs = ref<KnowledgeBaseOut[]>([])
const selected = ref<string | null>(null)
const categories = ref<CategoryOut[]>([])
const newKb = reactive({ open: false, name: '', description: '' })
const newCategory = ref('')
const uploadCategory = ref<string | undefined>(undefined)
const uploading = ref(false)
const reindexing = ref(false)
const previewOpen = ref(false)
const previewDoc = ref<DocumentOut | null>(null)
const { documents, pending, start, stop, refresh } = useIngestionStatus()

const current = computed(() => kbs.value.find((kb) => kb.id === selected.value) ?? null)
const uploadsLabel = computed(() => (uploading.value ? 'Uploading…' : 'Upload document'))
const visibleDocuments = computed(() =>
  documents.value.filter((doc) => doc.knowledge_base_id === selected.value),
)
const failedDocuments = computed(() =>
  documents.value.filter((doc) => doc.status === 'failed'),
)

function kbName(id: string) {
  return kbs.value.find((kb) => kb.id === id)?.name ?? 'Unknown knowledge base'
}

function formatDate(value: string) {
  return new Date(value).toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function formatElapsed(seconds: number) {
  if (seconds < 60) return `${seconds} s`
  const minutes = Math.floor(seconds / 60)
  if (minutes < 60) return `${minutes} min`
  return `${Math.floor(minutes / 60)} h ${minutes % 60} min`
}

// Short text for the spinner badge, so a long file shows a page.
const activeProgress = computed(
  () => documents.value.find((doc) => doc.status === 'pending')?.progress ?? null,
)
const indexingLabel = computed(() => {
  const progress = activeProgress.value
  if (!progress) return 'waiting for the worker'
  if (progress.stage === 'reading' && progress.page && progress.total_pages) {
    const pages =
      progress.page_from && progress.page_from !== progress.page
        ? `pages ${progress.page_from}–${progress.page}`
        : `page ${progress.page}`
    return `${pages} of ${progress.total_pages}`
  }
  if (progress.total) {
    const percent = Math.min(99, Math.round(((progress.done ?? 0) / progress.total) * 100))
    return `${percent}% of the file`
  }
  return 'reading the file'
})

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

const columns = [
  { accessorKey: 'title', header: 'Title' },
  { accessorKey: 'status', header: 'Status' },
  { accessorKey: 'source', header: 'Source' },
  { accessorKey: 'created_at', header: 'Added' },
  { id: 'actions', header: '' },
]

async function loadKbs() {
  kbs.value = await api<KnowledgeBaseOut[]>('/admin/knowledge-bases')
  if (!selected.value && kbs.value.length) {
    const wanted = String(route.query.kb ?? '')
    selected.value = kbs.value.find((kb) => kb.id === wanted)?.id ?? kbs.value[0]!.id
  }
  await loadCategories()
}

async function loadCategories() {
  categories.value = selected.value
    ? await api<CategoryOut[]>(`/admin/knowledge-bases/${selected.value}/categories`)
    : []
}

async function createKb() {
  if (!newKb.name.trim()) return
  const created = await api<KnowledgeBaseOut>('/admin/knowledge-bases', {
    method: 'POST',
    body: { name: newKb.name, description: newKb.description },
  })
  newKb.open = false
  newKb.name = ''
  newKb.description = ''
  await loadKbs()
  selected.value = created.id
  toast.add({ title: 'Knowledge base created', color: 'success' })
}

async function createCategory() {
  if (!selected.value || !newCategory.value.trim()) return
  await api(`/admin/knowledge-bases/${selected.value}/categories`, {
    method: 'POST',
    body: { name: newCategory.value },
  })
  newCategory.value = ''
  await loadCategories()
}

async function removeCategory(id: string) {
  await api(`/admin/categories/${id}`, { method: 'DELETE' })
  await loadCategories()
}

async function upload(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file || !selected.value) return
  uploading.value = true
  try {
    const form = new FormData()
    form.append('file', file)
    if (uploadCategory.value) form.append('category_id', uploadCategory.value)
    await api(`/admin/knowledge-bases/${selected.value}/documents`, {
      method: 'POST',
      body: form,
    })
    toast.add({ title: `${file.name} queued for indexing`, color: 'success' })
    await refresh()
  } catch {
    toast.add({ title: 'Upload failed', color: 'error' })
  } finally {
    uploading.value = false
    input.value = ''
  }
}

async function reindexAll() {
  if (!selected.value || reindexing.value) return
  reindexing.value = true
  try {
    const result = await api<ReindexOut>(`/admin/knowledge-bases/${selected.value}/reindex`, {
      method: 'POST',
    })
    toast.add({
      title: `${result.queued} documents queued for re-indexing`,
      color: 'success',
    })
    await refresh()
  } catch {
    toast.add({ title: 'Could not queue the re-index', color: 'error' })
  } finally {
    reindexing.value = false
  }
}

async function reindex(document: DocumentOut) {
  await api(`/admin/documents/${document.id}/reindex`, { method: 'POST' })
  await refresh()
}

async function removeDocument(document: DocumentOut) {
  await api(`/admin/documents/${document.id}`, { method: 'DELETE' })
  await refresh()
}

function openPreview(document: DocumentOut) {
  previewDoc.value = document
  previewOpen.value = true
}

function statusColor(status: string) {
  if (status === 'ready') return 'success'
  if (status === 'failed') return 'error'
  return 'warning'
}

onMounted(async () => {
  await loadKbs()
  start()
})
onUnmounted(stop)
watch(selected, loadCategories)
</script>

<template>
  <UDashboardPanel>
    <template #header>
      <UDashboardNavbar title="Knowledge">
        <template #leading>
          <UDashboardSidebarCollapse />
        </template>
        <template #right>
          <div class="flex items-center gap-2">
            <UColorModeButton size="xs" />
            <UBadge v-if="pending" color="warning" variant="subtle">
              indexing · {{ indexingLabel }}
            </UBadge>
            <UButton icon="i-lucide-plus" label="New knowledge base" @click="newKb.open = true" />
          </div>
        </template>
      </UDashboardNavbar>
    </template>

    <template #body>
      <div class="w-full space-y-5 p-6">
        <div class="space-y-1">
          <h2 class="text-lg font-semibold">Knowledge</h2>
          <p class="text-sm text-muted">Documents and Drive folders that agents search.</p>
        </div>

        <div v-if="!kbs.length" class="rounded-lg border border-dashed p-8 text-center text-sm text-muted">
          Create a knowledge base to start uploading documents.
        </div>

        <template v-else>
          <UCard v-if="failedDocuments.length">
            <template #header>
              <div class="flex items-center justify-between gap-3">
                <p class="text-sm font-medium">Indexing failures</p>
                <UBadge color="error" variant="subtle" size="sm">
                  {{ failedDocuments.length }}
                </UBadge>
              </div>
            </template>

            <div class="space-y-2">
              <div
                v-for="doc in failedDocuments"
                :key="doc.id"
                class="flex flex-wrap items-start gap-3 rounded-lg border border-default p-3"
              >
                <div class="min-w-0 flex-1">
                  <button
                    type="button"
                    class="max-w-full truncate text-start text-sm font-medium text-primary hover:underline"
                    :title="doc.title"
                    @click="openPreview(doc)"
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
                    @click="reindex(doc)"
                  />
                  <UButton
                    size="xs"
                    color="neutral"
                    variant="ghost"
                    label="Open"
                    @click="selected = doc.knowledge_base_id"
                  />
                </div>
              </div>
            </div>
          </UCard>

          <div class="flex flex-wrap items-center gap-2">
            <UButton
              v-for="kb in kbs"
              :key="kb.id"
              :label="kb.name"
              :color="selected === kb.id ? 'primary' : 'neutral'"
              :variant="selected === kb.id ? 'soft' : 'ghost'"
              @click="selected = kb.id"
            />
          </div>

          <UCard v-if="current">
            <template #header>
              <div class="flex items-start justify-between gap-3">
                <div>
                  <p class="font-medium">{{ current.name }}</p>
                  <p class="text-sm text-muted">{{ current.description || 'No description.' }}</p>
                </div>
                <UButton
                  icon="i-lucide-refresh-cw"
                  label="Re-index all"
                  size="sm"
                  color="neutral"
                  variant="outline"
                  :loading="reindexing"
                  @click="reindexAll"
                />
              </div>
            </template>

            <div class="space-y-4">
              <AdminKnowledgeSources :knowledge-base-id="current.id" @changed="refresh" />

              <div>
                <p class="mb-2 text-xs font-medium uppercase text-muted">Categories</p>
                <div class="flex flex-wrap items-center gap-2">
                  <UBadge
                    v-for="category in categories"
                    :key="category.id"
                    color="neutral"
                    variant="subtle"
                    class="cursor-pointer"
                    @click="removeCategory(category.id)"
                  >
                    {{ category.name }} ✕
                  </UBadge>
                  <UInput
                    v-model="newCategory"
                    placeholder="New category"
                    size="xs"
                    @keyup.enter="createCategory"
                  />
                </div>
              </div>

              <div class="flex flex-wrap items-end gap-2">
                <USelect
                  v-model="uploadCategory"
                  :items="categories.map((c) => ({ label: c.name, value: c.id }))"
                  placeholder="No category"
                  size="sm"
                  class="min-w-40"
                />
                <label class="inline-flex">
                  <input type="file" class="hidden" @change="upload" />
                  <UButton
                    as="span"
                    icon="i-lucide-upload"
                    :loading="uploading"
                    :label="uploadsLabel"
                  />
                </label>
              </div>

              <UTable :data="visibleDocuments" :columns="columns">
                <template #title-cell="{ row }">
                  <button
                    type="button"
                    class="max-w-full truncate text-start text-sm text-primary hover:underline"
                    :title="row.original.title"
                    @click="openPreview(row.original)"
                  >
                    {{ row.original.title }}
                  </button>
                </template>
                <template #status-cell="{ row }">
                  <UBadge :color="statusColor(row.original.status)" variant="subtle" size="sm">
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
                  <span class="text-xs text-muted">
                    {{ new Date(row.original.created_at).toLocaleString() }}
                  </span>
                </template>
                <template #actions-cell="{ row }">
                  <div class="flex justify-end gap-1">
                    <UButton
                      icon="i-lucide-refresh-cw"
                      size="xs"
                      color="neutral"
                      variant="ghost"
                      aria-label="Re-index"
                      @click="reindex(row.original)"
                    />
                    <UButton
                      icon="i-lucide-trash-2"
                      size="xs"
                      color="error"
                      variant="ghost"
                      aria-label="Delete"
                      @click="removeDocument(row.original)"
                    />
                  </div>
                </template>
              </UTable>
              <p v-if="!visibleDocuments.length" class="text-sm text-muted">No documents yet.</p>
            </div>
          </UCard>
        </template>
      </div>
    </template>
  </UDashboardPanel>

  <UModal v-model:open="newKb.open" title="New knowledge base">
    <template #body>
      <div class="space-y-3">
        <UFormField label="Name">
          <UInput v-model="newKb.name" class="w-full" />
        </UFormField>
        <UFormField label="Description">
          <UTextarea v-model="newKb.description" class="w-full" :rows="3" />
        </UFormField>
      </div>
    </template>
    <template #footer>
      <div class="flex justify-end gap-2">
        <UButton color="neutral" variant="ghost" label="Cancel" @click="newKb.open = false" />
        <UButton label="Create" @click="createKb" />
      </div>
    </template>
  </UModal>

  <ChatDocumentPreview
    v-model:open="previewOpen"
    :document-id="previewDoc?.id ?? ''"
    :title="previewDoc?.title ?? ''"
    :content-type="previewDoc?.content_type ?? ''"
    :page="null"
    :snippet="''"
    :boxes="[]"
  />
</template>

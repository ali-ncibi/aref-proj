<script setup lang="ts">
import type { components } from '~/types/api'
import { apiErrorMessage } from '~/utils/apiError'
import { formatElapsed } from '~/utils/format'

type KnowledgeBaseOut = components['schemas']['KnowledgeBaseOut']
type CategoryOut = components['schemas']['CategoryOut']
type DocumentOut = components['schemas']['DocumentOut']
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
const { documents, start, stop, refresh } = useIngestionStatus()

const current = computed(() => kbs.value.find((kb) => kb.id === selected.value) ?? null)
const uploadsLabel = computed(() => (uploading.value ? 'Uploading…' : 'Upload document'))
const visibleDocuments = computed(() =>
  documents.value.filter((doc) => doc.knowledge_base_id === selected.value),
)
const failedDocuments = computed(() =>
  documents.value.filter((doc) => doc.status === 'failed'),
)
const selectedPending = computed(() =>
  visibleDocuments.value.some((doc) => doc.status === 'pending'),
)

// Short text for the spinner badge, so a long file shows a page.
const activeProgress = computed(
  () => visibleDocuments.value.find((doc) => doc.status === 'pending')?.progress ?? null,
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

async function loadKbs() {
  kbs.value = await api<KnowledgeBaseOut[]>('/admin/knowledge-bases')
  if (!selected.value && kbs.value.length) {
    const wanted = String(route.query.kb ?? '')
    selected.value = kbs.value.find((kb) => kb.id === wanted)?.id ?? kbs.value[0]!.id
  }
}

async function loadCategories() {
  if (!selected.value) {
    categories.value = []
    return
  }
  try {
    categories.value = await api<CategoryOut[]>(
      `/admin/knowledge-bases/${selected.value}/categories`,
    )
  } catch (error) {
    categories.value = []
    toast.add({
      title: apiErrorMessage(error, 'Could not load the categories'),
      color: 'error',
    })
  }
}

async function createKb() {
  if (!newKb.name.trim()) return
  try {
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
  } catch (error) {
    toast.add({
      title: apiErrorMessage(error, 'Could not create the knowledge base'),
      color: 'error',
    })
  }
}

async function createCategory() {
  if (!selected.value || !newCategory.value.trim()) return
  try {
    await api(`/admin/knowledge-bases/${selected.value}/categories`, {
      method: 'POST',
      body: { name: newCategory.value },
    })
    newCategory.value = ''
    await loadCategories()
  } catch (error) {
    toast.add({
      title: apiErrorMessage(error, 'Could not create the category'),
      color: 'error',
    })
  }
}

async function removeCategory(id: string) {
  if (!window.confirm('Delete this category? Documents keep their content and lose this category.')) {
    return
  }
  try {
    await api(`/admin/categories/${id}`, { method: 'DELETE' })
    await loadCategories()
    toast.add({ title: 'Category deleted', color: 'success' })
  } catch (error) {
    toast.add({
      title: apiErrorMessage(error, 'Could not delete the category'),
      color: 'error',
    })
  }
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
  } catch (error) {
    toast.add({ title: apiErrorMessage(error, 'Upload failed'), color: 'error' })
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
  } catch (error) {
    toast.add({
      title: apiErrorMessage(error, 'Could not queue the re-index'),
      color: 'error',
    })
  } finally {
    reindexing.value = false
  }
}

async function reindex(document: DocumentOut) {
  try {
    await api(`/admin/documents/${document.id}/reindex`, { method: 'POST' })
    await refresh()
  } catch (error) {
    toast.add({
      title: apiErrorMessage(error, 'Could not queue the re-index'),
      color: 'error',
    })
  }
}

async function removeDocument(document: DocumentOut) {
  if (!window.confirm(`Delete "${document.title}" and its indexed content?`)) return
  try {
    await api(`/admin/documents/${document.id}`, { method: 'DELETE' })
    await refresh()
    toast.add({ title: 'Document deleted', color: 'success' })
  } catch (error) {
    toast.add({
      title: apiErrorMessage(error, 'Could not delete the document'),
      color: 'error',
    })
  }
}

function openPreview(document: DocumentOut) {
  previewDoc.value = document
  previewOpen.value = true
}

onMounted(async () => {
  try {
    await loadKbs()
  } catch (error) {
    toast.add({
      title: apiErrorMessage(error, 'Could not load the knowledge bases'),
      color: 'error',
    })
  }
  start()
})
onUnmounted(stop)
// loadKbs sets the initial selection; the watch loads categories once per change.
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
            <UBadge v-if="selectedPending" color="warning" variant="subtle">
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
          <AdminKnowledgeFailures
            :documents="failedDocuments"
            :kbs="kbs"
            @reindex="reindex"
            @select="selected = $event"
            @preview="openPreview"
          />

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

              <AdminKnowledgeDocumentTable
                :documents="visibleDocuments"
                @reindex="reindex"
                @remove="removeDocument"
                @preview="openPreview"
              />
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

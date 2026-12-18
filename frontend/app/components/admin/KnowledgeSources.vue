<script setup lang="ts">
import type { components } from '~/types/api'

import { apiErrorMessage } from '~/utils/apiError'
import { formatDate } from '~/utils/format'
import { connectorStatusColor } from '~/utils/status'

type ConnectorOut = components['schemas']['ConnectorOut']

const props = defineProps<{ knowledgeBaseId: string }>()
const emit = defineEmits<{ changed: [] }>()

const api = useApi()
const toast = useToast()
const pollMs = useRuntimeConfig().public.pollInterval
const route = useRoute()
const router = useRouter()

const connectors = ref<ConnectorOut[]>([])
const loading = ref(true)
const saving = ref(false)
const syncingId = ref('')
const reindexingId = ref('')
let disposed = false
let syncTimer: ReturnType<typeof setTimeout> | null = null
let syncWaitResolve: (() => void) | null = null

const modal = reactive({ open: false, id: '', name: 'Google Drive', folder_id: '' })
const editing = computed(() => Boolean(modal.id))
const rows = computed(() =>
  connectors.value.filter((row) => row.knowledge_base_id === props.knowledgeBaseId),
)

const errors: Record<string, string> = {
  not_configured: 'Set the Google Drive app on the Connectors page first.',
  denied: 'Google sign-in was cancelled.',
  state: 'The sign-in link expired. Try again.',
}

function statusOf(connector: ConnectorOut): string {
  if (!connector.has_credentials) return 'Not connected'
  if (!connector.enabled) return 'Paused'
  if (connector.last_error) return 'Last sync failed'
  return 'Connected'
}

function wait(ms: number) {
  return new Promise<void>((resolve) => {
    syncWaitResolve = resolve
    syncTimer = setTimeout(() => {
      syncTimer = null
      syncWaitResolve = null
      resolve()
    }, ms)
  })
}

async function load() {
  loading.value = true
  try {
    const rows = await api<ConnectorOut[]>('/admin/connectors')
    if (!disposed) connectors.value = rows
  } catch (error) {
    if (!disposed) {
      toast.add({
        title: apiErrorMessage(error, 'Could not load the sources'),
        color: 'error',
      })
    }
  } finally {
    if (!disposed) loading.value = false
  }
}

function openCreate() {
  modal.id = ''
  modal.name = 'Google Drive'
  modal.folder_id = ''
  modal.open = true
}

function openEdit(connector: ConnectorOut) {
  modal.id = connector.id
  modal.name = connector.name
  modal.folder_id = connector.folder_id
  modal.open = true
}

async function saveSource() {
  saving.value = true
  try {
    if (editing.value) {
      await api(`/admin/connectors/${modal.id}`, {
        method: 'PATCH',
        body: { name: modal.name, folder_id: modal.folder_id },
      })
      modal.open = false
      await load()
      toast.add({ title: 'Source updated', color: 'success' })
      return
    }
    const created = await api<ConnectorOut>('/admin/connectors', {
      method: 'POST',
      body: {
        knowledge_base_id: props.knowledgeBaseId,
        name: modal.name,
        folder_id: modal.folder_id,
      },
    })
    modal.open = false
    await load()
    connect(created)
  } catch (error) {
    toast.add({ title: apiErrorMessage(error, 'Could not save the source'), color: 'error' })
  } finally {
    saving.value = false
  }
}

function connect(connector: ConnectorOut) {
  const back = `/admin/knowledge?kb=${props.knowledgeBaseId}`
  window.location.href = `/api/admin/connectors/${connector.id}/oauth/start?return_to=${encodeURIComponent(back)}`
}

async function toggle(connector: ConnectorOut) {
  try {
    await api(`/admin/connectors/${connector.id}`, {
      method: 'PATCH',
      body: { enabled: !connector.enabled },
    })
    await load()
  } catch (error) {
    toast.add({ title: apiErrorMessage(error, 'Could not change the source'), color: 'error' })
  }
}

async function reindexFiles(connector: ConnectorOut) {
  if (reindexingId.value) return
  reindexingId.value = connector.id
  try {
    const result = await api<{ queued: number }>(
      `/admin/connectors/${connector.id}/reindex`,
      { method: 'POST' },
    )
    toast.add({
      title: `${result.queued} documents queued for re-indexing`,
      color: 'success',
    })
    emit('changed')
  } catch (error) {
    toast.add({ title: apiErrorMessage(error, 'Could not queue the re-index'), color: 'error' })
  } finally {
    reindexingId.value = ''
  }
}

async function syncNow(connector: ConnectorOut) {
  if (syncingId.value) return
  syncingId.value = connector.id
  const before = connector.last_sync_at
  try {
    await api(`/admin/connectors/${connector.id}/sync`, { method: 'POST' })
  } catch (error) {
    if (!disposed) {
      toast.add({ title: apiErrorMessage(error, 'Could not start the sync'), color: 'error' })
      syncingId.value = ''
    }
    return
  }
  try {
    for (let attempt = 0; attempt < 80; attempt += 1) {
      if (disposed) return
      await wait(pollMs)
      if (disposed) return
      const rowsNow = await api<ConnectorOut[]>('/admin/connectors')
      if (disposed) return
      connectors.value = rowsNow
      const row = rowsNow.find((item) => item.id === connector.id)
      if (!row) return
      if (row.last_sync_at && row.last_sync_at !== before) {
        toast.add(
          row.last_error
            ? { title: 'Sync failed', description: row.last_error, color: 'error' }
            : { title: 'Sync finished', color: 'success' },
        )
        emit('changed')
        return
      }
    }
    if (!disposed) {
      toast.add({ title: 'The sync is still running. Reload the page later.', color: 'warning' })
    }
  } catch (error) {
    if (!disposed) {
      toast.add({ title: apiErrorMessage(error, 'Could not check the sync'), color: 'error' })
    }
  } finally {
    if (!disposed) syncingId.value = ''
  }
}

async function remove(connector: ConnectorOut) {
  if (!window.confirm(`Remove ${connector.name} and its files from this knowledge base?`)) return
  try {
    await api(`/admin/connectors/${connector.id}`, { method: 'DELETE' })
    await load()
    emit('changed')
    toast.add({ title: 'Source removed', color: 'success' })
  } catch (error) {
    toast.add({ title: apiErrorMessage(error, 'The source was not removed'), color: 'error' })
  }
}

function clearQuery() {
  const query = { ...route.query }
  delete query.connected
  delete query.error
  router.replace({ query })
}

onMounted(async () => {
  disposed = false
  await load()
  if (disposed) return
  const error = String(route.query.error || '')
  if (route.query.connected) {
    toast.add({ title: 'Drive account connected', color: 'success' })
  } else if (error) {
    toast.add({
      title: 'Could not connect Drive',
      description: errors[error] || error,
      color: 'error',
    })
  }
  if (error || route.query.connected) clearQuery()
})

onUnmounted(() => {
  disposed = true
  if (syncTimer) clearTimeout(syncTimer)
  syncTimer = null
  syncWaitResolve?.()
  syncWaitResolve = null
})

watch(() => props.knowledgeBaseId, () => void load())
</script>

<template>
  <div class="space-y-3 rounded-lg border border-default p-4">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div>
        <p class="text-sm font-medium">Sources</p>
        <p class="text-xs text-muted">
          Copy a Google Drive folder into this knowledge base. Google Docs, Sheets and Slides are
          exported so they can be read.
        </p>
      </div>
      <UButton
        icon="i-lucide-plus"
        label="New source"
        size="sm"
        color="neutral"
        variant="outline"
        @click="openCreate"
      />
    </div>

    <div v-if="loading" class="flex justify-center py-4">
      <UIcon name="i-lucide-loader-circle" class="size-4 animate-spin text-muted" />
    </div>

    <p v-else-if="!rows.length" class="text-sm text-muted">
      No source yet. Add one, then connect the Drive account.
    </p>

    <div v-else class="space-y-2">
      <div
        v-for="row in rows"
        :key="row.id"
        class="flex flex-wrap items-start gap-3 rounded-lg border border-default p-3"
      >
        <div class="min-w-0 flex-1 space-y-1">
          <div class="flex flex-wrap items-center gap-2">
            <span class="text-sm font-medium">{{ row.name }}</span>
            <UBadge :color="connectorStatusColor(row)" variant="subtle" size="sm">
              {{ statusOf(row) }}
            </UBadge>
          </div>
          <p class="text-xs text-muted">
            {{ row.folder_id ? `Folder ${row.folder_id}` : 'Whole Drive' }} ·
            {{ row.account_email || 'No account' }} · Last sync
            {{ formatDate(row.last_sync_at, undefined, 'Never') }}
          </p>
          <p v-if="row.last_error" class="text-xs text-red-700 dark:text-red-400">
            {{ row.last_error }}
          </p>
        </div>
        <div class="flex shrink-0 items-center gap-1">
          <USwitch
            :model-value="row.enabled"
            size="sm"
            aria-label="Enabled"
            @update:model-value="toggle(row)"
          />
          <UButton
            icon="i-lucide-plug"
            size="xs"
            color="neutral"
            variant="ghost"
            :aria-label="row.has_credentials ? 'Reconnect' : 'Connect'"
            @click="connect(row)"
          />
          <UButton
            icon="i-lucide-zap"
            size="xs"
            color="neutral"
            variant="ghost"
            aria-label="Sync now"
            :disabled="!row.has_credentials"
            :loading="syncingId === row.id"
            @click="syncNow(row)"
          />
          <UButton
            icon="i-lucide-refresh-cw"
            size="xs"
            color="neutral"
            variant="ghost"
            aria-label="Re-index files"
            :loading="reindexingId === row.id"
            @click="reindexFiles(row)"
          />
          <UButton
            icon="i-lucide-pencil"
            size="xs"
            color="neutral"
            variant="ghost"
            aria-label="Edit source"
            @click="openEdit(row)"
          />
          <UButton
            icon="i-lucide-trash-2"
            size="xs"
            color="error"
            variant="ghost"
            aria-label="Remove source"
            @click="remove(row)"
          />
        </div>
      </div>
    </div>
  </div>

  <UModal v-model:open="modal.open" :title="editing ? 'Edit source' : 'New source'">
    <template #body>
      <div class="space-y-3">
        <UFormField label="Name">
          <UInput v-model="modal.name" class="w-full" />
        </UFormField>
        <UFormField
          label="Drive folder"
          help="Paste the folder ID from the Drive URL, or leave empty to copy the whole Drive."
        >
          <UInput v-model="modal.folder_id" class="w-full font-mono text-xs" />
        </UFormField>
        <p v-if="!editing" class="text-xs text-muted">
          After you save, Google asks you to sign in and allow read-only access.
        </p>
      </div>
    </template>
    <template #footer>
      <div class="flex justify-end gap-2">
        <UButton color="neutral" variant="ghost" label="Cancel" @click="modal.open = false" />
        <UButton
          :label="editing ? 'Save' : 'Save and connect'"
          :loading="saving"
          @click="saveSource"
        />
      </div>
    </template>
  </UModal>
</template>

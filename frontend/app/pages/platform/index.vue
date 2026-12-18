<script setup lang="ts">
import type { PlatformTenant } from '~/types/platform'

import PlatformTenantFormModal from '~/components/platform/TenantFormModal.vue'
import PlatformTenantPurgeModal from '~/components/platform/TenantPurgeModal.vue'
import { apiErrorMessage } from '~/utils/apiError'
import { formatBytes } from '~/utils/format'

definePageMeta({ middleware: 'platform', layout: 'admin' })

const api = useApi()
const toast = useToast()

const tenants = ref<PlatformTenant[]>([])
const loading = ref(true)
const formOpen = ref(false)
const editingTenant = ref<PlatformTenant | null>(null)
const purgeOpen = ref(false)
const purgingTenant = ref<PlatformTenant | null>(null)

const columns = [
  { accessorKey: 'name', header: 'Company' },
  { accessorKey: 'status', header: 'Status' },
  { id: 'counts', header: 'Use' },
  { id: 'limits', header: 'Limits' },
  { id: 'actions', header: '' },
]

function limitText(value: number | null | undefined): string {
  return value == null ? 'no limit' : String(value)
}

function limitsLabel(row: PlatformTenant): string {
  const limits = row.limits
  return `${limitText(limits?.users)} users · ${limitText(limits?.agents)} agents · ${limitText(
    limits?.knowledge_bases,
  )} bases`
}

async function load() {
  loading.value = true
  try {
    tenants.value = await api<PlatformTenant[]>('/platform/tenants')
  } catch (error) {
    toast.add({
      title: apiErrorMessage(error, 'Could not load the tenants'),
      color: 'error',
    })
  } finally {
    loading.value = false
  }
}

function openCreate() {
  editingTenant.value = null
  formOpen.value = true
}

function openEdit(row: PlatformTenant) {
  editingTenant.value = row
  formOpen.value = true
}

function openPurge(row: PlatformTenant) {
  purgingTenant.value = row
  purgeOpen.value = true
}

async function toggleStatus(row: PlatformTenant) {
  const status = row.status === 'active' ? 'disabled' : 'active'
  try {
    await api(`/platform/tenants/${row.id}`, { method: 'PATCH', body: { status } })
    toast.add({
      title: status === 'active' ? 'Tenant enabled' : 'Tenant disabled',
      color: 'success',
    })
    await load()
  } catch (error) {
    toast.add({
      title: apiErrorMessage(error, 'The status did not change'),
      color: 'error',
    })
  }
}

onMounted(load)
</script>

<template>
  <UDashboardPanel>
    <template #header>
      <UDashboardNavbar title="Tenants">
        <template #leading>
          <UDashboardSidebarCollapse />
        </template>
        <template #right>
          <UButton icon="i-lucide-plus" label="New tenant" size="sm" @click="openCreate" />
        </template>
      </UDashboardNavbar>
    </template>

    <template #body>
      <div class="w-full space-y-5 p-6">
        <div class="space-y-1">
          <h2 class="text-lg font-semibold">Tenants</h2>
          <p class="text-sm text-muted">Each company has its own users, agents and documents.</p>
        </div>

        <div v-if="loading" class="flex justify-center py-16">
          <UIcon name="i-lucide-loader-circle" class="size-5 animate-spin text-muted" />
        </div>

        <div
          v-else-if="!tenants.length"
          class="rounded-lg border border-dashed p-8 text-center text-sm text-muted"
        >
          No tenant yet. Create the first company.
        </div>

        <div v-else class="overflow-x-auto">
          <UTable :data="tenants" :columns="columns">
            <template #name-cell="{ row }">
              <div class="min-w-0">
                <p class="truncate text-sm font-medium">{{ row.original.name }}</p>
                <p class="truncate text-xs text-muted">
                  {{ row.original.slug }} ·
                  {{ (row.original.domains ?? []).join(', ') || 'no domain' }}
                </p>
              </div>
            </template>
            <template #status-cell="{ row }">
              <UBadge
                :color="row.original.status === 'active' ? 'success' : 'neutral'"
                variant="subtle"
                size="sm"
              >
                {{ row.original.status }}
              </UBadge>
            </template>
            <template #counts-cell="{ row }">
              <span class="text-xs text-muted">
                {{ row.original.counts?.users ?? 0 }} users ·
                {{ row.original.counts?.agents ?? 0 }} agents ·
                {{ row.original.counts?.documents ?? 0 }} documents ·
                {{ formatBytes(row.original.counts?.storage_bytes ?? 0) }}
              </span>
            </template>
            <template #limits-cell="{ row }">
              <span class="text-xs text-muted">{{ limitsLabel(row.original) }}</span>
            </template>
            <template #actions-cell="{ row }">
              <div class="flex justify-end gap-1">
                <UButton
                  icon="i-lucide-pencil"
                  size="xs"
                  color="neutral"
                  variant="ghost"
                  aria-label="Edit"
                  @click="openEdit(row.original)"
                />
                <UButton
                  :icon="row.original.status === 'active' ? 'i-lucide-pause' : 'i-lucide-play'"
                  size="xs"
                  color="neutral"
                  variant="ghost"
                  :aria-label="row.original.status === 'active' ? 'Disable' : 'Enable'"
                  @click="toggleStatus(row.original)"
                />
                <UButton
                  icon="i-lucide-trash-2"
                  size="xs"
                  color="error"
                  variant="ghost"
                  aria-label="Remove"
                  @click="openPurge(row.original)"
                />
              </div>
            </template>
          </UTable>
        </div>
      </div>
    </template>
  </UDashboardPanel>

  <PlatformTenantFormModal
    v-model:open="formOpen"
    :tenant="editingTenant"
    @saved="load"
  />
  <PlatformTenantPurgeModal
    v-model:open="purgeOpen"
    :tenant="purgingTenant"
    @purged="load"
  />
</template>

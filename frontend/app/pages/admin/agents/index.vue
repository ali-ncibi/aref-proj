<script setup lang="ts">
import type { components } from '~/types/api'

type AgentOut = components['schemas']['AgentOut']
type AgentDetail = components['schemas']['AgentDetail']

definePageMeta({ middleware: 'admin', layout: 'admin' })

const api = useApi()
const agents = ref<AgentOut[]>([])
const loading = ref(true)
const modal = reactive({ open: false, name: '', description: '' })

const columns = [
  { accessorKey: 'name', header: 'Name' },
  { accessorKey: 'status', header: 'Status' },
  { accessorKey: 'updated_at', header: 'Updated' },
]

async function load() {
  loading.value = true
  try {
    agents.value = await api<AgentOut[]>('/admin/agents')
  } finally {
    loading.value = false
  }
}

async function create() {
  if (!modal.name.trim()) return
  const agent = await api<AgentDetail>('/admin/agents', {
    method: 'POST',
    body: { name: modal.name, description: modal.description },
  })
  modal.open = false
  modal.name = ''
  modal.description = ''
  await navigateTo(`/admin/agents/${agent.id}`)
}

onMounted(load)
</script>

<template>
  <UDashboardPanel>
    <template #header>
      <UDashboardNavbar title="Agents">
        <template #leading>
          <UDashboardSidebarCollapse />
        </template>
        <template #right>
          <UButton icon="i-lucide-plus" label="New agent" @click="modal.open = true" />
        </template>
      </UDashboardNavbar>
    </template>

    <template #body>
      <div class="w-full space-y-4 p-6">
        <div class="space-y-1">
          <h2 class="text-lg font-semibold">Agents</h2>
          <p class="text-sm text-muted">Create agents, write their prompts and publish them.</p>
        </div>

        <div v-if="loading" class="flex justify-center py-10">
          <UIcon name="i-lucide-loader-circle" class="size-5 animate-spin text-muted" />
        </div>

        <div v-else-if="!agents.length" class="rounded-lg border border-dashed p-8 text-center text-sm text-muted">
          No agents yet. Create one, write its prompt, then publish it.
        </div>

        <UTable v-else :data="agents" :columns="columns">
          <template #name-cell="{ row }">
            <NuxtLink :to="`/admin/agents/${row.original.id}`" class="font-medium hover:underline">
              {{ row.original.name }}
            </NuxtLink>
          </template>
          <template #status-cell="{ row }">
            <UBadge
              :color="row.original.status === 'published' ? 'success' : 'warning'"
              variant="subtle"
              size="sm"
            >
              {{ row.original.status }}
            </UBadge>
          </template>
          <template #updated_at-cell="{ row }">
            <span class="text-xs text-muted">
              {{ new Date(row.original.updated_at).toLocaleString() }}
            </span>
          </template>
        </UTable>
      </div>
    </template>
  </UDashboardPanel>

  <UModal v-model:open="modal.open" title="New agent">
    <template #body>
      <div class="space-y-3">
        <UFormField label="Name">
          <UInput v-model="modal.name" class="w-full" />
        </UFormField>
        <UFormField label="Description">
          <UTextarea v-model="modal.description" class="w-full" :rows="3" />
        </UFormField>
      </div>
    </template>
    <template #footer>
      <div class="flex justify-end gap-2">
        <UButton color="neutral" variant="ghost" label="Cancel" @click="modal.open = false" />
        <UButton label="Create" @click="create" />
      </div>
    </template>
  </UModal>
</template>

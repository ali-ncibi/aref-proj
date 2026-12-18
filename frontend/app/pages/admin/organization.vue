<script setup lang="ts">
import type { components } from '~/types/api'

type OrganizationOut = components['schemas']['OrganizationOut']

definePageMeta({ middleware: 'admin', layout: 'admin' })

const api = useApi()
const toast = useToast()
const { ensureLoaded } = useSession()

const loading = ref(true)
const saving = ref(false)
const form = reactive({ name: '', description: '' })
const agentContext = ref('')

function apply(data: OrganizationOut) {
  form.name = data.name
  form.description = data.description
  agentContext.value = data.agent_context
}

async function load() {
  loading.value = true
  try {
    apply(await api<OrganizationOut>('/admin/organization'))
  } catch {
    toast.add({ title: 'Could not load the organization', color: 'error' })
  } finally {
    loading.value = false
  }
}

async function save() {
  if (!form.name.trim()) {
    toast.add({ title: 'Write the organization name', color: 'error' })
    return
  }
  saving.value = true
  try {
    const saved = await api<OrganizationOut>('/admin/organization', {
      method: 'PATCH',
      body: { name: form.name, description: form.description },
    })
    apply(saved)
    await ensureLoaded(true)
    toast.add({ title: 'Organization saved', color: 'success' })
  } catch (err: unknown) {
    const message =
      (err as { data?: { detail?: { message?: string } } }).data?.detail?.message ||
      'Could not save the organization'
    toast.add({ title: message, color: 'error' })
  } finally {
    saving.value = false
  }
}

onMounted(load)
</script>

<template>
  <UDashboardPanel>
    <template #header>
      <UDashboardNavbar title="Organization">
        <template #leading>
          <UDashboardSidebarCollapse />
        </template>
        <template #right>
          <UColorModeButton size="xs" />
        </template>
      </UDashboardNavbar>
    </template>

    <template #body>
      <div class="w-full space-y-5 p-6">
        <div class="space-y-1">
          <h2 class="text-lg font-semibold">Organization</h2>
          <p class="text-sm text-muted">
            The name and description are sent to every agent in this workspace.
          </p>
        </div>

        <div v-if="loading" class="flex justify-center py-10">
          <UIcon name="i-lucide-loader-circle" class="size-5 animate-spin text-muted" />
        </div>

        <UCard v-else>
          <div class="space-y-4">
            <UFormField label="Name" required>
              <UInput v-model="form.name" class="w-full" maxlength="200" />
            </UFormField>
            <UFormField
              label="Description"
              help="Short facts about the organization, such as what it does and who it serves."
            >
              <UTextarea
                v-model="form.description"
                :rows="8"
                class="w-full"
                maxlength="4000"
              />
            </UFormField>
            <UFormField
              label="Saved text sent to agents"
              help="Agents get this text now. Save to update it. It is added to every agent's system prompt."
            >
              <pre
                v-if="agentContext"
                class="overflow-x-auto whitespace-pre-wrap wrap-break-word rounded border border-default bg-muted/40 p-3 font-mono text-xs"
              >{{ agentContext }}</pre>
              <p v-else class="text-sm text-muted">No organization text yet.</p>
            </UFormField>
          </div>

          <div class="mt-4 flex items-center justify-end gap-3">
            <UButton label="Save" :loading="saving" @click="save" />
          </div>
        </UCard>
      </div>
    </template>
  </UDashboardPanel>
</template>

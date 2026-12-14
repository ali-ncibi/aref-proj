<script setup lang="ts">
import type { components } from '~/types/api'

type ConnectorAppOut = components['schemas']['ConnectorAppOut']

definePageMeta({ middleware: 'admin', layout: 'admin' })

const api = useApi()
const toast = useToast()

const app = ref<ConnectorAppOut | null>(null)
const loading = ref(true)
const saving = ref(false)

const appForm = reactive({ client_id: '', client_secret: '', redirect_url: '', enabled: true })

const configured = computed(() => Boolean(app.value?.client_id && app.value?.has_client_secret))

async function load() {
  loading.value = true
  try {
    const rows = await api<ConnectorAppOut[]>('/admin/connector-apps')
    app.value = rows[0] ?? null
    appForm.client_id = app.value?.client_id || ''
    appForm.redirect_url = app.value?.redirect_url || ''
    appForm.enabled = app.value?.enabled ?? true
    appForm.client_secret = ''
  } finally {
    loading.value = false
  }
}

async function saveApp() {
  saving.value = true
  try {
    const body: Record<string, unknown> = {
      client_id: appForm.client_id,
      redirect_url: appForm.redirect_url,
      enabled: appForm.enabled,
    }
    if (appForm.client_secret) body.client_secret = appForm.client_secret
    await api('/admin/connector-apps/drive', { method: 'PUT', body })
    await load()
    toast.add({ title: 'Google Drive app saved', color: 'success' })
  } catch {
    toast.add({ title: 'Could not save the Google Drive app', color: 'error' })
  } finally {
    saving.value = false
  }
}

onMounted(load)
</script>

<template>
  <UDashboardPanel>
    <template #header>
      <UDashboardNavbar title="Connectors">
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
          <h2 class="text-lg font-semibold">Connectors</h2>
          <p class="text-sm text-muted">Google Drive client settings for this instance.</p>
        </div>

        <div v-if="loading" class="flex justify-center py-10">
          <UIcon name="i-lucide-loader-circle" class="size-5 animate-spin text-muted" />
        </div>

        <UCard v-else>
          <template #header>
            <div class="flex items-center justify-between gap-3">
              <div>
                <h2 class="text-base font-semibold">Google Drive app</h2>
                <p class="text-sm text-muted">
                  One app for this instance. Create an OAuth client in Google Cloud, then paste its
                  values here. Add Drive folders as sources on the Knowledge page.
                </p>
              </div>
              <UBadge :color="configured ? 'success' : 'warning'" variant="subtle" size="sm">
                {{ configured ? 'Configured' : 'Not configured' }}
              </UBadge>
            </div>
          </template>

          <div class="grid gap-3 md:grid-cols-2">
            <UFormField label="Client ID">
              <UInput v-model="appForm.client_id" class="w-full" />
            </UFormField>
            <UFormField
              label="Client secret"
              :help="app?.has_client_secret ? 'A secret is stored. Leave empty to keep it.' : undefined"
            >
              <UInput v-model="appForm.client_secret" type="password" class="w-full" />
            </UFormField>
            <UFormField
              label="Redirect URL"
              help="Add this exact URL to the OAuth client in Google Cloud."
            >
              <UInput v-model="appForm.redirect_url" class="w-full font-mono text-xs" />
            </UFormField>
            <UFormField label="Status">
              <div class="flex items-center gap-2 pt-2">
                <USwitch v-model="appForm.enabled" />
                <span class="text-sm text-muted">Allow new connections</span>
              </div>
            </UFormField>
          </div>

          <div class="mt-4 flex items-center justify-between gap-3">
            <p class="text-xs text-muted">The secret is encrypted at rest. It is never shown again.</p>
            <UButton label="Save app" :loading="saving" @click="saveApp" />
          </div>
        </UCard>
      </div>
    </template>
  </UDashboardPanel>
</template>

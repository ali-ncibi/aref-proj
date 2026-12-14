<script setup lang="ts">
import type { components } from '~/types/api'

type LicenseOut = components['schemas']['LicenseOut']

definePageMeta({ middleware: 'admin', layout: 'admin' })

const api = useApi()
const toast = useToast()
const license = ref<LicenseOut | null>(null)
const raw = ref('')
const saving = ref(false)
const loading = ref(true)

async function load() {
  loading.value = true
  try {
    license.value = await api<LicenseOut>('/admin/license')
  } finally {
    loading.value = false
  }
}

async function save() {
  saving.value = true
  try {
    license.value = await api<LicenseOut>('/admin/license', {
      method: 'PUT',
      body: { license_file: raw.value },
    })
    toast.add({ title: 'License verified and stored', color: 'success' })
  } catch (err: unknown) {
    const message =
      (err as { data?: { detail?: { message?: string } } }).data?.detail?.message ||
      'The license file was rejected'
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
      <UDashboardNavbar title="License">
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
          <h2 class="text-lg font-semibold">License</h2>
          <p class="text-sm text-muted">The license for this instance and its limits.</p>
        </div>

        <div v-if="loading" class="flex justify-center py-10">
          <UIcon name="i-lucide-loader-circle" class="size-5 animate-spin text-muted" />
        </div>

        <template v-else>
          <UCard>
            <div class="grid gap-3 sm:grid-cols-2">
              <div>
                <p class="text-xs uppercase text-muted">Company</p>
                <p class="text-sm font-medium">{{ license?.company || 'Not licensed' }}</p>
              </div>
              <div>
                <p class="text-xs uppercase text-muted">Status</p>
                <UBadge :color="license?.verified ? 'success' : 'error'" variant="subtle">
                  {{ license?.verified ? 'verified offline' : 'unverified' }}
                </UBadge>
              </div>
              <div>
                <p class="text-xs uppercase text-muted">Expires</p>
                <p class="text-sm">
                  {{ license?.expires_at ? new Date(license.expires_at).toLocaleDateString() : '—' }}
                </p>
              </div>
              <div>
                <p class="text-xs uppercase text-muted">Seats</p>
                <p class="text-sm">{{ license?.seats ?? 'unlimited' }}</p>
              </div>
            </div>
          </UCard>

          <UCard>
            <template #header>
              <p class="text-sm font-medium">Install a license file</p>
            </template>
            <div class="space-y-3">
              <UTextarea
                v-model="raw"
                class="w-full font-mono"
                :rows="8"
                placeholder="Paste the signed license JSON here"
              />
              <UButton label="Verify and save" :loading="saving" @click="save" />
            </div>
          </UCard>
        </template>
      </div>
    </template>
  </UDashboardPanel>
</template>

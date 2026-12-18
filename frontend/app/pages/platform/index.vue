<script setup lang="ts">
import type { PlatformTenant, TenantLimits } from '~/types/platform'

definePageMeta({ middleware: 'platform', layout: 'admin' })

const api = useApi()
const toast = useToast()

const tenants = ref<PlatformTenant[]>([])
const loading = ref(true)

const modal = reactive({
  open: false,
  id: '',
  name: '',
  description: '',
  slug: '',
  domains: '',
  users: '',
  storage_mb: '',
  monthly_tokens: '',
  daily_messages: '',
  agents: '',
  knowledge_bases: '',
  oidc_issuer: '',
  oidc_client_id: '',
  oidc_client_secret: '',
  oidc_redirect_url: '',
  oidc_admin_group: '',
  oidc_scope: '',
  admin_email: '',
  admin_password: '',
})

const purge = reactive({ open: false, id: '', slug: '', typed: '' })
const editing = computed(() => Boolean(modal.id))

const columns = [
  { accessorKey: 'name', header: 'Company' },
  { accessorKey: 'status', header: 'Status' },
  { id: 'counts', header: 'Use' },
  { id: 'limits', header: 'Limits' },
  { id: 'actions', header: '' },
]

function formatBytes(value: number): string {
  if (!value) return '0 MB'
  const mb = value / (1024 * 1024)
  return mb >= 1024 ? `${(mb / 1024).toFixed(1)} GB` : `${Math.round(mb)} MB`
}

function limitText(value: number | null): string {
  return value == null ? 'no limit' : String(value)
}

function limitsLabel(row: PlatformTenant): string {
  const limits = row.limits
  return `${limitText(limits.users)} users · ${limitText(limits.agents)} agents · ${limitText(
    limits.knowledge_bases,
  )} bases`
}

function reset() {
  modal.id = ''
  modal.name = ''
  modal.description = ''
  modal.slug = ''
  modal.domains = ''
  modal.users = ''
  modal.storage_mb = ''
  modal.monthly_tokens = ''
  modal.daily_messages = ''
  modal.agents = ''
  modal.knowledge_bases = ''
  modal.oidc_issuer = ''
  modal.oidc_client_id = ''
  modal.oidc_client_secret = ''
  modal.oidc_redirect_url = ''
  modal.oidc_admin_group = ''
  modal.oidc_scope = ''
  modal.admin_email = ''
  modal.admin_password = ''
}

function numberOrNull(value: string): number | null {
  const text = String(value ?? '').trim()
  return text === '' ? null : Number(text)
}

function limitValue(value: number | null): string {
  return value == null ? '' : String(value)
}

async function load() {
  loading.value = true
  try {
    tenants.value = await api<PlatformTenant[]>('/platform/tenants')
  } catch {
    toast.add({ title: 'Could not load the tenants', color: 'error' })
  } finally {
    loading.value = false
  }
}

function openCreate() {
  reset()
  modal.open = true
}

function openEdit(row: PlatformTenant) {
  reset()
  modal.id = row.id
  modal.name = row.name
  modal.description = row.description
  modal.slug = row.slug
  modal.domains = row.domains.join(', ')
  modal.users = limitValue(row.limits.users)
  modal.storage_mb = row.limits.storage_bytes ? String(Math.round(row.limits.storage_bytes / (1024 * 1024))) : ''
  modal.monthly_tokens = limitValue(row.limits.monthly_tokens)
  modal.daily_messages = limitValue(row.limits.daily_messages)
  modal.agents = limitValue(row.limits.agents)
  modal.knowledge_bases = limitValue(row.limits.knowledge_bases)
  modal.oidc_issuer = row.oidc.issuer
  modal.oidc_client_id = row.oidc.client_id
  modal.oidc_redirect_url = row.oidc.redirect_url
  modal.oidc_admin_group = row.oidc.admin_group
  modal.oidc_scope = row.oidc.scope
  modal.open = true
}

async function save() {
  const limits: TenantLimits = {
    users: numberOrNull(modal.users),
    storage_bytes: (() => {
      const mb = numberOrNull(modal.storage_mb)
      return mb == null ? null : mb * 1024 * 1024
    })(),
    monthly_tokens: numberOrNull(modal.monthly_tokens),
    daily_messages: numberOrNull(modal.daily_messages),
    agents: numberOrNull(modal.agents),
    knowledge_bases: numberOrNull(modal.knowledge_bases),
  }
  const body = {
    name: modal.name.trim(),
    description: modal.description.trim(),
    slug: modal.slug.trim() || undefined,
    domains: modal.domains
      .split(',')
      .map((item) => item.trim().toLowerCase())
      .filter(Boolean),
    limits,
    oidc: {
      issuer: modal.oidc_issuer.trim(),
      client_id: modal.oidc_client_id.trim(),
      client_secret: modal.oidc_client_secret,
      redirect_url: modal.oidc_redirect_url.trim(),
      admin_group: modal.oidc_admin_group.trim(),
      scope: modal.oidc_scope.trim(),
    },
  }
  try {
    if (modal.id) {
      await api(`/platform/tenants/${modal.id}`, { method: 'PATCH', body })
      toast.add({ title: 'Tenant saved', color: 'success' })
    } else {
      const created = await api<{ id: string }>('/platform/tenants', { method: 'POST', body })
      if (modal.admin_email.trim() && modal.admin_password) {
        if (modal.admin_password.length < 8) {
          toast.add({ title: 'Use at least 8 characters for the password.', color: 'error' })
          await load()
          return
        }
        await api(`/platform/tenants/${created.id}/admins`, {
          method: 'POST',
          body: {
            email: modal.admin_email.trim(),
            password: modal.admin_password,
            name: modal.name.trim(),
          },
        })
      }
      toast.add({ title: 'Tenant created', color: 'success' })
    }
    modal.open = false
    await load()
  } catch (err: unknown) {
    const detail = (err as { data?: { detail?: unknown } }).data?.detail
    const message =
      (typeof detail === 'string' ? detail : (detail as { message?: string } | undefined)?.message) ||
      'The tenant was not saved.'
    toast.add({ title: message, color: 'error' })
  }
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
  } catch {
    toast.add({ title: 'The status did not change', color: 'error' })
  }
}

function openPurge(row: PlatformTenant) {
  purge.id = row.id
  purge.slug = row.slug
  purge.typed = ''
  purge.open = true
}

async function confirmPurge() {
  if (purge.typed.trim() !== purge.slug) return
  try {
    await api(`/platform/tenants/${purge.id}/purge`, {
      method: 'POST',
      body: { confirm: true },
    })
    toast.add({ title: 'Tenant removed', color: 'success' })
    purge.open = false
    await load()
  } catch {
    toast.add({ title: 'Could not remove the tenant', color: 'error' })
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
                {{ row.original.slug }} · {{ row.original.domains.join(', ') || 'no domain' }}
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
              {{ row.original.counts.users }} users · {{ row.original.counts.agents }} agents ·
              {{ formatBytes(row.original.counts.storage_bytes) }}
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

  <UModal v-model:open="modal.open" :title="editing ? 'Edit tenant' : 'New tenant'">
    <template #body>
      <div class="space-y-3">
        <div class="grid gap-3 sm:grid-cols-2">
          <UFormField label="Name">
            <UInput v-model="modal.name" class="w-full" placeholder="Acme" />
          </UFormField>
          <UFormField label="Slug" help="Short name, used in links.">
            <UInput v-model="modal.slug" class="w-full" placeholder="acme" />
          </UFormField>
        </div>
        <UFormField
          label="Description"
          help="Sent to every agent of this company. Say what it does and who it serves."
        >
          <UTextarea
            v-model="modal.description"
            :rows="5"
            class="w-full"
            maxlength="4000"
          />
        </UFormField>
        <UFormField label="Email domains" help="Comma separated. A sign-in from these domains lands here.">
          <UInput v-model="modal.domains" class="w-full" placeholder="acme.com, acme.fr" />
        </UFormField>

        <template v-if="!editing">
          <p class="pt-1 text-sm font-medium">First admin</p>
          <p class="text-xs text-muted">
            This person signs in and adds the other users of the company.
          </p>
          <div class="grid gap-3 sm:grid-cols-2">
            <UFormField label="Email">
              <UInput v-model="modal.admin_email" class="w-full" placeholder="owner@acme.com" />
            </UFormField>
            <UFormField label="Password" help="At least 8 characters.">
              <UInput v-model="modal.admin_password" type="password" class="w-full" />
            </UFormField>
          </div>
        </template>

        <p class="pt-1 text-sm font-medium">Limits</p>
        <div class="grid gap-3 sm:grid-cols-2">
          <UFormField label="Users" help="Empty means no limit.">
            <UInput v-model="modal.users" type="number" min="0" class="w-full" />
          </UFormField>
          <UFormField label="Storage (MB)">
            <UInput v-model="modal.storage_mb" type="number" min="0" class="w-full" />
          </UFormField>
          <UFormField label="Tokens per month">
            <UInput v-model="modal.monthly_tokens" type="number" min="0" class="w-full" />
          </UFormField>
          <UFormField label="Messages per day">
            <UInput v-model="modal.daily_messages" type="number" min="0" class="w-full" />
          </UFormField>
          <UFormField label="Agents">
            <UInput v-model="modal.agents" type="number" min="0" class="w-full" />
          </UFormField>
          <UFormField label="Knowledge bases">
            <UInput v-model="modal.knowledge_bases" type="number" min="0" class="w-full" />
          </UFormField>
        </div>

        <p class="pt-1 text-sm font-medium">Sign-in</p>
        <p class="text-xs text-muted">
          Leave the issuer empty to use email and password. Set it to use this company's identity
          provider.
        </p>
        <UFormField label="Issuer">
          <UInput v-model="modal.oidc_issuer" class="w-full" placeholder="https://login.acme.com" />
        </UFormField>
        <div class="grid gap-3 sm:grid-cols-2">
          <UFormField label="Client id">
            <UInput v-model="modal.oidc_client_id" class="w-full" />
          </UFormField>
          <UFormField
            :label="editing ? 'Client secret' : 'Client secret'"
            :help="editing ? 'Leave empty to keep the stored secret.' : ''"
          >
            <UInput v-model="modal.oidc_client_secret" type="password" class="w-full" />
          </UFormField>
        </div>
        <UFormField label="Redirect URL">
          <UInput v-model="modal.oidc_redirect_url" class="w-full" placeholder="http://localhost/api/auth/oidc/callback" />
        </UFormField>
        <div class="grid gap-3 sm:grid-cols-2">
          <UFormField label="Admin group">
            <UInput v-model="modal.oidc_admin_group" class="w-full" placeholder="aref-admins" />
          </UFormField>
          <UFormField label="Scope">
            <UInput v-model="modal.oidc_scope" class="w-full" placeholder="openid email profile" />
          </UFormField>
        </div>
      </div>
    </template>
    <template #footer>
      <div class="flex w-full justify-end gap-2">
        <UButton label="Cancel" color="neutral" variant="ghost" @click="modal.open = false" />
        <UButton :label="editing ? 'Save' : 'Create'" @click="save" />
      </div>
    </template>
  </UModal>

  <UModal v-model:open="purge.open" title="Remove the tenant">
    <template #body>
      <div class="space-y-3">
        <UAlert
          color="error"
          variant="soft"
          icon="i-lucide-triangle-alert"
          description="This removes the company with all its users, agents, documents and files. It cannot be undone."
        />
        <UFormField :label="`Type ${purge.slug} to confirm`">
          <UInput v-model="purge.typed" class="w-full" :placeholder="purge.slug" />
        </UFormField>
      </div>
    </template>
    <template #footer>
      <div class="flex w-full justify-end gap-2">
        <UButton label="Cancel" color="neutral" variant="ghost" @click="purge.open = false" />
        <UButton
          label="Remove"
          color="error"
          :disabled="purge.typed.trim() !== purge.slug"
          @click="confirmPurge"
        />
      </div>
    </template>
  </UModal>
</template>

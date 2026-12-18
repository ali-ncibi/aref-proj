<script setup lang="ts">
import type { PlatformTenant, TenantCreate, TenantLimits, TenantWrite } from '~/types/platform'
import { apiErrorMessage } from '~/utils/apiError'

const open = defineModel<boolean>('open', { default: false })
const props = defineProps<{ tenant: PlatformTenant | null }>()
const emit = defineEmits<{ saved: [] }>()

const api = useApi()
const toast = useToast()

const editing = computed(() => Boolean(props.tenant?.id))
const hasStoredSecret = computed(() => props.tenant?.has_oidc_secret === true)
const saving = ref(false)

const form = reactive({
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
  admin_name: '',
  admin_password: '',
})

function reset() {
  const row = props.tenant
  form.name = row?.name ?? ''
  form.description = row?.description ?? ''
  form.slug = row?.slug ?? ''
  form.domains = (row?.domains ?? []).join(', ')
  form.users = limitValue(row?.limits?.users ?? null)
  form.storage_mb = row?.limits?.storage_bytes
    ? String(Math.round(row.limits.storage_bytes / (1024 * 1024)))
    : ''
  form.monthly_tokens = limitValue(row?.limits?.monthly_tokens ?? null)
  form.daily_messages = limitValue(row?.limits?.daily_messages ?? null)
  form.agents = limitValue(row?.limits?.agents ?? null)
  form.knowledge_bases = limitValue(row?.limits?.knowledge_bases ?? null)
  form.oidc_issuer = row?.oidc?.issuer ?? ''
  form.oidc_client_id = row?.oidc?.client_id ?? ''
  form.oidc_client_secret = ''
  form.oidc_redirect_url = row?.oidc?.redirect_url ?? ''
  form.oidc_admin_group = row?.oidc?.admin_group ?? ''
  form.oidc_scope = row?.oidc?.scope ?? ''
  form.admin_email = ''
  form.admin_name = ''
  form.admin_password = ''
}

watch(open, (value) => {
  if (value) reset()
})

function numberOrNull(value: string): number | null {
  const text = String(value ?? '').trim()
  return text === '' ? null : Number(text)
}

function limitValue(value: number | null): string {
  return value == null ? '' : String(value)
}

function validate(): string {
  if (!editing.value) {
    const email = form.admin_email.trim()
    const password = form.admin_password
    const name = form.admin_name.trim()
    if (email || password || name) {
      if (!email || !password) {
        return 'Enter an email and a password for the first admin, or leave all admin fields empty.'
      }
      if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
        return 'The first admin email is not valid.'
      }
      if (password.length < 8) {
        return 'Use at least 8 characters for the password.'
      }
    }
  }
  return ''
}

function limitsPayload(): TenantLimits {
  const mb = numberOrNull(form.storage_mb)
  return {
    users: numberOrNull(form.users),
    storage_bytes: mb == null ? null : mb * 1024 * 1024,
    monthly_tokens: numberOrNull(form.monthly_tokens),
    daily_messages: numberOrNull(form.daily_messages),
    agents: numberOrNull(form.agents),
    knowledge_bases: numberOrNull(form.knowledge_bases),
  }
}

async function save() {
  const problem = validate()
  if (problem) {
    toast.add({ title: problem, color: 'error' })
    return
  }
  const secret = form.oidc_client_secret.trim()
  const base = {
    name: form.name.trim(),
    description: form.description.trim(),
    domains: form.domains
      .split(',')
      .map((item) => item.trim().toLowerCase())
      .filter(Boolean),
    oidc: {
      issuer: form.oidc_issuer.trim(),
      client_id: form.oidc_client_id.trim(),
      redirect_url: form.oidc_redirect_url.trim(),
      admin_group: form.oidc_admin_group.trim(),
      scope: form.oidc_scope.trim(),
    },
  }
  saving.value = true
  try {
    if (editing.value && props.tenant) {
      const body: TenantWrite = { ...base, limits: limitsPayload() }
      // An empty field keeps the stored client secret on the server.
      if (secret) body.oidc_client_secret = secret
      await api(`/platform/tenants/${props.tenant.id}`, { method: 'PATCH', body })
      toast.add({ title: 'Tenant saved', color: 'success' })
    } else {
      const body: TenantCreate = {
        ...base,
        slug: form.slug.trim(),
        admin_email: form.admin_email.trim() || null,
        admin_password: form.admin_password || null,
        admin_name: form.admin_name.trim(),
      }
      if (secret) body.oidc_client_secret = secret
      await api('/platform/tenants', { method: 'POST', body })
      toast.add({ title: 'Tenant created', color: 'success' })
    }
    open.value = false
    emit('saved')
  } catch (error) {
    toast.add({ title: apiErrorMessage(error, 'The tenant was not saved.'), color: 'error' })
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <UModal v-model:open="open" :title="editing ? 'Edit tenant' : 'New tenant'">
    <template #body>
      <div class="space-y-3">
        <div class="grid gap-3 sm:grid-cols-2">
          <UFormField label="Name">
            <UInput v-model="form.name" class="w-full" placeholder="Acme" />
          </UFormField>
          <UFormField label="Slug" help="Short name, used in links.">
            <UInput
              v-model="form.slug"
              class="w-full"
              placeholder="acme"
              :disabled="editing"
            />
          </UFormField>
        </div>
        <UFormField
          label="Description"
          help="Sent to every agent of this company. Say what it does and who it serves."
        >
          <UTextarea
            v-model="form.description"
            :rows="5"
            class="w-full"
            maxlength="4000"
          />
        </UFormField>
        <UFormField label="Email domains" help="Comma separated. A sign-in from these domains lands here.">
          <UInput v-model="form.domains" class="w-full" placeholder="acme.com, acme.fr" />
        </UFormField>

        <template v-if="!editing">
          <p class="pt-1 text-sm font-medium">First admin</p>
          <p class="text-xs text-muted">
            This person signs in and adds the other users of the company. Leave the admin fields empty to create the company without an admin.
          </p>
          <div class="grid gap-3 sm:grid-cols-2">
            <UFormField label="Email">
              <UInput v-model="form.admin_email" class="w-full" placeholder="owner@acme.com" />
            </UFormField>
            <UFormField label="Name">
              <UInput v-model="form.admin_name" class="w-full" placeholder="Owner name" />
            </UFormField>
            <UFormField label="Password" help="At least 8 characters." class="sm:col-span-2">
              <UInput v-model="form.admin_password" type="password" class="w-full" />
            </UFormField>
          </div>
        </template>

        <template v-if="editing">
          <p class="pt-1 text-sm font-medium">Limits</p>
          <div class="grid gap-3 sm:grid-cols-2">
            <UFormField label="Users" help="Empty means no limit.">
              <UInput v-model="form.users" type="number" min="0" class="w-full" />
            </UFormField>
            <UFormField label="Storage (MB)">
              <UInput v-model="form.storage_mb" type="number" min="0" class="w-full" />
            </UFormField>
            <UFormField label="Tokens per month">
              <UInput v-model="form.monthly_tokens" type="number" min="0" class="w-full" />
            </UFormField>
            <UFormField label="Messages per day">
              <UInput v-model="form.daily_messages" type="number" min="0" class="w-full" />
            </UFormField>
            <UFormField label="Agents">
              <UInput v-model="form.agents" type="number" min="0" class="w-full" />
            </UFormField>
            <UFormField label="Knowledge bases">
              <UInput v-model="form.knowledge_bases" type="number" min="0" class="w-full" />
            </UFormField>
          </div>
        </template>
        <p v-else class="text-xs text-muted">Save the tenant first, then set its limits in Edit.</p>

        <p class="pt-1 text-sm font-medium">Sign-in</p>
        <p class="text-xs text-muted">
          Leave the issuer empty to use email and password. Set it to use this company's identity
          provider.
        </p>
        <UFormField label="Issuer">
          <UInput v-model="form.oidc_issuer" class="w-full" placeholder="https://login.acme.com" />
        </UFormField>
        <div class="grid gap-3 sm:grid-cols-2">
          <UFormField label="Client id">
            <UInput v-model="form.oidc_client_id" class="w-full" />
          </UFormField>
          <UFormField
            label="Client secret"
            :help="
              editing
                ? hasStoredSecret
                  ? 'A secret is stored. Leave empty to keep it.'
                  : 'No secret is stored. Enter one to set it.'
                : 'Stored on the server and never shown again.'
            "
          >
            <UInput v-model="form.oidc_client_secret" type="password" class="w-full" />
          </UFormField>
        </div>
        <UFormField label="Redirect URL">
          <UInput v-model="form.oidc_redirect_url" class="w-full" placeholder="http://localhost/api/auth/oidc/callback" />
        </UFormField>
        <div class="grid gap-3 sm:grid-cols-2">
          <UFormField label="Admin group">
            <UInput v-model="form.oidc_admin_group" class="w-full" placeholder="aref-admins" />
          </UFormField>
          <UFormField label="Scope">
            <UInput v-model="form.oidc_scope" class="w-full" placeholder="openid email profile" />
          </UFormField>
        </div>
      </div>
    </template>
    <template #footer>
      <div class="flex w-full justify-end gap-2">
        <UButton label="Cancel" color="neutral" variant="ghost" @click="open = false" />
        <UButton :label="editing ? 'Save' : 'Create'" :loading="saving" @click="save" />
      </div>
    </template>
  </UModal>
</template>

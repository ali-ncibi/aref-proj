<script setup lang="ts">
import type { components } from '~/types/api'

import { apiErrorMessage } from '~/utils/apiError'
import { formatDate } from '~/utils/format'

type ApiKeyOut = components['schemas']['ApiKeyOut']
type ApiKeyCreated = components['schemas']['ApiKeyCreated']

const props = defineProps<{
  agentId: string
  status: string
}>()

const api = useApi()
const toast = useToast()

const apiKeys = ref<ApiKeyOut[]>([])
const keysLoading = ref(false)
const createdKey = ref<ApiKeyCreated | null>(null)
const keySecretOpen = ref(false)
const copiedField = ref('')
const keyModal = reactive({
  open: false,
  mode: 'create' as 'create' | 'edit',
  keyId: '',
  name: '',
  origins: '',
  rate: '30',
  daily: '',
  monthly: '',
  expires: '',
})
const keySaving = ref(false)
const keyDelete = reactive({ open: false, key: null as ApiKeyOut | null })
const keyDeleting = ref(false)
const keyToggling = ref('')
const keyRotate = reactive({ open: false, key: null as ApiKeyOut | null, overlap: '1440' })
const keyRotating = ref(false)
const overlapOptions = [
  { label: '1 hour', value: '60' },
  { label: '24 hours', value: '1440' },
  { label: '7 days', value: '10080' },
  { label: '30 days', value: '43200' },
]

function appOrigin() {
  return typeof window !== 'undefined' ? window.location.origin : ''
}

function embedSnippet(key: string) {
  return `<script src="${appOrigin()}/embed.js" data-key="${key}" defer><\/script>`
}

function curlSnippet(key: string) {
  return `curl ${appOrigin()}/api/public/v1/chat \\\n  -H "Authorization: Bearer ${key}" \\\n  -H "Content-Type: application/json" \\\n  -d '{"message":"Hello"}'`
}

async function copyText(value: string, field: string) {
  try {
    await navigator.clipboard.writeText(value)
    copiedField.value = field
    setTimeout(() => {
      if (copiedField.value === field) copiedField.value = ''
    }, 1600)
    toast.add({ title: 'Copied', color: 'success' })
  } catch {
    toast.add({ title: 'Could not copy. Select the text and copy it by hand.', color: 'error' })
  }
}

function keyExpired(key: ApiKeyOut) {
  return Boolean(key.expires_at && new Date(key.expires_at).getTime() <= Date.now())
}

function keyStatus(key: ApiKeyOut) {
  if (!key.is_active) return 'disabled'
  if (keyExpired(key)) return 'expired'
  return 'active'
}

function keyStatusColor(key: ApiKeyOut): 'success' | 'neutral' | 'error' {
  const status = keyStatus(key)
  if (status === 'active') return 'success'
  if (status === 'expired') return 'error'
  return 'neutral'
}

function originsLabel(key: ApiKeyOut) {
  const origins = key.allowed_origins ?? []
  return origins.length ? origins.join(', ') : 'Any website'
}

function previousKeyLabel(key: ApiKeyOut) {
  if (!key.is_active || !key.previous_prefix || !key.previous_key_expires_at) return ''
  if (new Date(key.previous_key_expires_at).getTime() <= Date.now()) return ''
  return `Old key ${key.previous_prefix}… works until ${formatDate(key.previous_key_expires_at)}`
}

function localDateTime(value: string | null | undefined) {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  const pad = (part: number) => String(part).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`
}

function parsedOrigins(value: string) {
  return value
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean)
}

function optionalLimit(value: string | number) {
  const text = String(value).trim()
  return text === '' ? null : Number(text)
}

async function loadApiKeys() {
  keysLoading.value = true
  try {
    apiKeys.value = await api<ApiKeyOut[]>(`/admin/agents/${props.agentId}/api-keys`)
  } catch {
    toast.add({ title: 'Could not load API keys', color: 'error' })
  } finally {
    keysLoading.value = false
  }
}

function openCreateKey() {
  keyModal.mode = 'create'
  keyModal.keyId = ''
  keyModal.name = ''
  keyModal.origins = ''
  keyModal.rate = '30'
  keyModal.daily = ''
  keyModal.monthly = ''
  keyModal.expires = ''
  keyModal.open = true
}

function openEditKey(key: ApiKeyOut) {
  keyModal.mode = 'edit'
  keyModal.keyId = key.id
  keyModal.name = key.name
  keyModal.origins = (key.allowed_origins ?? []).join('\n')
  keyModal.rate = String(key.rate_limit_per_minute)
  keyModal.daily = key.daily_message_limit === null ? '' : String(key.daily_message_limit)
  keyModal.monthly =
    key.monthly_token_limit === null ? '' : String(key.monthly_token_limit)
  keyModal.expires = localDateTime(key.expires_at)
  keyModal.open = true
}

async function saveKey() {
  if (!keyModal.name.trim() || keySaving.value) return
  const rate = Number(keyModal.rate)
  if (!Number.isFinite(rate) || rate < 1) {
    toast.add({ title: 'Rate limit must be 1 or more.', color: 'error' })
    return
  }
  const daily = optionalLimit(keyModal.daily)
  const monthly = optionalLimit(keyModal.monthly)
  if ((daily !== null && (!Number.isFinite(daily) || daily < 0)) ||
      (monthly !== null && (!Number.isFinite(monthly) || monthly < 0))) {
    toast.add({ title: 'Quota limits must be 0 or more, or empty.', color: 'error' })
    return
  }
  const expiresAt = keyModal.expires ? new Date(keyModal.expires).toISOString() : null
  const body = {
    name: keyModal.name.trim(),
    allowed_origins: parsedOrigins(keyModal.origins),
    rate_limit_per_minute: rate,
    daily_message_limit: daily,
    monthly_token_limit: monthly,
    expires_at: expiresAt,
  }
  keySaving.value = true
  try {
    if (keyModal.mode === 'create') {
      const result = await api<ApiKeyCreated>(`/admin/agents/${props.agentId}/api-keys`, {
        method: 'POST',
        body,
      })
      keyModal.open = false
      await loadApiKeys()
      createdKey.value = result
      keySecretOpen.value = true
    } else {
      await api(`/admin/agents/${props.agentId}/api-keys/${keyModal.keyId}`, {
        method: 'PATCH',
        body,
      })
      keyModal.open = false
      await loadApiKeys()
      toast.add({ title: 'Key saved', color: 'success' })
    }
  } catch (err: unknown) {
    toast.add({
      title: apiErrorMessage(err, 'Could not save the API key'),
      color: 'error',
    })
  } finally {
    keySaving.value = false
  }
}

async function toggleKey(key: ApiKeyOut) {
  keyToggling.value = key.id
  try {
    await api(`/admin/agents/${props.agentId}/api-keys/${key.id}`, {
      method: 'PATCH',
      body: { is_active: !key.is_active },
    })
    await loadApiKeys()
    toast.add({
      title: key.is_active ? 'Key disabled' : 'Key enabled',
      color: 'success',
    })
  } catch (err: unknown) {
    toast.add({ title: apiErrorMessage(err, 'Could not change the key'), color: 'error' })
  } finally {
    keyToggling.value = ''
  }
}

function openRotateKey(key: ApiKeyOut) {
  keyRotate.key = key
  keyRotate.overlap = '1440'
  keyRotate.open = true
}

async function rotateKey() {
  const key = keyRotate.key
  if (!key || keyRotating.value) return
  keyRotating.value = true
  try {
    const result = await api<ApiKeyCreated>(
      `/admin/agents/${props.agentId}/api-keys/${key.id}/rotate`,
      { method: 'POST', body: { overlap_minutes: Number(keyRotate.overlap) } },
    )
    keyRotate.open = false
    keyRotate.key = null
    await loadApiKeys()
    createdKey.value = result
    keySecretOpen.value = true
    toast.add({ title: 'Key rotated', color: 'success' })
  } catch (err: unknown) {
    toast.add({ title: apiErrorMessage(err, 'Could not rotate the key'), color: 'error' })
  } finally {
    keyRotating.value = false
  }
}

async function removeKey() {
  const key = keyDelete.key
  if (!key || keyDeleting.value) return
  keyDeleting.value = true
  try {
    await api(`/admin/agents/${props.agentId}/api-keys/${key.id}`, { method: 'DELETE' })
    keyDelete.open = false
    keyDelete.key = null
    await loadApiKeys()
    toast.add({ title: 'Key deleted', color: 'success' })
  } catch (err: unknown) {
    toast.add({ title: apiErrorMessage(err, 'Could not delete the key'), color: 'error' })
  } finally {
    keyDeleting.value = false
  }
}

onMounted(loadApiKeys)
</script>

<template>
  <UCard>
    <div class="space-y-4">
      <div class="flex flex-wrap items-start justify-between gap-3">
        <p class="max-w-2xl text-sm text-muted">
          Each key works only with this agent. A browser call must match an allowed
          origin. Leave origins empty to allow any website and server calls. Limits apply
          to every call that uses the key.
        </p>
        <UButton icon="i-lucide-plus" label="New key" @click="openCreateKey" />
      </div>
      <UAlert
        v-if="status !== 'published'"
        color="warning"
        variant="soft"
        title="This agent is not published"
        description="Public calls return 404 until you publish this agent."
      />
      <div v-if="keysLoading" class="flex justify-center py-6">
        <UIcon name="i-lucide-loader-circle" class="size-5 animate-spin text-muted" />
      </div>
      <div
        v-else-if="!apiKeys.length"
        class="rounded-lg border border-dashed p-6 text-center text-sm text-muted"
      >
        No public keys yet. Create one, then copy its script tag or call the API.
      </div>
      <div v-else class="space-y-2">
        <div
          v-for="key in apiKeys"
          :key="key.id"
          class="rounded-lg border border-default p-3"
        >
          <div class="flex flex-wrap items-start justify-between gap-3">
            <div class="min-w-0 space-y-1">
              <div class="flex flex-wrap items-center gap-2">
                <span class="text-sm font-medium">{{ key.name }}</span>
                <UBadge :color="keyStatusColor(key)" variant="subtle" size="sm">
                  {{ keyStatus(key) }}
                </UBadge>
              </div>
              <p class="font-mono text-xs text-muted">{{ key.prefix }}…</p>
              <p class="text-xs text-muted">Origins: {{ originsLabel(key) }}</p>
              <p class="text-xs text-muted">
                {{ key.rate_limit_per_minute }} requests/min ·
                {{ key.daily_message_limit === null ? 'no daily limit' : `${key.daily_message_limit} messages/day` }} ·
                {{ key.monthly_token_limit === null ? 'no token limit' : `${key.monthly_token_limit} tokens/month` }}
              </p>
              <p class="text-xs text-muted">
                Today: {{ key.messages_used_today }} messages ·
                This month: {{ key.tokens_used_this_month }} tokens
                <span v-if="key.expires_at"> · expires {{ formatDate(key.expires_at) }}</span>
                <span v-if="key.last_used_at"> · last used {{ formatDate(key.last_used_at) }}</span>
              </p>
              <p v-if="previousKeyLabel(key)" class="text-xs text-muted">
                {{ previousKeyLabel(key) }}
              </p>
            </div>
            <div class="flex flex-wrap items-center gap-1">
              <UButton
                size="xs"
                color="neutral"
                variant="soft"
                label="Edit"
                @click="openEditKey(key)"
              />
              <UButton
                size="xs"
                color="neutral"
                variant="soft"
                label="Rotate"
                :disabled="keyStatus(key) !== 'active'"
                @click="openRotateKey(key)"
              />
              <UButton
                size="xs"
                color="neutral"
                variant="ghost"
                :label="key.is_active ? 'Disable' : 'Enable'"
                :loading="keyToggling === key.id"
                @click="toggleKey(key)"
              />
              <UButton
                size="xs"
                color="error"
                variant="ghost"
                icon="i-lucide-trash-2"
                aria-label="Delete key"
                @click="
                  keyDelete.key = key;
                  keyDelete.open = true
                "
              />
            </div>
          </div>
        </div>
      </div>
      <div class="rounded-lg border border-default p-3">
        <p class="text-sm font-medium">Embed on a website</p>
        <p class="mt-1 text-sm text-muted">
          Create a key and copy its script tag. Paste the tag before the closing body tag
          of the page. The key is shown once, so store it then.
        </p>
      </div>
    </div>
  </UCard>

  <UModal
    v-model:open="keyModal.open"
    :title="keyModal.mode === 'create' ? 'New API key' : 'Edit API key'"
  >
    <template #body>
      <div class="space-y-4">
        <UFormField label="Name">
          <UInput
            v-model="keyModal.name"
            class="w-full"
            placeholder="e.g. Company website"
          />
        </UFormField>
        <UFormField
          label="Allowed origins"
          help="One origin per line, such as https://example.com. Leave empty to allow any website and server calls."
        >
          <UTextarea
            v-model="keyModal.origins"
            class="w-full"
            :rows="3"
            placeholder="https://example.com"
          />
        </UFormField>
        <div class="grid gap-3 sm:grid-cols-2">
          <UFormField label="Requests per minute">
            <UInput v-model="keyModal.rate" type="number" min="1" class="w-full" />
          </UFormField>
          <UFormField label="Daily message limit" help="Empty means no limit.">
            <UInput
              v-model="keyModal.daily"
              type="number"
              min="0"
              placeholder="unlimited"
              class="w-full"
            />
          </UFormField>
          <UFormField label="Monthly token limit" help="Empty means no limit.">
            <UInput
              v-model="keyModal.monthly"
              type="number"
              min="0"
              placeholder="unlimited"
              class="w-full"
            />
          </UFormField>
          <UFormField label="Expires at" help="Empty means the key does not expire.">
            <UInput v-model="keyModal.expires" type="datetime-local" class="w-full" />
          </UFormField>
        </div>
      </div>
    </template>
    <template #footer>
      <div class="flex justify-end gap-2">
        <UButton
          color="neutral"
          variant="ghost"
          label="Cancel"
          @click="keyModal.open = false"
        />
        <UButton
          :label="keyModal.mode === 'create' ? 'Create key' : 'Save key'"
          :loading="keySaving"
          :disabled="!keyModal.name.trim()"
          @click="saveKey"
        />
      </div>
    </template>
  </UModal>

  <UModal v-model:open="keyRotate.open" title="Rotate API key">
    <template #body>
      <div class="space-y-4">
        <p class="text-sm">
          Issue a new secret for <strong>{{ keyRotate.key?.name }}</strong>? The current key
          keeps working during the overlap period, so you can update your site without
          downtime.
        </p>
        <UFormField label="Overlap period" help="The old key stops working when this period ends.">
          <USelect v-model="keyRotate.overlap" :items="overlapOptions" class="w-full" />
        </UFormField>
        <p class="text-xs text-muted">
          Limits, origins and usage stay with this key. If you rotate again during an overlap,
          the older secret stops working at once.
        </p>
      </div>
    </template>
    <template #footer>
      <div class="flex justify-end gap-2">
        <UButton
          color="neutral"
          variant="ghost"
          label="Cancel"
          @click="keyRotate.open = false"
        />
        <UButton label="Rotate key" :loading="keyRotating" @click="rotateKey" />
      </div>
    </template>
  </UModal>

  <UModal v-model:open="keyDelete.open" title="Delete API key">
    <template #body>
      <p class="text-sm">
        Delete <strong>{{ keyDelete.key?.name }}</strong>? Calls with this key stop at once.
        Past conversations stay in the conversation list.
      </p>
    </template>
    <template #footer>
      <div class="flex justify-end gap-2">
        <UButton
          color="neutral"
          variant="ghost"
          label="Cancel"
          @click="keyDelete.open = false"
        />
        <UButton
          color="error"
          label="Delete"
          :loading="keyDeleting"
          @click="removeKey"
        />
      </div>
    </template>
  </UModal>

  <UModal v-model:open="keySecretOpen" title="Your new API key">
    <template #body>
      <div v-if="createdKey" class="space-y-4">
        <UAlert
          color="warning"
          variant="soft"
          title="Copy this key now"
          description="You will not see the full key again. If you lose it, create a new key and delete this one."
        />
        <p v-if="createdKey.previous_key_expires_at" class="text-xs text-muted">
          The old key still works until {{ formatDate(createdKey.previous_key_expires_at) }}.
        </p>
        <div>
          <div class="mb-1 flex items-center justify-between gap-2">
            <p class="text-sm font-medium">Key</p>
            <UButton
              size="xs"
              color="neutral"
              variant="soft"
              :label="copiedField === 'key' ? 'Copied' : 'Copy'"
              @click="copyText(createdKey.key, 'key')"
            />
          </div>
          <code class="block break-all rounded border border-default bg-muted/40 p-2 font-mono text-xs">
            {{ createdKey.key }}
          </code>
        </div>
        <div>
          <div class="mb-1 flex items-center justify-between gap-2">
            <p class="text-sm font-medium">Embed script</p>
            <UButton
              size="xs"
              color="neutral"
              variant="soft"
              :label="copiedField === 'embed' ? 'Copied' : 'Copy'"
              @click="copyText(embedSnippet(createdKey.key), 'embed')"
            />
          </div>
          <pre class="overflow-x-auto whitespace-pre-wrap break-all rounded border border-default bg-muted/40 p-2 font-mono text-xs">{{ embedSnippet(createdKey.key) }}</pre>
        </div>
        <div>
          <div class="mb-1 flex items-center justify-between gap-2">
            <p class="text-sm font-medium">API call example</p>
            <UButton
              size="xs"
              color="neutral"
              variant="soft"
              :label="copiedField === 'curl' ? 'Copied' : 'Copy'"
              @click="copyText(curlSnippet(createdKey.key), 'curl')"
            />
          </div>
          <pre class="overflow-x-auto whitespace-pre-wrap break-all rounded border border-default bg-muted/40 p-2 font-mono text-xs">{{ curlSnippet(createdKey.key) }}</pre>
        </div>
        <p class="text-xs text-muted">
          Add <code>stream: true</code> to the request body for server-sent events, or use
          <code>POST /api/public/v1/chat</code> for a JSON answer.
        </p>
      </div>
    </template>
    <template #footer>
      <div class="flex justify-end">
        <UButton label="Close" @click="keySecretOpen = false" />
      </div>
    </template>
  </UModal>
</template>

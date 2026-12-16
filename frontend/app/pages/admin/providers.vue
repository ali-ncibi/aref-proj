<script setup lang="ts">
import type { components } from '~/types/api'

type ProviderOut = components['schemas']['ProviderOut']
type ProviderKindOut = components['schemas']['ProviderKindOut']
type ProviderVendorOut = components['schemas']['ProviderVendorOut']

definePageMeta({ middleware: 'admin', layout: 'admin' })

const api = useApi()
const toast = useToast()
const providers = ref<ProviderOut[]>([])
const kinds = ref<ProviderKindOut[]>([])
const loading = ref(true)
const saving = ref(false)
const modal = reactive({
  open: false,
  id: '',
  kind: '',
  vendor: '',
  base_url: '',
  model: '',
  api_key: '',
  embedding_dim: '',
  input_price: '',
  output_price: '',
  headers: '',
  min_interval: '',
})
const clearModal = reactive({ open: false, provider: null as ProviderOut | null })

const kindLabels = computed<Record<string, string>>(() =>
  Object.fromEntries(kinds.value.map((item) => [item.kind, item.label])),
)
const missingProviders = computed(() =>
  providers.value.filter((item) => !item.configured),
)
const editing = computed(() => Boolean(modal.id))
const vendors = computed<ProviderVendorOut[]>(
  () => kinds.value.find((item) => item.kind === modal.kind)?.vendors ?? [],
)
const vendorSpec = computed<ProviderVendorOut | undefined>(() =>
  vendors.value.find((item) => item.id === modal.vendor),
)
const isLlm = computed(() => modal.kind === 'llm')
const isEmbedding = computed(() => modal.kind === 'embedding')
const isReranker = computed(() => modal.kind === 'reranker')
const needsModel = computed(() => modal.kind !== 'web_search')
const urlLabel = computed(() => (modal.kind === 'web_search' ? 'Endpoint' : 'Base URL'))

const columns = [
  { accessorKey: 'kind', header: 'Provider' },
  { id: 'status', header: 'Status' },
  { accessorKey: 'vendor', header: 'Vendor' },
  { accessorKey: 'model', header: 'Model' },
  { accessorKey: 'base_url', header: 'Endpoint' },
  { id: 'price', header: 'Price / 1M' },
  { id: 'actions', header: '' },
]

function vendorLabel(provider: ProviderOut): string {
  if (!provider.vendor) return '—'
  const group = kinds.value.find((item) => item.kind === provider.kind)
  const spec = group?.vendors?.find((item) => item.id === provider.vendor)
  return spec?.label || provider.vendor
}

function priceLabel(provider: ProviderOut): string {
  if (provider.kind === 'embedding') {
    if (provider.input_price == null) return '—'
    return `$${provider.input_price} / 1M in`
  }
  if (provider.kind !== 'llm') return '—'
  if (provider.input_price == null || provider.output_price == null) return '—'
  return `$${provider.input_price} in / $${provider.output_price} out`
}

function errorMessage(error: unknown): string {
  const data = (error as { data?: { detail?: { message?: string } | string } })?.data
  if (data && typeof data.detail === 'object' && data.detail?.message) {
    return data.detail.message
  }
  return 'Could not save the provider'
}

async function load() {
  loading.value = true
  try {
    const [rows, groups] = await Promise.all([
      api<ProviderOut[]>('/admin/providers'),
      api<ProviderKindOut[]>('/admin/providers/vendors'),
    ])
    providers.value = rows
    kinds.value = groups
  } finally {
    loading.value = false
  }
}

function extraObject(provider: ProviderOut): Record<string, unknown> {
  return (provider.extra as Record<string, unknown> | undefined) ?? {}
}

function openEdit(provider: ProviderOut) {
  const extra = extraObject(provider)
  modal.id = provider.id
  modal.kind = provider.kind
  modal.vendor = provider.vendor
  modal.base_url = provider.base_url
  modal.model = provider.model
  modal.api_key = ''
  modal.embedding_dim = provider.embedding_dim ? String(provider.embedding_dim) : ''
  modal.input_price = provider.input_price == null ? '' : String(provider.input_price)
  modal.output_price = provider.output_price == null ? '' : String(provider.output_price)
  modal.headers =
    extra.headers && typeof extra.headers === 'object'
      ? JSON.stringify(extra.headers, null, 2)
      : ''
  modal.min_interval =
    extra.min_interval == null || extra.min_interval === ''
      ? ''
      : String(extra.min_interval)
  modal.open = true
}

function onVendorChange(value: string) {
  const oldSpec = vendorSpec.value
  modal.vendor = value
  const newSpec = vendors.value.find((item) => item.id === value)
  if (!newSpec) return
  if (!modal.base_url || modal.base_url === oldSpec?.base_url) {
    modal.base_url = newSpec.base_url
  }
  if (!modal.model || modal.model === oldSpec?.default_model) {
    modal.model = newSpec.default_model
  }
}

async function save() {
  const extra: Record<string, unknown> = {}
  if (isReranker.value) {
    if (modal.headers.trim()) {
      try {
        extra.headers = JSON.parse(modal.headers)
      } catch {
        toast.add({ title: 'Custom headers must be valid JSON', color: 'error' })
        return
      }
    }
    if (modal.min_interval.trim()) extra.min_interval = Number(modal.min_interval)
  }
  const numberOrNull = (value: string) => {
    const text = String(value ?? '').trim()
    return text === '' ? null : Number(text)
  }
  const body: Record<string, unknown> = {
    vendor: modal.vendor,
    base_url: modal.base_url,
    model: needsModel.value ? modal.model : '',
    extra,
  }
  if (isLlm.value) {
    body.input_price = numberOrNull(modal.input_price)
    body.output_price = numberOrNull(modal.output_price)
  } else if (isEmbedding.value) {
    body.embedding_dim = numberOrNull(modal.embedding_dim)
    body.input_price = numberOrNull(modal.input_price)
  }
  if (modal.api_key.trim()) body.api_key = modal.api_key.trim()
  saving.value = true
  try {
    await api(`/admin/providers/${modal.id}`, { method: 'PATCH', body })
    modal.open = false
    await load()
    toast.add({ title: 'Provider saved', color: 'success' })
  } catch (error) {
    toast.add({ title: errorMessage(error), color: 'error' })
  } finally {
    saving.value = false
  }
}

function askClear(provider: ProviderOut) {
  clearModal.provider = provider
  clearModal.open = true
}

async function confirmClear() {
  const provider = clearModal.provider
  if (!provider) return
  try {
    await api(`/admin/providers/${provider.id}/clear`, { method: 'POST' })
    clearModal.open = false
    clearModal.provider = null
    await load()
    toast.add({ title: 'Provider cleared', color: 'success' })
  } catch {
    toast.add({ title: 'Could not clear the provider', color: 'error' })
  }
}

async function test(provider: ProviderOut) {
  try {
    const result = await api<{ ok: boolean; detail: string }>(
      `/admin/providers/${provider.id}/test`,
      { method: 'POST' },
    )
    toast.add({
      title: result.ok ? 'Provider answered' : 'Provider test failed',
      description: result.detail,
      color: result.ok ? 'success' : 'error',
    })
  } catch {
    toast.add({ title: 'Could not test the provider', color: 'error' })
  }
}

onMounted(load)
</script>

<template>
  <UDashboardPanel>
    <template #header>
      <UDashboardNavbar title="Providers">
        <template #leading>
          <UDashboardSidebarCollapse />
        </template>
        <template #right>
          <UColorModeButton size="xs" />
        </template>
      </UDashboardNavbar>
    </template>

    <template #body>
      <div class="w-full space-y-4 p-6">
        <div class="space-y-1">
          <h2 class="text-lg font-semibold">Providers</h2>
          <p class="text-sm text-muted">
            The four providers this company uses. Each one must be configured for agents to work.
          </p>
        </div>

        <UAlert
          v-if="missingProviders.length"
          color="warning"
          variant="soft"
          icon="i-lucide-alert-triangle"
          :title="`${missingProviders.length} provider(s) not configured`"
          :description="`Agents fail when they call: ${missingProviders.map((item) => kindLabels[item.kind] || item.kind).join(', ')}.`"
        />

        <UAlert
          color="neutral"
          variant="soft"
          icon="i-lucide-info"
          description="Provider settings are stored here only. Keys are encrypted with the instance encryption key. API keys are required; use any value for a SearXNG service without auth."
        />

        <div v-if="loading" class="flex justify-center py-10">
          <UIcon name="i-lucide-loader-circle" class="size-5 animate-spin text-muted" />
        </div>

        <UTable v-else :data="providers" :columns="columns">
          <template #kind-cell="{ row }">
            <span class="font-medium">{{ kindLabels[row.original.kind] || row.original.kind }}</span>
          </template>
          <template #status-cell="{ row }">
            <div class="space-y-1">
              <UBadge
                :color="row.original.configured ? 'success' : 'warning'"
                variant="subtle"
                size="sm"
              >
                {{ row.original.configured ? 'Configured' : 'Not configured' }}
              </UBadge>
              <p v-if="row.original.missing?.length" class="text-xs text-muted">
                Missing: {{ row.original.missing.join(', ') }}
              </p>
            </div>
          </template>
          <template #vendor-cell="{ row }">
            <span class="text-xs">{{ vendorLabel(row.original) }}</span>
          </template>
          <template #model-cell="{ row }">
            <span class="text-xs text-muted">{{ row.original.model || '—' }}</span>
          </template>
          <template #base_url-cell="{ row }">
            <span class="text-xs text-muted">{{ row.original.base_url || '—' }}</span>
          </template>
          <template #price-cell="{ row }">
            <span class="text-xs text-muted">{{ priceLabel(row.original) }}</span>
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
                icon="i-lucide-zap"
                size="xs"
                color="neutral"
                variant="ghost"
                aria-label="Test"
                :disabled="!row.original.configured"
                @click="test(row.original)"
              />
              <UButton
                icon="i-lucide-trash-2"
                size="xs"
                color="error"
                variant="ghost"
                aria-label="Clear"
                :disabled="!row.original.configured && !row.original.vendor && !row.original.base_url && !row.original.model"
                @click="askClear(row.original)"
              />
            </div>
          </template>
        </UTable>
      </div>
    </template>
  </UDashboardPanel>

  <UModal v-model:open="modal.open" :title="`Edit ${kindLabels[modal.kind] || ''} provider`">
    <template #body>
      <div class="space-y-3">
        <UFormField label="Vendor">
          <USelect
            :model-value="modal.vendor"
            :items="vendors.map((item) => ({ label: item.label, value: item.id }))"
            placeholder="Select a vendor"
            class="w-full"
            @update:model-value="(value: string) => onVendorChange(value)"
          />
        </UFormField>
        <UFormField :label="urlLabel" help="Full endpoint URL. The vendor default is filled in.">
          <UInput
            v-model="modal.base_url"
            :placeholder="vendorSpec?.base_url || 'https://example.com/v1'"
            class="w-full"
          />
        </UFormField>
        <UFormField v-if="needsModel" label="Model">
          <UInput
            v-model="modal.model"
            :placeholder="vendorSpec?.default_model || 'model name'"
            class="w-full"
          />
        </UFormField>
        <template v-if="isLlm">
          <div class="grid gap-3 sm:grid-cols-2">
            <UFormField label="Input price">
              <UInput
                v-model="modal.input_price"
                type="number"
                min="0"
                step="any"
                placeholder="0.15"
                class="w-full"
              />
            </UFormField>
            <UFormField label="Output price">
              <UInput
                v-model="modal.output_price"
                type="number"
                min="0"
                step="any"
                placeholder="0.30"
                class="w-full"
              />
            </UFormField>
          </div>
          <p class="text-xs text-muted">USD per 1 million tokens. The cost report uses these prices.</p>
        </template>
        <template v-else-if="isEmbedding">
          <div class="grid gap-3 sm:grid-cols-2">
            <UFormField label="Embedding size">
              <UInput v-model="modal.embedding_dim" type="number" min="1" class="w-full" />
            </UFormField>
            <UFormField label="Input price">
              <UInput
                v-model="modal.input_price"
                type="number"
                min="0"
                step="any"
                placeholder="0.15"
                class="w-full"
              />
            </UFormField>
          </div>
          <p class="text-xs text-muted">USD per 1 million input tokens. The cost report uses this price.</p>
        </template>
        <template v-else-if="isReranker">
          <UFormField
            label="Custom headers"
            help="Optional JSON object with string values, sent with every rerank request. Do not put secrets here; use the API key field."
          >
            <UTextarea
              v-model="modal.headers"
              :rows="3"
              placeholder='{"X-Custom-Header": "value"}'
              class="w-full"
            />
          </UFormField>
          <UFormField
            label="Minimum seconds between calls"
            help="Optional. Empty or 0 means no delay. Set it for a trial key with a rate limit."
          >
            <UInput
              v-model="modal.min_interval"
              type="number"
              min="0"
              step="any"
              placeholder="0"
              class="w-full"
            />
          </UFormField>
        </template>
        <UFormField
          label="API key"
          :help="providers.find((item) => item.id === modal.id)?.has_api_key ? 'Leave empty to keep the current key.' : 'Required.'"
        >
          <UInput v-model="modal.api_key" type="password" class="w-full" />
        </UFormField>
      </div>
    </template>
    <template #footer>
      <div class="flex justify-end gap-2">
        <UButton color="neutral" variant="ghost" label="Cancel" @click="modal.open = false" />
        <UButton label="Save" :loading="saving" @click="save" />
      </div>
    </template>
  </UModal>

  <UModal v-model:open="clearModal.open" title="Clear provider">
    <template #body>
      <p class="text-sm text-muted">
        Clear the {{ clearModal.provider ? kindLabels[clearModal.provider.kind] : '' }} provider?
        Agents will fail when they need it until an admin fills it again.
      </p>
    </template>
    <template #footer>
      <div class="flex justify-end gap-2">
        <UButton color="neutral" variant="ghost" label="Cancel" @click="clearModal.open = false" />
        <UButton color="error" label="Clear" @click="confirmClear" />
      </div>
    </template>
  </UModal>
</template>

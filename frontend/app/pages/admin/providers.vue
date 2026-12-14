<script setup lang="ts">
import type { components } from '~/types/api'

type ProviderOut = components['schemas']['ProviderOut']

definePageMeta({ middleware: 'admin', layout: 'admin' })

const api = useApi()
const toast = useToast()
const providers = ref<ProviderOut[]>([])
const loading = ref(true)
const modal = reactive({
  open: false,
  id: '',
  kind: 'llm',
  name: '',
  base_url: '',
  model: '',
  api_key: '',
  embedding_dim: '',
  input_price: '',
  output_price: '',
  endpoint: '',
  format: 'tavily',
})

const editing = computed(() => Boolean(modal.id))
const isSearch = computed(() => modal.kind === 'search')

const formats = [
  { label: 'Tavily', value: 'tavily' },
  { label: 'Brave', value: 'brave' },
  { label: 'SearXNG', value: 'searxng' },
  { label: 'Serper', value: 'serper' },
]

const defaultEndpoints: Record<string, string> = {
  tavily: 'https://api.tavily.com/search',
  brave: 'https://api.search.brave.com/res/v1/web/search',
  searxng: '',
  serper: 'https://google.serper.dev/search',
}

const columns = [
  { accessorKey: 'kind', header: 'Kind' },
  { accessorKey: 'name', header: 'Name' },
  { accessorKey: 'model', header: 'Model' },
  { id: 'price', header: 'Price / 1M' },
  { accessorKey: 'base_url', header: 'Endpoint' },
  { accessorKey: 'is_default', header: 'Default' },
  { id: 'actions', header: '' },
]

function extraString(provider: ProviderOut, key: string): string {
  const extra = provider.extra as Record<string, unknown> | undefined
  const value = extra?.[key]
  return typeof value === 'string' ? value : ''
}

function priceLabel(provider: ProviderOut): string {
  if (provider.kind === 'embedding') {
    if (provider.input_price == null) return 'not set'
    return `$${provider.input_price} / 1M in`
  }
  if (provider.kind !== 'llm') return '—'
  if (provider.input_price == null || provider.output_price == null) return 'not set'
  return `$${provider.input_price} in / $${provider.output_price} out`
}

function endpointLabel(provider: ProviderOut): string {
  if (provider.kind !== 'search') return provider.base_url || 'vendor default'
  const format = extraString(provider, 'format') || 'tavily'
  const endpoint = extraString(provider, 'endpoint') || defaultEndpoints[format] || 'endpoint required'
  return `${format} — ${endpoint}`
}

async function load() {
  loading.value = true
  try {
    providers.value = await api<ProviderOut[]>('/admin/providers')
  } finally {
    loading.value = false
  }
}

function reset() {
  modal.id = ''
  modal.kind = 'llm'
  modal.name = ''
  modal.base_url = ''
  modal.model = ''
  modal.api_key = ''
  modal.embedding_dim = ''
  modal.input_price = ''
  modal.output_price = ''
  modal.endpoint = ''
  modal.format = 'tavily'
}

function openCreate() {
  reset()
  modal.open = true
}

function openEdit(provider: ProviderOut) {
  reset()
  modal.id = provider.id
  modal.kind = provider.kind
  modal.name = provider.name
  modal.base_url = provider.base_url
  modal.model = provider.model
  modal.embedding_dim = provider.embedding_dim ? String(provider.embedding_dim) : ''
  modal.input_price = provider.input_price == null ? '' : String(provider.input_price)
  modal.output_price = provider.output_price == null ? '' : String(provider.output_price)
  modal.endpoint = extraString(provider, 'endpoint')
  modal.format = extraString(provider, 'format') || 'tavily'
  modal.open = true
}

async function save() {
  try {
    const extra: Record<string, string> = {}
    if (isSearch.value) {
      if (modal.format && modal.format !== 'tavily') extra.format = modal.format
      if (modal.endpoint.trim()) extra.endpoint = modal.endpoint.trim()
    }
    const price = (value: string | number) => {
      const text = String(value ?? '').trim()
      return text === '' ? null : Number(text)
    }
    const body: Record<string, unknown> = {
      name: modal.name,
      base_url: modal.base_url,
      model: modal.model,
      embedding_dim: modal.kind === 'embedding' && modal.embedding_dim ? Number(modal.embedding_dim) : null,
      extra,
    }
    if (modal.kind === 'llm' || modal.kind === 'embedding') {
      body.input_price = price(modal.input_price)
    }
    if (modal.kind === 'llm') {
      body.output_price = price(modal.output_price)
    }
    if (modal.api_key) body.api_key = modal.api_key
    if (editing.value) {
      await api(`/admin/providers/${modal.id}`, { method: 'PATCH', body })
    } else {
      await api('/admin/providers', {
        method: 'POST',
        body: { ...body, kind: modal.kind, api_key: modal.api_key || null, is_default: true },
      })
    }
    modal.open = false
    await load()
    toast.add({ title: editing.value ? 'Provider updated' : 'Provider saved', color: 'success' })
  } catch {
    toast.add({ title: 'Could not save the provider', color: 'error' })
  }
}

async function test(provider: ProviderOut) {
  const result = await api<{ ok: boolean; detail: string }>(
    `/admin/providers/${provider.id}/test`,
    { method: 'POST' },
  )
  toast.add({
    title: result.ok ? 'Provider answered' : 'Provider test failed',
    description: result.detail,
    color: result.ok ? 'success' : 'error',
  })
}

async function remove(provider: ProviderOut) {
  await api(`/admin/providers/${provider.id}`, { method: 'DELETE' })
  await load()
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
          <div class="flex items-center gap-2">
            <UColorModeButton size="xs" />
            <UButton icon="i-lucide-plus" label="New provider" @click="openCreate" />
          </div>
        </template>
      </UDashboardNavbar>
    </template>

    <template #body>
      <div class="w-full space-y-4 p-6">
        <div class="space-y-1">
          <h2 class="text-lg font-semibold">Providers</h2>
          <p class="text-sm text-muted">LLM and embedding providers that agents use.</p>
        </div>

        <UAlert
          color="neutral"
          variant="soft"
          icon="i-lucide-info"
          description="Provider keys are encrypted with the instance encryption key. Use an OpenAI-compatible endpoint for self-hosted models."
        />

        <div v-if="loading" class="flex justify-center py-10">
          <UIcon name="i-lucide-loader-circle" class="size-5 animate-spin text-muted" />
        </div>

        <div v-else-if="!providers.length" class="rounded-lg border border-dashed p-8 text-center text-sm text-muted">
          Add an LLM provider and an embedding provider before you create agents.
        </div>

        <UTable v-else :data="providers" :columns="columns">
          <template #kind-cell="{ row }">
            <UBadge color="neutral" variant="subtle" size="sm">{{ row.original.kind }}</UBadge>
          </template>
          <template #is_default-cell="{ row }">
            <UBadge
              :color="row.original.is_default ? 'success' : 'neutral'"
              variant="subtle"
              size="sm"
            >
              {{ row.original.is_default ? 'default' : 'alternative' }}
            </UBadge>
          </template>
          <template #price-cell="{ row }">
            <span class="text-xs text-muted">{{ priceLabel(row.original) }}</span>
          </template>
          <template #base_url-cell="{ row }">
            <span class="text-xs text-muted">{{ endpointLabel(row.original) }}</span>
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
                @click="test(row.original)"
              />
              <UButton
                icon="i-lucide-trash-2"
                size="xs"
                color="error"
                variant="ghost"
                aria-label="Delete"
                @click="remove(row.original)"
              />
            </div>
          </template>
        </UTable>
      </div>
    </template>
  </UDashboardPanel>

  <UModal v-model:open="modal.open" :title="editing ? 'Edit provider' : 'New provider'">
    <template #body>
      <div class="space-y-3">
        <UFormField label="Kind">
          <USelect
            v-model="modal.kind"
            :items="[
              { label: 'LLM', value: 'llm' },
              { label: 'Embedding', value: 'embedding' },
              { label: 'Web search', value: 'search' },
            ]"
            :disabled="editing"
            class="w-full"
          />
        </UFormField>
        <UFormField label="Name">
          <UInput v-model="modal.name" class="w-full" />
        </UFormField>
        <UFormField
          v-if="modal.kind !== 'search'"
          label="Base URL"
          help="Leave empty for the vendor default."
        >
          <UInput v-model="modal.base_url" placeholder="https://api.openai.com/v1" class="w-full" />
        </UFormField>
        <UFormField v-if="modal.kind !== 'search'" label="Model">
          <UInput v-model="modal.model" placeholder="gpt-4o-mini" class="w-full" />
        </UFormField>
        <template v-if="modal.kind === 'llm'">
          <div class="grid gap-3 sm:grid-cols-2">
            <UFormField label="Input price">
              <UInput
                v-model="modal.input_price"
                type="number"
                min="0"
                step="any"
                placeholder="0.10"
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
          <p class="text-xs text-muted">
            USD per 1 million tokens. The cost report uses the default LLM provider's prices.
          </p>
        </template>
        <template v-else-if="modal.kind === 'embedding'">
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
          <p class="text-xs text-muted">
            USD per 1 million input tokens. The cost report uses the default embedding provider's
            price.
          </p>
        </template>
        <UFormField v-if="modal.kind === 'embedding'" label="Embedding size">
          <UInput v-model="modal.embedding_dim" type="number" class="w-full" />
        </UFormField>
        <UFormField
          v-if="isSearch"
          label="Search format"
          help="Tavily: POST, Bearer key. Brave: GET, X-Subscription-Token. SearXNG: GET, key optional. Serper: POST, X-API-KEY."
        >
          <USelect v-model="modal.format" :items="formats" class="w-full" />
        </UFormField>
        <UFormField
          v-if="isSearch"
          label="Search endpoint"
          help="Leave empty for the format default. SearXNG needs the full URL, for example http://searxng:8080/search."
        >
          <UInput
            v-model="modal.endpoint"
            :placeholder="defaultEndpoints[modal.format] || 'http://searxng:8080/search'"
            class="w-full"
          />
        </UFormField>
        <UFormField
          label="API key"
          :help="editing ? 'Leave empty to keep the current key.' : undefined"
        >
          <UInput v-model="modal.api_key" type="password" class="w-full" />
        </UFormField>
      </div>
    </template>
    <template #footer>
      <div class="flex justify-end gap-2">
        <UButton color="neutral" variant="ghost" label="Cancel" @click="modal.open = false" />
        <UButton label="Save" @click="save" />
      </div>
    </template>
  </UModal>
</template>

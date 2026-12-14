<script setup lang="ts">
import type { components } from '~/types/api'

type ToolCatalog = components['schemas']['ToolCatalog']
type McpServer = components['schemas']['McpServerOut']
type McpToolImpact = components['schemas']['McpToolImpact']
type McpRefreshOut = components['schemas']['McpRefreshOut']
type CatalogServer = McpServer & { tools: NonNullable<McpServer['tools']> }
type Catalog = {
  builtin: NonNullable<ToolCatalog['builtin']>
  servers: CatalogServer[]
}

definePageMeta({ middleware: 'admin', layout: 'admin' })

const api = useApi()
const toast = useToast()

const catalog = ref<Catalog>({ builtin: [], servers: [] })
const loading = ref(true)
const busy = ref('')
const modal = reactive({
  open: false,
  id: '',
  name: '',
  url: '',
  transport: 'http',
  headers: '',
})
const deleteTarget = ref<CatalogServer | null>(null)
const deleteOpen = computed({
  get: () => deleteTarget.value !== null,
  set: (open) => {
    if (!open) deleteTarget.value = null
  },
})
const deleting = ref(false)
const impactOpen = ref(false)
const impactMode = ref<'refresh' | 'tools'>('refresh')
const impactTarget = ref<CatalogServer | null>(null)
const impactTools = ref<McpToolImpact[]>([])
const impactCopy = computed(() =>
  impactMode.value === 'refresh'
    ? {
        title: 'Refresh removes tools agents use',
        text: 'The server no longer lists these tools. If you continue, their chats will stop calling them.',
      }
    : {
        title: 'Turned-off tools are in use',
        text: 'If you continue, these agents lose the tools you turned off.',
      },
)

const transports = [
  { label: 'Streamable HTTP', value: 'http' },
  { label: 'SSE', value: 'sse' },
]

async function load() {
  loading.value = true
  try {
    const data = await api<ToolCatalog>('/admin/tools')
    catalog.value = {
      builtin: data.builtin ?? [],
      servers: (data.servers ?? []).map((server) => ({ ...server, tools: server.tools ?? [] })),
    }
  } finally {
    loading.value = false
  }
}

function headersText(headers: Record<string, string>): string {
  return Object.entries(headers || {})
    .map(([key, value]) => `${key}: ${value}`)
    .join('\n')
}

function parseHeaders(text: string): Record<string, string> {
  const headers: Record<string, string> = {}
  for (const line of text.split('\n')) {
    const index = line.indexOf(':')
    if (index > 0) headers[line.slice(0, index).trim()] = line.slice(index + 1).trim()
  }
  return headers
}

function openCreate() {
  modal.id = ''
  modal.name = ''
  modal.url = ''
  modal.transport = 'http'
  modal.headers = ''
  modal.open = true
}

function openEdit(server: CatalogServer) {
  modal.id = server.id
  modal.name = server.name
  modal.url = server.url
  modal.transport = server.transport
  modal.headers = headersText(server.headers ?? {})
  modal.open = true
}

async function save() {
  busy.value = 'save'
  try {
    const body = {
      name: modal.name,
      url: modal.url,
      transport: modal.transport,
      headers: parseHeaders(modal.headers),
    }
    let serverId = modal.id
    if (modal.id) {
      await api(`/admin/mcp-servers/${modal.id}`, { method: 'PATCH', body })
    } else {
      const created = await api<McpServer>('/admin/mcp-servers', { method: 'POST', body })
      serverId = created.id
    }
    modal.open = false
    await load()
    toast.add({ title: 'MCP server saved', color: 'success' })
    // Fetch the tool list right away so the admin can pick tools.
    const server = catalog.value.servers.find((item) => item.id === serverId)
    if (server) await refresh(server)
  } catch {
    toast.add({ title: 'Could not save the MCP server', color: 'error' })
  } finally {
    busy.value = ''
  }
}

function askImpact(
  mode: 'refresh' | 'tools',
  server: CatalogServer,
  tools: McpToolImpact[],
) {
  impactMode.value = mode
  impactTarget.value = server
  impactTools.value = tools
  impactOpen.value = true
}

async function refresh(server: CatalogServer, force = false) {
  busy.value = `refresh:${server.id}`
  try {
    const result = await api<McpRefreshOut>(
      `/admin/mcp-servers/${server.id}/refresh${force ? '?force=true' : ''}`,
      { method: 'POST' },
    )
    if ((result.removed ?? []).length) {
      askImpact('refresh', server, result.removed ?? [])
      return
    }
    toast.add({
      title: result.ok ? 'Tools fetched' : 'Could not connect',
      description: result.detail,
      color: result.ok ? 'success' : 'error',
    })
    await load()
  } finally {
    busy.value = ''
  }
}

async function saveTools(server: CatalogServer, force = false) {
  busy.value = `tools:${server.id}`
  try {
    await api(`/admin/mcp-servers/${server.id}/tools${force ? '?force=true' : ''}`, {
      method: 'PATCH',
      body: { names: server.tools.filter((tool) => tool.enabled).map((tool) => tool.name) },
    })
    toast.add({ title: 'Tool selection saved', color: 'success' })
    await load()
  } catch (error) {
    const detail = (error as { data?: { detail?: { code?: string; tools?: McpToolImpact[] } } })
      .data?.detail
    if (!force && detail?.code === 'in_use') askImpact('tools', server, detail.tools ?? [])
    else toast.add({ title: 'Could not save the tool selection', color: 'error' })
  } finally {
    busy.value = ''
  }
}

async function confirmImpact() {
  const server = impactTarget.value
  if (!server) return
  impactOpen.value = false
  if (impactMode.value === 'refresh') await refresh(server, true)
  else await saveTools(server, true)
}

function askDelete(server: CatalogServer) {
  deleteTarget.value = server
}

async function remove() {
  const server = deleteTarget.value
  if (!server) return
  deleting.value = true
  try {
    const force = (server.used_by ?? []).length ? '?force=true' : ''
    await api(`/admin/mcp-servers/${server.id}${force}`, { method: 'DELETE' })
    deleteTarget.value = null
    await load()
    toast.add({ title: 'MCP server deleted', color: 'success' })
  } catch {
    toast.add({ title: 'Could not delete the MCP server', color: 'error' })
  } finally {
    deleting.value = false
  }
}

onMounted(load)
</script>

<template>
  <UDashboardPanel>
    <template #header>
      <UDashboardNavbar title="Tools & MCP">
        <template #leading>
          <UDashboardSidebarCollapse />
        </template>
        <template #right>
          <div class="flex items-center gap-2">
            <UColorModeButton size="xs" />
            <UButton icon="i-lucide-plus" label="Add MCP server" @click="openCreate" />
          </div>
        </template>
      </UDashboardNavbar>
    </template>

    <template #body>
      <div class="w-full space-y-5 p-6">
        <div class="space-y-1">
          <h2 class="text-lg font-semibold">Tools & MCP</h2>
          <p class="text-sm text-muted">
            Built-in tools and MCP servers that agents can select from.
          </p>
        </div>

        <div v-if="loading" class="flex justify-center py-10">
          <UIcon name="i-lucide-loader-circle" class="size-5 animate-spin text-muted" />
        </div>

        <template v-else>
          <UCard>
            <template #header>
              <div>
                <p class="font-medium">Built-in tools</p>
                <p class="text-sm text-muted">Available to every agent. Always on.</p>
              </div>
            </template>
            <div class="space-y-2">
              <div
                v-for="tool in catalog.builtin"
                :key="tool.name"
                class="rounded-lg border border-default p-3"
              >
                <p class="text-sm font-medium">{{ tool.label }}</p>
                <p class="text-sm text-muted">{{ tool.description }}</p>
              </div>
            </div>
          </UCard>

          <div class="space-y-3">
            <div>
              <p class="font-medium">MCP servers</p>
              <p class="text-sm text-muted">
                Add a server, fetch its tools, then pick the tools agents may use.
              </p>
            </div>

            <div
              v-if="!catalog.servers.length"
              class="rounded-lg border border-dashed p-6 text-sm text-muted"
            >
              No MCP servers yet.
            </div>

            <UCard v-for="server in catalog.servers" :key="server.id">
              <template #header>
                <div class="flex flex-wrap items-start justify-between gap-2">
                  <div>
                    <p class="font-medium">{{ server.name }}</p>
                    <p class="text-xs text-muted">
                      {{ server.transport === 'sse' ? 'SSE' : 'Streamable HTTP' }} — {{ server.url }}
                    </p>
                    <p v-if="(server.used_by ?? []).length" class="mt-1 text-xs text-muted">
                      Used by {{ (server.used_by ?? []).join(', ') }}
                    </p>
                    <p v-else class="mt-1 text-xs text-muted">Not used by any agent.</p>
                  </div>
                  <div class="flex gap-1">
                    <UButton
                      icon="i-lucide-refresh-cw"
                      size="xs"
                      color="neutral"
                      variant="ghost"
                      label="Refresh"
                      :loading="busy === `refresh:${server.id}`"
                      @click="refresh(server)"
                    />
                    <UButton
                      icon="i-lucide-pencil"
                      size="xs"
                      color="neutral"
                      variant="ghost"
                      aria-label="Edit"
                      @click="openEdit(server)"
                    />
                    <UButton
                      icon="i-lucide-trash-2"
                      size="xs"
                      color="error"
                      variant="ghost"
                      aria-label="Delete"
                      @click="askDelete(server)"
                    />
                  </div>
                </div>
              </template>

              <div class="space-y-3">
                <UAlert
                  v-if="server.last_error"
                  color="error"
                  variant="soft"
                  title="Last connection failed"
                  :description="server.last_error"
                />
                <p v-if="!server.tools.length" class="text-sm text-muted">
                  No tools fetched yet. Use Refresh to connect.
                </p>
                <div v-else class="space-y-2">
                  <div
                    v-for="tool in server.tools"
                    :key="tool.id"
                    class="rounded-lg border border-default p-3"
                  >
                    <UCheckbox v-model="tool.enabled" :label="tool.name" />
                    <p class="mt-1 ps-7 text-sm text-muted">
                      {{ tool.description || 'No description.' }}
                    </p>
                    <p
                      v-if="(tool.used_by ?? []).length"
                      class="mt-1 ps-7 text-xs text-muted"
                    >
                      Used by {{ (tool.used_by ?? []).join(', ') }}
                    </p>
                  </div>
                </div>
                <UButton
                  v-if="server.tools.length"
                  label="Save tool selection"
                  size="sm"
                  :loading="busy === `tools:${server.id}`"
                  @click="saveTools(server)"
                />
              </div>
            </UCard>
          </div>
        </template>
      </div>
    </template>
  </UDashboardPanel>

  <UModal v-model:open="modal.open" :title="modal.id ? 'Edit MCP server' : 'New MCP server'">
    <template #body>
      <div class="space-y-3">
        <UFormField label="Name" help="Shown when agents select tools.">
          <UInput v-model="modal.name" class="w-full" />
        </UFormField>
        <UFormField label="URL" help="Full MCP endpoint, for example https://mcp.example.com/mcp.">
          <UInput v-model="modal.url" class="w-full" />
        </UFormField>
        <UFormField label="Transport">
          <USelect v-model="modal.transport" :items="transports" class="w-full" />
        </UFormField>
        <UFormField
          label="Headers"
          help="Optional. One per line, for example Authorization: Bearer abc."
        >
          <UTextarea v-model="modal.headers" :rows="3" class="w-full font-mono" />
        </UFormField>
      </div>
    </template>
    <template #footer>
      <div class="flex justify-end gap-2">
        <UButton color="neutral" variant="ghost" label="Cancel" @click="modal.open = false" />
        <UButton label="Save and fetch tools" :loading="busy === 'save'" @click="save" />
      </div>
    </template>
  </UModal>

  <UModal v-model:open="impactOpen" title="Agents use these tools">
    <template #body>
      <div class="space-y-3">
        <UAlert
          color="warning"
          variant="soft"
          icon="i-lucide-triangle-alert"
          :title="impactCopy.title"
          :description="impactCopy.text"
        />
        <div class="space-y-1">
          <div
            v-for="tool in impactTools"
            :key="tool.name"
            class="rounded-lg border border-default p-2 text-sm"
          >
            <p class="font-medium">{{ tool.name }}</p>
            <p class="text-xs text-muted">Used by {{ (tool.agents ?? []).join(', ') }}</p>
          </div>
        </div>
      </div>
    </template>
    <template #footer>
      <div class="flex justify-end gap-2">
        <UButton color="neutral" variant="ghost" label="Cancel" @click="impactOpen = false" />
        <UButton label="Continue" @click="confirmImpact" />
      </div>
    </template>
  </UModal>

  <UModal v-model:open="deleteOpen" title="Delete MCP server">
    <template #body>
      <div class="space-y-3">
        <p class="text-sm">
          Delete <span class="font-medium">{{ deleteTarget?.name }}</span>?
        </p>
        <UAlert
          v-if="(deleteTarget?.used_by ?? []).length"
          color="warning"
          variant="soft"
          icon="i-lucide-triangle-alert"
          title="Agents still use this server"
          :description="`These agents select its tools: ${(deleteTarget?.used_by ?? []).join(', ')}. Deleting the server also removes the tools from their draft and published settings.`"
        />
        <p v-else class="text-sm text-muted">No agent uses this server.</p>
      </div>
    </template>
    <template #footer>
      <div class="flex justify-end gap-2">
        <UButton color="neutral" variant="ghost" label="Cancel" @click="deleteOpen = false" />
        <UButton color="error" label="Delete" :loading="deleting" @click="remove" />
      </div>
    </template>
  </UModal>
</template>

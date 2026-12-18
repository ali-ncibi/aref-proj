<script setup lang="ts">
import type { components } from '~/types/api'

type KbScope = components['schemas']['KbScope']
type ToolCatalog = components['schemas']['ToolCatalog']

const props = defineProps<{
  catalog: ToolCatalog
  scopes: KbScope[]
  saving: boolean
}>()

const emit = defineEmits<{ save: [] }>()

const builtinSelection = defineModel<Record<string, boolean>>('builtinSelection', {
  required: true,
})
const mcpSelection = defineModel<Record<string, string[]>>('mcpSelection', {
  required: true,
})

const kbSearch = computed(() => builtinSelection.value.search_knowledge_base ?? false)

function setBuiltin(name: string, value: boolean | 'indeterminate') {
  builtinSelection.value = { ...builtinSelection.value, [name]: value === true }
}

function mcpChecked(serverId: string, name: string): boolean {
  return (mcpSelection.value[serverId] ?? []).includes(name)
}

function toggleMcp(serverId: string, name: string, checked: boolean) {
  const current = mcpSelection.value[serverId] ?? []
  mcpSelection.value = {
    ...mcpSelection.value,
    [serverId]: checked ? [...new Set([...current, name])] : current.filter((item) => item !== name),
  }
}

const hasMcpTools = computed(() =>
  (props.catalog.servers ?? []).some((server) =>
    (server.tools ?? []).some((tool) => tool.enabled),
  ),
)
</script>

<template>
  <UCard>
    <div class="space-y-4">
      <div class="space-y-2">
        <div
          v-for="tool in catalog.builtin ?? []"
          :key="tool.name"
          class="rounded-lg border border-default p-3"
        >
          <UCheckbox
            :model-value="builtinSelection[tool.name] ?? false"
            :label="tool.label"
            @update:model-value="(value) => setBuiltin(tool.name, value)"
          />
          <p class="mt-1 ps-7 text-sm text-muted">{{ tool.description }}</p>
        </div>
      </div>
      <UAlert
        v-if="scopes.length && !kbSearch"
        color="warning"
        variant="soft"
        title="Knowledge search is off"
        description="Sources are attached in the Knowledge tab, but this switch is off. The model cannot search them until you turn it on and save the draft."
      />
      <div class="space-y-2">
        <div class="flex items-center justify-between">
          <p class="text-sm font-medium">MCP tools</p>
          <UButton to="/admin/tools" size="xs" color="neutral" variant="ghost" label="Manage" />
        </div>
        <p v-if="!hasMcpTools" class="text-sm text-muted">
          No MCP tools are available. Add a server in Tools & MCP.
        </p>
        <template v-for="server in catalog.servers ?? []" :key="server.id">
          <template v-if="(server.tools ?? []).some((tool) => tool.enabled)">
            <p class="pt-1 text-xs font-medium uppercase text-muted">{{ server.name }}</p>
            <div
              v-for="tool in (server.tools ?? []).filter((item) => item.enabled)"
              :key="tool.id"
              class="rounded-lg border border-default p-3"
            >
              <UCheckbox
                :model-value="mcpChecked(server.id, tool.name)"
                :label="tool.name"
                @update:model-value="(value) => toggleMcp(server.id, tool.name, Boolean(value))"
              />
              <p class="mt-1 ps-7 text-sm text-muted">
                {{ tool.description || 'No description.' }}
              </p>
            </div>
          </template>
        </template>
      </div>
      <UButton label="Save draft" :loading="saving" @click="emit('save')" />
    </div>
  </UCard>
</template>

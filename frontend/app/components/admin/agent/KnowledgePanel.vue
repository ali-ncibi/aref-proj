<script setup lang="ts">
import type { components } from '~/types/api'

type KbScope = components['schemas']['KbScope']
type KnowledgeBaseOut = components['schemas']['KnowledgeBaseOut']
type CategoryOut = components['schemas']['CategoryOut']

const props = defineProps<{
  kbs: KnowledgeBaseOut[]
  categories: Record<string, CategoryOut[]>
  saving: boolean
}>()

const emit = defineEmits<{ save: [] }>()

const scopes = defineModel<KbScope[]>('scopes', { required: true })
const builtinSelection = defineModel<Record<string, boolean>>('builtinSelection', {
  required: true,
})

const kbSearch = computed(() => builtinSelection.value.search_knowledge_base ?? false)

function togglesKb(kbId: string, checked: boolean) {
  if (checked) {
    scopes.value = [...scopes.value, { knowledge_base_id: kbId, category_id: null }]
    // A source is useless without the search tool, so turn it on by default.
    builtinSelection.value = { ...builtinSelection.value, search_knowledge_base: true }
  } else {
    scopes.value = scopes.value.filter((scope) => scope.knowledge_base_id !== kbId)
  }
}

function kbChecked(kbId: string) {
  return scopes.value.some((scope) => scope.knowledge_base_id === kbId)
}

function kbCategories(kbId: string): string[] {
  return scopes.value
    .filter((scope) => scope.knowledge_base_id === kbId && scope.category_id !== null)
    .map((scope) => scope.category_id as string)
}

type CategoryItem = { label: string; value: string }

function kbCategoryItems(kbId: string): CategoryItem[] {
  return (props.categories[kbId] || []).map((c) => ({ label: c.name, value: c.id }))
}

function setCategories(kbId: string, categoryIds: string[]) {
  const rest = scopes.value.filter((scope) => scope.knowledge_base_id !== kbId)
  const ids = [...new Set(categoryIds)]
  // No category means the whole base. One scope row per chosen category.
  scopes.value = ids.length
    ? [...rest, ...ids.map((id) => ({ knowledge_base_id: kbId, category_id: id }))]
    : [...rest, { knowledge_base_id: kbId, category_id: null }]
}
</script>

<template>
  <UCard>
    <div class="space-y-3">
      <UAlert
        v-if="scopes.length && !kbSearch"
        color="warning"
        variant="soft"
        title="The search tool is off"
        description="These sources are attached, but the model cannot search them. Turn on 'Knowledge Search' in Tools and save the draft."
      />
      <div v-if="!kbs.length" class="text-sm text-muted">No knowledge bases yet.</div>
      <div v-for="kb in kbs" :key="kb.id" class="rounded-lg border border-default p-3">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <UCheckbox
            :model-value="kbChecked(kb.id)"
            :label="kb.name"
            @update:model-value="(value) => togglesKb(kb.id, Boolean(value))"
          />
          <USelectMenu
            v-if="kbChecked(kb.id) && (categories[kb.id] || []).length"
            :model-value="kbCategories(kb.id)"
            :items="kbCategoryItems(kb.id)"
            value-key="value"
            multiple
            placeholder="All categories"
            size="xs"
            class="min-w-40"
            @update:model-value="(value) => setCategories(kb.id, (value as string[]) ?? [])"
          />
        </div>
        <p class="mt-1 ps-7 text-sm text-muted">
          {{ kb.description || 'No description.' }}
        </p>
      </div>
      <UButton label="Save draft" :loading="saving" @click="emit('save')" />
    </div>
  </UCard>
</template>

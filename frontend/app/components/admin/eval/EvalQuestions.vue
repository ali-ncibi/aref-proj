<script setup lang="ts">
import type { components } from '~/types/api'

import { NO_DOCUMENT } from '~/composables/useEvalQuestionDraft'

type EvalQuestion = components['schemas']['EvalQuestionOut']

const props = defineProps<{
  questions: EvalQuestion[]
  documentItems: { label: string; value: string }[]
  editingId: string
  selectedCount: number
}>()

const editingText = defineModel<string>('editingText', { default: '' })

const emit = defineEmits<{
  'set-all': [selected: boolean]
  'start-edit': [question: EvalQuestion]
  'save-edit': [question: EvalQuestion]
  toggle: [question: EvalQuestion, selected: boolean]
  'set-expected': [question: EvalQuestion, value: string]
  'set-absent': [question: EvalQuestion, value: boolean]
  'save-reference': [question: EvalQuestion]
  'save-company': [question: EvalQuestion]
  remove: [question: EvalQuestion]
  'cancel-edit': []
}>()
</script>

<template>
  <div class="flex items-center justify-between">
    <p class="text-sm font-medium">Questions ({{ props.questions.length }})</p>
    <UButton
      color="neutral"
      variant="link"
      size="xs"
      :label="props.selectedCount === props.questions.length ? 'Deselect all' : 'Select all'"
      @click="emit('set-all', props.selectedCount !== props.questions.length)"
    />
  </div>

  <div
    v-if="!props.questions.length"
    class="rounded-lg border border-dashed p-8 text-center text-sm text-muted"
  >
    No questions in this language yet.
  </div>

  <div v-else class="space-y-2">
    <div
      v-for="(question, index) in props.questions"
      :key="question.id"
      class="flex items-start gap-3 rounded-lg border border-default p-3"
    >
      <UCheckbox
        :model-value="question.selected"
        class="mt-1"
        @update:model-value="
          (value: boolean | 'indeterminate') => emit('toggle', question, value === true)
        "
      />
      <span class="mt-0.5 text-xs text-muted">{{ index + 1 }}.</span>
      <div class="min-w-0 flex-1 space-y-1">
        <UInput
          v-if="props.editingId === question.id"
          v-model="editingText"
          size="sm"
          class="w-full"
          autofocus
          @blur="emit('save-edit', question)"
          @keyup.enter="emit('save-edit', question)"
          @keyup.esc="emit('cancel-edit')"
        />
        <button
          v-else
          type="button"
          class="w-full text-start text-sm hover:underline"
          @click="emit('start-edit', question)"
        >
          {{ question.text }}
        </button>
        <UInput
          v-model="question.company"
          size="xs"
          class="w-64"
          placeholder="Company context (optional)"
          @blur="emit('save-company', question)"
        />
        <USelect
          :model-value="question.expected_document_id || NO_DOCUMENT"
          :items="props.documentItems"
          size="xs"
          class="w-64"
          placeholder="Expected document"
          @update:model-value="
            (value) => emit('set-expected', question, String(value ?? NO_DOCUMENT))
          "
        />
        <UTextarea
          v-model="question.reference_answer"
          :rows="2"
          class="w-full"
          placeholder="Reference answer (optional, used to score correctness)"
          @blur="emit('save-reference', question)"
        />
        <UCheckbox
          :model-value="question.expect_absent"
          label="Fact absent"
          size="sm"
          @update:model-value="(value) => emit('set-absent', question, Boolean(value))"
        />
      </div>
      <div class="flex shrink-0 gap-1">
        <UButton
          icon="i-lucide-pencil"
          size="xs"
          color="neutral"
          variant="ghost"
          aria-label="Edit question"
          @click="emit('start-edit', question)"
        />
        <UButton
          icon="i-lucide-trash-2"
          size="xs"
          color="error"
          variant="ghost"
          aria-label="Delete question"
          @click="emit('remove', question)"
        />
      </div>
    </div>
  </div>
</template>

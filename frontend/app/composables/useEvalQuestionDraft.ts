import type { components } from '~/types/api'

type EvalQuestion = components['schemas']['EvalQuestionOut']

export type DocumentRow = { id: string; title: string }

// Reka Select forbids an empty string item value, so use a sentinel for "none".
export const NO_DOCUMENT = '__none__'

export interface EvalQuestionInput {
  agentId: string
  lang: 'en' | 'fr'
  text: string
  company?: string
  reference?: string
  expectedDocumentId?: string
  expectAbsent?: boolean
}

/** Shared question document cache and evaluation-question creation. */
export function useEvalQuestionDraft() {
  const api = useApi()
  const toast = useToast()

  const documents = ref<DocumentRow[]>([])
  const questionBusy = ref(false)

  const documentItems = computed(() => [
    { label: 'No expected document', value: NO_DOCUMENT },
    ...documents.value.map((doc) => ({ label: doc.title, value: doc.id })),
  ])

  async function ensureDocuments() {
    if (documents.value.length) return
    try {
      documents.value = await api<DocumentRow[]>('/admin/documents')
    } catch {
      // The admin can still create a question without an expected document.
    }
  }

  async function submitQuestion(input: EvalQuestionInput): Promise<EvalQuestion | null> {
    const text = input.text.trim()
    if (!text || !input.agentId || questionBusy.value) return null
    questionBusy.value = true
    try {
      return await api<EvalQuestion>('/admin/evaluations/questions', {
        method: 'POST',
        body: {
          agent_id: input.agentId,
          lang: input.lang,
          text,
          company: input.company?.trim() ?? '',
          reference_answer: input.reference?.trim() ?? '',
          expected_document_id:
            input.expectedDocumentId && input.expectedDocumentId !== NO_DOCUMENT
              ? input.expectedDocumentId
              : null,
          expect_absent: input.expectAbsent ?? false,
        },
      })
    } catch (error) {
      toast.add({
        title: apiErrorMessage(error, 'Could not add the evaluation question'),
        color: 'error',
      })
      return null
    } finally {
      questionBusy.value = false
    }
  }

  return { documents, questionBusy, documentItems, ensureDocuments, submitQuestion }
}

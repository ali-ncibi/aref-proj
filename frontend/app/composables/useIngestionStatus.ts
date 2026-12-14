import type { components } from '~/types/api'

type DocumentOut = components['schemas']['DocumentOut']

export function useIngestionStatus() {
  const api = useApi()
  const pollMs = useRuntimeConfig().public.ingestPollInterval
  const documents = ref<DocumentOut[]>([])
  const loading = ref(false)
  let timer: ReturnType<typeof setTimeout> | null = null
  let stopped = false

  const pending = computed(() => documents.value.some((doc) => doc.status === 'pending'))

  async function refresh() {
    loading.value = true
    try {
      documents.value = await api<DocumentOut[]>('/admin/documents')
    } finally {
      loading.value = false
    }
  }

  function schedule() {
    if (timer) clearTimeout(timer)
    if (stopped) return
    timer = setTimeout(async () => {
      if (pending.value) await refresh()
      schedule()
    }, pollMs)
  }

  function start() {
    stopped = false
    void refresh()
    schedule()
  }

  function stop() {
    stopped = true
    if (timer) clearTimeout(timer)
    timer = null
  }

  return { documents, pending, loading, refresh, start, stop }
}

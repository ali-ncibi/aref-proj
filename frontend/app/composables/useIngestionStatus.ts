import type { components } from '~/types/api'

type DocumentOut = components['schemas']['DocumentOut']

export function useIngestionStatus() {
  const api = useApi()
  const pollMs = useRuntimeConfig().public.ingestPollInterval
  const documents = ref<DocumentOut[]>([])
  const loading = ref(false)
  let timer: ReturnType<typeof setTimeout> | null = null
  let started = false
  let stopped = true

  const pending = computed(() => documents.value.some((doc) => doc.status === 'pending'))

  function clearTimer() {
    if (timer) clearTimeout(timer)
    timer = null
  }

  function schedule() {
    clearTimer()
    if (stopped || !started || !pending.value) return
    timer = setTimeout(async () => {
      timer = null
      if (stopped) return
      try {
        await refresh()
      } catch {
        if (!stopped) schedule()
      }
    }, pollMs)
  }

  async function refresh() {
    loading.value = true
    try {
      documents.value = await api<DocumentOut[]>('/admin/knowledge/documents')
    } finally {
      loading.value = false
      if (!stopped) schedule()
    }
  }

  function start() {
    stopped = false
    started = true
    void refresh().catch(() => {
    })
  }

  function stop() {
    started = false
    stopped = true
    clearTimer()
  }

  return { documents, pending, loading, refresh, start, stop }
}

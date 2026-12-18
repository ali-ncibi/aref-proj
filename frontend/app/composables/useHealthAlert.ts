import type { components } from '~/types/api'

type Health = components['schemas']['HealthReport']

const HEALTH_KEY = 'admin-health'
const API_DOWN_KEY = 'admin-health-api-down'
const LOADING_KEY = 'admin-health-loading'
const FAILED_KEY = 'admin-health-failed'
const LAST_KEY = 'admin-health-last'

// One timer is shared by the admin layout sidebar badge and the Health page.
let timer: ReturnType<typeof setInterval> | null = null
let watchers = 0
let runner: (() => Promise<void>) | null = null

/**
 * Shared health polling and alerts.
 * Layout and Health page read the same state; only one timer runs.
 */
export function useHealthAlert() {
  const api = useApi()
  const toast = useToast()
  // Two missed heartbeats say that the worker stopped.
  const alertMs = useRuntimeConfig().public.workerHealthInterval * 2000
  const health = useState<Health | null>(HEALTH_KEY, () => null)
  const apiDown = useState<boolean>(API_DOWN_KEY, () => false)
  const loading = useState<boolean>(LOADING_KEY, () => true)
  const failed = useState<boolean>(FAILED_KEY, () => false)
  const last = useState<string>(LAST_KEY, () => '')

  const down = computed(() =>
    (health.value?.checks ?? []).filter((check) => !check.ok).map((check) => check.name),
  )
  const degraded = computed(() => apiDown.value || down.value.length > 0)

  async function refresh(quiet = false) {
    if (!quiet) loading.value = true
    try {
      health.value = await api<Health>('/admin/health')
      apiDown.value = false
      failed.value = false
    } catch {
      health.value = null
      apiDown.value = true
      failed.value = true
    } finally {
      loading.value = false
    }

    const key = apiDown.value ? 'api' : down.value.join(',')
    if (key !== last.value) {
      if (apiDown.value) {
        toast.add({
          title: 'The API does not answer.',
          description: 'The admin pages cannot load data. Check that the API runs.',
          color: 'error',
          icon: 'i-lucide-triangle-alert',
        })
      } else if (key) {
        toast.add({
          title: 'Some parts do not answer.',
          description: `Down: ${down.value.join(', ')}. Open Health for details.`,
          color: 'error',
          icon: 'i-lucide-triangle-alert',
        })
      } else if (last.value) {
        toast.add({
          title: 'All parts answer again.',
          color: 'success',
          icon: 'i-lucide-circle-check',
        })
      }
      last.value = key
    }
  }

  function start() {
    watchers += 1
    if (watchers > 1) return
    runner = async () => {
      await refresh(true)
    }
    void runner()
    timer = setInterval(() => void runner?.(), alertMs)
  }

  function stop() {
    watchers = Math.max(0, watchers - 1)
    if (watchers > 0) return
    if (timer) clearInterval(timer)
    timer = null
    runner = null
  }

  onMounted(start)
  onUnmounted(stop)

  return { health, loading, failed, down, degraded, refresh }
}

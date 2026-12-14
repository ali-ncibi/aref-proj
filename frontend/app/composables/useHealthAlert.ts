import type { components } from '~/types/api'

type Health = components['schemas']['AdminHealthOut']

/**
 * Polls the health endpoint and warns when a part stops answering.
 * The toast fires only on a change, so a long outage does not repeat it.
 */
export function useHealthAlert() {
  const api = useApi()
  const toast = useToast()
  // Two missed heartbeats say that the worker stopped.
  const alertMs = useRuntimeConfig().public.workerHealthInterval * 2000
  const health = ref<Health | null>(null)
  const apiDown = ref(false)
  const down = computed(() =>
    (health.value?.checks ?? []).filter((check) => !check.ok).map((check) => check.name),
  )
  const degraded = computed(() => apiDown.value || down.value.length > 0)

  let timer: ReturnType<typeof setInterval> | null = null
  let last = ''

  async function check() {
    try {
      health.value = await api<Health>('/admin/health')
      apiDown.value = false
    } catch {
      health.value = null
      apiDown.value = true
    }

    const key = apiDown.value ? 'api' : down.value.join(',')
    if (key !== last) {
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
      } else if (last) {
        toast.add({
          title: 'All parts answer again.',
          color: 'success',
          icon: 'i-lucide-circle-check',
        })
      }
      last = key
    }
  }

  onMounted(() => {
    void check()
    timer = setInterval(check, alertMs)
  })

  onUnmounted(() => {
    if (timer) clearInterval(timer)
    timer = null
  })

  return { health, down, degraded }
}

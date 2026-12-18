import type { Ref } from 'vue'

interface PagedResponse<T> {
  items?: T[] | null
  total?: number | null
}

/**
 * Shared paginated list loader with one filter object and stale-reply guard.
 * Filters with value "all" or an empty value are not sent to the API.
 */
export function usePagedList<T>(options: {
  endpoint: string
  filters: Record<string, string>
  pageSize?: number
}) {
  const api = useApi()
  const pageSize = options.pageSize ?? useRuntimeConfig().public.pageSize
  const items = ref<T[]>([]) as Ref<T[]>
  const total = ref(0)
  const loading = ref(true)
  const loadingMore = ref(false)
  let loadToken = 0

  async function load(reset = true) {
    const token = ++loadToken
    if (reset) loading.value = true
    else loadingMore.value = true
    try {
      const params = new URLSearchParams({
        limit: String(pageSize),
        offset: String(reset ? 0 : items.value.length),
      })
      for (const [key, value] of Object.entries(options.filters)) {
        if (value && value !== 'all') params.set(key, value)
      }
      const page = await api<PagedResponse<T>>(`${options.endpoint}?${params}`)
      if (token !== loadToken) return
      const rows = page.items ?? []
      items.value = reset ? rows : [...items.value, ...rows]
      total.value = page.total ?? 0
    } finally {
      if (token === loadToken) {
        loading.value = false
        loadingMore.value = false
      }
    }
  }

  function loadMore() {
    return load(false)
  }

  return { items, total, loading, loadingMore, load, loadMore }
}

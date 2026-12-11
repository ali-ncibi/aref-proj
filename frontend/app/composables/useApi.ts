export function useApi() {
  const router = useRouter()

  return $fetch.create({
    baseURL: '/api',
    credentials: 'include',
    async onResponseError({ response }) {
      if (response.status !== 401) return
      // The session is gone: drop the hint so the next load skips /me,
      // and clear the cached user so no stale name stays on screen.
      clearSessionHint()
      useState<unknown | null>('session-me', () => null).value = null
      useState<boolean>('session-loaded', () => false).value = false
      const current = router.currentRoute.value
      if (current.path === '/login') return
      const query = current.fullPath !== '/' ? { next: current.fullPath } : {}
      // A failed navigation must not replace the original request error.
      await router.replace({ path: '/login', query }).catch(() => {})
    },
  })
}

export default defineNuxtRouteMiddleware(async (to) => {
  const path = to.path.replace(/\/+$/, '') || '/'
  if (path === '/login' || path.startsWith('/auth/')) return

  const { ensureLoaded, user, authIssue } = useSession()

  if (!hasSessionHint()) {
    return navigateTo({
      path: '/login',
      query: to.fullPath !== '/' ? { next: to.fullPath } : {},
    })
  }

  await ensureLoaded()
  if (authIssue.value) return
  if (!user.value) {
    clearSessionHint()
    return navigateTo({
      path: '/login',
      query: to.fullPath !== '/' ? { next: to.fullPath } : {},
    })
  }
})

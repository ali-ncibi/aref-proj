export default defineNuxtRouteMiddleware(async (to) => {
  // A static host can add a trailing slash (e.g. /login/), so trim it here.
  const path = to.path.replace(/\/+$/, '') || '/'
  if (path === '/login' || path.startsWith('/auth/')) return

  const { ensureLoaded, user, authIssue } = useSession()

  // Do not call /me when the browser has no session hint: a signed-out
  // visitor would get a 401 in the console and an error during app init.
  if (!hasSessionHint()) {
    return navigateTo({
      path: '/login',
      query: to.fullPath !== '/' ? { next: to.fullPath } : {},
    })
  }

  await ensureLoaded()
  // A 401 is handled by useApi; a transient failure must not sign the user out.
  if (authIssue.value) return
  if (!user.value) {
    clearSessionHint()
    return navigateTo({
      path: '/login',
      query: to.fullPath !== '/' ? { next: to.fullPath } : {},
    })
  }
})

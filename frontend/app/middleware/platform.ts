export default defineNuxtRouteMiddleware(async () => {
  if (!hasSessionHint()) return navigateTo('/login')
  const { ensureLoaded, isPlatformAdmin, authIssue } = useSession()
  await ensureLoaded()
  // A 401 redirects to sign-in; a transient session error must not bounce the user.
  if (authIssue.value) return
  // A tenant admin must not reach the console of every tenant.
  if (!isPlatformAdmin.value) return navigateTo('/admin')
})

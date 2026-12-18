export default defineNuxtRouteMiddleware(async () => {
  if (!hasSessionHint()) return navigateTo('/login')
  const { ensureLoaded, isPlatformAdmin, authIssue } = useSession()
  await ensureLoaded()
  if (authIssue.value) return
  if (!isPlatformAdmin.value) return navigateTo('/admin')
})

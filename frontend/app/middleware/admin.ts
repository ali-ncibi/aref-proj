export default defineNuxtRouteMiddleware(async () => {
  if (!hasSessionHint()) return navigateTo('/login')
  const { ensureLoaded, isAdmin, isPlatformAdmin, authIssue } = useSession()
  await ensureLoaded()
  if (authIssue.value) return
  if (!isAdmin.value && !isPlatformAdmin.value) return navigateTo('/chat')
})

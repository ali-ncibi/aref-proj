export default defineNuxtRouteMiddleware(async () => {
  if (!hasSessionHint()) return navigateTo('/login')
  const { ensureLoaded, isPlatformAdmin } = useSession()
  await ensureLoaded()
  // A tenant admin must not reach the console of every tenant.
  if (!isPlatformAdmin.value) return navigateTo('/admin')
})

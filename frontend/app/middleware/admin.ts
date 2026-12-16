export default defineNuxtRouteMiddleware(async () => {
  if (!hasSessionHint()) return navigateTo('/login')
  const { ensureLoaded, isAdmin, isPlatformAdmin } = useSession()
  await ensureLoaded()
  // A platform admin needs the health page, which lives under /admin.
  if (!isAdmin.value && !isPlatformAdmin.value) return navigateTo('/chat')
})

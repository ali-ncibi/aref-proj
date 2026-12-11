export default defineNuxtRouteMiddleware(async () => {
  if (!hasSessionHint()) return navigateTo('/login')
  const { ensureLoaded, isAdmin } = useSession()
  await ensureLoaded()
  if (!isAdmin.value) return navigateTo('/chat')
})

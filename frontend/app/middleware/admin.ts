export default defineNuxtRouteMiddleware(async () => {
  if (!hasSessionHint()) return navigateTo('/login')
  const { ensureLoaded, isAdmin, isPlatformAdmin, authIssue } = useSession()
  await ensureLoaded()
  // A 401 redirects to sign-in; a transient session error must not bounce the user.
  if (authIssue.value) return
  // A platform admin needs the health page, which lives under /admin.
  if (!isAdmin.value && !isPlatformAdmin.value) return navigateTo('/chat')
})

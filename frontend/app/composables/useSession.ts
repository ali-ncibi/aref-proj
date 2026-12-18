import type { components } from '~/types/api'

type Me = components['schemas']['MeOut']

export function useSession() {
  const api = useApi()
  const { me, loaded, issue, clearSession } = useAuthState()

  const user = computed(() => me.value?.user ?? null)
  const grants = computed(() => me.value?.grants ?? [])
  const isAdmin = computed(() => user.value?.role === 'admin')
  const tenant = computed(() => me.value?.tenant ?? null)
  const isPlatformAdmin = computed(() => me.value?.is_platform_admin === true)

  async function ensureLoaded(force = false) {
    if (loaded.value && !force) return me.value
    issue.value = ''
    try {
      me.value = await api<Me>('/me')
      loaded.value = true
    } catch {
      if (issue.value !== ('unauthorized' as AuthIssue)) issue.value = 'transient'
      if (!me.value) loaded.value = false
    }
    return me.value
  }

  async function login(email: string, password: string) {
    const result = await api<Me>('/auth/login', {
      method: 'POST',
      body: { email, password },
    })
    me.value = result
    loaded.value = true
    issue.value = ''
    return result
  }

  async function logout() {
    try {
      await api('/auth/logout', { method: 'POST' })
    } finally {
      clearSession()
      issue.value = ''
      await navigateTo('/login')
    }
  }

  return {
    me,
    user,
    grants,
    tenant,
    isAdmin,
    isPlatformAdmin,
    loaded,
    authIssue: issue,
    ensureLoaded,
    login,
    logout,
  }
}

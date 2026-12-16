import type { components } from '~/types/api'

export interface SessionTenant {
  id: string
  slug: string
  name: string
}

// The tenant and the platform flag come with /me. They are declared here as
// well, so the page compiles before the generated API types catch up.
type Me = components['schemas']['MeOut'] & {
  tenant?: SessionTenant | null
  is_platform_admin?: boolean
}

export function useSession() {
  const api = useApi()
  const me = useState<Me | null>('session-me', () => null)
  const loaded = useState<boolean>('session-loaded', () => false)

  const user = computed(() => me.value?.user ?? null)
  const grants = computed(() => me.value?.grants ?? [])
  const isAdmin = computed(() => user.value?.role === 'admin')
  const tenant = computed<SessionTenant | null>(() => me.value?.tenant ?? null)
  const isPlatformAdmin = computed(() => me.value?.is_platform_admin === true)

  async function ensureLoaded(force = false) {
    if (loaded.value && !force) return me.value
    try {
      me.value = await api<Me>('/me')
    } catch {
      me.value = null
    }
    loaded.value = true
    return me.value
  }

  async function login(email: string, password: string) {
    me.value = await api<Me>('/auth/login', {
      method: 'POST',
      body: { email, password },
    })
    loaded.value = true
    return me.value
  }

  async function logout() {
    try {
      await api('/auth/logout', { method: 'POST' })
    } finally {
      me.value = null
      loaded.value = false
      clearSessionHint()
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
    ensureLoaded,
    login,
    logout,
  }
}

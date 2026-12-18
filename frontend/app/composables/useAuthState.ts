import type { components } from '~/types/api'

export type Me = components['schemas']['MeOut']
export type AuthIssue = '' | 'unauthorized' | 'transient'

export const SESSION_ME_KEY = 'session-me'
export const SESSION_LOADED_KEY = 'session-loaded'
export const SESSION_ISSUE_KEY = 'session-issue'

/** Own the session state and the shared 401 redirect behavior. */
export function useAuthState() {
  const me = useState<Me | null>(SESSION_ME_KEY, () => null)
  const loaded = useState<boolean>(SESSION_LOADED_KEY, () => false)
  const issue = useState<AuthIssue>(SESSION_ISSUE_KEY, () => '')

  function clearSession() {
    clearSessionHint()
    me.value = null
    loaded.value = false
  }

  return { me, loaded, issue, clearSession }
}

/** Clear the session and send the browser to sign-in, once. */
export async function handleUnauthorized(router: ReturnType<typeof useRouter>) {
  const { clearSession, issue } = useAuthState()
  clearSession()
  issue.value = 'unauthorized'
  const current = router.currentRoute.value
  if (current.path === '/login') return
  const query = current.fullPath !== '/' ? { next: current.fullPath } : {}
  // A failed navigation must not replace the original request error.
  await router.replace({ path: '/login', query }).catch(() => {})
}

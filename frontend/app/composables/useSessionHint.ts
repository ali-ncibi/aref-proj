const NAME = 'aref_signed_in'

/**
 * True when the API set the readable sign-in hint cookie.
 * Read the browser cookie directly: the Nuxt cookie ref stays stale after
 * a login response sets a cookie, and that caused a redirect back to login.
 */
export function hasSessionHint(): boolean {
  if (!import.meta.client) return false
  return document.cookie
    .split(';')
    .some((part) => part.trim().startsWith(`${NAME}=`))
}

export function clearSessionHint(): void {
  if (!import.meta.client) return
  document.cookie = `${NAME}=; Max-Age=0; Path=/; SameSite=Lax`
}

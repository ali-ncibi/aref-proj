let cookieName = ''

/** SIGNED_IN_COOKIE from the root .env; the session-hint plugin sets it at app start. */
export function setSessionHintName(name: string): void {
  cookieName = name
}

function name(): string {
  if (!cookieName) {
    throw new Error('The sign-in cookie name is not set. The session-hint plugin must run first.')
  }
  return cookieName
}

/**
 * True when the API set the readable sign-in hint cookie.
 * Read the browser cookie directly: the Nuxt cookie ref stays stale after
 * a login response sets a cookie, and that caused a redirect back to login.
 */
export function hasSessionHint(): boolean {
  if (!import.meta.client) return false
  return document.cookie
    .split(';')
    .some((part) => part.trim().startsWith(`${name()}=`))
}

export function clearSessionHint(): void {
  if (!import.meta.client) return
  document.cookie = `${name()}=; Max-Age=0; Path=/; SameSite=Lax`
}

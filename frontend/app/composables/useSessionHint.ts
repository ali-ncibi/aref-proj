let cookieName = ''

export function setSessionHintName(name: string): void {
  cookieName = name
}

function name(): string {
  if (!cookieName) {
    throw new Error('The sign-in cookie name is not set. The session-hint plugin must run first.')
  }
  return cookieName
}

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

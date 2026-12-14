/**
 * Keep the sign-in cookie name from the root .env for the hint helpers.
 * It runs at app start, before any route or request, so the helpers never
 * need a Nuxt context or each other.
 */
export default defineNuxtPlugin(() => {
  setSessionHintName(useRuntimeConfig().public.signedInCookie)
})

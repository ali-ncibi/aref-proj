export default defineNuxtPlugin(() => {
  setSessionHintName(useRuntimeConfig().public.signedInCookie)
})

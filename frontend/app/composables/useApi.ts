export function useApi() {
  const router = useRouter()

  return $fetch.create({
    baseURL: '/api',
    credentials: 'include',
    async onResponseError({ response }) {
      if (response.status !== 401) return
      await handleUnauthorized(router)
    },
  })
}

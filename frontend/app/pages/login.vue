<script setup lang="ts">
definePageMeta({ layout: false })

const { login } = useSession()
const route = useRoute()
const email = ref('')
const password = ref('')
const error = ref('')
const busy = ref(false)

async function submit() {
  error.value = ''
  busy.value = true
  try {
    await login(email.value.trim(), password.value)
    // Only follow an internal path from the `next` query.
    const next = String(route.query.next ?? '')
    await navigateTo(next.startsWith('/') && !next.startsWith('//') ? next : '/chat')
  } catch (err: unknown) {
    const detail = (err as { data?: { detail?: unknown } }).data?.detail
    error.value =
      (typeof detail === 'string' ? detail : (detail as { message?: string } | undefined)?.message) ||
      'Sign-in failed. Check your email and password.'
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="flex min-h-svh items-center justify-center bg-muted/30 p-6">
    <UColorModeButton class="fixed end-4 top-4" size="sm" />
    <UCard class="w-full max-w-sm">
      <template #header>
        <div class="flex items-center gap-2">
          <img src="/aref-icon.svg" alt="" class="size-6 shrink-0" />
          <h1 class="text-lg font-semibold">Sign in to Aref</h1>
        </div>
      </template>

      <form class="flex flex-col gap-4" @submit.prevent="submit">
        <UFormField label="Email" name="email">
          <UInput v-model="email" type="email" autocomplete="username" required class="w-full" />
        </UFormField>
        <UFormField label="Password" name="password">
          <UInput
            v-model="password"
            type="password"
            autocomplete="current-password"
            required
            class="w-full"
          />
        </UFormField>

        <UAlert
          v-if="error"
          color="error"
          variant="soft"
          icon="i-lucide-triangle-alert"
          :description="error"
        />

        <UButton type="submit" :loading="busy" label="Sign in" block />
      </form>

      <template #footer>
        <UButton
          to="/api/auth/oidc/login"
          external
          icon="i-lucide-building-2"
          label="Sign in with company SSO"
          color="neutral"
          variant="ghost"
          block
        />
      </template>
    </UCard>
  </div>
</template>

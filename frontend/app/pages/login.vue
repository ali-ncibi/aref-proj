<script setup lang="ts">
definePageMeta({ layout: false })

const { login } = useSession()
const route = useRoute()
const email = ref('')
const password = ref('')
const error = ref('')
const busy = ref(false)
// A company that uses SSO is known from the link, or from the answer to the sign-in.
const ssoTenant = ref(String(route.query.tenant ?? ''))
const ssoHref = computed(() =>
  ssoTenant.value ? `/api/auth/oidc/login?tenant=${encodeURIComponent(ssoTenant.value)}` : '',
)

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
    const code = (detail as { code?: string } | undefined)?.code
    if (code === 'sso_required' || code === 'use_sso') {
      const found = detail as { tenant?: string; slug?: string }
      ssoTenant.value = String(found.tenant ?? found.slug ?? ssoTenant.value)
      error.value = 'This company signs in with its own provider. Use the button below.'
    } else {
      error.value =
        (typeof detail === 'string' ? detail : (detail as { message?: string } | undefined)?.message) ||
        'Sign-in failed. Check your email and password.'
    }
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
        <div class="space-y-2">
          <UButton
            v-if="ssoHref"
            :to="ssoHref"
            external
            icon="i-lucide-building-2"
            label="Continue with company sign-in"
            color="neutral"
            variant="ghost"
            block
          />
          <p class="text-center text-xs text-muted">
            Use your work email. A company with single sign-on continues with its own provider.
          </p>
        </div>
      </template>
    </UCard>
  </div>
</template>

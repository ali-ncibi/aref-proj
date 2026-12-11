<script setup lang="ts">
definePageMeta({ layout: false })

const { ensureLoaded } = useSession()

onMounted(async () => {
  // The API sets the session cookie before it redirects here.
  await ensureLoaded(true)
  await navigateTo('/chat')
})
</script>

<template>
  <div class="flex h-svh items-center justify-center">
    <UIcon name="i-lucide-loader-circle" class="size-6 animate-spin text-muted" />
  </div>
</template>

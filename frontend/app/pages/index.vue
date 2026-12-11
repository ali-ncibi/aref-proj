<script setup lang="ts">
definePageMeta({ layout: false })

onMounted(() => navigateTo('/chat'))
</script>

<template>
  <div class="flex h-svh items-center justify-center">
    <UIcon name="i-lucide-loader-circle" class="size-6 animate-spin text-muted" />
  </div>
</template>

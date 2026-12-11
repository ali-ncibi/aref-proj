<script setup lang="ts">
import type { components } from '~/types/api'

type ConversationOut = components['schemas']['ConversationOut']

const api = useApi()
const route = useRoute()
const { user, isAdmin, logout } = useSession()
const conversations = ref<ConversationOut[]>([])
const collapsed = ref(false)

async function load() {
  try {
    conversations.value = await api<ConversationOut[]>('/conversations')
  } catch {
    conversations.value = []
  }
}

onMounted(load)
watch(() => route.fullPath, load)
</script>

<template>
  <UDashboardGroup>
    <UDashboardSidebar
      v-model:collapsed="collapsed"
      collapsible
      resizable
      :default-open="true"
      :ui="{ overlay: 'top-16!', content: 'top-16!' }"
    >
      <template #header>
        <div
          class="flex w-full items-center"
          :class="collapsed ? 'justify-center' : 'justify-between gap-2'"
        >
          <NuxtLink v-if="!collapsed" to="/chat" class="flex items-center px-2 py-1">
            <img src="/aref-logo.svg" alt="Aref" class="h-7 w-auto" />
          </NuxtLink>
          <NuxtLink v-else to="/chat" aria-label="Aref" class="flex items-center px-1 py-1">
            <img src="/aref-icon.svg" alt="Aref" class="size-7 shrink-0" />
          </NuxtLink>
        </div>
      </template>

      <div v-if="!collapsed" class="flex flex-col gap-1 px-1">
        <UButton
          to="/chat"
          icon="i-lucide-plus"
          label="New conversation"
          color="neutral"
          variant="soft"
          block
          class="justify-start"
        />

        <p class="mt-3 px-2 text-xs font-medium uppercase text-muted">Conversations</p>
        <p v-if="!conversations.length" class="px-2 py-1 text-xs text-muted">
          No conversations yet.
        </p>
        <UButton
          v-for="conversation in conversations"
          :key="conversation.id"
          :to="`/chat/${conversation.id}`"
          :label="conversation.title"
          :color="route.path === `/chat/${conversation.id}` ? 'primary' : 'neutral'"
          :variant="route.path === `/chat/${conversation.id}` ? 'soft' : 'ghost'"
          block
          class="justify-start truncate"
        />
      </div>

      <template #footer>
        <div v-if="!collapsed" class="flex min-w-0 flex-col gap-2 px-1">
          <UButton
            v-if="isAdmin"
            to="/admin"
            icon="i-lucide-shield"
            label="Admin"
            color="neutral"
            variant="ghost"
            block
            class="min-w-0 justify-start"
          />
          <div class="flex min-w-0 items-center justify-between gap-2 px-2">
            <span class="min-w-0 flex-1 truncate text-xs text-muted">{{ user?.email }}</span>
            <UButton
              icon="i-lucide-log-out"
              color="neutral"
              variant="ghost"
              size="xs"
              class="shrink-0"
              aria-label="Sign out"
              @click="logout"
            />
          </div>
        </div>
      </template>
    </UDashboardSidebar>

    <slot />
  </UDashboardGroup>
</template>

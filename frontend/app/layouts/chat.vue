<script setup lang="ts">
import type { components } from '~/types/api'

type ConversationOut = components['schemas']['ConversationOut']

const api = useApi()
const route = useRoute()
const { user, isAdmin, logout } = useSession()
const conversations = ref<ConversationOut[]>([])
const collapsed = ref(false)
const search = ref('')
const busy = ref(false)

const renameOpen = ref(false)
const deleteOpen = ref(false)
const target = ref<ConversationOut | null>(null)
const renameTitle = ref('')

async function load() {
  try {
    conversations.value = await api<ConversationOut[]>('/conversations')
  } catch {
    conversations.value = []
  }
}

onMounted(load)
watch(() => route.fullPath, load)

function startOfDay(date: Date) {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime()
}

const DAY = 24 * 60 * 60 * 1000

const groups = computed(() => {
  const query = search.value.trim().toLowerCase()
  const rows = conversations.value.filter(
    (conversation) => !query || conversation.title.toLowerCase().includes(query),
  )
  const today = startOfDay(new Date())
  const buckets: { label: string; items: ConversationOut[] }[] = [
    { label: 'Today', items: [] },
    { label: 'Yesterday', items: [] },
    { label: 'Previous 7 days', items: [] },
    { label: 'Older', items: [] },
  ]
  for (const conversation of rows) {
    const day = startOfDay(new Date(conversation.updated_at))
    if (day >= today) buckets[0]!.items.push(conversation)
    else if (day >= today - DAY) buckets[1]!.items.push(conversation)
    else if (day >= today - 6 * DAY) buckets[2]!.items.push(conversation)
    else buckets[3]!.items.push(conversation)
  }
  return buckets.filter((bucket) => bucket.items.length > 0)
})

function menuFor(conversation: ConversationOut) {
  return [
    [
      { label: 'Rename', icon: 'i-lucide-pencil', onSelect: () => startRename(conversation) },
      {
        label: 'Delete',
        icon: 'i-lucide-trash-2',
        color: 'error' as const,
        onSelect: () => startDelete(conversation),
      },
    ],
  ]
}

function startRename(conversation: ConversationOut) {
  target.value = conversation
  renameTitle.value = conversation.title
  renameOpen.value = true
}

async function rename() {
  const title = renameTitle.value.trim()
  if (!target.value || !title || busy.value) return
  busy.value = true
  try {
    await api(`/conversations/${target.value.id}`, {
      method: 'PATCH',
      body: { title },
    })
    renameOpen.value = false
    await load()
  } finally {
    busy.value = false
  }
}

function startDelete(conversation: ConversationOut) {
  target.value = conversation
  deleteOpen.value = true
}

async function remove() {
  if (!target.value || busy.value) return
  busy.value = true
  try {
    const id = target.value.id
    await api(`/conversations/${id}`, { method: 'DELETE' })
    deleteOpen.value = false
    target.value = null
    if (route.path === `/chat/${id}`) await navigateTo('/chat')
    await load()
  } finally {
    busy.value = false
  }
}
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

        <UInput
          v-model="search"
          icon="i-lucide-search"
          placeholder="Search"
          size="sm"
          class="mt-2"
        />

        <div v-if="!conversations.length" class="px-2 py-1 text-xs text-muted">
          No conversations yet.
        </div>
        <div
          v-else-if="!groups.length"
          class="px-2 py-1 text-xs text-muted"
        >
          No conversation matches "{{ search }}".
        </div>

        <div v-for="group in groups" :key="group.label" class="flex flex-col gap-0.5">
          <p class="mt-3 px-2 text-xs font-medium uppercase text-muted">{{ group.label }}</p>
          <div
            v-for="conversation in group.items"
            :key="conversation.id"
            class="flex items-center gap-1"
          >
            <UButton
              :to="`/chat/${conversation.id}`"
              :label="conversation.title"
              :color="route.path === `/chat/${conversation.id}` ? 'primary' : 'neutral'"
              :variant="route.path === `/chat/${conversation.id}` ? 'soft' : 'ghost'"
              block
              class="min-w-0 flex-1 justify-start truncate"
            />
            <UDropdownMenu :items="menuFor(conversation)" size="sm">
              <UButton
                icon="i-lucide-ellipsis"
                color="neutral"
                variant="ghost"
                size="xs"
                class="shrink-0"
                :aria-label="`Actions for ${conversation.title}`"
              />
            </UDropdownMenu>
          </div>
        </div>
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

  <UModal v-model:open="renameOpen" title="Rename conversation">
    <template #body>
      <UInput v-model="renameTitle" class="w-full" autofocus @keydown.enter="rename" />
    </template>
    <template #footer>
      <div class="flex w-full justify-end gap-2">
        <UButton label="Cancel" color="neutral" variant="ghost" @click="renameOpen = false" />
        <UButton
          label="Save"
          :loading="busy"
          :disabled="!renameTitle.trim()"
          @click="rename"
        />
      </div>
    </template>
  </UModal>

  <UModal v-model:open="deleteOpen" title="Delete conversation">
    <template #body>
      <p class="text-sm text-muted">
        Delete "{{ target?.title }}"? This removes the messages and cannot be undone.
      </p>
    </template>
    <template #footer>
      <div class="flex w-full justify-end gap-2">
        <UButton label="Cancel" color="neutral" variant="ghost" @click="deleteOpen = false" />
        <UButton label="Delete" color="error" :loading="busy" @click="remove" />
      </div>
    </template>
  </UModal>
</template>

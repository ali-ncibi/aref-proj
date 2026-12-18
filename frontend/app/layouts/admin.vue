<script setup lang="ts">
const route = useRoute()
const { user, tenant, isPlatformAdmin, logout } = useSession()

// The health page belongs to the platform console, so only a platform admin
// polls it. A tenant admin would get a refusal and a false alarm.
const { down, degraded } = isPlatformAdmin.value
  ? useHealthAlert()
  : { down: ref<string[]>([]), degraded: ref(false) }

const tenantLinks = [
  { label: 'Overview', to: '/admin', icon: 'i-lucide-layout-dashboard' },
  { label: 'Knowledge', to: '/admin/knowledge', icon: 'i-lucide-book-open' },
  { label: 'Connectors', to: '/admin/connectors', icon: 'i-lucide-cloud' },
  { label: 'Agents', to: '/admin/agents', icon: 'i-lucide-bot' },
  { label: 'Conversations', to: '/admin/conversations', icon: 'i-lucide-message-square' },
  { label: 'Evaluation', to: '/admin/evaluations', icon: 'i-lucide-clipboard-check' },
  { label: 'Audit log', to: '/admin/audit', icon: 'i-lucide-scroll-text' },
  { label: 'Tools & MCP', to: '/admin/tools', icon: 'i-lucide-wrench' },
  { label: 'Users', to: '/admin/users', icon: 'i-lucide-users' },
  { label: 'Organization', to: '/admin/organization', icon: 'i-lucide-building-2' },
  { label: 'Providers', to: '/admin/providers', icon: 'i-lucide-plug' },
]

const platformLinks = [
  { label: 'Tenants', to: '/platform', icon: 'i-lucide-building-2' },
  { label: 'Health', to: '/admin/health', icon: 'i-lucide-heart-pulse' },
]

const links = computed<{ label: string; to: string; icon: string }[]>(() =>
  isPlatformAdmin.value ? platformLinks : tenantLinks,
)
const scopeName = computed(() =>
  isPlatformAdmin.value ? 'Platform' : (tenant.value?.name ?? ''),
)

const collapsed = ref(false)

function isActive(to: string) {
  // A static host can add a trailing slash, so compare without it.
  const path = route.path.replace(/\/+$/, '') || '/'
  return to === '/admin' ? path === '/admin' : path.startsWith(to)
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
          <NuxtLink v-if="!collapsed" to="/admin" class="flex items-center px-2 py-1">
            <img src="/aref-logo.svg" alt="Aref admin" class="h-7 w-auto" />
          </NuxtLink>
          <NuxtLink v-else to="/admin" aria-label="Aref admin" class="flex items-center px-1 py-1">
            <img src="/aref-icon.svg" alt="Aref admin" class="size-7 shrink-0" />
          </NuxtLink>
        </div>
      </template>

      <div class="flex flex-col gap-1 px-1">
        <p
          v-if="!collapsed && scopeName"
          class="truncate px-3 pb-1 text-xs font-medium text-muted"
          :title="scopeName"
        >
          {{ scopeName }}
        </p>
        <div v-for="link in links" :key="link.to" class="relative">
          <UButton
            :to="link.to"
            :icon="link.icon"
            :label="collapsed ? undefined : link.label"
            :aria-label="link.to === '/admin/health' && degraded ? 'Health, some checks fail' : link.label"
            :color="isActive(link.to) ? 'primary' : 'neutral'"
            :variant="isActive(link.to) ? 'soft' : 'ghost'"
            block
            :class="collapsed ? 'justify-center' : 'justify-start'"
          />
          <span
            v-if="link.to === '/admin/health' && degraded"
            aria-hidden="true"
            class="pointer-events-none absolute size-2 rounded-full bg-error"
            :class="collapsed ? 'end-2 top-2' : 'end-2 top-1/2 -translate-y-1/2'"
            :title="`Down: ${down.join(', ')}`"
          />
        </div>
      </div>

      <template #footer>
        <div class="flex min-w-0 flex-col gap-2 px-1">
          <UButton
            to="/chat"
            icon="i-lucide-messages-square"
            :label="collapsed ? undefined : 'Back to chat'"
            aria-label="Back to chat"
            color="neutral"
            variant="ghost"
            block
            :class="[collapsed ? 'justify-center' : 'justify-start', 'min-w-0']"
          />
          <div
            class="flex min-w-0 items-center gap-2 px-2"
            :class="collapsed ? 'justify-center' : 'justify-between'"
          >
            <span v-if="!collapsed" class="min-w-0 flex-1 truncate text-xs text-muted">
              {{ user?.email }}
            </span>
            <UButton
              icon="i-lucide-log-out"
              class="shrink-0"
              color="neutral"
              variant="ghost"
              size="xs"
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

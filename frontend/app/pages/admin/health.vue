<script setup lang="ts">
import type { components } from '~/types/api'

type Health = components['schemas']['AdminHealthOut']

definePageMeta({ middleware: 'admin', layout: 'admin' })

const api = useApi()

// The worker writes its heartbeat this often, so a faster refresh shows nothing new.
const REFRESH_MS = useRuntimeConfig().public.workerHealthInterval * 1000

const health = ref<Health | null>(null)
const loading = ref(true)
const failed = ref(false)
let timer: ReturnType<typeof setInterval> | null = null

// A quiet refresh keeps the page still; the button shows its own spinner.
async function load(quiet = false) {
  if (!quiet) loading.value = true
  try {
    health.value = await api<Health>('/admin/health')
    failed.value = false
  } catch {
    health.value = null
    failed.value = true
  } finally {
    if (!quiet) loading.value = false
  }
}

onMounted(() => {
  load()
  timer = setInterval(() => load(true), REFRESH_MS)
})

onUnmounted(() => {
  if (timer) clearInterval(timer)
  timer = null
})
</script>

<template>
  <UDashboardPanel>
    <template #header>
      <UDashboardNavbar title="Health">
        <template #leading>
          <UDashboardSidebarCollapse />
        </template>
        <template #right>
          <UColorModeButton size="xs" />
        </template>
      </UDashboardNavbar>
    </template>

    <template #body>
      <div class="w-full space-y-5 p-6">
        <div class="flex flex-wrap items-start justify-between gap-3">
          <div class="space-y-1">
            <h2 class="text-lg font-semibold">Health</h2>
            <p class="text-sm text-muted">State of the API, the database, Redis and the worker.</p>
          </div>
          <UButton
            icon="i-lucide-refresh-cw"
            label="Check again"
            color="neutral"
            variant="outline"
            :loading="loading"
            @click="load()"
          />
        </div>

        <div v-if="loading && !health" class="flex justify-center py-16">
          <UIcon name="i-lucide-loader-circle" class="size-5 animate-spin text-muted" />
        </div>

        <UCard v-else-if="failed">
          <p class="text-sm text-red-700 dark:text-red-400">
            Could not reach the API. Check that it runs.
          </p>
        </UCard>

        <template v-else-if="health">
          <div
            class="flex items-center gap-2 rounded-xl border p-4"
            :class="
              health.status === 'ok'
                ? 'border-success/30 bg-success/5'
                : 'border-warning/30 bg-warning/5'
            "
          >
            <UIcon
              :name="health.status === 'ok' ? 'i-lucide-circle-check' : 'i-lucide-triangle-alert'"
              class="size-5"
              :class="
                health.status === 'ok'
                  ? 'text-emerald-600 dark:text-emerald-400'
                  : 'text-amber-600 dark:text-amber-400'
              "
            />
            <p class="text-sm font-medium">
              {{ health.status === 'ok' ? 'All parts answer.' : 'Some parts do not answer.' }}
            </p>
          </div>

          <div class="space-y-2">
            <div
              v-for="check in health.checks"
              :key="check.name"
              class="flex flex-wrap items-center gap-3 rounded-lg border border-default p-3"
            >
              <UIcon
                :name="check.ok ? 'i-lucide-circle-check' : 'i-lucide-circle-x'"
                class="size-4 shrink-0"
                :class="
                  check.ok
                    ? 'text-emerald-600 dark:text-emerald-400'
                    : 'text-red-600 dark:text-red-400'
                "
              />
              <p class="w-28 shrink-0 text-sm font-medium">{{ check.name }}</p>
              <p class="flex-1 text-sm text-muted">{{ check.detail }}</p>
              <span v-if="check.latency_ms !== null && check.latency_ms !== undefined" class="text-xs text-muted">
                {{ check.latency_ms }} ms
              </span>
            </div>
          </div>
        </template>
      </div>
    </template>
  </UDashboardPanel>
</template>

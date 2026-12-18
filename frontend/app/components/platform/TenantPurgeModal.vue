<script setup lang="ts">
import type { PlatformTenant } from '~/types/platform'

import { apiErrorMessage } from '~/utils/apiError'

const open = defineModel<boolean>('open', { default: false })
const props = defineProps<{ tenant: PlatformTenant | null }>()
const emit = defineEmits<{ purged: [] }>()

const api = useApi()
const toast = useToast()
const typed = ref('')
const removing = ref(false)

const slug = computed(() => props.tenant?.slug ?? '')
const confirmLabel = computed(() => `Type ${slug.value} to confirm`)

watch(open, (value) => {
  if (value) typed.value = ''
})

async function confirmPurge() {
  if (!props.tenant || typed.value.trim() !== slug.value || removing.value) return
  removing.value = true
  try {
    await api(`/platform/tenants/${props.tenant.id}/purge`, {
      method: 'POST',
      body: { confirm: true },
    })
    toast.add({ title: 'Tenant removed', color: 'success' })
    open.value = false
    emit('purged')
  } catch (error) {
    toast.add({
      title: apiErrorMessage(error, 'Could not remove the tenant'),
      color: 'error',
    })
  } finally {
    removing.value = false
  }
}
</script>

<template>
  <UModal v-model:open="open" title="Remove the tenant">
    <template #body>
      <div class="space-y-3">
        <UAlert
          color="error"
          variant="soft"
          icon="i-lucide-triangle-alert"
          description="This removes the company with all its users, agents, documents and files. It cannot be undone."
        />
        <UFormField :label="confirmLabel">
          <UInput v-model="typed" class="w-full" :placeholder="slug" />
        </UFormField>
      </div>
    </template>
    <template #footer>
      <div class="flex w-full justify-end gap-2">
        <UButton label="Cancel" color="neutral" variant="ghost" @click="open = false" />
        <UButton
          label="Remove"
          color="error"
          :loading="removing"
          :disabled="typed.trim() !== slug"
          @click="confirmPurge"
        />
      </div>
    </template>
  </UModal>
</template>

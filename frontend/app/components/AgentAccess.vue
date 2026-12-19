<script setup lang="ts">
import type { components } from '~/types/api'

type GrantOut = components['schemas']['GrantOut']
type UserOut = components['schemas']['UserOut']
type GroupOut = components['schemas']['GroupOut']

const props = defineProps<{ agentId: string }>()

const api = useApi()
const toast = useToast()
const grants = ref<GrantOut[]>([])
const users = ref<UserOut[]>([])
const groups = ref<GroupOut[]>([])
const loading = ref(true)

const modal = reactive({
  open: false,
  subject_type: 'user',
  subject_id: '',
  daily: '',
  monthly: '',
  expires: '',
})

const editModal = reactive({ open: false, id: '', daily: '', monthly: '', expires: '' })

const columns = [
  { accessorKey: 'subject', header: 'Subject' },
  { accessorKey: 'limits', header: 'Limits' },
  { accessorKey: 'expires_at', header: 'Expires' },
  { id: 'actions', header: '' },
]

const rows = computed(() =>
  grants.value.map((grant) => {
    const subject =
      grant.subject_type === 'user'
        ? users.value.find((user) => user.id === grant.user_id)?.email || grant.user_id
        : groups.value.find((group) => group.id === grant.group_id)?.name || grant.group_id
    return { ...grant, subject_label: `${grant.subject_type}: ${subject}` }
  }),
)

const grantedUserIds = computed(
  () => new Set(grants.value.filter((g) => g.subject_type === 'user').map((g) => g.user_id)),
)
const grantedGroupIds = computed(
  () => new Set(grants.value.filter((g) => g.subject_type === 'group').map((g) => g.group_id)),
)

const subjectItems = computed(() =>
  modal.subject_type === 'user'
    ? users.value.map((user) => {
        const granted = grantedUserIds.value.has(user.id)
        return {
          label: granted ? `${user.email} — already granted` : user.email,
          value: user.id,
          disabled: granted,
        }
      })
    : groups.value.map((group) => {
        const granted = grantedGroupIds.value.has(group.id)
        return {
          label: granted ? `${group.name} — already granted` : group.name,
          value: group.id,
          disabled: granted,
        }
      }),
)

function openGrantModal() {
  modal.subject_id = ''
  modal.daily = ''
  modal.monthly = ''
  modal.expires = ''
  modal.open = true
}

async function load() {
  loading.value = true
  try {
    ;[grants.value, users.value, groups.value] = await Promise.all([
      api<GrantOut[]>(`/admin/grants?agent_id=${props.agentId}`),
      api<UserOut[]>('/admin/identity/users'),
      api<GroupOut[]>('/admin/identity/groups'),
    ])
  } finally {
    loading.value = false
  }
}

async function create() {
  try {
    await api('/admin/grants', {
      method: 'POST',
      body: {
        subject_type: modal.subject_type,
        user_id: modal.subject_type === 'user' ? modal.subject_id : null,
        group_id: modal.subject_type === 'group' ? modal.subject_id : null,
        agent_id: props.agentId,
        daily_message_limit: modal.daily ? Number(modal.daily) : null,
        monthly_token_limit: modal.monthly ? Number(modal.monthly) : null,
        expires_at: modal.expires ? new Date(modal.expires).toISOString() : null,
      },
    })
    modal.open = false
    modal.subject_id = ''
    modal.daily = ''
    modal.monthly = ''
    modal.expires = ''
    await load()
    toast.add({ title: 'Grant created', color: 'success' })
  } catch (err: unknown) {
    const message =
      (err as { data?: { detail?: { message?: string } } }).data?.detail?.message ||
      'Could not create the grant'
    toast.add({ title: message, color: 'error' })
  }
}

function toLocalInput(value: string | null | undefined): string {
  if (!value) return ''
  const date = new Date(value)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`
}

function editGrant(grant: GrantOut) {
  editModal.id = grant.id
  editModal.daily = grant.daily_message_limit ? String(grant.daily_message_limit) : ''
  editModal.monthly = grant.monthly_token_limit ? String(grant.monthly_token_limit) : ''
  editModal.expires = toLocalInput(grant.expires_at)
  editModal.open = true
}

async function saveGrant() {
  try {
    await api(`/admin/grants/${editModal.id}`, {
      method: 'PATCH',
      body: {
        daily_message_limit: editModal.daily ? Number(editModal.daily) : null,
        monthly_token_limit: editModal.monthly ? Number(editModal.monthly) : null,
        expires_at: editModal.expires ? new Date(editModal.expires).toISOString() : null,
      },
    })
    editModal.open = false
    await load()
    toast.add({ title: 'Grant updated', color: 'success' })
  } catch (err: unknown) {
    const message =
      (err as { data?: { detail?: { message?: string } } }).data?.detail?.message ||
      'Could not update the grant'
    toast.add({ title: message, color: 'error' })
  }
}

async function remove(id: string) {
  await api(`/admin/grants/${id}`, { method: 'DELETE' })
  await load()
}

onMounted(load)
</script>

<template>
  <div class="space-y-3">
    <div class="flex items-center justify-between gap-2">
      <p class="text-sm text-muted">Who can use this agent, and with what limits.</p>
      <UButton icon="i-lucide-plus" size="sm" label="New grant" @click="openGrantModal" />
    </div>

    <div v-if="loading" class="flex justify-center py-6">
      <UIcon name="i-lucide-loader-circle" class="size-5 animate-spin text-muted" />
    </div>

    <div
      v-else-if="!rows.length"
      class="rounded-lg border border-dashed p-6 text-center text-sm text-muted"
    >
      No grants yet. Nobody can use this agent until you grant access.
    </div>

    <UTable v-else :data="rows" :columns="columns">
      <template #subject-cell="{ row }">
        <span class="text-sm">{{ row.original.subject_label }}</span>
      </template>
      <template #limits-cell="{ row }">
        <div class="flex flex-wrap gap-1">
          <UBadge v-if="row.original.daily_message_limit" color="neutral" variant="subtle" size="sm">
            {{ row.original.daily_message_limit }} msg/day
          </UBadge>
          <UBadge v-if="row.original.monthly_token_limit" color="neutral" variant="subtle" size="sm">
            {{ row.original.monthly_token_limit }} tok/month
          </UBadge>
        </div>
      </template>
      <template #expires_at-cell="{ row }">
        <span class="text-xs text-muted">
          {{ row.original.expires_at ? new Date(row.original.expires_at).toLocaleString() : '—' }}
        </span>
      </template>
      <template #actions-cell="{ row }">
        <div class="flex justify-end gap-1">
          <UButton
            icon="i-lucide-pencil"
            size="xs"
            color="neutral"
            variant="ghost"
            aria-label="Edit grant"
            @click="editGrant(row.original)"
          />
          <UButton
            icon="i-lucide-trash-2"
            size="xs"
            color="error"
            variant="ghost"
            aria-label="Revoke"
            @click="remove(row.original.id)"
          />
        </div>
      </template>
    </UTable>
  </div>

  <UModal v-model:open="modal.open" title="New grant">
    <template #body>
      <div class="space-y-3">
        <UFormField label="Give access to">
          <USelect
            v-model="modal.subject_type"
            :items="[
              { label: 'A user', value: 'user' },
              { label: 'A group', value: 'group' },
            ]"
            class="w-full"
          />
        </UFormField>
        <UFormField label="Subject">
          <USelect v-model="modal.subject_id" :items="subjectItems" class="w-full" />
        </UFormField>
        <div class="grid grid-cols-2 gap-3">
          <UFormField label="Messages per day">
            <UInput v-model="modal.daily" type="number" placeholder="unlimited" class="w-full" />
          </UFormField>
          <UFormField label="Tokens per month">
            <UInput v-model="modal.monthly" type="number" placeholder="unlimited" class="w-full" />
          </UFormField>
        </div>
        <UFormField label="Expires">
          <UInput v-model="modal.expires" type="date" class="w-full" />
        </UFormField>
      </div>
    </template>
    <template #footer>
      <div class="flex justify-end gap-2">
        <UButton color="neutral" variant="ghost" label="Cancel" @click="modal.open = false" />
        <UButton label="Grant" @click="create" />
      </div>
    </template>
  </UModal>

  <UModal v-model:open="editModal.open" title="Edit grant">
    <template #body>
      <div class="space-y-3">
        <div class="grid grid-cols-2 gap-3">
          <UFormField label="Messages per day" help="Empty means unlimited.">
            <UInput v-model="editModal.daily" type="number" placeholder="unlimited" class="w-full" />
          </UFormField>
          <UFormField label="Tokens per month" help="Empty means unlimited.">
            <UInput
              v-model="editModal.monthly"
              type="number"
              placeholder="unlimited"
              class="w-full"
            />
          </UFormField>
        </div>
        <UFormField label="Expires" help="Leave empty to remove the expiry.">
          <UInput v-model="editModal.expires" type="datetime-local" class="w-full" />
        </UFormField>
      </div>
    </template>
    <template #footer>
      <div class="flex justify-end gap-2">
        <UButton
          color="neutral"
          variant="ghost"
          label="Cancel"
          @click="editModal.open = false"
        />
        <UButton label="Save" @click="saveGrant" />
      </div>
    </template>
  </UModal>
</template>

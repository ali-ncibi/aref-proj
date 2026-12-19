<script setup lang="ts">
import type { components } from '~/types/api'

type UserOut = components['schemas']['UserOut']
type GroupOut = components['schemas']['GroupOut']

definePageMeta({ middleware: 'admin', layout: 'admin' })

const api = useApi()
const toast = useToast()
const { user: me } = useSession()
const users = ref<UserOut[]>([])
const groups = ref<GroupOut[]>([])
const loading = ref(true)

const userModal = reactive({ open: false, email: '', name: '', password: '', role: 'member' })
const groupModal = reactive({ open: false, name: '', description: '' })
const memberModal = reactive({ open: false, group: null as GroupOut | null, selected: [] as string[] })

const confirm = reactive({
  open: false,
  action: 'ban' as 'ban' | 'delete',
  user: null as UserOut | null,
})
const busy = ref(false)

const userColumns = [
  { accessorKey: 'email', header: 'Email' },
  { accessorKey: 'name', header: 'Name' },
  { accessorKey: 'role', header: 'Role' },
  { accessorKey: 'is_active', header: 'Status' },
  { id: 'actions', header: '' },
]

const confirmTitle = computed(() => {
  if (confirm.action === 'delete') return 'Delete user'
  return confirm.user?.is_active ? 'Ban user' : 'Unban user'
})
const groupColumns = [
  { accessorKey: 'name', header: 'Group' },
  { accessorKey: 'description', header: 'Description' },
]

async function load() {
  loading.value = true
  try {
    ;[users.value, groups.value] = await Promise.all([
      api<UserOut[]>('/admin/identity/users'),
      api<GroupOut[]>('/admin/identity/groups'),
    ])
  } finally {
    loading.value = false
  }
}

async function createUser() {
  try {
    await api('/admin/identity/users', {
      method: 'POST',
      body: {
        email: userModal.email,
        name: userModal.name,
        password: userModal.password || null,
        role: userModal.role,
      },
    })
    userModal.open = false
    userModal.email = ''
    userModal.name = ''
    userModal.password = ''
    await load()
    toast.add({ title: 'User created', color: 'success' })
  } catch (err: unknown) {
    const message =
      (err as { data?: { detail?: { message?: string } } }).data?.detail?.message ||
      'Could not create the user'
    toast.add({ title: message, color: 'error' })
  }
}

function ask(user: UserOut, action: 'ban' | 'delete') {
  confirm.user = user
  confirm.action = action
  confirm.open = true
}

async function run() {
  if (!confirm.user) return
  const target = confirm.user
  busy.value = true
  try {
    if (confirm.action === 'delete') {
      await api(`/admin/identity/users/${target.id}`, { method: 'DELETE' })
    } else {
      await api(`/admin/identity/users/${target.id}`, {
        method: 'PATCH',
        body: { is_active: !target.is_active },
      })
    }
    const done =
      confirm.action === 'delete' ? 'User deleted' : target.is_active ? 'User banned' : 'User unbanned'
    confirm.open = false
    confirm.user = null
    await load()
    toast.add({ title: done, color: 'success' })
  } catch {
    toast.add({ title: 'Could not update the user', color: 'error' })
  } finally {
    busy.value = false
  }
}

async function createGroup() {
  await api('/admin/identity/groups', {
    method: 'POST',
    body: { name: groupModal.name, description: groupModal.description },
  })
  groupModal.open = false
  groupModal.name = ''
  groupModal.description = ''
  await load()
}

async function openMembers(group: GroupOut) {
  const members = await api<UserOut[]>(`/admin/identity/groups/${group.id}/members`)
  memberModal.group = group
  memberModal.selected = members.map((user) => user.id)
  memberModal.open = true
}

async function saveMembers() {
  if (!memberModal.group) return
  await api(`/admin/identity/groups/${memberModal.group.id}/members`, {
    method: 'PUT',
    body: { user_ids: memberModal.selected },
  })
  memberModal.open = false
  toast.add({ title: 'Group membership saved', color: 'success' })
}

onMounted(load)
</script>

<template>
  <UDashboardPanel>
    <template #header>
      <UDashboardNavbar title="Users and groups">
        <template #leading>
          <UDashboardSidebarCollapse />
        </template>
        <template #right>
          <div class="flex items-center gap-2">
            <UColorModeButton size="xs" />
            <UButton
              icon="i-lucide-user-plus"
              label="New user"
              color="neutral"
              variant="outline"
              @click="userModal.open = true"
            />
            <UButton icon="i-lucide-users" label="New group" @click="groupModal.open = true" />
          </div>
        </template>
      </UDashboardNavbar>
    </template>

    <template #body>
      <div class="w-full space-y-6 p-6">
        <div class="space-y-1">
          <h2 class="text-lg font-semibold">Users and groups</h2>
          <p class="text-sm text-muted">People who sign in, and the groups that grant agents.</p>
        </div>

        <div v-if="loading" class="flex justify-center py-10">
          <UIcon name="i-lucide-loader-circle" class="size-5 animate-spin text-muted" />
        </div>

        <template v-else>
          <section>
            <h2 class="mb-2 text-sm font-semibold">Users</h2>
            <UTable :data="users" :columns="userColumns">
              <template #role-cell="{ row }">
                <UBadge
                  :color="row.original.role === 'admin' ? 'primary' : 'neutral'"
                  variant="subtle"
                  size="sm"
                >
                  {{ row.original.role }}
                </UBadge>
              </template>
              <template #is_active-cell="{ row }">
                <UBadge
                  :color="row.original.is_active ? 'success' : 'error'"
                  variant="subtle"
                  size="sm"
                >
                  {{ row.original.is_active ? 'active' : 'banned' }}
                </UBadge>
              </template>
              <template #actions-cell="{ row }">
                <div v-if="row.original.id !== me?.id" class="flex justify-end gap-1">
                  <UButton
                    :icon="row.original.is_active ? 'i-lucide-ban' : 'i-lucide-circle-check'"
                    :color="row.original.is_active ? 'warning' : 'success'"
                    variant="ghost"
                    size="xs"
                    :aria-label="row.original.is_active ? 'Ban' : 'Unban'"
                    @click="ask(row.original, 'ban')"
                  />
                  <UButton
                    icon="i-lucide-trash-2"
                    color="error"
                    variant="ghost"
                    size="xs"
                    aria-label="Delete"
                    @click="ask(row.original, 'delete')"
                  />
                </div>
              </template>
            </UTable>
          </section>

          <section>
            <h2 class="mb-2 text-sm font-semibold">Groups</h2>
            <UTable :data="groups" :columns="groupColumns">
              <template #description-cell="{ row }">
                <span class="text-sm text-muted">{{ row.original.description || '—' }}</span>
              </template>
              <template #name-cell="{ row }">
                <UButton
                  :label="row.original.name"
                  color="primary"
                  variant="link"
                  size="sm"
                  @click="openMembers(row.original)"
                />
              </template>
            </UTable>
          </section>
        </template>
      </div>
    </template>
  </UDashboardPanel>

  <UModal v-model:open="userModal.open" title="New user">
    <template #body>
      <div class="space-y-3">
        <UFormField label="Email">
          <UInput v-model="userModal.email" type="email" class="w-full" />
        </UFormField>
        <UFormField label="Name">
          <UInput v-model="userModal.name" class="w-full" />
        </UFormField>
        <UFormField label="Password" help="Leave empty for SSO-only accounts.">
          <UInput v-model="userModal.password" type="password" class="w-full" />
        </UFormField>
        <UFormField label="Role">
          <USelect
            v-model="userModal.role"
            :items="[
              { label: 'Member', value: 'member' },
              { label: 'Admin', value: 'admin' },
            ]"
            class="w-full"
          />
        </UFormField>
      </div>
    </template>
    <template #footer>
      <div class="flex justify-end gap-2">
        <UButton color="neutral" variant="ghost" label="Cancel" @click="userModal.open = false" />
        <UButton label="Create" @click="createUser" />
      </div>
    </template>
  </UModal>

  <UModal v-model:open="groupModal.open" title="New group">
    <template #body>
      <div class="space-y-3">
        <UFormField label="Name">
          <UInput v-model="groupModal.name" class="w-full" />
        </UFormField>
        <UFormField label="Description">
          <UInput v-model="groupModal.description" class="w-full" />
        </UFormField>
      </div>
    </template>
    <template #footer>
      <div class="flex justify-end gap-2">
        <UButton color="neutral" variant="ghost" label="Cancel" @click="groupModal.open = false" />
        <UButton label="Create" @click="createGroup" />
      </div>
    </template>
  </UModal>

  <UModal v-model:open="confirm.open" :title="confirmTitle">
    <template #body>
      <p v-if="confirm.action === 'delete'" class="text-sm">
        Delete <strong>{{ confirm.user?.email }}</strong>? This removes their conversations and
        grants. You cannot undo this.
      </p>
      <p v-else-if="confirm.user?.is_active" class="text-sm">
        Ban <strong>{{ confirm.user?.email }}</strong>? They cannot sign in or use the app until
        you unban them.
      </p>
      <p v-else class="text-sm">
        Unban <strong>{{ confirm.user?.email }}</strong>? They can sign in and use the app again.
      </p>
    </template>
    <template #footer>
      <div class="flex justify-end gap-2">
        <UButton color="neutral" variant="ghost" label="Cancel" @click="confirm.open = false" />
        <UButton
          :color="confirm.action === 'delete' ? 'error' : confirm.user?.is_active ? 'warning' : 'primary'"
          :label="confirm.action === 'delete' ? 'Delete' : confirm.user?.is_active ? 'Ban' : 'Unban'"
          :loading="busy"
          @click="run"
        />
      </div>
    </template>
  </UModal>

  <UModal v-model:open="memberModal.open" :title="`Members of ${memberModal.group?.name || ''}`">
    <template #body>
      <div class="max-h-80 space-y-2 overflow-y-auto">
        <UCheckbox
          v-for="user in users"
          :key="user.id"
          :model-value="memberModal.selected.includes(user.id)"
          :label="`${user.name} (${user.email})`"
          @update:model-value="(value) => {
            if (value) memberModal.selected.push(user.id)
            else memberModal.selected = memberModal.selected.filter((id) => id !== user.id)
          }"
        />
      </div>
    </template>
    <template #footer>
      <div class="flex justify-end gap-2">
        <UButton color="neutral" variant="ghost" label="Cancel" @click="memberModal.open = false" />
        <UButton label="Save" @click="saveMembers" />
      </div>
    </template>
  </UModal>
</template>

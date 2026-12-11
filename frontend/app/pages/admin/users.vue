<script setup lang="ts">
import type { components } from '~/types/api'

type UserOut = components['schemas']['UserOut']
type GroupOut = components['schemas']['GroupOut']

definePageMeta({ middleware: 'admin', layout: 'admin' })

const api = useApi()
const toast = useToast()
const users = ref<UserOut[]>([])
const groups = ref<GroupOut[]>([])
const loading = ref(true)

const userModal = reactive({ open: false, email: '', name: '', password: '', role: 'member' })
const groupModal = reactive({ open: false, name: '', description: '' })
const memberModal = reactive({ open: false, group: null as GroupOut | null, selected: [] as string[] })

const userColumns = [
  { accessorKey: 'email', header: 'Email' },
  { accessorKey: 'name', header: 'Name' },
  { accessorKey: 'role', header: 'Role' },
  { accessorKey: 'is_active', header: 'Active' },
]
const groupColumns = [
  { accessorKey: 'name', header: 'Group' },
  { accessorKey: 'description', header: 'Description' },
]

async function load() {
  loading.value = true
  try {
    ;[users.value, groups.value] = await Promise.all([
      api<UserOut[]>('/admin/users'),
      api<GroupOut[]>('/admin/groups'),
    ])
  } finally {
    loading.value = false
  }
}

async function createUser() {
  try {
    await api('/admin/users', {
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

async function toggleActive(user: UserOut) {
  await api(`/admin/users/${user.id}`, { method: 'PATCH', body: { is_active: !user.is_active } })
  await load()
}

async function createGroup() {
  await api('/admin/groups', {
    method: 'POST',
    body: { name: groupModal.name, description: groupModal.description },
  })
  groupModal.open = false
  groupModal.name = ''
  groupModal.description = ''
  await load()
}

async function openMembers(group: GroupOut) {
  const members = await api<UserOut[]>(`/admin/groups/${group.id}/members`)
  memberModal.group = group
  memberModal.selected = members.map((user) => user.id)
  memberModal.open = true
}

async function saveMembers() {
  if (!memberModal.group) return
  await api(`/admin/groups/${memberModal.group.id}/members`, {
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
          <div class="flex gap-2">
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
                <USwitch
                  :model-value="row.original.is_active"
                  size="sm"
                  @update:model-value="toggleActive(row.original)"
                />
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

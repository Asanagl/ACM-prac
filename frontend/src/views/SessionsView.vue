<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'

import { apiErrorDetail } from '@/api/errors'
import {
  createSession,
  deleteSession,
  listSessions,
  patchSession,
  regenerateCode,
  type SessionItem,
} from '@/api/sessions'
import AppLayout from '@/components/AppLayout.vue'

const sessions = ref<SessionItem[]>([])
const total = ref(0)
const page = ref(1)
const size = 10
const loading = ref(false)
const listError = ref('')
const okMsg = ref('')

const form = reactive({ title: '' })
const formBusy = ref(false)

const totalPages = computed(() => Math.max(1, Math.ceil(total.value / size)))

async function fetchList() {
  loading.value = true
  listError.value = ''
  try {
    const { data } = await listSessions({ page: page.value, size })
    sessions.value = data.items
    total.value = data.total
  } catch (e) {
    listError.value = apiErrorDetail(e, '加载场次列表失败')
  } finally {
    loading.value = false
  }
}

function goPage(p: number) {
  const target = Math.min(Math.max(1, p), totalPages.value)
  if (target !== page.value) {
    page.value = target
    fetchList()
  }
}

async function onCreate() {
  if (formBusy.value || !form.title.trim()) return
  formBusy.value = true
  listError.value = ''
  try {
    const { data } = await createSession({ title: form.title.trim() })
    okMsg.value = `已创建「${data.title}」,签到码 ${data.code}`
    form.title = ''
    page.value = 1
    await fetchList()
  } catch (e) {
    listError.value = apiErrorDetail(e, '创建场次失败')
  } finally {
    formBusy.value = false
  }
}

async function onToggleStatus(s: SessionItem) {
  okMsg.value = ''
  try {
    const next = s.status === 'open' ? 'closed' : 'open'
    await patchSession(s.id, { status: next })
    okMsg.value = next === 'open' ? `「${s.title}」已开启签到` : `「${s.title}」已停止签到`
    await fetchList()
  } catch (e) {
    listError.value = apiErrorDetail(e, '操作失败')
  }
}

async function onRegenerate(s: SessionItem) {
  if (!window.confirm(`为「${s.title}」更换签到码?旧码将立即失效。`)) return
  okMsg.value = ''
  try {
    const { data } = await regenerateCode(s.id)
    okMsg.value = `新签到码:${data.code}`
    await fetchList()
  } catch (e) {
    listError.value = apiErrorDetail(e, '换码失败')
  }
}

async function onDelete(s: SessionItem) {
  if (
    !window.confirm(
      `删除场次「${s.title}」?其全部签到记录【和抽签历史(含可供复查的随机种子与名单快照)】将一并删除,不可恢复。`,
    )
  )
    return
  okMsg.value = ''
  try {
    await deleteSession(s.id)
    okMsg.value = `已删除「${s.title}」`
    await fetchList()
  } catch (e) {
    listError.value = apiErrorDetail(e, '删除失败')
  }
}

function fmt(iso: string | null): string {
  return iso ? new Date(iso).toLocaleString() : '—'
}

onMounted(fetchList)
</script>

<template>
  <AppLayout>
    <div class="flex flex-wrap items-center justify-between gap-3">
      <h1 class="text-2xl font-bold">训练场次</h1>
      <form class="flex items-center gap-2" @submit.prevent="onCreate">
        <input
          v-model="form.title"
          required
          maxlength="128"
          placeholder="场次标题,如:周三晚训练"
          class="w-56 rounded-md border border-gray-300 px-3 py-1.5 text-sm focus:border-blue-500 focus:outline-none"
        />
        <button
          type="submit"
          :disabled="formBusy"
          class="rounded-md bg-blue-600 px-4 py-1.5 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
        >
          {{ formBusy ? '创建中…' : '新建场次' }}
        </button>
      </form>
    </div>

    <p v-if="okMsg" class="mt-3 rounded-md bg-green-50 p-2 text-sm text-green-700">{{ okMsg }}</p>
    <p v-if="listError" class="mt-3 rounded-md bg-red-50 p-2 text-sm text-red-700">
      {{ listError }}
    </p>

    <div class="mt-4 overflow-x-auto rounded-lg border border-gray-200 bg-white">
      <table class="w-full text-left text-sm">
        <thead class="border-b bg-gray-50 text-gray-600">
          <tr>
            <th class="px-4 py-2.5">标题</th>
            <th class="px-4 py-2.5">签到码</th>
            <th class="px-4 py-2.5">状态</th>
            <th class="px-4 py-2.5">签到数</th>
            <th class="px-4 py-2.5">创建时间</th>
            <th class="px-4 py-2.5 text-right">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="loading">
            <td colspan="6" class="px-4 py-6 text-center text-gray-400">加载中…</td>
          </tr>
          <tr v-else-if="!sessions.length">
            <td colspan="6" class="px-4 py-6 text-center text-gray-400">
              暂无场次,先在右上角新建一个
            </td>
          </tr>
          <template v-else>
            <tr v-for="s in sessions" :key="s.id" class="border-b last:border-0 hover:bg-gray-50">
              <td class="px-4 py-2.5">
                <RouterLink :to="`/sessions/${s.id}`" class="font-medium text-blue-600 hover:underline">
                  {{ s.title }}
                </RouterLink>
              </td>
              <td class="px-4 py-2.5 font-mono text-base tracking-widest">{{ s.code }}</td>
              <td class="px-4 py-2.5">
                <span
                  class="rounded-full px-2 py-0.5 text-xs font-medium"
                  :class="s.status === 'open' ? 'bg-green-100 text-green-700' : 'bg-gray-200 text-gray-600'"
                >
                  {{ s.status === 'open' ? '签到中' : '已关闭' }}
                </span>
              </td>
              <td class="px-4 py-2.5">{{ s.checkin_count }}</td>
              <td class="px-4 py-2.5 text-gray-500">{{ fmt(s.created_at) }}</td>
              <td class="px-4 py-2.5 text-right">
                <div class="flex justify-end gap-3">
                  <button class="text-blue-600 hover:underline" @click="onToggleStatus(s)">
                    {{ s.status === 'open' ? '停止签到' : '开启签到' }}
                  </button>
                  <button class="text-gray-500 hover:underline" @click="onRegenerate(s)">换码</button>
                  <button class="text-red-500 hover:underline" @click="onDelete(s)">删除</button>
                </div>
              </td>
            </tr>
          </template>
        </tbody>
      </table>
    </div>

    <div class="mt-3 flex items-center justify-between text-sm text-gray-500">
      <span>共 {{ total }} 场</span>
      <div class="flex items-center gap-2">
        <button
          class="rounded border px-2 py-1 disabled:opacity-40"
          :disabled="page <= 1"
          @click="goPage(page - 1)"
        >
          上一页
        </button>
        <span>{{ page }} / {{ totalPages }}</span>
        <button
          class="rounded border px-2 py-1 disabled:opacity-40"
          :disabled="page >= totalPages"
          @click="goPage(page + 1)"
        >
          下一页
        </button>
      </div>
    </div>
  </AppLayout>
</template>

<script setup lang="ts">
import { isAxiosError } from 'axios'
import { computed, onMounted, reactive, ref } from 'vue'

import {
  createMember,
  deleteMember,
  importMembersCsv,
  listMembers,
  type ImportReport,
  type Member,
} from '@/api/members'
import AppLayout from '@/components/AppLayout.vue'

const members = ref<Member[]>([])
const total = ref(0)
const page = ref(1)
const size = 20
const q = ref('')
const loading = ref(false)
const listError = ref('')

const form = reactive({ student_no: '', name: '', class_name: '' })
const formBusy = ref(false)
const formError = ref('')
const formOk = ref('')

const importBusy = ref(false)
const importError = ref('')
const importReport = ref<ImportReport | null>(null)

const totalPages = computed(() => Math.max(1, Math.ceil(total.value / size)))

/** 提取后端 detail(字符串或 FastAPI 422 字段错误数组),兜底文案 */
function detail(e: unknown, fallback: string): string {
  if (isAxiosError(e)) {
    const d = e.response?.data as { detail?: unknown } | undefined
    if (typeof d?.detail === 'string') return d.detail
    if (Array.isArray(d?.detail)) {
      const msgs = d.detail
        .map((x: { msg?: unknown }) => (typeof x?.msg === 'string' ? x.msg : ''))
        .filter(Boolean)
      if (msgs.length) return msgs.join(';')
    }
  }
  return fallback
}

async function fetchList() {
  loading.value = true
  listError.value = ''
  try {
    const { data } = await listMembers({ page: page.value, size, q: q.value.trim() || undefined })
    members.value = data.items
    total.value = data.total
  } catch (e) {
    listError.value = detail(e, '加载成员列表失败')
  } finally {
    loading.value = false
  }
}

function search() {
  page.value = 1
  fetchList()
}

function goPage(p: number) {
  const target = Math.min(Math.max(1, p), totalPages.value)
  if (target !== page.value) {
    page.value = target
    fetchList()
  }
}

async function onSubmitForm() {
  if (formBusy.value) return
  formBusy.value = true
  formError.value = ''
  formOk.value = ''
  try {
    const { data } = await createMember({
      student_no: form.student_no.trim(),
      name: form.name.trim(),
      class_name: form.class_name.trim() || null,
    })
    formOk.value = `已添加:${data.name}(${data.student_no})`
    form.student_no = ''
    form.name = ''
    form.class_name = ''
    page.value = 1
    await fetchList()
  } catch (e) {
    formError.value = detail(e, '添加失败')
  } finally {
    formBusy.value = false
  }
}

async function onDelete(m: Member) {
  if (!window.confirm(`删除成员 ${m.name}(${m.student_no})?历史记录将保留。`)) return
  try {
    await deleteMember(m.id)
    await fetchList()
  } catch (e) {
    listError.value = detail(e, '删除失败')
  }
}

async function onImportFile(ev: Event) {
  const input = ev.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = '' // 允许再次选择同一文件
  if (!file) return
  importBusy.value = true
  importError.value = ''
  importReport.value = null
  try {
    const { data } = await importMembersCsv(file)
    importReport.value = data
    page.value = 1
    await fetchList()
  } catch (e) {
    importError.value = detail(e, '导入失败')
  } finally {
    importBusy.value = false
  }
}

function fmtDate(iso: string): string {
  return new Date(iso).toLocaleString()
}

onMounted(fetchList)
</script>

<template>
  <AppLayout>
    <div class="flex flex-wrap items-center justify-between gap-3">
      <h1 class="text-2xl font-bold">成员管理</h1>
      <div class="flex items-center gap-2">
        <input
          v-model="q"
          type="search"
          placeholder="搜索学号 / 姓名"
          class="w-48 rounded-md border border-gray-300 px-3 py-1.5 text-sm focus:border-blue-500 focus:outline-none"
          @keyup.enter="search"
        />
        <button
          class="rounded-md border border-gray-300 px-3 py-1.5 text-sm hover:bg-gray-100"
          @click="search"
        >
          搜索
        </button>
        <label
          class="cursor-pointer rounded-md bg-blue-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-700"
        >
          {{ importBusy ? '导入中…' : '导入 CSV' }}
          <input
            type="file"
            accept=".csv,text/csv"
            class="hidden"
            :disabled="importBusy"
            @change="onImportFile"
          />
        </label>
      </div>
    </div>

    <!-- 导入结果报告 -->
    <section
      v-if="importReport"
      class="mt-4 rounded-lg border border-blue-200 bg-blue-50 p-4 text-sm"
    >
      <p class="font-medium text-blue-900">
        导入完成:新增 {{ importReport.imported }} · 更新 {{ importReport.updated }} · 空行
        {{ importReport.skipped }} · 错误 {{ importReport.errors.length }} 行
      </p>
      <table v-if="importReport.errors.length" class="mt-2 w-full text-left">
        <thead>
          <tr class="text-blue-700">
            <th class="py-1 pr-4">行号</th>
            <th>原因</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="e in importReport.errors" :key="e.row" class="border-t border-blue-100">
            <td class="py-1 pr-4">{{ e.row }}</td>
            <td>{{ e.reason }}</td>
          </tr>
        </tbody>
      </table>
    </section>
    <p
      v-if="importError"
      class="mt-4 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700"
    >
      {{ importError }}
    </p>

    <!-- 新增成员 -->
    <form class="mt-4 rounded-lg border border-gray-200 bg-white p-4" @submit.prevent="onSubmitForm">
      <h2 class="text-sm font-semibold text-gray-700">添加成员</h2>
      <div class="mt-3 flex flex-wrap gap-3">
        <input
          v-model="form.student_no"
          required
          maxlength="32"
          placeholder="学号 *"
          class="w-40 rounded-md border border-gray-300 px-3 py-1.5 text-sm focus:border-blue-500 focus:outline-none"
        />
        <input
          v-model="form.name"
          required
          maxlength="64"
          placeholder="姓名 *"
          class="w-40 rounded-md border border-gray-300 px-3 py-1.5 text-sm focus:border-blue-500 focus:outline-none"
        />
        <input
          v-model="form.class_name"
          maxlength="64"
          placeholder="班级"
          class="w-40 rounded-md border border-gray-300 px-3 py-1.5 text-sm focus:border-blue-500 focus:outline-none"
        />
        <button
          type="submit"
          :disabled="formBusy"
          class="rounded-md bg-gray-900 px-4 py-1.5 text-sm font-medium text-white hover:bg-gray-700 disabled:opacity-50"
        >
          {{ formBusy ? '添加中…' : '添加' }}
        </button>
      </div>
      <p v-if="formError" class="mt-2 text-sm text-red-600">{{ formError }}</p>
      <p v-if="formOk" class="mt-2 text-sm text-green-600">{{ formOk }}</p>
    </form>

    <!-- 成员列表 -->
    <p v-if="listError" class="mt-4 text-sm text-red-600">{{ listError }}</p>
    <div class="mt-4 overflow-x-auto rounded-lg border border-gray-200 bg-white">
      <table class="w-full text-left text-sm">
        <thead class="border-b bg-gray-50 text-gray-600">
          <tr>
            <th class="px-4 py-2.5">学号</th>
            <th class="px-4 py-2.5">姓名</th>
            <th class="px-4 py-2.5">班级</th>
            <th class="px-4 py-2.5">加入时间</th>
            <th class="px-4 py-2.5 text-right">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="loading">
            <td colspan="5" class="px-4 py-6 text-center text-gray-400">加载中…</td>
          </tr>
          <tr v-else-if="!members.length">
            <td colspan="5" class="px-4 py-6 text-center text-gray-400">
              暂无成员,请添加或导入 CSV
            </td>
          </tr>
          <template v-else>
            <tr v-for="m in members" :key="m.id" class="border-b last:border-0 hover:bg-gray-50">
              <td class="px-4 py-2.5 font-mono">{{ m.student_no }}</td>
              <td class="px-4 py-2.5">{{ m.name }}</td>
              <td class="px-4 py-2.5">{{ m.class_name ?? '—' }}</td>
              <td class="px-4 py-2.5 text-gray-500">{{ fmtDate(m.created_at) }}</td>
              <td class="px-4 py-2.5 text-right">
                <button class="text-red-500 hover:text-red-700" @click="onDelete(m)">删除</button>
              </td>
            </tr>
          </template>
        </tbody>
      </table>
    </div>

    <!-- 分页 -->
    <div class="mt-3 flex items-center justify-between text-sm text-gray-500">
      <span>共 {{ total }} 人</span>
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

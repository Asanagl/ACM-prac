<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'

import { apiErrorDetail } from '@/api/errors'
import {
  getSession,
  listCheckins,
  patchSession,
  regenerateCode,
  type CheckinItem,
  type SessionItem,
} from '@/api/sessions'
import AppLayout from '@/components/AppLayout.vue'
import DrawPanel from '@/components/DrawPanel.vue'
import { parseRosterInput } from '@/utils/roster'

const route = useRoute()
const sessionId = Number(route.params.id)

const sess = ref<SessionItem | null>(null)
const checkins = ref<CheckinItem[]>([])
const total = ref(0)
const page = ref(1)
const size = 20
const loading = ref(false)
const error = ref('')
const okMsg = ref('')

const totalPages = computed(() => Math.max(1, Math.ceil(total.value / size)))

async function fetchAll() {
  if (!Number.isFinite(sessionId)) {
    error.value = '场次 ID 无效'
    return
  }
  loading.value = true
  error.value = ''
  try {
    const [s, c] = await Promise.all([
      getSession(sessionId),
      listCheckins(sessionId, { page: page.value, size }),
    ])
    sess.value = s.data
    if (!rosterBusy.value) rosterInput.value = String(s.data.roster_size)
    checkins.value = c.data.items
    total.value = c.data.total
  } catch (e) {
    error.value = apiErrorDetail(e, '加载场次详情失败')
  } finally {
    loading.value = false
  }
}

function goPage(p: number) {
  const target = Math.min(Math.max(1, p), totalPages.value)
  if (target !== page.value) {
    page.value = target
    fetchAll()
  }
}

async function onToggleStatus() {
  if (!sess.value) return
  okMsg.value = ''
  try {
    const next = sess.value.status === 'open' ? 'closed' : 'open'
    const { data } = await patchSession(sessionId, { status: next })
    sess.value = data
    okMsg.value = next === 'open' ? '已开启签到' : '已停止签到'
  } catch (e) {
    error.value = apiErrorDetail(e, '操作失败')
  }
}

async function onRegenerate() {
  if (!window.confirm('更换签到码?旧码将立即失效。')) return
  okMsg.value = ''
  try {
    const { data } = await regenerateCode(sessionId)
    sess.value = data
    okMsg.value = `新签到码:${data.code}`
  } catch (e) {
    error.value = apiErrorDetail(e, '换码失败')
  }
}

// 应到人数:管理员可修正的声明值(默认取创建时刻的活跃成员数,在真实流程里常常不对,见 utils/roster.ts)
const rosterInput = ref('')
const rosterBusy = ref(false)

async function onSaveRoster() {
  if (!sess.value || rosterBusy.value) return
  const n = parseRosterInput(rosterInput.value)
  if (n === null) {
    error.value = '应到人数必须是 0 到 2147483647 之间的整数'
    return
  }
  rosterBusy.value = true
  error.value = ''
  okMsg.value = ''
  try {
    const { data } = await patchSession(sessionId, { roster_size: n })
    sess.value = data
    rosterInput.value = String(data.roster_size)
    okMsg.value = `应到人数已修正为 ${data.roster_size}`
  } catch (e) {
    error.value = apiErrorDetail(e, '修正应到人数失败')
  } finally {
    rosterBusy.value = false
  }
}

async function onCopyCode() {
  if (!sess.value) return
  try {
    await navigator.clipboard.writeText(sess.value.code)
    okMsg.value = '签到码已复制'
  } catch {
    okMsg.value = '复制失败,请手动选择复制'
  }
}

function fmt(iso: string): string {
  return new Date(iso).toLocaleString()
}

onMounted(fetchAll)
</script>

<template>
  <AppLayout>
    <RouterLink to="/sessions" class="text-sm text-gray-500 hover:text-blue-600"
      >← 返回场次列表</RouterLink
    >

    <p v-if="okMsg" class="mt-3 rounded-md bg-green-50 p-2 text-sm text-green-700">{{ okMsg }}</p>
    <p v-if="error" class="mt-3 rounded-md bg-red-50 p-2 text-sm text-red-700">{{ error }}</p>

    <section v-if="sess" class="mt-4 rounded-lg border border-gray-200 bg-white p-6">
      <div class="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 class="text-xl font-bold">{{ sess.title }}</h1>
          <p class="mt-1 text-sm text-gray-500">
            创建于 {{ fmt(sess.created_at) }}
            <span v-if="sess.scheduled_at"> · 计划时间 {{ fmt(sess.scheduled_at) }}</span>
          </p>
          <span
            class="mt-2 inline-block rounded-full px-2.5 py-0.5 text-xs font-medium"
            :class="
              sess.status === 'open' ? 'bg-green-100 text-green-700' : 'bg-gray-200 text-gray-600'
            "
          >
            {{ sess.status === 'open' ? '签到中' : '已关闭' }}
          </span>
        </div>
        <div class="text-right">
          <p class="text-xs text-gray-400">签到码(成员在 /checkin 页输入)</p>
          <p class="select-all font-mono text-4xl font-bold tracking-[0.3em] text-blue-700">
            {{ sess.code }}
          </p>
          <div class="mt-2 flex justify-end gap-2">
            <button
              class="rounded border px-2.5 py-1 text-xs text-gray-600 hover:bg-gray-50"
              @click="onCopyCode"
            >
              复制
            </button>
            <button
              class="rounded border px-2.5 py-1 text-xs"
              :class="
                sess.status === 'open'
                  ? 'text-amber-600 hover:bg-amber-50'
                  : 'text-green-600 hover:bg-green-50'
              "
              @click="onToggleStatus"
            >
              {{ sess.status === 'open' ? '停止签到' : '开启签到' }}
            </button>
            <button
              class="rounded border px-2.5 py-1 text-xs text-gray-600 hover:bg-gray-50"
              @click="onRegenerate"
            >
              换码
            </button>
          </div>
        </div>
      </div>
    </section>

    <!-- 应到人数:签到率的分母。默认取创建时刻的活跃成员数,但"先建场次、再导入名册"时会偏小甚至为 0,
         所以必须允许管理员修正;已有抽签记录的场次不能删除重建,更需要这个出口 -->
    <section v-if="sess" class="mt-6 rounded-lg border border-gray-200 bg-white p-6">
      <h2 class="text-lg font-semibold">应到人数</h2>
      <p class="mt-1 text-sm text-gray-500">
        看板的「签到率」= 签到人数 ÷ 应到人数。默认取场次创建时的活跃成员数;如果当时名册还没导入完整
        (或毕业/退出的成员尚未删除),这个数可能不准,请在此修正。当前已签到 <b>{{ total }}</b> 人。
      </p>
      <form class="mt-3 flex flex-wrap items-center gap-3" @submit.prevent="onSaveRoster">
        <label class="text-sm text-gray-700" for="roster-size">应到</label>
        <input
          id="roster-size"
          v-model="rosterInput"
          inputmode="numeric"
          class="w-28 rounded-md border border-gray-300 px-3 py-1.5 text-sm focus:border-blue-500 focus:outline-none"
        />
        <button
          type="submit"
          :disabled="rosterBusy"
          class="rounded-md bg-gray-900 px-4 py-1.5 text-sm font-medium text-white hover:bg-gray-700 disabled:opacity-50"
        >
          {{ rosterBusy ? '保存中…' : '保存' }}
        </button>
        <span v-if="sess.roster_size === 0" class="text-sm text-amber-600">
          当前为 0:创建时名册为空,看板无法计算签到率
        </span>
        <span v-else-if="total > sess.roster_size" class="text-sm text-amber-600">
          已签到人数超过应到人数,应到人数可能偏小
        </span>
      </form>
    </section>

    <!-- 抽签:独立卡片,池 = 本场次已签到名单;签到总数变化时随 props 更新前置校验 -->
    <DrawPanel v-if="sess" :session-id="sessionId" :checkin-total="total" />

    <div class="mt-6 flex items-center justify-between">
      <h2 class="font-semibold">签到名单({{ total }} 人)</h2>
      <button
        class="rounded border px-3 py-1 text-sm text-gray-600 hover:bg-gray-50"
        @click="fetchAll"
      >
        刷新
      </button>
    </div>
    <div class="mt-2 overflow-x-auto rounded-lg border border-gray-200 bg-white">
      <table class="w-full text-left text-sm">
        <thead class="border-b bg-gray-50 text-gray-600">
          <tr>
            <th class="px-4 py-2.5">#</th>
            <th class="px-4 py-2.5">学号</th>
            <th class="px-4 py-2.5">姓名</th>
            <th class="px-4 py-2.5">签到时间</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="loading">
            <td colspan="4" class="px-4 py-6 text-center text-gray-400">加载中…</td>
          </tr>
          <tr v-else-if="!checkins.length">
            <td colspan="4" class="px-4 py-6 text-center text-gray-400">还没有人签到</td>
          </tr>
          <template v-else>
            <tr v-for="(c, idx) in checkins" :key="c.id" class="border-b last:border-0">
              <td class="px-4 py-2 text-gray-400">{{ (page - 1) * size + idx + 1 }}</td>
              <td class="px-4 py-2 font-mono">{{ c.student_no }}</td>
              <td class="px-4 py-2">{{ c.name }}</td>
              <td class="px-4 py-2 text-gray-500">{{ fmt(c.created_at) }}</td>
            </tr>
          </template>
        </tbody>
      </table>
    </div>

    <div
      v-if="totalPages > 1"
      class="mt-3 flex items-center justify-end gap-2 text-sm text-gray-500"
    >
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
  </AppLayout>
</template>

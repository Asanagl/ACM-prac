<script setup lang="ts">
/**
 * 看板顶部「正在进行的签到」(issue #13)。
 *
 * 自带请求与轮询,放在 DashboardView 的 loading/error 区块【之外】:它的失败不拖垮下面两张统计图,
 * 反过来统计图加载失败也不影响它。
 *
 * 场次标题由管理员输入,签到码虽由服务端生成但同样经 {{ }} 展示:全部走文本插值,
 * 不使用 v-html / innerHTML(Phase 5 的存储型 XSS 即出在把用户文本拼进 HTML 字符串)。
 */
import { computed, ref } from 'vue'

import { apiErrorDetail } from '@/api/errors'
import { listSessions, type SessionItem } from '@/api/sessions'
import { usePolling } from '@/composables/usePolling'
import { ONGOING_POLL_MS, STALE_OPEN_HOURS, isStaleOpen, openedAgoText } from '@/utils/ongoing'
import { formatRate } from '@/utils/tooltip'

const sessions = ref<SessionItem[]>([])
const total = ref(0)
const loaded = ref(false) // 首次请求是否已返回(区分"加载中"与"确实没有")
const error = ref('')
const now = ref(Date.now()) // 每次刷新时更新,让「N 分钟前」与过期判断随轮询前进

async function load() {
  try {
    // size 取上限 100:同时进行的场次通常个位数;超出时用 total 提示,而不是悄悄少显示
    const { data } = await listSessions({ status: 'open', size: 100 })
    // 防版本错配:旧后端不认识 status 参数时会静默忽略并返回全部场次,新前端若照单全收,
    // 已关闭的场次会被标成"正在进行"并附"忘记关闭"警告。这里再核对一次 status;
    // 发现混入时无法知道真实的进行中总数,只能按已过滤出的条数计
    const open = data.items.filter((s) => s.status === 'open')
    sessions.value = open
    total.value = open.length === data.items.length ? data.total : open.length
    error.value = ''
    now.value = Date.now()
  } catch (e) {
    // 失败时保留旧数据(与看板其它部分一致),只亮错误条
    error.value = apiErrorDetail(e, '加载进行中的签到失败')
  } finally {
    loaded.value = true
  }
}

usePolling(load, ONGOING_POLL_MS)

const hidden = computed(() => Math.max(0, total.value - sessions.value.length))

/** 签到率:应到为 0 时为 null(显示「—」),与看板其它处口径一致;超员不截断 */
function rateText(s: SessionItem): string {
  return formatRate({ rate: s.roster_size > 0 ? s.checkin_count / s.roster_size : null })
}
</script>

<template>
  <section class="mt-6 rounded-lg border border-gray-200 bg-white p-5" data-test="ongoing-card">
    <div class="flex items-center justify-between">
      <h2 class="font-semibold">
        正在进行的签到
        <span
          v-if="loaded && total > 0"
          class="ml-2 rounded-full bg-green-100 px-2 py-0.5 text-xs font-medium text-green-700"
          data-test="ongoing-count"
          >{{ total }}</span
        >
      </h2>
      <span class="text-xs text-gray-400">每 {{ ONGOING_POLL_MS / 1000 }} 秒自动刷新</span>
    </div>

    <p
      v-if="error"
      class="mt-3 rounded-md bg-red-50 p-2 text-xs text-red-700"
      role="alert"
      data-test="ongoing-error"
    >
      {{ error }}{{ sessions.length ? '(以下显示的是上次加载的数据)' : '' }}
    </p>

    <p v-if="!loaded" class="py-6 text-center text-sm text-gray-400" data-test="ongoing-loading">
      加载中…
    </p>

    <p
      v-else-if="!sessions.length && !error"
      class="py-6 text-center text-sm text-gray-400"
      data-test="ongoing-empty"
    >
      当前没有进行中的签到。
      <RouterLink to="/sessions" class="text-blue-600 hover:underline">去场次页新建</RouterLink>
    </p>

    <ul v-if="sessions.length" class="mt-3 divide-y divide-gray-100">
      <li
        v-for="s in sessions"
        :key="s.id"
        class="flex flex-wrap items-center justify-between gap-3 py-3"
        data-test="ongoing-row"
      >
        <div class="min-w-0">
          <p class="truncate font-medium text-gray-900" data-test="ongoing-title">{{ s.title }}</p>
          <p class="mt-0.5 text-xs text-gray-500">
            开启于 {{ openedAgoText(s.created_at, now) }} · 已签到
            <b data-test="ongoing-progress">{{ s.checkin_count }} / {{ s.roster_size }}</b>
            <span data-test="ongoing-rate">({{ rateText(s) }})</span>
          </p>
          <p
            v-if="isStaleOpen(s.created_at, now)"
            class="mt-1 text-xs text-amber-600"
            data-test="ongoing-stale"
          >
            已开启超过 {{ STALE_OPEN_HOURS }} 小时,是否忘记关闭?
          </p>
        </div>
        <div class="flex items-center gap-4">
          <span
            class="select-all font-mono text-2xl font-bold tracking-[0.25em] text-blue-700"
            data-test="ongoing-code"
            >{{ s.code }}</span
          >
          <RouterLink :to="`/sessions/${s.id}`" class="text-sm text-blue-600 hover:underline"
            >查看</RouterLink
          >
        </div>
      </li>
    </ul>

    <p v-if="hidden > 0" class="mt-2 text-xs text-gray-500" data-test="ongoing-more">
      还有 {{ hidden }} 个进行中的场次未显示,请到场次页查看。
    </p>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  getLeaderboard,
  getSessionRates,
  type LeaderboardRow,
  type SessionRateRow,
} from '@/api/dashboard'
import { apiErrorDetail } from '@/api/errors'
import { rosterHint } from '@/utils/roster'
import { formatRate, ratePercent, sessionRateTooltip } from '@/utils/tooltip'
import AppLayout from '@/components/AppLayout.vue'
import EChart from '@/components/EChart.vue'
import OngoingSessionsCard from '@/components/OngoingSessionsCard.vue'

const leaderboard = ref<LeaderboardRow[]>([])
const rates = ref<SessionRateRow[]>([])
const loading = ref(true)
const error = ref('')

async function load() {
  loading.value = true
  error.value = ''
  try {
    const [lb, sr] = await Promise.all([getLeaderboard(10), getSessionRates(10)])
    leaderboard.value = lb.data
    rates.value = sr.data
  } catch (e) {
    error.value = apiErrorDetail(e, '加载看板数据失败')
  } finally {
    loading.value = false
  }
}

// 横向条形图:第 1 名在最上面 → y 轴反向;数据按 rank 升序传入即可
const leaderboardOption = computed(() => ({
  grid: { left: 8, right: 36, top: 8, bottom: 8, containLabel: true },
  tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
  xAxis: { type: 'value', minInterval: 1, name: '签到次数' },
  yAxis: {
    type: 'category',
    inverse: true,
    data: leaderboard.value.map((r) => `${r.name}(${r.student_no})`),
  },
  series: [
    {
      type: 'bar',
      data: leaderboard.value.map((r) => r.count),
      label: { show: true, position: 'right' },
      itemStyle: { color: '#2563eb' },
    },
  ],
}))

// 签到率展示(null → "—";>100% 如实显示不截断)见 utils/tooltip.ts 的 pct
const pct = formatRate

// 柱状图:时间正序(旧→新)更符合直觉,后端按新→旧返回,这里反转;null 的场次不画柱
const ratesChronological = computed(() => [...rates.value].reverse())
const ratesOption = computed(() => ({
  grid: { left: 8, right: 16, top: 24, bottom: 8, containLabel: true },
  tooltip: {
    trigger: 'axis',
    axisPointer: { type: 'shadow' },
    formatter: (params: { dataIndex: number }[]) =>
      sessionRateTooltip(ratesChronological.value[params[0]?.dataIndex ?? 0]),
  },
  xAxis: {
    type: 'category',
    data: ratesChronological.value.map((r) => r.title),
    axisLabel: { interval: 0, width: 80, overflow: 'truncate' },
  },
  yAxis: { type: 'value', name: '签到率(%)', min: 0 },
  series: [
    {
      type: 'bar',
      data: ratesChronological.value.map((r) =>
        r.rate === null
          ? null
          : {
              value: ratePercent(r.rate),
              // 超过 100% 说明签到人数大于应到人数(应到人数可能偏小),用红色标出而不是悄悄截断
              itemStyle: { color: r.rate > 1 ? '#dc2626' : '#16a34a' },
            },
      ),
      label: { show: true, position: 'top', formatter: '{c}%' },
    },
  ],
}))

const hasOverflow = computed(() => rates.value.some((r) => r.rate !== null && r.rate > 1))

onMounted(load)
</script>

<template>
  <AppLayout>
    <div class="flex items-center justify-between">
      <h1 class="text-2xl font-bold">数据看板</h1>
      <button
        class="rounded-md border border-gray-300 px-3 py-1.5 text-sm text-gray-600 hover:bg-gray-50 disabled:opacity-50"
        :disabled="loading"
        @click="load"
      >
        {{ loading ? '加载中…' : '刷新' }}
      </button>
    </div>

    <!-- 正在进行的签到:回答"现在"的问题,放在历史统计之前;自带请求与轮询,
         且在下面 loading/error 区块之外,失败互不牵连 -->
    <OngoingSessionsCard />

    <p v-if="error" class="mt-4 rounded-md bg-red-50 p-3 text-sm text-red-700" role="alert">
      {{ error }}{{ leaderboard.length || rates.length ? '(以下显示的是上次加载的数据)' : '' }}
      <button class="ml-2 underline" @click="load">重试</button>
    </p>

    <p v-if="loading && !leaderboard.length && !rates.length && !error" class="mt-6 text-gray-400">
      加载中…
    </p>

    <!-- 错误条与数据并存:刷新失败时保留已加载的旧数据,而不是整页替换成一条错误 -->
    <template v-if="!loading || leaderboard.length || rates.length || error">
      <section class="mt-6 rounded-lg border border-gray-200 bg-white p-5">
        <h2 class="font-semibold">签到排行(前 10)</h2>
        <p class="mt-1 text-xs text-gray-500">
          以学号为准统计,成员被删除后历史签到仍计入;并列时按学号升序。
        </p>
        <p v-if="!leaderboard.length" class="py-10 text-center text-gray-400">还没有任何签到记录</p>
        <EChart
          v-else
          :option="leaderboardOption"
          :height="Math.max(200, leaderboard.length * 36 + 40)"
        />
      </section>

      <section class="mt-6 rounded-lg border border-gray-200 bg-white p-5">
        <h2 class="font-semibold">每场签到率(最近 10 场)</h2>
        <p class="mt-1 text-xs text-gray-500">
          签到率 = 签到人数 ÷
          场次的应到人数。应到人数默认取场次创建时的活跃成员数(之后成员增删不会改变历史场次),
          若创建时名册未导入完整,可在场次详情页修正。
        </p>
        <p v-if="hasOverflow" class="mt-2 rounded bg-red-50 px-3 py-2 text-xs text-red-700">
          红色柱:签到人数超过应到人数,说明应到人数可能偏小(常见于先建场次、后导入名册),按实际值显示,未截断。请在对应场次详情页修正应到人数。
        </p>
        <p v-if="!rates.length" class="py-10 text-center text-gray-400">还没有任何场次</p>
        <template v-else>
          <EChart :option="ratesOption" :height="320" />
          <table class="mt-4 w-full text-left text-sm">
            <thead class="border-b text-gray-500">
              <tr>
                <th class="py-2">场次</th>
                <th class="py-2 text-right">签到</th>
                <th class="py-2 text-right">应到</th>
                <th class="py-2 text-right">签到率</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="r in rates" :key="r.session_id" class="border-b last:border-0">
                <td class="py-2">
                  <RouterLink
                    :to="`/sessions/${r.session_id}`"
                    class="text-blue-600 hover:underline"
                  >
                    {{ r.title }}
                  </RouterLink>
                </td>
                <td class="py-2 text-right">{{ r.checked_in }}</td>
                <td class="py-2 text-right">
                  {{ r.roster_size }}
                  <!-- 应到为 0 / 超员时给出提示并指向修正入口,而不是只标红 -->
                  <RouterLink
                    v-if="rosterHint(r)"
                    :to="`/sessions/${r.session_id}`"
                    :title="rosterHint(r)?.text"
                    class="ml-1 text-xs text-amber-600 hover:underline"
                    >修正</RouterLink
                  >
                </td>
                <td
                  class="py-2 text-right font-medium"
                  :class="r.rate !== null && r.rate > 1 ? 'text-red-600' : ''"
                >
                  {{ pct(r) }}
                </td>
              </tr>
            </tbody>
          </table>
        </template>
      </section>
    </template>
  </AppLayout>
</template>

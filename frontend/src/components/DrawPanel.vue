<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'

import {
  createDraw,
  getDrawDetail,
  listDraws,
  type DrawDetail,
  type DrawResult,
  type DrawSummary,
} from '@/api/draws'
import { apiErrorDetail } from '@/api/errors'

const props = defineProps<{
  sessionId: number
  /** 当前已签到人数,用于前置提示与上限;抽签成功/外部刷新后由父组件更新 */
  checkinTotal: number
}>()

const n = ref<number | null>(1)
const busy = ref(false)
const error = ref('')
const latest = ref<DrawResult | null>(null)
const history = ref<DrawSummary[]>([])
const historyTotal = ref(0)
const historyPage = ref(1)
const loadingMore = ref(false)
const detail = ref<DrawDetail | null>(null)
const detailBusy = ref(false)

// 重新从第 1 页加载(首次进入 / 新抽签后 / 切换场次);翻页用 loadMore 追加
async function loadHistory() {
  try {
    const { data } = await listDraws(props.sessionId, { page: 1 })
    history.value = data.items
    historyTotal.value = data.total
    historyPage.value = 1
  } catch (e) {
    error.value = apiErrorDetail(e, '加载抽签历史失败')
  }
}

async function loadMore() {
  if (loadingMore.value) return
  loadingMore.value = true
  try {
    const { data } = await listDraws(props.sessionId, { page: historyPage.value + 1 })
    // 按 draw_id 去重追加:翻页期间若有新抽签插入,偏移会错位,可能带来重复项
    const seen = new Set(history.value.map((h) => h.draw_id))
    history.value = [...history.value, ...data.items.filter((h) => !seen.has(h.draw_id))]
    historyTotal.value = data.total
    historyPage.value += 1
  } catch (e) {
    error.value = apiErrorDetail(e, '加载更多历史失败')
  } finally {
    loadingMore.value = false
  }
}

async function onDraw() {
  if (busy.value) return
  error.value = ''
  // 前端只做体验层校验;权威校验在后端(409 空池 / 422 越界)
  if (n.value === null || !Number.isInteger(n.value) || n.value < 1) {
    error.value = '请输入至少为 1 的整数'
    return
  }
  if (props.checkinTotal === 0) {
    error.value = '该场次还没有人签到,无法抽签'
    return
  }
  if (n.value > props.checkinTotal) {
    error.value = `抽取人数不能超过已签到人数(${props.checkinTotal})`
    return
  }
  busy.value = true
  try {
    const { data } = await createDraw(props.sessionId, n.value)
    latest.value = data
    detail.value = null
    await loadHistory()
  } catch (e) {
    // 后端的 409/422 文案直接展示:池在前端与后端之间可能已变化(有人补签/场次被删)
    error.value = apiErrorDetail(e, '抽签失败')
  } finally {
    busy.value = false
  }
}

async function onShowDetail(h: DrawSummary) {
  if (detail.value?.draw_id === h.draw_id) {
    detail.value = null // 再点一次收起
    return
  }
  detailBusy.value = true
  try {
    const { data } = await getDrawDetail(h.draw_id)
    detail.value = data
  } catch (e) {
    error.value = apiErrorDetail(e, '加载复查信息失败')
  } finally {
    detailBusy.value = false
  }
}

function fmt(iso: string): string {
  return new Date(iso).toLocaleString()
}

onMounted(loadHistory)
watch(() => props.sessionId, loadHistory)
</script>

<template>
  <section class="mt-6 rounded-lg border border-gray-200 bg-white p-6">
    <h2 class="text-lg font-semibold">抽签</h2>
    <p class="mt-1 text-sm text-gray-500">
      从已签到的 <b>{{ checkinTotal }}</b> 人中随机抽取,不重复。每次抽签的随机种子由服务端生成,
      并连同当时的名单一起保存,可随时复查。
    </p>

    <form class="mt-4 flex flex-wrap items-center gap-3" @submit.prevent="onDraw">
      <label class="text-sm text-gray-700" for="draw-n">抽取人数</label>
      <input
        id="draw-n"
        v-model.number="n"
        type="number"
        min="1"
        :max="Math.max(checkinTotal, 1)"
        step="1"
        class="w-24 rounded-md border border-gray-300 px-3 py-1.5 text-sm focus:border-blue-500 focus:outline-none"
      />
      <button
        type="submit"
        :disabled="busy"
        class="rounded-md bg-blue-600 px-5 py-1.5 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
      >
        {{ busy ? '抽签中…' : '开始抽签' }}
      </button>
    </form>

    <p v-if="error" class="mt-3 rounded-md bg-red-50 p-2 text-sm text-red-700" role="alert">
      {{ error }}
    </p>

    <!-- 本次结果 -->
    <div v-if="latest" class="mt-5 rounded-lg border border-blue-200 bg-blue-50 p-4">
      <p class="text-sm font-medium text-blue-900">
        本次抽中 {{ latest.results.length }} 人(池 {{ latest.pool_size }} 人)
      </p>
      <ol class="mt-3 grid gap-2 sm:grid-cols-2">
        <li
          v-for="w in latest.results"
          :key="w.position"
          class="flex items-baseline gap-3 rounded-md bg-white px-4 py-3 shadow-sm"
        >
          <span class="w-6 text-right text-sm text-gray-400">{{ w.position }}</span>
          <span class="text-xl font-bold text-gray-900">{{ w.name }}</span>
          <span class="font-mono text-sm text-gray-500">{{ w.student_no }}</span>
        </li>
      </ol>
    </div>

    <!-- 历史与复查 -->
    <div v-if="history.length" class="mt-6">
      <h3 class="text-sm font-semibold text-gray-700">抽签历史(共 {{ historyTotal }} 次)</h3>
      <ul class="mt-2 divide-y divide-gray-100 rounded-lg border border-gray-200">
        <li v-for="h in history" :key="h.draw_id" class="px-4 py-3 text-sm">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <span>
              {{ fmt(h.created_at) }} · 抽 {{ h.n }} / 池 {{ h.pool_size }}:
              <span class="text-gray-700">{{ h.results.map((w) => w.name).join('、') }}</span>
            </span>
            <button
              class="text-blue-600 hover:underline disabled:opacity-50"
              :disabled="detailBusy"
              @click="onShowDetail(h)"
            >
              {{ detail?.draw_id === h.draw_id ? '收起复查信息' : '复查信息' }}
            </button>
          </div>

          <div
            v-if="detail?.draw_id === h.draw_id"
            class="mt-3 rounded-md bg-gray-50 p-3 text-xs text-gray-600"
          >
            <p>
              算法:<code class="font-mono">{{ detail.algorithm }}</code>
            </p>
            <p class="mt-1 break-all">
              随机种子:<code class="font-mono select-all">{{ detail.seed }}</code>
            </p>
            <p class="mt-1">
              复现方法:对名单中每人计算 <code class="font-mono">SHA-256("种子|学号")</code>(UTF-8,
              学号原样不 trim),按 64 位十六进制摘要升序取前 {{ detail.n }} 个,与上方名单应完全一致;
              名单顺序不影响结果。
            </p>
            <details class="mt-2">
              <summary class="cursor-pointer text-gray-500">
                抽签时刻的名单快照({{ detail.pool_snapshot.length }} 人)
              </summary>
              <p class="mt-1 font-mono break-all">
                {{ detail.pool_snapshot.map((m) => m.student_no).join(', ') }}
              </p>
            </details>
          </div>
        </li>
      </ul>
      <button
        v-if="history.length < historyTotal"
        class="mt-3 w-full rounded-md border border-gray-300 py-2 text-sm text-gray-600 hover:bg-gray-50 disabled:opacity-50"
        :disabled="loadingMore"
        @click="loadMore"
      >
        {{ loadingMore ? '加载中…' : `加载更多(已显示 ${history.length} / ${historyTotal})` }}
      </button>
    </div>
  </section>
</template>

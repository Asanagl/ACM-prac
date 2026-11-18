<script setup lang="ts">
import { ref, watch } from 'vue'
import { useRoute } from 'vue-router'

import { fetchPublicSession, submitCheckin, type PublicSession } from '@/api/checkin'
import { apiErrorDetail } from '@/api/errors'

// 公开页:成员无账号,凭 签到码 + 学号 签到(路由守卫与 401 拦截均已豁免本页)
const route = useRoute()
const code = ref(typeof route.query.code === 'string' ? route.query.code.toUpperCase() : '')
const studentNo = ref(localStorage.getItem('acm_last_student_no') ?? '')
const sessionInfo = ref<PublicSession | null>(null)
const result = ref<{ kind: 'ok' | 'duplicate' | 'error'; text: string } | null>(null)
const busy = ref(false)

// 输入签到码后防抖查询场次名,让成员提交前确认场次;查不到不打扰,提交时给统一错误
let timer: number | undefined
watch(code, (v) => {
  sessionInfo.value = null
  window.clearTimeout(timer)
  const c = v.trim().toUpperCase()
  if (c.length < 4) return
  timer = window.setTimeout(async () => {
    try {
      const { data } = await fetchPublicSession(c)
      if (code.value.trim().toUpperCase() === c) sessionInfo.value = data
    } catch {
      /* 查询失败静默,提交时统一报错 */
    }
  }, 300)
})

async function onSubmit() {
  if (busy.value || !code.value.trim() || !studentNo.value.trim()) return
  busy.value = true
  result.value = null
  try {
    const { data } = await submitCheckin(code.value.trim(), studentNo.value.trim())
    localStorage.setItem('acm_last_student_no', studentNo.value.trim())
    const time = new Date(data.checked_in_at).toLocaleTimeString()
    result.value =
      data.status === 'ok'
        ? { kind: 'ok', text: `签到成功 · ${data.session_title} · ${time}` }
        : { kind: 'duplicate', text: `你已签过到 · ${data.session_title} · ${time}` }
  } catch (e) {
    result.value = { kind: 'error', text: apiErrorDetail(e, '签到失败,请联系现场负责人') }
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <main class="flex min-h-screen items-center justify-center bg-gray-100 p-4">
    <form class="w-full max-w-md rounded-xl bg-white p-8 shadow" @submit.prevent="onSubmit">
      <h1 class="text-center text-xl font-bold text-gray-900">ACM 训练签到</h1>
      <p class="mt-1 text-center text-sm text-gray-500">输入现场公布的签到码与你的学号</p>

      <label class="mt-6 block text-sm font-medium text-gray-700" for="code">签到码</label>
      <input
        id="code"
        v-model="code"
        required
        maxlength="16"
        autocomplete="off"
        autocapitalize="characters"
        spellcheck="false"
        placeholder="如 ABCD2345"
        class="mt-1 w-full rounded-md border border-gray-300 px-3 py-3 text-center font-mono text-2xl tracking-[0.3em] uppercase focus:border-blue-500 focus:outline-none"
      />
      <p v-if="sessionInfo" class="mt-2 text-center text-sm text-gray-600">
        {{ sessionInfo.title }}
        <span
          class="ml-1 rounded-full px-2 py-0.5 text-xs font-medium"
          :class="sessionInfo.status === 'open' ? 'bg-green-100 text-green-700' : 'bg-gray-200 text-gray-600'"
        >
          {{ sessionInfo.status === 'open' ? '签到中' : '已关闭' }}
        </span>
      </p>

      <label class="mt-4 block text-sm font-medium text-gray-700" for="student-no">学号</label>
      <input
        id="student-no"
        v-model="studentNo"
        required
        maxlength="32"
        autocomplete="off"
        inputmode="numeric"
        placeholder="你的学号"
        class="mt-1 w-full rounded-md border border-gray-300 px-3 py-3 text-center font-mono text-lg focus:border-blue-500 focus:outline-none"
      />

      <p
        v-if="result"
        class="mt-4 rounded-md p-3 text-center text-sm font-medium"
        :class="{
          'bg-green-50 text-green-700': result.kind === 'ok',
          'bg-blue-50 text-blue-700': result.kind === 'duplicate',
          'bg-red-50 text-red-700': result.kind === 'error',
        }"
        role="status"
      >
        {{ result.text }}
      </p>

      <button
        type="submit"
        :disabled="busy"
        class="mt-6 w-full rounded-md bg-blue-600 px-4 py-3 text-base font-medium text-white transition hover:bg-blue-700 disabled:opacity-50"
      >
        {{ busy ? '签到中…' : '签到' }}
      </button>
    </form>
  </main>
</template>

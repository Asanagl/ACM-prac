<script setup lang="ts">
import { onUnmounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'

import {
  fetchPublicSession,
  submitCheckin,
  type ClientInfo,
  type PublicSession,
} from '@/api/checkin'
import { apiErrorDetail } from '@/api/errors'
import { degradeGeoReport, getDeviceId, isMobileOrTabletUA, requestLocation } from '@/utils/device'

// 公开页:成员无账号,凭 签到码 + 学号 签到(路由守卫与 401 拦截均已豁免本页)
const route = useRoute()
// 预填值来自 URL,可能带空格/超长/非法字符:统一去空格、转大写并截断到后端允许的 16 位
const CODE_RE = /^[A-Za-z0-9]{4,16}$/
function normalizeCode(raw: unknown): string {
  return typeof raw === 'string' ? raw.trim().toUpperCase().slice(0, 16) : ''
}
const code = ref(normalizeCode(route.query.code))
// 隐私模式 / 禁用存储时 localStorage 可能抛错,不能因此让签到页白屏
function readLastStudentNo(): string {
  try {
    return localStorage.getItem('acm_last_student_no') ?? ''
  } catch {
    return ''
  }
}
const studentNo = ref(readLastStudentNo())
const sessionInfo = ref<PublicSession | null>(null)
const result = ref<{ kind: 'ok' | 'duplicate' | 'error'; text: string } | null>(null)
const busy = ref(false)

// 强制电脑签到(维护者决定,issue #15):这里只是体验提示,真正的拦截在服务端(403)。
// UA 可伪造、手机「请求桌面版」也会发电脑 UA,所以这不是安全边界。
const mobileBlocked = isMobileOrTabletUA(navigator.userAgent)

// 输入签到码后防抖查询场次名,让成员提交前确认场次;查不到不打扰,提交时给统一错误
let timer: number | undefined
// immediate:扫码进入(?code=XXXX)时初始值也要查询一次,否则成员看不到场次标题(issue #18)
watch(
  code,
  (v) => {
    sessionInfo.value = null
    window.clearTimeout(timer)
    const c = v.trim().toUpperCase()
    // 手机/平板不能签到,不必替它查询(也避免占用同 IP 的公开端点额度);
    // 格式非法的码不发无意义请求(后端只会 422)
    if (mobileBlocked || !CODE_RE.test(c)) return
    timer = window.setTimeout(async () => {
      try {
        const { data } = await fetchPublicSession(c)
        if (code.value.trim().toUpperCase() === c) sessionInfo.value = data
      } catch {
        /* 查询失败静默,提交时统一报错 */
      }
    }, 300)
  },
  { immediate: true },
)

// 防抖定时器属于组件,卸载时必须清掉:否则「扫码后立刻离开」还会打出一次请求
onUnmounted(() => window.clearTimeout(timer))

async function onSubmit() {
  if (mobileBlocked || busy.value || !code.value.trim() || !studentNo.value.trim()) return
  busy.value = true
  result.value = null
  try {
    // 定位只在点击提交后(用户手势内)申请,且无论授权/拒绝/超时/不支持都不阻塞签到:
    // requestLocation 永远 resolve,最长等 5 秒
    // 越界数值降级为「不可用」,避免被后端 422 拒绝(定位问题不能阻塞签到)
    const geo = degradeGeoReport(await requestLocation())
    const client: ClientInfo = { device_id: getDeviceId(), ...geo }
    const { data } = await submitCheckin(code.value.trim(), studentNo.value.trim(), client)
    try {
      localStorage.setItem('acm_last_student_no', studentNo.value.trim())
    } catch {
      /* 存不了就算了,不影响签到结果 */
    }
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

      <p
        v-if="mobileBlocked"
        class="mt-4 rounded-md bg-amber-50 p-3 text-center text-sm font-medium text-amber-800"
        role="alert"
        data-test="desktop-only"
      >
        请使用电脑签到。检测到你正在使用手机或平板,本系统的签到只支持电脑浏览器。
      </p>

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
          :class="
            sessionInfo.status === 'open'
              ? 'bg-green-100 text-green-700'
              : 'bg-gray-200 text-gray-600'
          "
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
        :disabled="busy || mobileBlocked"
        class="mt-6 w-full rounded-md bg-blue-600 px-4 py-3 text-base font-medium text-white transition hover:bg-blue-700 disabled:opacity-50"
      >
        {{ busy ? '签到中…' : '签到' }}
      </button>

      <!-- 隐私告知:常驻显示,在成员点击签到之前就能看到。写明记录什么、谁能看、不授权也能签到,
           并如实说明定位精度有限(电脑多靠 Wi-Fi/IP 推算,不是手机 GPS) -->
      <p class="mt-4 text-xs leading-relaxed text-gray-500" data-test="privacy-notice">
        <b>隐私说明:</b>为核对签到真实性,点击签到时会记录你的设备信息(系统与浏览器)、网络
        IP、一个保存在本浏览器里的随机设备标识,以及你授权后的大致位置(电脑上的定位通常只能精确到数百米甚至数公里,仅供参考)。
        仅协会管理员可以查看,并可随时从本系统中清除。<b>不授权定位也能正常签到。</b>
      </p>
    </form>
  </main>
</template>

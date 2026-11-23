import { onBeforeUnmount, onMounted } from 'vue'

/**
 * 组件级轮询:挂载时立即执行一次并按间隔重复,卸载时清理。
 *
 * 三条保证(都有测试):
 * 1. **不叠加**:上一次 task 还没返回时,到点的 tick 直接跳过。后端慢时若照常叠加请求,
 *    请求会越堆越多,把本来就慢的后端压得更慢;也避免旧响应晚于新响应回来而覆盖新数据
 * 2. **隐藏即暂停**:标签页在后台(document.hidden)时不请求;重新可见时立即刷新一次,
 *    不用等下一个间隔,否则用户切回来先看到最长 intervalMs 的旧数据
 * 3. **卸载即停**:清定时器、摘监听,且卸载后不再发起新请求
 *
 * task 自己负责处理错误并更新界面状态;这里吞掉异常只是为了不让一次失败中断后续轮询。
 *
 * ⚠ 隐含前提:task 必须最终 settle。`inFlight` 只在 task 返回后复位,若 task 的 Promise 永不 settle,
 * 轮询会永久停止且无任何提示。当前由 `api/http.ts` 的 axios `timeout: 10000` 保证请求最迟 10 秒
 * 失败返回;如果有人去掉那个超时,这里的"不叠加"守卫就会变成死锁点。
 */
export function usePolling(task: () => Promise<unknown>, intervalMs: number) {
  let timer: number | undefined
  let inFlight = false
  let stopped = false

  async function run(): Promise<void> {
    if (stopped || inFlight) return
    inFlight = true
    try {
      await task()
    } catch {
      /* task 自己处理错误;这里确保一次失败不会中断后续轮询 */
    } finally {
      inFlight = false
    }
  }

  function onTick() {
    if (!document.hidden) void run()
  }

  function onVisibilityChange() {
    if (!document.hidden) void run()
  }

  onMounted(() => {
    void run()
    timer = window.setInterval(onTick, intervalMs)
    document.addEventListener('visibilitychange', onVisibilityChange)
  })

  onBeforeUnmount(() => {
    stopped = true
    window.clearInterval(timer)
    document.removeEventListener('visibilitychange', onVisibilityChange)
  })

  return { refresh: run }
}

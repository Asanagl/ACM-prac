// @vitest-environment jsdom
/**
 * usePolling:不叠加 / 隐藏即暂停 / 重新可见立即刷新 / 卸载即停 / 失败不中断后续轮询。
 *
 * 用 fake timers 确定性地推进时间;document.hidden 在 jsdom 里是只读 getter,
 * 通过 defineProperty 覆盖来模拟标签页切到后台。
 */
import { mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h } from 'vue'

import { usePolling } from './usePolling'

const INTERVAL = 10_000
let hidden = false

function setHidden(v: boolean) {
  hidden = v
  document.dispatchEvent(new Event('visibilitychange'))
}

function host(task: () => Promise<unknown>) {
  let refresh: (() => Promise<void>) | undefined
  const Comp = defineComponent({
    setup() {
      refresh = usePolling(task, INTERVAL).refresh
      return () => h('div')
    },
  })
  return { wrapper: mount(Comp), refresh: () => refresh!() }
}

beforeEach(() => {
  vi.useFakeTimers()
  hidden = false
  Object.defineProperty(document, 'hidden', { configurable: true, get: () => hidden })
})
afterEach(() => {
  vi.useRealTimers()
})

describe('usePolling', () => {
  it('挂载时立即执行一次,之后每个间隔一次', async () => {
    const task = vi.fn().mockResolvedValue(undefined)
    host(task)
    await vi.advanceTimersByTimeAsync(0)
    expect(task).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(INTERVAL)
    expect(task).toHaveBeenCalledTimes(2)
    await vi.advanceTimersByTimeAsync(INTERVAL * 3)
    expect(task).toHaveBeenCalledTimes(5)
  })

  it('【不叠加】上一次未返回时,到点的 tick 被跳过;返回后下一个 tick 恢复', async () => {
    let release: () => void = () => {}
    const task = vi.fn(() => new Promise<void>((r) => (release = r)))
    host(task)
    await vi.advanceTimersByTimeAsync(0)
    expect(task).toHaveBeenCalledTimes(1) // 首次请求挂起中
    await vi.advanceTimersByTimeAsync(INTERVAL * 3) // 三个 tick 都应被跳过
    expect(task).toHaveBeenCalledTimes(1)
    release()
    await vi.advanceTimersByTimeAsync(0)
    await vi.advanceTimersByTimeAsync(INTERVAL)
    expect(task).toHaveBeenCalledTimes(2)
  })

  it('【隐藏即暂停】页面隐藏期间到点的 tick 不发请求', async () => {
    const task = vi.fn().mockResolvedValue(undefined)
    host(task)
    await vi.advanceTimersByTimeAsync(0)
    setHidden(true)
    await vi.advanceTimersByTimeAsync(INTERVAL * 5)
    expect(task).toHaveBeenCalledTimes(1) // 只有挂载时那一次
  })

  it('【重新可见立即刷新一次】不必等下一个间隔', async () => {
    const task = vi.fn().mockResolvedValue(undefined)
    host(task)
    await vi.advanceTimersByTimeAsync(0)
    setHidden(true)
    await vi.advanceTimersByTimeAsync(INTERVAL * 5)
    setHidden(false)
    await vi.advanceTimersByTimeAsync(0) // 没有推进一个完整间隔
    expect(task).toHaveBeenCalledTimes(2)
  })

  it('变为隐藏本身不触发请求(visibilitychange 到 hidden 时不刷新)', async () => {
    const task = vi.fn().mockResolvedValue(undefined)
    host(task)
    await vi.advanceTimersByTimeAsync(0)
    setHidden(true)
    await vi.advanceTimersByTimeAsync(0)
    expect(task).toHaveBeenCalledTimes(1)
  })

  it('【卸载即停】卸载后不再请求,也不再响应 visibilitychange', async () => {
    const task = vi.fn().mockResolvedValue(undefined)
    const { wrapper } = host(task)
    await vi.advanceTimersByTimeAsync(0)
    wrapper.unmount()
    await vi.advanceTimersByTimeAsync(INTERVAL * 5)
    setHidden(true)
    setHidden(false)
    await vi.advanceTimersByTimeAsync(0)
    expect(task).toHaveBeenCalledTimes(1)
  })

  it('【不泄漏】卸载后没有残留定时器', async () => {
    // 只看"请求次数"测不出这个:卸载后 stopped=true 已让回调直接返回,定时器却仍留在事件循环里。
    // 变异验证(去掉 clearInterval)时发现这个缺口,所以直接断言定时器数量回到挂载前。
    const before = vi.getTimerCount()
    const { wrapper } = host(vi.fn().mockResolvedValue(undefined))
    await vi.advanceTimersByTimeAsync(0)
    expect(vi.getTimerCount()).toBe(before + 1) // 挂载时设置的那一个轮询定时器
    wrapper.unmount()
    expect(vi.getTimerCount()).toBe(before)
  })

  it('【不泄漏】卸载时摘掉 visibilitychange 监听,且摘的是当初加的同一个函数', () => {
    // 同上:去掉 removeEventListener 后,回调因 stopped 直接返回,行为上看不出,但监听器泄漏了。
    const add = vi.spyOn(document, 'addEventListener')
    const remove = vi.spyOn(document, 'removeEventListener')
    try {
      const { wrapper } = host(vi.fn().mockResolvedValue(undefined))
      const added = add.mock.calls.filter(([type]) => type === 'visibilitychange')
      expect(added.length).toBe(1)
      wrapper.unmount()
      const removed = remove.mock.calls.filter(([type]) => type === 'visibilitychange')
      expect(removed.length).toBe(1)
      expect(removed[0][1]).toBe(added[0][1]) // 必须是同一个函数引用,摘错函数等于没摘
    } finally {
      add.mockRestore()
      remove.mockRestore()
    }
  })

  it('卸载后手动 refresh 也不再执行', async () => {
    const task = vi.fn().mockResolvedValue(undefined)
    const { wrapper, refresh } = host(task)
    await vi.advanceTimersByTimeAsync(0)
    wrapper.unmount()
    await refresh()
    expect(task).toHaveBeenCalledTimes(1)
  })

  it('【失败不中断后续轮询】task 抛错后下一个间隔照常执行', async () => {
    const task = vi.fn().mockRejectedValueOnce(new Error('boom')).mockResolvedValue(undefined)
    host(task)
    await vi.advanceTimersByTimeAsync(0)
    expect(task).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(INTERVAL)
    expect(task).toHaveBeenCalledTimes(2)
  })

  it('手动 refresh 立即执行,且同样遵守「不叠加」', async () => {
    let release: () => void = () => {}
    const task = vi.fn(() => new Promise<void>((r) => (release = r)))
    const { refresh } = host(task)
    await vi.advanceTimersByTimeAsync(0)
    void refresh() // 首次未返回,手动刷新应被跳过
    await vi.advanceTimersByTimeAsync(0)
    expect(task).toHaveBeenCalledTimes(1)
    release()
  })
})

describe('usePolling:审阅 PR #14 补强', () => {
  it('【F2】重新可见时若上一次请求仍在途,不再叠加一次', async () => {
    let release: () => void = () => {}
    const task = vi.fn(() => new Promise<void>((r) => (release = r)))
    host(task)
    await vi.advanceTimersByTimeAsync(0)
    expect(task).toHaveBeenCalledTimes(1) // 在途
    setHidden(true)
    setHidden(false) // 切走又切回,此时第一次请求仍未返回
    await vi.advanceTimersByTimeAsync(0)
    expect(task).toHaveBeenCalledTimes(1)
    release()
  })

  it('【F2】手动 refresh 不受页面可见性限制(用户点了就该执行)', async () => {
    const task = vi.fn().mockResolvedValue(undefined)
    const { refresh } = host(task)
    await vi.advanceTimersByTimeAsync(0)
    setHidden(true)
    await refresh()
    expect(task).toHaveBeenCalledTimes(2)
  })
})

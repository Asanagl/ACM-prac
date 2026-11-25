// @vitest-environment jsdom
/**
 * 请求超时必须存在且有限。
 *
 * usePolling 的"不叠加"守卫(inFlight 只在 task 返回后复位)隐含依赖这一点:若请求可以永不返回,
 * 轮询会永久停止且无任何提示。此前只有 usePolling.ts 里的一段注释守着,删掉超时没有任何测试变红
 * (PR #14 审阅 F3)。
 */
import type { AxiosAdapter } from 'axios'
import { afterEach, describe, expect, it, vi } from 'vitest'

import http from './http'

const okAdapter: AxiosAdapter = async (config) => ({
  data: { ok: true },
  status: 200,
  statusText: 'OK',
  headers: {},
  config,
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('http 实例', () => {
  it('设置了有限的正超时(usePolling 的不叠加守卫依赖它保证请求最终 settle)', () => {
    const t = http.defaults.timeout
    expect(typeof t).toBe('number')
    expect(t).toBeGreaterThan(0)
    expect(t).toBeLessThanOrEqual(30_000)
  })
  it('【隐私模式】localStorage 读取抛错时请求仍能发出(不只是页面不崩)', async () => {
    // 请求拦截器要读 token。浏览器「阻止所有 Cookie/存储」时 getItem 会抛 SecurityError;
    // 此前未加保护,所有 API 请求都会在这里被拒,签到实际不可用(审阅 M3)。
    vi.stubGlobal('localStorage', {
      getItem: () => {
        throw new DOMException('access denied', 'SecurityError')
      },
      removeItem: () => {
        throw new DOMException('access denied', 'SecurityError')
      },
    })
    const res = await http.get('/health', { adapter: okAdapter })
    expect(res.data).toEqual({ ok: true })
  })
})

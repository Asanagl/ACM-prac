// @vitest-environment jsdom
/**
 * 请求超时必须存在且有限。
 *
 * usePolling 的"不叠加"守卫(inFlight 只在 task 返回后复位)隐含依赖这一点:若请求可以永不返回,
 * 轮询会永久停止且无任何提示。此前只有 usePolling.ts 里的一段注释守着,删掉超时没有任何测试变红
 * (PR #14 审阅 F3)。
 */
import { describe, expect, it } from 'vitest'

import http from './http'

describe('http 实例', () => {
  it('设置了有限的正超时(usePolling 的不叠加守卫依赖它保证请求最终 settle)', () => {
    const t = http.defaults.timeout
    expect(typeof t).toBe('number')
    expect(t).toBeGreaterThan(0)
    expect(t).toBeLessThanOrEqual(30_000)
  })
})

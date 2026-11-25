// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'

import { safeGet, safeRemove } from './storage'

afterEach(() => vi.unstubAllGlobals())

describe('safeGet', () => {
  it('正常读取', () => {
    vi.stubGlobal('localStorage', { getItem: () => 'tok' })
    expect(safeGet('k')).toBe('tok')
  })

  it('存储抛错(隐私模式)→ null,不抛出', () => {
    vi.stubGlobal('localStorage', {
      getItem: () => {
        throw new DOMException('access denied', 'SecurityError')
      },
    })
    expect(safeGet('k')).toBeNull()
  })
})

describe('safeRemove', () => {
  it('正常删除', () => {
    const removeItem = vi.fn()
    vi.stubGlobal('localStorage', { removeItem })
    safeRemove('k')
    expect(removeItem).toHaveBeenCalledWith('k')
  })

  it('存储抛错 → 吞掉(清除失败不改变调用方的错误处理)', () => {
    vi.stubGlobal('localStorage', {
      removeItem: () => {
        throw new DOMException('access denied', 'SecurityError')
      },
    })
    expect(() => safeRemove('k')).not.toThrow()
  })
})

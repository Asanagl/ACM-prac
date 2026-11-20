import { describe, expect, it } from 'vitest'

import { parseRosterInput, rosterHint } from './roster'

describe('rosterHint', () => {
  it('应到人数为 0:提示补充,而不是说数据异常', () => {
    const h = rosterHint({ roster_size: 0, checked_in: 4, rate: null })
    expect(h?.kind).toBe('empty')
    expect(h?.text).toContain('请在场次详情补充应到人数')
    expect(h?.text).not.toContain('异常')
  })

  it('签到超过应到:归因于「应到人数可能偏小」并指向修正入口,不甩锅给数据', () => {
    const h = rosterHint({ roster_size: 5, checked_in: 12, rate: 2.4 })
    expect(h?.kind).toBe('low')
    expect(h?.text).toContain('应到人数可能偏小')
    expect(h?.text).toContain('修正')
    expect(h?.text).not.toContain('异常')
    expect(h?.text).not.toContain('创建后才新增')
  })

  it('正常(≤100%)不提示;恰好 100% 也不提示', () => {
    expect(rosterHint({ roster_size: 5, checked_in: 3, rate: 0.6 })).toBeNull()
    expect(rosterHint({ roster_size: 5, checked_in: 5, rate: 1 })).toBeNull()
  })

  it('没人签到但名册非空:0%,不提示', () => {
    expect(rosterHint({ roster_size: 5, checked_in: 0, rate: 0 })).toBeNull()
  })
})

describe('parseRosterInput', () => {
  it('合法非负整数,含 0(0 是合法声明,不能被当成"没填")', () => {
    expect(parseRosterInput('0')).toBe(0)
    expect(parseRosterInput('42')).toBe(42)
    expect(parseRosterInput('  7 ')).toBe(7)
  })
  it('空串 / 小数 / 负数 / 非数字 / 科学计数法 → null', () => {
    for (const bad of ['', '  ', '1.5', '-1', 'x', '1e3', '0x10', '+3', '１２'])
      expect(parseRosterInput(bad), bad).toBeNull()
  })
  it('数值上是整数、但写法带小数点的输入也拒绝(3.0 / 5. / 7.00)', () => {
    // 只测 '1.5' 分辨不出"正则被放宽"这类退化:1.5 会被后面的 Number.isSafeInteger 挡住。
    // 真正只能由正则挡住的是 3.0 这类 —— 变异验证(放宽正则为 /^[\d.]+$/)时发现的缺口。
    for (const bad of ['3.0', '5.', '7.00', '0.0']) expect(parseRosterInput(bad), bad).toBeNull()
  })
  it('超过 PG int4 上限 → null(与后端 le=2147483647 一致)', () => {
    expect(parseRosterInput('2147483647')).toBe(2147483647)
    expect(parseRosterInput('2147483648')).toBeNull()
    expect(parseRosterInput('99999999999999999999')).toBeNull()
  })
})

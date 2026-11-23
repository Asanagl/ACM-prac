import { describe, expect, it } from 'vitest'

import { ONGOING_POLL_MS, STALE_OPEN_HOURS, isStaleOpen, openedAgoText } from './ongoing'

const NOW = Date.parse('2026-11-20T12:00:00Z')
const ago = (ms: number) => new Date(NOW - ms).toISOString()
const MIN = 60_000
const HOUR = 60 * MIN
const DAY = 24 * HOUR

describe('常量', () => {
  it('默认值:10 秒轮询、24 小时过期(是默认值不是需求,改动应是有意的)', () => {
    expect(ONGOING_POLL_MS).toBe(10_000)
    expect(STALE_OPEN_HOURS).toBe(24)
  })
})

describe('isStaleOpen', () => {
  it('刚好 24 小时【不算】过期(严格大于),多 1 毫秒才算', () => {
    expect(isStaleOpen(ago(24 * HOUR), NOW)).toBe(false)
    expect(isStaleOpen(ago(24 * HOUR + 1), NOW)).toBe(true)
  })
  it('1 小时、23 小时 59 分:不过期', () => {
    expect(isStaleOpen(ago(HOUR), NOW)).toBe(false)
    expect(isStaleOpen(ago(24 * HOUR - MIN), NOW)).toBe(false)
  })
  it('几天前:过期', () => expect(isStaleOpen(ago(3 * DAY), NOW)).toBe(true))
  it('创建时间在未来(时钟偏差):不报过期', () => {
    expect(isStaleOpen(new Date(NOW + 5 * HOUR).toISOString(), NOW)).toBe(false)
  })
  it('无法解析的时间:不报过期,也不抛错', () => {
    expect(isStaleOpen('not-a-date', NOW)).toBe(false)
    expect(isStaleOpen('', NOW)).toBe(false)
  })
})

describe('openedAgoText', () => {
  it('刚刚 / 分钟 / 小时 / 天 四档,边界处向下取整', () => {
    expect(openedAgoText(ago(0), NOW)).toBe('刚刚')
    expect(openedAgoText(ago(59_999), NOW)).toBe('刚刚')
    expect(openedAgoText(ago(MIN), NOW)).toBe('1 分钟前')
    expect(openedAgoText(ago(59 * MIN + 59_000), NOW)).toBe('59 分钟前')
    expect(openedAgoText(ago(HOUR), NOW)).toBe('1 小时前')
    expect(openedAgoText(ago(23 * HOUR + 59 * MIN), NOW)).toBe('23 小时前')
    expect(openedAgoText(ago(DAY), NOW)).toBe('1 天前')
    expect(openedAgoText(ago(10 * DAY + 5 * HOUR), NOW)).toBe('10 天前')
  })
  it('未来时间按「刚刚」,无法解析返回空串(不显示而不是显示 NaN)', () => {
    expect(openedAgoText(new Date(NOW + HOUR).toISOString(), NOW)).toBe('刚刚')
    expect(openedAgoText('garbage', NOW)).toBe('')
  })
  it('过期阈值与文案的衔接:恰好 24 小时显示「1 天前」但仍不报过期', () => {
    // 两个函数边界不同(文案是 >=1 天,过期是 >24h),这里把这个已知的细微差别锁住,
    // 避免有人把其中一个"顺手对齐"后悄悄改变行为
    expect(openedAgoText(ago(24 * HOUR), NOW)).toBe('1 天前')
    expect(isStaleOpen(ago(24 * HOUR), NOW)).toBe(false)
  })
})

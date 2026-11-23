// @vitest-environment jsdom
/**
 * 「正在进行的签到」卡片(issue #13)。
 *
 * mock 掉 API 层;用 fake timers 控制轮询与"现在"(过期提示依赖当前时间)。
 */
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { SessionItem } from '@/api/sessions'

const { listSessions } = vi.hoisted(() => ({ listSessions: vi.fn() }))
vi.mock('@/api/sessions', () => ({ listSessions }))

import OngoingSessionsCard from './OngoingSessionsCard.vue'

const NOW = Date.parse('2026-11-20T12:00:00Z')
const HOUR = 3_600_000

const sess = (over: Partial<SessionItem> = {}): SessionItem => ({
  id: 1,
  title: '周三训练',
  code: 'ABCD2345',
  status: 'open',
  scheduled_at: null,
  created_at: new Date(NOW - HOUR).toISOString(),
  roster_size: 5,
  checkin_count: 3,
  ...over,
})
const page = (items: SessionItem[], total = items.length) => ({
  data: { items, total, page: 1, size: 100 },
})

const mountCard = () =>
  mount(OngoingSessionsCard, {
    global: { stubs: { RouterLink: { props: ['to'], template: '<a :href="to"><slot /></a>' } } },
  })

beforeEach(() => {
  vi.useFakeTimers()
  vi.setSystemTime(NOW)
  listSessions.mockReset()
  Object.defineProperty(document, 'hidden', { configurable: true, get: () => false })
})
afterEach(() => {
  vi.useRealTimers()
})

describe('渲染', () => {
  it('只请求 status=open(size=100),不请求其它状态', async () => {
    listSessions.mockResolvedValue(page([sess()]))
    mountCard()
    await flushPromises()
    expect(listSessions).toHaveBeenCalledWith({ status: 'open', size: 100 })
  })

  it('每个进行中的场次一行:标题 / 大字签到码 / 已签到÷应到 / 签到率 / 查看链接', async () => {
    listSessions.mockResolvedValue(page([sess({ id: 7, checkin_count: 3, roster_size: 5 })]))
    const w = mountCard()
    await flushPromises()
    expect(w.findAll('[data-test="ongoing-row"]').length).toBe(1)
    expect(w.find('[data-test="ongoing-title"]').text()).toBe('周三训练')
    expect(w.find('[data-test="ongoing-code"]').text()).toBe('ABCD2345')
    expect(w.find('[data-test="ongoing-progress"]').text()).toBe('3 / 5')
    expect(w.find('[data-test="ongoing-rate"]').text()).toContain('60.0%')
    expect(w.find('a[href="/sessions/7"]').exists()).toBe(true)
    expect(w.find('[data-test="ongoing-count"]').text()).toBe('1')
  })

  it('开启时间显示为相对时间', async () => {
    listSessions.mockResolvedValue(
      page([sess({ created_at: new Date(NOW - 5 * 60_000).toISOString() })]),
    )
    const w = mountCard()
    await flushPromises()
    expect(w.text()).toContain('5 分钟前')
  })

  it('应到为 0:签到率显示「—」而不是除零/NaN;超员不截断', async () => {
    listSessions.mockResolvedValue(
      page([
        sess({ id: 1, roster_size: 0, checkin_count: 4 }),
        sess({ id: 2, roster_size: 2, checkin_count: 5 }),
      ]),
    )
    const w = mountCard()
    await flushPromises()
    const rates = w.findAll('[data-test="ongoing-rate"]').map((r) => r.text())
    expect(rates[0]).toContain('—')
    expect(rates[0]).not.toContain('NaN')
    expect(rates[1]).toContain('250.0%')
  })
})

describe('状态', () => {
  it('首次加载中显示「加载中…」,不闪出空态', async () => {
    let release: (v: unknown) => void = () => {}
    listSessions.mockReturnValue(new Promise((r) => (release = r)))
    const w = mountCard()
    await flushPromises()
    expect(w.find('[data-test="ongoing-loading"]').exists()).toBe(true)
    expect(w.find('[data-test="ongoing-empty"]').exists()).toBe(false)
    release(page([]))
    await flushPromises()
    expect(w.find('[data-test="ongoing-loading"]').exists()).toBe(false)
    expect(w.find('[data-test="ongoing-empty"]').exists()).toBe(true)
  })

  it('没有进行中的签到:空态 + 指向场次页的入口,无计数徽标', async () => {
    listSessions.mockResolvedValue(page([]))
    const w = mountCard()
    await flushPromises()
    expect(w.find('[data-test="ongoing-empty"]').text()).toContain('当前没有进行中的签到')
    expect(w.find('a[href="/sessions"]').exists()).toBe(true)
    expect(w.find('[data-test="ongoing-count"]').exists()).toBe(false)
  })

  it('首次请求失败:显示错误条,不显示空态(不能把"失败"说成"没有")', async () => {
    listSessions.mockRejectedValue(new Error('network'))
    const w = mountCard()
    await flushPromises()
    expect(w.find('[data-test="ongoing-error"]').exists()).toBe(true)
    expect(w.find('[data-test="ongoing-empty"]').exists()).toBe(false)
  })

  it('【刷新失败保留旧数据】错误条与旧行并存并说明', async () => {
    listSessions.mockResolvedValueOnce(page([sess({ title: '旧数据场次' })]))
    const w = mountCard()
    await flushPromises()
    expect(w.text()).toContain('旧数据场次')

    listSessions.mockRejectedValue(new Error('network'))
    await vi.advanceTimersByTimeAsync(10_000)
    await flushPromises()
    expect(w.find('[data-test="ongoing-error"]').text()).toContain('上次加载的数据')
    expect(w.text()).toContain('旧数据场次')
    expect(w.findAll('[data-test="ongoing-row"]').length).toBe(1)
  })

  it('失败后下一次轮询成功:错误条消失、数据更新', async () => {
    listSessions.mockRejectedValueOnce(new Error('network')).mockResolvedValue(page([sess()]))
    const w = mountCard()
    await flushPromises()
    expect(w.find('[data-test="ongoing-error"]').exists()).toBe(true)
    await vi.advanceTimersByTimeAsync(10_000)
    await flushPromises()
    expect(w.find('[data-test="ongoing-error"]').exists()).toBe(false)
    expect(w.findAll('[data-test="ongoing-row"]').length).toBe(1)
  })

  it('total 超过已显示条数:提示还有 N 个未显示,而不是悄悄少显示', async () => {
    listSessions.mockResolvedValue(page([sess({ id: 1 }), sess({ id: 2 })], 7))
    const w = mountCard()
    await flushPromises()
    expect(w.find('[data-test="ongoing-more"]').text()).toContain('还有 5 个')
    expect(w.find('[data-test="ongoing-count"]').text()).toBe('7')
  })

  it('total 等于已显示条数:不显示「还有」', async () => {
    listSessions.mockResolvedValue(page([sess()]))
    const w = mountCard()
    await flushPromises()
    expect(w.find('[data-test="ongoing-more"]').exists()).toBe(false)
  })
})

describe('忘记关闭的提示', () => {
  it('开启超过 24 小时:出现提示;未超过:没有', async () => {
    listSessions.mockResolvedValue(
      page([
        sess({ id: 1, title: '昨天的', created_at: new Date(NOW - 25 * HOUR).toISOString() }),
        sess({ id: 2, title: '今天的', created_at: new Date(NOW - 2 * HOUR).toISOString() }),
      ]),
    )
    const w = mountCard()
    await flushPromises()
    const rows = w.findAll('[data-test="ongoing-row"]')
    expect(rows[0].find('[data-test="ongoing-stale"]').text()).toContain('是否忘记关闭')
    expect(rows[1].find('[data-test="ongoing-stale"]').exists()).toBe(false)
  })

  it('随时间推进:23 小时的场次在轮询时跨过 24 小时后出现提示(now 随刷新前进)', async () => {
    listSessions.mockResolvedValue(
      page([sess({ created_at: new Date(NOW - 23.99 * HOUR).toISOString() })]),
    )
    const w = mountCard()
    await flushPromises()
    expect(w.find('[data-test="ongoing-stale"]').exists()).toBe(false)
    vi.setSystemTime(NOW + 2 * HOUR) // 时间过去 2 小时
    await vi.advanceTimersByTimeAsync(10_000)
    await flushPromises()
    expect(w.find('[data-test="ongoing-stale"]').exists()).toBe(true)
  })
})

describe('XSS(场次标题是管理员输入)', () => {
  it('标题含 HTML:按文字显示,不生成任何元素', async () => {
    const evil = '<img src=x onerror="window.__pwned=1"><script>alert(1)</script>'
    listSessions.mockResolvedValue(page([sess({ title: evil })]))
    const w = mountCard()
    await flushPromises()
    expect(w.find('img').exists()).toBe(false)
    expect(w.find('script').exists()).toBe(false)
    expect(w.find('[data-test="ongoing-title"]').text()).toBe(evil)
    expect((window as unknown as { __pwned?: number }).__pwned).toBeUndefined()
  })

  it('签到码同样按文字显示', async () => {
    listSessions.mockResolvedValue(page([sess({ code: '<b>X</b>' })]))
    const w = mountCard()
    await flushPromises()
    expect(w.find('[data-test="ongoing-code"] b').exists()).toBe(false)
    expect(w.find('[data-test="ongoing-code"]').text()).toBe('<b>X</b>')
  })
})

describe('轮询接入', () => {
  it('到间隔再请求一次;卸载后不再请求', async () => {
    listSessions.mockResolvedValue(page([sess()]))
    const w = mountCard()
    await flushPromises()
    expect(listSessions).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(10_000)
    expect(listSessions).toHaveBeenCalledTimes(2)
    w.unmount()
    await vi.advanceTimersByTimeAsync(60_000)
    expect(listSessions).toHaveBeenCalledTimes(2)
  })

  it('轮询刷新后行内数据更新(签到人数增长)', async () => {
    listSessions
      .mockResolvedValueOnce(page([sess({ checkin_count: 3 })]))
      .mockResolvedValue(page([sess({ checkin_count: 4 })]))
    const w = mountCard()
    await flushPromises()
    expect(w.find('[data-test="ongoing-progress"]').text()).toBe('3 / 5')
    await vi.advanceTimersByTimeAsync(10_000)
    await flushPromises()
    expect(w.find('[data-test="ongoing-progress"]').text()).toBe('4 / 5')
  })
})

describe('审阅 PR #14 补强', () => {
  it('【F1 版本错配】后端未升级、忽略 status 参数时:混入的已关闭场次不显示,计数按进行中算', async () => {
    // 旧后端对未知查询参数一律忽略,会把全部场次(含 closed)原样返回
    listSessions.mockResolvedValue(
      page(
        [
          sess({ id: 1, title: '进行中A', status: 'open' }),
          sess({ id: 2, title: '早已关闭', status: 'closed' }),
          sess({ id: 3, title: '进行中B', status: 'open' }),
        ],
        3,
      ),
    )
    const w = mountCard()
    await flushPromises()
    expect(w.text()).not.toContain('早已关闭')
    expect(w.findAll('[data-test="ongoing-row"]').length).toBe(2)
    expect(w.find('[data-test="ongoing-count"]').text()).toBe('2')
    expect(w.find('[data-test="ongoing-more"]').exists()).toBe(false)
  })

  it('【F1】全是已关闭场次(旧后端):显示空态而不是一屏"正在进行"', async () => {
    listSessions.mockResolvedValue(page([sess({ status: 'closed' })], 1))
    const w = mountCard()
    await flushPromises()
    expect(w.find('[data-test="ongoing-empty"]').exists()).toBe(true)
    expect(w.find('[data-test="ongoing-count"]').exists()).toBe(false)
  })

  it('【F2】首次请求失败后"加载中…"必须消失(错误条与加载中不并存)', async () => {
    listSessions.mockRejectedValue(new Error('network'))
    const w = mountCard()
    await flushPromises()
    expect(w.find('[data-test="ongoing-loading"]').exists()).toBe(false)
  })

  it('【F2】首次失败时不说"以下显示的是上次加载的数据"(根本没有上次的数据)', async () => {
    listSessions.mockRejectedValue(new Error('network'))
    const w = mountCard()
    await flushPromises()
    expect(w.find('[data-test="ongoing-error"]').text()).not.toContain('上次加载的数据')
  })

  it('【F2】total 小于已显示条数(两次查询之间有场次被关闭):不出现"还有 -N 个"', async () => {
    listSessions.mockResolvedValue(page([sess({ id: 1 }), sess({ id: 2 })], 1))
    const w = mountCard()
    await flushPromises()
    expect(w.find('[data-test="ongoing-more"]').exists()).toBe(false)
  })
})

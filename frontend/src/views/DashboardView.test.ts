// @vitest-environment jsdom
/**
 * 看板的加载 / 错误 / 重试状态流转(Phase 5 审阅 D.3)。
 *
 * 要验证的行为:
 *  - 首次加载失败 → 只显示错误条(没有旧数据可留)
 *  - 【刷新失败时保留旧数据】:此前 `v-if error ... v-else` 会把已加载的图表整页替换成一条错误
 *  - 点「重试」后错误条消失、数据恢复
 *
 * mock 掉 API 层与 EChart:EChart 在 jsdom 里没有渲染意义,这里要测的是状态逻辑,不是图表。
 */
import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { LeaderboardRow, SessionRateRow } from '@/api/dashboard'

const { getLeaderboard, getSessionRates } = vi.hoisted(() => ({
  getLeaderboard: vi.fn(),
  getSessionRates: vi.fn(),
}))
vi.mock('@/api/dashboard', () => ({ getLeaderboard, getSessionRates }))
vi.mock('@/components/EChart.vue', () => ({
  default: { name: 'EChart', template: '<div data-test="echart" />' },
}))
vi.mock('@/components/AppLayout.vue', () => ({
  default: { name: 'AppLayout', template: '<div><slot /></div>' },
}))
// 「正在进行的签到」卡片自带请求与轮询,有自己的测试(OngoingSessionsCard.test.ts)。
// 这里必须 mock 掉:否则它会发真实请求,且卡片自己的「加载中…」文案会污染本文件对
// 看板主体「加载中」的断言(此前就因同类原因出过一次断言被无关文字满足的问题)。
vi.mock('@/components/OngoingSessionsCard.vue', () => ({
  default: { name: 'OngoingSessionsCard', template: '<div data-test="ongoing-stub" />' },
}))

import DashboardView from './DashboardView.vue'

const lb: LeaderboardRow[] = [{ rank: 1, student_no: 'S1', name: '甲', count: 3 }]
const sr: SessionRateRow[] = [
  {
    session_id: 7,
    title: '周三训练',
    scheduled_at: null,
    created_at: '2026-11-19T00:00:00Z',
    checked_in: 3,
    roster_size: 5,
    rate: 0.6,
  },
]
const ok = () => {
  getLeaderboard.mockResolvedValue({ data: lb })
  getSessionRates.mockResolvedValue({ data: sr })
}
const fail = () => {
  getLeaderboard.mockRejectedValue(new Error('network'))
  getSessionRates.mockRejectedValue(new Error('network'))
}

const mountView = () =>
  mount(DashboardView, { global: { stubs: { RouterLink: { template: '<a><slot /></a>' } } } })

beforeEach(() => {
  getLeaderboard.mockReset()
  getSessionRates.mockReset()
})

describe('DashboardView 状态流转', () => {
  it('成功加载:显示两张图与数据表,无错误条', async () => {
    ok()
    const w = mountView()
    await flushPromises()
    expect(w.findAll('[data-test="echart"]').length).toBe(2)
    expect(w.text()).toContain('周三训练')
    expect(w.find('[role="alert"]').exists()).toBe(false)
  })

  it('首次加载失败:只有错误条,没有图表(无旧数据可保留)', async () => {
    fail()
    const w = mountView()
    await flushPromises()
    expect(w.find('[role="alert"]').exists()).toBe(true)
    expect(w.findAll('[data-test="echart"]').length).toBe(0)
    expect(w.text()).not.toContain('上次加载的数据')
  })

  it('【回归】刷新失败时保留已加载的旧数据,错误条与数据并存并说明', async () => {
    ok()
    const w = mountView()
    await flushPromises()
    expect(w.findAll('[data-test="echart"]').length).toBe(2)

    fail() // 之后刷新失败
    await w.find('button').trigger('click') // 顶部「刷新」按钮
    await flushPromises()

    expect(w.find('[role="alert"]').exists()).toBe(true)
    expect(w.text()).toContain('上次加载的数据')
    expect(w.findAll('[data-test="echart"]').length).toBe(2) // 旧图表仍在
    expect(w.text()).toContain('周三训练') // 旧数据仍在
  })

  it('点「重试」后:恢复成功,错误条消失', async () => {
    fail()
    const w = mountView()
    await flushPromises()
    expect(w.find('[role="alert"]').exists()).toBe(true)

    ok()
    await w.find('[role="alert"] button').trigger('click')
    await flushPromises()
    expect(w.find('[role="alert"]').exists()).toBe(false)
    expect(w.findAll('[data-test="echart"]').length).toBe(2)
  })

  it('加载中(首次、尚无数据)显示"加载中…",不闪出空态文案', async () => {
    let release: (v: unknown) => void = () => {}
    const gate = new Promise((r) => (release = r))
    getLeaderboard.mockReturnValue(gate.then(() => ({ data: lb })))
    getSessionRates.mockReturnValue(gate.then(() => ({ data: sr })))
    const w = mountView()
    await flushPromises()
    // 不能只断言 text() 含"加载中…":顶栏「刷新」按钮在 loading 时也显示这三个字,会让断言被
    // 按钮满足(变异验证发现:删掉正文里的加载提示,这条断言仍然通过)。要精确定位正文的提示段落。
    const body = w.findAll('p').map((p) => p.text())
    expect(body).toContain('加载中…')
    expect(w.text()).not.toContain('还没有任何签到记录')
    release(null)
    await flushPromises()
    expect(w.text()).not.toContain('还没有任何签到记录')
    expect(w.text()).toContain('周三训练')
  })

  it('应到人数为 0 / 超员的场次:行内出现「修正」入口;正常场次没有', async () => {
    getLeaderboard.mockResolvedValue({ data: lb })
    getSessionRates.mockResolvedValue({
      data: [
        { ...sr[0], session_id: 1, title: '正常', roster_size: 5, checked_in: 3, rate: 0.6 },
        { ...sr[0], session_id: 2, title: '空名册', roster_size: 0, checked_in: 4, rate: null },
        { ...sr[0], session_id: 3, title: '超员', roster_size: 2, checked_in: 5, rate: 2.5 },
      ],
    })
    const w = mountView()
    await flushPromises()
    const rows = w.findAll('tbody tr')
    const byTitle = (t: string) => rows.find((r) => r.text().includes(t))!
    expect(byTitle('正常').text()).not.toContain('修正')
    expect(byTitle('空名册').text()).toContain('修正')
    expect(byTitle('超员').text()).toContain('修正')
  })
})

describe('DashboardView 与「正在进行的签到」卡片的集成', () => {
  // 卡片本身有独立的 17 个组件测试;这里在把它 mock 成桩的前提下,只验证【集成】:
  // 此前删掉 DashboardView 里的卡片,全部测试仍是绿的,挂载这件事完全没有测试守着。
  it('看板挂载了卡片', async () => {
    ok()
    const w = mountView()
    await flushPromises()
    expect(w.find('[data-test="ongoing-stub"]').exists()).toBe(true)
  })

  it('卡片位于两张统计图之前(回答"现在"的问题应在历史统计之上)', async () => {
    ok()
    const w = mountView()
    await flushPromises()
    const html = w.html()
    const ongoing = html.indexOf('data-test="ongoing-stub"')
    const firstChart = html.indexOf('data-test="echart"')
    expect(ongoing).toBeGreaterThanOrEqual(0)
    expect(firstChart).toBeGreaterThan(ongoing)
  })

  it('【失败互不牵连】看板统计加载失败时,卡片仍然渲染', async () => {
    fail()
    const w = mountView()
    await flushPromises()
    expect(w.find('[role="alert"]').exists()).toBe(true) // 统计部分确实失败了
    expect(w.find('[data-test="ongoing-stub"]').exists()).toBe(true) // 卡片不受影响
  })

  it('统计还在首次加载中时,卡片已经渲染(不被"加载中…"的区块吞掉)', async () => {
    let release: (v: unknown) => void = () => {}
    const gate = new Promise((r) => (release = r))
    getLeaderboard.mockReturnValue(gate.then(() => ({ data: lb })))
    getSessionRates.mockReturnValue(gate.then(() => ({ data: sr })))
    const w = mountView()
    await flushPromises()
    expect(w.find('[data-test="ongoing-stub"]').exists()).toBe(true)
    release(null)
    await flushPromises()
  })
})

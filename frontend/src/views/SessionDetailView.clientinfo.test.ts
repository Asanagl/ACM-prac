// @vitest-environment jsdom
/**
 * 场次详情页签到名单里的客户端信息(issue #15):展示 / 可疑标记 / 一键清除。
 *
 * UA、IP 等都是客户端可控输入,比场次标题更危险——全部必须按文字显示。
 */
import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { CheckinItem, SessionItem } from '@/api/sessions'

const { getSession, listCheckins, patchSession, regenerateCode, clearClientInfo } = vi.hoisted(
  () => ({
    getSession: vi.fn(),
    listCheckins: vi.fn(),
    patchSession: vi.fn(),
    regenerateCode: vi.fn(),
    clearClientInfo: vi.fn(),
  }),
)
vi.mock('@/api/sessions', () => ({
  getSession,
  listCheckins,
  patchSession,
  regenerateCode,
  clearClientInfo,
}))
vi.mock('vue-router', () => ({ useRoute: () => ({ params: { id: '7' } }) }))
vi.mock('@/components/AppLayout.vue', () => ({
  default: { name: 'AppLayout', template: '<div><slot /></div>' },
}))
vi.mock('@/components/DrawPanel.vue', () => ({
  default: { name: 'DrawPanel', template: '<div data-test="draw" />' },
}))

import SessionDetailView from './SessionDetailView.vue'

const sess = (): SessionItem => ({
  id: 7,
  title: '周三训练',
  code: 'ABCD2345',
  status: 'open',
  scheduled_at: null,
  created_at: '2026-11-25T00:00:00Z',
  roster_size: 10,
  checkin_count: 3,
})
const row = (over: Partial<CheckinItem> = {}): CheckinItem => ({
  id: 1,
  student_no: '1001',
  name: '甲',
  created_at: '2026-11-25T08:00:00Z',
  ip: null,
  user_agent: null,
  os: null,
  browser: null,
  device_id: null,
  geo_lat: null,
  geo_lng: null,
  geo_accuracy_m: null,
  geo_status: null,
  shared_device_count: null,
  shared_ip_count: null,
  ...over,
})
const page = (items: CheckinItem[]) => ({
  data: { items, total: items.length, page: 1, size: 20 },
})

const mountView = () =>
  mount(SessionDetailView, { global: { stubs: { RouterLink: { template: '<a><slot /></a>' } } } })
const rows = (w: ReturnType<typeof mountView>) => w.findAll('[data-test="checkin-row"]')

beforeEach(() => {
  for (const f of [getSession, listCheckins, patchSession, regenerateCode, clearClientInfo])
    f.mockReset()
  getSession.mockResolvedValue({ data: sess() })
  listCheckins.mockResolvedValue(page([]))
})

describe('客户端信息展示', () => {
  it('显示 系统·浏览器 / IP / 位置(含精度)/ 设备标识前 8 位', async () => {
    listCheckins.mockResolvedValue(
      page([
        row({
          os: 'Windows',
          browser: 'Chrome 130',
          ip: '10.1.2.3',
          device_id: '3f2504e0-4f89-41d3-9a0c-0305e82c3301',
          geo_status: 'granted',
          geo_lat: 31.2304,
          geo_lng: 121.4737,
          geo_accuracy_m: 2500,
          shared_device_count: 1,
          shared_ip_count: 1,
        }),
      ]),
    )
    const w = mountView()
    await flushPromises()
    const t = rows(w)[0]!.text()
    expect(t).toContain('Windows · Chrome 130')
    expect(t).toContain('10.1.2.3')
    expect(t).toContain('31.2304')
    expect(t).toContain('±2500')
    expect(t).toContain('3f2504e0')
    expect(t).not.toContain('3f2504e0-4f89') // 完整标识不在界面上铺开
  })

  it('旧数据 / 未带 client 的签到:各列显示「—」,不出现 null / undefined', async () => {
    listCheckins.mockResolvedValue(page([row()]))
    const w = mountView()
    await flushPromises()
    const t = rows(w)[0]!.text()
    expect(t).not.toMatch(/null|undefined|NaN/)
    expect(t.match(/—/g)?.length ?? 0).toBeGreaterThanOrEqual(4)
    expect(w.find('[data-test="suspect-flag"]').exists()).toBe(false)
  })

  it('定位被拒绝等状态以文字说明', async () => {
    listCheckins.mockResolvedValue(page([row({ geo_status: 'denied', ip: '10.0.0.1' })]))
    const w = mountView()
    await flushPromises()
    expect(rows(w)[0]!.text()).toContain('拒绝')
  })
})

describe('可疑标记', () => {
  it('同一设备 ≥2 个学号 → 该行高亮并写明「线索,非定论」', async () => {
    listCheckins.mockResolvedValue(
      page([
        row({ id: 1, student_no: '1001', device_id: 'a'.repeat(8) + '-x', shared_device_count: 2 }),
        row({ id: 2, student_no: '1002', device_id: 'a'.repeat(8) + '-x', shared_device_count: 2 }),
        row({ id: 3, student_no: '1003', device_id: 'b'.repeat(8) + '-x', shared_device_count: 1 }),
      ]),
    )
    const w = mountView()
    await flushPromises()
    const rs = rows(w)
    expect(rs.map((r) => r.attributes('data-suspect'))).toEqual(['true', 'true', 'false'])
    const flag = rs[0]!.get('[data-test="suspect-flag"]')
    expect(flag.text()).toContain('线索')
    expect(flag.text()).not.toMatch(/已确认|作弊/)
    expect(rs[2]!.find('[data-test="suspect-flag"]').exists()).toBe(false)
  })

  it('【不误报】同 IP 但设备各不相同:不高亮、不标可疑,只给弱提示', async () => {
    listCheckins.mockResolvedValue(
      page([
        row({ id: 1, ip: '10.0.0.1', shared_device_count: 1, shared_ip_count: 30 }),
        row({
          id: 2,
          student_no: '1002',
          ip: '10.0.0.1',
          shared_device_count: 1,
          shared_ip_count: 30,
        }),
      ]),
    )
    const w = mountView()
    await flushPromises()
    for (const r of rows(w)) {
      expect(r.attributes('data-suspect')).toBe('false')
      expect(r.find('[data-test="suspect-flag"]').exists()).toBe(false)
      expect(r.get('[data-test="weak-flag"]').text()).toContain('30')
    }
    expect(w.find('[data-test="suspect-summary"]').exists()).toBe(false)
  })

  it('有可疑行时顶部汇总出现,含条数与「线索」;没有时不出现', async () => {
    listCheckins.mockResolvedValue(
      page([
        row({ id: 1, shared_device_count: 3 }),
        row({ id: 2, shared_device_count: 3 }),
        row({ id: 3, shared_device_count: 3 }),
        row({ id: 4, shared_device_count: 1 }),
      ]),
    )
    const w = mountView()
    await flushPromises()
    const s = w.get('[data-test="suspect-summary"]').text()
    expect(s).toContain('3')
    expect(s).toContain('线索')
  })
})

describe('一键清除', () => {
  const withInfo = () =>
    listCheckins.mockResolvedValue(page([row({ ip: '10.0.0.1', device_id: 'x'.repeat(36) })]))

  it('点击后先出现二次确认,【不】直接调用接口', async () => {
    withInfo()
    const w = mountView()
    await flushPromises()
    await w.get('[data-test="clear-btn"]').trigger('click')
    expect(clearClientInfo).not.toHaveBeenCalled()
    const confirm = w.get('[data-test="clear-confirm"]')
    expect(confirm.text()).toContain('不可撤销')
    expect(confirm.text()).toContain('签到记录本身会保留')
  })

  it('取消 → 确认框消失,不调用接口', async () => {
    withInfo()
    const w = mountView()
    await flushPromises()
    await w.get('[data-test="clear-btn"]').trigger('click')
    await w.get('[data-test="clear-cancel"]').trigger('click')
    expect(w.find('[data-test="clear-confirm"]').exists()).toBe(false)
    expect(clearClientInfo).not.toHaveBeenCalled()
  })

  it('确认 → 调用 clearClientInfo(场次 id)、重新拉取名单、显示清除条数', async () => {
    withInfo()
    clearClientInfo.mockResolvedValue({ data: { cleared: 5 } })
    const w = mountView()
    await flushPromises()
    const before = listCheckins.mock.calls.length
    listCheckins.mockResolvedValue(page([row()])) // 清除后服务端返回全 null
    await w.get('[data-test="clear-btn"]').trigger('click')
    await w.get('[data-test="clear-ok"]').trigger('click')
    await flushPromises()
    expect(clearClientInfo).toHaveBeenCalledWith(7)
    expect(listCheckins.mock.calls.length).toBeGreaterThan(before)
    expect(w.get('[data-test="clear-result"]').text()).toContain('5')
    expect(w.find('[data-test="clear-confirm"]').exists()).toBe(false)
    expect(rows(w)[0]!.text()).not.toContain('10.0.0.1')
  })

  it('接口失败 → 显示错误,不声称已清除', async () => {
    withInfo()
    clearClientInfo.mockRejectedValue(new Error('network'))
    const w = mountView()
    await flushPromises()
    await w.get('[data-test="clear-btn"]').trigger('click')
    await w.get('[data-test="clear-ok"]').trigger('click')
    await flushPromises()
    expect(w.find('[data-test="clear-result"]').exists()).toBe(false)
    expect(w.get('[role="alert"]').text()).toContain('清除失败')
  })

  it('清除进行中重复点击确认只调用一次', async () => {
    withInfo()
    let release: (v: unknown) => void = () => {}
    clearClientInfo.mockReturnValue(new Promise((r) => (release = r)))
    const w = mountView()
    await flushPromises()
    await w.get('[data-test="clear-btn"]').trigger('click')
    const ok = w.get('[data-test="clear-ok"]')
    // 三次点击在【同一次 DOM 更新之前】触发:此时按钮的 disabled 还没生效,
    // 能真正验证处理函数里的 clearBusy 守卫(此前 await 每次点击,只有 disabled 在挡,测试空转)
    const clicks = [ok.trigger('click'), ok.trigger('click'), ok.trigger('click')]
    release({ data: { cleared: 1 } })
    await Promise.all(clicks)
    await flushPromises()
    expect(clearClientInfo).toHaveBeenCalledTimes(1)
  })
})

describe('XSS(UA / IP / 浏览器串是客户端可控输入)', () => {
  it('含 HTML 的字段按文字显示,不生成元素', async () => {
    const evil = '<img src=x onerror="window.__pwned=1">'
    listCheckins.mockResolvedValue(
      page([
        row({
          os: evil,
          browser: evil,
          ip: evil,
          user_agent: evil,
          device_id: evil,
          geo_status: evil,
          shared_device_count: 2,
        }),
      ]),
    )
    const w = mountView()
    await flushPromises()
    expect(w.find('tbody img').exists()).toBe(false)
    expect((window as unknown as { __pwned?: number }).__pwned).toBeUndefined()
    expect(rows(w)[0]!.text()).toContain('<img')
  })
})

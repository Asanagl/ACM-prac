// @vitest-environment jsdom
/**
 * 场次详情页「应到人数」编辑(issue #11)。
 *
 * 这是口径缺陷的 UI 出口:创建时固化的应到人数在"先建场次、再导入名册"时偏小甚至为 0,
 * 而有抽签记录的场次又删不掉重建,所以必须能在这里修正。
 */
import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { SessionItem } from '@/api/sessions'

const { getSession, listCheckins, patchSession, regenerateCode } = vi.hoisted(() => ({
  getSession: vi.fn(),
  listCheckins: vi.fn(),
  patchSession: vi.fn(),
  regenerateCode: vi.fn(),
}))
vi.mock('@/api/sessions', () => ({
  getSession,
  listCheckins,
  patchSession,
  regenerateCode,
  clearClientInfo: vi.fn(),
}))
vi.mock('vue-router', () => ({ useRoute: () => ({ params: { id: '7' } }) }))
vi.mock('@/components/AppLayout.vue', () => ({
  default: { name: 'AppLayout', template: '<div><slot /></div>' },
}))
vi.mock('@/components/DrawPanel.vue', () => ({
  default: { name: 'DrawPanel', template: '<div data-test="draw" />' },
}))

import SessionDetailView from './SessionDetailView.vue'

const sess = (over: Partial<SessionItem> = {}): SessionItem => ({
  id: 7,
  title: '周三训练',
  code: 'ABCD2345',
  status: 'open',
  scheduled_at: null,
  created_at: '2026-11-19T00:00:00Z',
  roster_size: 0,
  checkin_count: 4,
  ...over,
})

const mountView = () =>
  mount(SessionDetailView, { global: { stubs: { RouterLink: { template: '<a><slot /></a>' } } } })

const input = (w: ReturnType<typeof mountView>) => w.find('#roster-size')
const submit = (w: ReturnType<typeof mountView>) =>
  w.find('form[class*="flex-wrap"]').trigger('submit')

beforeEach(() => {
  for (const f of [getSession, listCheckins, patchSession, regenerateCode]) f.mockReset()
  listCheckins.mockResolvedValue({ data: { items: [], total: 4, page: 1, size: 20 } })
})

describe('应到人数编辑', () => {
  it('加载后输入框回显当前应到人数', async () => {
    getSession.mockResolvedValue({ data: sess({ roster_size: 12 }) })
    const w = mountView()
    await flushPromises()
    expect((input(w).element as HTMLInputElement).value).toBe('12')
  })

  it('核心场景:应到为 0 → 显示提示 → 修正为 8 → 调用 PATCH 且只传 roster_size', async () => {
    getSession.mockResolvedValue({ data: sess({ roster_size: 0 }) })
    patchSession.mockResolvedValue({ data: sess({ roster_size: 8 }) })
    const w = mountView()
    await flushPromises()
    expect(w.text()).toContain('创建时名册为空')

    await input(w).setValue('8')
    await submit(w)
    await flushPromises()

    expect(patchSession).toHaveBeenCalledTimes(1)
    expect(patchSession).toHaveBeenCalledWith(7, { roster_size: 8 }) // 只传这一个字段,不夹带 title/status
    expect(w.text()).toContain('应到人数已修正为 8')
    expect((input(w).element as HTMLInputElement).value).toBe('8')
    expect(w.text()).not.toContain('创建时名册为空')
  })

  it('0 是合法值:输入 0 能提交(不被当成"没填")', async () => {
    getSession.mockResolvedValue({ data: sess({ roster_size: 5 }) })
    patchSession.mockResolvedValue({ data: sess({ roster_size: 0 }) })
    const w = mountView()
    await flushPromises()
    await input(w).setValue('0')
    await submit(w)
    await flushPromises()
    expect(patchSession).toHaveBeenCalledWith(7, { roster_size: 0 })
  })

  it.each(['', '  ', '-1', '1.5', 'abc', '1e3', '2147483648'])(
    '非法输入 %j:不发请求并给出提示',
    async (bad) => {
      getSession.mockResolvedValue({ data: sess({ roster_size: 5 }) })
      const w = mountView()
      await flushPromises()
      await input(w).setValue(bad)
      await submit(w)
      await flushPromises()
      expect(patchSession).not.toHaveBeenCalled()
      expect(w.find('[class*="bg-red-50"]').text()).toContain('必须是 0 到 2147483647 之间的整数')
    },
  )

  it('后端拒绝(422)时展示错误且输入框保留用户输入', async () => {
    getSession.mockResolvedValue({ data: sess({ roster_size: 5 }) })
    patchSession.mockRejectedValue({
      isAxiosError: true,
      response: { data: { detail: [{ msg: 'Input should be less than or equal to 2147483647' }] } },
    })
    const w = mountView()
    await flushPromises()
    await input(w).setValue('99')
    await submit(w)
    await flushPromises()
    expect(w.find('[class*="bg-red-50"]').exists()).toBe(true)
    expect((input(w).element as HTMLInputElement).value).toBe('99')
  })

  it('已签到人数超过应到人数:显示"可能偏小"的提示;未超过则不显示', async () => {
    getSession.mockResolvedValue({ data: sess({ roster_size: 2, checkin_count: 4 }) })
    let w = mountView()
    await flushPromises()
    expect(w.text()).toContain('应到人数可能偏小')

    getSession.mockResolvedValue({ data: sess({ roster_size: 10, checkin_count: 4 }) })
    w = mountView()
    await flushPromises()
    expect(w.text()).not.toContain('应到人数可能偏小')
  })

  it('保存中按钮禁用,防止重复提交', async () => {
    getSession.mockResolvedValue({ data: sess({ roster_size: 5 }) })
    let release: (v: unknown) => void = () => {}
    patchSession.mockReturnValue(new Promise((r) => (release = r)))
    const w = mountView()
    await flushPromises()
    await input(w).setValue('9')
    await submit(w)
    await submit(w) // 连点第二次
    await flushPromises()
    expect(patchSession).toHaveBeenCalledTimes(1)
    release({ data: sess({ roster_size: 9 }) })
    await flushPromises()
  })
})

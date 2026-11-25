// @vitest-environment jsdom
/**
 * 公开签到页(issue #15):隐私告知 / 强制电脑 / 定位与设备标识上报。
 *
 * 核心保证:定位只是「线索」,无论授权、拒绝、超时、不支持,都【不能阻塞签到】;
 * 定位只在用户点击提交之后才申请(页面一打开就弹授权框既打扰又缺乏上下文)。
 */
import { flushPromises, mount } from '@vue/test-utils'
import { AxiosError } from 'axios'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { makeStorage } from '@/test-utils/memoryStorage'
import { GEO_TIMEOUT_MS, resetDeviceIdForTest } from '@/utils/device'

const { fetchPublicSession, submitCheckin } = vi.hoisted(() => ({
  fetchPublicSession: vi.fn(),
  submitCheckin: vi.fn(),
}))
vi.mock('@/api/checkin', () => ({ fetchPublicSession, submitCheckin }))
// 用可变的 route 对象,便于单个用例模拟「扫码进入带 ?code=」
const route = vi.hoisted(() => ({ query: {} as Record<string, string> }))
vi.mock('vue-router', () => ({ useRoute: () => route }))

import CheckinView from './CheckinView.vue'

const DESKTOP =
  'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130.0.0.0 Safari/537.36'
const IPHONE =
  'Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148'
const ANDROID_TABLET =
  'Mozilla/5.0 (Linux; Android 13; SM-X710) AppleWebKit/537.36 Chrome/130 Safari/537.36'
const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/

function setUA(ua: string) {
  Object.defineProperty(navigator, 'userAgent', { value: ua, configurable: true })
}
function setGeo(geo: unknown) {
  Object.defineProperty(navigator, 'geolocation', { value: geo, configurable: true })
}
const okGeo = () =>
  ({
    getCurrentPosition: vi.fn((ok: PositionCallback) =>
      ok({ coords: { latitude: 31.23, longitude: 121.47, accuracy: 40 } } as GeolocationPosition),
    ),
  }) as unknown as Geolocation & { getCurrentPosition: ReturnType<typeof vi.fn> }
const deniedGeo = () =>
  ({
    getCurrentPosition: vi.fn((_ok: PositionCallback, err: PositionErrorCallback) =>
      err({ code: 1 } as GeolocationPositionError),
    ),
  }) as unknown as Geolocation & { getCurrentPosition: ReturnType<typeof vi.fn> }

const RESULT = {
  data: { status: 'ok', checked_in_at: '2026-11-25T08:00:00Z', session_title: '周三' },
}

async function fill(w: ReturnType<typeof mount>, code = 'ABCD2345', no = '2023010199') {
  await w.find('#code').setValue(code)
  await w.find('#student-no').setValue(no)
}
const submit = (w: ReturnType<typeof mount>) => w.find('form').trigger('submit')

beforeEach(() => {
  route.query = {}
  vi.stubGlobal('localStorage', makeStorage())
  resetDeviceIdForTest()
  fetchPublicSession.mockReset().mockRejectedValue(new Error('no lookup in this test'))
  submitCheckin.mockReset().mockResolvedValue(RESULT)
  setUA(DESKTOP)
  setGeo(okGeo())
})
afterEach(() => {
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

describe('隐私告知', () => {
  it('签到页常驻显示:记录什么 / 谁能看 / 不授权也能签到', () => {
    const t = mount(CheckinView).get('[data-test="privacy-notice"]').text()
    for (const word of ['IP', '设备', '位置', '管理员', '清除']) expect(t).toContain(word)
    expect(t).toContain('不授权')
    expect(t).toMatch(/不授权.*也(能|可以)/)
  })

  it('如实说明定位精度有限(电脑常为数百米到数公里),不夸大', () => {
    const t = mount(CheckinView).get('[data-test="privacy-notice"]').text()
    expect(t).toMatch(/精度|不精确|大致/)
  })
})

describe('强制电脑签到', () => {
  it.each([
    ['iPhone', IPHONE],
    ['Android 平板', ANDROID_TABLET],
  ])('%s:显示「请使用电脑签到」,提交按钮禁用', (_n, ua) => {
    setUA(ua)
    const w = mount(CheckinView)
    expect(w.get('[data-test="desktop-only"]').text()).toContain('请使用电脑签到')
    expect(w.get('button[type="submit"]').attributes('disabled')).toBeDefined()
  })

  it('手机上即使强行触发 submit 也不发请求、不申请定位', async () => {
    setUA(IPHONE)
    const geo = okGeo()
    setGeo(geo)
    const w = mount(CheckinView)
    await fill(w)
    await submit(w)
    await flushPromises()
    expect(submitCheckin).not.toHaveBeenCalled()
    expect(geo.getCurrentPosition).not.toHaveBeenCalled()
  })

  it('电脑:没有提示,按钮可用', () => {
    const w = mount(CheckinView)
    expect(w.find('[data-test="desktop-only"]').exists()).toBe(false)
    expect(w.get('button[type="submit"]').attributes('disabled')).toBeUndefined()
  })

  it('服务端拒绝(403)时把后端文案展示出来', async () => {
    const err = new AxiosError('forbidden', '403', undefined, undefined, {
      status: 403,
      data: { detail: '请使用电脑签到' },
    } as never)
    submitCheckin.mockRejectedValue(err)
    const w = mount(CheckinView)
    await fill(w)
    await submit(w)
    await flushPromises()
    expect(w.get('[role="status"]').text()).toContain('请使用电脑签到')
  })
})

describe('上报客户端信息', () => {
  it('授权:带 device_id 与坐标、精度', async () => {
    const w = mount(CheckinView)
    await fill(w)
    await submit(w)
    await flushPromises()
    expect(submitCheckin).toHaveBeenCalledTimes(1)
    const [code, no, client] = submitCheckin.mock.calls[0]!
    expect(code).toBe('ABCD2345')
    expect(no).toBe('2023010199')
    expect(client.device_id).toMatch(UUID_RE)
    expect(client).toMatchObject({
      geo_status: 'granted',
      geo_lat: 31.23,
      geo_lng: 121.47,
      geo_accuracy_m: 40,
    })
  })

  it('【拒绝授权也能签到】只上报 denied,不带坐标字段', async () => {
    setGeo(deniedGeo())
    const w = mount(CheckinView)
    await fill(w)
    await submit(w)
    await flushPromises()
    expect(submitCheckin).toHaveBeenCalledTimes(1)
    const client = submitCheckin.mock.calls[0]![2]
    expect(client.geo_status).toBe('denied')
    expect(client).not.toHaveProperty('geo_lat')
    expect(client).not.toHaveProperty('geo_lng')
    expect(client).not.toHaveProperty('geo_accuracy_m')
    expect(w.get('[role="status"]').text()).toContain('签到成功')
  })

  it('【不支持定位也能签到】', async () => {
    setGeo(undefined)
    const w = mount(CheckinView)
    await fill(w)
    await submit(w)
    await flushPromises()
    expect(submitCheckin.mock.calls[0]![2].geo_status).toBe('unsupported')
  })

  it('【定位卡在权限弹窗永不回调】超过上限后照样签到,按钮不会永远转圈', async () => {
    vi.useFakeTimers()
    setGeo({ getCurrentPosition: vi.fn() })
    const w = mount(CheckinView)
    await fill(w)
    await submit(w)
    await vi.advanceTimersByTimeAsync(GEO_TIMEOUT_MS - 10)
    expect(submitCheckin).not.toHaveBeenCalled() // 还在等定位
    expect(w.get('button[type="submit"]').text()).toContain('签到中')
    await vi.advanceTimersByTimeAsync(20)
    await flushPromises()
    expect(submitCheckin).toHaveBeenCalledTimes(1)
    expect(submitCheckin.mock.calls[0]![2].geo_status).toBe('timeout')
  })

  it('页面打开时【不】申请定位,只有点击提交后才申请', async () => {
    const geo = okGeo()
    setGeo(geo)
    const w = mount(CheckinView)
    await flushPromises()
    expect(geo.getCurrentPosition).not.toHaveBeenCalled()
    await fill(w)
    await submit(w)
    await flushPromises()
    expect(geo.getCurrentPosition).toHaveBeenCalledTimes(1)
  })

  it('等待定位期间重复点击不会发出第二次请求', async () => {
    vi.useFakeTimers()
    setGeo({ getCurrentPosition: vi.fn() })
    const w = mount(CheckinView)
    await fill(w)
    await submit(w)
    await submit(w)
    await submit(w)
    await vi.advanceTimersByTimeAsync(GEO_TIMEOUT_MS + 10)
    await flushPromises()
    expect(submitCheckin).toHaveBeenCalledTimes(1)
  })

  it('device_id 首次生成、之后复用并写入 localStorage', async () => {
    const w = mount(CheckinView)
    await fill(w)
    await submit(w)
    await flushPromises()
    await submit(w)
    await flushPromises()
    const ids = submitCheckin.mock.calls.map((c) => c[2].device_id)
    expect(ids).toHaveLength(2)
    expect(ids[0]).toBe(ids[1])
    expect(localStorage.getItem('acm_device_id')).toBe(ids[0])
  })

  it('【隐私模式】localStorage 全部抛错:页面不崩,仍能签到', async () => {
    const bad = {
      getItem: () => {
        throw new Error('denied')
      },
      setItem: () => {
        throw new Error('denied')
      },
    }
    vi.stubGlobal('localStorage', bad)
    const w = mount(CheckinView)
    await fill(w)
    await submit(w)
    await flushPromises()
    expect(submitCheckin).toHaveBeenCalledTimes(1)
    expect(submitCheckin.mock.calls[0]![2].device_id).toMatch(UUID_RE)
  })

  it('签到成功 / 重复的原有提示不受影响', async () => {
    submitCheckin.mockResolvedValue({
      data: { status: 'duplicate', checked_in_at: '2026-11-25T08:00:00Z', session_title: '周三' },
    })
    const w = mount(CheckinView)
    await fill(w)
    await submit(w)
    await flushPromises()
    expect(w.get('[role="status"]').text()).toContain('你已签过到')
  })
  it('【浏览器给出越界精度】降级为 unavailable,不阻塞签到,也不发会被 422 的坐标', async () => {
    setGeo({
      getCurrentPosition: (ok: PositionCallback) =>
        ok({
          coords: { latitude: 31.2, longitude: 121.4, accuracy: 2_000_000 },
        } as GeolocationPosition),
    } as unknown as Geolocation)
    const w = mount(CheckinView)
    await fill(w)
    await submit(w)
    await flushPromises()
    expect(submitCheckin).toHaveBeenCalledTimes(1)
    const client = submitCheckin.mock.calls[0]![2]
    expect(client.geo_status).toBe('unavailable')
    expect(client).not.toHaveProperty('geo_lat')
    expect(w.get('[role="status"]').text()).toContain('签到成功')
  })
})

describe('扫码预填(issue #18)', () => {
  it('带 ?code= 进入:无需任何输入就查询场次并显示标题与状态', async () => {
    vi.useFakeTimers()
    route.query = { code: 'abcd2345' }
    fetchPublicSession.mockResolvedValue({ data: { title: '周三训练', status: 'open' } })
    const w = mount(CheckinView)
    expect((w.find('#code').element as HTMLInputElement).value).toBe('ABCD2345')
    await vi.advanceTimersByTimeAsync(300)
    await flushPromises()
    expect(fetchPublicSession).toHaveBeenCalledTimes(1)
    expect(fetchPublicSession).toHaveBeenCalledWith('ABCD2345')
    expect(w.text()).toContain('周三训练')
    expect(w.text()).toContain('签到中')
  })

  it('没有 ?code=:不查询', async () => {
    vi.useFakeTimers()
    const w = mount(CheckinView)
    await vi.advanceTimersByTimeAsync(1000)
    await flushPromises()
    expect(fetchPublicSession).not.toHaveBeenCalled()
    expect((w.find('#code').element as HTMLInputElement).value).toBe('')
  })

  it('预填的码太短(<4 位):不查询', async () => {
    vi.useFakeTimers()
    route.query = { code: 'AB' }
    const w = mount(CheckinView)
    await vi.advanceTimersByTimeAsync(1000)
    await flushPromises()
    expect(fetchPublicSession).not.toHaveBeenCalled()
    expect((w.find('#code').element as HTMLInputElement).value).toBe('AB')
  })

  it('预填查询失败:静默,不显示错误、不阻塞后续签到', async () => {
    vi.useFakeTimers()
    route.query = { code: 'ABCD2345' }
    fetchPublicSession.mockRejectedValue(new Error('network'))
    const w = mount(CheckinView)
    await vi.advanceTimersByTimeAsync(300)
    await flushPromises()
    expect(fetchPublicSession).toHaveBeenCalledTimes(1) // 查询确实发生(否则本用例空转)
    expect(w.find('[role="status"]').exists()).toBe(false)
    await fill(w)
    await submit(w)
    await flushPromises()
    expect(submitCheckin).toHaveBeenCalledTimes(1)
  })
  it('【手机】预填不发起查询(手机本来就不能签到,不必消耗同 IP 的公开额度)', async () => {
    vi.useFakeTimers()
    setUA(IPHONE)
    route.query = { code: 'ABCD2345' }
    mount(CheckinView)
    await vi.advanceTimersByTimeAsync(1000)
    await flushPromises()
    expect(fetchPublicSession).not.toHaveBeenCalled()
  })

  it('预填值去空格、转大写并截断到 16 位', async () => {
    vi.useFakeTimers()
    route.query = { code: '  abcd2345  ' }
    fetchPublicSession.mockResolvedValue({ data: { title: '周三训练', status: 'open' } })
    const w = mount(CheckinView)
    expect((w.find('#code').element as HTMLInputElement).value).toBe('ABCD2345')
    await vi.advanceTimersByTimeAsync(300)
    await flushPromises()
    expect(fetchPublicSession).toHaveBeenCalledWith('ABCD2345')
  })

  it('预填超长值:输入框截断到 16 位,并按截断后的值查询', async () => {
    vi.useFakeTimers()
    route.query = { code: 'A'.repeat(40) }
    fetchPublicSession.mockResolvedValue({ data: { title: '周三训练', status: 'open' } })
    const w = mount(CheckinView)
    expect((w.find('#code').element as HTMLInputElement).value).toBe('A'.repeat(16))
    await vi.advanceTimersByTimeAsync(300)
    await flushPromises()
    expect(fetchPublicSession).toHaveBeenCalledWith('A'.repeat(16))
  })

  it('预填含非法字符(如 -):不发无意义查询(后端会 422)', async () => {
    vi.useFakeTimers()
    route.query = { code: 'ab-cd' }
    mount(CheckinView)
    await vi.advanceTimersByTimeAsync(1000)
    await flushPromises()
    expect(fetchPublicSession).not.toHaveBeenCalled()
  })

  it('防抖还没到就卸载:不再发请求', async () => {
    vi.useFakeTimers()
    route.query = { code: 'ABCD2345' }
    const w = mount(CheckinView)
    w.unmount()
    await vi.advanceTimersByTimeAsync(1000)
    await flushPromises()
    expect(fetchPublicSession).not.toHaveBeenCalled()
  })
})

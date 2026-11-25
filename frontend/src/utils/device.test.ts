// @vitest-environment jsdom
/**
 * 签到页的设备判断 / 设备标识 / 定位(issue #15)。
 *
 * 全部是"客户端自报"的线索,不是证据;这里验证的是:无论浏览器给出什么(拒绝、超时、
 * 不支持、隐私模式下 localStorage 抛错),都不会让签到本身被挡住或页面崩溃。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { makeStorage } from '@/test-utils/memoryStorage'

import {
  GEO_TIMEOUT_MS,
  degradeGeoReport,
  getDeviceId,
  isMobileOrTabletUA,
  requestLocation,
  resetDeviceIdForTest,
} from './device'

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/

describe('isMobileOrTabletUA(与后端 app/core/useragent.py 的分类口径一致,仅作体验提示)', () => {
  const WIN =
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130.0.0.0 Safari/537.36'
  const MAC =
    'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 Version/17.5 Safari/605.1.15'
  const LINUX = 'Mozilla/5.0 (X11; Linux x86_64; rv:132.0) Gecko/20100101 Firefox/132.0'
  const IPHONE =
    'Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148'
  const ANDROID =
    'Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 Chrome/130 Mobile Safari/537.36'
  // 安卓平板:UA 里没有 "Mobile",但有 "Android" 和 "Linux" —— 若先判 Linux 就会被放行
  const ANDROID_TABLET =
    'Mozilla/5.0 (Linux; Android 13; SM-X710) AppleWebKit/537.36 Chrome/130 Safari/537.36'
  const IPAD =
    'Mozilla/5.0 (iPad; CPU OS 12_5 like Mac OS X) AppleWebKit/605.1.15 Version/12.1 Mobile/15E148 Safari/604.1'
  // Windows PC 的旧 IE 组件名:整机是电脑,后端判 desktop,前端也必须放行
  const TABLET_PC =
    'Mozilla/4.0 (compatible; MSIE 6.0; Windows NT 5.1; Tablet PC 2.0; .NET CLR 1.1.4322)'
  // Sailfish 【不含 Mobile】:只有 Sailfish 规则能识别,删掉前端规则时这条会红
  const SAILFISH =
    'Mozilla/5.0 (Linux; U; Sailfish 3.4.0; rv:45.0) Gecko/45.0 Firefox/45.0 SailfishBrowser/1.0'

  it.each([
    ['Windows', WIN],
    ['macOS', MAC],
    ['Linux', LINUX],
    ['Windows Tablet PC(旧 IE 组件名)', TABLET_PC],
  ])('电脑(%s)→ false', (_n, ua) => {
    expect(isMobileOrTabletUA(ua)).toBe(false)
  })

  it.each([
    ['iPhone', IPHONE],
    ['Android 手机', ANDROID],
    ['Android 平板(无 Mobile)', ANDROID_TABLET],
    ['iPad', IPAD],
    ['Sailfish(无 Mobile)', SAILFISH],
  ])('%s → true', (_n, ua) => {
    expect(isMobileOrTabletUA(ua)).toBe(true)
  })

  it('【与后端同语料】Tablet PC 放行、无 Mobile 的 Sailfish 拦截', () => {
    // 这两条对应 backend/tests/test_useragent.py 的同名用例:两端口径不一致会让
    // 「前端禁用了提交、后端其实会放行」或反之
    expect(isMobileOrTabletUA(TABLET_PC)).toBe(false)
    expect(isMobileOrTabletUA(SAILFISH)).toBe(true)
  })

  it('空 / 无法识别的 UA → false(放行,与后端一致)', () => {
    expect(isMobileOrTabletUA('')).toBe(false)
    expect(isMobileOrTabletUA('curl/8.5.0')).toBe(false)
  })

  it('【已知无法识别】iPadOS 默认 UA 与手机「请求桌面版」就是电脑 UA → false,不是遗漏', () => {
    expect(isMobileOrTabletUA(MAC)).toBe(false)
  })
})

describe('getDeviceId', () => {
  let store: ReturnType<typeof makeStorage>
  beforeEach(() => {
    store = makeStorage()
    vi.stubGlobal('localStorage', store)
    resetDeviceIdForTest()
  })
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('首次生成 UUID 并写入 localStorage', () => {
    const id = getDeviceId()
    expect(id).toMatch(UUID_RE)
    expect(localStorage.getItem('acm_device_id')).toBe(id)
  })

  it('之后复用同一个', () => {
    const a = getDeviceId()
    resetDeviceIdForTest() // 模拟刷新页面:内存缓存清空,只剩 localStorage
    expect(getDeviceId()).toBe(a)
  })

  it('localStorage 里是垃圾值(被篡改/旧格式)→ 重新生成合法 UUID 并覆盖', () => {
    localStorage.setItem('acm_device_id', '<script>alert(1)</script>')
    const id = getDeviceId()
    expect(id).toMatch(UUID_RE)
    expect(localStorage.getItem('acm_device_id')).toBe(id)
  })

  it('大写 UUID 视为合法并保持不变(后端统一转小写)', () => {
    const upper = '3F2504E0-4F89-41D3-9A0C-0305E82C3301'
    localStorage.setItem('acm_device_id', upper)
    expect(getDeviceId()).toBe(upper)
  })

  it('【隐私模式】getItem 抛错:不崩溃,返回合法 UUID,且同一页面内保持稳定', () => {
    vi.spyOn(store, 'getItem').mockImplementation(() => {
      throw new DOMException('denied', 'SecurityError')
    })
    const a = getDeviceId()
    const b = getDeviceId()
    expect(a).toMatch(UUID_RE)
    expect(b).toBe(a)
  })

  it('【隐私模式】setItem 抛错(配额/禁用):不崩溃,仍返回合法 UUID 且稳定', () => {
    vi.spyOn(store, 'setItem').mockImplementation(() => {
      throw new DOMException('quota', 'QuotaExceededError')
    })
    const a = getDeviceId()
    expect(a).toMatch(UUID_RE)
    expect(getDeviceId()).toBe(a)
  })

  it('crypto.randomUUID 不可用(非安全上下文的旧浏览器)时也能生成合法 UUID', () => {
    const orig = crypto.randomUUID
    // @ts-expect-error 模拟旧浏览器
    crypto.randomUUID = undefined
    try {
      expect(getDeviceId()).toMatch(UUID_RE)
    } finally {
      crypto.randomUUID = orig
    }
  })

  it('两台不同设备(清空存储)得到不同的 id', () => {
    const a = getDeviceId()
    localStorage.clear()
    resetDeviceIdForTest()
    expect(getDeviceId()).not.toBe(a)
  })
})

describe('requestLocation:任何结果都 resolve,绝不 reject、绝不无限挂起', () => {
  beforeEach(() => vi.useFakeTimers())
  afterEach(() => vi.useRealTimers())

  const geoWith = (impl: (ok: PositionCallback, err: PositionErrorCallback) => void) =>
    ({ getCurrentPosition: impl }) as unknown as Geolocation

  it('不支持(没有 navigator.geolocation)→ unsupported,不带坐标', async () => {
    expect(await requestLocation(undefined)).toEqual({ geo_status: 'unsupported' })
  })

  it('授权 → granted,带坐标与精度', async () => {
    const geo = geoWith((ok) =>
      ok({ coords: { latitude: 31.23, longitude: 121.47, accuracy: 35.5 } } as GeolocationPosition),
    )
    expect(await requestLocation(geo)).toEqual({
      geo_status: 'granted',
      geo_lat: 31.23,
      geo_lng: 121.47,
      geo_accuracy_m: 35.5,
    })
  })

  it.each([
    [1, 'denied'],
    [2, 'unavailable'],
    [3, 'timeout'],
  ])('浏览器错误码 %i → %s,不带坐标', async (code, status) => {
    const geo = geoWith((_ok, err) => err({ code } as GeolocationPositionError))
    expect(await requestLocation(geo)).toEqual({ geo_status: status })
  })

  it('未知错误码 → unavailable', async () => {
    const geo = geoWith((_ok, err) => err({ code: 99 } as GeolocationPositionError))
    expect(await requestLocation(geo)).toEqual({ geo_status: 'unavailable' })
  })

  it('getCurrentPosition 同步抛异常 → unavailable,不 reject', async () => {
    const geo = geoWith(() => {
      throw new Error('boom')
    })
    expect(await requestLocation(geo)).toEqual({ geo_status: 'unavailable' })
  })

  it('【永不回调】超过 GEO_TIMEOUT_MS 自己放弃 → timeout(不能让签到按钮永远转圈)', async () => {
    const geo = geoWith(() => {
      /* 浏览器卡在权限弹窗,永不回调 */
    })
    let out: unknown
    void requestLocation(geo).then((r) => (out = r))
    await vi.advanceTimersByTimeAsync(GEO_TIMEOUT_MS - 1)
    expect(out).toBeUndefined() // 还没到点不能提前放弃
    await vi.advanceTimersByTimeAsync(2)
    expect(out).toEqual({ geo_status: 'timeout' })
  })

  it('超时之后浏览器才回调:结果以超时为准,不再改写', async () => {
    let late: PositionCallback = () => {}
    const geo = geoWith((ok) => (late = ok))
    const p = requestLocation(geo)
    await vi.advanceTimersByTimeAsync(GEO_TIMEOUT_MS + 1)
    late({ coords: { latitude: 1, longitude: 2, accuracy: 3 } } as GeolocationPosition)
    expect(await p).toEqual({ geo_status: 'timeout' })
  })

  it('坐标非有限数(浏览器异常)→ 不上报坐标,按 unavailable 处理', async () => {
    const geo = geoWith((ok) =>
      ok({ coords: { latitude: NaN, longitude: 1, accuracy: 1 } } as GeolocationPosition),
    )
    expect(await requestLocation(geo)).toEqual({ geo_status: 'unavailable' })
  })

  it('传给浏览器的 options 带 timeout 与 maximumAge 限制', async () => {
    const spy = vi.fn()
    spy.mockImplementation((ok: PositionCallback) =>
      ok({ coords: { latitude: 1, longitude: 2, accuracy: 3 } } as GeolocationPosition),
    )
    await requestLocation({ getCurrentPosition: spy } as unknown as Geolocation)
    const opts = spy.mock.calls[0]?.[2] as PositionOptions
    expect(opts.timeout).toBeLessThanOrEqual(GEO_TIMEOUT_MS)
    expect(opts.timeout).toBeGreaterThan(0)
    expect(opts.maximumAge).toBe(0)
  })
})

describe('degradeGeoReport:浏览器给出越界数值时降级为「不可用」,不让签到卡在 422', () => {
  const granted = (over: Record<string, number> = {}) => ({
    geo_status: 'granted' as const,
    geo_lat: 31.23,
    geo_lng: 121.47,
    geo_accuracy_m: 50,
    ...over,
  })

  it('正常值原样返回(同一个对象)', () => {
    const g = granted()
    expect(degradeGeoReport(g)).toBe(g)
  })

  it.each([
    ['北纬 90 / 东经 180', { geo_lat: 90, geo_lng: 180 }],
    ['南纬 90 / 西经 180', { geo_lat: -90, geo_lng: -180 }],
    ['0,0', { geo_lat: 0, geo_lng: 0 }],
    ['精度恰好 1e6', { geo_accuracy_m: 1_000_000 }],
    ['精度 0', { geo_accuracy_m: 0 }],
    ['负零', { geo_lat: -0, geo_lng: -0 }],
  ])('边界内(%s)原样保留,不能误降级', (_n, over) => {
    const g = granted(over)
    expect(degradeGeoReport(g)).toBe(g)
  })

  it.each([
    ['纬度 91', { geo_lat: 91 }],
    ['纬度 -91', { geo_lat: -91 }],
    ['经度 181', { geo_lng: 181 }],
    ['经度 -181', { geo_lng: -181 }],
    ['精度为负', { geo_accuracy_m: -1 }],
    ['精度超过后端上限(1000km)', { geo_accuracy_m: 2_000_000 }],
    ['纬度为 NaN', { geo_lat: NaN }],
    ['经度为 Infinity', { geo_lng: Infinity }],
  ])('%s → unavailable 且不带坐标', (_n, over) => {
    expect(degradeGeoReport(granted(over))).toEqual({ geo_status: 'unavailable' })
  })

  it('非 granted 状态原样返回', () => {
    expect(degradeGeoReport({ geo_status: 'denied' })).toEqual({ geo_status: 'denied' })
  })
})

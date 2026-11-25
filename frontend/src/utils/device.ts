/**
 * 签到页的设备判断 / 设备标识 / 定位(issue #15)。
 *
 * 这些全部是【客户端自报】的线索,可被伪造;本模块的首要原则是:
 * 无论浏览器给出什么结果(拒绝、超时、不支持、隐私模式存储抛错),都不能让签到本身被挡住或页面崩溃。
 */

export const GEO_TIMEOUT_MS = 5000
const DEVICE_ID_KEY = 'acm_device_id'
const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

/**
 * 是否手机/平板。【仅作体验提示】,真正的拦截在服务端(app/core/useragent.py),
 * 这里的分类口径必须与之保持一致(两边都有同一语料的测试):
 * 先判移动端再判电脑——Android 的 UA 里也有 "Linux";
 * "Tablet PC" 是 Windows PC 的旧 IE 组件名,不是平板;
 * Sailfish 的 UA 不含 Mobile,只有专门规则能识别。
 * 已知无法识别:iPadOS 默认 UA 与手机「请求桌面版」发送的就是电脑 UA。
 */
const IPAD = /iPad|Tablet(?! PC)|PlayBook|Silk\/|Kindle/
const PHONE = /iPhone|iPod|Windows Phone|IEMobile|BlackBerry|BB10|Opera Mini|Mobi|Sailfish/i
const ANDROID = /Android/

export function isMobileOrTabletUA(ua: string): boolean {
  return IPAD.test(ua) || PHONE.test(ua) || ANDROID.test(ua)
}

// ---- 设备标识 ----

let memoryId: string | undefined

export function resetDeviceIdForTest(): void {
  memoryId = undefined
}

function generateUuid(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID()
  }
  // 非安全上下文的旧浏览器没有 randomUUID:用 getRandomValues 拼 v4
  const b = new Uint8Array(16)
  crypto.getRandomValues(b)
  b[6] = (b[6]! & 0x0f) | 0x40
  b[8] = (b[8]! & 0x3f) | 0x80
  const h = [...b].map((x) => x.toString(16).padStart(2, '0')).join('')
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`
}

/**
 * 本浏览器的随机设备标识(UUID,存 localStorage)。
 * 用途:同一场次内「同一设备为多个学号签到」的线索。清缓存/隐私窗口即可更换,所以只是线索。
 * localStorage 不可用(隐私模式、被禁用)时不崩溃:退回页面内存里的稳定值。
 */
export function getDeviceId(): string {
  if (memoryId) return memoryId
  try {
    const stored = localStorage.getItem(DEVICE_ID_KEY)
    if (stored && UUID_RE.test(stored)) {
      memoryId = stored
      return stored
    }
  } catch {
    /* 存储不可读:继续往下生成 */
  }
  const id = generateUuid()
  memoryId = id
  try {
    localStorage.setItem(DEVICE_ID_KEY, id)
  } catch {
    /* 存储不可写:本页内存里稳定即可 */
  }
  return id
}

// ---- 定位 ----

export type GeoReport =
  | { geo_status: 'granted'; geo_lat: number; geo_lng: number; geo_accuracy_m: number }
  | { geo_status: 'denied' | 'unavailable' | 'timeout' | 'unsupported' }

/**
 * 浏览器给出的数值可能超出后端校验范围(精度 >1000km、坐标越界、负数)。
 * 原样上报会让签到被 422 拒绝,与「定位问题绝不阻塞签到」相悖 → 降级为「不可用」,不带坐标。
 * 阈值与 backend/app/schemas/checkin.py 一致。
 */
export function degradeGeoReport(g: GeoReport): GeoReport {
  if (g.geo_status !== 'granted') return g
  const ok =
    Number.isFinite(g.geo_lat) &&
    Math.abs(g.geo_lat) <= 90 &&
    Number.isFinite(g.geo_lng) &&
    Math.abs(g.geo_lng) <= 180 &&
    Number.isFinite(g.geo_accuracy_m) &&
    g.geo_accuracy_m >= 0 &&
    g.geo_accuracy_m <= 1_000_000
  return ok ? g : { geo_status: 'unavailable' }
}

/**
 * 申请一次定位。【永远 resolve,永不 reject,永不无限挂起】:
 * 浏览器可能卡在权限弹窗而不回调,所以自己再设一个定时器兜底;超时后浏览器迟到的回调被忽略。
 * 必须在用户手势(点击提交)内调用,否则部分浏览器直接拒绝弹窗。
 */
export function requestLocation(
  geo: Geolocation | undefined = typeof navigator !== 'undefined'
    ? navigator.geolocation
    : undefined,
): Promise<GeoReport> {
  if (!geo) return Promise.resolve({ geo_status: 'unsupported' })
  return new Promise<GeoReport>((resolve) => {
    // Promise 只会 resolve 一次:超时之后浏览器迟到的回调再调用 done 也不会改写结果
    const done = (r: GeoReport) => {
      window.clearTimeout(timer)
      resolve(r)
    }
    const timer = window.setTimeout(() => done({ geo_status: 'timeout' }), GEO_TIMEOUT_MS)
    try {
      geo.getCurrentPosition(
        (pos) => {
          const { latitude, longitude, accuracy } = pos.coords
          if (![latitude, longitude, accuracy].every(Number.isFinite)) {
            done({ geo_status: 'unavailable' })
            return
          }
          done({
            geo_status: 'granted',
            geo_lat: latitude,
            geo_lng: longitude,
            geo_accuracy_m: accuracy,
          })
        },
        (err) => {
          done({
            geo_status: err.code === 1 ? 'denied' : err.code === 3 ? 'timeout' : 'unavailable',
          })
        },
        // maximumAge: 0 → 不使用缓存的旧位置;timeout 与兜底定时器一致
        { enableHighAccuracy: false, timeout: GEO_TIMEOUT_MS, maximumAge: 0 },
      )
    } catch {
      done({ geo_status: 'unavailable' })
    }
  })
}

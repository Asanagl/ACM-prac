/**
 * 管理端签到名单里客户端信息的展示与「可疑」判定(issue #15)。
 *
 * 判定口径(维护者决策):只有「同一设备标识为 ≥2 个不同学号签到」才标可疑;
 * 同 IP 只作弱信号——校园网 NAT 下同 IP 是常态,当可疑标记会满屏误报。
 * 文案一律写成「线索」:设备标识清缓存即可更换、UA 与定位均可伪造,不能写成「已确认代签」。
 */
import type { CheckinItem } from '@/api/sessions'

export interface Suspicion {
  level: 'suspect' | 'weak' | 'none'
  text: string
}

export function suspicionOf(c: CheckinItem): Suspicion {
  const dev = c.shared_device_count ?? 0
  if (dev >= 2) {
    return { level: 'suspect', text: `同一设备为 ${dev} 个学号签到(线索,非定论)` }
  }
  const ip = c.shared_ip_count ?? 0
  if (ip >= 2) {
    return { level: 'weak', text: `同 IP 共 ${ip} 人(校园网下常见,仅供参考)` }
  }
  return { level: 'none', text: '' }
}

export function summarizeSuspects(rows: CheckinItem[]): number {
  return rows.filter((r) => suspicionOf(r).level === 'suspect').length
}

const GEO_STATUS_TEXT: Record<string, string> = {
  denied: '拒绝授权',
  unavailable: '定位不可用',
  timeout: '定位超时',
  unsupported: '浏览器不支持',
}

/** 定位展示。精度必须一起显示:电脑多靠 Wi-Fi/IP 推算,常差数百米到数公里,不能让它看起来精确 */
export function formatGeo(c: CheckinItem): string {
  if (c.geo_status == null) return '—'
  if (c.geo_status === 'granted') {
    if (c.geo_lat == null || c.geo_lng == null) return '已授权(坐标缺失)'
    const acc = c.geo_accuracy_m == null ? '' : `(±${c.geo_accuracy_m} 米)`
    return `${c.geo_lat.toFixed(4)}, ${c.geo_lng.toFixed(4)}${acc}`
  }
  return GEO_STATUS_TEXT[c.geo_status] ?? c.geo_status
}

export function osBrowserText(c: CheckinItem): string {
  const parts = [c.os, c.browser].filter((x): x is string => !!x)
  if (parts.length) return parts.join(' · ')
  return c.user_agent ? '未识别' : '—'
}

export function shortDeviceId(id: string | null): string {
  return id ? id.slice(0, 8) : '—'
}

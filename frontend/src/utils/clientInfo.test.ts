/**
 * 管理端签到名单里客户端信息的展示与「可疑」判定(issue #15)。
 *
 * 判定口径(维护者决策):只有「同一设备标识为 ≥2 个不同学号签到」才标可疑;
 * 同 IP 只作弱信号(校园网 NAT 下同 IP 是常态,当可疑会满屏误报)。
 * 文案一律写成「线索」,不得写成「已确认代签」。
 */
import { describe, expect, it } from 'vitest'

import type { CheckinItem } from '@/api/sessions'

import {
  formatGeo,
  osBrowserText,
  shortDeviceId,
  suspicionOf,
  summarizeSuspects,
} from './clientInfo'

const row = (over: Partial<CheckinItem> = {}): CheckinItem => ({
  id: 1,
  student_no: '1001',
  name: '甲',
  created_at: '2026-11-25T00:00:00Z',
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

describe('suspicionOf', () => {
  it('同设备 ≥2 个学号 → suspect,文案含人数且写明是线索', () => {
    const s = suspicionOf(row({ shared_device_count: 3 }))
    expect(s.level).toBe('suspect')
    expect(s.text).toContain('3')
    expect(s.text).toContain('线索')
    expect(s.text).not.toMatch(/确认|代签成立|作弊/)
  })

  it('恰好 2 → suspect(边界)', () => {
    expect(suspicionOf(row({ shared_device_count: 2 })).level).toBe('suspect')
  })

  it('同设备只有 1 人 → none', () => {
    expect(suspicionOf(row({ shared_device_count: 1 })).level).toBe('none')
  })

  it('【不误报】同 IP 多人但设备不同 → 不是 suspect,只是弱提示', () => {
    const s = suspicionOf(row({ shared_device_count: 1, shared_ip_count: 30 }))
    expect(s.level).not.toBe('suspect')
    expect(s.level).toBe('weak')
    expect(s.text).toContain('30')
  })

  it('同设备与同 IP 都命中 → 以设备为准(suspect)', () => {
    expect(suspicionOf(row({ shared_device_count: 2, shared_ip_count: 5 })).level).toBe('suspect')
  })

  it('未记录(全 null)→ none,不显示任何标记', () => {
    const s = suspicionOf(row())
    expect(s.level).toBe('none')
    expect(s.text).toBe('')
  })

  it('同 IP 只有自己 → none', () => {
    expect(suspicionOf(row({ shared_ip_count: 1 })).level).toBe('none')
  })
})

describe('summarizeSuspects', () => {
  it('统计被标可疑的行数', () => {
    const rows = [
      row({ id: 1, shared_device_count: 2 }),
      row({ id: 2, shared_device_count: 2 }),
      row({ id: 3, shared_device_count: 1 }),
      row({ id: 4, shared_ip_count: 9 }),
    ]
    expect(summarizeSuspects(rows)).toBe(2)
  })

  it('空数组 → 0', () => {
    expect(summarizeSuspects([])).toBe(0)
  })
})

describe('formatGeo', () => {
  it('granted → 经纬度(4 位)+ 精度,精度必须显示', () => {
    const t = formatGeo(
      row({ geo_status: 'granted', geo_lat: 31.2304, geo_lng: 121.4737, geo_accuracy_m: 2500 }),
    )
    expect(t).toContain('31.2304')
    expect(t).toContain('121.4737')
    expect(t).toContain('±2500')
  })

  it('精度大时(电脑常见的 Wi-Fi/IP 定位)不能让坐标看起来精确:带「米」单位', () => {
    expect(
      formatGeo(row({ geo_status: 'granted', geo_lat: 1, geo_lng: 2, geo_accuracy_m: 3000 })),
    ).toMatch(/±3000\s*米/)
  })

  it('坐标补零到 4 位,负数与 0 不丢', () => {
    const t = formatGeo(
      row({ geo_status: 'granted', geo_lat: 0, geo_lng: -0.5, geo_accuracy_m: 0 }),
    )
    expect(t).toContain('0.0000')
    expect(t).toContain('-0.5000')
    expect(t).toContain('±0')
  })

  it.each([
    ['denied', '拒绝'],
    ['unavailable', '不可用'],
    ['timeout', '超时'],
    ['unsupported', '不支持'],
  ])('%s → 含「%s」', (status, word) => {
    expect(formatGeo(row({ geo_status: status }))).toContain(word)
  })

  it('未记录(geo_status 为 null)→ 「—」', () => {
    expect(formatGeo(row())).toBe('—')
  })

  it('未知状态值 → 原样显示为文字而不是崩溃', () => {
    expect(formatGeo(row({ geo_status: 'weird' }))).toContain('weird')
  })

  it('granted 但坐标缺失(异常数据)→ 不显示 null/undefined/NaN', () => {
    const t = formatGeo(row({ geo_status: 'granted' }))
    expect(t).not.toMatch(/null|undefined|NaN/)
  })
})

describe('osBrowserText / shortDeviceId', () => {
  it('系统 + 浏览器', () => {
    expect(osBrowserText(row({ os: 'Windows', browser: 'Chrome 130' }))).toBe(
      'Windows · Chrome 130',
    )
  })
  it('只有一个时不留悬空分隔符', () => {
    expect(osBrowserText(row({ os: 'Windows' }))).toBe('Windows')
    expect(osBrowserText(row({ browser: 'Chrome 130' }))).toBe('Chrome 130')
  })
  it('都没有:有 UA(无法识别)→「未识别」;完全未记录 →「—」', () => {
    expect(osBrowserText(row({ user_agent: 'curl/8' }))).toBe('未识别')
    expect(osBrowserText(row())).toBe('—')
  })
  it('设备标识只显示前 8 位;null → —', () => {
    expect(shortDeviceId('3f2504e0-4f89-41d3-9a0c-0305e82c3301')).toBe('3f2504e0')
    expect(shortDeviceId(null)).toBe('—')
  })
})

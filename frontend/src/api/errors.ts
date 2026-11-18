import { isAxiosError } from 'axios'

/** 提取后端 detail(字符串或 FastAPI 422 字段错误数组),兜底 fallback 文案 */
export function apiErrorDetail(e: unknown, fallback: string): string {
  if (isAxiosError(e)) {
    const d = e.response?.data as { detail?: unknown } | undefined
    if (typeof d?.detail === 'string') return d.detail
    if (Array.isArray(d?.detail)) {
      const msgs = d.detail
        .map((x: { msg?: unknown }) => (typeof x?.msg === 'string' ? x.msg : ''))
        .filter(Boolean)
      if (msgs.length) return msgs.join(';')
    }
  }
  return fallback
}

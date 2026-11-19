import http from './http'

export interface DrawWinner {
  position: number
  student_no: string
  name: string
}

export interface DrawResult {
  draw_id: number
  session_id: number
  n: number
  seed: string
  algorithm: string
  pool_size: number
  created_at: string
  results: DrawWinner[]
}

export interface DrawDetail extends DrawResult {
  pool_snapshot: { student_no: string; name: string }[]
}

export interface DrawSummary {
  draw_id: number
  n: number
  pool_size: number
  algorithm: string
  created_at: string
  results: DrawWinner[]
}

export interface DrawPage {
  items: DrawSummary[]
  total: number
  page: number
  size: number
}

/** 抽签。刻意只传 n:seed 只能由服务端生成,客户端传 seed 会被后端 422 拒绝 */
export function createDraw(sessionId: number, n: number) {
  return http.post<DrawResult>(`/sessions/${sessionId}/draws`, { n })
}

export function listDraws(sessionId: number, params: { page?: number; size?: number } = {}) {
  return http.get<DrawPage>(`/sessions/${sessionId}/draws`, { params })
}

export function getDrawDetail(drawId: number) {
  return http.get<DrawDetail>(`/draws/${drawId}`)
}

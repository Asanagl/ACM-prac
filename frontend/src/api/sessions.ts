import http from './http'

export interface SessionItem {
  id: number
  title: string
  code: string
  status: 'open' | 'closed'
  scheduled_at: string | null
  created_at: string
  /** 应到人数:管理员可修正的声明值,默认取创建时刻的活跃成员数 */
  roster_size: number
  checkin_count: number
}

export interface SessionPage {
  items: SessionItem[]
  total: number
  page: number
  size: number
}

export interface CheckinItem {
  id: number
  student_no: string
  name: string
  created_at: string
}

export interface CheckinPage {
  items: CheckinItem[]
  total: number
  page: number
  size: number
}

export function listSessions(params: {
  page?: number
  size?: number
  /** 只看某一状态;看板「正在进行的签到」用 'open'。不传返回全部 */
  status?: 'open' | 'closed'
}) {
  return http.get<SessionPage>('/sessions', { params })
}

export function createSession(payload: {
  title: string
  scheduled_at?: string | null
  roster_size?: number
}) {
  return http.post<SessionItem>('/sessions', payload)
}

export function getSession(id: number) {
  return http.get<SessionItem>(`/sessions/${id}`)
}

export function patchSession(
  id: number,
  payload: { title?: string; status?: 'open' | 'closed'; roster_size?: number },
) {
  return http.patch<SessionItem>(`/sessions/${id}`, payload)
}

export function regenerateCode(id: number) {
  return http.post<SessionItem>(`/sessions/${id}/code:regenerate`)
}

export function deleteSession(id: number) {
  return http.delete<void>(`/sessions/${id}`)
}

export function listCheckins(id: number, params: { page?: number; size?: number }) {
  return http.get<CheckinPage>(`/sessions/${id}/checkins`, { params })
}

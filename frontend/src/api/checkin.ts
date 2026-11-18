import http from './http'

export interface PublicSession {
  title: string
  status: string
}

export interface CheckinResult {
  status: 'ok' | 'duplicate'
  checked_in_at: string
  session_title: string
}

/** 公开端点:签到码 → 场次最小信息(标题/状态),供成员签到前确认 */
export function fetchPublicSession(code: string) {
  return http.get<PublicSession>(`/public/sessions/${encodeURIComponent(code)}`)
}

export function submitCheckin(code: string, studentNo: string) {
  return http.post<CheckinResult>('/public/checkins', { code, student_no: studentNo })
}

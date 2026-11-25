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

/** 签到页自报的客户端信息(issue #15)。缺省则后端不记录任何客户端信息 */
export interface ClientInfo {
  device_id: string
  geo_status: 'granted' | 'denied' | 'unavailable' | 'timeout' | 'unsupported'
  geo_lat?: number
  geo_lng?: number
  geo_accuracy_m?: number
}

export function submitCheckin(code: string, studentNo: string, client?: ClientInfo) {
  return http.post<CheckinResult>('/public/checkins', {
    code,
    student_no: studentNo,
    ...(client ? { client } : {}),
  })
}

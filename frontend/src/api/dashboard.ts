import http from './http'

export interface LeaderboardRow {
  rank: number
  student_no: string
  name: string
  count: number
}

export interface SessionRateRow {
  session_id: number
  title: string
  scheduled_at: string | null
  created_at: string
  checked_in: number
  /** 应到人数:场次创建时刻的活跃成员数,创建后固定 */
  roster_size: number
  /** 签到率 = checked_in / roster_size;roster_size 为 0 时为 null;可能 > 1(创建后新增成员并签到) */
  rate: number | null
}

export function getLeaderboard(limit = 10) {
  return http.get<LeaderboardRow[]>('/dashboard/leaderboard', { params: { limit } })
}

export function getSessionRates(limit = 10) {
  return http.get<SessionRateRow[]>('/dashboard/sessions', { params: { limit } })
}

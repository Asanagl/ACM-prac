import http from './http'

export interface Member {
  id: number
  student_no: string
  name: string
  class_name: string | null
  is_active: boolean
  created_at: string
}

export interface MemberPage {
  items: Member[]
  total: number
  page: number
  size: number
}

export interface ImportReport {
  imported: number
  updated: number
  skipped: number
  errors: { row: number; reason: string }[]
}

export function listMembers(params: { page?: number; size?: number; q?: string }) {
  return http.get<MemberPage>('/members', { params })
}

export function createMember(payload: {
  student_no: string
  name: string
  class_name?: string | null
}) {
  return http.post<Member>('/members', payload)
}

export function deleteMember(id: number) {
  return http.delete<void>(`/members/${id}`)
}

export function importMembersCsv(file: File) {
  const form = new FormData()
  form.append('file', file)
  // 大名册导入可能远慢于常规请求(后端逐行查重):单独放宽到 120s,
  // 防止 UI 10s 超时误报失败而后端仍在执行并提交(Phase 2 审阅 L3)
  return http.post<ImportReport>('/members/import', form, { timeout: 120_000 })
}

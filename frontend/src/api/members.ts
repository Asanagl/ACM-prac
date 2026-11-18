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
  return http.post<ImportReport>('/members/import', form)
}

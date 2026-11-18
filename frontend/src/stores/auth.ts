import { defineStore } from 'pinia'
import { computed, ref } from 'vue'

import http, { EXPIRES_KEY, TOKEN_KEY } from '@/api/http'

export const useAuthStore = defineStore('auth', () => {
  const token = ref<string | null>(localStorage.getItem(TOKEN_KEY))
  const expiresAt = ref<number>(Number(localStorage.getItem(EXPIRES_KEY) ?? 0))

  // 本地过期预检(收窄"过期 token 躺在 localStorage 装登录态"的窗口);后端仍是唯一裁决者
  const isAuthenticated = computed(() => !!token.value && Date.now() < expiresAt.value)

  function setSession(newToken: string | null, expiresAtIso?: string) {
    token.value = newToken
    if (newToken) {
      const ms = expiresAtIso ? new Date(expiresAtIso).getTime() : 0
      expiresAt.value = ms
      localStorage.setItem(TOKEN_KEY, newToken)
      localStorage.setItem(EXPIRES_KEY, String(ms))
    } else {
      expiresAt.value = 0
      localStorage.removeItem(TOKEN_KEY)
      localStorage.removeItem(EXPIRES_KEY)
    }
  }

  async function login(password: string) {
    const { data } = await http.post<{ access_token: string; expires_at: string }>('/auth/login', {
      password,
    })
    setSession(data.access_token, data.expires_at)
  }

  function logout() {
    setSession(null)
  }

  return { token, isAuthenticated, login, logout }
})

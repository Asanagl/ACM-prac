import { defineStore } from 'pinia'
import { computed, ref } from 'vue'

import http, { TOKEN_KEY } from '@/api/http'

export const useAuthStore = defineStore('auth', () => {
  const token = ref<string | null>(localStorage.getItem(TOKEN_KEY))
  const isAuthenticated = computed(() => !!token.value)

  function setToken(value: string | null) {
    token.value = value
    if (value) {
      localStorage.setItem(TOKEN_KEY, value)
    } else {
      localStorage.removeItem(TOKEN_KEY)
    }
  }

  async function login(password: string) {
    const { data } = await http.post<{ access_token: string }>('/auth/login', { password })
    setToken(data.access_token)
  }

  function logout() {
    setToken(null)
  }

  return { token, isAuthenticated, login, logout }
})

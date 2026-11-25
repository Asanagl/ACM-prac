import axios from 'axios'

import { safeGet, safeRemove } from '@/utils/storage'

/**
 * 统一 axios 实例。
 * - baseURL 用同源相对路径 /api:开发期由 Vite 代理到 :8000,生产由 Caddy 反代,前端无需感知环境
 * - token 存 localStorage(单管理员 MVP,接受 XSS 面换实现简单;权衡与禁令见 CLAUDE.md 架构决策 5)
 */
export const TOKEN_KEY = 'acm_token'
export const EXPIRES_KEY = 'acm_token_expires_at'

// 公开页面:401 不触发跳转(签到页无登录概念;登录页自身的 401 交给表单展示,防死循环)
const PUBLIC_PAGES = ['/login', '/checkin']

const http = axios.create({
  baseURL: '/api',
  timeout: 10000,
})

// 安全读写 localStorage(隐私模式下会抛错,见 utils/storage.ts)
// 请求拦截:自动注入 JWT
http.interceptors.request.use((config) => {
  const token = safeGet(TOKEN_KEY)
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

// 响应拦截:401 统一清凭据并跳登录页,携带当前地址作回跳参数。
// 登录接口判断用 endsWith:baseURL 不会并入 config.url(axios 1.21 实测),
// 但 endsWith 可兼容 '/api/auth/login'、带 query 等将来写法,避免豁免静默失效。
http.interceptors.response.use(
  (resp) => resp,
  (error) => {
    const status: number | undefined = error.response?.status
    const url: string = error.config?.url ?? ''
    const isLoginCall = url.endsWith('/auth/login')
    const onPublicPage = PUBLIC_PAGES.some((p) => window.location.pathname.startsWith(p))
    if (status === 401 && !isLoginCall && !onPublicPage) {
      safeRemove(TOKEN_KEY)
      safeRemove(EXPIRES_KEY)
      const next = encodeURIComponent(window.location.pathname + window.location.search)
      window.location.assign(`/login?next=${next}`)
    }
    return Promise.reject(error)
  },
)

export default http

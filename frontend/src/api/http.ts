import axios from 'axios'

/**
 * 统一 axios 实例。
 * - baseURL 用同源相对路径 /api:开发期由 Vite 代理到 :8000,生产由 Nginx 反代,前端无需感知环境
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

// 浏览器「阻止所有 Cookie/存储」时 localStorage 读写会抛 SecurityError。
// 这里读不到就当作没有 token:请求照常发出(由后端 401 决定),而不是让所有请求在拦截器里被拒。
function safeGet(key: string): string | null {
  try {
    return localStorage.getItem(key)
  } catch {
    return null
  }
}

function safeRemove(key: string): void {
  try {
    localStorage.removeItem(key)
  } catch {
    /* 存储不可用:没有可清除的东西 */
  }
}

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

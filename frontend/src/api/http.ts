import axios from 'axios'

/**
 * 统一 axios 实例。
 * - baseURL 用同源相对路径 /api:开发期由 Vite 代理到 :8000,生产由 Nginx 反代,前端无需感知环境
 * - token 存 localStorage(单管理员 MVP;密钥只进 env,前端只持有短期 JWT)
 */
export const TOKEN_KEY = 'acm_token'

const http = axios.create({
  baseURL: '/api',
  timeout: 10000,
})

// 请求拦截:自动注入 JWT
http.interceptors.request.use((config) => {
  const token = localStorage.getItem(TOKEN_KEY)
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

// 响应拦截:401 一律清凭据并跳登录页(登录接口自身的 401 交给页面展示,避免死循环)
http.interceptors.response.use(
  (resp) => resp,
  (error) => {
    const status: number | undefined = error.response?.status
    const isLoginCall: boolean = error.config?.url === '/auth/login'
    if (status === 401 && !isLoginCall) {
      localStorage.removeItem(TOKEN_KEY)
      window.location.assign('/login')
    }
    return Promise.reject(error)
  },
)

export default http

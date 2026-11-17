import axios from 'axios'

/**
 * 统一 axios 实例。
 * - baseURL 用同源相对路径 /api:开发期由 Vite 代理到 :8000,生产由 Nginx 反代,前端无需感知环境
 * - 请求拦截器(注入 JWT)与响应拦截器(401 统一跳登录)随 Phase 1 加入
 */
const http = axios.create({
  baseURL: '/api',
  timeout: 10000,
})

export default http

import { createRouter, createWebHistory } from 'vue-router'

import { TOKEN_KEY } from '@/api/http'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', redirect: '/dashboard' },
    { path: '/login', name: 'login', component: () => import('@/views/LoginView.vue') },
    { path: '/checkin', name: 'checkin', component: () => import('@/views/CheckinView.vue') },
    { path: '/dashboard', name: 'dashboard', component: () => import('@/views/DashboardView.vue') },
    { path: '/members', name: 'members', component: () => import('@/views/MembersView.vue') },
    { path: '/sessions', name: 'sessions', component: () => import('@/views/SessionsView.vue') },
  ],
})

// 公开路由:登录页与成员签到页(成员无账号,凭签到码+学号签到)
const PUBLIC_ROUTES = new Set(['login', 'checkin'])

// 全局守卫:非公开路由必须持有 token,否则跳登录页并携带回跳地址。
// 直接读 localStorage 而非 pinia store,避免守卫对 store 初始化时序的依赖;
// token 真伪由后端校验,前端守卫只做 UX 层的重定向(401 拦截器兜底)。
router.beforeEach((to) => {
  const hasToken = !!localStorage.getItem(TOKEN_KEY)
  if (!PUBLIC_ROUTES.has(String(to.name)) && !hasToken) {
    return { name: 'login', query: { next: to.fullPath } }
  }
  return true
})

export default router

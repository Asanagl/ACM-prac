import { createRouter, createWebHistory } from 'vue-router'

import { EXPIRES_KEY, TOKEN_KEY } from '@/api/http'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', redirect: '/dashboard' },
    { path: '/login', name: 'login', component: () => import('@/views/LoginView.vue') },
    { path: '/checkin', name: 'checkin', component: () => import('@/views/CheckinView.vue') },
    { path: '/dashboard', name: 'dashboard', component: () => import('@/views/DashboardView.vue') },
    { path: '/members', name: 'members', component: () => import('@/views/MembersView.vue') },
    { path: '/sessions', name: 'sessions', component: () => import('@/views/SessionsView.vue') },
    {
      path: '/sessions/:id',
      name: 'session-detail',
      component: () => import('@/views/SessionDetailView.vue'),
    },
    // catch-all:未知路径统一回看板,杜绝空白页(含 login?next= 的失效深链)
    { path: '/:pathMatch(.*)*', redirect: '/dashboard' },
  ],
})

// 公开路由:登录页与成员签到页(成员无账号,凭签到码+学号签到)。
// 按 name 白名单是 fail-closed 设计:忘写 name 的新路由默认受保护。
const PUBLIC_ROUTES = new Set(['login', 'checkin'])

// 守卫直接读 localStorage(不依赖 pinia 初始化时序)+ 过期预检;
// token 真伪仍由后端裁决(401 拦截器兜底),前端判断只做 UX 层重定向。
function hasValidToken(): boolean {
  const token = localStorage.getItem(TOKEN_KEY)
  const expiresAt = Number(localStorage.getItem(EXPIRES_KEY) ?? 0)
  return !!token && Date.now() < expiresAt
}

router.beforeEach((to) => {
  if (!PUBLIC_ROUTES.has(String(to.name)) && !hasValidToken()) {
    return { name: 'login', query: { next: to.fullPath } }
  }
  return true
})

export default router

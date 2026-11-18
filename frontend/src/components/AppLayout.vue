<script setup lang="ts">
import { useRouter } from 'vue-router'

import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const router = useRouter()

function onLogout() {
  auth.logout()
  router.push({ name: 'login' })
}
</script>

<template>
  <div class="min-h-screen bg-gray-50">
    <header class="border-b border-gray-200 bg-white">
      <div class="mx-auto flex max-w-5xl items-center justify-between px-4 py-3">
        <div class="flex items-center gap-6">
          <span class="font-bold text-gray-900">ACM 训练管理</span>
          <nav class="flex gap-4 text-sm font-medium">
            <RouterLink
              to="/dashboard"
              class="text-gray-600 hover:text-blue-600"
              active-class="!text-blue-600"
              >看板</RouterLink
            >
            <RouterLink
              to="/members"
              class="text-gray-600 hover:text-blue-600"
              active-class="!text-blue-600"
              >成员</RouterLink
            >
            <RouterLink
              to="/sessions"
              class="text-gray-600 hover:text-blue-600"
              active-class="!text-blue-600"
              >场次</RouterLink
            >
          </nav>
        </div>
        <button class="text-sm text-gray-500 transition hover:text-red-600" @click="onLogout">
          退出登录
        </button>
      </div>
    </header>
    <main class="mx-auto max-w-5xl p-4">
      <slot />
    </main>
  </div>
</template>

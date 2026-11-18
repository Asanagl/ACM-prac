<script setup lang="ts">
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const router = useRouter()
const route = useRoute()

const password = ref('')
const error = ref('')
const loading = ref(false)

async function onSubmit() {
  if (loading.value || !password.value) return
  loading.value = true
  error.value = ''
  try {
    await auth.login(password.value)
    const next = typeof route.query.next === 'string' ? route.query.next : '/dashboard'
    router.push(next)
  } catch {
    error.value = '登录失败:密码错误或服务器不可用'
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <main class="flex min-h-screen items-center justify-center bg-gray-100 p-4">
    <form class="w-full max-w-sm rounded-xl bg-white p-8 shadow" @submit.prevent="onSubmit">
      <h1 class="text-xl font-bold text-gray-900">ACM 训练管理</h1>
      <p class="mt-1 text-sm text-gray-500">管理员登录</p>

      <label class="mt-6 block text-sm font-medium text-gray-700" for="password">密码</label>
      <input
        id="password"
        v-model="password"
        type="password"
        autocomplete="current-password"
        required
        class="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 focus:border-blue-500 focus:outline-none"
      />

      <p v-if="error" class="mt-3 text-sm text-red-600" role="alert">{{ error }}</p>

      <button
        type="submit"
        :disabled="loading"
        class="mt-6 w-full rounded-md bg-blue-600 px-4 py-2 font-medium text-white transition hover:bg-blue-700 disabled:opacity-50"
      >
        {{ loading ? '登录中…' : '登录' }}
      </button>
    </form>
  </main>
</template>

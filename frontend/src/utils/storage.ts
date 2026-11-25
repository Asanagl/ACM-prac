/**
 * localStorage 的安全读写。
 *
 * 浏览器「阻止所有 Cookie/网站数据」时,getItem/removeItem 会抛 SecurityError。
 * 未加保护时,请求拦截器在注入 token 这一步就抛错,导致所有 API 请求在客户端失败
 * (签到页会表现为「签到失败」,审阅 M3)。读不到就当作没有 token;清除失败无副作用。
 */

export function safeGet(key: string): string | null {
  try {
    return localStorage.getItem(key)
  } catch {
    return null
  }
}

export function safeRemove(key: string): void {
  try {
    localStorage.removeItem(key)
  } catch {
    /* 存储不可用:没有可清除的东西 */
  }
}

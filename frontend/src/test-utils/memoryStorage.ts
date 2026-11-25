/**
 * 内存版 Storage 替身。
 *
 * 为什么需要:Node 26 自带的全局 `localStorage` 在未提供 `--localstorage-file` 时是 undefined,
 * 会盖掉 jsdom 提供的那个,于是测试里 `localStorage.clear()` 直接 TypeError。
 * 这只影响测试环境,浏览器里不受影响。用 `vi.stubGlobal('localStorage', makeStorage())` 注入。
 */
export function makeStorage() {
  const m = new Map<string, string>()
  return {
    getItem: (k: string) => (m.has(k) ? m.get(k)! : null),
    setItem: (k: string, v: string) => void m.set(k, String(v)),
    removeItem: (k: string) => void m.delete(k),
    clear: () => m.clear(),
    key: (i: number) => [...m.keys()][i] ?? null,
    get length() {
      return m.size
    },
  }
}

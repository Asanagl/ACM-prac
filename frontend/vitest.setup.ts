/**
 * 只过滤 jsdom 的一条已知良性提示,其余 stderr / console.error 一律照常输出。
 *
 * ECharts/zrender 即使用 SVG 渲染器,初始化时也会创建 canvas 来测量文字宽度;jsdom 没有 canvas
 * 实现,于是对每次 getContext 调用都经 virtual console 发出 "Not implemented"(随后 zrender 回退
 * 到估算宽度)。它只影响文字测量精度,与本项目的断言(DOM 里是否生成可执行元素)无关,
 * 却会产生数十行噪声、淹没真正的失败。
 *
 * 为什么拦截 console.error 而不是 process.stderr.write:jsdom 的 not-implemented 走 virtual console
 * → console.error,再由 vitest 在更上层捕获并转发;只包 process.stderr.write 时实测完全无效(噪声
 * 仍是 51 条)。
 *
 * 刻意做成【精确匹配】而不是屏蔽所有 console.error:一旦出现别的错误,仍会原样显示。
 * 也不安装 `canvas` 原生包:它需要编译原生依赖,为了去掉一条提示不值得。
 */
const NOISE = 'HTMLCanvasElement.prototype.getContext'
const originalError = console.error.bind(console)

console.error = (...args: unknown[]) => {
  const first = args[0]
  const text = first instanceof Error ? first.message : String(first)
  if (text.includes(NOISE)) return
  originalError(...args)
}

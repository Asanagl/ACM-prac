// @vitest-environment jsdom
/**
 * 端到端:真实 ECharts + 真实 DOM。
 *
 * 单测只能证明「转义函数是对的」,证明不了「它被接到了 tooltip 上」「渲染出来真的安全」。
 * XSS 链的最后一环是 ECharts 对自定义 formatter 返回值直接 `innerHTML =`,所以必须在真实渲染里验证。
 *
 * 用 SVG 渲染器:jsdom 没有 canvas。
 */
import * as echarts from 'echarts'
import { afterEach, describe, expect, it } from 'vitest'

import type { SessionRateRow } from '@/api/dashboard'
import { sessionRateTooltip } from '@/utils/tooltip'

const EVIL = '<img src=x onerror="window.__pwned=1">'
const row: SessionRateRow = {
  session_id: 1,
  title: EVIL,
  scheduled_at: null,
  created_at: '2026-11-19T00:00:00Z',
  checked_in: 1,
  roster_size: 2,
  rate: 0.5,
}

const mounted: HTMLElement[] = []
afterEach(() => mounted.splice(0).forEach((el) => el.remove()))

/**
 * 渲染并在【图表仍存活时】用 inspect 读取 DOM,之后才释放。
 *
 * 顺序很关键:chart.dispose() 会把 tooltip 节点一并移除。此前我先 dispose 再读,
 * 对照组因此连 <img> 都找不到而失败 —— 那个"红"来自测试写错了,而不是漏洞不存在。
 */
function renderTooltip<T>(formatter: () => string, inspect: (el: HTMLElement) => T): T {
  const el = document.createElement('div')
  document.body.appendChild(el)
  mounted.push(el)
  const chart = echarts.init(el, undefined, { renderer: 'svg', width: 600, height: 300 })
  try {
    chart.setOption({
      tooltip: { trigger: 'axis', formatter },
      xAxis: { type: 'category', data: ['a'] },
      yAxis: { type: 'value' },
      series: [{ type: 'bar', data: [50] }],
    })
    chart.dispatchAction({ type: 'showTip', seriesIndex: 0, dataIndex: 0 })
    return inspect(el)
  } finally {
    chart.dispose()
  }
}

describe('ECharts tooltip 真实 DOM 渲染', () => {
  it('对照组:未转义的 formatter 会在 DOM 里生成 <img> —— 证明漏洞真实存在、本测试方法有效', () => {
    const imgCount = renderTooltip(
      () => `${row.title}<br/>x`,
      (el) => el.querySelectorAll('img').length,
    )
    expect(imgCount).toBeGreaterThan(0)
  })

  it('经 sessionRateTooltip 的 formatter 不会生成 <img>/<script>/<iframe>,恶意文本按文字显示', () => {
    const { dangerous, text } = renderTooltip(
      () => sessionRateTooltip(row),
      (el) => ({
        dangerous: el.querySelectorAll('img, script, iframe').length,
        text: el.textContent ?? '',
      }),
    )
    expect(dangerous).toBe(0)
    expect(text).toContain('<img src=x')
  })
})

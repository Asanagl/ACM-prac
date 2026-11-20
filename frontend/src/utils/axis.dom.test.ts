// @vitest-environment jsdom
/**
 * 看板排行图的 y 轴标签含【成员姓名】(常来自第三方名册的 CSV 导入)。
 * 与 tooltip 不同,轴标签走 ECharts 的文本渲染(SVG <text> / Canvas),不经 innerHTML。
 * 这里用真实渲染验证:恶意姓名不会在 DOM 中生成可执行元素。
 * 另外 tooltip(axis 触发、未自定义 formatter)走 ECharts 自带的 encodeHTML。
 */
import * as echarts from 'echarts'
import { afterEach, describe, expect, it } from 'vitest'

const EVIL = '<img src=x onerror="window.__pwned=1">'
const mounted: HTMLElement[] = []
afterEach(() => mounted.splice(0).forEach((el) => el.remove()))

describe('排行图:恶意成员姓名', () => {
  it('轴标签与默认 tooltip 都不会生成可执行元素', () => {
    const el = document.createElement('div')
    document.body.appendChild(el)
    mounted.push(el)
    const chart = echarts.init(el, undefined, { renderer: 'svg', width: 600, height: 300 })
    // 先读 DOM 再 dispose(dispose 会移除 tooltip 节点);try 内返回以避免无意义的初始值
    const { dangerous, tipText } = (() => {
      try {
        chart.setOption({
          tooltip: { trigger: 'axis' }, // 与 DashboardView 排行图一致:未自定义 formatter
          xAxis: { type: 'value' },
          yAxis: { type: 'category', data: [`${EVIL}(2023010101)`] },
          series: [{ type: 'bar', data: [3] }],
        })
        chart.dispatchAction({ type: 'showTip', seriesIndex: 0, dataIndex: 0 })
        return {
          dangerous: el.querySelectorAll('img, script, iframe').length,
          tipText: el.textContent ?? '',
        }
      } finally {
        chart.dispose()
      }
    })()
    expect(dangerous).toBe(0)
    expect(tipText).toContain('<img src=x') // 作为文字显示
  })
})

import type { SessionRateRow } from '@/api/dashboard'

import { escapeHtml } from './html'

/**
 * 签到率的百分数(保留一位小数)。图上的柱高/标签、表格、tooltip 必须全部走这一个函数。
 *
 * 为什么必须统一:此前图用 `Math.round(r*1000)/10`、表格与 tooltip 用 `(r*100).toFixed(1)`。
 * 23/80=0.2875:`0.2875*100` 在浮点里是 28.749999999999996,toFixed 得 28.7;
 * 而 `0.2875*1000` 恰为 287.5,Math.round 得 28.8 —— 同一场次图上 28.8%、表里 28.7%。
 * (遍历 roster 1..400 × 签到 0..2×roster 共 160800 组,37 组不一致。)
 * 取整一律用「先 ×1000 再 Math.round」:这是更接近"四舍五入到一位小数"的直觉结果。
 */
export function ratePercent(rate: number): number {
  return Math.round(rate * 1000) / 10
}

/**
 * 签到率展示:null → "—"(应到人数为 0,无意义);>100% 如实显示、不截断。
 */
export function formatRate(r: Pick<SessionRateRow, 'rate'>): string {
  return r.rate === null ? '—' : `${ratePercent(r.rate).toFixed(1)}%`
}

/**
 * 看板「每场签到率」图的 tooltip 内容(HTML 字符串)。
 *
 * ECharts 对自定义 formatter 的返回值直接 `innerHTML =`,所以【所有用户可控的文本】必须先转义:
 * 这里的场次标题由管理员输入,是存储型 XSS 的入口(管理员 JWT 存在 localStorage)。
 * 数字字段本就不含用户文本,但统一过 escapeHtml,避免将来有人把字段改成字符串时埋雷。
 */
export function sessionRateTooltip(r: SessionRateRow | undefined): string {
  if (!r) return ''
  return [
    escapeHtml(r.title),
    `签到 ${escapeHtml(r.checked_in)} / 应到 ${escapeHtml(r.roster_size)}`,
    `签到率 ${escapeHtml(formatRate(r))}`,
  ].join('<br/>')
}

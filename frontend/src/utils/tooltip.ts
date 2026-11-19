import type { SessionRateRow } from '@/api/dashboard'

import { escapeHtml } from './html'

/**
 * 签到率展示:null → "—"(应到人数为 0,无意义);>100%(创建场次后才新增成员并签到)如实显示、不截断。
 */
export function formatRate(r: Pick<SessionRateRow, 'rate'>): string {
  return r.rate === null ? '—' : `${(r.rate * 100).toFixed(1)}%`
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

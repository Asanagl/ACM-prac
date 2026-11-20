import type { SessionRateRow } from '@/api/dashboard'

/**
 * 应到人数的提示文案。
 *
 * 为什么要有这些提示:应到人数是【管理员可修正的声明值】,默认取场次创建时刻的活跃成员数,而这个默认值
 * 在真实流程里经常不对 —— 签到要求学号是活跃成员,所以任何签到都发生在名册导入之后;
 * "先建场次、再导入新生名册"时,创建那一刻的名册是空的或偏小的。
 *
 * 文案的归因必须对:此前我把 >100% 写成"数据异常 / 创建后才新增了成员",等于把口径缺陷甩给管理员的数据,
 * 而管理员无法据此修正。正确的说法是:分母(应到人数)可能偏小,请去修正它。
 */
export type RosterHint = { kind: 'empty' | 'low'; text: string } | null

export function rosterHint(
  r: Pick<SessionRateRow, 'roster_size' | 'checked_in' | 'rate'>,
): RosterHint {
  if (r.roster_size === 0) {
    return {
      kind: 'empty',
      text: '创建时名册为空,应到人数为 0,无法计算签到率。请在场次详情补充应到人数。',
    }
  }
  if (r.rate !== null && r.rate > 1) {
    return {
      kind: 'low',
      text: `签到 ${r.checked_in} 人已超过应到人数 ${r.roster_size},应到人数可能偏小。可在场次详情修正。`,
    }
  }
  return null
}

/** 解析「应到人数」输入框:只接受非负整数(含 0);空串/小数/负数/非数字返回 null */
export function parseRosterInput(raw: string): number | null {
  const t = raw.trim()
  if (!/^\d+$/.test(t)) return null
  const n = Number(t)
  return Number.isSafeInteger(n) && n <= 2_147_483_647 ? n : null
}

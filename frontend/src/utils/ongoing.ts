/**
 * 「正在进行的签到」卡片的纯逻辑:常量、过期判断、相对时间文案。
 *
 * 独立成纯函数(把 now 作为参数传入)是为了能确定性地测边界,不依赖真实时钟。
 */

/** 轮询间隔。进行中的签到人数在变,不刷新就失去意义;10 秒对单管理员足够实时又不给后端添负担 */
export const ONGOING_POLL_MS = 10_000

/**
 * 场次开启超过多久仍是 open,就提示"是否忘记关闭"。
 * 这个卡片会把所有 status=open 的场次都当作"正在进行"展示,而管理员常忘记关场次
 * (Phase 5 审阅提醒过),不加提示就会把早已结束的场次误报为"正在进行"。
 */
export const STALE_OPEN_HOURS = 24

const MIN = 60_000
const HOUR = 60 * MIN
const DAY = 24 * HOUR

/** 创建时间解析失败(NaN)时返回 null,调用方据此不显示相对时间也不报过期 */
function elapsedMs(createdAtIso: string, nowMs: number): number | null {
  const t = new Date(createdAtIso).getTime()
  if (Number.isNaN(t)) return null
  return nowMs - t
}

/** 开启已超过 STALE_OPEN_HOURS(严格大于)。创建时间无法解析或在未来(时钟偏差)→ false */
export function isStaleOpen(createdAtIso: string, nowMs: number = Date.now()): boolean {
  const e = elapsedMs(createdAtIso, nowMs)
  return e !== null && e > STALE_OPEN_HOURS * HOUR
}

/** 「刚刚 / N 分钟前 / N 小时前 / N 天前」。无法解析返回空串;未来时间(时钟偏差)按"刚刚" */
export function openedAgoText(createdAtIso: string, nowMs: number = Date.now()): string {
  const e = elapsedMs(createdAtIso, nowMs)
  if (e === null) return ''
  if (e < MIN) return '刚刚'
  if (e < HOUR) return `${Math.floor(e / MIN)} 分钟前`
  if (e < DAY) return `${Math.floor(e / HOUR)} 小时前`
  return `${Math.floor(e / DAY)} 天前`
}

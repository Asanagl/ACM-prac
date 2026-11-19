/**
 * HTML 转义。
 *
 * 为什么需要:ECharts 对【自定义 formatter 返回的字符串】直接 `el.innerHTML = content`,不做任何转义
 * (只有它自己生成的默认 tooltip 才会 encodeHTML)。看板的 tooltip 里拼接了场次标题与成员姓名:
 * 标题由管理员输入,姓名常来自第三方名册的 CSV 导入 —— 一条恶意姓名/标题就是存储型 XSS,
 * 而管理员 JWT 存在 localStorage,后果是令牌被盗。所以凡是把用户数据拼进 HTML 字符串的地方
 * 都必须先过这个函数。
 *
 * 五个字符全部转义:& < > " ' ——
 * 只转 < > 不够:内容若被放进属性值(如 title="...")里,引号可以逃出属性。
 */
const ESCAPES: Record<string, string> = {
  '&': '&amp;',
  '<': '&lt;',
  '>': '&gt;',
  '"': '&quot;',
  "'": '&#39;',
}

export function escapeHtml(value: unknown): string {
  return String(value).replace(/[&<>"']/g, (ch) => ESCAPES[ch] as string)
}

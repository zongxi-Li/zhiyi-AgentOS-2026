/**
 * HTML 转义。抽出共享实现，避免在 markdown / math / 组件里各留一份拷贝。
 *
 * 转义顺序有讲究：`&` 必须第一个替换，否则会把后面已生成的 `&lt;` 二次转义成 `&amp;lt;`。
 */
export const escapeHtml = (raw: string) => raw
  .replace(/&/g, '&amp;')
  .replace(/</g, '&lt;')
  .replace(/>/g, '&gt;')
  .replace(/"/g, '&quot;')
  .replace(/'/g, '&#39;')

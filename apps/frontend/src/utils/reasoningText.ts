/**
 * 思考正文以 <pre> 原样展示，模型常以空行分段。
 * 展示时把连续空行压成单个换行，贴近参考视觉，避免段间出现一整行空白。
 */
export function formatReasoningText(text: string): string {
  return text.replace(/[ \t]*\r?\n(?:[ \t]*\r?\n)+/g, '\n')
}

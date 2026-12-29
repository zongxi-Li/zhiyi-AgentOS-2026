// 对话字体大小：唯一事实源是 appSettings.chatFontSize（缺省 16px）。
// 设置页「外观 → 界面」负责写入，启动时由 main.ts 读回并写入根元素 CSS 变量，
// 聊天区消息正文通过 var(--chat-font-size) 继承字号。

export const CHAT_FONT_SIZE_MIN = 12
export const CHAT_FONT_SIZE_MAX = 22
export const CHAT_FONT_SIZE_STEP = 1
export const CHAT_FONT_SIZE_DEFAULT = 16
export const CHAT_FONT_SIZE_CSS_VAR = '--chat-font-size'

export function normalizeChatFontSize(value: unknown): number {
  const size = Number(value)
  if (!Number.isFinite(size)) return CHAT_FONT_SIZE_DEFAULT
  const stepped = Math.round(size / CHAT_FONT_SIZE_STEP) * CHAT_FONT_SIZE_STEP
  return Math.min(CHAT_FONT_SIZE_MAX, Math.max(CHAT_FONT_SIZE_MIN, stepped))
}

export function readChatFontSize(): number {
  try {
    const raw = localStorage.getItem('appSettings')
    if (!raw) return CHAT_FONT_SIZE_DEFAULT
    const parsed = JSON.parse(raw) as { chatFontSize?: unknown }
    return parsed && typeof parsed === 'object'
      ? normalizeChatFontSize(parsed.chatFontSize)
      : CHAT_FONT_SIZE_DEFAULT
  } catch {
    return CHAT_FONT_SIZE_DEFAULT
  }
}

export function applyChatFontSize(value: number): void {
  if (typeof document === 'undefined') return
  const size = normalizeChatFontSize(value)
  document.documentElement.style.setProperty(CHAT_FONT_SIZE_CSS_VAR, `${size}px`)
}

export function initChatFontSize(): void {
  applyChatFontSize(readChatFontSize())
}

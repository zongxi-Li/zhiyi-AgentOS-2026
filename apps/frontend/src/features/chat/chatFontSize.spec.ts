import { beforeEach, describe, expect, it } from 'vitest'
import {
  CHAT_FONT_SIZE_CSS_VAR,
  CHAT_FONT_SIZE_DEFAULT,
  CHAT_FONT_SIZE_MAX,
  CHAT_FONT_SIZE_MIN,
  applyChatFontSize,
  initChatFontSize,
  normalizeChatFontSize,
  readChatFontSize
} from './chatFontSize'

describe('chatFontSize', () => {
  beforeEach(() => {
    localStorage.clear()
    document.documentElement.style.removeProperty(CHAT_FONT_SIZE_CSS_VAR)
  })

  it('normalizes values into the supported range', () => {
    expect(normalizeChatFontSize(CHAT_FONT_SIZE_MIN - 5)).toBe(CHAT_FONT_SIZE_MIN)
    expect(normalizeChatFontSize(CHAT_FONT_SIZE_MAX + 5)).toBe(CHAT_FONT_SIZE_MAX)
    expect(normalizeChatFontSize(17.4)).toBe(17)
    expect(normalizeChatFontSize(undefined)).toBe(CHAT_FONT_SIZE_DEFAULT)
    expect(normalizeChatFontSize('nope')).toBe(CHAT_FONT_SIZE_DEFAULT)
  })

  it('reads the persisted value and falls back for legacy or broken payloads', () => {
    expect(readChatFontSize()).toBe(CHAT_FONT_SIZE_DEFAULT)
    localStorage.setItem('appSettings', JSON.stringify({ language: 'zh-CN' }))
    expect(readChatFontSize()).toBe(CHAT_FONT_SIZE_DEFAULT)
    localStorage.setItem('appSettings', '{broken')
    expect(readChatFontSize()).toBe(CHAT_FONT_SIZE_DEFAULT)
    localStorage.setItem('appSettings', JSON.stringify({ chatFontSize: 20 }))
    expect(readChatFontSize()).toBe(20)
  })

  it('writes the css variable on the document root and initializes from storage', () => {
    localStorage.setItem('appSettings', JSON.stringify({ chatFontSize: 18 }))
    initChatFontSize()
    expect(document.documentElement.style.getPropertyValue(CHAT_FONT_SIZE_CSS_VAR)).toBe('18px')
    applyChatFontSize(99)
    expect(document.documentElement.style.getPropertyValue(CHAT_FONT_SIZE_CSS_VAR)).toBe(`${CHAT_FONT_SIZE_MAX}px`)
  })
})

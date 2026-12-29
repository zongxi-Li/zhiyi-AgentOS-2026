import { describe, expect, it } from 'vitest'
import { formatReasoningText } from './reasoningText'

describe('formatReasoningText', () => {
  it('collapses blank lines between paragraphs into a single newline', () => {
    expect(formatReasoningText('第一段\n\n第二段\n  \n第三段')).toBe('第一段\n第二段\n第三段')
  })

  it('keeps ordinary line breaks and single blank-free content intact', () => {
    expect(formatReasoningText('line 1\nline 2')).toBe('line 1\nline 2')
  })

  it('handles CRLF and multiple blank lines', () => {
    expect(formatReasoningText('a\r\n\r\n\r\nb')).toBe('a\nb')
  })
})

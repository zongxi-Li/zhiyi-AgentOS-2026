import { describe, expect, it } from 'vitest'
import type { Message } from './message'
import {
  assistantAnswerBlocks, assistantAnswerMarkdown, buildChatTurns, buildTurnOutline,
  countToolCalls, extractAssistantOutline, userMessagePreview
} from './turns'

const message = (patch: Partial<Message> & Pick<Message, 'id' | 'role' | 'content'>): Message => ({
  createdAt: new Date('2026-12-26T10:00:00Z'),
  ...patch
}) as Message

describe('extractAssistantOutline', () => {
  it('lists h1-h3 headings with their place among the rendered headings', () => {
    const outline = extractAssistantOutline([
      '# 标题一',
      '',
      '正文第一段',
      '',
      '## 二级 **加粗**',
      '',
      '### 三级',
      '',
      '#### 四级不进入预览'
    ].join('\n'))
    expect(outline).toEqual([
      { kind: 'heading', level: 1, text: '标题一', headingIndex: 0 },
      { kind: 'heading', level: 2, text: '二级 加粗', headingIndex: 1 },
      { kind: 'heading', level: 3, text: '三级', headingIndex: 2 }
    ])
  })

  it('falls back to the first paragraph and strips inline formatting', () => {
    const outline = extractAssistantOutline('第一段有 `code` 和 [链接](https://example.com)\n\n第二段')
    expect(outline).toEqual([
      { kind: 'paragraph', text: '第一段有 code 和 链接' }
    ])
  })

  it('keeps headings ahead of any paragraph', () => {
    expect(extractAssistantOutline('开头段落\n\n## 小标题')).toEqual([
      { kind: 'heading', level: 2, text: '小标题', headingIndex: 0 }
    ])
  })

  it('ignores headings inside fenced code blocks and tables', () => {
    const outline = extractAssistantOutline([
      '```md',
      '# 不是标题',
      '```',
      '',
      '| a | b |',
      '| --- | --- |',
      '| 1 | 2 |',
      '',
      '## 真标题'
    ].join('\n'))
    expect(outline).toEqual([
      { kind: 'heading', level: 2, text: '真标题', headingIndex: 0 }
    ])
  })

  it('does not count a repeated adjacent heading twice, matching the renderer', () => {
    expect(extractAssistantOutline('# 相同\n\n# 相同\n\n正文')).toEqual([
      { kind: 'heading', level: 1, text: '相同', headingIndex: 0 }
    ])
  })

  it('numbers headings across skipped levels', () => {
    expect(extractAssistantOutline('## A\n\n#### 跳过\n\n### B')).toEqual([
      { kind: 'heading', level: 2, text: 'A', headingIndex: 0 },
      { kind: 'heading', level: 3, text: 'B', headingIndex: 1 }
    ])
  })

  it('skips lists, quotes and tables when looking for the first paragraph', () => {
    const outline = extractAssistantOutline('- 列表项\n\n> 引用\n\n| a | b |\n| --- | --- |\n| 1 | 2 |\n\n真正的第一段')
    expect(outline).toEqual([{ kind: 'paragraph', text: '真正的第一段' }])
  })

  it('returns nothing when the reply has neither headings nor a paragraph', () => {
    expect(extractAssistantOutline('| a | b |\n| --- | --- |\n| 1 | 2 |')).toEqual([])
    expect(extractAssistantOutline('```ts\nconst a = 1\n```')).toEqual([])
    expect(extractAssistantOutline('')).toEqual([])
  })
})

describe('buildTurnOutline', () => {
  it('continues heading indexes across answer blocks', () => {
    expect(buildTurnOutline(['# 第一块', '## 第二块'])).toEqual([
      { kind: 'heading', level: 1, text: '第一块', headingIndex: 0 },
      { kind: 'heading', level: 2, text: '第二块', headingIndex: 1 }
    ])
  })

  it('uses the first paragraph when no block has a heading', () => {
    expect(buildTurnOutline(['第一段', '第二段'])).toEqual([{ kind: 'paragraph', text: '第一段' }])
  })
})

describe('assistant answer extraction', () => {
  it('uses the trailing text blocks of a transcript as the visible answer', () => {
    const reply = message({
      id: 'a1', role: 'assistant', content: '旧的中间文本',
      transcript: [
        { id: 'r1', kind: 'reasoning', state: 'complete', text: '思考' },
        { id: 't1', kind: 'tool', state: 'completed', toolName: 'read' },
        { id: 'x1', kind: 'text', state: 'complete', text: '# 最终回答' },
        { id: 'x2', kind: 'text', state: 'complete', text: '补充说明' }
      ]
    })
    expect(assistantAnswerBlocks(reply)).toEqual(['# 最终回答', '补充说明'])
    expect(assistantAnswerMarkdown(reply)).toBe('# 最终回答\n\n补充说明')
  })

  it('shows no answer when a transcript has no trailing text block, as MessageBubble does', () => {
    const reply = message({
      id: 'a2', role: 'assistant', content: '不会显示',
      transcript: [{ id: 'r1', kind: 'reasoning', state: 'complete', text: '只有思考' }]
    })
    expect(assistantAnswerBlocks(reply)).toEqual([])
  })

  it('falls back to content when there is no transcript', () => {
    const reply = message({ id: 'a3', role: 'assistant', content: '  ## 回答  ' })
    expect(assistantAnswerBlocks(reply)).toEqual(['## 回答'])
  })

  it('counts tool calls from the transcript when present', () => {
    const assistant = (patch: Partial<Message>) => message({ id: 'a', role: 'assistant', content: '', ...patch })
    expect(countToolCalls(assistant({
      transcript: [
        { id: '1', kind: 'tool', state: 'completed', toolName: 'read' },
        { id: '2', kind: 'reasoning', state: 'complete' },
        { id: '3', kind: 'tool', state: 'completed', toolName: 'bash' }
      ],
      executionSummary: [{ stage: 'tool:read:1', status: 'completed', description: '' }]
    }))).toBe(2)
    expect(countToolCalls(assistant({
      executionSummary: [
        { stage: 'tool:read:1', status: 'completed', description: '' },
        { stage: 'tool:bash:2', status: 'completed', description: '' },
        { stage: 'chat_stream', status: 'completed', description: '' }
      ]
    }))).toBe(2)
    expect(countToolCalls(assistant({
      transcript: [{ id: 'x', kind: 'text', state: 'complete', text: '无工具' }],
      executionSummary: [{ stage: 'tool:read:1', status: 'completed', description: '' }]
    }))).toBe(0)
    expect(countToolCalls(message({ id: 'u', role: 'user', content: 'hi' }))).toBe(0)
  })
})

describe('buildChatTurns', () => {
  it('groups each user prompt with the replies after it', () => {
    const turns = buildChatTurns([
      message({ id: 1, role: 'user', content: '  问题一\n第二行  ' }),
      message({ id: 2, role: 'assistant', content: '# 答一' }),
      message({ id: 3, role: 'user', content: '', fileUrl: '/api/files/1' }),
      message({
        id: 4, role: 'assistant', content: '',
        transcript: [
          { id: 'r', kind: 'reasoning', state: 'complete', text: '思考' },
          { id: 't1', kind: 'tool', state: 'completed', toolName: 'read' },
          { id: 't2', kind: 'tool', state: 'completed', toolName: 'bash' },
          { id: 'x', kind: 'text', state: 'complete', text: '- 要点一\n- 要点二' }
        ]
      }),
      message({ id: 5, role: 'assistant', content: '补充说明' })
    ])

    expect(turns).toHaveLength(2)
    expect(turns[0]).toMatchObject({
      index: 0, userMessageId: 1, userText: '问题一\n第二行', toolCount: 0,
      assistants: [{ messageId: 2, outline: [{ kind: 'heading', level: 1, text: '答一', headingIndex: 0 }] }]
    })
    expect(turns[1]).toMatchObject({
      index: 1, userMessageId: 3, userText: '[文件附件]', toolCount: 2
    })
    expect(turns[1]!.assistants.map(item => item.messageId)).toEqual([4, 5])
    expect(turns[1]!.assistants[1]).toMatchObject({
      outline: [{ kind: 'paragraph', text: '补充说明' }]
    })
  })

  it('keeps a reply that starts the transcript in a turn of its own', () => {
    const turns = buildChatTurns([message({ id: 'a0', role: 'assistant', content: '开场说明' })])
    expect(turns).toEqual([{
      index: 0, userMessageId: null, userText: '', toolCount: 0,
      assistants: [{ messageId: 'a0', markdown: '开场说明', outline: [{ kind: 'paragraph', text: '开场说明' }] }]
    }])
  })

  it('returns no turns for an empty conversation', () => {
    expect(buildChatTurns([])).toEqual([])
  })

  it('truncates very long user previews and labels empty prompts', () => {
    expect(userMessagePreview(message({ id: 1, role: 'user', content: '字'.repeat(700) }))).toHaveLength(601)
    expect(userMessagePreview(message({ id: 2, role: 'user', content: '  ' }))).toBe('（空消息）')
  })
})

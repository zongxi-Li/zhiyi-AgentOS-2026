import { describe, expect, it } from 'vitest'
import type { ContextComposition } from '@zhiyi/shared/chat-stream'
import type { Message } from './message'
import {
  contextComposition, contextIconName, contextPanelModel, contextRules, contextTimeline,
  formatContextUnits, layoutContextMap, shareLabel
} from './contextBreakdown'

const assistant = (overrides: Partial<Message> = {}): Message => ({
  id: 'a', role: 'assistant', content: '', ...overrides
} as Message)

describe('context composition', () => {
  it('splits conversation text, reasoning, terminal output and images by UTF-8 bytes', () => {
    const { categories, totalUnits, hasPartial } = contextComposition([
      { id: 'u1', role: 'user', content: '你好', fileUrl: 'https://x/a.png' } as Message,
      assistant({
        id: 'a1',
        content: '回答',
        reasoningContent: '思考中',
        executionSummary: [{
          stage: 'tool:shell:call_1',
          status: 'completed',
          description: 'ls',
          terminal: { command: 'ls', cwd: '/repo', exitCode: 0, stdout: 'a\nb\n', stderr: '', timedOut: false, truncated: false }
        }]
      })
    ])

    const byId = Object.fromEntries(categories.map(category => [category.id, category]))
    expect(byId.messages!.units).toBe(new TextEncoder().encode('你好').length + new TextEncoder().encode('回答').length)
    expect(byId.reasoning!.units).toBe(new TextEncoder().encode('思考中').length)
    expect(byId.terminal!.units).toBe(new TextEncoder().encode('ls').length * 2
      + new TextEncoder().encode('/repo').length + new TextEncoder().encode('a\nb\n').length)
    expect(byId.terminal!.coverage).toBe('full')
    expect(byId.images!.units).toBe(8192)
    expect(totalUnits).toBe(categories.reduce((sum, category) => sum + category.units, 0))
    expect(hasPartial).toBe(false)
  })

  it('marks file and unknown tool output as partial because only summaries are kept', () => {
    const { categories, hasPartial } = contextComposition([
      assistant({
        id: 'a1',
        executionSummary: [
          { stage: 'tool:read:call_1', status: 'completed', description: '读取配置', activity: { kind: 'file_read', relativePath: 'src/a.ts', summary: '200 行' } },
          { stage: 'tool:search:call_2', status: 'completed', description: '检索' }
        ]
      })
    ])

    const byId = Object.fromEntries(categories.map(category => [category.id, category]))
    expect(byId.files!.coverage).toBe('partial')
    expect(byId.files!.items).toBe(1)
    expect(byId.otherTools!.coverage).toBe('partial')
    expect(hasPartial).toBe(true)
  })

  it('treats a truncated terminal output as a lower bound', () => {
    const { categories } = contextComposition([
      assistant({
        id: 'a1',
        executionSummary: [{
          stage: 'tool:shell:call_1', status: 'completed', description: 'log',
          terminal: { command: 'log', cwd: '', exitCode: 0, stdout: 'x'.repeat(50), stderr: '', timedOut: false, truncated: true }
        }]
      })
    ])
    expect(categories.find(category => category.id === 'terminal')!.coverage).toBe('partial')
  })

  it('does not count assistant content twice when a transcript is present', () => {
    const { categories } = contextComposition([
      assistant({
        id: 'a1',
        content: '最终回答',
        transcript: [
          { id: 'r1', kind: 'reasoning', state: 'complete', text: '想一下' },
          { id: 't1', kind: 'text', state: 'complete', text: '最终回答' }
        ]
      })
    ])
    const byId = Object.fromEntries(categories.map(category => [category.id, category]))
    expect(byId.messages!.units).toBe(new TextEncoder().encode('最终回答').length)
    expect(byId.reasoning!.units).toBe(new TextEncoder().encode('想一下').length)
  })

  it('points each category at the message that contributes most', () => {
    const { categories } = contextComposition([
      { id: 'u1', role: 'user', content: '短' } as Message,
      { id: 'u2', role: 'user', content: '很长很长很长很长' } as Message
    ])
    expect(categories.find(category => category.id === 'messages')!.topMessageId).toBe('u2')
  })
})

describe('context timeline', () => {
  it('uses provider watermarks and last-call usage only, never accumulated turn input', () => {
    const steps = contextTimeline([
      assistant({ id: 'a1', inputTokens: 9000, lastInputTokens: 1000, lastOutputTokens: 20 }),
      assistant({ id: 'a2', contextUsage: { usedTokens: 4000, maxTokens: 100000, measurement: 'provider', source: 'model' } }),
      assistant({ id: 'a3', contextUsage: { usedTokens: 3000, maxTokens: 100000, measurement: 'upper-bound', source: 'prepared' } })
    ])

    expect(steps.map(step => step.index)).toEqual([1, 2, 3])
    expect(steps[0]!.used).toBe(1020)
    // 第一条实测回复没有前值，按从空上下文起算。
    expect(steps[0]!.delta).toBe(1020)
    expect(steps[1]!.used).toBe(4000)
    expect(steps[1]!.delta).toBe(2980)
    // 估算上界不参与水位序列，也不产生增量。
    expect(steps[2]!.used).toBeNull()
    expect(steps[2]!.delta).toBeNull()
  })

  it('keeps a compaction drop as a negative delta', () => {
    const steps = contextTimeline([
      assistant({ id: 'a1', lastInputTokens: 200000, lastOutputTokens: 0 }),
      assistant({ id: 'a2', lastInputTokens: 40000, lastOutputTokens: 0 })
    ])
    expect(steps[1]!.delta).toBe(-160000)
  })

  it('compares a later measured reply against the last measured watermark', () => {
    const steps = contextTimeline([
      assistant({ id: 'a1', lastInputTokens: 100000, lastOutputTokens: 0 }),
      assistant({ id: 'a2' }),
      assistant({ id: 'a3', lastInputTokens: 120000, lastOutputTokens: 0 })
    ])
    expect(steps[1]!.delta).toBeNull()
    expect(steps[2]!.delta).toBe(20000)
  })

  it('reports cache ratio only when the vendor returned usable statistics', () => {
    const steps = contextTimeline([
      assistant({ id: 'a1', inputTokens: 1000, cachedTokens: 800, cacheUsageAvailable: true, lastInputTokens: 900 }),
      assistant({ id: 'a2', inputTokens: 1000, cachedTokens: 800, cacheUsageAvailable: false, lastInputTokens: 900 }),
      assistant({ id: 'a3', inputTokens: 1000, lastInputTokens: 900 })
    ])
    expect(steps[0]!.cacheRatio).toBeCloseTo(0.8)
    expect(steps[1]!.cacheRatio).toBeNull()
    expect(steps[2]!.cacheRatio).toBeNull()
  })
})

describe('context rules and formatting', () => {
  it('reads the merged fixed overhead from the latest assistant reply', () => {
    expect(contextRules([
      assistant({ id: 'a1', contextFixedTokens: 100, contextTokenMethod: 'utf8-upper-bound' }),
      assistant({ id: 'a2', contextFixedTokens: 8500, contextTokenMethod: 'utf8-upper-bound' })
    ])).toMatchObject({ units: 8500, methodLabel: 'UTF-8 保守上界', sourceMessageId: 'a2' })
    expect(contextRules([assistant({ id: 'a1' })]).units).toBeNull()
  })

  it('formats units and shares without inventing percentages', () => {
    expect(formatContextUnits(999)).toBe('999')
    expect(formatContextUnits(1500)).toBe('1.5k')
    expect(formatContextUnits(235000)).toBe('235k')
    expect(formatContextUnits(1_200_000)).toBe('1.2M')
    expect(formatContextUnits(-160000)).toBe('-160k')
    expect(shareLabel(1, 0)).toBe('—')
    expect(shareLabel(1, 10000)).toBe('<0.1%')
    expect(shareLabel(5, 1000)).toBe('0.5%')
    expect(shareLabel(230, 1000)).toBe('23%')
  })
})

describe('context timeline per measured call', () => {
  it('draws one entry per recorded model call and keeps deltas across replies', () => {
    const steps = contextTimeline([
      assistant({
        id: 'a1',
        contextSteps: [
          { turn: 1, attemptId: 'x1', prompt: 100000, completion: 2000, cacheRead: 60000 },
          { turn: 2, attemptId: 'x2', prompt: 130000, completion: 1500 }
        ]
      }),
      assistant({ id: 'a2', contextSteps: [{ turn: 1, attemptId: 'y1', prompt: 120000, completion: 500, cacheRead: 90000 }] })
    ])
    expect(steps.map(step => [step.index, step.messageId, step.used, step.delta])).toEqual([
      [1, 'a1', 102000, 102000],
      [2, 'a1', 131500, 29500],
      [3, 'a2', 120500, -11000]
    ])
    expect(steps[0]!.cacheRatio).toBeCloseTo(0.6)
    // Missing provider cache statistics stay unknown rather than counting as zero.
    expect(steps[1]!.cacheRatio).toBeNull()
    expect(steps[2]!.cacheRatio).toBeCloseTo(0.75)
    expect(steps[0]!.turn).toBe(1)
  })

  it('skips malformed step entries instead of fabricating a watermark', () => {
    const steps = contextTimeline([
      assistant({ id: 'a1', contextSteps: [
        { prompt: Number.NaN, completion: 1 },
        { prompt: -1 },
        { prompt: 500, completion: 10 }
      ] })
    ])
    expect(steps).toHaveLength(1)
    expect(steps[0]).toMatchObject({ index: 1, messageId: 'a1', used: 510, delta: 510 })
  })
})

const backendComposition: ContextComposition = {
  version: 1,
  unit: 'bytes-upper-bound',
  session: {
    // Ratios are computed from the rendered buckets so a mismatching summary cannot exceed 100%.
    units: 1,
    buckets: [
      {
        id: 'terminal', units: 6000, items: 2, entries: [
          { label: 'npm test', units: 4000, ref: { kind: 'tool', callId: 'call_1', toolName: 'run_command' } },
          { label: 'pwd', units: 2000, ref: { kind: 'tool', callId: 'call_2', toolName: 'run_command' } }
        ]
      },
      { id: 'messages', units: 3000, items: 2, entries: [{ label: '帮我看看', units: 3000 }] }
    ]
  },
  rules: {
    units: 1000,
    sections: [{ id: 'system', units: 500 }, { id: 'workspaceRules', units: 100 }, { id: 'tools', units: 400, count: 18 }]
  }
}

describe('context map treemap layout', () => {
  it('fills the whole box with area proportional to each category', () => {
    const tiles = layoutContextMap([
      { id: 'files', units: 5000 }, { id: 'reasoning', units: 3000 }, { id: 'terminal', units: 2000 }
    ])
    expect(tiles.map(tile => tile.id)).toEqual(['files', 'reasoning', 'terminal'])
    expect(tiles.reduce((sum, tile) => sum + tile.width * tile.height, 0)).toBeCloseTo(1, 6)
    const area = Object.fromEntries(tiles.map(tile => [tile.id, tile.width * tile.height]))
    expect(area.files).toBeCloseTo(0.5, 6)
    expect(area.reasoning).toBeCloseTo(0.3, 6)
    expect(area.terminal).toBeCloseTo(0.2, 6)
    for (const tile of tiles) {
      expect(tile.x).toBeGreaterThanOrEqual(0)
      expect(tile.y).toBeGreaterThanOrEqual(0)
      expect(tile.x + tile.width).toBeLessThanOrEqual(1.0000001)
      expect(tile.y + tile.height).toBeLessThanOrEqual(1.0000001)
    }
  })

  it('gives the largest category the full-height left strip like the OpenCode map', () => {
    const tiles = layoutContextMap([
      { id: 'files', units: 5000 }, { id: 'reasoning', units: 3000 }, { id: 'terminal', units: 2000 }
    ], 320, 96)
    const first = tiles[0]!
    expect(first.id).toBe('files')
    expect(first.y).toBe(0)
    expect(first.height).toBeCloseTo(1, 6)
    expect(first.width).toBeCloseTo(0.5, 6)
  })

  it('handles a single category, empty input and zero units', () => {
    expect(layoutContextMap([{ id: 'only', units: 42 }])).toEqual([{ id: 'only', x: 0, y: 0, width: 1, height: 1 }])
    expect(layoutContextMap([])).toEqual([])
    expect(layoutContextMap([{ id: 'a', units: 0 }])).toEqual([])
    const tiles = layoutContextMap([{ id: 'a', units: 3 }, { id: 'zero', units: 0 }, { id: 'b', units: 1 }])
    expect(tiles.map(tile => tile.id)).toEqual(['a', 'b'])
  })

  it('maps buckets and rule sections to the small line icons', () => {
    expect(contextIconName('terminal')).toBe('terminal')
    expect(contextIconName('files')).toBe('file')
    expect(contextIconName('otherTools')).toBe('code')
    expect(contextIconName('reasoning')).toBe('brain')
    expect(contextIconName('images')).toBe('image')
    expect(contextIconName('messages')).toBe('chat')
    expect(contextIconName('system')).toBe('sliders')
    expect(contextIconName('workspaceRules')).toBe('folder')
    expect(contextIconName('toolCatalog')).toBe('list')
    expect(contextIconName('runtimeNotes')).toBe('info')
    expect(contextIconName('tools')).toBe('braces')
    expect(contextIconName('unknown')).toBe('dots')
  })
})

describe('context panel model', () => {
  it('prefers the backend protocol snapshot and keeps tool refs for jumping', () => {
    const model = contextPanelModel([
      { id: 'u1', role: 'user', content: '短' } as Message,
      { id: 'u2', role: 'user', content: '很长的一条消息内容' } as Message
    ], backendComposition)

    expect(model.source).toBe('backend')
    expect(model.unitLabel).toBe('UTF-8 字节保守上界')
    expect(model.totalUnits).toBe(10000)
    expect(model.hasPartial).toBe(false)
    const terminal = model.categories.find(category => category.id === 'terminal')!
    expect(terminal.label).toBe('终端')
    expect(terminal.coverage).toBe('full')
    expect(terminal.entries[0]).toMatchObject({ label: 'npm test', units: 4000, callId: 'call_1', toolName: 'run_command' })
    // 消息/思考/图片没有后端引用，仍按前端最大贡献消息给出跳转目标。
    expect(model.categories.find(category => category.id === 'messages')!.topMessageId).toBe('u2')
    expect(model.categories.find(category => category.id === 'messages')!.entries[0].callId).toBeUndefined()
    expect(model.rules.merged).toBe(false)
    expect(model.rules.sections).toEqual([
      { id: 'system', label: '系统提示词', units: 500 },
      { id: 'workspaceRules', label: '工作区规则', units: 100 },
      { id: 'tools', label: '工具定义', units: 400, count: 18 }
    ])
  })

  it('falls back to the frontend estimate with a merged fixed overhead when no snapshot exists', () => {
    const model = contextPanelModel([
      assistant({ id: 'a1', contextFixedTokens: 8500, contextTokenMethod: 'utf8-upper-bound', content: '回答' })
    ], null)
    expect(model.source).toBe('estimate')
    expect(model.rules.merged).toBe(true)
    expect(model.rules.units).toBe(8500)
    expect(model.rules.sections).toEqual([{ id: 'fixed', label: '固定开销', units: 8500 }])
    expect(model.hasPartial).toBe(false)
  })
})

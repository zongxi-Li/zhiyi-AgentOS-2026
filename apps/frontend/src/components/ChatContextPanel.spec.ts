import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import type { ContextComposition } from '@zhiyi/shared/chat-stream'
import ChatContextPanel from './ChatContextPanel.vue'
import type { Message } from '@/features/chat/message'

const messages: Message[] = [
  { id: 'u1', role: 'user', content: `第一轮问题${'的补充说明'.repeat(30)}` } as Message,
  {
    id: 'a1',
    role: 'assistant',
    content: `第一轮回答${'说明'.repeat(40)}`,
    reasoningContent: '先想一下'.repeat(40),
    lastInputTokens: 120_000,
    lastOutputTokens: 3_000,
    contextFixedTokens: 8_500,
    contextTokenMethod: 'utf8-upper-bound',
    executionSummary: [{
      stage: 'tool:shell:call_1',
      status: 'completed',
      description: 'ls',
      terminal: { command: 'ls', cwd: '/repo', exitCode: 0, stdout: 'a\nb\n'.repeat(200), stderr: '', timedOut: false, truncated: false }
    }, {
      stage: 'tool:read:call_2',
      status: 'completed',
      description: '读取配置',
      activity: { kind: 'file_read', relativePath: 'src/a.ts', summary: '200 行'.repeat(30) }
    }]
  } as Message,
  { id: 'a2', role: 'assistant', content: `第二轮回答${'说明'.repeat(40)}`, lastInputTokens: 40_000, lastOutputTokens: 1_000 } as Message
]

const cellLabels = (wrapper: ReturnType<typeof mount>, section: string): string[] =>
  wrapper.get(`[aria-label="${section}"]`).findAll('.ctx-map__cell')
    .map(cell => cell.attributes('aria-label') || '')

describe('ChatContextPanel', () => {
  it('renders category blocks, the per-reply strip and the merged fixed overhead', () => {
    const wrapper = mount(ChatContextPanel, { props: { messages } })

    const map = wrapper.get('[aria-label="已用上下文"]')
    const labels = cellLabels(wrapper, '已用上下文')
    expect(labels.some(label => label.startsWith('终端 ·'))).toBe(true)
    expect(labels.some(label => label.startsWith('文件 ·'))).toBe(true)
    expect(labels.some(label => label.startsWith('思考 ·'))).toBe(true)
    expect(labels.some(label => label.startsWith('消息 ·'))).toBe(true)
    expect(labels.some(label => label.startsWith('配置 ·'))).toBe(true)
    // 每个色块、分类行与规则行都带线性小图标。
    expect(map.findAll('svg').length).toBeGreaterThanOrEqual(labels.length)
    expect(wrapper.get('[aria-label="会话构成"]').findAll('.ctx-table__name svg')).toHaveLength(4)
    expect(wrapper.get('[aria-label="配置与规则"]').findAll('.ctx-table__name svg')).toHaveLength(1)

    const session = wrapper.get('[aria-label="会话构成"]')
    expect(session.text()).toContain('终端')
    expect(session.text()).toContain('偏低')

    const rules = wrapper.get('[aria-label="配置与规则"]')
    expect(rules.text()).toContain('固定开销')
    expect(rules.text()).toContain('UTF-8 保守上界')
    expect(rules.text()).toContain('8.5k')

    // 分类是估算，界面必须说清单位与边界
    expect(wrapper.get('.ctx-panel__note').text()).toContain('不是供应商 Token')
    expect(wrapper.get('.ctx-panel__note').text()).toContain('偏低')
  })

  it('draws one bar per assistant reply and marks replies without a measured watermark', () => {
    const wrapper = mount(ChatContextPanel, {
      props: { messages: [...messages, { id: 'a3', role: 'assistant', content: '失败轮', chatExecutionState: 'failed' } as Message] }
    })

    const bars = wrapper.get('[aria-label="随时间新增"]').findAll('.ctx-strip__bar')
    expect(bars).toHaveLength(3)
    expect(bars[2]!.classes()).toContain('is-unmeasured')
    expect(wrapper.get('.ctx-strip__foot').text()).toContain('#1')
    expect(wrapper.get('.ctx-strip__foot').text()).toContain('#2')
  })

  it('switches the strip between added and total watermarks', async () => {
    const wrapper = mount(ChatContextPanel, { props: { messages } })
    const strip = wrapper.get('[aria-label="随时间新增"]')
    // 新增口径：第二轮相对第一轮是压缩后的负增量
    expect(strip.findAll('.ctx-strip__bar')[1]!.classes()).toContain('is-negative')

    await strip.findAll('.ctx-panel__modes button')[1]!.trigger('click')
    expect(strip.findAll('.ctx-strip__bar')[1]!.classes()).not.toContain('is-negative')
  })

  it('jumps to the message a bar or a category block points at', async () => {
    const wrapper = mount(ChatContextPanel, { props: { messages } })

    await wrapper.get('[aria-label="随时间新增"]').findAll('.ctx-strip__bar')[1]!.trigger('click')
    expect(wrapper.emitted('select-message')).toEqual([['a2']])

    const cell = wrapper.get('[aria-label="已用上下文"]').findAll('.ctx-map__cell')
      .find(element => (element.attributes('aria-label') || '').startsWith('终端 ·'))!
    await cell.trigger('click')
    expect(wrapper.emitted('select-message')!.at(-1)).toEqual(['a1'])
  })

  it('shows empty states before any reply exists', () => {
    const wrapper = mount(ChatContextPanel, { props: { messages: [] } })
    expect(wrapper.get('[aria-label="已用上下文"]').text()).toContain('发送消息后按类别估算占用')
    expect(wrapper.get('[aria-label="随时间新增"]').text()).toContain('还没有助手回复')
    expect(wrapper.get('[aria-label="配置与规则"]').text()).toContain('未统计')
  })

  it('renders the backend protocol snapshot, expands entries and jumps to a tool call', async () => {
    const composition: ContextComposition = {
      version: 1, unit: 'bytes-upper-bound',
      session: {
        units: 9000,
        buckets: [
          { id: 'terminal', units: 6000, items: 2, entries: [
            { label: 'npm test', units: 4000, ref: { kind: 'tool', callId: 'call_1', toolName: 'run_command' } },
            { label: 'pwd', units: 2000, ref: { kind: 'tool', callId: 'call_2', toolName: 'run_command' } }
          ] },
          { id: 'messages', units: 3000, items: 2, entries: [{ label: '问题', units: 3000 }] }
        ]
      },
      rules: { units: 1000, sections: [
        { id: 'system', units: 500 }, { id: 'workspaceRules', units: 100 },
        { id: 'toolCatalog', units: 40 }, { id: 'tools', units: 360, count: 18 }
      ] }
    }
    const wrapper = mount(ChatContextPanel, { props: { messages, composition } })

    const map = wrapper.get('[aria-label="已用上下文"]')
    expect(map.text()).toContain('终端')
    expect(map.text()).not.toContain('偏低')
    const terminalCell = map.findAll('.ctx-map__cell').find(cell => cell.text().includes('终端'))!
    await terminalCell.trigger('click')
    expect(wrapper.emitted('select-tool')).toEqual([[{ callId: 'call_1', toolName: 'run_command' }]])

    const session = wrapper.get('[aria-label="会话构成"]')
    const toggle = session.findAll('button.ctx-table__name').find(button => button.text().includes('终端'))!
    await toggle.trigger('click')
    const rows = session.findAll('.ctx-entries__row.is-link')
    expect(rows.map(row => row.text())).toEqual([expect.stringContaining('npm test'), expect.stringContaining('pwd')])
    await rows[1]!.trigger('click')
    expect(wrapper.emitted('select-tool')!.at(-1)).toEqual([{ callId: 'call_2', toolName: 'run_command' }])

    const rules = wrapper.get('[aria-label="配置与规则"]')
    expect(rules.text()).toContain('系统提示词')
    expect(rules.text()).toContain('工作区规则')
    expect(rules.text()).toContain('工具清单')
    expect(rules.text()).toContain('工具定义')
    expect(rules.text()).toContain('18 个')
    expect(rules.text()).not.toContain('固定开销')
    expect(rules.text()).toContain('1.0k')
    expect(wrapper.get('.ctx-panel__note').text()).toContain('来自最近一次模型输入的协议项快照')
  })

  it('folds categories below the 1.8% share into one static 其他 tile', async () => {
    const composition: ContextComposition = {
      version: 1, unit: 'bytes-upper-bound',
      session: { units: 10000, buckets: [
        { id: 'messages', units: 9000, items: 1, entries: [{ label: '消息', units: 9000 }] },
        { id: 'images', units: 100, items: 1, entries: [{ label: '图片', units: 100 }] }
      ] },
      rules: { units: 900, sections: [{ id: 'system', units: 900 }] }
    }
    const wrapper = mount(ChatContextPanel, { props: { messages: [], composition } })
    const labels = cellLabels(wrapper, '已用上下文')
    expect(labels.some(label => label.startsWith('消息 ·'))).toBe(true)
    expect(labels.some(label => label.startsWith('图片 ·'))).toBe(false)
    expect(labels.some(label => label.startsWith('其他 ·'))).toBe(true)
    expect(labels.some(label => label.startsWith('配置 ·'))).toBe(true)
    const other = wrapper.get('[aria-label="已用上下文"]').findAll('.ctx-map__cell')
      .find(cell => (cell.attributes('aria-label') || '').startsWith('其他 ·'))!
    expect(other.classes()).toContain('is-static')
    await other.trigger('click')
    expect(wrapper.emitted('select-message')).toBeUndefined()
  })

  it('adds a cache-hit mode that plots each call ratio and keeps missing statistics unknown', async () => {
    const withSteps: Message[] = [
      { id: 'u1', role: 'user', content: '问题' } as Message,
      {
        id: 'a1', role: 'assistant', content: '回答',
        contextSteps: [
          { turn: 1, attemptId: 'x1', prompt: 100000, completion: 2000, cacheRead: 90000 },
          { turn: 2, attemptId: 'x2', prompt: 100000, completion: 2000, cacheRead: 30000 },
          { turn: 3, attemptId: 'x3', prompt: 100000, completion: 2000 }
        ]
      } as Message
    ]
    const wrapper = mount(ChatContextPanel, { props: { messages: withSteps } })
    const strip = wrapper.get('[aria-label="随时间新增"]')
    await strip.findAll('.ctx-panel__modes button')[2]!.trigger('click')
    const bars = strip.findAll('.ctx-strip__bar')
    expect(bars).toHaveLength(3)
    expect(bars[0]!.classes()).toContain('is-cache')
    expect(bars[1]!.classes()).toContain('is-miss')
    expect(bars[2]!.classes()).toContain('is-unmeasured')
    expect(bars[0]!.attributes('title')).toContain('缓存命中 90.0%')
    expect(bars[2]!.attributes('title')).toContain('未返回缓存统计')
    const foot = strip.get('.ctx-strip__foot').text()
    expect(foot).toContain('0–100%')
    expect(foot).toContain('平均 60%')
    expect(foot).toContain('最近 30%')
  })

  it('draws one bar per recorded model call and jumps to that reply', async () => {
    const wrapper = mount(ChatContextPanel, {
      props: {
        messages: [
          { id: 'u1', role: 'user', content: '问题' },
          {
            id: 'a1', role: 'assistant', content: '回答',
            contextSteps: [
              { turn: 1, attemptId: 'x1', prompt: 100000, completion: 2000, cacheRead: 60000 },
              { turn: 2, attemptId: 'x2', prompt: 130000, completion: 1500 }
            ]
          }
        ] as Message[]
      }
    })
    const strip = wrapper.get('[aria-label="随时间新增"]')
    const bars = strip.findAll('.ctx-strip__bar')
    expect(bars).toHaveLength(2)
    expect(bars[0]!.attributes('title')).toContain('第 1 次调用')
    expect(bars[0]!.attributes('title')).toContain('缓存命中 60.0%')
    expect(bars[1]!.attributes('title')).toContain('第 2 次调用')
    expect(strip.find('.ctx-panel__hint').text()).toContain('每根柱子是一次模型调用的实测水位')
    await bars[1]!.trigger('click')
    expect(wrapper.emitted('select-message')).toEqual([['a1']])
  })
})

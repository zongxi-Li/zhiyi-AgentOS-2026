import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import ChatMinimapTurnsList from './ChatMinimapTurnsList.vue'
import type { MinimapNode } from '@/features/chat/useChatMinimap'

const node = (patch: Partial<MinimapNode> = {}): MinimapNode => ({
  index: 0,
  userMessageId: 1,
  userText: '第一轮的问题',
  toolCount: 0,
  anchorTop: 0,
  assistants: [{
    messageId: 2,
    markdown: '## 要点一\n\n说明',
    outline: [
      { kind: 'heading', level: 2, text: '要点一', headingIndex: 0 },
      { kind: 'heading', level: 3, text: '要点二', headingIndex: 1 }
    ]
  }],
  ...patch
})

const listNodes = (): MinimapNode[] => [
  node({ toolCount: 3 }),
  node({
    index: 1, userMessageId: 3, userText: '第二轮的问题', anchorTop: 120, toolCount: 120,
    assistants: [{ messageId: 4, markdown: '直接回答', outline: [{ kind: 'paragraph', text: '直接回答' }] }]
  })
]

describe('ChatMinimapTurnsList', () => {
  it('renders numbered turns with prompt, tool count and answer outline', () => {
    const wrapper = mount(ChatMinimapTurnsList, {
      props: { nodes: listNodes(), locatedIndex: 1 }
    })
    const turns = wrapper.findAll('.chat-minimap-list__turn')
    expect(turns).toHaveLength(2)

    expect(turns[0]!.get('.chat-minimap-list__number').text()).toContain('01')
    expect(turns[0]!.get('.chat-minimap-list__tool-badge').text()).toBe('3')
    expect(turns[0]!.get('.chat-minimap-list__user-text').text()).toBe('第一轮的问题')
    expect(turns[0]!.get('.chat-minimap-list__assistant-jump').text()).toBe('A')
    const outline = turns[0]!.findAll('.chat-minimap-list__outline-item')
    expect(outline.map(item => item.text())).toEqual(['要点一', '要点二'])
    expect(outline[0]!.attributes('data-level')).toBe('2')
    expect(outline[0]!.attributes('data-preview-heading-index')).toBe('0')
    expect(outline[1]!.attributes('data-preview-heading-index')).toBe('1')

    expect(turns[1]!.classes()).toContain('is-located')
    expect(turns[1]!.attributes('data-located')).toBe('true')
    expect(turns[1]!.attributes('data-turn-index')).toBe('1')
    expect(turns[1]!.get('.chat-minimap-list__number').text()).toContain('02')
    expect(turns[1]!.get('.chat-minimap-list__tool-badge').text()).toBe('99+')
    expect(turns[1]!.get('.chat-minimap-list__outline-item').classes()).toContain('is-paragraph')
    expect(turns[1]!.get('.chat-minimap-list__outline-item').attributes('data-preview-heading-index')).toBeUndefined()
  })

  it('emits jump intents for prompts, answers and outline entries', async () => {
    const wrapper = mount(ChatMinimapTurnsList, {
      props: { nodes: listNodes(), locatedIndex: 0 }
    })
    await wrapper.findAll('.chat-minimap-list__user')[0]!.trigger('click')
    expect(wrapper.emitted('select-turn')).toEqual([[0]])

    await wrapper.findAll('.chat-minimap-list__assistant-jump')[0]!.trigger('click')
    expect(wrapper.emitted('select-assistant')).toEqual([[0, 0]])

    await wrapper.findAll('.chat-minimap-list__outline-item')[1]!.trigger('click')
    expect(wrapper.emitted('select-heading')).toEqual([[0, 0, 1]])

    // A paragraph entry locates the answer itself instead of a heading.
    await wrapper.findAll('.chat-minimap-list__outline-item')[2]!.trigger('click')
    expect(wrapper.emitted('select-assistant')).toEqual([[0, 0], [1, 0]])
  })

  it('shows the empty label when there are no turns', () => {
    const wrapper = mount(ChatMinimapTurnsList, {
      props: { nodes: [], emptyLabel: '暂无对话历史' }
    })
    expect(wrapper.get('.chat-minimap-list__empty').text()).toBe('暂无对话历史')
    expect(wrapper.findAll('.chat-minimap-list__turn')).toHaveLength(0)
  })

  it('labels an assistant-first turn with the conversation start', () => {
    const wrapper = mount(ChatMinimapTurnsList, {
      props: { nodes: [node({ userMessageId: null, userText: '' })] }
    })
    expect(wrapper.get('.chat-minimap-list__user-text').text()).toBe('对话开始')
  })
})

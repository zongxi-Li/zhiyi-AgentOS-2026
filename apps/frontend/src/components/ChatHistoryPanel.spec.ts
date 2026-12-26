import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import ChatHistoryPanel from './ChatHistoryPanel.vue'
import type { MinimapNode } from '@/features/chat/useChatMinimap'

const nodes = (): MinimapNode[] => [
  {
    index: 0, userMessageId: 1, userText: '第一轮的问题', anchorTop: 0, toolCount: 0,
    assistants: [{
      messageId: 2, markdown: '## 要点', outline: [{ kind: 'heading', level: 2, text: '要点', headingIndex: 0 }]
    }]
  },
  {
    index: 1, userMessageId: 3, userText: '第二轮的问题', anchorTop: 200, toolCount: 4,
    assistants: [{ messageId: 4, markdown: '回答', outline: [{ kind: 'paragraph', text: '回答' }] }]
  }
]

describe('ChatHistoryPanel', () => {
  it('shows the round summary and the shared turns list', () => {
    const wrapper = mount(ChatHistoryPanel, { props: { nodes: nodes(), activeIndex: 1 } })
    expect(wrapper.get('.chat-history-panel__summary').text()).toContain('共 2 轮对话')
    expect(wrapper.get('.chat-history-panel__summary').text()).toContain('2 / 2')
    expect(wrapper.findAll('.chat-minimap-list__turn')).toHaveLength(2)
    expect(wrapper.get('.is-located').attributes('data-turn-index')).toBe('1')
  })

  it('shows the empty and loading labels when there are no turns', () => {
    const empty = mount(ChatHistoryPanel, { props: { nodes: [], activeIndex: null } })
    expect(empty.find('.chat-history-panel__summary').exists()).toBe(false)
    expect(empty.get('.chat-minimap-list__empty').text()).toBe('暂无对话历史')
    const loading = mount(ChatHistoryPanel, { props: { nodes: [], activeIndex: null, loading: true } })
    expect(loading.get('.chat-minimap-list__empty').text()).toBe('正在加载对话历史…')
  })

  it('forwards jump intents from the list', async () => {
    const wrapper = mount(ChatHistoryPanel, { props: { nodes: nodes(), activeIndex: 0 } })
    await wrapper.findAll('.chat-minimap-list__user')[1]!.trigger('click')
    expect(wrapper.emitted('select-turn')).toEqual([[1]])
    await wrapper.findAll('.chat-minimap-list__assistant-jump')[1]!.trigger('click')
    expect(wrapper.emitted('select-assistant')).toEqual([[1, 0]])
    await wrapper.findAll('.chat-minimap-list__outline-item')[0]!.trigger('click')
    expect(wrapper.emitted('select-heading')).toEqual([[0, 0, 0]])
  })

  it('centers the reading turn when the tab becomes visible', async () => {
    const wrapper = mount(ChatHistoryPanel, { props: { nodes: nodes(), activeIndex: 1, visible: false } })
    const box = wrapper.get('.chat-history-panel__scroll').element as HTMLElement
    const item = wrapper.findAll('.chat-minimap-list__turn')[1]!.element as HTMLElement
    Object.defineProperty(box, 'clientHeight', { configurable: true, value: 300 })
    Object.defineProperty(item, 'offsetTop', { configurable: true, value: 400 })
    Object.defineProperty(item, 'offsetHeight', { configurable: true, value: 100 })
    box.scrollTop = 0
    await wrapper.setProps({ visible: true })
    await flushPromises()
    expect(box.scrollTop).toBe(300)
  })
})

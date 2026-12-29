import { mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'
import ChatMinimap from './ChatMinimap.vue'
import type { MinimapNode } from '@/features/chat/useChatMinimap'

const nodes = (): MinimapNode[] => [
  {
    index: 0, userMessageId: 1, userText: '第一轮的问题', anchorTop: 0, toolCount: 2,
    assistants: [{
      messageId: 2, markdown: '## 要点一\n\n### 要点二',
      outline: [
        { kind: 'heading', level: 2, text: '要点一', headingIndex: 0 },
        { kind: 'heading', level: 3, text: '要点二', headingIndex: 1 }
      ]
    }]
  },
  {
    index: 1, userMessageId: 3, userText: '第二轮的问题', anchorTop: 300, toolCount: 0,
    assistants: [{ messageId: 4, markdown: '第二轮的回答', outline: [{ kind: 'paragraph', text: '第二轮的回答' }] }]
  }
]

const RAIL_RECT = {
  top: 0, bottom: 600, height: 600, left: 0, right: 36, width: 36, x: 0, y: 0,
  toJSON: () => ({})
} as DOMRect

let wrapper: VueWrapper | null = null

const mountMinimap = (props: Record<string, unknown> = {}) => {
  wrapper = mount(ChatMinimap, {
    props: { nodes: nodes(), activeIndex: 0, visible: true, locked: false, ...props },
    attachTo: document.body
  })
  return wrapper
}

const dispatch = (target: EventTarget, type: string, init: MouseEventInit = {}) => {
  target.dispatchEvent(new MouseEvent(type, { bubbles: false, cancelable: true, ...init }))
}

describe('ChatMinimap', () => {
  beforeEach(() => {
    vi.stubGlobal('ResizeObserver', class {
      observe() {}
      unobserve() {}
      disconnect() {}
    })
  })

  afterEach(() => {
    wrapper?.unmount()
    wrapper = null
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
    vi.useRealTimers()
    document.body.innerHTML = ''
  })

  it('renders a rail with one node per turn and marks the reading turn', () => {
    const mounted = mountMinimap({ activeIndex: 1 })
    const railNodes = mounted.findAll('.chat-minimap__node')
    expect(railNodes).toHaveLength(2)
    expect(railNodes[0]!.classes()).not.toContain('is-active')
    expect(railNodes[1]!.classes()).toContain('is-active')
    expect(railNodes[1]!.attributes('data-minimap-node-active')).toBe('')
    expect(railNodes[1]!.attributes('data-minimap-node-index')).toBe('1')
    expect(mounted.find('.chat-minimap__guide').exists()).toBe(true)
    const lock = mounted.get('.chat-minimap__lock')
    expect(lock.attributes('aria-pressed')).toBe('false')
    expect(lock.attributes('title')).toBe('锁定悬停预览')
    expect(mounted.find('.chat-minimap__preview').exists()).toBe(false)
  })

  it('renders nothing until the transcript scrolls', () => {
    const mounted = mountMinimap({ visible: false })
    expect(mounted.find('.chat-minimap').exists()).toBe(false)
    expect(mounted.find('.chat-minimap__preview').exists()).toBe(false)
  })

  it('opens the pi-web style preview on hover and jumps from it', async () => {
    const mounted = mountMinimap({ activeIndex: 1 })
    dispatch(mounted.get('.chat-minimap').element, 'pointerenter')
    await nextTick()

    const preview = mounted.get('.chat-minimap__preview')
    expect(preview.text()).toContain('第一轮的问题')
    expect(preview.text()).toContain('第二轮的问题')
    expect(preview.text()).toContain('要点一')
    expect(preview.get('.chat-minimap-list__turn.is-located').attributes('data-turn-index')).toBe('1')

    await preview.findAll('.chat-minimap-list__user')[0]!.trigger('click')
    expect(mounted.emitted('select-turn')).toEqual([[0, 'smooth']])

    await preview.findAll('.chat-minimap-list__assistant-jump')[1]!.trigger('click')
    expect(mounted.emitted('select-assistant')).toEqual([[1, 0]])

    await preview.findAll('.chat-minimap-list__outline-item')[1]!.trigger('click')
    expect(mounted.emitted('select-heading')).toEqual([[0, 0, 1]])

    await preview.findAll('.chat-minimap-list__outline-item')[2]!.trigger('click')
    expect(mounted.emitted('select-assistant')).toEqual([[1, 0], [1, 0]])
  })

  it('closes the preview after the pointer leaves for a moment', async () => {
    vi.useFakeTimers()
    const mounted = mountMinimap()
    dispatch(mounted.get('.chat-minimap').element, 'pointerenter')
    await nextTick()
    expect(mounted.find('.chat-minimap__preview').exists()).toBe(true)

    dispatch(mounted.get('.chat-minimap').element, 'pointerleave')
    await nextTick()
    expect(mounted.find('.chat-minimap__preview').exists()).toBe(true)
    await vi.advanceTimersByTimeAsync(250)
    await nextTick()
    expect(mounted.find('.chat-minimap__preview').exists()).toBe(false)
  })

  it('follows the nearest node under the pointer and drags through turns', async () => {
    const mounted = mountMinimap({ activeIndex: 0 })
    const root = mounted.get('.chat-minimap').element
    const rail = mounted.get('.chat-minimap__rail').element
    vi.spyOn(rail, 'getBoundingClientRect').mockReturnValue(RAIL_RECT)

    dispatch(root, 'pointerenter')
    dispatch(rail, 'pointermove', { clientY: 62 })
    await nextTick()
    expect(mounted.findAll('.chat-minimap__node')[1]!.classes()).toContain('is-nearest')
    expect(mounted.get('.chat-minimap-list__turn.is-located').attributes('data-turn-index')).toBe('1')

    dispatch(rail, 'pointermove', { clientY: 300 })
    await nextTick()
    expect(mounted.findAll('.chat-minimap__node').some(node => node.classes().includes('is-nearest'))).toBe(false)
    expect(mounted.get('.chat-minimap-list__turn.is-located').attributes('data-turn-index')).toBe('0')

    dispatch(rail, 'pointerdown', { button: 0, clientY: 62 })
    expect(mounted.emitted('select-turn')).toEqual([[1, 'smooth']])
    dispatch(window, 'pointermove', { clientY: 12 })
    expect(mounted.emitted('select-turn')).toEqual([[1, 'smooth'], [0, 'auto']])
    dispatch(window, 'pointerup')
    dispatch(window, 'pointermove', { clientY: 62 })
    expect(mounted.emitted('select-turn')).toHaveLength(2)
  })

  it('keeps the rail revealed as long as its preview content is visible', async () => {
    vi.useFakeTimers()
    const mounted = mountMinimap()
    const root = mounted.get('.chat-minimap')
    const element = root.element
    expect(root.classes()).not.toContain('is-revealed')

    dispatch(element, 'pointerenter')
    await nextTick()
    expect(root.classes()).toContain('is-revealed')
    expect(mounted.find('.chat-minimap__preview').exists()).toBe(true)

    // 指针离开后预览保留 250ms 宽限期；轨道必须与内容一起停留，不能只剩内容没有条。
    dispatch(element, 'pointerleave')
    await nextTick()
    expect(mounted.find('.chat-minimap__preview').exists()).toBe(true)
    expect(root.classes()).toContain('is-revealed')

    await vi.advanceTimersByTimeAsync(250)
    await nextTick()
    expect(mounted.find('.chat-minimap__preview').exists()).toBe(false)
    expect(root.classes()).not.toContain('is-revealed')

    await mounted.get('.chat-minimap__lock').trigger('focusin')
    expect(root.classes()).toContain('is-revealed')
    element.dispatchEvent(new FocusEvent('focusout', { bubbles: true, relatedTarget: null }))
    await nextTick()
    expect(root.classes()).not.toContain('is-revealed')
  })

  it('fades the rail immediately when no preview content is shown', async () => {
    const mounted = mountMinimap({ locked: true })
    const root = mounted.get('.chat-minimap')
    dispatch(root.element, 'pointerenter')
    await nextTick()
    expect(mounted.find('.chat-minimap__preview').exists()).toBe(false)
    expect(root.classes()).toContain('is-revealed')

    dispatch(root.element, 'pointerleave')
    await nextTick()
    expect(root.classes()).not.toContain('is-revealed')
  })

  it('stays revealed while dragging through turns and until the preview closes', async () => {
    vi.useFakeTimers()
    const mounted = mountMinimap({ activeIndex: 0 })
    const root = mounted.get('.chat-minimap').element
    const rail = mounted.get('.chat-minimap__rail').element
    vi.spyOn(rail, 'getBoundingClientRect').mockReturnValue(RAIL_RECT)

    dispatch(rail, 'pointerdown', { button: 0, clientY: 62 })
    dispatch(root, 'pointerleave')
    await nextTick()
    expect(mounted.get('.chat-minimap').classes()).toContain('is-revealed')

    dispatch(window, 'pointerup')
    await nextTick()
    // 拖拽结束但预览仍在宽限期内显示时，轨道继续保持可见。
    expect(mounted.find('.chat-minimap__preview').exists()).toBe(true)
    expect(mounted.get('.chat-minimap').classes()).toContain('is-revealed')

    await vi.advanceTimersByTimeAsync(250)
    await nextTick()
    expect(mounted.find('.chat-minimap__preview').exists()).toBe(false)
    expect(mounted.get('.chat-minimap').classes()).not.toContain('is-revealed')
  })

  it('lets the lock suppress and restore the hover preview', async () => {
    const mounted = mountMinimap()
    const root = mounted.get('.chat-minimap').element
    dispatch(root, 'pointerenter')
    await nextTick()
    expect(mounted.find('.chat-minimap__preview').exists()).toBe(true)

    await mounted.get('.chat-minimap__lock').trigger('click')
    expect(mounted.emitted('toggle-lock')).toHaveLength(1)

    await mounted.setProps({ locked: true })
    await nextTick()
    expect(mounted.find('.chat-minimap__preview').exists()).toBe(false)
    expect(mounted.get('.chat-minimap__lock').attributes('aria-pressed')).toBe('true')
    expect(mounted.get('.chat-minimap__lock').attributes('title')).toBe('解锁悬停预览')

    dispatch(root, 'pointerleave')
    dispatch(root, 'pointerenter')
    await nextTick()
    expect(mounted.find('.chat-minimap__preview').exists()).toBe(false)

    await mounted.setProps({ locked: false })
    await nextTick()
    expect(mounted.find('.chat-minimap__preview').exists()).toBe(true)
  })
})

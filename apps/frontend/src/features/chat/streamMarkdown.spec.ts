// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { defineComponent, h, withDirectives } from 'vue'
import { vStreamMarkdown, type Reply } from './streamMarkdown'
import { renderMarkdown } from '@/utils/markdown'

const View = defineComponent({
  props: ['reply'],
  setup: props => () => withDirectives(h('div'), [[vStreamMarkdown, props.reply]])
})
const reply = (text: string, live = true): Reply => ({ text, live, id: 'answer' })

describe('streamed assistant Markdown', () => {
  let now = 0
  let frames = new Map<number, FrameRequestCallback>()
  let serial = 0
  function advance(ms: number) {
    now += ms
    const callbacks = [...frames.values()]
    frames.clear()
    callbacks.forEach(fn => fn(now))
  }
  beforeEach(() => {
    now = 0
    frames.clear()
    vi.spyOn(performance, 'now').mockImplementation(() => now)
    vi.stubGlobal('requestAnimationFrame', (fn: FrameRequestCallback) => { frames.set(++serial, fn); return serial })
    vi.stubGlobal('cancelAnimationFrame', (id: number) => frames.delete(id))
    vi.stubGlobal('matchMedia', () => ({ matches: false }))
  })
  afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals() })

  it('paces bursts without splitting surrogate pairs, then drains the final text', async () => {
    const w = mount(View, { props: { reply: reply('开始') } })
    expect(w.text()).toBe('开始')
    const text = '开始' + '一段话🚲'.repeat(10)
    await w.setProps({ reply: reply(text) })
    let prev = w.text()
    for (let i = 0; i < 5; i++) {
      expect(frames.size).toBe(1)
      advance(17)
      expect(w.text().startsWith(prev)).toBe(true)
      expect(text.startsWith(w.text())).toBe(true)
      expect(w.text()).not.toMatch(/[\uD800-\uDBFF]$/)
      prev = w.text()
    }
    expect(prev.length).toBeGreaterThan(2)
    expect(prev.length).toBeLessThan(text.length)
    await w.setProps({ reply: reply(text, false) })
    advance(91)
    expect(w.text()).toBe(text)
    expect(frames.size).toBe(0)
    w.unmount()
  })

  it('retains stable nodes and converges after fences, tables and math', async () => {
    const w = mount(View, { props: { reply: reply('首段\n\n尾') } })
    const first = w.get('p').element
    for (const tail of ['尾巴', '- a\n- b', '|a|b|\n|---|---|\n|1|2|', '```js\na\n```', '$x$ 与 `y`']) {
      const text = '首段\n\n' + tail
      await w.setProps({ reply: reply(text) })
      advance(300)
      expect(w.get('p').element).toBe(first)
      const expected = document.createElement('div')
      expected.innerHTML = renderMarkdown(text)
      expect(w.element.innerHTML).toBe(expected.innerHTML)
    }
    w.unmount()
  })

  it('previews unfinished Markdown without changing the final source', async () => {
    const w = mount(View, { props: { reply: reply('**加粗') } })
    expect(w.get('strong').text()).toBe('加粗')
    await w.setProps({ reply: reply('**加粗', false) })
    expect(w.text()).toBe('**加粗')
    const code = '```js\n# heading\n<script>'
    await w.setProps({ reply: reply(code) })
    expect(w.get('pre code').text()).toBe('# heading\n<script>')
    expect(w.find('script').exists()).toBe(false)
    await w.setProps({ reply: reply(code, false) })
    expect(w.find('pre').exists()).toBe(false)
    w.unmount()
  })

  it('flushes interruption, replaces snapshots and cancels stale work', async () => {
    const w = mount(View, { props: { reply: reply('正在输出很多很多文字') } })
    await w.setProps({ reply: { ...reply('正在输出很多很多文字', false), interrupted: true } })
    expect(w.text()).toBe('正在输出很多很多文字')
    expect(frames.size).toBe(0)
    await w.setProps({ reply: reply('新快照') })
    expect(w.text()).toBe('新快照')
    await w.setProps({ reply: reply('新快照继续输出更多文字') })
    expect(frames.size).toBe(1)
    w.unmount()
    expect(frames.size).toBe(0)
  })

  it('respects reduced motion and literal tokens', () => {
    vi.stubGlobal('matchMedia', () => ({ matches: true }))
    const w = mount(View, { props: { reply: reply('`x` @@INLINE_CODE_0@@ $y$ @@MATH_0@@') } })
    expect(w.text()).toContain('@@INLINE_CODE_0@@')
    expect(w.text()).toContain('@@MATH_0@@')
    expect(frames.size).toBe(0)
    w.unmount()
  })
})

import { mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import KernelLab from './KernelLab.vue'

vi.mock('./KernelLive.vue', () => ({ default: { template: '<div />' } }))

describe('KernelLab', () => {
  it('projects archived runs, independently of Guest connectivity', async () => {
    const view = mount(KernelLab, { props: { messages: [] } })
    await view.findAll('.sources button')[1].trigger('click')
    const tabs = view.findAll('nav button')
    expect(view.text()).toContain('49.9%')
    expect(view.text()).toContain('本次对话暂无')
    await tabs[1].trigger('click')
    expect(view.findAll('.pages i')).toHaveLength(12)
    expect(view.findAll('.private')).toHaveLength(4)
    await tabs[2].trigger('click')
    expect(view.text()).toContain('2.397 ms')
    await view.findAll('select')[1].setValue('512')
    await view.findAll('select')[0].setValue('0')
    expect(view.text()).toContain('4759.026 ms')
    await tabs[3].trigger('click')
    await view.findAll('select')[0].setValue('-1')
    expect(view.text()).toContain('73.000 ms')
    await tabs[4].trigger('click')
    expect(view.text()).toContain('4 次分配失败')
    await tabs[5].trigger('click')
    expect(view.text()).toContain('写后 12 帧')
    await view.findAll('.toggles button')[1].trigger('click')
    expect(view.text()).toContain('写后 40 帧')
    await view.findAll('article button').at(-1)!.trigger('click')
    expect(view.emitted('navigate')).toEqual([['terminal']])
    view.unmount()
  })

  it('shows the audited P16 outcome and exposes the Guest probe action', async () => {
    const view = mount(KernelLab, { props: { messages: [] } })
    await view.findAll('.toolbar nav button').at(-1)!.trigger('click')
    expect(view.text()).toContain('阻塞感知的单槽继承')
    expect(view.text()).toContain('+3.33%')
    expect(view.text()).toContain('未达性能门槛')
    expect(view.text()).toContain('阻塞转移')
    await view.find('.p16-panel__run').trigger('click')
    expect(view.emitted('runProbe')).toEqual([[]])

    await view.findAll('.p16-panel__rounds button')[1].trigger('click')
    expect(view.text()).toContain('-2.32%')
    expect(view.text()).toContain('46.69 ms')
    view.unmount()
  })
})

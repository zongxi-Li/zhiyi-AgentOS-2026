import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import BrandEmpty from './BrandEmpty.vue'

describe('BrandEmpty', () => {
  it('renders the wreath mark with the given text', () => {
    const wrapper = mount(BrandEmpty, {
      props: { text: 'Empty / 未观测通信记录。' }
    })

    const mark = wrapper.find('.brand-empty__mark')
    expect(mark.attributes('src')).toBe('/logo.svg')
    expect(mark.attributes('style')).toContain('width: 96px')
    expect(wrapper.find('.brand-empty__text').text()).toBe('Empty / 未观测通信记录。')
  })

  it('honors a custom size and slot content', () => {
    const wrapper = mount(BrandEmpty, {
      props: { size: 44 },
      slots: { default: '尚未观测到 Runtime Activity' }
    })

    expect(wrapper.find('.brand-empty__mark').attributes('style')).toContain('width: 44px')
    expect(wrapper.find('.brand-empty__text').text()).toBe('尚未观测到 Runtime Activity')
  })

  it('renders an optional title and compact variant', () => {
    const wrapper = mount(BrandEmpty, {
      props: { title: '等待内核执行记录', text: '调用内核工具后显示轨迹。', compact: true }
    })

    expect(wrapper.classes()).toContain('is-compact')
    expect(wrapper.find('.brand-empty__title').text()).toBe('等待内核执行记录')
    expect(wrapper.find('.brand-empty__text').text()).toBe('调用内核工具后显示轨迹。')
  })
})

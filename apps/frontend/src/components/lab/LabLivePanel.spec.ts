import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import LabLivePanel from './LabLivePanel.vue'

const sample = {
  boot_id: '18f4be58e5928da8', domain_id: 1, generation: 1, pid: 2, uptime_ms: 1000, ticks: 500, hz: 10_000_000,
  dispatches: 100, weight: 1, heartbeat_ms: 0, handoffs: 0, members: 1, fair: 1, frames: 8, shared: 0, nodes: 0,
  pages: 8, version: 1, queries: 0, plans: 0, snapshots: 0, grants: 0, wakeups: 0, wait_ms: 0
}
const later = { ...sample, uptime_ms: 3000, ticks: 10_000_500, dispatches: 104, wakeups: 3, wait_ms: 12 }

const mountPanel = (props: Record<string, unknown> = {}) => mount(LabLivePanel, {
  props: { mode: 'fair', history: [], error: '', loading: false, notice: '', updated: '18:02:25', interval: 2, weight: 1, heartbeat: 0, ...props }
})

describe('LabLivePanel', () => {
  it('renders metric tiles for the selected mode and an empty CPU chart until a frame arrives', () => {
    const fair = mountPanel({ sample })
    expect(fair.get('[aria-label="实时指标"]').text()).toContain('组调度次数')
    expect(fair.get('[aria-label="实时指标"]').text()).toContain('100')
    expect(fair.get('[aria-label="实时指标"]').text()).toContain('调度中心')
    expect(fair.get('[aria-label="调度组 CPU 占比"]').text()).toContain('等待下一帧')
    expect(fair.find('.lab-area').exists()).toBe(false)

    const matrix = mountPanel({ mode: 'matrix', sample })
    expect(matrix.get('[aria-label="实时指标"]').text()).toContain('域内路径帧')
    expect(matrix.get('[aria-label="实时指标"]').text()).toContain('上下文分支')
  })

  it('adds a delta and a sparkline once a second sample arrives, and resets on a new generation', async () => {
    const wrapper = mountPanel({ sample, history: [50, 20] })
    expect(wrapper.find('.lab-spark').exists()).toBe(false)

    await wrapper.setProps({ sample: later })
    await nextTick()
    const tile = wrapper.findAll('.lab-kpi').find(item => item.text().includes('组调度次数'))!
    expect(tile.text()).toContain('104')
    expect(tile.text()).toContain('+4')
    // 一个区间只有一条增量，迷你趋势至少需要两个区间。
    expect(tile.find('.lab-spark').exists()).toBe(false)

    await wrapper.setProps({ sample: { ...later, uptime_ms: 5000, ticks: 20_000_500, dispatches: 109 } })
    await nextTick()
    expect(tile.text()).toContain('+5')
    expect(tile.find('.lab-spark').exists()).toBe(true)

    const cpu = wrapper.get('[aria-label="调度组 CPU 占比"]')
    expect(cpu.text()).toContain('20.00%')
    expect(cpu.text()).toContain('均值 35.0%')
    expect(cpu.text()).toContain('最低 20.0%')
    expect(cpu.find('.lab-area').exists()).toBe(true)

    await wrapper.setProps({ sample: { ...later, generation: 2 } })
    await nextTick()
    expect(wrapper.find('.lab-spark').exists()).toBe(false)
  })

  it('draws the domain structure and both knob readouts', () => {
    const wrapper = mountPanel({ sample, weight: 3, heartbeat: 1000 })
    const topology = wrapper.get('[aria-label="域结构示意"]').text()
    expect(topology).toContain('域 1')
    expect(topology).toContain('进程 2')
    expect(topology).toContain('上下文路径')
    expect(topology).toContain('帧 8')
    expect(topology).toContain('订阅')
    expect(topology).toContain('快照')
    expect(topology).toContain('授权')

    expect(wrapper.find('.lab-arc').exists()).toBe(true)
    expect(wrapper.find('.lab-ruler').exists()).toBe(true)
    expect(wrapper.text()).toContain('Bridge 调度组权重 · 当前 1')
    expect(wrapper.text()).toContain('Bridge 进程心跳 · 当前 关闭')
  })

  it('emits interval, weight and heartbeat edits plus refresh and tune', async () => {
    const wrapper = mountPanel({ sample, weight: 4, heartbeat: 1000 })

    await wrapper.get('select').setValue('5')
    await wrapper.get('input[type=range]').setValue('6')
    await wrapper.get('input[type=number]').setValue('2000')
    await wrapper.get('header button').trigger('click')
    const buttons = wrapper.findAll('fieldset button')
    await buttons[0]!.trigger('click')
    await buttons[1]!.trigger('click')

    expect(wrapper.emitted('update:interval')).toEqual([[5]])
    expect(wrapper.emitted('update:weight')).toEqual([[6]])
    expect(wrapper.emitted('update:heartbeat')).toEqual([[2000]])
    expect(wrapper.emitted('refresh')).toHaveLength(1)
    expect(wrapper.emitted('tune')).toEqual([['weight'], ['heartbeat_ms']])
  })

  it('shows the error state, the confirmed notice and disables both knobs', () => {
    const wrapper = mountPanel({ sample, error: 'offline', notice: '内核已确认权重 4' })
    expect(wrapper.get('[role=alert]').text()).toContain('offline')
    expect(wrapper.get('[role=status]').text()).toContain('内核已确认权重 4')
    expect(wrapper.text()).toContain('采样中断')
    expect(wrapper.text()).toContain('上次成功')
    expect(wrapper.get('fieldset').attributes('disabled')).toBeDefined()
  })
})

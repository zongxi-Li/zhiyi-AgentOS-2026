import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi, afterEach } from 'vitest'
import KernelLive from './KernelLive.vue'

const api = vi.hoisted(() => vi.fn())
vi.mock('@/platform/api', () => ({ localFetch: api, apiUrl: (path: string) => path }))
const snapshot = {
  boot_id: '18f4be58e5928da8', domain_id: 1, generation: 1, pid: 2, uptime_ms: 1000,
  ticks: 500, hz: 10000000, dispatches: 100, weight: 1, heartbeat_ms: 0,
  handoffs: 0, members: 1, fair: 1, frames: 8, shared: 0, nodes: 0, pages: 8, version: 1,
  queries: 0, plans: 0, snapshots: 0, grants: 0, wakeups: 0, wait_ms: 0
}
const ok = (data: object) => ({ ok: true, json: async () => data })
describe('Guest telemetry', () => {
  afterEach(() => { api.mockReset(); vi.useRealTimers() })
  it('samples sequentially, preserves edits, scopes writes and stops on unmount', async () => {
    vi.useFakeTimers()
    api.mockResolvedValueOnce(ok(snapshot))
      .mockResolvedValueOnce(ok({ ...snapshot, uptime_ms: 3000, ticks: 10000500 }))
      .mockResolvedValueOnce(ok({ ...snapshot, weight: 4, uptime_ms: 3100, ticks: 10001000 }))
    const view = mount(KernelLive, { props: { mode: 'fair' } })
    await flushPromises()
    await view.get('input[type=range]').setValue('4')
    await vi.advanceTimersByTimeAsync(2000)
    expect(view.text()).toContain('50.00%')
    await view.get('fieldset button').trigger('click')
    await flushPromises()
    expect(JSON.parse(api.mock.calls[2][1].body)).toEqual({
      boot_id: snapshot.boot_id, domain_id: 1, generation: 1, parameter: 'weight', value: 4,
    })
    expect(view.text()).toContain('内核已确认权重 4')
    view.unmount()
    await vi.advanceTimersByTimeAsync(5000)
    expect(api).toHaveBeenCalledTimes(3)
  })
  it('stops on disconnect and requires a fresh read before another write', async () => {
    api.mockResolvedValueOnce(ok(snapshot)).mockRejectedValueOnce(new Error('offline'))
    const view = mount(KernelLive, { props: { mode: 'matrix' } })
    await flushPromises()
    await view.get('input[type=number]').setValue('9')
    expect(view.findAll('fieldset button')[1].attributes('disabled')).toBeDefined()
    await view.get('header button').trigger('click')
    await flushPromises()
    expect(view.get('[role=alert]').text()).toContain('offline')
    expect(view.get('fieldset').attributes('disabled')).toBeDefined()
    view.unmount()
  })
})

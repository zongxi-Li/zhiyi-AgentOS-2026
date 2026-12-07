import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import GuestFileWatch from './GuestFileWatch.vue'

describe('GuestFileWatch', () => {
  afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers() })

  it('starts a Guest watch for the selected file and renders its wake evidence', async () => {
    vi.useFakeTimers()
    const task = { file_id: 7, watch_id: 1, boot_id: 'guest', pid: 4 }
    const response = (payload: object) => ({ ok: true, json: async () => payload })
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(response({ state: 'idle', boot_id: 'guest' }))
      .mockResolvedValueOnce(response({ ...task, state: 'waiting' }))
      .mockResolvedValueOnce(response({ ...task, state: 'triggered', version: 3, wait_ms: 250,
        instance: 5, dispatches_before_wait: 1, dispatches_after_resume: 2, report_state: 'analyzing' }))
      .mockResolvedValueOnce(response({ ...task, state: 'triggered', version: 3, wait_ms: 250,
        instance: 5, dispatches_before_wait: 1, dispatches_after_resume: 2, report_state: 'completed',
        report_name: 'watch-guest-1.txt', report_file_id: 8, verdict: 'escalate' }))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(GuestFileWatch, { props: { active: true, fileId: 7 } })
    await flushPromises()
    await wrapper.get('button').trigger('click')
    await flushPromises()
    const request = fetchMock.mock.calls[1]![1] as RequestInit
    expect(request.method).toBe('POST')
    expect(JSON.parse(String(request.body))).toEqual({ file_id: 7, generate_report: true })
    expect(wrapper.get('[role="status"]').text()).toContain('等待变更')
    await vi.advanceTimersByTimeAsync(500)
    await flushPromises()
    expect(wrapper.get('[role="status"]').text()).toContain('已由文件变更唤醒')
    expect(wrapper.text()).toContain('250 ms')
    expect(wrapper.text()).toContain('1 → 2')
    expect(wrapper.text()).toContain('模型判断中')
    await vi.advanceTimersByTimeAsync(500)
    await flushPromises()
    expect(wrapper.text()).toContain('已写入 · escalate')
    expect(wrapper.text()).toContain('watch-guest-1.txt')
    expect(wrapper.emitted('report-ready')).toHaveLength(1)
    await wrapper.get('.guest-watch__details button').trigger('click')
    expect(wrapper.emitted('open-report')).toEqual([['watch-guest-1.txt', 8]])
    wrapper.unmount()
  })
})

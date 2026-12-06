import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import type { ExecutionSummaryItem, Message } from '@/stores/chat'
import { projectKernelTrace } from '@/features/chat/kernelTrace'
import KernelTracePanel from './KernelTracePanel.vue'

const call = (stage: string, status = 'completed', extra: Partial<ExecutionSummaryItem> = {}): ExecutionSummaryItem => ({
  stage: `tool:${stage}`, status, description: '内核调用', ...extra,
})
const message = (id: string, executionSummary: ExecutionSummaryItem[]): Pick<Message, 'id' | 'executionSummary'> => ({ id, executionSummary })

describe('KernelTracePanel', () => {
  it('reconciles live results within one turn and retains reused call IDs across turns', () => {
    const rows = projectKernelTrace([
      message('a', [call('kernel_agent_subject:c', 'running'), call('kernel.agent.subject:c')]),
      message('b', [call('kernel.agent.subject:c'), call('run_command:other')]),
    ])
    expect(rows).toHaveLength(2)
    expect(rows[0].item.status).toBe('completed')
    expect(rows[0].id).not.toBe(rows[1].id)
    expect(rows.map(row => row.ordinal)).toEqual([1, 2])
  })

  it('shows observed wait/wake/query evidence with distinct context identity and locates a row', async () => {
    const wrapper = mount(KernelTracePanel, { props: { messages: [message('m', [
      call('kernel.agent.loop_trace:monitor', 'completed', { durationMs: 0, activity: {
        kind: 'kernel_operation', summary: '文件变更后巡检',
        kernelEvidence: { boot_id: 'boot-2', domain_id: 2, generation: 1 },
        monitorTrace: { event: 'file_changed', event_source: 3, wait_ms: 50,
          pid: 5, instance: 8, primary_pid: 4, domain_role: 'worker', dispatches_at_wait: 1,
          dispatches_at_wake: 1, wakeups: 1, file_id: 3, match_count: 1, monitor_context_sequence: 7,
          context: { space: 'agent_context_path', pid: 5, instance: 8, domain_id: 2, generation: 1,
            sequence: 7, version: 8, timestamp_ms: 200, tool_id: 13, errno: 0 } },
      } }),
    ])] } })
    expect(wrapper.text()).toContain('非时间比例')
    expect(wrapper.text()).toContain('主 PID 4 · 执行 PID 5 · instance 8 · Domain 2 · generation 1')
    expect(wrapper.text()).toContain('调度 1 → 1')
    expect(wrapper.text()).toContain('等待期间调度计数未增长')
    expect(wrapper.text()).toContain('Agent Context Path #7')
    expect(wrapper.text()).toContain('独立于 Bridge Context')
    expect(wrapper.text()).toContain('0 ms')
    await wrapper.get('.kernel-trace__mark').trigger('click')
    expect((wrapper.get('details').element as HTMLDetailsElement).open).toBe(true)
    expect(document.activeElement?.tagName).not.toBe('INPUT')
    await wrapper.get('input[type="search"]').setValue('boot-2')
    expect(wrapper.findAll('details')).toHaveLength(1)
    await wrapper.get('input[type="search"]').setValue('no-such-boot')
    expect(wrapper.findAll('details')).toHaveLength(0)
    expect(wrapper.text()).toContain('没有匹配的轨迹记录')
    wrapper.unmount()
  })

  it('keeps unknown outcomes separate from definite failures, and filters errors and categories', async () => {
    const wrapper = mount(KernelTracePanel, { props: { messages: [message('m', [
      call('kernel.file.search:ok'),
      call('kernel.file.grant_read:err', 'failed', { activity: { kind: 'kernel_operation', errorCode: 'KERNEL_ERRNO', summary: 'errno -13' } }),
      call('kernel.agent.create:unknown', 'failed', { activity: { kind: 'kernel_operation', status: 'unknown', errorCode: 'OUTCOME_UNKNOWN' } }),
    ])] } })
    expect(wrapper.text()).toContain('3 次调用 · 1 次失败')
    expect(wrapper.text()).toContain('结果待对账')
    await wrapper.get('input[type="checkbox"]').setValue(true)
    expect(wrapper.findAll('details')).toHaveLength(2)
    await wrapper.findAll('.kernel-trace__filters button').find(button => button.text() === '权限')!.trigger('click')
    expect(wrapper.findAll('details')).toHaveLength(1)
    expect(wrapper.text()).toContain('errno -13')
    wrapper.unmount()
  })

  it('updates live and handles old records and empty conversations without invented evidence', async () => {
    const wrapper = mount(KernelTracePanel, { props: { messages: [] as Pick<Message, 'id' | 'executionSummary'>[] } })
    expect(wrapper.text()).toContain('等待内核执行记录')
    await wrapper.setProps({ messages: [message('old', [call('kernel.system.ping:old', 'running')])] })
    expect(wrapper.text()).toContain('1 项进行中')
    expect(wrapper.text()).toContain('耗时未记录')
    await wrapper.setProps({ messages: [message('old', [call('kernel.system.ping:old')])] })
    expect(wrapper.findAll('details')).toHaveLength(1)
    expect(wrapper.text()).not.toContain('1 项进行中')
    expect(wrapper.text()).toContain('未保存结构化内核凭证')
    expect(wrapper.text()).not.toContain('Domain 0')
    wrapper.unmount()
  })
})

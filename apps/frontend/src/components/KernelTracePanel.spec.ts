import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import type { ExecutionSummaryItem, Message } from '@/stores/chat'
import { projectKernelTrace, projectLocalTrace } from '@/features/chat/kernelTrace'
import KernelTracePanel from './KernelTracePanel.vue'

const call = (stage: string, status = 'completed', extra: Partial<ExecutionSummaryItem> = {}): ExecutionSummaryItem => ({
  stage: `tool:${stage}`, status, description: '内核调用', ...extra,
})
const message = (id: string, executionSummary: ExecutionSummaryItem[]): Pick<Message, 'id' | 'executionSummary'> => ({ id, executionSummary })

describe('KernelTracePanel', () => {
  it('groups patrol and team receipts with Guest processes', () => {
    const rows = projectKernelTrace([message('patrol', [
      call('kernel.patrol.start:p'), call('kernel.team.search:4'), call('kernel.team.audit:5'),
      call('kernel.team.summary:6'), call('kernel.team.writer:7'),
    ])])
    expect(rows.map(row => row.label)).toEqual([
      '监听告警并组队', '团队检索', '团队复核', '团队汇总', '团队写入报告',
    ])
    expect(rows.every(row => row.lane === 'process')).toBe(true)
  })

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

  // 本机用例沿用同一夹具，只把默认摘要换成中性文案。
  const host = (stage: string, status = 'completed', extra: Partial<ExecutionSummaryItem> = {}): ExecutionSummaryItem =>
    ({ ...call(stage, status, extra), description: extra.description ?? '工具调用' })
  const terminal = (command: string, extra: Partial<NonNullable<ExecutionSummaryItem['terminal']>> = {}) =>
    ({ command, cwd: '.', exitCode: 0, stdout: '', stderr: '', timedOut: false, truncated: false, ...extra })

  it('projects host tool calls into command/file/search lanes from their real receipts', () => {
    const rows = projectLocalTrace([message('m', [
      host('run_command:1', 'completed', { durationMs: 12, terminal: terminal('npm test', { stdout: 'ok', truncated: true }),
        activity: { kind: 'terminal', status: 'completed' } }),
      host('read_file:2', 'completed', { activity: { kind: 'file_read', status: 'completed', relativePath: 'docs/a.md', summary: 'Read file' } }),
      host('patch_file:3', 'failed', { activity: { kind: 'file_patch', status: 'failed', relativePath: 'a.md', addedLines: 3, removedLines: 1, errorCode: 'FS_STALE_VERSION' } }),
      host('knowledge_search:4', 'completed', { description: '找到 2 条' }),
      host('some_future_tool:5', 'completed'),
      // Kernel calls belong to the Guest view; the final answer is not a tool call.
      host('kernel.system.ping:6'),
      { stage: 'answer_generation', status: 'completed', description: '模型完成最终回答生成' },
    ])])
    expect(rows.map(row => [row.tool, row.lane, row.label])).toEqual([
      ['run_command', 'command', '执行命令'], ['read_file', 'file', '读取文件'], ['patch_file', 'file', '修改文件'],
      ['knowledge_search', 'search', '检索知识库'], ['some_future_tool', 'utility', 'some_future_tool'],
    ])
    expect(rows.map(row => row.ordinal)).toEqual([1, 2, 3, 4, 5])
    expect(rows[0].identity).toBe('npm test')
    expect(rows[0].evidence).toEqual({ 目录: '.', 退出码: 0 })
    expect(rows[0].output).toEqual({ text: 'ok', truncated: true })
    expect(rows[1].evidence).toEqual({ 路径: 'docs/a.md' })
    expect(rows[2].evidence).toEqual({ 路径: 'a.md', 变更: '+3 / -1' })
    expect(rows[3].evidence).toEqual({})
    expect(rows[3].output).toBeUndefined()
  })

  it('reports a pending command from its approval and clips long output without inventing the rest', () => {
    const approval = { approvalId: 'a1', sessionId: 's1', toolName: 'run_command', toolCallId: 'c1', invocationId: 'c1',
      capabilityId: 'shell.exec', operationSummary: 'Run command', command: 'git   status\n--short', status: 'pending' }
    const [pending, timedOut, long] = projectLocalTrace([message('m', [
      host('run_command:c1', 'approval_required', { approval: approval as ExecutionSummaryItem['approval'] }),
      host('run_command:c2', 'failed', { terminal: terminal('sleep 99', { exitCode: 124, timedOut: true }) }),
      host('run_command:c3', 'completed', { terminal: terminal('yes', { stdout: 'x'.repeat(5000), stderr: 'boom' }) }),
    ])])
    expect(pending.identity).toBe('git status --short')
    expect(pending.evidence).toEqual({})
    expect(timedOut.evidence).toEqual({ 目录: '.', 退出码: '超时' })
    expect(long.output?.truncated).toBe(true)
    expect(long.output?.text.startsWith('x'.repeat(2000))).toBe(true)
    // The clipped preview keeps its marker and only what is shown is searchable.
    expect(long.output?.text.endsWith('…')).toBe(true)
    expect(long.output?.text).not.toContain('boom')
    expect(long.searchable).not.toContain('boom')
  })

  it('renders the host view without Guest wording and filters by lane', async () => {
    const wrapper = mount(KernelTracePanel, { props: { target: 'local', messages: [message('m', [
      host('run_command:1', 'completed', { terminal: terminal('npm test', { stdout: 'all passed' }) }),
      host('read_file:2', 'completed', { activity: { kind: 'file_read', status: 'completed', relativePath: 'docs/a.md' } }),
    ])] } })
    const text = wrapper.text()
    expect(text).toContain('执行轨迹')
    expect(text).toContain('2 次调用 · 0 次失败')
    expect(text).not.toContain('内核')
    expect(text).not.toContain('rCore')
    expect(wrapper.findAll('.kernel-trace__lane')).toHaveLength(4)
    await wrapper.findAll('.kernel-trace__filters button').find(button => button.text() === '文件')!.trigger('click')
    expect(wrapper.findAll('details')).toHaveLength(1)
    expect(wrapper.get('details').text()).toContain('docs/a.md')
    await wrapper.findAll('.kernel-trace__filters button').find(button => button.text() === '全部')!.trigger('click')
    await wrapper.get('input[type="search"]').setValue('all passed')
    expect(wrapper.findAll('details')).toHaveLength(1)
    const detail = wrapper.get('details').text()
    expect(detail).toContain('对象')
    expect(detail).toContain('npm test')
    expect(detail).toContain('all passed')
    expect(detail).not.toContain('未回传输出')
    wrapper.unmount()
  })

  it('states an empty host view and a record without output as they are', () => {
    const empty = mount(KernelTracePanel, { props: { target: 'local', messages: [] } })
    expect(empty.text()).toContain('等待执行记录')
    empty.unmount()
    const wrapper = mount(KernelTracePanel, { props: { target: 'local', messages: [message('m', [host('list_files:1')])] } })
    expect(wrapper.get('details').text()).toContain('这条记录未回传输出')
    wrapper.unmount()
  })
})

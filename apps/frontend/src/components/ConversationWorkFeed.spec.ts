import { shallowMount, flushPromises } from '@vue/test-utils'
import { reactive } from 'vue'
import { ElMessage } from 'element-plus'
import { markErrorAsUserNotified } from '@/utils/requestErrors'
import { describe, expect, it, vi } from 'vitest'
import ConversationWorkFeed from './ConversationWorkFeed.vue'
import { chatApi } from '@/services/api/chat'

const stubs = { 'el-icon': true }

const mountFeed = (items: any[]) => shallowMount(ConversationWorkFeed, {
  props: { items: reactive(items) }
})

describe('ConversationWorkFeed（对话信息栏的命令与执行）', () => {
  const approvalItem = () => ({stage:'tool:run_command:call',status:'approval_required',description:'command',
    approval:{approvalId:'expired',toolCallId:'call',invocationId:'call',toolName:'run_command',capabilityId:'shell.exec',
      operation:'Run command',operationSummary:'Run command',command:'echo approved',createdAt:'2026-01-01T00:00:00Z',status:'pending',sessionId:'session'}})
  it('shows an expired approval without failure notifications or execution controls', async () => {
    const error=vi.spyOn(ElMessage,'error')
    const resolve=vi.spyOn(chatApi,'resolveApproval').mockResolvedValue({approvalId:'expired',status:'expired',decision:'allow_once'})
    const wrapper=mountFeed([approvalItem()])
    await wrapper.get('.approval-work__button.is-primary').trigger('click')
    await flushPromises()
    expect(wrapper.get('.approval-work__resolved').text()).toBe('已过期')
    expect(wrapper.text()).toContain('审批已过期')
    expect(wrapper.findAll('.approval-work__button')).toHaveLength(0)
    expect(wrapper.find('.terminal-work').exists()).toBe(false)
    expect((wrapper.vm as any).pendingApprovalCount).toBe(0)
    expect(error).not.toHaveBeenCalled()
    resolve.mockRestore(); error.mockRestore(); wrapper.unmount()
  })
  it.each([false,true])('retains real errors and avoids a duplicate notified error (%s)', async notified => {
    const error=vi.spyOn(ElMessage,'error')
    const failure=new Error('network unavailable')
    const resolve=vi.spyOn(chatApi,'resolveApproval').mockRejectedValue(notified ? markErrorAsUserNotified(failure) : failure)
    const wrapper=mountFeed([approvalItem()])
    await wrapper.get('.approval-work__button.is-primary').trigger('click'); await flushPromises()
    expect(error).toHaveBeenCalledTimes(notified ? 0 : 1)
    expect(wrapper.findAll('.approval-work__button')).toHaveLength(2)
    resolve.mockRestore(); error.mockRestore(); wrapper.unmount()
  })
  it('merges saved pending and approved events into one terminal approval card', () => {
    const pending = approvalItem()
    pending.stage = 'tool:unknown:undefined'
    const approved = { ...pending, status: 'running', approval: { ...pending.approval, status: 'approved' } }
    const wrapper = mountFeed([pending, approved])
    expect(wrapper.findAll('.approval-work__card')).toHaveLength(1)
    expect(wrapper.get('.approval-work__resolved').text()).toBe('已允许')
    expect(wrapper.findAll('.approval-work__button')).toHaveLength(0)
    expect((wrapper.vm as any).pendingApprovalCount).toBe(0)
    wrapper.unmount()
  })
  it.each(['allow_once', 'deny'] as const)('settles %s from the HTTP receipt without waiting for an SSE event', async decision => {
    const item = approvalItem()
    const resolve = vi.spyOn(chatApi, 'resolveApproval').mockResolvedValue({ approvalId: item.approval.approvalId,
      status: 'resolved', decision })
    const wrapper = mountFeed([item])
    await wrapper.get(decision === 'deny' ? '.is-danger' : '.is-primary').trigger('click')
    await flushPromises()
    expect(wrapper.get('.approval-work__resolved').text()).toBe(decision === 'deny' ? '已拒绝' : '已允许')
    expect(wrapper.findAll('.approval-work__button')).toHaveLength(0)
    expect((wrapper.vm as any).pendingApprovalCount).toBe(0)
    resolve.mockRestore(); wrapper.unmount()
  })
  it('uses the original denied outcome when a repeated allow request returns a terminal receipt', async () => {
    const resolve = vi.spyOn(chatApi, 'resolveApproval').mockResolvedValue({ approvalId: 'expired', status: 'denied' })
    const error = vi.spyOn(ElMessage, 'error')
    const wrapper = mountFeed([approvalItem()])
    await wrapper.get('.is-primary').trigger('click'); await flushPromises()
    expect(wrapper.get('.approval-work__resolved').text()).toBe('已拒绝')
    expect(error).not.toHaveBeenCalled()
    resolve.mockRestore(); error.mockRestore(); wrapper.unmount()
  })
  it('does not resurrect a locally confirmed approval when a stale pending snapshot arrives', async () => {
    const resolve = vi.spyOn(chatApi, 'resolveApproval').mockResolvedValue({approvalId:'expired',status:'resolved',decision:'allow_once'})
    const wrapper = mountFeed([approvalItem()])
    await wrapper.get('.is-primary').trigger('click'); await flushPromises()
    await wrapper.setProps({items: [approvalItem()]})
    expect(wrapper.get('.approval-work__resolved').text()).toBe('已允许')
    expect(wrapper.findAll('.approval-work__button')).toHaveLength(0)
    resolve.mockRestore(); wrapper.unmount()
  })
  it('shows the empty hint when the conversation has no work items', () => {
    const wrapper = mountFeed([])
    expect(wrapper.find('.work-feed__empty').exists()).toBe(true)
    expect(wrapper.find('.terminal-work').exists()).toBe(false)
  })

  it('shows named Guest kernel operations and their actual results', () => {
    const wrapper = mountFeed([
      { stage: 'tool:kernel.agent.info:agent', status: 'failed', description: 'Tool failed',
        activity: { kind: 'kernel_operation', status: 'failed', summary: 'The target PID has no Agent metadata. (errno -22)' } },
      { stage: 'tool:kernel_capability_next:next', status: 'completed', description: 'Tool completed',
        activity: { kind: 'kernel_operation', status: 'completed', summary: 'No further live Capability entries are visible.' } },
    ])

    const work = wrapper.get('[aria-label="Guest 内核操作"]')
    expect(work.text()).toContain('查询 Agent')
    expect(work.get('.file-work__error').text()).toContain('errno -22')
    expect(work.text()).toContain('枚举 Capability')
    expect(work.text()).toContain('No further live Capability entries')
    expect(wrapper.find('[aria-label="文件工作"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('settles a Guest row when its result uses the catalog name and shows its receipt', () => {
    const wrapper = mountFeed([
      { stage: 'tool:kernel_agent_worker_receipt:call', status: 'running', description: '调用中' },
      { stage: 'tool:kernel.agent.worker_receipt:call', status: 'completed', description: '查询完成',
        activity: { kind: 'kernel_operation', summary: 'Worker 读取文件 #1，共 15 字节' } },
    ])
    const work = wrapper.get('[aria-label="Guest 内核操作"]')
    expect(work.findAll('.file-work__item')).toHaveLength(1)
    expect(work.text()).toContain('已完成')
    expect(work.text()).toContain('15 字节')
    expect(work.text()).not.toContain('调用中')
    wrapper.unmount()
  })

  it('shows the Monitor wait, file-change wake and linked query record', () => {
    const wrapper = mountFeed([{
      stage: 'tool:kernel.agent.loop_trace:call', status: 'completed', description: '巡检完成',
      activity: { kind: 'kernel_operation', monitorTrace: {
        event: 'file_changed', pid: 4, instance: 4, primary_pid: 3, domain_role: 'worker', event_source: 3,
        wait_ms: 50, dispatches_at_wait: 1, dispatches_at_wake: 1, wakeups: 1, file_id: 3, match_count: 1,
        monitor_context_sequence: 5,
        context: { space: 'agent_context_path', pid: 4, instance: 4, domain_id: 2, generation: 1, sequence: 5,
          version: 6, timestamp_ms: 200, tool_id: 13, errno: 0 },
      } },
    }])
    const trace = wrapper.get('.monitor-trace')
    expect(trace.text()).toContain('50 ms · 调度次数 1 → 1')
    expect(trace.text()).toContain('文件 #3 变更')
    expect(trace.text()).toContain('命中 1 项')
    expect(trace.text()).toContain('主 PID #3 · 执行 PID #4')
    expect(trace.text()).toContain('Agent Context Path #5')
    expect(trace.text()).toContain('Domain #2 / generation 1')
    expect(trace.text()).toContain('版本 6 · errno 0')
    wrapper.unmount()
  })

  it('renders a saved Monitor trace from a Guest without context identity fields', () => {
    const wrapper = mountFeed([{
      stage: 'tool:kernel.agent.loop_trace:old', status: 'completed', description: '旧记录',
      activity: { kind: 'kernel_operation', monitorTrace: {
        event: 'heartbeat', event_source: 4, wait_ms: 100, dispatches_at_wait: 2, dispatches_at_wake: 2,
        wakeups: 2, file_id: 3, match_count: 1, monitor_context_sequence: 8,
      } },
    }])
    expect(wrapper.get('.monitor-trace').text()).toContain('Monitor 本地上下文 #8')
    expect(wrapper.text()).not.toContain('主 PID #')
    wrapper.unmount()
  })

  it('renders terminal work with bounded command output', () => {
    const wrapper = mountFeed([{
      stage: 'tool:terminal:call_1',
      status: 'completed',
      description: '终端命令执行完成',
      terminal: {
        command: 'python -c "print(1)"',
        cwd: '/app/workspace',
        exitCode: 0,
        stdout: '1\n',
        stderr: '',
        timedOut: false,
        truncated: false
      }
    }])

    expect(wrapper.find('.terminal-work').exists()).toBe(true)
    expect(wrapper.find('.terminal-work__command').text()).toContain('python -c')
    expect(wrapper.find('.terminal-work__output').text()).toContain('1')
  })

  it('renders workspace file activity without exposing host paths', () => {
    const wrapper = mountFeed([{
      stage: 'tool:patch_file:call_1',
      status: 'completed',
      description: 'Edited file',
      activity: {
        kind: 'file_patch',
        capabilityId: 'fs.patch',
        relativePath: 'src/hello.txt',
        summary: 'Edited file',
        addedLines: 1,
        removedLines: 1
      }
    }])

    expect(wrapper.find('.file-work').exists()).toBe(true)
    expect(wrapper.find('.file-work__path').text()).toBe('src/hello.txt')
    expect(wrapper.find('.file-work').text()).toContain('+1 / -1')
    expect(wrapper.text()).not.toContain('C:\\Users\\LZX')
  })

  it('renders a failed file activity with its stable error code', () => {
    const wrapper = mountFeed([{
      stage: 'tool:write_file:call_2',
      status: 'failed',
      description: '写入失败',
      activity: {
        kind: 'file_write',
        relativePath: 'src/hello.txt',
        errorCode: 'PATH_OUTSIDE_WORKSPACE'
      }
    }])

    expect(wrapper.find('.file-work__error').text()).toContain('PATH_OUTSIDE_WORKSPACE')
  })

  it('renders a safe inline approval card without host authority fields', () => {
    const wrapper = mountFeed([{
      stage: 'tool:write_file:call_approval',
      status: 'approval_required',
      description: 'Write file: hello.txt',
      approval: {
        approvalId: 'approval_test',
        toolCallId: 'call_approval',
        invocationId: 'call_approval',
        toolName: 'write_file',
        capabilityId: 'fs.write',
        relativePath: 'hello.txt',
        operationSummary: 'Write file: hello.txt',
        createdAt: '2026-08-03T12:00:00Z',
        status: 'pending',
        sessionId: 'chat_session'
      }
    }])

    expect(wrapper.find('.approval-work').exists()).toBe(true)
    expect(wrapper.findAll('.approval-work__button')).toHaveLength(3)
    expect(wrapper.find('.approval-work').text()).toContain('fs.write')
    expect(wrapper.find('.approval-work').text()).toContain('hello.txt')
    expect(wrapper.text()).not.toContain('C:\\Users\\LZX')
    expect(wrapper.text()).not.toContain('grant_')
    expect(wrapper.text()).not.toContain('credential')
  })

  it.each(['allow_once', 'allow_session', 'deny'] as const)('sends the original approval correlation for %s', async decision => {
    const resolve = vi.spyOn(chatApi, 'resolveApproval').mockResolvedValue({
      approvalId: 'approval_test',
      status: 'resolved',
      decision
    })
    const wrapper = mountFeed([{
      stage: 'tool:write_file:call_approval',
      status: 'approval_required',
      description: 'Write file: hello.txt',
      approval: {
        approvalId: 'approval_test',
        toolCallId: 'call_approval',
        invocationId: 'call_approval',
        toolName: 'write_file',
        capabilityId: 'fs.write',
        relativePath: 'hello.txt',
        operationSummary: 'Write file: hello.txt',
        createdAt: '2026-08-03T12:00:00Z',
        status: 'pending',
        sessionId: 'chat_session'
      }
    }])

    const index = decision === 'allow_once' ? 0 : decision === 'allow_session' ? 1 : 2
    await wrapper.findAll('.approval-work__button')[index].trigger('click')
    expect(resolve).toHaveBeenCalledWith('approval_test', {
      decision,
      sessionId: 'chat_session',
      invocationId: 'call_approval',
      capabilityId: 'fs.write',
      relativePath: 'hello.txt'
    })
    await flushPromises()
    expect(resolve).toHaveBeenCalledTimes(1)
    expect(wrapper.findAll('.approval-work__button')).toHaveLength(0)
    resolve.mockRestore(); wrapper.unmount()
  })

  it('does not render approval for read/list activity', () => {
    const wrapper = mountFeed([
      {
        stage: 'tool:read_file:call_read',
        status: 'completed',
        description: 'Read file',
        activity: { kind: 'file_read', capabilityId: 'fs.read', relativePath: 'hello.txt' }
      },
      {
        stage: 'tool:list_files:call_list',
        status: 'completed',
        description: 'Listed directory',
        activity: { kind: 'file_list', capabilityId: 'fs.list', relativePath: '.' }
      }
    ])

    expect(wrapper.find('.approval-work').exists()).toBe(false)
  })

  it('renders shell approval as allow-once or deny with the host risk notice', () => {
    const wrapper = mountFeed([{
      stage: 'tool:run_command:call-shell',
      status: 'approval_required',
      description: 'Run command',
      approval: {
        approvalId: 'approval-shell', toolCallId: 'call-shell', invocationId: 'call-shell',
        toolName: 'run_command', capabilityId: 'shell.exec', relativePath: '.',
        operationSummary: 'Run command: echo hello', operation: 'Run command',
        command: 'echo hello', cwd: '.',
        riskNotice: '当前 Windows 用户权限', createdAt: '2026-08-03T12:00:00Z',
        status: 'pending', sessionId: 'chat_session'
      }
    }])

    expect(wrapper.findAll('.approval-work__button')).toHaveLength(2)
    expect(wrapper.find('.approval-work').text()).toContain('shell.exec')
    expect(wrapper.find('.approval-work').text()).toContain('当前 Windows 用户权限')
  })

  it('keeps approval and resulting file activity associated', () => {
    const wrapper = mountFeed([
      {
        stage: 'tool:write_file:call-approved',
        status: 'completed',
        description: 'Created file',
        activity: { kind: 'file_write', relativePath: 'approved.txt' },
        approval: {
          approvalId: 'approval-approved', toolCallId: 'call-approved', invocationId: 'call-approved',
          toolName: 'write_file', capabilityId: 'fs.write', relativePath: 'approved.txt',
          operationSummary: 'Write file: approved.txt', createdAt: '2026-08-03T12:00:00Z',
          status: 'approved', sessionId: 'chat_session'
        }
      },
      {
        stage: 'tool:patch_file:call-denied',
        status: 'failed',
        description: 'Patch denied',
        activity: { kind: 'file_patch', relativePath: 'denied.txt', errorCode: 'PERMISSION_DENIED' },
        approval: {
          approvalId: 'approval-denied', toolCallId: 'call-denied', invocationId: 'call-denied',
          toolName: 'patch_file', capabilityId: 'fs.patch', relativePath: 'denied.txt',
          operationSummary: 'Patch file: denied.txt', createdAt: '2026-08-03T12:00:00Z',
          status: 'denied', sessionId: 'chat_session'
        }
      }
    ])

    expect(wrapper.findAll('.approval-work__card')).toHaveLength(2)
    expect(wrapper.find('.file-work').text()).toContain('PERMISSION_DENIED')
    expect(wrapper.find('.approval-work').text()).toContain('已允许')
    expect(wrapper.find('.approval-work').text()).toContain('已拒绝')
  })
})

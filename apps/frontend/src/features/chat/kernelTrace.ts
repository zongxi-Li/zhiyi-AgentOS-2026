import type { ExecutionSummaryItem, Message, TerminalExecution } from '@/stores/chat'
import { normalizeExecutionSummary } from './executionSummary'
import { kernelToolLabel, localToolLabel } from '@/utils/transcript-fold'

export const kernelTraceLanes = [
  { id: 'bridge', label: 'Bridge' },
  { id: 'process', label: '进程' },
  { id: 'capability', label: '权限' },
  { id: 'file', label: '文件' },
  { id: 'context', label: '上下文' },
] as const
export type KernelTraceLane = typeof kernelTraceLanes[number]['id']

/** 本机工作区对话的工具调用泳道：命令 / 文件 / 检索 / 未登记的其他工具。 */
export const localTraceLanes = [
  { id: 'command', label: '命令' },
  { id: 'file', label: '文件' },
  { id: 'search', label: '检索' },
  { id: 'utility', label: '其他' },
] as const
export type LocalTraceLane = typeof localTraceLanes[number]['id']
export type TraceLane = KernelTraceLane | LocalTraceLane
/** 轨迹视图跟随对话的执行目标：本机工作区或 rCore Guest。 */
export type TraceTarget = 'local' | 'rcore'

/** 命令回传的输出。面板只留开头一段，全文在「命令与执行」页签。 */
export interface TraceOutput { text: string; truncated: boolean }

export interface TraceEntry<L extends TraceLane = TraceLane> {
  id: string
  ordinal: number
  tool: string
  label: string
  lane: L
  item: ExecutionSummaryItem
  evidence: Record<string, unknown>
  identity: string
  searchable: string
  output?: TraceOutput
}
export type KernelTraceEntry = TraceEntry<KernelTraceLane>
export type LocalTraceEntry = TraceEntry<LocalTraceLane>

const OUTPUT_PREVIEW_CHARS = 2000

function laneFor(tool: string): KernelTraceLane {
  if (/^kernel[._]context[._]/.test(tool)) return 'context'
  if (/^kernel[._]capability[._]|^kernel[._]file[._]grant/.test(tool)) return 'capability'
  if (/^kernel[._]file[._]/.test(tool)) return 'file'
  if (/^kernel[._](agent|domain|patrol|team)[._]/.test(tool)) return 'process'
  return 'bridge'
}

// Each message is its own call-ID scope. Reused IDs in later turns are distinct.
export function projectKernelTrace(messages: readonly Pick<Message, 'id' | 'executionSummary'>[]): KernelTraceEntry[] {
  const entries: KernelTraceEntry[] = []
  messages.forEach((message, messageIndex) => {
    normalizeExecutionSummary(message.executionSummary).forEach((item, itemIndex) => {
      const tool = item.stage.split(':')[1] || item.approval?.toolName || ''
      const label = kernelToolLabel(tool)
      if (!label) return
      const evidence = item.activity?.kernelEvidence || {}
      const monitor = item.activity?.monitorTrace
      const context = monitor?.context
      const parts: string[] = []
      const add = (label: string, value: unknown) => {
        if (typeof value === 'number' || typeof value === 'string') parts.push(`${label} ${value}`)
      }
      add('主 PID', monitor?.primary_pid)
      add(monitor ? '执行 PID' : 'PID', monitor?.pid ?? evidence.pid)
      add('instance', monitor?.instance ?? evidence.instance)
      add('Domain', context?.domain_id ?? evidence.domain_id)
      add('generation', context?.generation ?? evidence.generation)
      const identity = parts.join(' · ')
      const entry = { id: `${messageIndex}:${message.id}:${itemIndex}`, ordinal: entries.length + 1,
        tool, label, lane: laneFor(tool), item, evidence, identity, searchable: '' }
      entry.searchable = [tool, label, identity, item.status, item.description, item.activity?.summary,
        item.activity?.errorCode, JSON.stringify(evidence), JSON.stringify(monitor)].join(' ').toLowerCase()
      entries.push(entry)
    })
  })
  return entries
}

function localLaneFor(tool: string): LocalTraceLane {
  if (/^(run_command|get_command_output|cancel_command|terminal)$/.test(tool)) return 'command'
  if (/^(read_file|list_files|write_file|patch_file)$/.test(tool)) return 'file'
  if (/^(web_search|web_extract|knowledge_search|codebase_search|read_archived_tool_result)$/.test(tool)) return 'search'
  return 'utility'
}

/** 回执里的输出按原样截取；运行时已截断或面板截短都如实标注。 */
function commandOutput(terminal?: TerminalExecution): TraceOutput | undefined {
  if (!terminal) return undefined
  const text = [terminal.stdout, terminal.stderr && `［stderr］\n${terminal.stderr}`].filter(Boolean).join('\n')
  if (!text) return undefined
  const clipped = text.length > OUTPUT_PREVIEW_CHARS
  return { text: clipped ? `${text.slice(0, OUTPUT_PREVIEW_CHARS)}…` : text, truncated: clipped || terminal.truncated }
}

// Same per-message call-ID scope as the kernel projection; kernel calls stay in their own view.
export function projectLocalTrace(messages: readonly Pick<Message, 'id' | 'executionSummary'>[]): LocalTraceEntry[] {
  const entries: LocalTraceEntry[] = []
  messages.forEach((message, messageIndex) => {
    normalizeExecutionSummary(message.executionSummary).forEach((item, itemIndex) => {
      const tool = item.stage.split(':')[1] || item.approval?.toolName || ''
      const label = localToolLabel(tool)
      if (!label) return
      const terminal = item.terminal
      const activity = item.activity
      const evidence: Record<string, unknown> = {}
      if (terminal?.cwd) evidence['目录'] = terminal.cwd
      if (terminal && terminal.exitCode !== null && terminal.exitCode !== undefined) {
        evidence['退出码'] = terminal.timedOut ? '超时' : terminal.exitCode
      }
      if (activity?.relativePath) evidence['路径'] = activity.relativePath
      if (activity?.entryCount !== undefined) evidence['条目'] = `${activity.entryCount} 项`
      if (activity?.addedLines !== undefined || activity?.removedLines !== undefined) {
        evidence['变更'] = `+${activity.addedLines || 0} / -${activity.removedLines || 0}`
      }
      const command = localLaneFor(tool) === 'command'
      const identity = String(command ? terminal?.command || item.approval?.command
        : activity?.relativePath || item.approval?.relativePath || '').replace(/\s+/g, ' ').trim().slice(0, 300)
      const output = commandOutput(terminal)
      const entry: LocalTraceEntry = { id: `${messageIndex}:${message.id}:${itemIndex}`, ordinal: entries.length + 1,
        tool, label, lane: localLaneFor(tool), item, evidence, identity, searchable: '',
        ...(output ? { output } : {}) }
      entry.searchable = [tool, label, identity, item.status, item.description, activity?.summary,
        activity?.errorCode, JSON.stringify(evidence), output?.text].join(' ').toLowerCase()
      entries.push(entry)
    })
  })
  return entries
}

export function kernelTraceStatus(item: ExecutionSummaryItem): { label: string; tone: string } {
  if (item.activity?.status === 'unknown' || item.activity?.errorCode === 'OUTCOME_UNKNOWN') {
    return { label: '结果待对账', tone: 'unknown' }
  }
  if (item.status === 'approval_required') return { label: '等待审批', tone: 'pending' }
  const labels: Record<string, string> = { completed: '已完成', failed: '失败', running: '执行中',
    cancelled: '已取消', interrupted: '已中断' }
  return { label: labels[item.status] || item.status || '状态未记录', tone: item.status }
}

export function traceDuration(ms: number | undefined): string {
  if (ms === undefined || !Number.isFinite(ms) || ms < 0) return '耗时未记录'
  return ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(2)} s`
}

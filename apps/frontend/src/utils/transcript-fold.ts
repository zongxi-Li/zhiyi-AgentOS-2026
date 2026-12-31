// 折叠连续重复的时间线块（工具轮询、思考记录分段），并提供与 ChatTranscriptBlock 一致的条目标签。
import type { ExecutionSummaryItem } from '@/stores/chat'
import type { TranscriptBlock } from '@zhiyi/shared/chat-stream'

export interface TranscriptFoldGroup {
  kind: 'fold-group'
  key: string
  blocks: TranscriptBlock[]
}

export type TranscriptEntry = TranscriptBlock | TranscriptFoldGroup

// 进行中/等待确认的条目必须独立可见，不参与折叠。
const ACTIVE_STATES = new Set(['running', 'streaming', 'approval_required'])

export function foldRepeatedTranscriptBlocks(blocks: TranscriptBlock[]): TranscriptEntry[] {
  const entries: TranscriptEntry[] = []
  let index = 0
  while (index < blocks.length) {
    const block = blocks[index]!
    if (isFoldable(block)) {
      let end = index + 1
      while (end < blocks.length && sameFoldGroup(blocks[end]!, block)) end += 1
      if (end - index >= 2) {
        entries.push({ kind: 'fold-group', key: `fold:${block.id}`, blocks: blocks.slice(index, end) })
        index = end
        continue
      }
    }
    entries.push(block)
    index += 1
  }
  return entries
}

function isFoldable(block: TranscriptBlock): boolean {
  if (ACTIVE_STATES.has(block.state)) return false
  if (block.kind === 'tool') return true
  return block.kind === 'reasoning' && Boolean(block.text)
}

function sameFoldGroup(a: TranscriptBlock, b: TranscriptBlock): boolean {
  if (!isFoldable(a) || a.kind !== b.kind || a.state !== b.state) return false
  return a.kind !== 'tool' || a.toolName === b.toolName
}

const TOOL_NAMES: Record<string, string> = { read_file: '读取文件', list_files: '浏览目录', write_file: '写入文件',
  patch_file: '修改文件', run_command: '执行命令', terminal: '执行命令', get_command_output: '读取任务输出', cancel_command: '停止后台命令' }
const KERNEL_TOOL_NAMES: Record<string, string> = {
  kernel_patrol_start: '监听告警并组队',
  kernel_team_start: '按任务组装团队',
  kernel_team_search: '团队检索',
  kernel_team_audit: '团队复核',
  kernel_team_summary: '团队汇总',
  kernel_team_counter: '团队独立计数',
  kernel_team_writer: '团队写入报告',
  kernel_system_ping: '检查 Guest 连接',
  kernel_system_capabilities: '查询内核 ABI',
  kernel_agent_create: '创建 Guest Agent',
  kernel_agent_info: '查询 Agent',
  kernel_agent_programs: '发现 Guest Agent 程序',
  kernel_agent_subject: '确认 Agent 进程身份',
  kernel_agent_worker_receipt: '核对 Worker 读取凭证',
  kernel_agent_loop_trace: '查看巡检唤醒记录',
  kernel_file_search: '查询 Guest Agent 文件',
  kernel_context_record: '读取 Guest 上下文记录',
  kernel_file_create: '创建 Guest Agent 文件',
  kernel_file_write_text: '写入 Guest Agent 文件',
  kernel_file_set_attribute: '设置 Guest 文件属性',
  kernel_file_grant_read: '授予文件只读权限',
  kernel_domain_info: '查询 AgentDomain',
  kernel_domain_release: '回收 AgentDomain',
  kernel_file_read: '读取 Guest 文件内容',
  kernel_request_reconcile: '对账 Guest 调用结果',
  kernel_capability_create: '创建 Capability',
  kernel_capability_info: '查询 Capability',
  kernel_capability_delegate: '委派 Capability',
  kernel_capability_restrict: '收紧 Capability',
  kernel_capability_revoke: '撤销 Capability',
  kernel_capability_query_domain: '查询权限 Domain',
  kernel_capability_subject: '确认权限主体',
  kernel_capability_rotate: '轮换 Capability',
  kernel_capability_next: '枚举 Capability',
}
const TOOL_STATES: Record<string, string> = { running: '正在', completed: '已完成', failed: '失败：',
  cancelled: '已取消', interrupted: '已中断', background: '已转后台：', approval_required: '等待确认：' }

export function kernelToolLabel(toolName = ''): string | undefined {
  if (/^kernel[._]/.test(toolName)) return KERNEL_TOOL_NAMES[toolName.replace(/\./g, '_')] || toolName
}

/** 本机工作区对话可调用的命令、文件与检索工具；未登记的工具按原名展示，不代拟标签。 */
const LOCAL_TOOL_NAMES: Record<string, string> = { ...TOOL_NAMES,
  web_search: '搜索网页', web_extract: '读取网页', knowledge_search: '检索知识库', codebase_search: '检索代码库',
  read_archived_tool_result: '读取归档结果', current_datetime: '查询时间', industrial_calculator: '工程计算' }

export function localToolLabel(toolName = ''): string | undefined {
  return kernelToolLabel(toolName) ? undefined : LOCAL_TOOL_NAMES[toolName] || toolName || undefined
}

export function transcriptBlockLabel(block: TranscriptBlock, item?: ExecutionSummaryItem): string {
  const name = TOOL_NAMES[block.toolName || ''] || kernelToolLabel(block.toolName) || '工具操作'
  const exit = item?.terminal?.exitCode
  return `${TOOL_STATES[block.state] || ''}${name}${exit && block.state === 'completed' ? `（退出码 ${exit}）` : ''}`
}

export function transcriptFoldGroupLabel(group: TranscriptFoldGroup): string {
  const first = group.blocks[0]
  if (first.kind === 'reasoning') return first.state === 'interrupted' ? '思考已中断' : '思考记录'
  return transcriptBlockLabel(first)
}

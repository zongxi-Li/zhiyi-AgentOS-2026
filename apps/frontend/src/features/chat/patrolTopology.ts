import type { GraphProjection } from '@/services/api/agentos'
import type { Message } from '@/stores/chat'
import { normalizeExecutionSummary } from './executionSummary'

export const labels = { triage: '分诊', search: '检索', audit: '复核', summary: '汇总', counter: '独立计数', writer: '写入' }
type Member = {
  program?: string
  registered?: boolean
  role: keyof typeof labels
  pid: number
  instance: number
  domain_id: number
  generation: number
  requested: boolean
  released: boolean
  exit_code: number | null
}
type Edge = { source: number; target: number; message_id?: number }
export type PatrolTeam = {
  team: number
  state: string
  version?: number
  members: Member[]
  edges: Edge[]
  report?: { file_id: number; name: string }
  delegation?: { request: number; sender: number; decision: 'accepted' | 'skipped' | 'denied' }
  queue?: { file_id: number; status: 'alert' | 'unknown' }[]
  replan?: {
    round?: 1 | 2
    choice: 'pending' | 'count' | 'verify'
    can_verify: boolean
    free: number
    matches: number
    unknown: number
  }
  revision?: {
    phase: 'checkpoint' | 'waiting' | 'single' | 'serial' | 'parallel'
    free: number
    waited: boolean
    alerts: number
    min_alerts: number
    skip_writer: boolean
  }
  checklist?: { pending: number; done: number; unknown: number }
  verified?: boolean
  retried?: number
}
export function replanLabel(offer: NonNullable<PatrolTeam['replan']>, live: boolean): string {
  if (offer.round === 2) {
    const decision = replanLabel({ ...offer, round: undefined }, live)
    return '首轮单路汇总 · 第二轮' + decision
  }
  if (offer.choice === 'pending') {
    if (!live) return '未确认后续计划'
    return offer.can_verify ? '宿主模型正在重规划' : '预算仅允许单路汇总'
  }
  if (!offer.can_verify) return '预算仅允许单路 · 未调用模型'
  return offer.choice === 'verify' ? '模型追加独立计数' : '模型保留单路汇总'
}

export type PatrolTopology = {
  profile?: 'checklist'
  registry?: {
    capability: string
    flags_v1?: string[]
    program?: string
    role: Member['role']
    inputs: string[]
    output: string
    permission: 'index' | 'snapshot' | 'none' | 'new_report'
    domains: number
    context_pages: number
    action: string
  }[]
  priority?: string
  boot_id: string
  demo?: boolean
  field?: string
  result?: 'queue' | 'files' | 'alerts' | 'summary' | 'report'
  roles?: Member['role'][]
  capabilities?: string[]
  admission?: {
    mode: 'standard' | 'cross' | 'reduced' | 'blocked_domains' | 'blocked_budget'
    free: number
    capacity: number
    peak: number
    planned: number
    budget: number
    graph?: string
    serial_edge?: boolean
    counter_first?: boolean
    fallback: 'counter' | 'ext_tally' | null
  }
  listener?: { pid: number; file_id: number; version: number; status: string; reaped: boolean }
  teams: PatrolTeam[]
}
type Turn = Pick<Message, 'id' | 'executionSummary' | 'chatExecutionState'>
export function roleLabels(snapshot?: PatrolTopology) {
  return snapshot?.profile === 'checklist' ? { ...labels, audit: '清单分类' } : labels
}

export function plannedDependencies(snapshot?: PatrolTopology) {
  const labels = roleLabels(snapshot)
  const roles = snapshot?.roles
  const masks = snapshot?.admission?.graph?.split(',')
  if (!roles?.length || roles.length > 5 || !masks || masks.length !== roles.length ||
    masks.some(mask => !/^\d+$/.test(mask) || Number(mask) >= 2 ** roles.length)) return []
  // Wire positions are stable capability IDs. Display by readiness, including forward references.
  const lines: string[] = []
  let done = 0
  while (done !== (1 << roles.length) - 1) {
    const i = masks.findIndex((mask, index) => !(done & (1 << index)) && !(Number(mask) & ~done))
    if (i < 0) return []
    const parents = roles.filter((_, j) => Number(masks[i]) & (1 << j))
    if (parents.length) lines.push(parents.map(p => labels[p]).join('、') + ' → ' + labels[roles[i]])
    done |= 1 << i
  }
  return lines
}

type Snapshot = { id: string; topology: PatrolTopology; status: string; legacy: boolean }

// Earlier P12 receipts contained per-role evidence but no full dependency snapshot.
// Show only the confirmed search -> audit IPC for those turns.
function legacySnapshot(message: Turn, root: string, boot: string, listener: PatrolTopology['listener']) {
  const teams = new Map<number, PatrolTeam>()
  for (const item of normalizeExecutionSummary(message.executionSummary)) {
    const e = item.activity?.kernelEvidence
    if (!e || e.boot_id !== boot || !item.stage.startsWith('tool:kernel.team.')
        || !item.stage.split(':')[2]?.startsWith(root + '-') || typeof e.team !== 'number') continue
    const member = e as unknown as Member
    if (!Object.hasOwnProperty.call(labels, member.role) || !member.instance) continue
    const team: PatrolTeam = teams.get(e.team) ?? { team: e.team, members: [], edges: [], state: 'snapshot' }
    team.members.push(member)
    teams.set(e.team, team)
  }
  for (const team of teams.values()) {
    const search = team.members.find(m => m.role === 'search')
    const audit = team.members.find(m => m.role === 'audit') as (Member & { message_id?: number }) | undefined
    if (search && audit?.message_id) team.edges.push({
      source: search.instance, target: audit.instance, message_id: audit.message_id,
    })
  }
  return { boot_id: boot, listener, teams: [...teams.values()] }
}

export function patrolSnapshots(messages: readonly Turn[]): Snapshot[] {
  const result: Snapshot[] = []
  for (const message of messages) {
    for (const item of normalizeExecutionSummary(message.executionSummary)) {
      const match = /^tool:kernel[._](patrol|team)[._]start:(.+)$/.exec(item.stage)
      if (!match) continue
      const activity = item.activity
      const e = activity?.kernelEvidence
      let topology = activity?.patrolTopology
      if (!topology && match[1] === 'patrol' && typeof e?.boot_id === 'string' && e.pid && item.status === 'completed') {
        topology = legacySnapshot(message, match[2], e.boot_id, e as unknown as PatrolTopology['listener'])
      }
      if (!topology || !Array.isArray(topology.teams)) continue
      if (match[1] === 'patrol' ? !topology.listener : !topology.result || (!topology.teams.length && !topology.admission)) continue
      result.push({ id: message.id + ':' + match[2], topology, status: item.status, legacy: !activity?.patrolTopology })
    }
  }
  return result
}

export function patrolGraph(run: Snapshot, team: PatrolTeam | undefined, live: boolean) {
  const labels = roleLabels(run.topology)
  const { listener } = run.topology
  const phases: Record<string, string> = {}
  const graph: GraphProjection = {
    graphId: run.id + ':' + (team?.team ?? 'watch'),
    nodes: listener ? [{ nodeId: 'listener', nodeType: 'control', name: '告警监听 · PID ' + listener.pid,
      description: `文件 #${listener.file_id} · 最近版本 v${listener.version} · ${listener.status} · ${listener.reaped ? '监听已回收' : '未确认回收'}` }] : [],
    edges: [],
  }
  const unfinished = live ? 'running' : '未确认'
  if (listener) phases.listener = listener.reaped ? 'completed' : run.status === 'failed' ? 'failed' : unfinished
  if (team) {
    for (const m of team.members) {
      const id = String(m.instance)
      phases[id] = m.exit_code != null ? (m.exit_code === 0 ? 'completed' : 'failed') : unfinished
      const state = m.released ? '域已释放' : m.requested ? '等待宿主模型' : '未确认释放'
      graph.nodes.push({ nodeId: id, nodeType: 'step', name: `${labels[m.role]} · PID ${m.pid} · 域 ${m.domain_id}`,
        description: (m.program ? `${m.program} · ${m.registered ? '已注册' : '未确认注册'} · ` : '') +
          `实例 ${m.instance} · 代次 ${m.generation} · ${state}` + (m.exit_code == null ? '' : ' · 退出码 ' + m.exit_code)
          + (m.role === 'writer' && team.report ? ` · ${team.report.name}（文件 #${team.report.file_id}）` : '') })
    }
    const search = team.members.find(m => m.role === 'search')
    if (listener && search) graph.edges.push({ edgeId: 'trigger', edgeType: 'dependency', sourceId: 'listener', targetId: String(search.instance) })
    for (const e of team.edges) graph.edges.push({
      edgeId: e.source + '-' + e.target, edgeType: 'dependency', sourceId: String(e.source), targetId: String(e.target),
    })
  }
  return { graph, phases }
}

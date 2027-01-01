import { describe, expect, it } from 'vitest'
import { executionLayout } from '@/utils/acgExecutionLayout'
import { patrolGraph, patrolSnapshots, plannedDependencies, replanLabel, type PatrolTopology } from './patrolTopology'

const member = { role: 'search' as const, instance: 4, pid: 5, domain_id: 2, generation: 1,
  exit_code: 0, released: true, requested: false }
const topology: PatrolTopology = {
  boot_id: 'one', field: 'scheduler', demo: true,
  listener: { pid: 3, file_id: 1, version: 4, reaped: false, status: 'alert' },
  teams: [{ team: 4, state: 'running', version: 4,
    members: [member, { ...member, role: 'audit', instance: 5, domain_id: 3, released: false, exit_code: null }],
    edges: [{ source: 4, target: 5, message_id: 9 }] }],
}
const root = { stage: 'tool:kernel.patrol.start:task', status: 'running', description: '',
  activity: { kind: 'kernel_operation', patrolTopology: topology } }

describe('Guest team projection', () => {
  it('preserves delegation and distinguishes failed and replacement instances sharing a PID', () => {
    const team: PatrolTopology['teams'][number] = { team: 2, state: 'completed', retried: 6,
      delegation: { sender: 5, request: 14, decision: 'accepted' },
      members: [{ ...member, role: 'triage', instance: 5 },
        { ...member, role: 'summary', instance: 6, exit_code: -11 },
        { ...member, role: 'summary', instance: 7, program: 'ext_tally' },
        { ...member, role: 'counter', instance: 8 }],
      edges: [{ source: 5, target: 6 }, { source: 6, target: 7 }, { source: 7, target: 8 },
        { source: 5, target: 8, message_id: 14 }] }
    const task = { ...root, stage: 'tool:kernel.team.start:mission',
      activity: { ...root.activity, patrolTopology: { boot_id: 'mission', result: 'report' as const, teams: [team] } } }
    const [run] = patrolSnapshots([{ id: 1, executionSummary: [task] }])
    const view = patrolGraph(run, team, false)
    expect(run.topology.teams[0].delegation?.request).toBe(14)
    expect(view.phases['6']).toBe('failed')
    expect(view.phases['7']).toBe('completed')
    expect(view.graph.edges.some(e => e.sourceId === '5' && e.targetId === '8')).toBe(true)
  })

  it('projects an independent triage worker and its ordered queue', () => {
    const team: PatrolTopology['teams'][number] = { ...topology.teams[0],
      members: [...topology.teams[0].members, { ...member, instance: 6, domain_id: 4, role: 'triage' }],
      edges: [...topology.teams[0].edges, { source: 5, target: 6 }],
      queue: [{ file_id: 3, status: 'alert' }, { file_id: 1, status: 'unknown' }] }
    const snapshot: PatrolTopology = { boot_id: 'triage', result: 'queue', teams: [team] }
    const task = { ...root, stage: 'tool:kernel.team.start:triage',
      activity: { ...root.activity, patrolTopology: snapshot } }
    const [run] = patrolSnapshots([{ id: 1, executionSummary: [task] }])
    expect(run.topology.teams[0].queue?.map(row => row.file_id)).toEqual([3, 1])
    expect(patrolGraph(run, team, false).graph.nodes[2].name).toContain('分诊')
  })

  it('distinguishes model choices, budget restrictions and interrupted planning', () => {
    const offer = { free: 63, matches: 2, unknown: 0, can_verify: true, choice: 'pending' as const }
    expect(replanLabel({ ...offer, round: 2, choice: 'verify' }, false)).toContain('首轮单路汇总 · 第二轮模型追加独立计数')
    expect(replanLabel(offer, true)).toContain('正在重规划')
    expect(replanLabel(offer, false)).toContain('未确认')
    expect(replanLabel({ ...offer, choice: 'verify' }, false)).toContain('追加独立计数')
    expect(replanLabel({ ...offer, choice: 'count' }, false)).toContain('保留单路')
    expect(replanLabel({ ...offer, choice: 'count', can_verify: false }, false)).toContain('未调用模型')
  })

  it('decodes approved graph dependencies separately from observed edges', () => {
    const run: PatrolTopology = { boot_id: 'b', teams: [], roles: ['search', 'audit', 'summary', 'counter', 'writer'],
      admission: { mode: 'cross', free: 3, capacity: 64, planned: 5, budget: 5, peak: 2, graph: '0,1,2,2,12', fallback: null } }
    expect(plannedDependencies(run)).toEqual(['检索 → 复核', '复核 → 汇总', '复核 → 独立计数', '汇总、独立计数 → 写入'])
    run.admission!.graph = '0,1,2,4,8'
    expect(plannedDependencies(run)[2]).toBe('汇总 → 独立计数')
    run.admission!.graph = '0,1,8,2,4'
    expect(plannedDependencies(run)).toEqual(['检索 → 复核', '复核 → 独立计数', '独立计数 → 汇总', '汇总 → 写入'])
    run.admission!.graph = '0,1,8,4,8'
    expect(plannedDependencies(run)).toEqual([])
  })

  it('renders project classification without relabeling other teams', () => {
    const single: PatrolTopology = { boot_id: 'project', result: 'summary', profile: 'checklist', teams: topology.teams }
    const task = { ...root, stage: 'tool:kernel.team.start:project',
      activity: { ...root.activity, patrolTopology: single } }
    const [run] = patrolSnapshots([{ id: 1, executionSummary: [task] }])
    expect(patrolGraph(run, single.teams[0], false).graph.nodes[1].name).toContain('清单分类')
  })

  it('preserves registration evidence independently of PID reuse', () => {
    const [run] = patrolSnapshots([{ id: 1, executionSummary: [root] }])
    const team = { ...topology.teams[0], members: [
      { ...member, program: 'team_summary', registered: true, role: 'summary' as const },
      { ...member, instance: 10, program: 'team_counter', registered: false, role: 'counter' as const },
    ] }
    const nodes = patrolGraph(run, team, false).graph.nodes
    expect(nodes.find(n => n.nodeId === '4')?.description).toContain('team_summary · 已注册')
    expect(nodes.find(n => n.nodeId === '10')?.description).toContain('team_counter · 未确认注册')
  })

  it('keeps an admission refusal without fabricating a team or a listener', () => {
    const single: PatrolTopology = { boot_id: 'b', result: 'report', teams: [],
      admission: { mode: 'blocked_budget', budget: 4, planned: 0, peak: 2, capacity: 64, free: 63, fallback: null } }
    const task = { ...root, status: 'failed', stage: 'tool:kernel.team.start:denied',
      activity: { ...root.activity, patrolTopology: single } }
    const [run] = patrolSnapshots([{ id: 1, executionSummary: [task] }])
    expect(run.topology.admission?.mode).toBe('blocked_budget')
    expect(patrolGraph(run, undefined, false).graph.nodes).toEqual([])
  })

  it('keeps serial checks in order and omits the skipped writer', () => {
    const single: PatrolTopology = { boot_id: 'b', result: 'report', teams: [{
      team: 4, state: 'completed', verified: true,
      revision: { phase: 'serial', free: 1, waited: true, alerts: 1, min_alerts: 2, skip_writer: true },
      members: (['search', 'audit', 'summary', 'counter'] as const).map((role, i) =>
        ({ ...member, instance: i + 1, domain_id: i + 1, role })),
      edges: [[1, 2], [2, 3], [3, 4]].map(([source, target]) => ({ source, target })),
    }] }
    const task = { ...root, stage: 'tool:kernel.team.start:serial',
      activity: { ...root.activity, patrolTopology: single } }
    const [run] = patrolSnapshots([{ id: 1, executionSummary: [task] }])
    const team = run.topology.teams[0]
    expect(team.revision?.skip_writer).toBe(true)
    const { graph } = patrolGraph(run, team, false)
    expect(graph.nodes).toHaveLength(4)
    const layout = executionLayout(graph.nodes, graph.edges, new Map(), true)
    expect(layout.get('4')!.y).toBeGreaterThan(layout.get('3')!.y)
  })

  it('positions both observed reducers side by side before a verified write', () => {
    const team = {
      team: 4, state: 'completed', verified: true,
      members: (['search', 'audit', 'summary', 'counter', 'writer'] as const).map((role, i) =>
        ({ ...member, instance: i + 1, domain_id: i + 1, role })),
      edges: [[1, 2], [2, 3], [2, 4], [3, 5], [4, 5]].map(([source, target]) => ({ source, target })),
    }
    const single: PatrolTopology = { boot_id: 'two', result: 'report', teams: [team] }
    const task = { ...root, stage: 'tool:kernel.team.start:cross',
      activity: { ...root.activity, patrolTopology: single } }
    const [run] = patrolSnapshots([{ id: 1, executionSummary: [task] }])
    const { graph } = patrolGraph(run, team, false)
    expect(graph.nodes[3].name).toContain('独立计数')
    const layout = executionLayout(graph.nodes, graph.edges, new Map(), true)
    expect(layout.get('3')!.y).toBe(layout.get('4')!.y)
    expect(Math.abs(layout.get('3')!.x - layout.get('4')!.x)).toBeGreaterThan(176)
    expect(layout.get('5')!.y).toBeGreaterThan(layout.get('4')!.y)
  })

  it('renders a one-shot team without a patrol listener or trigger edge', () => {
    const single: PatrolTopology = {
      boot_id: 'two', result: 'alerts', roles: ['search', 'audit'], teams: topology.teams,
    }
    const task = { ...root, stage: 'tool:kernel.team.start:once',
      activity: { ...root.activity, patrolTopology: single } }
    const [run] = patrolSnapshots([{ id: 1, executionSummary: [task] }])
    expect(run.id).toBe('1:once')
    expect(run.topology.result).toBe('alerts')
    const { graph, phases } = patrolGraph(run, run.topology.teams[0], true)
    expect(graph.nodes.map(n => n.nodeId)).toEqual(['4', '5'])
    expect(graph.edges.map(e => e.edgeId)).toEqual(['4-5'])
    expect(phases).toEqual({ 4: 'completed', 5: 'running' })
  })

  it('keeps reused PIDs separate and renders only observed members and dependencies', () => {
    const [run] = patrolSnapshots([{ id: 1, executionSummary: [root, root] }])
    const { graph, phases } = patrolGraph(run, run.topology.teams[0], true)
    expect(graph.nodes.map(n => n.nodeId)).toEqual(['listener', '4', '5'])
    expect(graph.edges.map(e => e.edgeId)).toEqual(['trigger', '4-5'])
    expect(phases).toEqual({ listener: 'running', 4: 'completed', 5: 'running' })
    expect(patrolGraph(run, topology.teams[0], false).phases['5']).toBe('未确认')
  })

  it('ignores unrelated tool calls and separates messages with the same call id', () => {
    const messages = [1, 2].map(id => ({ id, executionSummary: [root, { ...root, stage: 'tool:kernel.agent.info:p' }] }))
    expect(patrolSnapshots(messages).map(r => r.id)).toEqual(['1:task', '2:task'])
  })

  it('uses only same-boot role receipts in older history', () => {
    const receipt = { ...root, status: 'completed', activity: { kind: 'kernel_operation',
      kernelEvidence: { boot_id: 'one', ...topology.listener } } }
    const roles = ['one', 'two'].map((boot_id, index) => ({
      ...receipt, stage: 'tool:kernel.team.search:task-' + index,
      activity: { kind: 'kernel_operation', kernelEvidence: { ...member, team: 4, boot_id } },
    }))
    const [run] = patrolSnapshots([{ id: 1, executionSummary: [receipt, ...roles] }])
    expect(run.legacy).toBe(true)
    expect(run.topology.teams[0].members).toHaveLength(1)
    expect(run.topology.teams[0].edges).toEqual([])
  })
})

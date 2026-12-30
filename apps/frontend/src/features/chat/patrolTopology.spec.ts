import { describe, expect, it } from 'vitest'
import { patrolGraph, patrolSnapshots, type PatrolTopology } from './patrolTopology'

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

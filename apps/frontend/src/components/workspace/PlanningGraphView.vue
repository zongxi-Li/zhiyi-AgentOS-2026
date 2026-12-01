<template>
  <div class="planning-graph">
    <p v-if="!plan" class="planning-graph__empty" role="status">暂无可查看的规划快照。</p>
    <template v-else>
      <header class="planning-graph__summary">
        <div class="planning-graph__headline">
          <strong>规划图 ACG · v{{ plan.planVersion }}</strong>
          <p v-if="plan.objective" :title="plan.objective">{{ plan.objective }}</p>
        </div>
        <p v-if="plan.expectedArtifacts.length" class="planning-graph__artifact-preview" :title="`预期交付物：${plan.expectedArtifacts.join('、')}`">
          <span>预期交付物</span>{{ plan.expectedArtifacts.join('、') }}
        </p>
        <details v-if="plan.constraints.length || plan.expectedArtifacts.length" class="planning-graph__details">
          <summary>规划详情</summary>
          <div class="planning-graph__details-body">
            <p v-if="plan.constraints.length">约束：{{ plan.constraints.join('；') }}</p>
            <p v-if="plan.expectedArtifacts.length">预期交付物：{{ plan.expectedArtifacts.join('、') }}</p>
          </div>
        </details>
      </header>
      <section v-if="difference && previousPlan" class="planning-graph__changes" aria-label="ACG 规划变更">
        <strong>ACG v{{ previousPlan.planVersion }} → v{{ plan.planVersion }}</strong>
        <span>新增 {{ difference.addedNodeIds.length }} · 调整 {{ difference.updatedNodeIds.length }} · 移除 {{ difference.removedNodeIds.length }}</span>
        <span>依赖 +{{ difference.addedEdgeIds.length }} / ~{{ difference.updatedEdgeIds.length }} / −{{ difference.removedEdgeIds.length }}</span>
        <p v-if="!hasChanges">ACG 规划内容沿用，查看对应的 RGraph 执行展开。</p>
      </section>
      <div class="planning-graph__workspace">
        <div class="planning-graph__canvas">
          <AcgTopologyGraph v-if="blueprint" :blueprint="blueprint" :difference="difference" title="规划图 ACG" historical workbench overview-on-load
            @node-selected="selectedKey = $event" />
        </div>
        <section v-if="selectedTask" class="planning-graph__task" aria-label="规划步骤详情">
          <div class="planning-graph__task-label">规划步骤详情</div>
          <strong>{{ selectedTask.title }}</strong>
          <p class="planning-graph__objective">{{ selectedTask.objective }}</p>
          <div class="planning-graph__meta">
            <div v-if="selectedTask.capabilities?.length" class="planning-graph__meta-row">
              <span>所需能力</span>
              <span class="planning-graph__meta-value">
                <code v-for="cap in selectedTask.capabilities" :key="cap">{{ cap }}</code>
              </span>
            </div>
            <div v-if="dependencies.length" class="planning-graph__meta-row">
              <span>依赖步骤</span>
              <span class="planning-graph__meta-value">{{ dependencies.join('、') }}</span>
            </div>
            <div v-if="selectedTask.acceptanceCriteria.length" class="planning-graph__meta-row">
              <span>验收条件</span>
              <span class="planning-graph__meta-value">{{ selectedTask.acceptanceCriteria.join('；') }}</span>
            </div>
          </div>
          <div class="planning-graph__links">
            <span>对应 RGraph 执行节点</span>
            <button v-for="node in runtimeNodes" :key="node.nodeId" type="button" @click="emit('locate-runtime', node.nodeId)">
              {{ node.name || node.nodeId }} ↗
            </button>
            <span v-if="!runtimeNodes.length">该版本 RGraph 暂无已关联节点</span>
          </div>
        </section>
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import AcgTopologyGraph from '@/components/agentos/AcgTopologyGraph.vue'
import type { GraphProjection, WorkspaceGraphNode } from '@/services/api/agentos'
import type { CopilotInitialPlan } from '@/services/api/agentos/api/copilot'
import { planningGraph } from './planningSnapshots'
import type { GraphDifference } from '@/utils/acgGraphDifference'

const props = defineProps<{ plan: CopilotInitialPlan | null; previousPlan?: CopilotInitialPlan | null; difference?: GraphDifference | null; runId: string | null; graph: GraphProjection | null; graphNodes: WorkspaceGraphNode[]; taskKey?: string | null }>()
const emit = defineEmits<{ 'locate-runtime': [nodeId: string] }>()
const selectedKey = ref<string | null>(null)
const tasks = computed(() => new Map(props.plan?.tasks.map(task => [task.key, task])))
const selectedTask = computed(() => tasks.value.get(selectedKey.value || '') || (props.difference?.removedNodeIds.includes(selectedKey.value || '')
  ? props.previousPlan?.tasks.find(task => task.key === selectedKey.value) : undefined))
watch(() => [props.runId, props.plan?.commitId, props.plan?.planVersion, props.taskKey], (next, previous) => {
  const preferred = props.taskKey || (next[0] === previous?.[0] ? selectedKey.value : null)
  selectedKey.value = preferred && tasks.value.has(preferred) ? preferred : props.plan?.tasks[0]?.key || null
}, { immediate: true })
const relations = computed(() => (props.plan?.relations || []).filter(relation =>
  relation.relationType === 'depends_on' && tasks.value.has(relation.sourceKey) && tasks.value.has(relation.targetKey)))
const dependencies = computed(() => relations.value.filter(relation => relation.targetKey === selectedKey.value)
  .map(relation => tasks.value.get(relation.sourceKey)?.title || relation.sourceKey))
const hasChanges = computed(() => props.difference && Object.values(props.difference).some(ids => ids.length > 0))
const blueprint = computed<GraphProjection | null>(() => {
  if (!props.plan) return null
  const current = planningGraph(props.plan)
  if (!props.difference || !props.previousPlan) return current
  const before = planningGraph(props.previousPlan)
  return { ...current,
    nodes: [...current.nodes, ...before.nodes.filter(node => props.difference!.removedNodeIds.includes(node.nodeId))],
    edges: [...current.edges, ...before.edges.filter(edge => props.difference!.removedEdgeIds.includes(edge.edgeId))] }
})
const runtimeNodes = computed(() => {
  if (!selectedTask.value) return []
  const key = selectedTask.value.key
  const canonicalKeys = new Map(props.graphNodes.map(node => [node.acgNodeId, node.semanticTaskKey]))
  return (props.graph?.nodes || []).filter(node => node.nodeType === 'step'
    && (node.display?.semanticTaskKey || canonicalKeys.get(node.nodeId)) === key)
})
</script>

<style scoped>
.planning-graph { container-name: planning-graph; container-type: inline-size; display: flex; flex: 1 1 auto; flex-direction: column; min-height: 0; width: 100%; overflow: auto; }
.planning-graph__summary, .planning-graph__task { flex: 0 0 auto; padding: 10px 14px; overflow-wrap: anywhere; font-size: 12px; }
.planning-graph__summary p { margin: 4px 0; color: var(--wb-text-secondary); }
.planning-graph__workspace { display: grid; flex: 1 1 auto; grid-template-columns: minmax(0, 1fr) clamp(200px, 42%, 420px); grid-template-rows: minmax(0, 1fr); min-height: min(420px, 60vh); min-width: 0; overflow: hidden; border-top: 1px solid var(--wb-border-soft); }
.planning-graph__canvas { min-height: 0; min-width: 0; overflow: hidden; }
.planning-graph__canvas :deep(.acg-topology) { height: 100%; }
.planning-graph__canvas :deep(.panel-head), .planning-graph__canvas :deep(.graph-toolbar) { display: none; }
.planning-graph__summary { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: center; gap: 3px 12px; padding-top: 7px; padding-bottom: 7px; }
.planning-graph__headline { display: flex; grid-column: 1 / -1; align-items: baseline; gap: 10px; min-width: 0; }
.planning-graph__headline strong { flex: 0 0 auto; color: var(--wb-text); font-size: 12px; }
.planning-graph__headline p { min-width: 0; margin: 0; overflow: hidden; color: var(--wb-text-secondary); line-height: 1.4; text-overflow: ellipsis; white-space: nowrap; }
.planning-graph__summary .planning-graph__artifact-preview { min-width: 0; margin: 0; overflow: hidden; color: var(--wb-text-muted); font-size: 11px; line-height: 18px; text-overflow: ellipsis; white-space: nowrap; }
.planning-graph__artifact-preview span { margin-right: 6px; color: var(--wb-text-secondary); }
.planning-graph__details { justify-self: end; color: var(--wb-accent); font-size: 11px; }
.planning-graph__details summary { cursor: pointer; white-space: nowrap; }
.planning-graph__details summary:focus-visible { outline: 1px solid var(--wb-accent); outline-offset: 2px; }
.planning-graph__details[open] { grid-column: 1 / -1; justify-self: stretch; }
.planning-graph__details-body { padding: 5px 0 0; }
.planning-graph__details-body p { margin: 4px 0 0; color: var(--wb-text-secondary); line-height: 1.45; }
.planning-graph__changes { display: flex; flex-wrap: wrap; gap: 6px 14px; padding: 8px 14px; background: var(--wb-surface-inset); color: var(--wb-text-secondary); font-size: 11px; }
.planning-graph__changes p { width: 100%; margin: 0; }
.planning-graph__task { min-height: 0; min-width: 0; overflow: auto; padding: 14px 16px 18px; background: var(--wb-surface-1); }
.planning-graph__task-label { margin-bottom: 10px; color: var(--wb-text-muted); font-size: 10px; letter-spacing: .04em; }
.planning-graph__task > strong { display: block; color: var(--wb-text); font-size: 13px; line-height: 1.5; }
/* 目标段：内凹阅读井（与 RuntimeInspector 步骤目标同款） */
.planning-graph__objective { margin: 10px 0 0; padding: 11px 14px; border-radius: 10px; color: var(--wb-text-secondary); background: var(--wb-surface-inset); font-size: 12px; line-height: 1.8; text-wrap: pretty; box-shadow: inset 1px 1px 3px color-mix(in srgb, #000 26%, transparent), inset -1px -1px 3px color-mix(in srgb, #fff 3.5%, transparent); }
/* 能力/依赖/验收：标签行 + 能力令牌内凹井 */
.planning-graph__meta { display: grid; gap: 10px; margin-top: 12px; }
.planning-graph__meta-row { display: grid; grid-template-columns: 60px minmax(0, 1fr); gap: 10px; align-items: baseline; }
.planning-graph__meta-row > span:first-child { color: var(--wb-text-muted); font-size: 11px; white-space: nowrap; }
.planning-graph__meta-value { min-width: 0; overflow-wrap: anywhere; color: var(--wb-text-secondary); font-size: 12px; line-height: 1.7; }
.planning-graph__meta-value code { display: inline-block; padding: 1px 9px; margin: 0 6px 4px 0; border-radius: 8px; color: var(--wb-text-secondary); background: var(--wb-surface-inset); font: 11px/1.7 var(--font-mono, monospace); box-shadow: inset 1px 1px 3px color-mix(in srgb, #000 26%, transparent), inset -1px -1px 3px color-mix(in srgb, #fff 3.5%, transparent); }
/* RGraph 执行节点链接：凸起药丸，按压下陷 */
.planning-graph__links { display: flex; flex-direction: column; gap: 8px; align-items: flex-start; margin-top: 14px; color: var(--wb-text-muted); font-size: 11px; }
.planning-graph__links button { max-width: 100%; padding: 4px 12px; border: 0; border-radius: 99px; overflow-wrap: anywhere; color: var(--wb-accent); background: var(--wb-surface-inset); cursor: pointer; font-size: 11.5px; box-shadow: 2px 2px 5px color-mix(in srgb, #000 32%, transparent), -2px -2px 5px color-mix(in srgb, #fff 4.5%, transparent); transition: color 140ms ease, box-shadow 140ms ease; }
.planning-graph__links button:hover { color: var(--wb-text); }
.planning-graph__links button:active { color: var(--wb-accent); box-shadow: inset 2px 2px 5px color-mix(in srgb, #000 30%, transparent), inset -2px -2px 5px color-mix(in srgb, #fff 4%, transparent); }
.planning-graph__links button:focus-visible { outline: 2px solid var(--wb-accent); outline-offset: 2px; }
.planning-graph__empty { margin: auto; padding: 14px; color: var(--wb-text-secondary); }
@media (max-width: 720px) {
  .planning-graph__headline { flex-wrap: wrap; gap: 2px 8px; }
  .planning-graph__summary .planning-graph__artifact-preview { grid-column: 1 / -1; }
  .planning-graph__details { grid-column: 1 / -1; justify-self: start; }
  .planning-graph__details[open] { grid-column: 1 / -1; }
}
</style>

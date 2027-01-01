<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { Message } from '@/stores/chat'
import { roleLabels, plannedDependencies, patrolGraph, patrolSnapshots, replanLabel } from '@/features/chat/patrolTopology'
import AcgTopologyGraph from './agentos/AcgTopologyGraph.vue'
import BrandEmpty from './common/BrandEmpty.vue'

const props = defineProps<{ messages: Pick<Message, 'id' | 'executionSummary' | 'chatExecutionState'>[]; streaming: boolean }>()
const runs = computed(() => patrolSnapshots(props.messages))
const selectedRun = ref('')
const selectedTeam = ref<number>()
const latest = computed(() => runs.value[runs.value.length - 1])
const run = computed(() => runs.value.find(r => r.id === selectedRun.value) ?? latest.value)
const snapshot = computed(() => run.value?.topology)
const labels = computed(() => roleLabels(snapshot.value))
const permissions = { index: '检索索引', snapshot: '读取授权快照', none: '无文件权限', new_report: '写入新报告' }
const dependencies = computed(() => plannedDependencies(snapshot.value))
const admission = computed(() => snapshot.value?.admission)
const modes = { standard: '常规执行', cross: '双路核验', reduced: '预算受限 · 单路统计',
  blocked_domains: '空闲执行域不足', blocked_budget: '实例预算不足' }
const blocked = computed(() => admission.value?.mode.startsWith('blocked_'))
const team = computed(() => {
  const teams = snapshot.value?.teams ?? []
  return teams.find(t => t.team === selectedTeam.value) ?? teams[teams.length - 1]
})
const replan = computed(() => team.value?.replan)
const revision = computed(() => team.value?.revision)
const phases = { checkpoint: '复核完成', waiting: '等待空闲域', single: '单路统计',
  serial: '串行双路核验', parallel: '并行双路核验' }
watch(() => latest.value?.id, () => { selectedRun.value = '' })
watch(() => run.value?.id, () => { selectedTeam.value = undefined })
const live = computed(() => props.streaming && run.value === latest.value && run.value?.status === 'running')
const view = computed(() => run.value && patrolGraph(run.value, team.value, live.value))
const ipc = computed(() => team.value?.edges.find(edge => edge.message_id))
const released = computed(() => team.value?.members.filter(m => m.released).length ?? 0)
const targets = { files: '文件检索', alerts: '告警复核', summary: '告警统计', report: '保存报告' }
const status = computed(() => blocked.value ? '未启动' : live.value ? '实时' : run.value?.status === 'failed' ? '未完成'
  : snapshot.value?.listener?.reaped ? '监听已回收'
  : snapshot.value?.result && run.value?.status === 'completed' ? '团队已回收' : '最后回执')
</script>

<template>
  <section class="guest-team">
    <template v-if="snapshot && view">
      <header>
        <strong :class="{ live }">{{ status }}</strong>
        <span>{{ snapshot.demo === undefined ? 'Guest' : snapshot.demo ? '演示 Guest' : '常驻 Guest' }}</span>
        <span v-if="snapshot.field">{{ snapshot.field }}</span>
        <select v-if="runs.length > 1" v-model="selectedRun" aria-label="选择协作任务">
          <option value="">最新任务</option>
          <option v-for="(item, i) in runs.slice(0, -1)" :key="item.id" :value="item.id">{{ i + 1 }} · {{ item.topology.profile === 'checklist' ? '清单汇总' : item.topology.result ? targets[item.topology.result] : '巡检' }}</option>
        </select>
      </header>
      <div v-if="admission" class="admission" :class="{ limited: blocked || admission.mode === 'reduced' }">
        <strong>{{ snapshot.priority ? '自主重规划' : modes[admission.mode] }}</strong>
        <span v-if="team">团队 {{ team.team }}</span>
        <span v-if="snapshot.priority">{{ snapshot.priority }}</span>
        <dl>
          <div><dt>规划时空闲域</dt><dd>{{ admission.free }} / {{ admission.capacity }}</dd></div>
          <div><dt>峰值所需域</dt><dd>{{ admission.peak }}</dd></div>
          <div><dt>已创建 / 预算</dt><dd>{{ team?.members.length ?? 0 }} / {{ admission.budget }}</dd></div>
        </dl>
        <p v-if="admission.mode === 'reduced'">按允许的预算省略独立计数，保留汇总和其他必需步骤。</p>
        <p v-else-if="admission.mode === 'blocked_budget'">当前预算无法完成必需步骤，未创建团队。</p>
        <p v-else-if="admission.mode === 'blocked_domains'">请等待其他团队释放执行域后再试。</p>
        <p v-else-if="admission.fallback === 'ext_tally' && !team?.retried">汇总异常时可由 ext_tally 接替一次。</p>
        <p v-else-if="admission.fallback && !team?.retried && !snapshot.priority">汇总异常退出时，独立计数可接替一次。</p>
        <div v-if="revision" class="revision">
          <div v-if="replan">
            <b>{{ replanLabel(replan, live) }}</b>
            · 命中 {{ replan.matches }} 条 · 告警 {{ revision.alerts }} 条 · 未知 {{ replan.unknown }} 条
          </div>
          <div>
            <b>{{ phases[revision.phase] }}</b>
            <template v-if="revision.phase !== 'checkpoint'">
              · 决策时空闲域 {{ revision.free }}
              <template v-if="revision.waited && revision.free"> · 曾等待</template>
            </template>
          </div>
          <div v-if="team?.checklist">
            清单文件 · 待办 {{ team.checklist.pending }} · 全部完成 {{ team.checklist.done }} · 未判定 {{ team.checklist.unknown }}
          </div>
          <div v-if="revision.min_alerts">
            <template v-if="!replan">本批告警 {{ revision.alerts }} 条 · </template>门槛 {{ revision.min_alerts }} 条 ·
            <b>{{ revision.skip_writer ? '跳过写入' : '达到写入门槛' }}</b>
          </div>
        </div>
      </div>
      <div v-else-if="snapshot.result && team">
        {{ targets[snapshot.result] }} · 团队 {{ team.team }} · 计划 {{ snapshot.roles?.length }} 个角色
        <strong v-if="snapshot.capabilities?.includes('verify')"> · 双路核验</strong>
      </div>
      <nav v-else-if="team" aria-label="选择巡检团队">
        <button v-for="(t, index) in snapshot.teams" :key="t.team" type="button" :aria-pressed="t === team"
          @click="selectedTeam = t.team">第 {{ index + 1 }} 轮 · 团队 {{ t.team }}<template v-if="t.version"> · v{{ t.version }}</template></button>
      </nav>
      <div v-if="team?.delegation" class="registry">
        <b>分诊协商 · IPC #{{ team.delegation.request }}</b>
        <div>实例 {{ team.delegation.sender }} · {{ { accepted: '已委派独立计数', skipped: '队列为空，保留单路汇总', denied: '预算不足，停止写入' }[team.delegation.decision] }}</div>
      </div>
      <div v-if="team?.queue" class="registry">
        <b>待处理队列 · {{ team.queue.length }} 项</b>
        <div v-for="(item, index) in team.queue" :key="item.file_id">
          {{ index + 1 }}. 文件 #{{ item.file_id }} · {{ item.status === 'alert' ? '告警' : '无法判定' }}
        </div>
      </div>
      <details v-if="dependencies.length" class="registry">
        <summary>已校验依赖图 · {{ admission?.counter_first ? '先独立计数再汇总' : admission?.serial_edge ? '先汇总再核验' : snapshot.roles?.includes('counter') ? '允许并行核验' : '顺序执行' }}</summary>
        <div v-for="edge in dependencies" :key="edge">{{ edge }}</div>
      </details>
      <details v-if="team?.members.some(m => m.program)" class="registry programs">
        <summary>程序注册 · {{ team.members.filter(m => m.registered).length }} / {{ team.members.length }} 个实例已确认</summary>
        <div v-for="m in team.members" :key="m.instance">
          <code>{{ m.program }}</code>
          <span>实例 {{ m.instance }} · 域 {{ m.domain_id }}</span>
          <b>{{ m.registered ? '已注册' : '未确认' }}</b>
        </div>
      </details>
      <details v-if="snapshot.registry?.length" class="registry">
        <summary>Guest 能力表 · {{ snapshot.registry.length }} 种可用</summary>
        <div v-for="spec in snapshot.registry" :key="spec.capability">
          <b>{{ labels[spec.role] }}</b> · {{ permissions[spec.permission] }}
          <span>{{ spec.domains }} 域 · {{ spec.context_pages }} 上下文页</span>
          <code v-if="spec.program">{{ spec.program }}</code>
          <span v-if="spec.flags_v1?.length">仅按分类标记汇总 · {{ spec.flags_v1.join('、') }}</span>
          <code>{{ spec.capability }} ({{ spec.inputs.join(', ') || spec.action }}) → {{ spec.output }}</code>
        </div>
      </details>
      <div v-if="team || snapshot.listener" class="canvas">
        <AcgTopologyGraph :key="view.graph.graphId" workbench stacked overview-on-load
          :title="team ? '协作执行链' : '告警监听'" :blueprint="view.graph" :runtime-phases="view.phases" />
      </div>
      <footer>
        <div v-if="team">
          <span>域已释放 <b>{{ released }} / {{ team.members.length }}</b></span>
          <span v-if="ipc">检索 → {{ labels.audit }} <b>IPC #{{ ipc.message_id }}</b></span>
          <span v-if="team.verified"><b>两路统计一致</b></span>
          <span v-if="team.retried">汇总实例 {{ team.retried }} 异常退出 · {{ team.members.some(m => m.program === 'ext_tally') ? 'ext_tally 接替' : team.delegation ? '等待替代' : team.members.some(m => m.role === 'counter') ? '独立计数接替' : '重试' }}</span>
          <span v-if="team.report">已回读 <b>{{ team.report.name }}</b></span>
        </div>
        <p v-else-if="snapshot.listener">文件 #{{ snapshot.listener.file_id }} · v{{ snapshot.listener.version }} · {{ snapshot.listener.status }} · 暂无团队回执</p>
        <p v-if="team || snapshot.listener">{{ run.legacy ? '旧版回执仅保留了部分连线。' : '' }}箭头表示执行依赖。点击节点查看实例、代次和退出状态。</p>
        <code>Boot {{ snapshot.boot_id }}</code>
      </footer>
    </template>
    <BrandEmpty v-else :size="62" title="等待协作回执" text="在 rCore Guest 中发送「演示：统计 scheduler 文件里有多少条告警」，批准后可查看团队组装过程。" />
  </section>
</template>

<style scoped>
.guest-team { flex:1; min-width:0; overflow:auto; display:flex; flex-direction:column; gap:10px; padding:12px; color:var(--text-secondary); font-size:12px; overflow-wrap:anywhere; container-type:inline-size }
header, nav, footer div { display:flex; align-items:center; flex-wrap:wrap; gap:6px 12px }
strong, b { color:var(--text-primary); font-weight:600 }
.live { color:var(--sem-success, #39b797) }
.admission { padding:10px 12px; border:1px solid var(--border-light); border-radius:8px }
.admission > span { margin-left:12px; color:var(--text-muted) }
.admission.limited strong { color:var(--sem-warning, #d4a24c) }
.revision { margin-top:10px; padding-top:8px; border-top:1px solid var(--border-light); line-height:1.7 }
.revision b { color:var(--text-primary) }
.admission dl { display:grid; grid-template-columns:repeat(3, 1fr); margin:10px 0 0; gap:6px }
.admission dt, .admission p { font-size:11px; color:var(--text-muted) }
.admission dd { font-size:16px; font-variant-numeric:tabular-nums; margin:2px 0 0; color:var(--text-primary) }
.admission p { margin:7px 0 0 }
select, button { background:var(--bg-input); color:inherit; border:1px solid var(--border-light); border-radius:7px; font:inherit; padding:5px 9px; cursor:pointer }
select { margin-left:auto }
button[aria-pressed=true] { color:var(--wb-accent); border-color:color-mix(in srgb, currentColor 42%, transparent); background:color-mix(in srgb, currentColor 9%, transparent) }
.registry { padding:0 8px; flex:none }
.registry summary { cursor:pointer; color:var(--text-primary) }
.registry div { margin-top:8px; line-height:1.6 }
.registry span { margin-left:8px; color:var(--text-muted) }
.registry code { display:block; font-size:11px }
.programs div { display:flex; align-items:center; flex-wrap:wrap; gap:4px 8px }
.programs code { min-width:12ch }
.programs span { margin:0; flex:1 }
.canvas { flex:1 0 370px; min-width:0; overflow:hidden; border-radius:10px; border:1px solid var(--border-light) }
footer { font-size:11px; color:var(--text-muted); line-height:1.65 }
footer div { font-size:12px; color:var(--text-secondary) }
p { margin:5px 0 }
@container (max-width:340px) { .canvas :deep(.meta) { display:none } }
</style>

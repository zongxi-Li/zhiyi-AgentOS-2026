<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { Message } from '@/stores/chat'
import { patrolGraph, patrolSnapshots } from '@/features/chat/patrolTopology'
import AcgTopologyGraph from './agentos/AcgTopologyGraph.vue'
import BrandEmpty from './common/BrandEmpty.vue'

const props = defineProps<{ messages: Pick<Message, 'id' | 'executionSummary' | 'chatExecutionState'>[]; streaming: boolean }>()
const runs = computed(() => patrolSnapshots(props.messages))
const selectedRun = ref('')
const selectedTeam = ref<number>()
const latest = computed(() => runs.value[runs.value.length - 1])
const run = computed(() => runs.value.find(r => r.id === selectedRun.value) ?? latest.value)
const snapshot = computed(() => run.value?.topology)
const team = computed(() => {
  const teams = snapshot.value?.teams ?? []
  return teams.find(t => t.team === selectedTeam.value) ?? teams[teams.length - 1]
})
watch(() => latest.value?.id, () => { selectedRun.value = '' })
watch(() => run.value?.id, () => { selectedTeam.value = undefined })
const live = computed(() => props.streaming && run.value === latest.value && run.value?.status === 'running')
const view = computed(() => run.value && patrolGraph(run.value, team.value, live.value))
const ipc = computed(() => team.value?.edges.find(edge => edge.message_id))
const released = computed(() => team.value?.members.filter(m => m.released).length ?? 0)
const targets = { files: '文件检索', alerts: '告警复核', summary: '告警统计', report: '保存报告' }
const status = computed(() => live.value ? '实时' : run.value?.status === 'failed' ? '未完成'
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
          <option v-for="(item, i) in runs.slice(0, -1)" :key="item.id" :value="item.id">{{ i + 1 }} · {{ item.topology.result ? targets[item.topology.result] : '巡检' }}</option>
        </select>
      </header>
      <div v-if="snapshot.result && team">{{ targets[snapshot.result] }} · 团队 {{ team.team }} · 计划 {{ snapshot.roles?.length }} 个角色</div>
      <nav v-else-if="team" aria-label="选择巡检团队">
        <button v-for="(t, index) in snapshot.teams" :key="t.team" type="button" :aria-pressed="t === team"
          @click="selectedTeam = t.team">第 {{ index + 1 }} 轮 · 团队 {{ t.team }}<template v-if="t.version"> · v{{ t.version }}</template></button>
      </nav>
      <div class="canvas">
        <AcgTopologyGraph :key="view.graph.graphId" workbench stacked overview-on-load
          :title="team ? '协作执行链' : '告警监听'" :blueprint="view.graph" :runtime-phases="view.phases" />
      </div>
      <footer>
        <div v-if="team">
          <span>域已释放 <b>{{ released }} / {{ team.members.length }}</b></span>
          <span v-if="ipc">检索 → 复核 <b>IPC #{{ ipc.message_id }}</b></span>
          <span v-if="team.report">已回读 <b>{{ team.report.name }}</b></span>
        </div>
        <p v-else-if="snapshot.listener">文件 #{{ snapshot.listener.file_id }} · v{{ snapshot.listener.version }} · {{ snapshot.listener.status }} · 暂无团队回执</p>
        <p>{{ run.legacy ? '旧版回执仅保留了部分连线。' : '' }}箭头表示执行依赖。点击节点查看实例、代次和退出状态。</p>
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
select, button { background:var(--bg-input); color:inherit; border:1px solid var(--border-light); border-radius:7px; font:inherit; padding:5px 9px; cursor:pointer }
select { margin-left:auto }
button[aria-pressed=true] { color:var(--wb-accent); border-color:color-mix(in srgb, currentColor 42%, transparent); background:color-mix(in srgb, currentColor 9%, transparent) }
.canvas { flex:1 0 370px; min-width:0; overflow:hidden; border-radius:10px; border:1px solid var(--border-light) }
footer { font-size:11px; color:var(--text-muted); line-height:1.65 }
footer div { font-size:12px; color:var(--text-secondary) }
p { margin:5px 0 }
@container (max-width:340px) { .canvas :deep(.meta) { display:none } }
</style>

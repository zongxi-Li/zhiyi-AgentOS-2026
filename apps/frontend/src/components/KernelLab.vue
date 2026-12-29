<script setup lang="ts">
import KernelLive from './KernelLive.vue'
import KernelAcgP16Panel from './KernelAcgP16Panel.vue'
import { computed, ref, watchEffect } from 'vue'
import { Cpu, Download, Operation, Files, Key, Monitor, DataAnalysis } from '@element-plus/icons-vue'
import BrandEmpty from '@/components/common/BrandEmpty.vue'
import type { Message } from '@/stores/chat'
import { projectKernelTrace, kernelTraceStatus } from '@/features/chat/kernelTrace'
import { archive, median, rows, type Row } from '@/features/chat/kernelLab/archive'
import type { P16Probe } from '@/features/chat/kernelLab/useP16GuestProbe'

const props = defineProps<{
  messages: Pick<Message, 'id' | 'executionSummary'>[]
  p16Probe?: P16Probe
}>()
const emit = defineEmits<{
  navigate: [tab: 'kernel' | 'terminal']
  status: [value: 'connecting' | 'live' | 'paused' | 'offline']
  runProbe: []
}>()
const sections = [
  ['调度中心', Cpu, 'fair', 'agent_fair'],
  ['上下文分支', Files, 'matrix', 'agent_demo snapshot'],
  ['语义订阅', Operation, 'catalog', 'agent_demo incident'],
  ['资源监控', Monitor, 'scale', 'agent_demo scale'],
  ['权限验证', Key, 'snapshot', 'agent_demo snapshot'],
  ['性能实验', DataAnalysis, 'samples', 'agent_demo incident'],
  ['ACG 阻塞', DataAnalysis, 'acg', 'acg_demo probe ka'],
] as const
const index = ref(0)
const live = ref(true)
const current = computed(() => sections[index.value])
const mode = computed(() => current.value[2])
watchEffect(() => {
  if (!live.value || mode.value === 'acg') emit('status', 'paused')
})
const boot = ref(-1)
const size = ref(1024)
const agents = ref(64)
const mask = ref(7)
const switches = ['依赖继承', '路径共享', '持续查询']
const records = computed(() => {
  if (mode.value === 'acg') return []
  return rows(mode.value).filter(r => {
    if (mode.value === 'samples') return +r.mask === mask.value
    if (boot.value >= 0 && +r.boot !== boot.value) return false
    if (mode.value === 'catalog') return +r.files === size.value
    if (mode.value === 'scale') return +r.agents === agents.value
    return true
  })
})
const stat = (field: string, data = records.value) => median(data, field)
const ms = (field: string, data = records.value) => stat(field, data) * 1000 / stat('hz', data)
const cpu = computed(() => ['原调度', '域间等权', '首域双倍'].map((name, i) => {
  const data = records.value.filter(r => i === 0 ? r.case === 'flat' : r.case === 'fair' && +r.weight === i)
  return { name, shares: ['one','eight','ordinary'].map(k => stat(k, data) / 10), jain: stat('weighted_jain', data) }
}))
const baseline = rows('samples').filter(r => r.mask === '0')
const bars = computed<[string, number][]>(() => {
  switch (mode.value) {
    case 'matrix': return [['分支创建后', stat('initial')], ['各写一页后', stat('written')]]
    case 'catalog': return [['索引查询合计', ms('indexed_ticks')], ['持续查询合计', ms('live_ticks')], ['索引读取', ms('indexed_read')], ['差量读取', ms('live_read')]]
    case 'scale': return [['事件延迟 P95', stat('p95_ms')], ['事件最大延迟', stat('max_ms')], ['16 次无关写入', stat('noise_ms')]]
    case 'samples': return [['基线回复', ms('reply_ticks', baseline)], ['选中配置回复', ms('reply_ticks')], ['基线查询', ms('query_ticks', baseline)], ['选中配置查询', ms('query_ticks')]]
    default: return []
  }
})
const max = computed(() => Math.max(1, ...bars.value.map(b => b[1])))
const lanes = ['process', 'context', 'file', 'bridge', 'capability', 'all']
const session = computed(() => projectKernelTrace(props.messages).filter(e => index.value === 5 || e.lane === lanes[index.value]))
const checks = rows('regression')
const command = computed(() => current.value[3])
function download(key: keyof typeof archive) {
  const a = document.createElement('a')
  a.href = URL.createObjectURL(new Blob([archive[key]], { type: 'text/csv;charset=utf-8' }))
  a.download = 'rcore-' + key + '.csv'
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 1000)
}
</script>

<template>
  <section class="lab">
    <div class="toolbar">
      <div v-if="mode !== 'acg'" class="sources" role="group" aria-label="数据源">
        <button :aria-pressed="live" @click="live = true">实时内核</button>
        <button :aria-pressed="!live" @click="live = false">实验档案</button>
      </div>
      <small v-else>P16 · 实验档案与实时探针</small>
      <small class="target">rCore · RV64</small>
      <nav aria-label="实验模块">
        <button v-for="([title, icon], i) in sections" :key="title" :aria-pressed="index === i" @click="index = i">
          <component :is="icon" />{{ title }}
        </button>
      </nav>
    </div>
    <KernelLive v-if="live && mode !== 'acg'" :mode="mode" @status="$emit('status', $event)" />
    <KernelAcgP16Panel v-else-if="mode === 'acg'" :probe="p16Probe || { state: 'idle' }" @run-probe="$emit('runProbe')" />
    <article v-else>
      <header><b>{{ current[0] }}</b><small>QEMU 历史实测 · 9d165ea</small></header>
      <label v-if="mode !== 'samples'">采样范围
        <select v-model.number="boot"><option :value="-1">3 次启动中位数</option><option v-for="n in 3" :key="n" :value="n-1">第 {{ n }} 次启动</option></select>
      </label>
      <template v-if="mode === 'fair'">
        <p>三组竞争下的 CPU 份额 · 每轮 400 ms</p>
        <div class="legend"><span>单成员域</span><span>八成员域</span><span>普通组</span></div>
        <div v-for="row in cpu" :key="row.name" class="metric">
          <header>{{ row.name }}<small>Jain {{ row.jain.toFixed(4) }}</small></header>
          <div class="stack"><span v-for="(share,i) in row.shares" :key="i" :style="{width: share+'%'}"></span></div>
          <div class="values"><span v-for="(share,i) in row.shares" :key="i">{{ share.toFixed(1) }}%</span></div>
        </div>
      </template>
      <template v-if="mode === 'matrix'">
        <p>父进程与四个分支 · 每个 Path 8 页</p>
        <div class="pages" aria-label="写后页框示意"><i v-for="i in stat('written')" :key="i" :class="{ private: i > stat('initial') }"></i></div>
        <p>蓝色为初始页框，绿色为新增页框。仅展示数量，未采集物理地址。</p>
      </template>
      <template v-if="mode === 'catalog'">
        <label>目录文件数<select v-model.number="size"><option v-for="n in [64,256,512,1024]" :key="n">{{ n }}</option></select></label>
        <p>type=log 且 tag=hot · 每种方式 64 次更新。含写入的总耗时可能出现秒级尖峰。</p>
      </template>
      <template v-if="mode === 'scale'">
        <label>并发观察者<select v-model.number="agents"><option v-for="n in [1,4,8,16,32,64]" :key="n">{{ n }}</option></select></label>
        <p>{{ stat('queries') }} 个同条件订阅 · 共享一份查询计划。延迟包含调度和唤醒时间。</p>
      </template>
      <template v-if="mode === 'snapshot'">
        <p>只读快照授权 · 每轮注入 {{ stat('failures_injected') }} 次分配失败</p>
        <div v-for="r in checks.filter(r => ['snapshot','lease','capability'].includes(r.mode))" :key="r.mode" class="metric">
          <header>{{ r.mode }} · {{ r.repeats }} 轮回归 <em>{{ r.passed === 'True' ? '通过' : '失败' }}</em></header>
        </div>
        <p>回归覆盖跨域挂载、租约到期和主动撤销。当前授权清单尚未由 Bridge 提供。</p>
        <button @click="download('regression')">导出全部回归记录</button>
      </template>
      <template v-if="mode === 'samples'">
        <p>第一阶段消融实验 · 选择已测配置与全关闭基线对比。每组 2 次启动、10 轮样本。</p>
        <div class="toggles"><button v-for="(name,i) in switches" :key="name" :aria-pressed="!!(mask & (1 << i))" @click="mask ^= 1 << i">{{ name }} {{ mask & (1 << i) ? '开' : '关' }}</button></div>
        <p>写后 {{ stat('written') }} 帧 · 额外完整查询 {{ stat('full') }} 次</p>
      </template>
      <div v-for="[name,value] in bars" :key="name" class="metric">
        <header>{{ name }}<b>{{ mode === 'matrix' ? value + ' 帧' : value.toFixed(3) + ' ms' }}</b></header>
        <div class="track"><i :style="{width: 100*value/max+'%'}"></i></div>
      </div>
      <details :key="mode"><summary>查看样本 · {{ records.length }} 条</summary>
        <div v-for="(r,i) in records" :key="i" class="sample">
          <div v-for="(v,k) in r" :key="k">{{ k }} · {{ v }}</div>
        </div>
      </details>
      <button class="export" @click="download(mode)"><Download />导出本模块 CSV</button>
    </article>
    <article v-if="mode !== 'acg'">
      <header><b>当前会话 · {{ index === 5 ? '全部' : ['进程','上下文','文件','Bridge','权限'][index] }}记录</b><button @click="$emit('navigate','kernel')">查看轨迹 ↗</button></header>
      <BrandEmpty v-if="!session.length" class="session-empty" :size="36" compact text="本次对话暂无相关 Guest 回执。" />
      <header v-for="e in session.slice(-4)" :key="e.id">{{ e.label }}<small>{{ kernelTraceStatus(e.item).label }}</small></header>
      <p>在已包含测试程序的 Guest 中手动验证</p>
      <header><code>{{ command }}</code><button @click="$emit('navigate','terminal')">打开终端 →</button></header>
    </article>
  </section>
</template>
<style scoped>
.toolbar { display:flex; align-items:center; flex-wrap:wrap; gap:8px; min-width:0; margin-bottom:12px }
.sources { flex:none; display:inline-flex; gap:2px; padding:2px; border:1px solid var(--border-light); border-radius:8px; background:var(--bg-input) }
.sources button { padding:5px 10px; border-color:transparent; background:transparent }
.sources button[aria-pressed=true] { border-color:transparent }
.toolbar nav { flex:1 0 100%; min-width:0; display:flex; flex-wrap:wrap; gap:5px; margin:0 }
.toolbar nav button { flex:1 0 auto; padding:5px 7px; white-space:nowrap }
.target { flex:none; margin-left:auto }
@media (max-width: 560px) { .target { display:none } }
.lab { flex:1; min-width:0; overflow:auto; padding:14px; font-size:12px; color:var(--text-primary); line-height:1.6; font-variant-numeric:tabular-nums; }
header,label,.legend,.values { display:flex; align-items:center; justify-content:space-between; gap:6px; flex-wrap:wrap; }
strong {font-size:15px}
small,p,summary,label { color:var(--text-secondary);font-size:12px }
button,select { display:inline-flex;align-items:center;justify-content:center;gap:5px; padding:6px 8px; border-radius:6px; background:var(--bg-input); border:1px solid var(--border-light); color:inherit;font:inherit;cursor:pointer }
button:hover,button[aria-pressed=true] { color:var(--text-primary); border-color:#6595ee; background:color-mix(in srgb,#6595ee 16%,transparent) }
svg { width:14px;height:14px }
article { padding:14px; margin-top:12px; background:var(--bg-card);border:1px solid var(--border-light);border-radius:10px }
article>header:first-child { margin-bottom:12px }
label+.label,label+label { margin-top:8px }
.metric,details { margin:14px 0 }
.stack,.track,.pages,.toggles { display:flex;gap:2px;margin:6px 0;border-radius:4px;overflow:hidden }
.stack { height:12px }
.track {height:6px;background:var(--border-light)}
.stack span,.track i,.pages i,.legend span::before {background:#6799ef}
.legend span::before { content:'';display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:4px }
.stack span:nth-child(2),.legend span:nth-child(2)::before,.pages .private {background:#3cbeaa}
.stack span:nth-child(3),.legend span:nth-child(3)::before {background:#cb97f4}
.pages i {flex:1;height:26px;border-radius:3px}
.toggles {gap:5px;flex-wrap:wrap}
summary { cursor:pointer }
.sample,code { overflow-wrap:anywhere; font:11px/1.7 monospace;user-select:text }
.sample { padding:8px 0;border-bottom:1px solid var(--border-light) }
.session-empty { padding: 12px 8px; }
.export {width:100%}
em {font-style:normal;color:#39ad99}
</style>

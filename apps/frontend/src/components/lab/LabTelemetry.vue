<script setup lang="ts">
import { computed, shallowRef, watch } from 'vue'
import { decodeTelemetry, intervalStats, type Frame } from './liveTelemetry'

const props = defineProps<{ sample: object; stale: boolean }>()
const current = shallowRef<Frame>()
type Interval = NonNullable<ReturnType<typeof intervalStats>>
const history = shallowRef<Interval[]>([])
watch(() => [props.sample, props.stale], (_, previous) => {
  if (props.stale) {
    history.value = []
    return
  }
  const next = decodeTelemetry(props.sample)
  const point = !previous?.[1] && current.value && next && intervalStats(current.value, next)
  history.value = point ? [...history.value.slice(-29), point] : []
  current.value = next
}, { immediate: true })
const recent = computed(() => history.value[history.value.length - 1])
const colors = ['#74a5ff', '#36bda9', '#d5a1ff', '#edb95f', '#f38791', '#71d5eb', '#b4d765', '#8390a4']
const label = (id: number) => id ? '域 ' + id : '普通组'
const layers = computed(() => {
  const points = history.value
  if (!points.length) return []
  const latest = points[points.length - 1]!
  const ids = Array.from(latest.cpu.keys()).sort((a,b) => a - b)
  const heights = points.map(() => 100)
  return ids.map((id, index) => {
    const bottom = heights.slice()
    const coords = (ys: number[]) => ys.map((y, j) => [j * 300 / Math.max(1, ys.length - 1), y].join(','))
    points.forEach((p,j) => { heights[j] = Math.max(0, heights[j]! - (p.cpu.get(id) ?? 0)) })
    const top = coords(heights)
    return { id, name: label(id), color: colors[index], value: latest.cpu.get(id)!,
      fill: [...top, ...coords(bottom).reverse()].join(' '), line: top.join(' ') }
  })
})
const fmt = (n: number) => n.toLocaleString('zh-CN')
const counters = computed(() => {
  const f = current.value!
  return [['优先级继承', f.boosts], ['写时复制分离', f.splits], ['签发能力', f.grants],
    ['显式撤销', f.revokes], ['事件唤醒', f.wakes], ['其中心跳唤醒', f.beats]] as const
})
</script>

<template>
  <div v-if="current" class="telemetry">
    <header><strong>全机 Agent</strong><span>{{ current.agents }} 个进程 · {{ stale ? '上次采样' : '当前快照' }}</span></header>
    <div class="states">
      <span>运行中<b>{{ current.running }}</b></span>
      <span>就绪<b>{{ current.ready }}</b></span>
      <span>阻塞<b>{{ current.blocked }}</b></span>
    </div>
    <small>按 Agent 线程计数，包含执行采样的 Bridge。</small>

    <header><strong>执行域 CPU 分布</strong><span>最近 {{ history.length }} 个区间</span></header>
    <div class="graph">
      <div v-if="history.length > 1" class="chart">
        <div class="axis"><span>100%</span><span>50%</span><span>0%</span></div>
        <svg viewBox="0 0 300 100" preserveAspectRatio="none" role="img" aria-label="各执行域 CPU 占比堆叠图">
          <path d="M0 0H300 M0 50H300 M0 100H300" stroke="currentColor" opacity=".28" stroke-dasharray="3 3"/>
          <g v-for="l in layers" :key="l.id">
            <polygon :points="l.fill" :fill="l.color" fill-opacity=".58" />
            <polyline :points="l.line" fill="none" :stroke="l.color" stroke-width="1.5" vector-effect="non-scaling-stroke" />
          </g>
        </svg>
      </div>
      <small v-else>{{ stale ? '采样中断' : '采集两个区间后绘制趋势' }}</small>
      <div class="legend">
        <span v-for="l in layers" :key="l.id"><i :style="{ background: l.color }" />{{ l.name }} <b>{{ l.value.toFixed(2) }}%</b></span>
      </div>
    </div>
    <small>独立计时，嵌套域不重复累加。展示普通组和最近调度的 7 个域，含已退出域。空白含未计入的时间。</small>

    <header><strong>IPC 消息流向</strong><span>{{ fmt(current.messages) }} 条 · {{ recent ? recent.rate.toFixed(1) : '—' }} 条/秒</span></header>
    <div class="graph" aria-label="最近的域间消息">
      <div v-for="e in current.edges" :key="e.from + '-' + e.to" class="flow">
        <b>域 {{ e.from }}</b><span>{{ fmt(e.count) }} 条</span><b>域 {{ e.to }}</b>
      </div>
      <small v-if="!current.edges.length">本次启动尚无成功入队的 IPC 消息</small>
    </div>
    <small>左发右收。保留最近 6 个方向，移出后重新计数。总量按本次启动累计，速率按采样间隔计算。</small>

    <header><strong>上下文共享</strong><span>节省 {{ fmt(current.saved * 4) }} KiB</span></header>
    <div class="meter"><i :style="{ width: (current.pages ? current.shared / current.pages * 100 : 0) + '%' }" /></div>
    <small>共享映射 {{ current.shared }} / {{ current.pages }} 页 · {{ current.pages ? (current.shared * 100 / current.pages).toFixed(1) + '%' : '—' }}。节省量按进程路径映射去重，每帧 4 KiB。</small>
    <header><strong>内核事件</strong><span>本次启动累计</span></header>
    <div class="counts"><span v-for="[name, n] in counters" :key="name">{{ name }}<b>{{ fmt(n) }}</b></span></div>
  </div>
</template>

<style scoped>
.telemetry { display:grid; grid-template-columns:minmax(0,1fr); min-width:0; gap:8px; font-variant-numeric: tabular-nums }
header,.legend,.counts span { display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:6px }
header { margin-top:8px }
strong { font-size:13px }
header span,small,.axis { font-size:11px; color:var(--lab-muted); line-height:1.6 }
.states,.counts { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:7px }
.states span,.counts span,.graph { padding:10px; border:1px solid var(--lab-border); background:var(--lab-tray); border-radius:9px; overflow-wrap:anywhere }
.states b { display:block; font-size:19px; color:var(--lab-teal) }
.states span:nth-child(2) b { color:var(--lab-accent) }
.states span:nth-child(3) b { color:var(--lab-amber) }
.counts { grid-template-columns:repeat(2,minmax(0,1fr)) }
.counts span { color:var(--lab-muted); font-size:11px }
.counts b { color:var(--text-primary); font-size:13px }
.chart { display:flex; height:120px; gap:7px; margin:4px 0 12px }
.axis { display:flex; flex-direction:column; justify-content:space-between; text-align:right }
svg { flex:1; min-width:0; margin:8px 0; overflow:visible }
.legend { justify-content:flex-start; gap:5px 14px; font-size:11px }
.legend i { display:inline-block; width:8px; height:8px; border-radius:2px; margin-right:5px }
.flow { display:grid; grid-template-columns:1fr minmax(68px,1.6fr) 1fr; align-items:center; text-align:center; gap:8px }
.flow + .flow { margin-top:8px }
.flow b { padding:4px; border-radius:5px; color:var(--lab-accent); background:color-mix(in srgb,var(--lab-accent) 10%,transparent) }
.flow b:last-child { color:var(--lab-teal); background:color-mix(in srgb,var(--lab-teal) 10%,transparent) }
.flow span { position:relative; border-bottom:1px solid var(--lab-teal); font-size:11px; padding-bottom:2px }
.flow span::after { content:''; position:absolute; right:0; bottom:-4px; border:4px solid transparent; border-left:6px solid var(--lab-teal); border-right:0 }
.meter { height:7px; border-radius:6px; overflow:hidden; background:var(--lab-track) }
.meter i { display:block; height:100%; background:var(--lab-teal) }
@container (max-width:320px) { .counts { grid-template-columns:1fr } .states span { padding:5px } }
</style>

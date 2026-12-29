<!--
  「实时内核」页的呈现层：指标卡 + 迷你趋势、CPU 面积图、域结构示意、权重弧与心跳标尺。
  采样、轮询与调参逻辑仍由 KernelLive.vue 持有，这里只接收读数与事件。
-->
<template>
  <section class="lab-live">
    <header class="lab-live__head">
      <strong class="lab-live__status" :class="{ online }">{{ statusText }}</strong>
      <select :value="interval" aria-label="刷新间隔" @change="onInterval">
        <option :value="0">手动</option>
        <option v-for="n in [1, 2, 5, 10]" :key="n" :value="n">{{ n }} 秒</option>
      </select>
      <button type="button" :disabled="loading" @click="emit('refresh')">{{ loading ? '读取中' : error ? '重连' : '刷新' }}</button>
    </header>

    <p v-if="error" class="lab-live__alert" role="alert">{{ error }}</p>

    <template v-if="sample">
      <p class="lab-live__meta">{{ error ? '上次成功' : '采样时间' }} {{ updated }} · PID {{ pid }} · 域 {{ domainId }} / 代次 {{ generation }}</p>

      <div class="lab-section" aria-label="实时指标">
        <div class="lab-section__head">
          <span class="lab-section__title">实时指标</span>
          <span class="lab-section__meta">{{ modeLabel }}</span>
        </div>
        <div class="lab-kpis">
          <div v-for="tile in tiles" :key="tile.label" class="lab-kpi" :class="`is-${tile.tone}`">
            <div class="lab-kpi__head">
              <span>{{ tile.label }}</span>
              <em v-if="tile.delta">{{ tile.delta }}</em>
            </div>
            <strong class="lab-kpi__value">{{ tile.value }}<small v-if="tile.unit">{{ tile.unit }}</small></strong>
            <LabSparkline v-if="tile.series.length > 1" :values="tile.series" :tone="tile.tone" />
          </div>
        </div>
      </div>

      <div class="lab-section" aria-label="调度组 CPU 占比">
        <div class="lab-section__head">
          <span class="lab-section__title">调度组 CPU 占比</span>
          <span class="lab-section__meta">
            <b>{{ latestCpu }}</b>
            <template v-if="cpuStats"> · 均值 {{ cpuStats.average }} · 最低 {{ cpuStats.min }}</template>
          </span>
        </div>
        <div class="lab-tray lab-tray--dots">
          <LabAreaChart v-if="history.length" :values="history" label="调度组 CPU 占比" />
          <BrandEmpty v-else class="lab-empty" :size="32" compact text="等待下一帧" />
        </div>
        <p class="lab-hint">单核 · 按 Guest 时钟差计算，含采样开销。组内包含嵌套域。</p>
      </div>

      <LabTelemetry v-if="Array.isArray(source.telemetry_v1)" :sample="sample" :stale="!!error" />
      <div v-else class="lab-section" aria-label="域结构示意">
        <div class="lab-section__head">
          <span class="lab-section__title">域结构示意</span>
          <span class="lab-section__meta">示意</span>
        </div>
        <div class="lab-tray"><LabTopology :sample="sample" /></div>
        <p class="lab-hint">节点上为当前计数，不代表真实依赖边。</p>
      </div>

      <fieldset class="lab-knob" :disabled="loading || !!error">
        <legend>Bridge 调度组权重 · 当前 {{ currentWeight }}</legend>
        <div class="lab-knob__body">
          <LabArcGauge :value="weight" />
          <div class="lab-knob__control">
            <input type="range" min="1" max="16" :value="weight" :disabled="!fair" aria-label="调度权重" @input="onWeight" />
            <div class="lab-knob__row">
              <output>{{ weight }}</output>
              <button type="button" :disabled="!fair || weight === currentWeight" @click="emit('tune', 'weight')">应用权重</button>
            </div>
          </div>
        </div>
        <small v-if="!fair">当前内核未启用域公平调度</small>
      </fieldset>

      <fieldset class="lab-knob" :disabled="loading || !!error">
        <legend>Bridge 进程心跳 · 当前 {{ currentHeartbeat ? `${currentHeartbeat} ms` : '关闭' }}</legend>
        <LabRuler :value="heartbeat" />
        <div class="lab-knob__row">
          <input type="number" min="0" max="60000" :value="heartbeat" aria-label="心跳间隔" @input="onHeartbeat" />
          <span class="lab-knob__unit">ms</span>
          <button type="button" :disabled="!validHeartbeat || heartbeat === currentHeartbeat" @click="emit('tune', 'heartbeat_ms')">应用心跳</button>
        </div>
        <small>10–60000 ms，输入 0 关闭。设置在当前启动周期内生效。</small>
      </fieldset>

      <p v-if="notice" class="lab-live__notice" role="status">{{ notice }}</p>
      <small class="lab-live__boot">Boot {{ bootId }} · {{ uptime }} s</small>
    </template>
    <div v-else-if="!error" class="lab-live__state">
      <BrandLoader v-if="loading" :size="44" compact title="正在读取内核实时采样…" />
      <BrandEmpty v-else :size="64" compact text="等待下一帧" />
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import BrandEmpty from '@/components/common/BrandEmpty.vue'
import BrandLoader from '@/components/common/BrandLoader.vue'
import LabArcGauge from '@/components/lab/LabArcGauge.vue'
import LabAreaChart from '@/components/lab/LabAreaChart.vue'
import LabRuler from '@/components/lab/LabRuler.vue'
import LabSparkline from '@/components/lab/LabSparkline.vue'
import LabTopology from '@/components/lab/LabTopology.vue'
import LabTelemetry from './LabTelemetry.vue'

type SampleRecord = Record<string, number | string>
type Tone = 'accent' | 'teal' | 'violet' | 'amber'

const props = defineProps<{
  mode: string
  sample?: object
  /** 每个采样区间的调度组 CPU 占比（0–100）。 */
  history: number[]
  error: string
  loading: boolean
  notice: string
  updated: string
  interval: number
  weight: number
  heartbeat: number
}>()

const emit = defineEmits<{
  (e: 'refresh'): void
  (e: 'tune', parameter: 'weight' | 'heartbeat_ms'): void
  (e: 'update:interval', value: number): void
  (e: 'update:weight', value: number): void
  (e: 'update:heartbeat', value: number): void
}>()

const MODE_LABELS: Record<string, string> = {
  fair: '调度中心',
  matrix: '上下文分支',
  catalog: '语义订阅',
  snapshot: '权限验证',
  scale: '资源监控',
  samples: '性能实验'
}

interface TileSpec {
  label: string
  field: string
  unit?: string
  tone: Tone
  /** counter：迷你趋势画每个采样区间的增量；gauge：只显示与上一帧的差。 */
  kind: 'counter' | 'gauge'
}

const TILE_SPECS: Record<string, TileSpec[]> = {
  fair: [
    { label: '组调度次数', field: 'dispatches', tone: 'accent', kind: 'counter' },
    { label: '组交接次数', field: 'handoffs', tone: 'violet', kind: 'counter' },
    { label: '组 CPU 时间', field: 'cpu_ms', unit: 'ms', tone: 'teal', kind: 'counter' },
    { label: '域成员', field: 'members', tone: 'amber', kind: 'gauge' }
  ],
  matrix: [
    { label: '域内路径帧', field: 'frames', tone: 'accent', kind: 'counter' },
    { label: '本进程共享页', field: 'shared', tone: 'teal', kind: 'counter' },
    { label: '本进程路径页', field: 'pages', tone: 'violet', kind: 'counter' },
    { label: '路径节点', field: 'nodes', tone: 'amber', kind: 'counter' },
    { label: '路径版本', field: 'version', tone: 'accent', kind: 'gauge' },
    { label: '域内快照', field: 'snapshots', tone: 'teal', kind: 'counter' }
  ],
  catalog: [
    { label: '域内订阅', field: 'queries', tone: 'accent', kind: 'counter' },
    { label: '共享计划总数', field: 'plans', tone: 'teal', kind: 'counter' },
    { label: '复用次数', field: 'reuse', tone: 'violet', kind: 'counter' },
    { label: '进程唤醒', field: 'wakeups', tone: 'amber', kind: 'counter' }
  ],
  snapshot: [
    { label: '进程有效租约', field: 'grants', tone: 'accent', kind: 'counter' },
    { label: '域内快照', field: 'snapshots', tone: 'teal', kind: 'counter' },
    { label: '域代次', field: 'generation', tone: 'violet', kind: 'gauge' },
    { label: '域成员', field: 'members', tone: 'amber', kind: 'gauge' }
  ],
  scale: [
    { label: '域成员', field: 'members', tone: 'amber', kind: 'gauge' },
    { label: '域内路径帧', field: 'frames', tone: 'accent', kind: 'counter' },
    { label: '进程唤醒', field: 'wakeups', tone: 'teal', kind: 'counter' },
    { label: '累计等待', field: 'wait_ms', unit: 'ms', tone: 'violet', kind: 'counter' }
  ]
}

const number = (source: SampleRecord | undefined, field: string): number => {
  const value = source?.[field]
  return typeof value === 'number' && Number.isFinite(value) ? value : 0
}

const source = computed(() => (props.sample ?? {}) as SampleRecord)
const pid = computed(() => number(source.value, 'pid'))
const domainId = computed(() => number(source.value, 'domain_id'))
const generation = computed(() => number(source.value, 'generation'))
const fair = computed(() => number(source.value, 'fair') === 1)
const currentWeight = computed(() => number(source.value, 'weight'))
const currentHeartbeat = computed(() => number(source.value, 'heartbeat_ms'))
const bootId = computed(() => String(source.value.boot_id ?? ''))
const uptime = computed(() => (number(source.value, 'uptime_ms') / 1000).toFixed(1))
const modeLabel = computed(() => MODE_LABELS[props.mode] ?? '')

const online = computed(() => Boolean(props.sample) && !props.error && props.interval > 0)
const statusText = computed(() => (props.error ? '采样中断' : !props.sample ? '正在连接' : props.interval ? '实时采样' : '已暂停'))
const validHeartbeat = computed(() => Number.isInteger(props.heartbeat)
  && (props.heartbeat === 0 || (props.heartbeat >= 10 && props.heartbeat <= 60000)))

// 最近的原始读数：用于迷你趋势与「较上一帧」增量；换域、换代次或重启后清空。
const ring = ref<SampleRecord[]>([])
const identity = (value: SampleRecord): string => `${value.boot_id}:${value.domain_id}:${value.generation}`
watch(() => props.sample, sample => {
  if (!sample) {
    ring.value = []
    return
  }
  const next = sample as SampleRecord
  const last = ring.value[ring.value.length - 1]
  if (!last || identity(last) !== identity(next) || number(next, 'uptime_ms') < number(last, 'uptime_ms')) {
    ring.value = [next]
    return
  }
  ring.value = [...ring.value.slice(-29), next]
}, { immediate: true })

const read = (value: SampleRecord, spec: TileSpec): number => {
  if (spec.field === 'reuse') return Math.max(0, number(value, 'queries') - number(value, 'plans'))
  if (spec.field === 'cpu_ms') return (number(value, 'ticks') * 1000) / Math.max(1, number(value, 'hz'))
  return number(value, spec.field)
}

const format = (value: number): string =>
  (Number.isInteger(value) ? value.toLocaleString('zh-CN') : value.toFixed(1))

const tiles = computed(() => {
  const specs = TILE_SPECS[props.mode] ?? TILE_SPECS.fair!
  const samples = ring.value
  const previous = samples[samples.length - 2]
  const latest = samples[samples.length - 1]
  return specs.map(spec => {
    const current = props.sample ? read(source.value, spec) : 0
    const delta = previous && latest ? read(latest, spec) - read(previous, spec) : null
    const series = spec.kind === 'counter'
      ? samples.slice(1).map((value, index) => Math.max(0, read(value, spec) - read(samples[index]!, spec)))
      : []
    return {
      label: spec.label,
      tone: spec.tone,
      unit: spec.unit ?? '',
      value: format(current),
      delta: delta === null || (spec.kind === 'gauge' && delta === 0) ? '' : `${delta > 0 ? '+' : ''}${format(delta)}`,
      series
    }
  })
})

const latestCpu = computed(() => (props.history.length
  ? `${props.history[props.history.length - 1]!.toFixed(2)}%`
  : '等待下一帧'))

const cpuStats = computed(() => {
  if (!props.history.length) return null
  const total = props.history.reduce((sum, value) => sum + value, 0)
  return {
    average: `${(total / props.history.length).toFixed(1)}%`,
    min: `${Math.min(...props.history).toFixed(1)}%`
  }
})

const onInterval = (event: Event) => emit('update:interval', Number((event.target as HTMLSelectElement).value))
const onWeight = (event: Event) => emit('update:weight', Number((event.target as HTMLInputElement).value))
const onHeartbeat = (event: Event) => emit('update:heartbeat', Number((event.target as HTMLInputElement).value))
</script>

<style scoped>
.lab-live {
  --lab-accent: #6799ef;
  --lab-teal: #3cbeaa;
  --lab-violet: #cb97f4;
  --lab-amber: #e0ac4a;
  --lab-tray: color-mix(in srgb, var(--bg-input) 45%, var(--bg-card));
  --lab-border: color-mix(in srgb, var(--border-light) 72%, transparent);
  --lab-line: color-mix(in srgb, var(--border-light) 48%, transparent);
  --lab-track: color-mix(in srgb, var(--border-light) 46%, transparent);
  --lab-muted: var(--text-muted);
  --lab-faint: color-mix(in srgb, var(--text-muted) 70%, transparent);
  container-type: inline-size;
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 14px;
  min-width: 0;
  font-size: 12px;
  line-height: 1.6;
  color: var(--text-primary);
  font-variant-numeric: tabular-nums;
}

.lab-live__head {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.lab-live__head > :first-child { margin-right: auto; }

.lab-live__status {
  display: inline-flex;
  align-items: center;
  font-size: 13px;
  font-weight: 600;
}

.lab-live__status::before {
  content: '';
  width: 7px;
  height: 7px;
  margin-right: 6px;
  border-radius: 50%;
  background: var(--lab-faint);
}

.lab-live__status.online::before { background: var(--lab-teal); }

.lab-live select,
.lab-live button,
.lab-live input[type='number'] {
  padding: 3px 9px;
  border: 1px solid var(--lab-border);
  border-radius: 6px;
  background: transparent;
  color: inherit;
  font: inherit;
}

.lab-live select,
.lab-live button { cursor: pointer; }
.lab-live button:enabled:hover,
.lab-live select:hover { border-color: var(--lab-accent); }
.lab-live button:disabled { opacity: 0.5; cursor: default; }

.lab-live__meta,
.lab-hint,
.lab-empty,
.lab-live__boot { margin: 0; font-size: 10px; line-height: 1.6; color: var(--lab-faint); overflow-wrap: anywhere; }

.lab-live__meta { font-size: 11px; color: var(--lab-muted); }
.lab-live__alert { margin: 0; font-size: 11.5px; color: var(--danger, #f48771); }
.lab-live__notice { margin: 0; font-size: 11.5px; color: var(--lab-teal); }
.lab-empty { padding: 14px 0; text-align: center; }
.lab-live__state { display: grid; place-content: center; padding: 32px 0; }

.lab-section { display: grid; gap: 6px; min-width: 0; }

.lab-section__head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  min-height: 18px;
}

.lab-section__title { font-size: 11.5px; color: var(--lab-muted); letter-spacing: 0.02em; }

.lab-section__meta {
  font-size: 10.5px;
  color: var(--lab-faint);
  white-space: nowrap;
}

.lab-section__meta b { font-weight: 500; color: var(--text-primary); }

.lab-tray {
  box-sizing: border-box;
  min-width: 0;
  padding: 8px 10px;
  border-radius: 8px;
  background-color: var(--lab-tray);
  border: 1px solid var(--lab-line);
}

.lab-tray--dots {
  background-image: radial-gradient(circle, color-mix(in srgb, var(--text-muted) 24%, transparent) 1px, transparent 1.2px);
  background-size: 6px 6px;
  background-position: 1px 1px;
}

/* —— 指标卡：数值 + 较上一帧增量 + 迷你趋势 —— */
.lab-kpis {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}

.lab-kpi {
  display: grid;
  gap: 3px;
  min-width: 0;
  padding: 8px 10px 9px;
  border-radius: 8px;
  background: color-mix(in srgb, var(--lab-tone, var(--lab-accent)) 8%, var(--lab-tray));
  border: 1px solid color-mix(in srgb, var(--lab-tone, var(--lab-accent)) 22%, var(--lab-border));
}

.lab-kpi.is-teal { --lab-tone: var(--lab-teal); }
.lab-kpi.is-violet { --lab-tone: var(--lab-violet); }
.lab-kpi.is-amber { --lab-tone: var(--lab-amber); }

.lab-kpi__head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 6px;
  font-size: 10.5px;
  color: var(--lab-muted);
}

.lab-kpi__head span { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

.lab-kpi__head em {
  flex: none;
  font-style: normal;
  font-size: 10px;
  color: var(--lab-tone, var(--lab-accent));
}

.lab-kpi__value {
  font-size: 19px;
  font-weight: 500;
  line-height: 1.25;
  letter-spacing: -0.02em;
  overflow-wrap: anywhere;
}

.lab-kpi__value small { margin-left: 3px; font-size: 10px; font-weight: 400; color: var(--lab-faint); }

/* —— 调参：权重弧 / 心跳标尺 —— */
.lab-knob {
  display: grid;
  gap: 8px;
  min-width: 0;
  margin: 0;
  padding: 4px 10px 10px;
  border: 1px solid var(--lab-line);
  border-radius: 8px;
  background: var(--lab-tray);
}

.lab-knob:disabled { opacity: 0.6; }

.lab-knob legend { padding: 0 6px; font-size: 11.5px; color: var(--lab-muted); }

.lab-knob small { font-size: 10px; color: var(--lab-faint); }

.lab-knob__body { display: flex; align-items: center; gap: 14px; min-width: 0; }
.lab-knob__control { display: grid; gap: 6px; flex: 1; min-width: 0; }
.lab-knob__row { display: flex; align-items: center; gap: 8px; min-width: 0; }

.lab-knob__row output { min-width: 26px; font-size: 13px; font-weight: 500; text-align: right; }
.lab-knob__row button { margin-left: auto; }
.lab-knob__unit { font-size: 10.5px; color: var(--lab-faint); }

.lab-knob input[type='range'] { flex: 1; min-width: 0; accent-color: var(--lab-accent); }
.lab-knob input[type='number'] { width: 96px; min-width: 0; }

@container (max-width: 280px) {
  .lab-kpis { grid-template-columns: minmax(0, 1fr); }
}

@media (prefers-reduced-motion: reduce) {
  .lab-kpi,
  .lab-knob { transition: none; }
}
</style>

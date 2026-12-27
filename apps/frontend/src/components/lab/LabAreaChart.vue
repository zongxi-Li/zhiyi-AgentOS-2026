<template>
  <svg class="lab-area" :viewBox="`0 0 ${W} ${H}`" role="img" :aria-label="ariaLabel">
    <g class="lab-area__grid">
      <template v-for="tick in ticks" :key="tick">
        <line :x1="PAD_L" :x2="W - PAD_R" :y1="y(tick)" :y2="y(tick)" />
        <text :x="PAD_L - 5" :y="y(tick) + 3" text-anchor="end">{{ tick }}</text>
      </template>
    </g>
    <polygon class="lab-area__fill" :points="area" />
    <polyline class="lab-area__line" :points="line" />
    <line class="lab-area__lead" :x1="last.x" :x2="W - PAD_R" :y1="last.y" :y2="last.y" />
    <circle class="lab-area__dot" :cx="last.x" :cy="last.y" r="2.6" />
    <g class="lab-area__hits">
      <rect
        v-for="(value, index) in values"
        :key="index"
        :x="hitX(index)"
        :y="PAD_T"
        :width="hitWidth"
        :height="H - PAD_T - PAD_B"
      ><title>{{ label }} · 第 {{ index + 1 }} 个区间 · {{ value.toFixed(2) }}%</title></rect>
    </g>
  </svg>
</template>

<script setup lang="ts">
import { computed } from 'vue'

const props = withDefaults(defineProps<{
  /** 每个采样区间的占比（0–100）。 */
  values: readonly number[]
  max?: number
  label?: string
}>(), { max: 100, label: '占比' })

const W = 320
const H = 84
const PAD_L = 24
const PAD_R = 6
const PAD_T = 6
const PAD_B = 6

const ticks = computed(() => [0, props.max / 2, props.max].map(tick => Math.round(tick)))

const y = (value: number): number => {
  const ratio = Math.max(0, Math.min(1, value / (props.max || 1)))
  return PAD_T + (H - PAD_T - PAD_B) * (1 - ratio)
}

const x = (index: number): number => {
  const count = props.values.length
  if (count <= 1) return PAD_L + (W - PAD_L - PAD_R) / 2
  return PAD_L + (index / (count - 1)) * (W - PAD_L - PAD_R)
}

const points = computed(() => props.values.map((value, index) => ({ x: x(index), y: y(value) })))
const line = computed(() => points.value.map(point => `${point.x.toFixed(1)},${point.y.toFixed(1)}`).join(' '))
const area = computed(() => {
  if (!points.value.length) return ''
  const first = points.value[0]!
  const last = points.value[points.value.length - 1]!
  const base = y(0).toFixed(1)
  return `${first.x.toFixed(1)},${base} ${line.value} ${last.x.toFixed(1)},${base}`
})
const last = computed(() => points.value[points.value.length - 1] ?? { x: PAD_L, y: y(0) })
const hitWidth = computed(() => (props.values.length ? (W - PAD_L - PAD_R) / props.values.length : 0))
const hitX = (index: number): number => points.value[index]?.x ?? PAD_L
const ariaLabel = computed(() => `${props.label} · 最近 ${props.values.length} 个采样区间`)
</script>

<style scoped>
.lab-area { display: block; width: 100%; height: auto; overflow: visible; }

.lab-area__grid line {
  stroke: var(--lab-line);
  stroke-width: 0.6;
  stroke-dasharray: 2 3;
}

.lab-area__grid text {
  fill: var(--lab-faint);
  font-size: 8px;
  font-variant-numeric: tabular-nums;
}

.lab-area__fill { fill: var(--lab-accent); opacity: 0.16; }

.lab-area__line {
  fill: none;
  stroke: var(--lab-accent);
  stroke-width: 1.6;
  stroke-linejoin: round;
  stroke-linecap: round;
}

.lab-area__lead {
  stroke: var(--lab-accent);
  stroke-width: 0.6;
  stroke-dasharray: 1.5 2.5;
  opacity: 0.7;
}

.lab-area__dot { fill: var(--lab-accent); stroke: var(--lab-tray); stroke-width: 1.2; }
.lab-area__hits rect { fill: transparent; }
.lab-area__hits rect:hover { fill: color-mix(in srgb, var(--text-primary) 5%, transparent); }
</style>

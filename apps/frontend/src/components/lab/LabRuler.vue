<template>
  <svg class="lab-ruler" viewBox="0 0 320 34" role="img" :aria-label="ariaLabel">
    <line class="lab-ruler__axis" :x1="PAD" :x2="W - PAD" y1="12" y2="12" />
    <g v-for="tick in ticks" :key="tick.value">
      <line class="lab-ruler__tick" :x1="x(tick.value)" :x2="x(tick.value)" y1="8" y2="16" />
      <text :x="x(tick.value)" y="28" text-anchor="middle">{{ tick.label }}</text>
    </g>
    <line class="lab-ruler__marker" :x1="markerX" :x2="markerX" y1="4" y2="20" />
    <circle class="lab-ruler__knob" :cx="markerX" cy="12" r="3.2" />
  </svg>
</template>

<script setup lang="ts">
import { computed } from 'vue'

const props = withDefaults(defineProps<{
  /** 当前心跳间隔（ms）；0 表示关闭。 */
  value: number
  min?: number
  max?: number
}>(), { min: 10, max: 60000 })

const W = 320
const PAD = 12
const ticks = [
  { value: 10, label: '10 ms' },
  { value: 100, label: '100 ms' },
  { value: 1000, label: '1 s' },
  { value: 10000, label: '10 s' },
  { value: 60000, label: '60 s' }
]

const x = (value: number): number => {
  const clamped = Math.min(props.max, Math.max(props.min, value))
  const ratio = (Math.log10(clamped) - Math.log10(props.min)) / (Math.log10(props.max) - Math.log10(props.min))
  return PAD + ratio * (W - PAD * 2)
}

const markerX = computed(() => (props.value > 0 ? x(props.value) : PAD))
const ariaLabel = computed(() => (props.value > 0 ? `心跳间隔 ${props.value} ms（对数刻度 ${props.min}–${props.max} ms）` : '心跳已关闭'))
</script>

<style scoped>
.lab-ruler { display: block; width: 100%; height: auto; overflow: visible; }

.lab-ruler__axis { stroke: var(--lab-line); stroke-width: 1; }

.lab-ruler__tick { stroke: var(--lab-faint); stroke-width: 0.8; }

.lab-ruler text {
  fill: var(--lab-faint);
  font-size: 8px;
  font-variant-numeric: tabular-nums;
}

.lab-ruler__marker { stroke: var(--lab-teal); stroke-width: 1.2; }
.lab-ruler__knob { fill: var(--lab-teal); stroke: var(--lab-tray); stroke-width: 1.2; }
</style>

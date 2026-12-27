<template>
  <svg class="lab-arc" :width="size" :height="size" :viewBox="`0 0 ${size} ${size}`" aria-hidden="true" focusable="false">
    <path
      v-for="segment in segments"
      :key="segment.index"
      class="lab-arc__seg"
      :class="{ 'is-on': segment.on }"
      :d="segment.d"
    />
    <text class="lab-arc__value" :x="size / 2" :y="size / 2 + 6" text-anchor="middle">{{ value }}</text>
    <text class="lab-arc__unit" :x="size / 2" :y="size / 2 + 19" text-anchor="middle">{{ unit }}</text>
  </svg>
</template>

<script setup lang="ts">
import { computed } from 'vue'

const props = withDefaults(defineProps<{
  value: number
  min?: number
  max?: number
  size?: number
  unit?: string
}>(), { min: 1, max: 16, size: 76, unit: '权重' })

const START = 135
const SWEEP = 270
const GAP = 2.4

const polar = (angle: number, radius: number) => {
  const radian = (angle * Math.PI) / 180
  return { x: props.size / 2 + radius * Math.cos(radian), y: props.size / 2 + radius * Math.sin(radian) }
}

const segments = computed(() => {
  const count = Math.max(1, props.max - props.min + 1)
  const step = SWEEP / count
  const radius = props.size / 2 - 5
  return Array.from({ length: count }, (_, index) => {
    const from = START + index * step + GAP / 2
    const to = START + (index + 1) * step - GAP / 2
    const a = polar(from, radius)
    const b = polar(to, radius)
    return {
      index,
      on: props.min + index <= props.value,
      d: `M${a.x.toFixed(2)} ${a.y.toFixed(2)}A${radius} ${radius} 0 0 1 ${b.x.toFixed(2)} ${b.y.toFixed(2)}`
    }
  })
})
</script>

<style scoped>
.lab-arc { flex: none; display: block; }

.lab-arc__seg {
  fill: none;
  stroke: var(--lab-track);
  stroke-width: 5;
  stroke-linecap: round;
  transition: stroke 160ms var(--ease-out, ease-out);
}

.lab-arc__seg.is-on { stroke: var(--lab-accent); }

.lab-arc__value {
  fill: var(--text-primary);
  font-size: 20px;
  font-weight: 500;
  font-variant-numeric: tabular-nums;
}

.lab-arc__unit { fill: var(--lab-faint); font-size: 9px; }
</style>

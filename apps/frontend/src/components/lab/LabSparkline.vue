<template>
  <svg
    class="lab-spark"
    :class="`is-${tone}`"
    :width="width"
    :height="height"
    :viewBox="`0 0 ${width} ${height}`"
    aria-hidden="true"
    focusable="false"
  >
    <template v-if="points.length > 1">
      <polygon class="lab-spark__area" :points="area" />
      <polyline class="lab-spark__line" :points="line" />
      <circle class="lab-spark__dot" :cx="last.x" :cy="last.y" r="1.7" />
    </template>
    <line v-else class="lab-spark__base" x1="0" :y1="height - 1" :x2="width" :y2="height - 1" />
  </svg>
</template>

<script setup lang="ts">
import { computed } from 'vue'

const props = withDefaults(defineProps<{
  values: readonly number[]
  width?: number
  height?: number
  tone?: 'accent' | 'teal' | 'violet' | 'amber'
}>(), { width: 72, height: 22, tone: 'accent' })

const pad = 2

const points = computed(() => {
  const list = props.values.filter(value => Number.isFinite(value))
  if (list.length < 2) return []
  const min = Math.min(0, ...list)
  const max = Math.max(...list)
  const span = max - min || 1
  const innerWidth = props.width - pad * 2
  const innerHeight = props.height - pad * 2
  return list.map((value, index) => ({
    x: pad + (index / (list.length - 1)) * innerWidth,
    y: pad + innerHeight - ((value - min) / span) * innerHeight
  }))
})

const line = computed(() => points.value.map(point => `${point.x.toFixed(1)},${point.y.toFixed(1)}`).join(' '))

const area = computed(() => {
  if (!points.value.length) return ''
  const first = points.value[0]!
  const last = points.value[points.value.length - 1]!
  const base = props.height - pad
  return `${first.x.toFixed(1)},${base} ${line.value} ${last.x.toFixed(1)},${base}`
})

const last = computed(() => points.value[points.value.length - 1] ?? { x: 0, y: 0 })
</script>

<style scoped>
.lab-spark { display: block; overflow: visible; }

.lab-spark__line {
  fill: none;
  stroke: var(--lab-tone, var(--lab-accent));
  stroke-width: 1.4;
  stroke-linejoin: round;
  stroke-linecap: round;
}

.lab-spark__area { fill: var(--lab-tone, var(--lab-accent)); opacity: 0.16; }
.lab-spark__dot { fill: var(--lab-tone, var(--lab-accent)); }
.lab-spark__base { stroke: var(--lab-line); stroke-width: 1; }

.is-teal { --lab-tone: var(--lab-teal); }
.is-violet { --lab-tone: var(--lab-violet); }
.is-amber { --lab-tone: var(--lab-amber); }
</style>

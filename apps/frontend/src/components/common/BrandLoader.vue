<!-- 品牌加载态 — 品牌标生长环呼吸动画，统一全应用加载视觉 -->
<template>
  <div class="brand-loader" :class="{ 'is-compact': compact }">
    <img class="brand-loader__mark" :src="activePack.main" alt="" aria-hidden="true" :style="{ width: `${size}px`, height: `${size}px` }" />
    <strong v-if="title">{{ title }}</strong>
    <span v-if="subtitle">{{ subtitle }}</span>
    <slot />
  </div>
</template>

<script setup lang="ts">
import { useBrand } from '@/features/brand/useBrand'

withDefaults(defineProps<{
  title?: string
  subtitle?: string
  size?: number
  compact?: boolean
}>(), {
  title: '',
  subtitle: '',
  size: 64,
  compact: false
})

const { activePack } = useBrand()
</script>

<style scoped>
.brand-loader { display: grid; justify-items: center; gap: 10px; color: var(--text-secondary); text-align: center; }
.brand-loader.is-compact { gap: 6px; }
.brand-loader.is-compact strong { font-size: 12px; font-weight: 500; }
.brand-loader.is-compact span { font-size: 10.5px; }
.brand-loader__mark { object-fit: contain; animation: brand-loader-breathe 3.2s ease-in-out infinite; }
.brand-loader strong { color: var(--text-primary); font-size: 15px; }
.brand-loader span { font-size: 12px; line-height: 1.65; }

@keyframes brand-loader-breathe {
  0%, 100% { opacity: .6; transform: scale(.97); }
  50% { opacity: 1; transform: scale(1); }
}

@media (prefers-reduced-motion: reduce) {
  .brand-loader__mark { animation: none; }
}
</style>

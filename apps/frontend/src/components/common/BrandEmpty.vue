<!-- 品牌空态 — 品牌标静置水印 + 说明文案，统一「无内容」呈现（区别于 BrandLoader 的加载呼吸态） -->
<template>
  <div class="brand-empty" :class="{ 'is-compact': compact }">
    <img class="brand-empty__mark" :src="activePack.mark" alt="" aria-hidden="true" :style="{ width: `${size}px`, height: `${size}px` }" />
    <strong v-if="title" class="brand-empty__title">{{ title }}</strong>
    <p v-if="text || $slots.default" class="brand-empty__text">
      <slot>{{ text }}</slot>
    </p>
  </div>
</template>

<script setup lang="ts">
import { useBrand } from '@/features/brand/useBrand'

withDefaults(defineProps<{
  text?: string
  title?: string
  size?: number
  compact?: boolean
}>(), {
  text: '',
  title: '',
  size: 96,
  compact: false
})

const { activePack } = useBrand()
</script>

<style scoped>
.brand-empty { display: grid; justify-items: center; align-content: center; gap: 10px; box-sizing: border-box; padding: 24px 14px; text-align: center; }
.brand-empty.is-compact { gap: 6px; padding: 10px 8px; }
.brand-empty__mark { object-fit: contain; opacity: .38; filter: grayscale(1) saturate(.55) contrast(.85) brightness(1.12); pointer-events: none; user-select: none; }
.brand-empty__title { color: var(--wb-text-secondary, var(--text-secondary)); font-size: 12px; font-weight: 500; line-height: 1.5; }
.brand-empty__title + .brand-empty__text { margin-top: -4px; }
.brand-empty__text { margin: 0; color: var(--wb-text-muted, var(--text-secondary)); font-size: 11px; line-height: 1.6; overflow-wrap: anywhere; }
.brand-empty.is-compact .brand-empty__text { font-size: 10.5px; }
</style>

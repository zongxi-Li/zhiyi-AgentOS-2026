<script setup lang="ts">
import { computed, ref } from 'vue'
import {
  OVERLAY_SCROLL_FADE_MS,
  OVERLAY_SCROLL_HIT_WIDTH,
  useOverlayScrollbar
} from '@/features/chat/useOverlayScrollbar'

/**
 * 自绘 overlay 滚动条 —— 复刻 OpenCode ScrollView 的拇指。
 *
 * 用法：把它放进滚动容器的 `position: relative` 父级里，传入容器 ref。
 * 原生滚动条由 `overlay-scrollbar-host` 样式隐藏（见 global.css）。
 */
const props = withDefaults(defineProps<{
  /** 滚动容器。 */
  container: HTMLElement | null
  /** thumb 挂载容器；缺省用滚动容器自身。 */
  mount?: HTMLElement | null
}>(), {
  mount: undefined
})

const containerRef = computed(() => props.container)
const mountRef = computed(() => props.mount ?? null)

const { metrics, visible, dragging, onThumbPointerDown, onTrackPointerDown } = useOverlayScrollbar({
  container: containerRef,
  mount: mountRef
})

const trackRef = ref<HTMLElement | null>(null)

const thumbStyle = computed(() => ({
  height: `${metrics.value.size}px`,
  transform: `translateY(${metrics.value.start}px)`,
  // 拖拽中禁用淡入淡出，避免跟手时闪烁。
  transition: dragging.value ? 'none' : undefined
}))
</script>

<template>
  <div
    v-if="metrics.overflow"
    ref="trackRef"
    class="overlay-scrollbar"
    :class="{ 'is-visible': visible, 'is-dragging': dragging }"
    :style="{ '--overlay-scrollbar-fade': `${OVERLAY_SCROLL_FADE_MS}ms`, '--overlay-scrollbar-hit': `${OVERLAY_SCROLL_HIT_WIDTH}px` }"
    aria-hidden="true"
    @pointerdown="onTrackPointerDown"
  >
    <div
      class="overlay-scrollbar__thumb"
      :style="thumbStyle"
      @pointerdown="onThumbPointerDown"
    />
  </div>
</template>

<style scoped>
.overlay-scrollbar {
  position: absolute;
  top: 0;
  bottom: 0;
  right: 0;
  z-index: 6;
  width: var(--overlay-scrollbar-hit, 12px);
  /* 轨道本身不拦截点击，只有点到 thumb 才可拖拽。 */
  pointer-events: none;
  opacity: 0;
  transition: opacity var(--overlay-scrollbar-fade, 200ms) ease;
}

.overlay-scrollbar.is-visible {
  opacity: 1;
}

.overlay-scrollbar__thumb {
  position: absolute;
  top: 0;
  left: 0;
  width: 100%;
  min-height: 32px;
  pointer-events: auto;
  cursor: default;
  user-select: none;
  touch-action: none;
}

/* 视觉上只有中间 4px 的药丸，其余是热区。 */
.overlay-scrollbar__thumb::after {
  content: '';
  position: absolute;
  left: 50%;
  top: 0;
  bottom: 0;
  width: 4px;
  transform: translateX(-50%);
  border-radius: 9999px;
  background-color: var(--scrollbar-thumb);
  backdrop-filter: blur(4px);
  transition: background-color 150ms ease;
}

.overlay-scrollbar__thumb:hover::after,
.overlay-scrollbar.is-dragging .overlay-scrollbar__thumb::after {
  background-color: var(--scrollbar-thumb-hover);
}

.overlay-scrollbar.is-dragging .overlay-scrollbar__thumb {
  cursor: grabbing;
}

@media (prefers-reduced-motion: reduce) {
  .overlay-scrollbar,
  .overlay-scrollbar__thumb::after {
    transition: none;
  }
}
</style>

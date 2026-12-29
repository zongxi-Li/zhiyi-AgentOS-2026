<!-- 对话历史导航轨：右侧竖轨默认淡出，鼠标进入槽位或键盘聚焦时浮现，离开后自动褪色；悬停向左展开轮次预览。复刻 pi-web ChatMinimap -->
<template>
  <nav
    v-if="visible"
    ref="rootRef"
    class="chat-minimap"
    :class="{ 'is-revealed': revealed }"
    aria-label="对话历史导航"
    @pointerenter="handlePointerEnter"
    @pointerleave="handlePointerLeave"
    @focusin="focusWithin = true"
    @focusout="handleFocusOut"
  >
    <div
      ref="railRef"
      class="chat-minimap__rail"
      @pointerdown="handleRailPointerDown"
      @pointermove="handleRailPointerMove"
    >
      <div
        v-if="guideHeight > 0"
        class="chat-minimap__guide"
        :style="{ top: `${CHAT_MINIMAP_PADDING}px`, height: `${guideHeight}px` }"
        aria-hidden="true"
      ></div>
      <div
        v-for="node in layout.nodes"
        :key="node.index"
        class="chat-minimap__node"
        :class="{ 'is-active': activeIndex === node.index, 'is-nearest': hovered && nearestIndex === node.index }"
        :style="{ top: `${node.topRatio * 100}%`, height: `${Math.max(1, layout.gap)}px` }"
        :data-minimap-node-index="node.index"
        :data-minimap-node-active="activeIndex === node.index ? '' : undefined"
      >
        <span class="chat-minimap__dot" aria-hidden="true"></span>
      </div>
      <button
        type="button"
        class="chat-minimap__lock"
        :aria-pressed="locked"
        :aria-label="locked ? '解锁悬停预览' : '锁定悬停预览'"
        :title="locked ? '解锁悬停预览' : '锁定悬停预览'"
        :data-minimap-lock="locked ? 'on' : 'off'"
        @pointerdown.stop
        @click.stop="emit('toggle-lock')"
      >
        <svg
          width="16"
          height="16"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="2"
          stroke-linecap="round"
          stroke-linejoin="round"
          aria-hidden="true"
        >
          <rect x="4" y="11" width="16" height="10" rx="2" />
          <path v-if="locked" d="M8 11V7a4 4 0 0 1 8 0v4" />
          <path v-else d="M8 11V7a4 4 0 0 1 7.9-.9" />
        </svg>
      </button>
    </div>

    <Transition name="chat-minimap-preview">
      <div
        v-if="previewOpen"
        ref="previewRef"
        class="chat-minimap__preview"
        data-minimap-preview-box
        @pointerenter="cancelHide"
        @pointermove.stop
      >
        <ChatMinimapTurnsList
          :nodes="nodes"
          :located-index="locatedIndex"
          @select-turn="(index) => emit('select-turn', index, 'smooth')"
          @select-assistant="(turnIndex, assistantIndex) => emit('select-assistant', turnIndex, assistantIndex)"
          @select-heading="(turnIndex, assistantIndex, headingIndex) => emit('select-heading', turnIndex, assistantIndex, headingIndex)"
        />
      </div>
    </Transition>
  </nav>
</template>

<script setup lang="ts">
import { computed, nextTick, onUnmounted, ref, watch } from 'vue'
import ChatMinimapTurnsList from '@/components/ChatMinimapTurnsList.vue'
import {
  CHAT_MINIMAP_HIDE_DELAY,
  CHAT_MINIMAP_PADDING,
  findNearestMinimapIndex,
  layoutMinimapNodes,
  type MinimapNode
} from '@/features/chat/useChatMinimap'

const props = withDefaults(defineProps<{
  nodes: readonly MinimapNode[]
  activeIndex?: number | null
  visible?: boolean
  locked?: boolean
}>(), {
  activeIndex: null,
  visible: false,
  locked: false
})

const emit = defineEmits<{
  (e: 'toggle-lock'): void
  (e: 'select-turn', index: number, behavior: ScrollBehavior): void
  (e: 'select-assistant', turnIndex: number, assistantIndex: number): void
  (e: 'select-heading', turnIndex: number, assistantIndex: number, headingIndex: number): void
}>()

const rootRef = ref<HTMLElement | null>(null)
const railRef = ref<HTMLElement | null>(null)
const previewRef = ref<HTMLElement | null>(null)
const height = ref(600)
const hovered = ref(false)
const pointerInside = ref(false)
const focusWithin = ref(false)
const dragging = ref(false)
const pointerRatio = ref<number | null>(null)

const layout = computed(() => layoutMinimapNodes(props.nodes, height.value))
const nearestIndex = computed(() => {
  if (!hovered.value || pointerRatio.value === null) return null
  return findNearestMinimapIndex(layout.value, height.value, pointerRatio.value)
})
const locatedIndex = computed(() => nearestIndex.value ?? props.activeIndex)
const previewOpen = computed(() => hovered.value && !props.locked && props.nodes.length > 0)
// 轨道与预览必须同显同隐：指针离开后的隐藏宽限期内预览内容仍在，轨道不能先淡出，
// 否则会出现「只有预览内容、没有导航条」的错位。
const revealed = computed(() => pointerInside.value || focusWithin.value || dragging.value || previewOpen.value)
const guideHeight = computed(() => {
  const positioned = layout.value.nodes
  if (positioned.length < 2) return 0
  const last = positioned[positioned.length - 1]!
  return Math.max(0, last.topRatio * height.value - CHAT_MINIMAP_PADDING)
})

let resizeObserver: ResizeObserver | null = null
let hideTimer: number | null = null

const measureHeight = (el: HTMLElement) => {
  const next = el.clientHeight
  if (next > 0) height.value = next
}

watch([rootRef, () => props.visible], ([el]) => {
  resizeObserver?.disconnect()
  resizeObserver = null
  if (!el) return
  measureHeight(el)
  if (typeof ResizeObserver !== 'undefined') {
    resizeObserver = new ResizeObserver(() => measureHeight(el))
    resizeObserver.observe(el)
  }
}, { flush: 'post', immediate: true })

const cancelHide = () => {
  if (hideTimer !== null) {
    window.clearTimeout(hideTimer)
    hideTimer = null
  }
}

const showPreview = () => {
  if (props.locked) return
  cancelHide()
  hovered.value = true
}

const scheduleHide = () => {
  cancelHide()
  hideTimer = window.setTimeout(() => {
    hideTimer = null
    hovered.value = false
    pointerRatio.value = null
  }, CHAT_MINIMAP_HIDE_DELAY)
}

const handlePointerEnter = (event: PointerEvent) => {
  pointerInside.value = true
  cancelHide()
  if (event.pointerType !== 'touch') showPreview()
}

const handlePointerLeave = () => {
  pointerInside.value = false
  scheduleHide()
}

const handleFocusOut = (event: FocusEvent) => {
  const next = event.relatedTarget as Node | null
  if (next && rootRef.value?.contains(next)) return
  focusWithin.value = false
}

watch(() => props.locked, locked => {
  if (locked) {
    cancelHide()
    hovered.value = false
    pointerRatio.value = null
  } else if (pointerInside.value) {
    showPreview()
  }
})

watch(() => props.visible, visible => {
  if (visible) return
  cancelHide()
  stopDrag()
  hovered.value = false
  pointerInside.value = false
  focusWithin.value = false
  pointerRatio.value = null
})

const centerPreviewOn = (index: number | null) => {
  const box = previewRef.value
  if (!box || index === null) return
  const item = box.querySelector<HTMLElement>(`[data-turn-index="${index}"]`)
  if (!item) return
  box.scrollTop = Math.max(0, item.offsetTop - (box.clientHeight - item.offsetHeight) / 2)
}

// Opens at the turn being read; afterwards follows the node under the pointer.
watch(previewOpen, async open => {
  if (!open) return
  await nextTick()
  centerPreviewOn(props.activeIndex)
})
watch(nearestIndex, index => {
  if (previewOpen.value && index !== null) centerPreviewOn(index)
})

const ratioFromPointer = (clientY: number): number | null => {
  const rect = railRef.value?.getBoundingClientRect()
  if (!rect || rect.height <= 0) return null
  return Math.max(0, Math.min(1, (clientY - rect.top) / rect.height))
}

const jumpToRatio = (ratio: number | null, behavior: ScrollBehavior) => {
  if (ratio === null) return
  const index = findNearestMinimapIndex(layout.value, height.value, ratio)
  if (index === null) return
  emit('select-turn', index, behavior)
}

const handleRailPointerMove = (event: PointerEvent) => {
  if (event.pointerType === 'touch') return
  const ratio = ratioFromPointer(event.clientY)
  if (ratio !== null) pointerRatio.value = ratio
}

const onDragMove = (event: PointerEvent) => {
  if (!dragging.value) return
  const ratio = ratioFromPointer(event.clientY)
  if (ratio === null) return
  pointerRatio.value = ratio
  jumpToRatio(ratio, 'auto')
}

const stopDrag = () => {
  if (!dragging.value) return
  dragging.value = false
  window.removeEventListener('pointermove', onDragMove)
  window.removeEventListener('pointerup', stopDrag)
  window.removeEventListener('pointercancel', stopDrag)
}

const handleRailPointerDown = (event: PointerEvent) => {
  if (event.pointerType === 'mouse' && event.button !== 0) return
  if (!props.visible) return
  cancelHide()
  pointerInside.value = true
  showPreview()
  const ratio = ratioFromPointer(event.clientY)
  if (ratio === null) return
  dragging.value = true
  pointerRatio.value = ratio
  jumpToRatio(ratio, 'smooth')
  window.addEventListener('pointermove', onDragMove)
  window.addEventListener('pointerup', stopDrag)
  window.addEventListener('pointercancel', stopDrag)
}

onUnmounted(() => {
  cancelHide()
  stopDrag()
  resizeObserver?.disconnect()
  resizeObserver = null
})
</script>

<style scoped src="../features/chat/styles/minimap.css"></style>

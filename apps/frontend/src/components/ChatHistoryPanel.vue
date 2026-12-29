<!-- 右侧「对话信息」栏的「历史」页签：与 minimap 预览共用同一份轮次列表 -->
<template>
  <section class="chat-history-panel" aria-label="对话历史列表">
    <div v-if="nodes.length" class="chat-history-panel__summary">
      <span>共 {{ nodes.length }} 轮对话</span>
      <span v-if="activeIndex !== null">{{ activeIndex + 1 }} / {{ nodes.length }}</span>
    </div>
    <div ref="scrollRef" class="chat-history-panel__scroll">
      <ChatMinimapTurnsList
        :nodes="nodes"
        :located-index="activeIndex"
        :loading="loading"
        :empty-label="loading ? '正在加载对话历史…' : '暂无对话历史'"
        @select-turn="(index) => emit('select-turn', index)"
        @select-assistant="(turnIndex, assistantIndex) => emit('select-assistant', turnIndex, assistantIndex)"
        @select-heading="(turnIndex, assistantIndex, headingIndex) => emit('select-heading', turnIndex, assistantIndex, headingIndex)"
      />
    </div>
  </section>
</template>

<script setup lang="ts">
import { nextTick, ref, watch } from 'vue'
import ChatMinimapTurnsList from '@/components/ChatMinimapTurnsList.vue'
import type { MinimapNode } from '@/features/chat/useChatMinimap'

const props = withDefaults(defineProps<{
  nodes: readonly MinimapNode[]
  activeIndex?: number | null
  loading?: boolean
  /** The dock tab is showing; center the reading turn when it opens. */
  visible?: boolean
}>(), {
  activeIndex: null,
  loading: false,
  visible: false
})

const emit = defineEmits<{
  (e: 'select-turn', index: number): void
  (e: 'select-assistant', turnIndex: number, assistantIndex: number): void
  (e: 'select-heading', turnIndex: number, assistantIndex: number, headingIndex: number): void
}>()

const scrollRef = ref<HTMLElement | null>(null)

const centerLocatedTurn = async () => {
  await nextTick()
  const box = scrollRef.value
  const index = props.activeIndex
  if (!box || index === null) return
  const item = box.querySelector<HTMLElement>(`[data-turn-index="${index}"]`)
  if (!item) return
  box.scrollTop = Math.max(0, item.offsetTop - (box.clientHeight - item.offsetHeight) / 2)
}

watch(
  [() => props.visible, () => props.activeIndex],
  ([visible]) => {
    if (visible) void centerLocatedTurn()
  }
)
</script>

<style scoped>
.chat-history-panel {
  flex: 1 1 0;
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.chat-history-panel__summary {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 8px 14px 7px;
  border-bottom: 1px solid color-mix(in srgb, var(--border-light) 55%, transparent);
  color: var(--text-muted);
  font-size: 11px;
  line-height: 16px;
  font-variant-numeric: tabular-nums;
}

.chat-history-panel__scroll {
  flex: 1 1 0;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding-bottom: 12px;
}
</style>

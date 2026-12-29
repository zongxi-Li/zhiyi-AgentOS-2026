<!-- 对话历史列表：编号轮次、提问与回答提纲，点击跳转。复刻 pi-web ChatMinimapTurnsList -->
<template>
  <div class="chat-minimap-list">
    <div v-if="nodes.length === 0 && (loading || emptyLabel)" class="chat-minimap-list__empty" role="status">
      <BrandLoader v-if="loading" :size="44" compact :title="emptyLabel || '正在加载…'" />
      <BrandEmpty v-else :size="56" compact :text="emptyLabel" />
    </div>
    <div
      v-for="node in nodes"
      :key="node.index"
      class="chat-minimap-list__turn"
      :class="{ 'is-located': locatedIndex === node.index }"
      :data-turn-index="node.index"
      :data-located="locatedIndex === node.index ? 'true' : undefined"
      :data-minimap-preview-index="node.index"
    >
      <span class="chat-minimap-list__number">
        <span aria-hidden="true">{{ String(node.index + 1).padStart(2, '0') }}</span>
        <span
          v-if="node.toolCount > 0"
          class="chat-minimap-list__tool-badge"
          role="img"
          :title="`本轮 ${node.toolCount} 次工具调用`"
          :aria-label="`本轮 ${node.toolCount} 次工具调用`"
        >{{ node.toolCount > 99 ? '99+' : node.toolCount }}</span>
      </span>
      <div class="chat-minimap-list__content">
        <button
          type="button"
          class="chat-minimap-list__user"
          :data-minimap-preview-user="node.index"
          @click="emit('select-turn', node.index)"
        >
          <span class="chat-minimap-list__user-text">{{ node.userText || '对话开始' }}</span>
        </button>
        <div
          v-for="(assistant, assistantIndex) in node.assistants"
          :key="`${node.index}-${assistantIndex}`"
          class="chat-minimap-list__assistant"
        >
          <button
            type="button"
            class="chat-minimap-list__assistant-jump"
            :data-minimap-preview-assistant="`${node.index}-${assistantIndex}`"
            aria-label="定位到回答"
            title="定位到回答"
            @click="emit('select-assistant', node.index, assistantIndex)"
          >A</button>
          <div class="chat-minimap-list__outline">
            <button
              v-for="(entry, entryIndex) in assistant.outline"
              :key="entryIndex"
              type="button"
              class="chat-minimap-list__outline-item"
              :class="{ 'is-paragraph': entry.kind === 'paragraph' }"
              :data-level="entry.level"
              :data-preview-heading-index="entry.kind === 'heading' ? entry.headingIndex : undefined"
              :title="entry.text"
              @click="handleOutlineClick(node.index, assistantIndex, entry)"
            >{{ entry.text }}</button>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import BrandEmpty from '@/components/common/BrandEmpty.vue'
import BrandLoader from '@/components/common/BrandLoader.vue'
import type { MinimapNode } from '@/features/chat/useChatMinimap'
import type { TurnOutlineEntry } from '@/features/chat/turns'

withDefaults(defineProps<{
  nodes: readonly MinimapNode[]
  locatedIndex?: number | null
  emptyLabel?: string
  loading?: boolean
}>(), {
  locatedIndex: null,
  emptyLabel: '',
  loading: false
})

const emit = defineEmits<{
  (e: 'select-turn', index: number): void
  (e: 'select-assistant', turnIndex: number, assistantIndex: number): void
  (e: 'select-heading', turnIndex: number, assistantIndex: number, headingIndex: number): void
}>()

const handleOutlineClick = (turnIndex: number, assistantIndex: number, entry: TurnOutlineEntry) => {
  if (entry.kind === 'heading' && entry.headingIndex !== undefined) {
    emit('select-heading', turnIndex, assistantIndex, entry.headingIndex)
    return
  }
  emit('select-assistant', turnIndex, assistantIndex)
}
</script>

<style scoped src="../features/chat/styles/minimap-list.css"></style>

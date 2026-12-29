<template>
  <div v-if="block.kind === 'text'" class="chat-text-step">
    <div v-if="renderText" class="message-text markdown-body" v-html="renderText(block.text || '')" />
    <div v-else class="message-text markdown-body" v-stream-markdown="{
      id: block.id, text: block.text || '', live: block.state === 'streaming', interrupted: interrupted || block.state === 'interrupted'
    }" />
    <small v-if="block.state === 'interrupted'" class="chat-text-step__notice">此段输出已中断</small>
  </div>
  <p v-else-if="block.kind === 'status'" class="chat-recovery" role="status">{{ block.text }}</p>
  <details v-else-if="block.kind === 'reasoning' && block.text" class="chat-step chat-step--reasoning"
    :open="reasoningOpen" @toggle="reasoningOpen = ($event.target as HTMLDetailsElement).open">
    <summary>{{ block.state === 'streaming' ? '正在思考' : block.state === 'interrupted' ? '思考已中断' : '思考记录' }}</summary>
    <pre ref="reasoningElement" @wheel="markScrollIntent" @pointerdown="markScrollIntent"
      @keydown="markScrollIntent" @scroll="handleReasoningScroll">{{ reasoningText }}</pre>
    <small v-if="block.truncated">展示记录已达到长度上限，后续片段已截断</small>
  </details>
  <details v-else-if="block.kind === 'tool'" class="chat-step" :data-call-id="block.callId || undefined"
    :open="item?.approval?.status === 'pending'">
    <summary><span v-if="running" class="chat-step__signal active" />{{ label }}<span v-if="item?.durationMs" class="chat-step__duration">{{ Math.max(0.1, item.durationMs / 1000).toFixed(1) }} 秒</span></summary>
    <ConversationWorkFeed v-if="item" :items="[item]" />
    <p v-else>正在准备操作</p>
  </details>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { TranscriptBlock } from '@zhiyi/shared/chat-stream'
import type { ExecutionSummaryItem } from '@/stores/chat'
import { vStreamMarkdown } from '@/features/chat/streamMarkdown'
import { formatReasoningText } from '@/utils/reasoningText'
import { transcriptBlockLabel } from '@/utils/transcript-fold'
import ConversationWorkFeed from './ConversationWorkFeed.vue'

const props = defineProps<{ block: TranscriptBlock; interrupted?: boolean; item?: ExecutionSummaryItem; renderText?: (source: string) => string }>()
// Open live progress once; native user toggles remain authoritative afterwards.
const reasoningOpen = ref(props.block.kind === 'reasoning' && props.block.state === 'streaming')
const reasoningElement = ref<HTMLElement | null>(null)
let followTail = true
let scrollIntent = false
function markScrollIntent() { scrollIntent = true }
function handleReasoningScroll() {
  const element = reasoningElement.value
  if (!element) return
  const atEnd = element.scrollHeight - element.scrollTop - element.clientHeight < 20
  if (atEnd || scrollIntent) followTail = atEnd
}
watch([() => props.block.text, reasoningElement], ([, element]) => {
  if (element && props.block.state === 'streaming' && followTail) element.scrollTop = element.scrollHeight
}, { flush: 'post' })
const item = computed(() => props.item)
const reasoningText = computed(() => formatReasoningText(props.block.text || ''))
const running = computed(() => ['streaming', 'running', 'approval_required'].includes(props.block.state))
const label = computed(() => transcriptBlockLabel(props.block, item.value))
</script>

<style scoped>
.chat-step { margin: 16px 0; color: var(--text-secondary); font-size: calc(var(--chat-font-size, 16px) * 0.84); }
.chat-text-step__notice { color: var(--text-secondary); font-size: calc(var(--chat-font-size, 16px) * 0.72); }
.chat-recovery { margin: 12px 0; color: var(--text-secondary); font-size: calc(var(--chat-font-size, 16px) * 0.78); }
.chat-step summary { display: flex; align-items: center; gap: 8px; width: fit-content; cursor: pointer; list-style: none; }
.chat-step summary::before { content: '›'; font-size: calc(var(--chat-font-size, 16px) * 1.1); transition: transform 140ms; }
.chat-step[open] > summary::before { transform: rotate(90deg); }
.chat-step[open] > summary { margin-bottom: 8px; }
.chat-step pre { max-height: 240px; overflow: auto; white-space: pre-wrap; line-height: 1.55; margin-left: 16px; }
.chat-step__duration { color: var(--text-disabled); font-size: calc(var(--chat-font-size, 16px) * 0.72); }
.chat-step__signal { width: 6px; height: 6px; border-radius: 50%; background: var(--text-disabled); }
.chat-step__signal.active { background: var(--primary-color); animation: breathe 1.2s ease-in-out infinite; }
.chat-step.ctx-target-flash { border-radius: 6px; animation: ctx-target-flash 1.6s var(--ease-out, ease-out); }
@keyframes ctx-target-flash {
  0% { background: var(--accent-fade); box-shadow: inset 2px 0 0 var(--accent-color); }
  100% { background: transparent; box-shadow: inset 2px 0 0 transparent; }
}
@keyframes breathe { 50% { opacity: .35; } }
</style>

import { computed, nextTick, onUnmounted, ref, watch, type Ref } from 'vue'
import type { Message } from './message'

interface ConversationRailItem {
  id: Message['id']
  round: number
  preview: string
}

export function useConversationRail(messages: () => readonly Message[], messagesRef: Ref<HTMLElement | null>) {
  const CONVERSATION_RAIL_MIN_ROUNDS = 3
  const CONVERSATION_RAIL_OVERFLOW_GAP = 120

  const conversationRailItems = computed<ConversationRailItem[]>(() => {
    const items: ConversationRailItem[] = []
    messages().forEach(message => {
      if (message.role !== 'user') return
      const text = (message.content || '').replace(/\s+/g, ' ').trim()
      const preview = text || (message.fileUrl ? '[文件附件]' : '（空消息）')
      items.push({
        id: message.id,
        round: items.length + 1,
        preview: preview.slice(0, 200)
      })
    })
    return items
  })

  const conversationRailOverflow = ref(false)
  const conversationRailVisible = computed(() =>
    conversationRailItems.value.length >= CONVERSATION_RAIL_MIN_ROUNDS
    && conversationRailOverflow.value
  )
  const conversationRailRef = ref<HTMLElement | null>(null)
  const activeRailTickId = ref<Message['id'] | ''>('')
  const railHoverItem = ref<ConversationRailItem | null>(null)
  const railPreviewTop = ref(0)
  const railFlashId = ref<Message['id'] | ''>('')
  let railFlashTimer: number | null = null
  let railScrollFallback: number | null = null

  // 隐藏页/禁用平滑滚动的环境里 scrollTo smooth 会原地不动：140ms 无位移则瞬时到位兜底
  const animateRailScrollTo = (container: HTMLElement, target: number) => {
    if (railScrollFallback !== null) window.clearTimeout(railScrollFallback)
    const start = container.scrollTop
    if (Math.abs(target - start) < 2) return
    container.scrollTo({ top: target, behavior: 'smooth' })
    railScrollFallback = window.setTimeout(() => {
      railScrollFallback = null
      if (Math.abs(container.scrollTop - target) > 4 && Math.abs(container.scrollTop - start) < 2) {
        container.scrollTo({ top: target, behavior: 'auto' })
      }
    }, 140)
  }

  const updateRailOverflow = () => {
    const el = messagesRef.value
    if (!el) {
      conversationRailOverflow.value = false
      return
    }
    conversationRailOverflow.value = el.scrollHeight > el.clientHeight + CONVERSATION_RAIL_OVERFLOW_GAP
  }

  const updateRailActiveTick = () => {
    const container = messagesRef.value
    if (!conversationRailVisible.value || !container) {
      activeRailTickId.value = ''
      return
    }
    const box = container.getBoundingClientRect()
    const probe = box.top + box.height * 0.35
    let current: Message['id'] | '' = ''
    container.querySelectorAll<HTMLElement>('[data-role="user"][data-message-id]').forEach(row => {
      if (row.getBoundingClientRect().top <= probe) current = (row.dataset.messageId as Message['id']) || ''
    })
    activeRailTickId.value = current
  }

  const jumpToRailInteraction = (id: Message['id']) => {
    const container = messagesRef.value
    if (!container) return
    let target: HTMLElement | null = null
    container.querySelectorAll<HTMLElement>('[data-role="user"][data-message-id]').forEach(row => {
      if (row.dataset.messageId === String(id)) target = row
    })
    if (!target) return

    const box = container.getBoundingClientRect()
    const top = container.scrollTop + target.getBoundingClientRect().top - box.top - 18
    animateRailScrollTo(container, Math.max(0, top))
    activeRailTickId.value = id
    railFlashId.value = id
    if (railFlashTimer !== null) window.clearTimeout(railFlashTimer)
    railFlashTimer = window.setTimeout(() => {
      railFlashId.value = ''
      railFlashTimer = null
    }, 1600)
  }

  const handleRailHover = (item: ConversationRailItem, event: PointerEvent) => {
    railHoverItem.value = item
    const railEl = conversationRailRef.value
    const tick = event.currentTarget as HTMLElement | null
    if (!railEl || !tick) return
    const railRect = railEl.getBoundingClientRect()
    const tickRect = tick.getBoundingClientRect()
    const center = tickRect.top - railRect.top + tickRect.height / 2
    railPreviewTop.value = Math.min(Math.max(center, 48), Math.max(railRect.height - 48, 48))
  }

  const handleRailLeave = () => {
    railHoverItem.value = null
  }

  watch(
    () => messages().length,
    () => {
      void nextTick(() => {
        updateRailOverflow()
        updateRailActiveTick()
      })
    }
  )

  onUnmounted(() => {
    if (railFlashTimer !== null) window.clearTimeout(railFlashTimer)
    if (railScrollFallback !== null) window.clearTimeout(railScrollFallback)
  })

  return {
    conversationRailVisible, conversationRailRef, conversationRailItems, activeRailTickId,
    railFlashId, railHoverItem, railPreviewTop, jumpToRailInteraction, handleRailHover, handleRailLeave,
    updateRailOverflow, updateRailActiveTick
  }
}

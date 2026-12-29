import { computed, onMounted, onUnmounted, ref, watch, type Ref } from 'vue'
import type { Message } from './message'
import { buildChatTurns, type ChatTurn } from './turns'
import { createTweenScroller } from '@/utils/smooth-scroll'

/** Width of the minimap rail, reserved on the right of the transcript. */
export const CHAT_MINIMAP_WIDTH = 30
export const CHAT_MINIMAP_MAX_NODE_GAP = 50
export const CHAT_MINIMAP_PADDING = 12
/** Lock button (4px inset + 26px) plus the same bottom padding. */
export const CHAT_MINIMAP_BOTTOM_PADDING = 42
export const CHAT_MINIMAP_HIDE_DELAY = 250

const NAVIGATION_ACTIVE_LOCK_MS = 1600
const MEASURE_THROTTLE_MS = 150
const PREVIEW_LOCK_STORAGE_KEY = 'chat.minimap_preview_locked'

export interface MinimapNode extends ChatTurn {
  /** Offset of the turn's first row inside the transcript, or null when it is not rendered. */
  anchorTop: number | null
}

export interface PositionedMinimapNode extends MinimapNode {
  topRatio: number
}

export interface MinimapLayout {
  nodes: PositionedMinimapNode[]
  gap: number
  fillsHeight: boolean
}

/** `layoutNodes` of pi-web's ChatMinimap: nodes hug the top when few, spread out when many. */
export function layoutMinimapNodes(nodes: readonly MinimapNode[], minimapHeight: number): MinimapLayout {
  const height = Math.max(1, minimapHeight)
  if (nodes.length === 0) return { nodes: [], gap: CHAT_MINIMAP_MAX_NODE_GAP, fillsHeight: false }
  const usableHeight = Math.max(0, height - CHAT_MINIMAP_PADDING - CHAT_MINIMAP_BOTTOM_PADDING)
  if (nodes.length === 1) {
    return {
      nodes: [{ ...nodes[0]!, topRatio: CHAT_MINIMAP_PADDING / height }],
      gap: CHAT_MINIMAP_MAX_NODE_GAP,
      fillsHeight: false
    }
  }
  const naturalGap = usableHeight / (nodes.length - 1)
  const gap = Math.min(CHAT_MINIMAP_MAX_NODE_GAP, naturalGap)
  return {
    nodes: nodes.map((node, index) => ({
      ...node,
      topRatio: (CHAT_MINIMAP_PADDING + index * gap) / height
    })),
    gap,
    fillsHeight: naturalGap <= CHAT_MINIMAP_MAX_NODE_GAP
  }
}

/** `findNearestNode` of pi-web's ChatMinimap: the node index under a pointer ratio, if any. */
export function findNearestMinimapIndex(layout: MinimapLayout, minimapHeight: number, ratio: number): number | null {
  const { nodes, gap, fillsHeight } = layout
  if (nodes.length === 0 || minimapHeight <= 0) return null
  const pointerY = Math.max(0, Math.min(minimapHeight, ratio * minimapHeight))
  const firstNodeY = nodes[0]!.topRatio * minimapHeight
  const rawIndex = gap > 0 ? Math.round((pointerY - firstNodeY) / gap) : 0
  const nodeIndex = Math.max(0, Math.min(nodes.length - 1, rawIndex))
  const nearest = nodes[nodeIndex]!
  if (!fillsHeight) {
    const nodeY = nearest.topRatio * minimapHeight
    const hitRadius = Math.max(10, gap / 2)
    if (Math.abs(pointerY - nodeY) > hitRadius) return null
  }
  return nearest.index
}

function readPreviewLocked(): boolean {
  try {
    return localStorage.getItem(PREVIEW_LOCK_STORAGE_KEY) === '1'
  } catch {
    return false
  }
}

function savePreviewLocked(locked: boolean): void {
  try {
    if (locked) localStorage.setItem(PREVIEW_LOCK_STORAGE_KEY, '1')
    else localStorage.removeItem(PREVIEW_LOCK_STORAGE_KEY)
  } catch {
    // Private mode or a blocked storage area: the lock still holds for this page.
  }
}

function readRows(container: HTMLElement): Map<string, HTMLElement> {
  const rows = new Map<string, HTMLElement>()
  container.querySelectorAll<HTMLElement>('.message-row[data-message-id]').forEach(row => {
    const id = row.dataset.messageId
    if (id !== undefined) rows.set(id, row)
  })
  return rows
}

function rowTop(row: HTMLElement, container: HTMLElement, containerRect: DOMRect): number {
  return row.getBoundingClientRect().top - containerRect.top + container.scrollTop
}

/**
 * Measures the transcript's turns for the minimap rail and the history tab,
 * tracks the reading turn and turns clicks in the history list into scrolls.
 * A Vue port of pi-web's `useTurnNavigation`, grouping 知弈's user/assistant rows.
 */
export function useChatMinimap(messages: () => readonly Message[], messagesRef: Ref<HTMLElement | null>) {
  const turns = computed<ChatTurn[]>(() => buildChatTurns(messages()))
  const nodes = ref<MinimapNode[]>([])
  const activeIndex = ref<number | null>(null)
  const visible = ref(false)
  const flashMessageId = ref<Message['id'] | null>(null)
  const previewLocked = ref(readPreviewLocked())

  let activeLock: { index: number; until: number } | null = null
  let flashTimer: number | null = null
  let measureTimer: number | null = null
  let scrollFallback: number | null = null
  let boundEl: HTMLElement | null = null
  /** 跳转用补间滚动器：原生 smooth 的时长随距离增长，长距离跳转会拖沓。 */
  let tweenScroller: ReturnType<typeof createTweenScroller> | null = null
  let resizeObserver: ResizeObserver | null = null
  let observedChild: Element | null = null

  const lockActiveNode = (index: number) => {
    activeLock = { index, until: Date.now() + NAVIGATION_ACTIVE_LOCK_MS }
    activeIndex.value = index
  }

  const flash = (id: Message['id'] | null | undefined) => {
    if (id === null || id === undefined) return
    flashMessageId.value = id
    if (flashTimer !== null) window.clearTimeout(flashTimer)
    flashTimer = window.setTimeout(() => {
      flashMessageId.value = null
      flashTimer = null
    }, NAVIGATION_ACTIVE_LOCK_MS)
  }

  const syncActiveNode = (container: HTMLElement, list: readonly MinimapNode[]) => {
    if (activeLock && Date.now() < activeLock.until) {
      activeIndex.value = activeLock.index
      return
    }
    activeLock = null
    const measured = list.filter(node => node.anchorTop !== null)
    if (measured.length === 0) {
      activeIndex.value = null
      return
    }
    const focusTop = container.scrollTop + container.clientHeight * 0.3
    let best = measured[0]!
    for (const node of measured) {
      if (Math.abs((node.anchorTop as number) - focusTop) < Math.abs((best.anchorTop as number) - focusTop)) {
        best = node
      }
    }
    activeIndex.value = best.index
  }

  const observeChild = (container: HTMLElement | null, child: Element | null) => {
    if (observedChild === child) return
    if (resizeObserver && observedChild) resizeObserver.unobserve?.(observedChild)
    observedChild = child
    if (resizeObserver && container && child) resizeObserver.observe(child)
  }

  const updateScroll = () => {
    const container = messagesRef.value
    if (!container) return
    visible.value = container.scrollHeight - container.clientHeight > 20
    syncActiveNode(container, nodes.value)
  }

  const measureNow = () => {
    if (measureTimer !== null) {
      window.clearTimeout(measureTimer)
      measureTimer = null
    }
    const container = messagesRef.value
    if (!container) {
      nodes.value = []
      visible.value = false
      activeIndex.value = null
      return
    }
    const containerRect = container.getBoundingClientRect()
    const rows = readRows(container)
    const nextNodes: MinimapNode[] = turns.value.map(turn => {
      const anchorId = turn.userMessageId ?? turn.assistants[0]?.messageId ?? null
      const row = anchorId !== null ? rows.get(String(anchorId)) ?? null : null
      return {
        ...turn,
        anchorTop: row ? rowTop(row, container, containerRect) : null
      }
    })
    nodes.value = nextNodes
    visible.value = container.scrollHeight - container.clientHeight > 20
    observeChild(container, container.firstElementChild)
    syncActiveNode(container, nextNodes)
  }

  const scheduleMeasure = () => {
    if (measureTimer !== null) return
    measureTimer = window.setTimeout(() => {
      measureTimer = null
      measureNow()
    }, MEASURE_THROTTLE_MS)
  }

  const detachObservers = () => {
    if (boundEl) boundEl.removeEventListener('scroll', updateScroll)
    resizeObserver?.disconnect()
    resizeObserver = null
    observedChild = null
    boundEl = null
  }

  const bindObservers = () => {
    const container = messagesRef.value
    if (container === boundEl) return
    detachObservers()
    boundEl = container
    if (!container) return
    container.addEventListener('scroll', updateScroll, { passive: true })
    if (typeof ResizeObserver !== 'undefined') {
      resizeObserver = new ResizeObserver(() => {
        scheduleMeasure()
        updateScroll()
      })
      resizeObserver.observe(container)
      observeChild(container, container.firstElementChild)
    }
    measureNow()
    updateScroll()
  }

  watch(messagesRef, () => bindObservers(), { flush: 'post' })

  watch(turns, () => {
    if (turns.value.length === 0) {
      nodes.value = []
      visible.value = false
      activeIndex.value = null
      activeLock = null
      return
    }
    scheduleMeasure()
  }, { flush: 'post' })

  onMounted(() => bindObservers())
  onUnmounted(() => {
    detachObservers()
    if (flashTimer !== null) window.clearTimeout(flashTimer)
    if (measureTimer !== null) window.clearTimeout(measureTimer)
    if (scrollFallback !== null) window.clearTimeout(scrollFallback)
    tweenScroller?.cancel()
    flashTimer = null
    measureTimer = null
    scrollFallback = null
  })

  const locateNode = (index: number): ChatTurn | MinimapNode | undefined =>
    nodes.value.find(node => node.index === index) ?? turns.value[index]

  const locateRow = (rows: Map<string, HTMLElement>, ids: Array<Message['id'] | null | undefined>): HTMLElement | null => {
    for (const id of ids) {
      if (id === null || id === undefined) continue
      const row = rows.get(String(id))
      if (row) return row
    }
    return null
  }

  const scrollToTop = (container: HTMLElement, top: number, behavior: ScrollBehavior) => {
    const targetTop = Math.max(0, top)
    if (scrollFallback !== null) {
      window.clearTimeout(scrollFallback)
      scrollFallback = null
    }
    if (behavior !== 'smooth' || Math.abs(targetTop - container.scrollTop) < 2) {
      tweenScroller?.cancel()
      container.scrollTo({ top: targetTop, behavior })
      return
    }

    // 补间滚动：固定时长 + easeOutCubic，长距离跳转不会像原生 smooth 那样越远越慢。
    if (!tweenScroller) tweenScroller = createTweenScroller(container)
    const start = container.scrollTop
    tweenScroller.scrollTo(targetTop, { duration: 420 })

    // rAF 在隐藏/最小化窗口里不跑；宽限期内毫无位移就直接落位。
    scrollFallback = window.setTimeout(() => {
      scrollFallback = null
      if (Math.abs(container.scrollTop - targetTop) > 4 && Math.abs(container.scrollTop - start) < 2) {
        tweenScroller?.cancel()
        container.scrollTo({ top: targetTop, behavior: 'auto' })
      }
    }, 140)
  }

  const scrollToElement = (
    container: HTMLElement,
    target: HTMLElement,
    index: number,
    behavior: ScrollBehavior,
    flashId: Message['id'] | null
  ) => {
    const containerRect = container.getBoundingClientRect()
    const top = rowTop(target, container, containerRect)
    lockActiveNode(index)
    flash(flashId)
    scrollToTop(container, top - container.clientHeight * 0.3, behavior)
  }

  const scrollToTurn = (index: number, behavior: ScrollBehavior = 'smooth') => {
    const container = messagesRef.value
    const node = locateNode(index)
    if (!container || !node) return
    const row = locateRow(readRows(container), [node.userMessageId, node.assistants[0]?.messageId])
    if (!row) return
    scrollToElement(container, row, index, behavior, node.userMessageId ?? node.assistants[0]?.messageId ?? null)
  }

  const scrollToAssistant = (index: number, assistantIndex: number) => {
    const container = messagesRef.value
    const assistant = locateNode(index)?.assistants[assistantIndex]
    if (!container || !assistant) return
    const row = readRows(container).get(String(assistant.messageId))
    if (!row) return
    const target = row.querySelector<HTMLElement>('[data-answer-body]') ?? row
    scrollToElement(container, target, index, 'smooth', assistant.messageId)
  }

  const scrollToHeading = (index: number, assistantIndex: number, headingIndex: number) => {
    const container = messagesRef.value
    const assistant = locateNode(index)?.assistants[assistantIndex]
    if (!container || !assistant) return
    const row = readRows(container).get(String(assistant.messageId))
    if (!row) return
    const headings = row.querySelectorAll<HTMLElement>('[data-answer-body] h1, [data-answer-body] h2, [data-answer-body] h3')
    const target = headings.item(headingIndex)
      ?? row.querySelector<HTMLElement>('[data-answer-body]')
      ?? row
    scrollToElement(container, target, index, 'smooth', assistant.messageId)
  }

  const setPreviewLocked = (value: boolean) => {
    previewLocked.value = value
    savePreviewLocked(value)
  }

  const togglePreviewLock = () => setPreviewLocked(!previewLocked.value)

  return {
    turns,
    nodes,
    activeIndex,
    visible,
    flashMessageId,
    flashMessage: flash,
    previewLocked,
    setPreviewLocked,
    togglePreviewLock,
    measureNow,
    updateScroll,
    scrollToTurn,
    scrollToAssistant,
    scrollToHeading
  }
}

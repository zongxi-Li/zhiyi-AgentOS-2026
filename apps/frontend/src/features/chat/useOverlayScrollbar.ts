import { onUnmounted, ref, watch, type Ref } from 'vue'

/**
 * 自绘 overlay 滚动条 —— 复刻 OpenCode `packages/ui/src/components/scroll-view.tsx`。
 *
 * 原生 `::-webkit-scrollbar` 不支持 transition，无法做淡入淡出；OpenCode 因此隐藏原生滚动条、
 * 另起一个绝对定位的 thumb。这里照搬其几何与时序：
 * - 12px 热区 / 4px 视觉药丸，`backdrop-filter: blur(4px)`
 * - 轨道上下各留 8px，thumb 最小 32px
 * - 滚动中显示，停止 800ms 后自动隐藏；hover 容器时保持显示
 * - 支持拖拽 thumb 与点击轨道跳转
 */

/** 停止滚动后 thumb 继续停留的时长（OpenCode `SCROLL_IDLE_MS`）。 */
export const OVERLAY_SCROLL_IDLE_MS = 800
/** 轨道上下留白，thumb 不会顶到容器边缘。 */
export const OVERLAY_SCROLL_TRACK_PADDING = 8
/** thumb 最小长度，长文档也抓得住。 */
export const OVERLAY_SCROLL_MIN_THUMB = 32
/** thumb 热区宽度（视觉只有中间的 4px）。 */
export const OVERLAY_SCROLL_HIT_WIDTH = 12
/** thumb 淡入淡出时长，与 OpenCode `.scroll-view__thumb` 一致。 */
export const OVERLAY_SCROLL_FADE_MS = 200
/** thumb 颜色过渡时长，与 OpenCode `.scroll-view__thumb::after` 一致。 */
export const OVERLAY_SCROLL_COLOR_MS = 150

export interface OverlayThumbMetrics {
  /** 容器是否真的溢出；不溢出时不渲染 thumb。 */
  overflow: boolean
  /** thumb 长度（px）。 */
  size: number
  /** thumb 在轨道内的起始偏移（px），已含 track padding。 */
  start: number
}

/**
 * 由指针位置反推容器应滚动到的位置（OpenCode `thumbScrollOffset`）。
 * 纯函数，便于单测。
 */
export function scrollOffsetFromThumbPointer(input: {
  /** 指针相对轨道起点的位置（px）。 */
  pointer: number
  /** 按下时指针落在 thumb 内的偏移（px）。 */
  grabOffset: number
  /** 轨道长度（px），一般等于容器 clientHeight。 */
  clientSize: number
  /** 内容总长度（px）。 */
  scrollSize: number
  /** thumb 长度（px）。 */
  thumbSize: number
  /** 用于计算最大滚动量的视口长度，默认等于 clientSize。 */
  scrollClientSize?: number
}): number {
  const padding = OVERLAY_SCROLL_TRACK_PADDING
  const maxThumbStart = input.clientSize - padding * 2 - input.thumbSize
  if (maxThumbStart <= 0) return 0

  const thumbStart = Math.max(0, Math.min(input.pointer - input.grabOffset - padding, maxThumbStart))
  const progress = thumbStart / maxThumbStart
  const scrollClientSize = input.scrollClientSize ?? input.clientSize

  return progress * Math.max(0, input.scrollSize - scrollClientSize)
}

/** 由容器几何算出 thumb 的长度与位置。纯函数，便于单测。 */
export function computeThumbMetrics(input: {
  clientSize: number
  scrollSize: number
  scrollOffset: number
  /** thumb 挂载容器的高度；缺省用 clientSize。 */
  mountSize?: number
}): OverlayThumbMetrics {
  const padding = OVERLAY_SCROLL_TRACK_PADDING
  const trackSize = Math.max(0, (input.mountSize ?? input.clientSize) - padding * 2)
  const maxScroll = input.scrollSize - input.clientSize

  if (trackSize <= 0 || maxScroll <= 0) {
    return { overflow: false, size: 0, start: 0 }
  }

  const size = Math.min(trackSize, Math.max((input.clientSize / input.scrollSize) * trackSize, OVERLAY_SCROLL_MIN_THUMB))
  const maxStart = trackSize - size
  const start = padding + (input.scrollOffset / maxScroll) * maxStart

  return { overflow: true, size, start }
}

export interface UseOverlayScrollbarOptions {
  /** 滚动容器。 */
  container: Ref<HTMLElement | null>
  /** thumb 挂载容器（需 position: relative）；缺省用滚动容器自身。 */
  mount?: Ref<HTMLElement | null>
  /** hover 容器时是否保持 thumb 显示。默认 true。 */
  hoverReveals?: boolean
}

/**
 * 把一个滚动容器接到自绘 thumb 上。返回 thumb 的响应式几何与拖拽/轨道点击处理函数。
 *
 * 用法：把 `metrics` / `visible` / `dragging` 绑到模板，把 `onThumbPointerDown`、
 * `onTrackPointerDown` 绑到 thumb 与轨道元素上。
 */
export function useOverlayScrollbar(options: UseOverlayScrollbarOptions) {
  const metrics = ref<OverlayThumbMetrics>({ overflow: false, size: 0, start: 0 })
  const visible = ref(false)
  const dragging = ref(false)
  const hovered = ref(false)

  let idleTimer: number | null = null
  let resizeObserver: ResizeObserver | null = null
  let drag: { pointerId: number; grabOffset: number } | null = null
  let cleanups: Array<() => void> = []

  const clearIdleTimer = () => {
    if (idleTimer !== null) {
      window.clearTimeout(idleTimer)
      idleTimer = null
    }
  }

  /** hover 模式下容器被 hover 期间保持显示。 */
  const applyVisibility = () => {
    visible.value = dragging.value || hovered.value || idleTimer !== null
  }

  const readMetrics = () => {
    const el = options.container.value
    if (!el) {
      metrics.value = { overflow: false, size: 0, start: 0 }
      return
    }
    metrics.value = computeThumbMetrics({
      clientSize: el.clientHeight,
      scrollSize: el.scrollHeight,
      scrollOffset: el.scrollTop,
      mountSize: options.mount?.value?.clientHeight
    })
  }

  const onScroll = () => {
    readMetrics()
    clearIdleTimer()
    applyVisibility()
    idleTimer = window.setTimeout(() => {
      idleTimer = null
      applyVisibility()
    }, OVERLAY_SCROLL_IDLE_MS)
  }

  const onPointerEnter = () => {
    hovered.value = true
    readMetrics()
    applyVisibility()
  }

  const onPointerLeave = () => {
    hovered.value = false
    applyVisibility()
  }

  /** 按下 thumb：记录抓取偏移并接管后续指针事件。 */
  const onThumbPointerDown = (event: PointerEvent) => {
    const el = options.container.value
    if (!el || !metrics.value.overflow) return

    event.preventDefault()
    event.stopPropagation()

    const rect = (event.currentTarget as HTMLElement).getBoundingClientRect()
    drag = { pointerId: event.pointerId, grabOffset: event.clientY - rect.top }
    dragging.value = true

    const target = event.currentTarget as HTMLElement
    target.setPointerCapture?.(event.pointerId)
    target.addEventListener('pointermove', onDragMove)
    target.addEventListener('pointerup', onDragEnd)
    target.addEventListener('pointercancel', onDragEnd)
  }

  const onDragMove = (event: PointerEvent) => {
    const el = options.container.value
    if (!el || !drag || drag.pointerId !== event.pointerId) return

    const mountRect = (options.mount?.value ?? el).getBoundingClientRect()
    el.scrollTop = scrollOffsetFromThumbPointer({
      pointer: event.clientY - mountRect.top,
      grabOffset: drag.grabOffset,
      clientSize: mountRect.height,
      scrollSize: el.scrollHeight,
      thumbSize: metrics.value.size,
      scrollClientSize: el.clientHeight
    })
  }

  const onDragEnd = (event: PointerEvent) => {
    const target = event.currentTarget as HTMLElement
    target.removeEventListener('pointermove', onDragMove)
    target.removeEventListener('pointerup', onDragEnd)
    target.removeEventListener('pointercancel', onDragEnd)
    target.releasePointerCapture?.(event.pointerId)
    drag = null
    dragging.value = false
    // 松手后沿用 idle 时序自然淡出，而不是立刻消失。
    clearIdleTimer()
    idleTimer = window.setTimeout(() => {
      idleTimer = null
      applyVisibility()
    }, OVERLAY_SCROLL_IDLE_MS)
    applyVisibility()
  }

  /** 点击轨道空白处：把 thumb 中心移到点击位置。 */
  const onTrackPointerDown = (event: PointerEvent) => {
    const el = options.container.value
    if (!el || !metrics.value.overflow) return
    if (event.target !== event.currentTarget) return

    const mountRect = (options.mount?.value ?? el).getBoundingClientRect()
    el.scrollTop = scrollOffsetFromThumbPointer({
      pointer: event.clientY - mountRect.top,
      grabOffset: metrics.value.size / 2,
      clientSize: mountRect.height,
      scrollSize: el.scrollHeight,
      thumbSize: metrics.value.size,
      scrollClientSize: el.clientHeight
    })
  }

  const attach = () => {
    const el = options.container.value
    if (!el) return

    readMetrics()
    el.addEventListener('scroll', onScroll, { passive: true })
    if (options.hoverReveals !== false) {
      el.addEventListener('pointerenter', onPointerEnter)
      el.addEventListener('pointerleave', onPointerLeave)
    }

    // 内容高度变化（流式输出、折叠展开）不会触发 scroll，必须单独观测。
    resizeObserver = new ResizeObserver(() => readMetrics())
    resizeObserver.observe(el)
    for (const child of Array.from(el.children)) resizeObserver.observe(child)

    cleanups.push(() => {
      el.removeEventListener('scroll', onScroll)
      el.removeEventListener('pointerenter', onPointerEnter)
      el.removeEventListener('pointerleave', onPointerLeave)
      resizeObserver?.disconnect()
      resizeObserver = null
    })
  }

  const detach = () => {
    for (const fn of cleanups) fn()
    cleanups = []
    clearIdleTimer()
    drag = null
    dragging.value = false
    hovered.value = false
    visible.value = false
  }

  watch(() => options.container.value, (el, prev) => {
    if (prev === el) return
    detach()
    if (el) attach()
  }, { immediate: true, flush: 'post' })

  onUnmounted(detach)

  return {
    metrics,
    visible,
    dragging,
    onThumbPointerDown,
    onTrackPointerDown,
    /** 外部改动内容后手动重算（例如折叠块展开）。 */
    measure: readMetrics
  }
}

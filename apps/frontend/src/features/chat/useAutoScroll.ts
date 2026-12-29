import { onUnmounted, ref, watch, type Ref } from 'vue'
import {
  createAutoScrollState,
  END_EPSILON,
  selectOverflowAnchor,
  selectPausesOnSelection,
  selectUserScrolled,
  SETTLE_MS,
  transitionAutoScroll,
  type AutoScrollEffect,
  type AutoScrollEvent,
  type AutoScrollState
} from './autoScrollMachine'

/**
 * 自动跟随滚动 —— 移植自 OpenCode `packages/ui/src/hooks/create-auto-scroll.tsx`。
 *
 * 与「每帧硬贴底」「阻尼追赶」的区别（也是 OpenCode 手感顺滑的真正来源）：
 * - pin 发生在 ResizeObserver 回调里（布局之后、绘制之前），内容长高与视口贴底在同一帧完成，
 *   看不到「先跳上去、再追回来」的二次运动。
 * - 自己写入的 scrollTop 记为 `flight`，紧随的 scroll 事件不会被误判成用户接管；
 *   内容在两次事件之间又长了，就再 pin 一次追上。
 * - 只有用户意图（滚轮上滚、选中文本）才暂停；滚到底自动恢复。
 * - 任务结束后有 300ms 的 settling 尾巴，吸收收尾阶段的高度变化。
 *
 * 用法：
 * ```ts
 * const auto = useAutoScroll({ container: messagesRef, working: () => store.isStreaming })
 * ```
 * 滚动容器建议带 `data-scrollable`，嵌套滚动区（工具输出、代码块、表格）也带上，
 * 这样在嵌套区里上滚不会被当成「离开跟随」。
 */

export interface UseAutoScrollOptions {
  /** 滚动容器。 */
  container: Ref<HTMLElement | null>
  /** 是否正在流式输出。任务结束进入 settling 尾巴。 */
  working: () => boolean
  /** 用户接管（暂停跟随）时回调，用于取消补间动画、显示「回到底部」。 */
  onUserInteracted?: () => void
  /** 判定「已到底」的容差（px），默认 10。 */
  bottomThreshold?: number
}

const canScroll = (el: HTMLElement) => el.scrollHeight - el.clientHeight > 1

/**
 * 写入滚动位置。统一走 `scrollTo`：部分宿主与测试桩把 `scrollTop` 定义成只读，
 * 直接赋值会抛 TypeError；`behavior: 'instant'` 压掉容器上可能存在的
 * CSS `scroll-behavior: smooth`，否则 pin 会被浏览器再套一层缓动。
 */
const setScrollTop = (el: HTMLElement, top: number) => {
  el.scrollTo({ top, behavior: 'instant' })
}

/** 元素自身能否在竖直方向滚动（用于识别嵌套滚动区）。 */
const isScrollableY = (el: HTMLElement) => {
  const overflowY = getComputedStyle(el).overflowY
  return (overflowY === 'auto' || overflowY === 'scroll' || overflowY === 'overlay')
    && el.scrollHeight - el.clientHeight > 1
}

export function useAutoScroll(options: UseAutoScrollOptions) {
  const state = ref<AutoScrollState>(createAutoScrollState(options.working()))
  const userScrolled = ref(false)

  let scroller: HTMLElement | null = null
  let attempts = 0
  let settleTimer: number | null = null
  let resizeObserver: ResizeObserver | null = null
  let cleanups: Array<() => void> = []
  /** 程序化动画（回底补间等）期间忽略 scroll 事件，避免被当成用户接管。 */
  let programmatic = false

  const run = (effect: AutoScrollEffect) => {
    if (effect.type === 'pin.bottom') {
      pin()
      return
    }
    if (effect.type === 'notify.interacted') {
      options.onUserInteracted?.()
      return
    }
    if (settleTimer !== null) window.clearTimeout(settleTimer)
    settleTimer = null
    if (effect.type === 'settle.stop') return
    const attempt = effect.attempt
    settleTimer = window.setTimeout(() => {
      settleTimer = null
      dispatch({ type: 'settle.elapsed', attempt })
    }, SETTLE_MS)
  }

  const dispatch = (event: AutoScrollEvent) => {
    const result = transitionAutoScroll(state.value, event)
    state.value = result.state
    userScrolled.value = selectUserScrolled(result.state)
    if (scroller) scroller.style.overflowAnchor = selectOverflowAnchor(result.state)
    result.effects.forEach(run)
  }

  const pin = () => {
    const el = scroller
    if (!el || !el.isConnected) return
    const before = el.scrollTop
    if (el.scrollHeight - el.clientHeight - before <= END_EPSILON) return

    setScrollTop(el, el.scrollHeight)
    const after = el.scrollTop
    // 浏览器只在位置真的变了时才排队 scroll 事件。
    if (Math.abs(after - before) <= END_EPSILON) return
    dispatch({ type: 'flight.started', top: after })
  }

  const pause = () => {
    const el = scroller
    if (!el || !el.isConnected) return
    dispatch({ type: 'pause', overflow: canScroll(el) })
  }

  /**
   * 滚轮上滚 = 用户意图 → 暂停跟随。
   * 例外：在嵌套滚动区里上滚（工具输出、代码块、表格）不算离开跟随，
   * 否则用户没法在流式输出时翻看中间内容。
   */
  const handleWheel = (event: WheelEvent) => {
    if (event.deltaY >= 0) return
    const target = event.target instanceof Element ? event.target : null
    if (target && scroller && scroller.contains(target)) {
      const declared = target.closest('[data-scrollable]')
      if (declared && declared !== scroller) return
      // 未显式声明时按实际几何兜底：目标到容器之间存在还能上滚的滚动区就不暂停。
      for (let node = target.parentElement; node && node !== scroller; node = node.parentElement) {
        if (node instanceof HTMLElement && node.scrollTop > 0 && isScrollableY(node)) return
      }
    }
    pause()
  }

  const handleScroll = () => {
    const el = scroller
    if (!el || !el.isConnected) return
    if (programmatic) return
    dispatch({
      type: 'scroll',
      overflow: canScroll(el),
      scrollTop: el.scrollTop,
      maxScroll: el.scrollHeight - el.clientHeight,
      threshold: options.bottomThreshold ?? 10
    })
  }

  /** 选中文本时暂停跟随（仅在内容还在动时生效），否则用户没法安心复制。 */
  const handleInteraction = () => {
    if (!selectPausesOnSelection(state.value)) return
    const selection = window.getSelection()
    if (!selection || selection.isCollapsed || selection.toString().length === 0) return
    pause()
  }

  const handleResize = () => {
    const el = scroller
    if (!el || !el.isConnected) return
    dispatch({ type: 'resize', overflow: canScroll(el) })
  }

  const attach = (el: HTMLElement) => {
    scroller = el
    el.style.overflowAnchor = selectOverflowAnchor(state.value)
    el.addEventListener('scroll', handleScroll, { passive: true })
    el.addEventListener('wheel', handleWheel, { passive: true })
    document.addEventListener('selectionchange', handleInteraction)

    // ResizeObserver 在布局之后、绘制之前回调；同一帧内贴底，看不到跳动。
    // 容器自身高度由 flex 决定不会变，必须同时观测子节点。
    if (typeof ResizeObserver !== 'undefined') {
      resizeObserver = new ResizeObserver(handleResize)
      resizeObserver.observe(el)
      for (const child of Array.from(el.children)) resizeObserver.observe(child)
    }

    cleanups.push(() => {
      el.removeEventListener('scroll', handleScroll)
      el.removeEventListener('wheel', handleWheel)
      document.removeEventListener('selectionchange', handleInteraction)
      resizeObserver?.disconnect()
      resizeObserver = null
    })

    dispatch({ type: 'scroller.changed', overflow: el.isConnected && canScroll(el) })
  }

  const detach = () => {
    for (const fn of cleanups) fn()
    cleanups = []
    if (settleTimer !== null) window.clearTimeout(settleTimer)
    settleTimer = null
    scroller = null
    programmatic = false
  }

  watch(() => options.container.value, (el, prev) => {
    if (el === prev) return
    if (prev) dispatch({ type: 'scroller.detached' })
    if (el) attach(el)
    else detach()
  }, { immediate: true, flush: 'post' })

  watch(options.working, (working) => {
    if (!working) attempts += 1
    dispatch({ type: 'working.changed', working, attempt: attempts })
  })

  onUnmounted(() => {
    dispatch({ type: 'disposed' })
    detach()
  })

  return {
    /** 用户是否已接管（脱离底部）。 */
    userScrolled,
    /** 强制回到底部并恢复跟随。 */
    resume: () => dispatch({ type: 'scroll.bottom', force: true }),
    /** 回到底部；处于暂停态时不会强行恢复（与 OpenCode 一致）。 */
    scrollToBottom: () => dispatch({ type: 'scroll.bottom', force: false }),
    /** 手动暂停跟随。 */
    pause,
    /** 内容长高时手动请求贴底（内容未触发尺寸变化、或子节点被替换时用）。 */
    notifyContentGrew: handleResize,
    /** 重新观测子节点并测量（消息列表整体被替换后用）。 */
    reobserve: () => {
      if (!resizeObserver || !scroller) return
      for (const child of Array.from(scroller.children)) resizeObserver.observe(child)
      handleResize()
    },
    /** 进入程序化滚动区间：期间忽略 scroll 事件。 */
    beginProgrammatic: () => {
      programmatic = true
    },
    /** 结束程序化滚动区间，并按当前几何重新判定（动画正常结束、回到贴底时调用）。 */
    endProgrammatic: () => {
      programmatic = false
      handleScroll()
    },
    /** 只清掉程序化标记，不重新判定（动画被用户打断时调用，避免二次 dispatch）。 */
    clearProgrammatic: () => {
      programmatic = false
    }
  }
}

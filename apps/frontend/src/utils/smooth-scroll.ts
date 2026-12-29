/**
 * 平滑滚动工具：给「瞬移」换成带缓动的滚动。
 *
 * 只服务离散跳转（回到底部按钮、minimap 定位）：固定时长 + easeOutCubic，到点即止。
 * 流式跟随不走动画 —— 由 features/chat/useAutoScroll 的状态机在
 * ResizeObserver 回调里同帧贴底（OpenCode 方案），看不到二次运动。
 */

/** 标准 easeOutCubic：起步快、收尾稳，适合离散跳转。 */
export function easeOutCubic(t: number): number {
  const clamped = Math.max(0, Math.min(1, t))
  return 1 - (1 - clamped) ** 3
}

/** 用户开了「减少动态效果」时一律瞬移，不做动画。 */
export function prefersReducedMotion(): boolean {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return false
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

export interface TweenScrollOptions {
  /** 动画时长（ms）。默认 320。 */
  duration?: number
  /** 缓动函数，默认 easeOutCubic。 */
  easing?: (t: number) => number
  /** 距离小于该值就直接落位，避免为 1px 启动动画。默认 2。 */
  minDistance?: number
  /** 落位完成时回调（直接落位与动画结束都会触发；被 cancel 打断不触发）。 */
  onDone?: () => void
}

/**
 * 写入滚动位置。
 *
 * 统一走 `scrollTo` 而不是直接赋值 `scrollTop`：部分宿主（以及测试桩）把 `scrollTop`
 * 定义成只读，赋值会抛 TypeError。`behavior: 'instant'` 用于压掉容器上可能存在的
 * CSS `scroll-behavior: smooth`，否则补间会被浏览器再套一层缓动。
 */
function setScrollTop(container: HTMLElement, top: number) {
  container.scrollTo({ top, behavior: 'instant' })
}

/**
 * 离散跳转的补间滚动器。同一容器上重复调用会接管上一次动画。
 */
export function createTweenScroller(container: HTMLElement) {
  let frame: number | null = null

  const cancel = () => {
    if (frame !== null) {
      window.cancelAnimationFrame(frame)
      frame = null
    }
  }

  const scrollTo = (top: number, options: TweenScrollOptions = {}) => {
    cancel()

    const target = Math.max(0, Math.min(top, container.scrollHeight - container.clientHeight))
    const start = container.scrollTop
    const distance = target - start
    const minDistance = options.minDistance ?? 2

    if (prefersReducedMotion() || Math.abs(distance) < minDistance) {
      setScrollTop(container, target)
      options.onDone?.()
      return
    }

    const duration = options.duration ?? 320
    const easing = options.easing ?? easeOutCubic
    const startedAt = performance.now()

    const step = (now: number) => {
      const progress = Math.min(1, (now - startedAt) / duration)
      setScrollTop(container, start + distance * easing(progress))
      if (progress < 1) {
        frame = window.requestAnimationFrame(step)
        return
      }
      frame = null
      options.onDone?.()
    }

    frame = window.requestAnimationFrame(step)
  }

  return { scrollTo, cancel }
}

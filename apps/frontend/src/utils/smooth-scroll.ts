/**
 * 平滑滚动工具：给「瞬移」和「每帧硬贴底」换成带缓动的滚动。
 *
 * 两类场景需要不同的曲线：
 * - 离散跳转（回到底部、minimap 定位）：固定时长 + easeOutCubic，到点即止。
 * - 流式跟随：目标持续移动，用指数阻尼（damped follow）逼近，目标变了也不用重启动画。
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
      return
    }

    const duration = options.duration ?? 320
    const easing = options.easing ?? easeOutCubic
    const startedAt = performance.now()

    const step = (now: number) => {
      const progress = Math.min(1, (now - startedAt) / duration)
      setScrollTop(container, start + distance * easing(progress))
      frame = progress < 1 ? window.requestAnimationFrame(step) : null
    }

    frame = window.requestAnimationFrame(step)
  }

  return { scrollTo, cancel }
}

export interface DampedFollowerOptions {
  /**
   * 每帧逼近比例（0-1）。越大跟得越紧，0.18 左右是「看得出缓动但不拖沓」的范围。
   */
  factor?: number
  /** 距离小于该值就直接贴底并停止。默认 0.5。 */
  settleThreshold?: number
}

/**
 * 流式跟随器：目标持续移动时，用指数阻尼逼近而不是每帧硬贴。
 *
 * 与补间不同，它不关心「动画进行到哪」，只关心「当前离目标多远」，
 * 所以流式输出时目标一路变远也无需重启，天然连续。
 */
export function createDampedFollower(container: HTMLElement, options: DampedFollowerOptions = {}) {
  const factor = options.factor ?? 0.18
  const settleThreshold = options.settleThreshold ?? 0.5

  let frame: number | null = null

  const cancel = () => {
    if (frame !== null) {
      window.cancelAnimationFrame(frame)
      frame = null
    }
  }

  const step = () => {
    const target = container.scrollHeight - container.clientHeight
    const distance = target - container.scrollTop

    if (Math.abs(distance) < settleThreshold) {
      setScrollTop(container, target)
      frame = null
      return
    }

    setScrollTop(container, container.scrollTop + distance * factor)
    frame = window.requestAnimationFrame(step)
  }

  /** 请求贴底。已在跟随中则不重复启动 —— 目标变化由每帧重读自然吸收。 */
  const follow = () => {
    if (prefersReducedMotion()) {
      setScrollTop(container, container.scrollHeight)
      return
    }
    if (frame !== null) return
    frame = window.requestAnimationFrame(step)
  }

  /** 立刻贴底，不做动画（首屏加载、历史切换用）。 */
  const snap = () => {
    cancel()
    setScrollTop(container, container.scrollHeight)
  }

  return { follow, snap, cancel, get active() { return frame !== null } }
}

import { onBeforeUnmount, ref, watch, type Ref } from 'vue'

/**
 * Tween a numeric ref toward a target so metric changes read as movement rather
 * than a silent repaint.
 *
 * Only the displayed digits animate — the underlying prop is still the source of
 * truth, and the composable settles exactly on the target. Under
 * prefers-reduced-motion it jumps straight to the value.
 *
 * @param source   Reactive number to follow.
 * @param duration Tween length in ms. Keep in the 400-900ms range; longer reads
 *                 as lag on a dashboard that polls.
 */
export function useCountUp(source: Ref<number> | (() => number), duration = 600) {
  const display = ref(0)
  let frame: number | undefined

  const read = (): number => {
    const value = typeof source === 'function' ? source() : source.value
    return Number.isFinite(value) ? value : 0
  }

  display.value = read()

  const prefersReducedMotion = (): boolean =>
    typeof window !== 'undefined' && typeof window.matchMedia === 'function'
      ? window.matchMedia('(prefers-reduced-motion: reduce)').matches
      : false

  const stop = () => {
    if (frame !== undefined) {
      window.cancelAnimationFrame(frame)
      frame = undefined
    }
  }

  const run = (from: number, to: number) => {
    stop()
    if (from === to || prefersReducedMotion() || typeof window === 'undefined') {
      display.value = to
      return
    }
    const start = window.performance.now()
    const step = (now: number) => {
      const elapsed = now - start
      const t = Math.min(1, elapsed / duration)
      // Ease-out cubic: fast initial movement, gentle settle on the final digits.
      const eased = 1 - Math.pow(1 - t, 3)
      display.value = from + (to - from) * eased
      if (t < 1) {
        frame = window.requestAnimationFrame(step)
      } else {
        frame = undefined
        display.value = to
      }
    }
    frame = window.requestAnimationFrame(step)
  }

  watch(read, to => run(display.value, to), { immediate: true })
  onBeforeUnmount(stop)

  return display
}

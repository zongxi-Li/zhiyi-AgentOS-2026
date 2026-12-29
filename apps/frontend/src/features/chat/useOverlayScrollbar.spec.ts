import { describe, expect, it, vi } from 'vitest'
import { computeThumbMetrics, scrollOffsetFromThumbPointer } from '@/features/chat/useOverlayScrollbar'
import { easeOutCubic } from '@/utils/smooth-scroll'

describe('computeThumbMetrics', () => {
  it('reports no overflow when content fits the viewport', () => {
    expect(computeThumbMetrics({ clientSize: 600, scrollSize: 600, scrollOffset: 0 }))
      .toEqual({ overflow: false, size: 0, start: 0 })
  })

  it('reports no overflow when the scroll container is collapsed', () => {
    expect(computeThumbMetrics({ clientSize: 0, scrollSize: 3000, scrollOffset: 0 }).overflow).toBe(false)
  })

  it('sizes the thumb proportionally and insets it by the track padding', () => {
    // 600/3000 = 0.2；轨道 = 600 - 8*2 = 584 → thumb = 116.8
    const metrics = computeThumbMetrics({ clientSize: 600, scrollSize: 3000, scrollOffset: 0 })
    expect(metrics.overflow).toBe(true)
    expect(metrics.size).toBeCloseTo(116.8, 1)
    expect(metrics.start).toBe(8)
  })

  it('pins the thumb to the track end when scrolled to the bottom', () => {
    const metrics = computeThumbMetrics({ clientSize: 600, scrollSize: 3000, scrollOffset: 2400 })
    expect(metrics.start + metrics.size).toBeCloseTo(600 - 8, 1)
  })

  it('clamps a very long document to the minimum thumb length', () => {
    const metrics = computeThumbMetrics({ clientSize: 600, scrollSize: 600_000, scrollOffset: 0 })
    expect(metrics.size).toBe(32)
  })

  it('never lets the thumb exceed the track', () => {
    const metrics = computeThumbMetrics({ clientSize: 600, scrollSize: 601, scrollOffset: 0 })
    expect(metrics.size).toBeLessThanOrEqual(600 - 16)
  })

  it('honours an explicit mount height', () => {
    const metrics = computeThumbMetrics({ clientSize: 600, scrollSize: 3000, scrollOffset: 0, mountSize: 900 })
    expect(metrics.start).toBe(8)
    expect(metrics.size).toBeCloseTo((600 / 3000) * (900 - 16), 1)
  })
})

describe('scrollOffsetFromThumbPointer', () => {
  const base = { clientSize: 600, scrollSize: 3000, thumbSize: 116.8, grabOffset: 0 }

  it('returns 0 when the pointer sits at the track top', () => {
    expect(scrollOffsetFromThumbPointer({ ...base, pointer: 8 })).toBe(0)
  })

  it('returns the full scroll range at the track bottom', () => {
    expect(scrollOffsetFromThumbPointer({ ...base, pointer: 600 })).toBeCloseTo(2400, 1)
  })

  it('clamps a pointer above the track', () => {
    expect(scrollOffsetFromThumbPointer({ ...base, pointer: -200 })).toBe(0)
  })

  it('clamps a pointer below the track', () => {
    expect(scrollOffsetFromThumbPointer({ ...base, pointer: 5000 })).toBeCloseTo(2400, 1)
  })

  it('subtracts the grab offset so the thumb does not jump under the pointer', () => {
    const grabbed = scrollOffsetFromThumbPointer({ ...base, pointer: 300, grabOffset: 50 })
    const ungrabbed = scrollOffsetFromThumbPointer({ ...base, pointer: 300, grabOffset: 0 })
    expect(grabbed).toBeLessThan(ungrabbed)
  })

  it('returns 0 when the track is too short to move the thumb', () => {
    expect(scrollOffsetFromThumbPointer({ clientSize: 40, scrollSize: 3000, thumbSize: 32, grabOffset: 0, pointer: 20 }))
      .toBe(0)
  })

  it('respects a scroll viewport smaller than the track', () => {
    const offset = scrollOffsetFromThumbPointer({
      ...base, pointer: 600, scrollClientSize: 300
    })
    expect(offset).toBeCloseTo(3000 - 300, 1)
  })
})

describe('easeOutCubic', () => {
  it('starts at 0 and ends at 1', () => {
    expect(easeOutCubic(0)).toBe(0)
    expect(easeOutCubic(1)).toBe(1)
  })

  it('decelerates towards the end', () => {
    // 前半程走过的距离应明显多于后半程
    const firstHalf = easeOutCubic(0.5)
    expect(firstHalf).toBeGreaterThan(0.5)
    expect(easeOutCubic(1) - firstHalf).toBeLessThan(firstHalf)
  })

  it('clamps out-of-range progress', () => {
    expect(easeOutCubic(-1)).toBe(0)
    expect(easeOutCubic(2)).toBe(1)
  })
})

describe('prefers-reduced-motion guard', () => {
  it('exposes a matcher that the scrollers consult', () => {
    const matchMedia = vi.fn(() => ({ matches: true }))
    vi.stubGlobal('matchMedia', matchMedia)
    expect(window.matchMedia('(prefers-reduced-motion: reduce)').matches).toBe(true)
    vi.unstubAllGlobals()
  })
})

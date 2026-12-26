import { describe, expect, it } from 'vitest'
import {
  CHAT_MINIMAP_BOTTOM_PADDING, CHAT_MINIMAP_MAX_NODE_GAP, CHAT_MINIMAP_PADDING,
  findNearestMinimapIndex, layoutMinimapNodes, type MinimapNode
} from './useChatMinimap'
import type { ChatTurn } from './turns'

const node = (index: number): MinimapNode => ({
  ...({
    index, userMessageId: index + 1, userText: `问题 ${index + 1}`, assistants: [], toolCount: 0
  } satisfies ChatTurn),
  anchorTop: index * 100
})

describe('layoutMinimapNodes', () => {
  it('returns an empty layout without turns', () => {
    const layout = layoutMinimapNodes([], 600)
    expect(layout.nodes).toEqual([])
    expect(layout.gap).toBe(CHAT_MINIMAP_MAX_NODE_GAP)
    expect(layout.fillsHeight).toBe(false)
    expect(findNearestMinimapIndex(layout, 600, 0.5)).toBeNull()
  })

  it('pins a single turn near the top and leaves the rest of the rail empty', () => {
    const layout = layoutMinimapNodes([node(0)], 600)
    expect(layout.nodes).toHaveLength(1)
    expect(layout.nodes[0]!.topRatio).toBeCloseTo(CHAT_MINIMAP_PADDING / 600)
    expect(layout.gap).toBe(CHAT_MINIMAP_MAX_NODE_GAP)
    expect(layout.fillsHeight).toBe(false)
    expect(findNearestMinimapIndex(layout, 600, 0.01)).toBe(0)
    expect(findNearestMinimapIndex(layout, 600, 0.5)).toBeNull()
  })

  it('keeps few turns at the maximum gap from the top', () => {
    const layout = layoutMinimapNodes([node(0), node(1), node(2)], 600)
    expect(layout.gap).toBe(MAX_GAP())
    expect(layout.fillsHeight).toBe(false)
    expect(layout.nodes.map(item => Math.round(item.topRatio * 600))).toEqual([
      CHAT_MINIMAP_PADDING,
      CHAT_MINIMAP_PADDING + CHAT_MINIMAP_MAX_NODE_GAP,
      CHAT_MINIMAP_PADDING + CHAT_MINIMAP_MAX_NODE_GAP * 2
    ])
    expect(findNearestMinimapIndex(layout, 600, 62 / 600)).toBe(1)
    // Between nodes, farther than the hit radius from both: nothing is nearest.
    expect(findNearestMinimapIndex(layout, 600, 300 / 600)).toBeNull()
  })

  it('spreads many turns over the usable height, stopping above the lock button', () => {
    const nodes = Array.from({ length: 15 }, (_, index) => node(index))
    const layout = layoutMinimapNodes(nodes, 600)
    const usable = 600 - CHAT_MINIMAP_PADDING - CHAT_MINIMAP_BOTTOM_PADDING
    expect(layout.fillsHeight).toBe(true)
    expect(layout.gap).toBeCloseTo(usable / 14)
    expect(layout.nodes[14]!.topRatio).toBeCloseTo((CHAT_MINIMAP_PADDING + usable) / 600)
    expect(findNearestMinimapIndex(layout, 600, 0)).toBe(0)
    expect(findNearestMinimapIndex(layout, 600, 1)).toBe(14)
    expect(findNearestMinimapIndex(layout, 600, 0.5)).not.toBeNull()
  })

  it('rejects empty layouts and zero heights', () => {
    const layout = layoutMinimapNodes([node(0), node(1)], 0)
    expect(layout.gap).toBe(0)
    expect(findNearestMinimapIndex(layout, 0, 0.5)).toBeNull()
  })
})

const MAX_GAP = () => CHAT_MINIMAP_MAX_NODE_GAP

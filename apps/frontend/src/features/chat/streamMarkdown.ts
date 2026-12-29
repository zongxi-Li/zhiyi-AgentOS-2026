import type { ObjectDirective } from 'vue'
import { renderMarkdownBlocks } from '@/utils/markdown'

export interface Reply {
  text: string
  live: boolean
  interrupted?: boolean
  id: string | number
}

// Adapt OpenCode's line_reveal/drip pacing to JS string offsets and the actual
// display refresh rate. Only the presentation cursor lags behind received text.
const clamp = (n: number, low: number, high: number) => Math.max(low, Math.min(high, n))

function boundary(text: string, n: number) {
  let end = Math.floor(n)
  if (end < text.length && /[\uD800-\uDBFF]/.test(text[end - 1])) end--
  return end
}

// Keep a dangling marker off screen briefly. The full source is always used on
// completion, and literal markers are released after a quiet interval.
function visibleEnd(text: string, cursor: number, shown: number, quiet: number) {
  const end = boundary(text, cursor)
  if (quiet >= 180) return end
  const tail = text.slice(Math.max(0, end - 280), end)
  const row = tail.slice(tail.lastIndexOf('\n') + 1)
  if (row.startsWith('|') && row.length < 280 && end - row.length >= shown) return end - row.length
  const marker = /(?:^|\n)(?:#{1,6}|[-+>]) *$|[*`]+$/.exec(tail)
  if (!marker) return end
  const start = end - marker[0].length
  // A matching closing marker should become visible immediately.
  if (start > 0 && !/\s/.test(text[start - 1]) && !marker[0].startsWith('\n')) return end
  return Math.max(shown, start)
}

// Close only unambiguous constructs in the preview, never in the stored
// message. In particular, code being typed must not turn into headings/lists.
function preview(source: string) {
  const fence = '```'
  if (source.includes(fence) && (source.split(fence).length % 2 === 0)) {
    const start = source.lastIndexOf(fence)
    if (start && source[start - 1] !== '\n') return source
    if (source.indexOf('\n', start) < 0) return source.slice(0, start)
    return source.replace(/`{1,2}$/, '') + fence
  }
  const line = source.slice(source.lastIndexOf('\n') + 1)
  if (line.includes('`') && !line.includes('``')) {
    if (line.split('`').length % 2 === 0 && !line.endsWith('`')) return source + '`'
  } else if (line.includes('**') && !line.includes('***') && line.split('**').length % 2 === 0
    && /\*\*[^*\s][^*]*\*?$/.test(line)) {
    return source + (line.endsWith('*') ? '*' : '**')
  }
  return source
}

function patch(el: HTMLElement, before: string[], after: string[]) {
  let keep = 0
  while (keep < before.length && before[keep] === after[keep]) keep++
  if (keep === before.length && keep === after.length && (keep || !el.hasChildNodes())) return
  // A growing plain paragraph can keep its text node and the user's selection.
  if (keep === before.length - 1 && after.length === before.length && el.childElementCount === before.length) {
    const tail = el.lastElementChild
    const old = before[keep]
    const next = after[keep]
    if (tail?.tagName === 'P' && tail.childNodes.length === 1 && tail.firstChild?.nodeType === Node.TEXT_NODE
      && old.endsWith('</p>') && next.endsWith('</p>') && next.startsWith(old.slice(0, -4))) {
      const added = next.slice(old.length - 4, -4)
      if (!/[<&]/.test(added)) {
        const node = tail.firstChild as Text
        node.appendData(added)
        return
      }
    }
  }
  // Each top-level block has one element, separated by a newline. Unexpected
  // browser normalization (e.g. invalid nesting) invalidates that assumption.
  if (!keep || el.childElementCount !== before.length) {
    el.innerHTML = after.join('\n')
    return
  }
  const last = el.children[keep - 1]
  while (el.lastChild && el.lastChild !== last) el.lastChild.remove()
  if (keep < after.length) el.insertAdjacentHTML('beforeend', '\n' + after.slice(keep).join('\n'))
}

function createView(el: HTMLElement) {
  let current: Reply | undefined
  let blocks: string[] = []
  let provisional = false
  let frame: number | undefined
  let cursor = 0, shown = 0, arrival = 0, tick = 0
  let interval = 0.06, incoming = 60, speed = 60
  let drain: { start: number; from: number } | undefined

  function paint(end: number) {
    const source = current!.text.slice(0, end)
    const pacing = (current!.live && !current!.interrupted) || end < current!.text.length
    const display = pacing ? preview(source) : source
    provisional = display !== source
    const next = renderMarkdownBlocks(display)
    patch(el, blocks, next)
    blocks = pacing ? next : []
    shown = end
  }

  function stop() {
    if (frame !== undefined) cancelAnimationFrame(frame)
    frame = undefined
  }

  function schedule() {
    if (frame === undefined && shown < current!.text.length) frame = requestAnimationFrame(step)
  }

  function step() {
    frame = undefined
    const now = performance.now()
    const gap = now - tick
    tick = now
    const { text } = current!
    const size = text.length
    if (gap > 250 || document.hidden) cursor = size
    else if (drain) cursor = drain.from + (size - drain.from) * Math.min(1, (now - drain.start) / 90)
    else {
      const dt = clamp(gap / 1000, 0, 0.14)
      const backlog = size - cursor
      const reserve = incoming * clamp(interval * 0.65, 0.025, 0.14)
      const tau = clamp(interval * 1.45, 0.075, 0.26)
      const target = backlog >= reserve
        ? incoming + (backlog - reserve) / tau
        : Math.max(18, incoming * backlog / Math.max(8, reserve), backlog / tau)
      speed += (target - speed) * (1 - Math.exp(-dt / (target > speed ? 0.065 : 0.14)))
      cursor = Math.min(size, cursor + speed * dt)
    }
    const end = drain || gap > 250 || document.hidden
      ? boundary(text, cursor) : visibleEnd(text, cursor, shown, now - arrival)
    if (end > shown) paint(end)
    schedule()
  }

  function update(next: Reply) {
    const prev = current
    const { text, live, interrupted } = next
    if (prev && prev.id === next.id && prev.text === text && prev.live === live && prev.interrupted === interrupted) return
    current = next
    const now = performance.now()
    const append = prev?.live && prev.id === next.id && text.startsWith(prev.text)
    if (interrupted || document.hidden || typeof requestAnimationFrame !== 'function'
      || window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
      || (!append && (prev || !live || text.length > 256))) {
      stop()
      drain = undefined
      tick = arrival = now
      cursor = text.length
      paint(text.length)
      return
    }
    if (!append) {
      tick = arrival = now
      incoming = speed = clamp(text.length / 0.08, 45, 220)
      cursor = Math.min(6, text.length)
      paint(visibleEnd(text, cursor, 0, 0))
    } else if (!live) {
      drain = { start: now, from: shown }
      if (shown === text.length) {
        if (provisional) paint(shown)
        blocks = []
      }
    } else {
      const gap = clamp((now - arrival) / 1000, 0.016, 0.35)
      const rate = clamp((text.length - prev.text.length) / gap, 12, 1600)
      incoming += (rate - incoming) * (1 - Math.exp(-gap / 0.28))
      interval = interval * 0.65 + gap * 0.35
      arrival = now
      if (frame === undefined) tick = now
    }
    schedule()
  }
  return { update, stop }
}

const views = new WeakMap<HTMLElement, ReturnType<typeof createView>>()

export const vStreamMarkdown: ObjectDirective<HTMLElement, Reply> = {
  mounted(el, { value }) {
    const view = createView(el)
    views.set(el, view)
    view.update(value)
  },
  updated(el, { value }) { views.get(el)?.update(value) },
  beforeUnmount(el) {
    views.get(el)?.stop()
    views.delete(el)
  },
}

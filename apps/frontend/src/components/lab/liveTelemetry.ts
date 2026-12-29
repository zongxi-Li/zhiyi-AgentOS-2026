// lab.sample v1: 14 counters, eight (domain, ticks) pairs, six (source, target, count) triples.
export function decodeTelemetry(sample: object) {
  const s = sample as Record<string, unknown>
  const v = s.telemetry_v1
  if (!Array.isArray(v) || v.length !== 48 || !v.every(n => Number.isSafeInteger(n) && n >= 0)) return
  const [agents, running, ready, blocked, shared, pages, saved, messages, boosts, grants, revokes,
    beats, splits, wakes] = v
  if (shared > pages || saved > shared) return
  const ticks = new Map<number, number>()
  for (let i = 14; i < 30; i += 2) {
    if (i > 14 && !v[i]) continue
    ticks.set(v[i], v[i + 1])
  }
  const edges = []
  for (let i = 30; i < 48; i += 3) {
    if (v[i + 2]) edges.push({ from: v[i], to: v[i + 1], count: v[i + 2] })
  }
  return {
    key: [s.boot_id, s.domain_id, s.generation, s.hz].join('/'),
    time: Number(s.uptime_ms), hz: Number(s.hz), ticks, edges,
    agents, running, ready, blocked, shared, pages, saved, messages, boosts, grants, revokes, beats, splits, wakes
  }
}

export type Frame = NonNullable<ReturnType<typeof decodeTelemetry>>

export function intervalStats(prev: Frame, next: Frame) {
  const ms = next.time - prev.time
  if (prev.key !== next.key || ms <= 0 || !(next.hz > 0) || next.messages < prev.messages) return
  const cpu = new Map<number, number>()
  for (const [id, ticks] of next.ticks) {
    // An evicted domain starts again at zero. Never subtract unrelated slot occupants.
    const old = prev.ticks.get(id) ?? 0
    const delta = ticks < old ? ticks : ticks - old
    cpu.set(id, delta * 100000 / (next.hz * ms))
  }
  return { cpu, rate: (next.messages - prev.messages) * 1000 / ms, ms }
}

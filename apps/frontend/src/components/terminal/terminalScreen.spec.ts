import { expect, it, vi } from 'vitest'
import { replay } from './terminalScreen'

it('keeps the PowerShell prompt and wrapped suggestion together across panel sizes', async () => {
  // jsdom has no canvas for xterm's optional color probe.
  const canvas = vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null)
  const { Terminal } = await import('@xterm/xterm').finally(() => canvas.mockRestore())
  const term = new Terminal({ cols: 80, rows: 24, windowsPty: { backend: 'conpty' } })
  try {
    const session = { id: 'test', profileId: 'pwsh', profileName: 'PowerShell', pid: 1, cwd: '.', createdAt: '',
      state: 'running' as const, exitCode: null, cols: 40, rows: 10 }
    await replay(term, { session, cursor: 3, truncated: false, chunks: [
      { sequence: 1, cols: 85, rows: 45, data: '\x1b[2J\x1b[H' + '\r\n'.repeat(44) + '\x1b[H' },
      { sequence: 2, cols: 85, rows: 45, data: 'PS C:\\photo> ' },
      { sequence: 3, cols: 40, rows: 10, data: "\x1b[93mcd\x1b[2m\x1b[3m 'C:\\folder\\long-directory\\output'\x1b[1;16H" }
    ] }, () => true)
    term.resize(85, 45)
    const buffer = term.buffer.active
    expect(buffer.baseY).toBe(0)
    expect(buffer.cursorY).toBe(0)
    expect(buffer.getLine(0)?.translateToString(true)).toContain('PS C:\\photo> cd')
    const lines = Array.from({ length: term.rows }, (_, i) => buffer.getLine(i)?.translateToString(true))
    expect(lines.join('').match(/cd/g)).toHaveLength(1)
    expect(lines.join('')).toContain('output')
  } finally { term.dispose() }
})

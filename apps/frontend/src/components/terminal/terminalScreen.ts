import type { Terminal } from '@xterm/xterm'
import type { TerminalBridge } from '@/platform/electron/bridge'
import { terminalSettings } from './terminalPrefs'

export async function loadScreen() {
  const [{ Terminal: TerminalClass }, { FitAddon: FitClass }] = await Promise.all([import('@xterm/xterm'), import('@xterm/addon-fit')])
  return (host: HTMLElement) => {
    const settings = terminalSettings.value
    const instance = new TerminalClass({ windowsPty: { backend: 'conpty' }, cursorBlink: settings.cursorBlink, fontSize: settings.fontSize, lineHeight: 1.24, scrollback: settings.scrollback,
      fontFamily: 'Cascadia Code, Consolas, Microsoft YaHei, monospace', allowProposedApi: false, cursorStyle: 'bar',
      theme: { background: '#161619', foreground: '#d7dae0', cursor: '#e8e8ee', cursorAccent: '#161619', selectionBackground: '#334051',
        black: '#27272a', red: '#f07178', green: '#8bcb78', yellow: '#d9b86c', blue: '#82aaff', magenta: '#c099e8', cyan: '#7cc8cf', white: '#d7dae0' } })
    const addon = new FitClass()
    instance.loadAddon(addon)
    instance.open(host)
    return { instance, addon }
  }
}

// Measure with the same font and zoom as the live screen before ConPTY emits its first frame.
export async function initialSize(host: HTMLElement | null, screen: Terminal | null, rows: number) {
  if (screen) return { cols: screen.cols, rows: screen.rows }
  if (!host?.clientWidth || !host.clientHeight) return { cols: 100, rows }
  const open = await loadScreen()
  const { instance, addon } = open(host)
  try {
    addon.fit()
    return { cols: instance.cols, rows: instance.rows }
  } finally {
    instance.dispose()
  }
}

type Output = Awaited<ReturnType<TerminalBridge['read']>>

// ConPTY positions the cursor absolutely. Finish parsing each size before changing the grid.
export async function replay(screen: Terminal, output: Output, current: () => boolean) {
  const { chunks, session } = output
  for (let i = 0; i < chunks.length && current();) {
    const cols = chunks[i].cols ?? session.cols
    const rows = chunks[i].rows ?? session.rows
    if (screen.cols !== cols || screen.rows !== rows) screen.resize(cols, rows)
    let data = chunks[i++].data
    while (i < chunks.length && (chunks[i].cols ?? session.cols) === cols && (chunks[i].rows ?? session.rows) === rows) {
      data += chunks[i++].data
    }
    await new Promise<void>(done => screen.write(data, done))
  }
}

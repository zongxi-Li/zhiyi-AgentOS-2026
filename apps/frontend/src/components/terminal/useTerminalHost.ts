/**
 * 终端宿主：把「会话（PTY）」「标签」「可见分栏」三层拆开，供右侧栏终端与底部终端坞共用。
 *
 * - 会话由本地终端服务持有，宿主只负责列出 / 新建 / 关闭。
 * - 标签 = 全部会话；分栏（pane）= 当前同时渲染的会话，每个分栏一个 xterm 实例。
 * - 同一个 PTY 只有一个尺寸，因此同一时刻只允许一个宿主 active()。
 */
import { computed, nextTick, ref } from 'vue'
import type { Terminal } from '@xterm/xterm'
import type { FitAddon } from '@xterm/addon-fit'
import { initialSize, loadScreen, replay } from './terminalScreen'
import { getElectronBridge, type TerminalBridge, type TerminalProfile, type TerminalSession } from '@/platform/electron/bridge'
import { terminalActiveId } from '@/composables/useDesktopTerminal'
import { terminalSettings } from './terminalPrefs'

interface Pane {
  id: string
  host: HTMLElement | null
  terminal: Terminal | null
  fit: FitAddon | null
  cursor: number
  generation: number
  replaying: boolean
  attaching: boolean
  timer?: ReturnType<typeof setTimeout>
  queue: Promise<void>
}

export const MAX_PANES = 4

export function useTerminalHost(options: {
  /** 宿主当前是否应当渲染（另一个宿主接管时为 false）。 */
  active: () => boolean
  /** 测量初始网格用的容器。 */
  measureHost: () => HTMLElement | null
  /** 新建会话的初始行数。 */
  rows: number
  /** 解析工作区目录。 */
  resolveDirectory: () => Promise<string | undefined>
}) {
  const sessions = ref<TerminalSession[]>([])
  const profiles = ref<TerminalProfile[]>([])
  const paneIds = ref<string[]>([])
  const profileId = ref('')
  const busy = ref(false)
  const error = ref('')
  const bridgeAvailable = ref(Boolean(getElectronBridge()?.terminal))
  const panes = new Map<string, Pane>()
  const pendingHosts = new Map<string, HTMLElement>()
  let frame = 0

  const activeSession = computed(() => sessions.value.find(session => session.id === terminalActiveId.value) || null)
  const isSplit = computed(() => paneIds.value.length > 1)

  function bridge(): TerminalBridge {
    const value = getElectronBridge()?.terminal
    if (!value) throw new Error('终端桥接尚未加载，请通过桌面图标重新打开知弈')
    return value
  }
  function fail(cause: unknown) {
    error.value = cause instanceof Error ? cause.message.replace(/^Error invoking remote method '[^']+': Error: /, '') : '终端操作失败'
  }
  function paneOf(id: string): Pane {
    let pane = panes.get(id)
    if (!pane) {
      pane = { id, host: pendingHosts.get(id) || null, terminal: null, fit: null, cursor: 0, generation: 0, replaying: false, attaching: false, queue: Promise.resolve() }
      panes.set(id, pane)
    }
    return pane
  }

  function fitPane(pane: Pane) {
    if (!options.active() || !pane.terminal || !pane.fit || pane.replaying || !pane.host?.clientWidth || !pane.host?.clientHeight) return
    pane.fit.fit()
    const session = sessions.value.find(item => item.id === pane.id)
    if (session?.state === 'running' && (session.cols !== pane.terminal.cols || session.rows !== pane.terminal.rows)) {
      session.cols = pane.terminal.cols
      session.rows = pane.terminal.rows
      void bridge().resize(pane.id, pane.terminal.cols, pane.terminal.rows).catch(cause => { if (panes.get(pane.id) === pane && !busy.value) fail(cause) })
    }
  }
  /** 一帧内多次尺寸变化合并成一次；分栏时所有分栏一起 fit。 */
  function fitAll() {
    cancelAnimationFrame(frame)
    frame = requestAnimationFrame(() => { for (const pane of panes.values()) fitPane(pane) })
  }

  async function poll(pane: Pane) {
    const current = pane.generation
    if (!options.active() || !pane.terminal) return
    try {
      const result = await bridge().read(pane.id, pane.cursor)
      if (current !== pane.generation || !pane.terminal || !options.active()) return
      if (result.truncated) pane.terminal.write('\r\n\x1b[33m[较早的输出已截断]\x1b[0m\r\n')
      if (pane.replaying) {
        await replay(pane.terminal, result, () => current === pane.generation && Boolean(options.active()))
        if (current !== pane.generation || !pane.terminal) return
        pane.replaying = false
        fitPane(pane)
      } else {
        for (const chunk of result.chunks) pane.terminal.write(chunk.data)
      }
      pane.cursor = result.cursor
      sessions.value = sessions.value.map(session => session.id === pane.id ? result.session : session)
      if (result.session.state === 'running' && options.active()) pane.timer = setTimeout(() => void poll(pane), 180)
    } catch (cause) { if (current === pane.generation) fail(cause) }
  }

  async function attach(pane: Pane) {
    // 先过守卫再取令牌：并发的第二次调用必须直接返回，不能推进 generation 取消第一次。
    if (!pane.host || !options.active() || pane.terminal || pane.attaching) return
    pane.attaching = true
    const current = ++pane.generation
    try {
      const open = await loadScreen()
      if (current !== pane.generation || !pane.host || !options.active() || pane.terminal) return
      pane.host.replaceChildren()
      const { instance, addon } = open(pane.host)
    instance.onData(data => {
      if (pane.terminal !== instance) return
      // 输入按键入顺序串行送达，后到的片段等前一片写完。
      pane.queue = pane.queue.then(async () => {
        if (sessions.value.some(session => session.id === pane.id)) await bridge().write(pane.id, data)
      }).catch(cause => { if (panes.get(pane.id) === pane && !busy.value) fail(cause) })
    })
    instance.attachCustomKeyEventHandler(event => {
      const mod = event.ctrlKey || event.metaKey
      if (mod && event.shiftKey && event.code === 'Backquote') { void createSession(); return false }
      if (mod && event.shiftKey && event.key === '5') { void split(); return false }
      // Ctrl+` 走应用命令表把终端挪到底部面板，这里放行，避免被终端吞掉。
      return !(mod && event.code === 'Backquote')
    })
    pane.terminal = instance
    pane.fit = addon
    pane.replaying = true
    pane.cursor = 0
    if (terminalActiveId.value === pane.id) instance.focus()
    void poll(pane)
    } finally { pane.attaching = false }
  }

  function disposePane(pane: Pane) {
    ++pane.generation
    clearTimeout(pane.timer)
    pane.timer = undefined
    pane.terminal?.dispose()
    pane.terminal = null
    pane.fit = null
    pane.replaying = false
    pane.cursor = 0
    pane.queue = Promise.resolve()
    pane.host?.replaceChildren()
  }

  function dropPane(id: string) {
    const pane = panes.get(id)
    if (!pane) return
    disposePane(pane)
    panes.delete(id)
    pendingHosts.delete(id)
  }

  /** 模板 ref：分栏容器挂载 / 卸载时登记，容器就绪后挂 xterm。 */
  function setPaneHost(id: string, element: unknown) {
    const host = (element as HTMLElement | null) || null
    if (!host) { pendingHosts.delete(id); const pane = panes.get(id); if (pane) pane.host = null; return }
    const pane = paneOf(id)
    pane.host = host
    pendingHosts.set(id, host)
    void attach(pane)
  }

  function stop() {
    cancelAnimationFrame(frame)
    for (const pane of panes.values()) disposePane(pane)
  }

  async function openPane(id: string) {
    if (!paneIds.value.includes(id)) paneIds.value = [...paneIds.value, id]
    paneOf(id)
    await nextTick()
    const pane = paneOf(id)
    if (pane.host && !pane.terminal) await attach(pane)
  }

  function closePane(id: string) {
    if (!paneIds.value.includes(id)) return
    dropPane(id)
    paneIds.value = paneIds.value.filter(item => item !== id)
  }

  /** 标签切换：已在分栏里就聚焦，否则顶替当前分栏（单栏时即切换显示）。 */
  async function showSession(id: string) {
    const previous = terminalActiveId.value
    terminalActiveId.value = id
    if (paneIds.value.includes(id)) { panes.get(id)?.terminal?.focus(); return }
    const replaceable = previous && paneIds.value.includes(previous) ? previous : paneIds.value[paneIds.value.length - 1]
    if (replaceable && replaceable !== id) closePane(replaceable)
    await openPane(id)
    panes.get(id)?.terminal?.focus()
  }

  async function createSession(createOptions: { profileId?: string; cwd?: string; split?: boolean } = {}) {
    if (busy.value) return null
    busy.value = true
    error.value = ''
    try {
      const activePane = panes.get(terminalActiveId.value || '')
      const size = await initialSize(options.measureHost(), activePane?.terminal || null, options.rows)
      const session = await bridge().create({
        profileId: createOptions.profileId || profileId.value || undefined,
        cwd: createOptions.cwd || await options.resolveDirectory(),
        ...size
      })
      sessions.value = [...sessions.value, session]
      if (createOptions.split && paneIds.value.length < MAX_PANES) {
        paneIds.value = [...paneIds.value, session.id]
        paneOf(session.id)
        terminalActiveId.value = session.id
        await nextTick()
        const pane = paneOf(session.id)
        if (pane.host && !pane.terminal) await attach(pane)
      } else {
        await showSession(session.id)
      }
      return session
    } catch (cause) { fail(cause); return null } finally { busy.value = false }
  }

  async function split(splitProfileId?: string) {
    if (paneIds.value.length >= MAX_PANES) { error.value = `最多同时显示 ${MAX_PANES} 个分栏`; return null }
    return createSession({ profileId: splitProfileId || profileId.value, split: true })
  }

  async function closeSession(id: string) {
    if (busy.value) return
    busy.value = true
    error.value = ''
    try {
      await bridge().close(id)
      sessions.value = sessions.value.filter(session => session.id !== id)
      closePane(id)
      if (terminalActiveId.value === id) {
        const next = sessions.value[sessions.value.length - 1]?.id || null
        terminalActiveId.value = next
        if (next && !paneIds.value.length) await openPane(next)
      }
      if (!paneIds.value.length && sessions.value.length) await openPane(sessions.value[sessions.value.length - 1].id)
    } catch (cause) { fail(cause) } finally { busy.value = false }
  }

  function clear(id: string) { panes.get(id)?.terminal?.clear() }
  function focusPane(id: string) { terminalActiveId.value = id; panes.get(id)?.terminal?.focus() }

  async function runCommand(id: string, command: string) {
    try { await bridge().write(id, `${command}\r`) } catch (cause) { fail(cause) }
  }

  /** 任务：在指定（或新建）会话里跑一条命令。 */
  async function runTask(task: { command: string; profileId?: string; cwd?: string }) {
    const target = sessions.value.find(session => session.id === terminalActiveId.value && session.state === 'running')
    const session = target || await createSession({ profileId: task.profileId, cwd: task.cwd })
    if (!session) return
    await runCommand(session.id, task.command)
  }

  async function refresh() {
    bridgeAvailable.value = Boolean(getElectronBridge()?.terminal)
    if (busy.value || !bridgeAvailable.value || !options.active()) return
    busy.value = true
    error.value = ''
    stop()
    try {
      const [available, existing] = await Promise.all([bridge().profiles(), bridge().list()])
      profiles.value = available.profiles
      sessions.value = existing.sessions
      const preferred = terminalSettings.value.defaultProfileId
      const known = (id: string) => profiles.value.some(profile => profile.id === id)
      if (known(preferred)) profileId.value = preferred
      else if (!known(profileId.value)) profileId.value = profiles.value[0]?.id || ''
      if (!sessions.value.some(session => session.id === terminalActiveId.value)) terminalActiveId.value = sessions.value[0]?.id || null
      paneIds.value = []
      for (const pane of [...panes.keys()]) dropPane(pane)
    } catch (cause) { fail(cause) } finally { busy.value = false }
    if (error.value || !options.active()) return
    if (!sessions.value.length && profiles.value.length) await createSession()
    else if (terminalActiveId.value) await openPane(terminalActiveId.value)
  }

  return {
    sessions, profiles, paneIds, profileId, busy, error, bridgeAvailable,
    activeSession, isSplit,
    bridge, fail, fitAll, setPaneHost, stop, refresh,
    createSession, split, closeSession, openPane, closePane, showSession,
    clear, focusPane, runCommand, runTask
  }
}

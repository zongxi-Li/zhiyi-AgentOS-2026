<template>
  <section class="local-terminal" aria-label="本机终端">
    <header class="local-terminal__header">
      <span class="local-terminal__status" :class="`is-${activeSession?.state || 'idle'}`" role="status">
        <i aria-hidden="true"></i>{{ statusLabel }}
      </span>
      <div class="local-terminal__actions">
        <select v-model="profileId" aria-label="选择终端 Shell" :title="`新建终端使用的 Shell：${profileName || '未检测到'}`" :disabled="busy || !profiles.length">
          <option v-for="profile in profiles" :key="profile.id" :value="profile.id">{{ profile.name }}</option>
        </select>
        <button type="button" aria-label="新建终端" title="在当前工作区新建终端" :disabled="busy || !profiles.length" @click="createSession">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M12 5v14M5 12h14" /></svg>
        </button>
        <button type="button" aria-label="清空终端显示" title="清空显示（保留 Shell 会话）" :disabled="!terminal" @click="terminal?.clear()">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="m7 21-4.3-4.3c-1-1-1-2.5 0-3.4l9.6-9.6c1-1 2.5-1 3.4 0l5.6 5.6c1 1 1 2.5 0 3.4L13 21" />
            <path d="M22 21H7" />
          </svg>
        </button>
        <button type="button" aria-label="关闭当前终端" title="终止并关闭当前终端" :disabled="busy || !activeSession" @click="closeActive">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M18 6 6 18M6 6l12 12" /></svg>
        </button>
      </div>
    </header>
    <nav v-if="sessions.length > 1" class="local-terminal__tabs" role="tablist" aria-label="终端会话">
      <button v-for="session in sessions" :key="session.id" type="button" role="tab"
        :class="{ 'is-active': session.id === terminalActiveId }" :aria-selected="session.id === terminalActiveId"
        :title="[session.profileName, session.cwd].filter(Boolean).join(' · ')" @click="terminalActiveId = session.id">
        {{ session.profileName }}<i v-if="session.state === 'exited'" title="会话已退出" aria-label="已退出"></i>
      </button>
    </nav>
    <div v-if="error" class="local-terminal__error" role="alert">
      <span>{{ error }}</span><button type="button" :disabled="busy" @click="refresh">重试</button>
    </div>
    <div ref="container" class="local-terminal__canvas"></div>
    <div v-if="placeholder" class="local-terminal__empty">
      <strong>{{ placeholder.title }}</strong>
      <p v-if="placeholder.hint">{{ placeholder.hint }}</p>
      <button v-if="placeholder.action" type="button" @click="terminalVisible = false">{{ placeholder.action }}</button>
    </div>
    <footer class="local-terminal__footer">
      <span class="local-terminal__cwd" :title="activeSession?.cwd ? `启动目录：${activeSession.cwd}` : ''">{{ activeSession?.cwd || '当前工作区' }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, nextTick, onActivated, onBeforeUnmount, onDeactivated, onMounted, ref, watch } from 'vue'
import type { Terminal } from '@xterm/xterm'
import type { FitAddon } from '@xterm/addon-fit'
import '@xterm/xterm/css/xterm.css'
import { apiUrl, localFetch } from '@/platform/api'
import { getElectronBridge, type TerminalProfile, type TerminalSession } from '@/platform/electron/bridge'
import { terminalActiveId, terminalVisible } from '@/composables/useDesktopTerminal'

const props = defineProps<{ active: boolean }>()
const container = ref<HTMLElement | null>(null)
// 对话页被 keep-alive 切走时整棵子树脱离文档，终端必须随之停渲染。
const hostActive = ref(true)
const sessions = ref<TerminalSession[]>([])
const profiles = ref<TerminalProfile[]>([])
const profileId = ref('')
const busy = ref(false)
const error = ref('')
const visible = computed(() => props.active && hostActive.value)
const activeSession = computed(() => sessions.value.find(session => session.id === terminalActiveId.value) || null)
const profileName = computed(() => profiles.value.find(profile => profile.id === profileId.value)?.name || '')
// 桥是否存在不是响应式数据：每次进入面板都重新读取，否则计算属性会停在首次的结果上。
const bridgeAvailable = ref(Boolean(getElectronBridge()?.terminal))
const statusLabel = computed(() => {
  if (!bridgeAvailable.value) return '终端不可用'
  if (busy.value && !activeSession.value) return '正在连接'
  if (!activeSession.value) return '本地会话'
  return activeSession.value.state === 'exited' ? `已退出 · ${activeSession.value.exitCode ?? '—'}` : '本机终端'
})
// 同一个 Shell 会话只有一个 PTY 尺寸：右侧栏与底部终端坞同一时刻只在一处渲染。
const placeholder = computed<{ title: string; hint?: string; action?: string } | null>(() => {
  if (!bridgeAvailable.value) return { title: '终端仅在桌面应用中可用', hint: '请通过桌面图标重新打开知弈' }
  if (terminalVisible.value) return { title: '终端正在底部面板显示', hint: '两处同时渲染会让输出错位', action: '在这里显示' }
  if (busy.value && !activeSession.value) return { title: '正在连接本地终端…' }
  if (!activeSession.value && !error.value) return { title: '在工作区中开始一个终端会话', hint: '点击右上角「＋」新建终端' }
  return null
})
let terminal: Terminal | null = null
let fit: FitAddon | null = null
let renderedId: string | null = null
let generation = 0
let cursor = 0
let timer: ReturnType<typeof setTimeout> | undefined
let observer: ResizeObserver | undefined
let frame = 0

function bridge() {
  const value = getElectronBridge()?.terminal
  if (!value) throw new Error('终端桥接尚未加载，请通过桌面图标重新打开知弈')
  return value
}
function fail(cause: unknown) {
  error.value = cause instanceof Error ? cause.message.replace(/^Error invoking remote method '[^']+': Error: /, '') : '终端操作失败'
}
function disposeTerminal() {
  terminal?.dispose()
  terminal = null
  fit = null
  renderedId = null
  cursor = 0
  container.value?.replaceChildren()
}
function stop() {
  ++generation
  clearTimeout(timer)
  cancelAnimationFrame(frame)
  disposeTerminal()
}

function applyFit() {
  if (!visible.value || terminalVisible.value || !terminal || !fit || !renderedId || !container.value?.clientWidth) return
  fit.fit()
  const session = sessions.value.find(item => item.id === renderedId)
  if (session?.state === 'running' && (session.cols !== terminal.cols || session.rows !== terminal.rows)) {
    session.cols = terminal.cols
    session.rows = terminal.rows
    const id = session.id
    void bridge().resize(id, terminal.cols, terminal.rows).catch(cause => { if (renderedId === id && !busy.value) fail(cause) })
  }
}
// 字符尺寸要等 xterm 自己量完才可靠，所以统一推到下一帧执行；一帧内的多次尺寸变化合并成一次。
function fitTerminal() {
  cancelAnimationFrame(frame)
  frame = requestAnimationFrame(applyFit)
}

async function poll(current: number, id: string) {
  if (current !== generation || !visible.value || terminalVisible.value || renderedId !== id) return
  try {
    const result = await bridge().read(id, cursor)
    if (current !== generation || renderedId !== id || !terminal) return
    if (result.truncated) terminal.write('\r\n\x1b[33m[较早的输出已截断]\x1b[0m\r\n')
    for (const chunk of result.chunks) terminal.write(chunk.data)
    cursor = result.cursor
    sessions.value = sessions.value.map(session => session.id === id ? result.session : session)
    if (result.session.state === 'running') timer = setTimeout(() => void poll(current, id), 180)
  } catch (cause) { if (current === generation) fail(cause) }
}

async function render(id: string | null) {
  const current = ++generation
  clearTimeout(timer)
  cancelAnimationFrame(frame)
  await nextTick()
  if (current !== generation || !visible.value || terminalVisible.value || !container.value) return
  if (!id) { disposeTerminal(); return }
  if (renderedId !== id || !terminal) {
    disposeTerminal()
    const [{ Terminal: TerminalClass }, { FitAddon: FitClass }] = await Promise.all([import('@xterm/xterm'), import('@xterm/addon-fit')])
    if (current !== generation || !container.value) return
    const instance = new TerminalClass({ cursorBlink: true, fontSize: 13, lineHeight: 1.24, scrollback: 5000,
      fontFamily: 'Cascadia Code, Consolas, Microsoft YaHei, monospace', allowProposedApi: false, cursorStyle: 'bar',
      theme: { background: '#161619', foreground: '#d7dae0', cursor: '#e8e8ee', cursorAccent: '#161619', selectionBackground: '#334051',
        black: '#27272a', red: '#f07178', green: '#8bcb78', yellow: '#d9b86c', blue: '#82aaff', magenta: '#c099e8', cyan: '#7cc8cf', white: '#d7dae0' } })
    const addon = new FitClass()
    instance.loadAddon(addon)
    instance.open(container.value)
    let queue = Promise.resolve()
    instance.onData(data => {
      if (terminal !== instance || renderedId !== id) return
      // 输入按键入顺序串行送达，后到的片段等前一片写完。
      queue = queue.then(async () => {
        if (sessions.value.some(session => session.id === id)) await bridge().write(id, data)
      }).catch(cause => { if (renderedId === id && !busy.value) fail(cause) })
    })
    // Ctrl+` 走应用命令表把终端挪到底部面板，这里放行，避免被终端吞掉。
    instance.attachCustomKeyEventHandler(event => !((event.ctrlKey || event.metaKey) && event.code === 'Backquote'))
    terminal = instance
    fit = addon
    renderedId = id
  }
  terminal.focus()
  fitTerminal()
  void poll(current, id)
}

async function workspaceDirectory(): Promise<string | undefined> {
  try {
    const response = await localFetch(apiUrl('/api/agentos/v2/workspaces/current'), { signal: AbortSignal.timeout(2000) })
    if (response.ok) {
      const data = await response.json()
      if (data.workspaceRoot) return data.workspaceRoot as string
    }
  } catch { /* 未读取到授权工作区时回落到桌面当前工作区。 */ }
  try { return (await getElectronBridge()?.workspace?.current())?.root } catch { return undefined }
}

async function createSession() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    const session = await bridge().create({ profileId: profileId.value || undefined, cwd: await workspaceDirectory(), cols: 100, rows: 24 })
    sessions.value.push(session)
    terminalActiveId.value = session.id
  } catch (cause) { fail(cause) } finally { busy.value = false }
}

async function refresh() {
  // 桥缺失（非桌面宿主）由占位说明承担，不另报一条错误。
  bridgeAvailable.value = Boolean(getElectronBridge()?.terminal)
  if (busy.value || !bridgeAvailable.value) return
  busy.value = true
  error.value = ''
  stop()
  try {
    const [available, existing] = await Promise.all([bridge().profiles(), bridge().list()])
    profiles.value = available.profiles
    sessions.value = existing.sessions
    if (!profiles.value.some(profile => profile.id === profileId.value)) profileId.value = profiles.value[0]?.id || ''
    if (!sessions.value.some(session => session.id === terminalActiveId.value)) terminalActiveId.value = sessions.value[0]?.id || null
  } catch (cause) { fail(cause) } finally { busy.value = false }
  if (error.value || !visible.value) return
  if (!sessions.value.length && profiles.value.length) await createSession()
  else await render(terminalActiveId.value)
}

async function closeActive() {
  const id = terminalActiveId.value
  if (busy.value || !id) return
  busy.value = true
  error.value = ''
  try {
    await bridge().close(id)
    sessions.value = sessions.value.filter(session => session.id !== id)
    terminalActiveId.value = sessions.value[sessions.value.length - 1]?.id || null
  } catch (cause) { fail(cause) } finally { busy.value = false }
}

// 右侧栏接管渲染：会话本身保留，底部终端坞只是收起。
async function takeOver() {
  stop()
  if (terminalVisible.value) terminalVisible.value = false
  await refresh()
}

watch(visible, value => { if (value) void takeOver(); else stop() })
watch(terminalActiveId, id => { if (visible.value && !terminalVisible.value) void render(id) })
watch(terminalVisible, value => {
  if (value) stop()
  // 底部坞可能在显示期间新建或关闭过会话：重新对表后再渲染。
  else if (visible.value) void takeOver()
})
onMounted(() => {
  if (typeof ResizeObserver !== 'undefined') {
    observer = new ResizeObserver(fitTerminal)
    if (container.value) observer.observe(container.value)
  }
  if (visible.value) void takeOver()
})
onActivated(() => { hostActive.value = true })
onDeactivated(() => { hostActive.value = false })
onBeforeUnmount(() => {
  stop()
  observer?.disconnect()
})
</script>

<style scoped>
.local-terminal {
  --lt-bg: #161619;
  --lt-line-soft: rgba(255, 255, 255, .045);
  --lt-text: #d7dae0;
  --lt-muted: #8b8b96;
  position: relative;
  display: flex;
  flex: 1;
  min-width: 0;
  min-height: 0;
  flex-direction: column;
  background: var(--lt-bg);
  color: var(--lt-text);
  font-family: var(--font-sans, system-ui, sans-serif);
}
.local-terminal__header {
  position: relative;
  z-index: 1;
  display: flex;
  flex: 0 0 34px;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 0 6px 0 12px;
  background: linear-gradient(180deg, #1c1c21 0%, #18181b 100%);
  border-bottom: 1px solid var(--lt-line-soft);
}
.local-terminal__status { display: inline-flex; min-width: 0; align-items: center; gap: 6px; overflow: hidden; color: #b9b9c3; font-size: 10.5px; white-space: nowrap; text-overflow: ellipsis; }
.local-terminal__status i { width: 5px; height: 5px; flex: 0 0 auto; border-radius: 50%; background: #5f5f69; }
.local-terminal__status.is-running i { background: #8bcb78; box-shadow: 0 0 0 3px rgba(139, 203, 120, .1), 0 0 9px rgba(139, 203, 120, .35); }
.local-terminal__actions { display: flex; flex: 0 0 auto; align-items: center; gap: 1px; }
.local-terminal__actions button { display: grid; width: 22px; height: 22px; flex: 0 0 auto; place-items: center; padding: 0; color: #878792; border: 0; border-radius: 5px; background: transparent; cursor: pointer; transition: background-color 140ms ease, color 140ms ease; }
.local-terminal__actions button svg { width: 12px; height: 12px; }
.local-terminal__actions button:hover:not(:disabled) { background: rgba(255, 255, 255, .07); color: #e6e6eb; }
.local-terminal__actions button:disabled { opacity: .3; cursor: default; }
.local-terminal__actions select {
  max-width: 124px;
  height: 22px;
  margin-right: 2px;
  padding: 0 6px;
  overflow: hidden;
  color: #9696a1;
  border: 1px solid transparent;
  border-radius: 5px;
  outline: none;
  background: transparent;
  text-overflow: ellipsis;
  cursor: pointer;
  font: 10.5px var(--font-sans, system-ui, sans-serif);
  transition: background-color 140ms ease, border-color 140ms ease, color 140ms ease;
}
.local-terminal__actions select:hover:not(:disabled) { background: rgba(255, 255, 255, .05); border-color: var(--lt-line-soft); color: #dcdce2; }
.local-terminal__actions select:disabled { opacity: .45; cursor: default; }
.local-terminal__actions select option { background: #202024; color: #d4d4d8; }
.local-terminal__tabs { display: flex; flex: 0 0 auto; gap: 1px; padding: 0 6px; overflow-x: auto; background: #18181b; border-bottom: 1px solid var(--lt-line-soft); }
.local-terminal__tabs button { position: relative; display: flex; flex: 0 0 auto; align-items: center; gap: 5px; height: 26px; padding: 0 8px; color: #7b7b86; border: 0; background: transparent; cursor: pointer; font: 10px var(--font-sans, system-ui, sans-serif); white-space: nowrap; transition: color 160ms ease; }
.local-terminal__tabs button:hover { color: #c5c5ce; }
.local-terminal__tabs button.is-active { color: #e8e8ee; }
.local-terminal__tabs button.is-active::after { content: ''; position: absolute; right: 8px; bottom: 0; left: 8px; height: 1.5px; border-radius: 1px; background: #dcdce2; opacity: .8; }
.local-terminal__tabs i { width: 5px; height: 5px; border-radius: 50%; background: #5f5f69; }
.local-terminal__error { display: flex; flex: 0 0 auto; align-items: center; justify-content: space-between; gap: 10px; padding: 7px 12px; background: color-mix(in srgb, #e06c75 11%, var(--lt-bg)); border-bottom: 1px solid color-mix(in srgb, #e06c75 22%, transparent); color: #e8b5ae; font-size: 10.5px; }
.local-terminal__error button { flex: 0 0 auto; padding: 2px 0; color: #f0c4be; border: 0; background: transparent; text-decoration: underline; text-underline-offset: 2px; white-space: nowrap; cursor: pointer; font: inherit; }
.local-terminal__error button:disabled { opacity: .5; cursor: default; }
/* 画布只裁剪、不构成滚动容器：栏位较窄时 xterm 的隐藏输入框会落在画布外，overflow: hidden 仍会被焦点滚动带走，把终端内容裁掉一截。 */
.local-terminal__canvas { flex: 1; min-height: 0; min-width: 0; padding: 7px 8px 0 12px; overflow: clip; background: var(--lt-bg); }
.local-terminal__canvas :deep(.xterm) { height: 100%; }
.local-terminal__empty { position: absolute; inset: 34px 10px 22px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 6px; color: #777781; font-size: 11.5px; text-align: center; pointer-events: none; }
.local-terminal__empty strong { font-size: 12px; font-weight: 500; color: #c9c9d2; letter-spacing: .01em; }
.local-terminal__empty p { margin: 0; font-size: 10.5px; color: #6d6d77; }
.local-terminal__empty button { height: 26px; margin-top: 2px; padding: 0 10px; pointer-events: auto; color: #dedee4; border: 1px solid rgba(255, 255, 255, .12); border-radius: 5px; background: rgba(255, 255, 255, .05); cursor: pointer; font-size: 10.5px; transition: background-color 140ms ease, border-color 140ms ease; }
.local-terminal__empty button:hover { background: rgba(255, 255, 255, .09); border-color: rgba(255, 255, 255, .2); }
.local-terminal__footer { display: flex; flex: 0 0 22px; align-items: center; padding: 0 12px; background: rgba(0, 0, 0, .16); border-top: 1px solid var(--lt-line-soft); }
.local-terminal__cwd { overflow: hidden; color: #62626c; text-overflow: ellipsis; white-space: nowrap; font: 9.5px var(--font-mono, Consolas, monospace); }
.local-terminal button:focus-visible, .local-terminal select:focus-visible { outline: 2px solid color-mix(in srgb, #6ea8fe 55%, transparent); outline-offset: 1px; }
</style>

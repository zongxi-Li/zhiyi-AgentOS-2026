<template>
  <section
    v-show="terminalVisible"
    class="desktop-terminal"
    :class="{ 'is-compact': height < 240, 'is-maximized': maximized }"
    :style="{ height: `${height}px` }"
    aria-label="内置终端"
  >
    <div
      class="desktop-terminal__resize"
      role="separator"
      aria-label="调整终端高度"
      aria-orientation="horizontal"
      :aria-valuemin="160"
      :aria-valuemax="maxHeight()"
      :aria-valuenow="height"
      tabindex="0"
      @pointerdown="beginResize"
      @keydown="resizeKey"
      @dblclick="setHeight(280)"
    >
      <span class="desktop-terminal__grip" aria-hidden="true"></span>
    </div>

    <header class="desktop-terminal__header">
      <div class="desktop-terminal__brand">
        <span class="desktop-terminal__brand-icon" aria-hidden="true">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
            <path d="m4 17 6-6-6-6" />
            <path d="M12 19h8" />
          </svg>
        </span>
        <span class="desktop-terminal__heading">终端</span>
        <span v-if="sessions.length > 1" class="desktop-terminal__count" :title="`${sessions.length} 个终端会话`">{{ sessions.length }}</span>
      </div>

      <nav v-if="sessions.length > 1" class="desktop-terminal__tabs" role="tablist" aria-label="终端会话">
        <div
          v-for="(session, index) in sessions"
          :key="session.id"
          class="desktop-terminal__tab"
          :class="{ active: terminalActiveId === session.id, 'is-pane': paneIds.includes(session.id) }"
        >
          <button
            role="tab"
            :aria-selected="terminalActiveId === session.id"
            :title="[session.profileName, session.cwd].filter(Boolean).join(' · ')"
            @click="showSession(session.id)"
          >
            <TerminalProfileIcon :profile-id="session.profileId" :name="session.profileName" />
            <span class="desktop-terminal__tab-label">{{ session.profileName }}</span>
            <span v-if="session.state === 'exited'" class="desktop-terminal__exit-dot" aria-label="已退出" title="会话已退出"></span>
          </button>
          <button class="desktop-terminal__tab-close" :aria-label="`关闭终端 ${index + 1}`" title="终止并关闭此终端" @click="closeSession(session.id)">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true">
              <path d="M18 6 6 18M6 6l12 12" />
            </svg>
          </button>
        </div>
      </nav>

      <div class="desktop-terminal__actions">
        <TerminalProfileMenu
          :profiles="profiles"
          :default-profile-id="terminalSettings.defaultProfileId"
          :disabled="busy || !profiles.length"
          @new="createSession()"
          @split="split()"
          @new-profile="createSession({ profileId: $event })"
          @split-profile="split($event)"
          @default-profile="dialog = 'settings'"
          @settings="dialog = 'settings'"
          @run-task="dialog = 'run-task'"
          @configure-task="dialog = 'tasks'"
        />
        <button class="is-optional" :disabled="!terminalActiveId" aria-label="清空终端显示" title="清空显示（保留 Shell 会话）" @click="clearActive">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="m7 21-4.3-4.3c-1-1-1-2.5 0-3.4l9.6-9.6c1-1 2.5-1 3.4 0l5.6 5.6c1 1 1 2.5 0 3.4L13 21" />
            <path d="M22 21H7" />
            <path d="m5 11 9 9" />
          </svg>
        </button>
        <button class="is-optional" :disabled="busy || !profiles.length" aria-label="选择目录并新建终端" title="选择目录并新建终端" @click="chooseDirectory">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z" />
          </svg>
        </button>
        <button class="is-optional" :aria-label="maximized ? '还原终端面板' : '最大化终端面板'" :title="maximized ? '还原面板高度' : '最大化面板'" @click="toggleMaximize">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path v-if="maximized" d="M9 9 4 4M4 9V4h5M15 15l5 5M20 15v5h-5" />
            <path v-else d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5" />
          </svg>
        </button>
        <span class="desktop-terminal__divider" aria-hidden="true"></span>
        <button aria-label="关闭终端面板" title="收起面板，终端继续运行 · Ctrl+`" @click="terminalVisible = false">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true">
            <path d="M5 12h14" />
          </svg>
        </button>

        <div class="desktop-terminal__more">
          <button class="desktop-terminal__more-button" aria-label="更多终端操作" aria-haspopup="menu" :aria-expanded="moreOpen" title="更多操作" @click="moreOpen = !moreOpen">
            <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><circle cx="5" cy="12" r="1.6" /><circle cx="12" cy="12" r="1.6" /><circle cx="19" cy="12" r="1.6" /></svg>
          </button>
          <div v-if="moreOpen" class="desktop-terminal__more-panel" role="menu" @pointerdown.stop>
            <button type="button" role="menuitem" :disabled="!terminalActiveId" @click="runMore(clearActive)">清空显示</button>
            <button type="button" role="menuitem" :disabled="busy || !profiles.length" @click="runMore(chooseDirectory)">选择目录并新建终端</button>
            <button type="button" role="menuitem" @click="runMore(toggleMaximize)">{{ maximized ? '还原面板高度' : '最大化面板' }}</button>
            <button type="button" role="menuitem" @click="runMore(() => { terminalVisible = false })">收起面板</button>
          </div>
        </div>
      </div>
    </header>

    <div v-if="error" class="desktop-terminal__error" role="alert">
      <span>{{ error }}</span><button type="button" :disabled="busy" @click="refresh">重试</button>
    </div>

    <div ref="panesElement" class="desktop-terminal__panes" :class="{ 'is-split': isSplit, 'is-empty': !paneIds.length }">
      <div
        v-for="id in paneIds"
        :key="id"
        class="desktop-terminal__pane"
        :class="{ active: id === terminalActiveId }"
        :ref="element => setPaneHost(id, element)"
        @pointerdown="focusPane(id)"
      ></div>
    </div>

    <div v-if="!paneIds.length && !error" class="desktop-terminal__empty">
      <span class="desktop-terminal__empty-icon" aria-hidden="true">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">
          <rect x="3" y="4" width="18" height="16" rx="2.5" />
          <path d="m7 9 3 3-3 3" />
          <path d="M13 16h4" />
        </svg>
      </span>
      <strong>{{ busy ? '正在连接本地终端…' : '在工作区中开始一个终端会话' }}</strong>
      <p v-if="!busy">为不同 Shell 保留独立标签，随时切回。</p>
      <button v-if="!busy && profiles.length" @click="createSession()">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true">
          <path d="M12 5v14M5 12h14" />
        </svg>
        新建终端
      </button>
      <span v-if="!busy" class="desktop-terminal__empty-hint"><kbd>Ctrl</kbd><kbd>`</kbd> 收起或唤回</span>
    </div>

    <footer class="desktop-terminal__status">
      <svg class="desktop-terminal__status-glyph" :class="{ running: activeSession?.state === 'running', exited: activeSession?.state === 'exited' }" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m3.6 5.4 2.6 2.6-2.6 2.6" /><path d="M8.6 10.8h3.8" /></svg>
      <span>{{ activeSession?.state === 'exited' ? `已退出 · ${activeSession.exitCode ?? '—'}` : activeSession ? '本机终端' : '本地会话' }}</span>
      <span class="desktop-terminal__cwd" :title="`启动目录：${activeSession?.cwd || ''}`">{{ activeSession?.cwd || '当前工作区' }}</span>
      <span v-if="isSplit" class="desktop-terminal__split-badge">{{ paneIds.length }} 个分栏</span>
      <span class="desktop-terminal__shortcut" aria-hidden="true"><kbd>Ctrl</kbd><kbd>`</kbd></span>
    </footer>

    <TerminalDialogs
      :mode="dialog"
      :profiles="profiles"
      @close="dialog = null"
      @run-task="runTask($event)"
      @configure-task="dialog = 'tasks'"
    />
  </section>
</template>

<script setup lang="ts">
import { localFetch } from '@/platform/api'
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import '@xterm/xterm/css/xterm.css'
import { getElectronBridge } from '@/platform/electron/bridge'
import { apiUrl } from '@/platform'
import { terminalVisible, terminalActiveId, toggleDesktopTerminal } from '@/composables/useDesktopTerminal'
import { commands } from '@/workbench/core/commands'
import TerminalProfileMenu from './TerminalProfileMenu.vue'
import TerminalProfileIcon from './TerminalProfileIcon.vue'
import TerminalDialogs from './TerminalDialogs.vue'
import { useTerminalHost } from './useTerminalHost'
import { terminalSettings, type TerminalTask } from './terminalPrefs'

const panesElement = ref<HTMLElement | null>(null)
const height = ref(280)
const maximized = ref(false)
const moreOpen = ref(false)
const dialog = ref<'settings' | 'tasks' | 'run-task' | null>(null)
let restoreHeight = 280
let disposeToggleCommand: (() => void) | null = null
let observer: ResizeObserver | undefined
let finishResize: (() => void) | undefined

const {
  sessions, profiles, paneIds, busy, error, activeSession, isSplit,
  setPaneHost, fitAll, stop, refresh, createSession, split, closeSession,
  showSession, clear, focusPane, runTask: runTaskInHost
} = useTerminalHost({
  active: () => terminalVisible.value,
  measureHost: () => panesElement.value,
  rows: 20,
  resolveDirectory: selectedDirectory
})

function maxHeight() { return Math.max(160, Math.min(720, Math.floor(window.innerHeight * 0.7))) }
function setHeight(value: number) {
  height.value = Math.max(160, Math.min(maxHeight(), value))
  try { localStorage.setItem('zhiyi.terminal.height', String(height.value)) } catch { /* Optional layout persistence. */ }
}
function toggleMaximize() {
  if (maximized.value) { maximized.value = false; setHeight(restoreHeight) }
  else { restoreHeight = height.value; maximized.value = true; setHeight(maxHeight()) }
}
function beginResize(event: PointerEvent) {
  if (event.button !== 0) return
  event.preventDefault()
  finishResize?.()
  maximized.value = false
  const start = event.clientY, original = height.value
  const previous = document.body.style.cursor
  document.body.style.cursor = 'row-resize'
  const move = (current: PointerEvent) => setHeight(original + start - current.clientY)
  finishResize = () => {
    window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', finish)
    document.body.style.cursor = previous; finishResize = undefined
  }
  const finish = () => finishResize?.()
  window.addEventListener('pointermove', move); window.addEventListener('pointerup', finish, { once: true })
}
function resizeKey(event: KeyboardEvent) {
  if (!['ArrowUp', 'ArrowDown', 'Home'].includes(event.key)) return
  event.preventDefault(); maximized.value = false
  setHeight(event.key === 'Home' ? 280 : height.value + (event.key === 'ArrowUp' ? 20 : -20))
}
function runMore(action: () => void) { moreOpen.value = false; action() }
function clearActive() { if (terminalActiveId.value) clear(terminalActiveId.value) }

async function selectedDirectory(): Promise<string | undefined> {
  try {
    const response = await localFetch(apiUrl('/api/agentos/v2/workspaces/current'), { signal: AbortSignal.timeout(2000) })
    if (response.ok) { const data = await response.json(); if (data.workspaceRoot) return data.workspaceRoot }
    return (await getElectronBridge()?.workspace?.current())?.root
  } catch { return undefined }
}

async function chooseDirectory() {
  try {
    const selected = await getElectronBridge()?.dialog.openDirectory()
    if (selected) await createSession({ cwd: selected })
  } catch (cause) { error.value = cause instanceof Error ? cause.message : '选择目录失败' }
}

async function runTask(task: TerminalTask) {
  dialog.value = null
  await runTaskInHost(task)
}

watch(terminalActiveId, () => fitAll())
watch(terminalVisible, visible => {
  if (visible) void refresh()
  else stop()
})
onMounted(() => {
  try { const saved = Number(localStorage.getItem('zhiyi.terminal.height')); if (saved >= 160) setHeight(saved) } catch { /* Default height. */ }
  disposeToggleCommand = commands.register({
    id: 'terminal.toggle',
    title: '终端面板',
    category: '桌面',
    order: 70,
    keys: ['mod+backquote'],
    // 焦点本来就在终端里也必须能收起面板，因此不让位给 shell。
    terminalSafe: true,
    editableSafe: true,
    run: toggleDesktopTerminal
  })
  if (typeof ResizeObserver !== 'undefined') {
    observer = new ResizeObserver(fitAll)
    if (panesElement.value) observer.observe(panesElement.value)
  }
  if (terminalVisible.value) void refresh()
})
onBeforeUnmount(() => {
  finishResize?.(); observer?.disconnect()
  stop(); disposeToggleCommand?.(); disposeToggleCommand = null
})
</script>

<style scoped>
.desktop-terminal {
  --term-bg:#161619;
  --term-line:rgba(255,255,255,.08);
  --term-line-soft:rgba(255,255,255,.045);
  --term-text:#d7dae0;
  --term-muted:#8b8b96;
  --term-accent:var(--sem-running,#6ea8fe);
  position:relative;
  flex:0 0 auto;
  min-height:160px;
  min-width:0;
  display:flex;
  flex-direction:column;
  overflow:visible;
  container-type:inline-size;
  background:var(--term-bg);
  color:var(--term-text);
  border-top:1px solid var(--term-line);
  box-shadow:0 -14px 36px rgba(0,0,0,.2),inset 0 1px 0 rgba(255,255,255,.035);
  font-family:var(--font-sans,system-ui,sans-serif);
}
.desktop-terminal__resize { position:absolute; top:-5px; left:0; right:0; height:9px; z-index:5; display:flex; justify-content:center; cursor:row-resize; touch-action:none; }
.desktop-terminal__grip { width:28px; height:2px; margin-top:3px; border-radius:999px; background:rgba(255,255,255,.12); opacity:0; transition:opacity 160ms var(--ease-out,ease),width 160ms var(--ease-out,ease),background-color 160ms var(--ease-out,ease); }
.desktop-terminal:hover .desktop-terminal__grip { opacity:.35; }
.desktop-terminal__resize:hover .desktop-terminal__grip,
.desktop-terminal__resize:focus-visible .desktop-terminal__grip { width:36px; opacity:.9; background:rgba(255,255,255,.3); }
.desktop-terminal__resize:focus-visible .desktop-terminal__grip { background:var(--term-accent); }
.desktop-terminal__resize:focus-visible { outline:none; }
.desktop-terminal__header { position:relative; z-index:2; display:flex; flex:0 0 32px; min-width:0; align-items:center; gap:8px; padding:0 6px 0 10px; background:linear-gradient(180deg,#1c1c21 0%,#18181b 100%); border-bottom:1px solid var(--term-line-soft); }
.desktop-terminal__brand { display:flex; align-items:center; gap:6px; flex-shrink:0; min-width:0; height:18px; padding-right:9px; border-right:1px solid var(--term-line-soft); }
.desktop-terminal__brand-icon { display:grid; place-items:center; flex:0 0 18px; width:18px; height:18px; border-radius:5px; color:#aeb1bb; background:rgba(255,255,255,.045); border:1px solid rgba(255,255,255,.07); }
.desktop-terminal__brand-icon svg { width:11px; height:11px; }
.desktop-terminal__heading { flex-shrink:0; font-size:10.5px; font-weight:500; color:#b9b9c3; letter-spacing:.08em; white-space:nowrap; }
.desktop-terminal__count { display:inline-flex; align-items:center; justify-content:center; min-width:14px; height:14px; padding:0 3px; border-radius:999px; background:rgba(255,255,255,.05); color:#9d9da7; font:8px/1 var(--font-mono,Consolas,monospace); }
.desktop-terminal__tabs { display:flex; align-items:stretch; gap:1px; min-width:0; flex:1; overflow-x:auto; scrollbar-width:none; }
.desktop-terminal__tabs::-webkit-scrollbar { display:none; }
.desktop-terminal__tab { position:relative; display:flex; align-items:stretch; flex-shrink:0; }
.desktop-terminal__tab > button:first-child { position:relative; display:flex; align-items:center; gap:5px; padding:0 4px 0 9px; color:#7b7b86; font-size:10px; font-weight:500; letter-spacing:.08em; text-transform:uppercase; white-space:nowrap; transition:color 160ms var(--ease-out,ease); }
.desktop-terminal__tab:hover > button:first-child { color:#c5c5ce; }
.desktop-terminal__tab.active > button:first-child { color:#e8e8ee; }
.desktop-terminal__tab.active > button:first-child::after { content:''; position:absolute; left:9px; right:3px; bottom:0; height:1.5px; border-radius:1px; background:#dcdce2; opacity:.8; }
.desktop-terminal__tab-label { max-width:180px; overflow:hidden; text-overflow:ellipsis; }
.desktop-terminal__tab-close { display:grid; place-items:center; align-self:center; width:18px; height:18px; margin:0 2px 0 0; border-radius:3px; color:var(--term-muted); opacity:0; transition:opacity 140ms ease,background-color 140ms ease,color 140ms ease; }
.desktop-terminal__tab-close svg { width:8px; height:8px; }
.desktop-terminal__tab:hover .desktop-terminal__tab-close,
.desktop-terminal__tab.active .desktop-terminal__tab-close { opacity:.5; }
.desktop-terminal__tab-close:hover,.desktop-terminal__tab-close:focus-visible { opacity:1; background:rgba(255,255,255,.08); color:#ececf1; }
.desktop-terminal button { color:inherit; border:0; background:transparent; cursor:pointer; font:inherit; }
.desktop-terminal button:disabled { opacity:.3; cursor:default; }
.desktop-terminal button:focus-visible { outline:2px solid color-mix(in srgb,var(--term-accent) 55%,transparent); outline-offset:1px; }
.desktop-terminal__actions { display:flex; align-items:center; gap:1px; flex-shrink:0; margin-left:1px; }
.desktop-terminal__actions > button { display:grid; place-items:center; width:22px; height:22px; border-radius:5px; color:#878792; transition:background-color 140ms ease,color 140ms ease; }
.desktop-terminal__actions > button svg { width:12px; height:12px; }
.desktop-terminal__actions > button:hover:not(:disabled) { background:rgba(255,255,255,.07); color:#e6e6eb; }
.desktop-terminal__divider { width:1px; height:12px; margin:0 3px; background:var(--term-line-soft); }
.desktop-terminal__more { position:relative; display:none; }
.desktop-terminal__more-button { display:grid; place-items:center; width:22px; height:22px; border-radius:5px; color:#878792; }
.desktop-terminal__more-button svg { width:13px; height:13px; }
.desktop-terminal__more-button:hover { background:rgba(255,255,255,.07); color:#e6e6eb; }
.desktop-terminal__more-panel { position:absolute; top:calc(100% + 5px); right:0; z-index:30; display:flex; flex-direction:column; min-width:172px; padding:5px; background:#202024; border:1px solid rgba(255,255,255,.1); border-radius:9px; box-shadow:0 14px 32px rgba(0,0,0,.42); }
.desktop-terminal__more-panel button { padding:5px 9px; color:#d7dae0; font-size:12px; text-align:left; border-radius:6px; }
.desktop-terminal__more-panel button:hover:not(:disabled) { background:rgba(255,255,255,.08); }

.desktop-terminal__panes { flex:1; min-height:0; min-width:0; display:flex; gap:0; overflow:clip; background:var(--term-bg); }
.desktop-terminal__panes.is-split { gap:1px; background:var(--term-line-soft); }
.desktop-terminal__pane { position:relative; flex:1 1 0; min-width:0; min-height:0; overflow:clip; padding:7px 8px 0 12px; background:var(--term-bg); cursor:text; }
/* 内边距放在分栏上而不是 .xterm 上：.xterm 与视口的底色来源不同，
   在 .xterm 上留白会在终端四周露出一圈异色「边框」。 */
.desktop-terminal__pane :deep(.xterm) { height:100%; background-color:var(--term-bg); }
.desktop-terminal__pane :deep(.xterm-viewport),
.desktop-terminal__pane :deep(.xterm-screen) { background-color:var(--term-bg) !important; }
.desktop-terminal__panes.is-split .desktop-terminal__pane.active::before { content:''; position:absolute; top:0; left:0; right:0; height:1.5px; background:var(--term-accent); opacity:.75; }
.desktop-terminal__pane :deep(.xterm-viewport)::-webkit-scrollbar { width:9px; }
.desktop-terminal__pane :deep(.xterm-viewport)::-webkit-scrollbar-thumb { background:rgba(255,255,255,.13); border:3px solid transparent; background-clip:padding-box; border-radius:999px; }
.desktop-terminal__pane :deep(.xterm-viewport)::-webkit-scrollbar-thumb:hover { background:rgba(255,255,255,.24); border:3px solid transparent; background-clip:padding-box; border-radius:999px; }

.desktop-terminal__status { display:flex; align-items:center; gap:6px; height:22px; flex:0 0 22px; padding:0 9px 0 12px; color:#84848f; background:rgba(0,0,0,.16); border-top:1px solid var(--term-line-soft); font:10px var(--font-sans,system-ui,sans-serif); letter-spacing:.02em; }
.desktop-terminal__status-glyph { width:13px; height:13px; flex-shrink:0; color:#6f6f7a; transition:color 200ms ease; }
.desktop-terminal__status-glyph.running { color:#7fbf76; }
.desktop-terminal__status-glyph.exited { color:#b5766f; }
.desktop-terminal__exit-dot { width:5px; height:5px; border-radius:50%; background:#5f5f69; flex-shrink:0; }
.desktop-terminal__cwd { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; margin-left:3px; padding-left:8px; border-left:1px solid var(--term-line-soft); color:#62626c; font:9.5px var(--font-mono,Consolas,monospace); }
.desktop-terminal__split-badge { padding:0 6px; border-radius:999px; background:rgba(255,255,255,.05); color:#9d9da7; font-size:9px; }
.desktop-terminal__shortcut { display:flex; align-items:center; gap:3px; margin-left:auto; }
.desktop-terminal__shortcut kbd,.desktop-terminal__empty-hint kbd { display:inline-flex; align-items:center; justify-content:center; min-width:12px; height:13px; padding:0 3px; border:1px solid rgba(255,255,255,.07); border-radius:3px; background:rgba(255,255,255,.04); color:#82828c; font:8px/1 var(--font-mono,Consolas,monospace); }
.desktop-terminal__error { display:flex; align-items:center; justify-content:space-between; gap:10px; padding:7px 12px; background:color-mix(in srgb,var(--sem-failed,#e06c75) 11%,var(--term-bg)); border-bottom:1px solid color-mix(in srgb,var(--sem-failed,#e06c75) 22%,transparent); color:#e8b5ae; font-size:10.5px; }
.desktop-terminal__error button { padding:2px 0; color:#f0c4be; text-decoration:underline; text-underline-offset:2px; white-space:nowrap; }
.desktop-terminal__empty { position:absolute; inset:38px 10px 22px; display:flex; flex-direction:column; align-items:center; justify-content:center; gap:6px; color:#777781; font-size:11.5px; text-align:center; pointer-events:none; }
.desktop-terminal__empty-icon { display:grid; place-items:center; width:36px; height:36px; margin-bottom:1px; border-radius:10px; color:#b0b0bb; background:linear-gradient(180deg,rgba(255,255,255,.07),rgba(255,255,255,.02)); border:1px solid rgba(255,255,255,.08); box-shadow:0 10px 24px rgba(0,0,0,.24),inset 0 1px 0 rgba(255,255,255,.06); }
.desktop-terminal__empty-icon svg { width:18px; height:18px; }
.desktop-terminal__empty strong { font-size:12px; font-weight:500; color:#c9c9d2; letter-spacing:.01em; }
.desktop-terminal__empty p { margin:0; font-size:10.5px; color:#6d6d77; }
.desktop-terminal__empty button { pointer-events:auto; display:inline-flex; align-items:center; gap:5px; height:26px; margin-top:2px; padding:0 10px; border:1px solid rgba(255,255,255,.12); border-radius:5px; background:rgba(255,255,255,.05); color:#dedee4; font-size:10.5px; transition:background-color 140ms ease,border-color 140ms ease; }
.desktop-terminal__empty button svg { width:11px; height:11px; }
.desktop-terminal__empty button:hover { background:rgba(255,255,255,.09); border-color:rgba(255,255,255,.2); }
.desktop-terminal__empty-hint { display:flex; align-items:center; gap:3px; color:#5f5f69; font:8.5px var(--font-mono,Consolas,monospace); }
.desktop-terminal.is-compact .desktop-terminal__empty { inset:36px 10px 20px; gap:5px; }
.desktop-terminal.is-compact .desktop-terminal__empty p,
.desktop-terminal.is-compact .desktop-terminal__empty-hint { display:none; }
.desktop-terminal.is-compact .desktop-terminal__empty-icon { width:30px; height:30px; border-radius:8px; }
.desktop-terminal.is-compact .desktop-terminal__empty-icon svg { width:16px; height:16px; }
.desktop-terminal.is-compact .desktop-terminal__empty button { height:24px; margin-top:0; }

/* 窄面板：次要按钮收进「⋯」，不截断、不换行 */
@container (max-width: 520px) {
  .desktop-terminal__actions > .is-optional,
  .desktop-terminal__divider { display:none; }
  .desktop-terminal__more { display:block; }
  .desktop-terminal__shortcut { display:none; }
}
@container (max-width: 380px) {
  .desktop-terminal__heading { display:none; }
  .desktop-terminal__brand { padding-right:8px; }
  .desktop-terminal__cwd { display:none; }
}
@media(prefers-reduced-motion:reduce) {
  .desktop-terminal__grip,.desktop-terminal__tab > button:first-child,.desktop-terminal__tab-close,.desktop-terminal__actions > button,.desktop-terminal__empty button,.desktop-terminal__status-glyph { transition:none; }
}
</style>

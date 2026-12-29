<template>
  <section class="local-terminal" aria-label="本机终端">
    <header class="local-terminal__header">
      <span class="local-terminal__status" :class="`is-${activeSession?.state || 'idle'}`" role="status"><svg class="local-terminal__status-glyph" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m3.6 5.4 2.6 2.6-2.6 2.6" /><path d="M8.6 10.8h3.8" /></svg>{{ statusLabel }}</span>
      <div class="local-terminal__actions">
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
        <button type="button" aria-label="清空终端显示" title="清空显示（保留 Shell 会话）" :disabled="!terminalActiveId" @click="clearActive">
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
      <div v-for="(session, index) in sessions" :key="session.id" class="local-terminal__tab" :class="{ 'is-active': session.id === terminalActiveId }">
        <button type="button" role="tab"
          :aria-selected="session.id === terminalActiveId"
          :title="[session.profileName, session.cwd].filter(Boolean).join(' · ')" @click="showSession(session.id)">
          <TerminalProfileIcon :profile-id="session.profileId" :name="session.profileName" />{{ session.profileName }}<i v-if="session.state === 'exited'" title="会话已退出" aria-label="已退出"></i>
        </button>
        <button type="button" class="local-terminal__tab-close" :aria-label="`关闭终端 ${index + 1}`" title="终止并关闭此终端" @click="closeSession(session.id)">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M18 6 6 18M6 6l12 12" /></svg>
        </button>
      </div>
    </nav>

    <div v-if="error" class="local-terminal__error" role="alert">
      <span>{{ error }}</span><button type="button" :disabled="busy" @click="refresh">重试</button>
    </div>

    <div ref="panesElement" class="local-terminal__panes" :class="{ 'is-split': isSplit }">
      <div
        v-for="id in paneIds"
        :key="id"
        class="local-terminal__pane"
        :class="{ active: id === terminalActiveId }"
        :ref="element => setPaneHost(id, element)"
        @pointerdown="focusPane(id)"
      ></div>
    </div>

    <div v-if="placeholder" class="local-terminal__empty">
      <BrandLoader v-if="placeholder.loading" :size="40" compact :title="placeholder.title" />
      <BrandEmpty v-else :size="48" compact :title="placeholder.title" :text="placeholder.hint || ''" />
      <button v-if="placeholder.action" type="button" @click="terminalVisible = false">{{ placeholder.action }}</button>
    </div>

    <footer class="local-terminal__footer">
      <span class="local-terminal__cwd" :title="activeSession?.cwd ? `启动目录：${activeSession.cwd}` : ''">{{ activeSession?.cwd || '当前工作区' }}</span>
      <span v-if="isSplit" class="local-terminal__split-badge">{{ paneIds.length }} 个分栏</span>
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
import { computed, onActivated, onBeforeUnmount, onDeactivated, onMounted, ref, watch } from 'vue'
import '@xterm/xterm/css/xterm.css'
import BrandEmpty from '@/components/common/BrandEmpty.vue'
import BrandLoader from '@/components/common/BrandLoader.vue'
import { apiUrl, localFetch } from '@/platform/api'
import { getElectronBridge } from '@/platform/electron/bridge'
import { terminalActiveId, terminalVisible } from '@/composables/useDesktopTerminal'
import TerminalProfileMenu from '@/components/terminal/TerminalProfileMenu.vue'
import TerminalProfileIcon from '@/components/terminal/TerminalProfileIcon.vue'
import TerminalDialogs from '@/components/terminal/TerminalDialogs.vue'
import { useTerminalHost } from '@/components/terminal/useTerminalHost'
import { terminalSettings, type TerminalTask } from '@/components/terminal/terminalPrefs'

const props = defineProps<{ active: boolean }>()
const panesElement = ref<HTMLElement | null>(null)
// 对话页被 keep-alive 切走时整棵子树脱离文档，终端必须随之停渲染。
const hostActive = ref(true)
const dialog = ref<'settings' | 'tasks' | 'run-task' | null>(null)
const visible = computed(() => props.active && hostActive.value)
let observer: ResizeObserver | undefined

const {
  sessions, profiles, paneIds, busy, error, bridgeAvailable, activeSession, isSplit,
  setPaneHost, fitAll, stop, refresh, createSession, split, closeSession,
  showSession, clear, focusPane, runTask: runTaskInHost
} = useTerminalHost({
  // 同一个 Shell 会话只有一个 PTY 尺寸：底部终端坞显示时这里让位。
  active: () => visible.value && !terminalVisible.value,
  measureHost: () => panesElement.value,
  rows: 24,
  resolveDirectory: workspaceDirectory
})

// 桥是否存在不是响应式数据：每次进入面板都重新读取，否则计算属性会停在首次的结果上。
const statusLabel = computed(() => {
  if (!bridgeAvailable.value) return '终端不可用'
  if (busy.value && !activeSession.value) return '正在连接'
  if (!activeSession.value) return '本地会话'
  return activeSession.value.state === 'exited' ? `已退出 · ${activeSession.value.exitCode ?? '—'}` : '本机终端'
})

const placeholder = computed<{ title: string; hint?: string; action?: string; loading?: boolean } | null>(() => {
  if (!bridgeAvailable.value) return { title: '终端仅在桌面应用中可用', hint: '请通过桌面图标重新打开知弈' }
  if (terminalVisible.value) return { title: '终端正在底部面板显示', hint: '两处同时渲染会让输出错位', action: '在这里显示' }
  if (busy.value && !activeSession.value) return { title: '正在连接本地终端…', loading: true }
  if (!activeSession.value && !error.value) return { title: '在工作区中开始一个终端会话', hint: '点击右上角「＋」新建终端' }
  return null
})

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

function clearActive() { if (terminalActiveId.value) clear(terminalActiveId.value) }
async function closeActive() { if (terminalActiveId.value) await closeSession(terminalActiveId.value) }
async function runTask(task: TerminalTask) { dialog.value = null; await runTaskInHost(task) }

// 右侧栏接管渲染：会话本身保留，底部终端坞只是收起。
async function takeOver() {
  stop()
  if (terminalVisible.value) terminalVisible.value = false
  await refresh()
}

watch(visible, value => { if (value) void takeOver(); else stop() })
watch(terminalActiveId, () => fitAll())
watch(terminalVisible, value => {
  if (value) stop()
  // 底部坞可能在显示期间新建或关闭过会话：重新对表后再渲染。
  else if (visible.value) void takeOver()
})
onMounted(() => {
  if (typeof ResizeObserver !== 'undefined') {
    observer = new ResizeObserver(fitAll)
    if (panesElement.value) observer.observe(panesElement.value)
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
.local-terminal__status { display: inline-flex; min-width: 0; align-items: center; gap: 6px; overflow: hidden; color: #a6a6b1; font-size: 11px; letter-spacing: .02em; white-space: nowrap; text-overflow: ellipsis; }
.local-terminal__status-glyph { width: 13px; height: 13px; flex: 0 0 auto; color: #6f6f7a; transition: color 200ms ease; }
.local-terminal__status.is-running .local-terminal__status-glyph { color: #7fbf76; }
.local-terminal__status.is-exited { color: #8b8b96; }
.local-terminal__status.is-exited .local-terminal__status-glyph { color: #b5766f; }
.local-terminal__actions { display: flex; flex: 0 0 auto; align-items: center; gap: 1px; }
.local-terminal__actions > button { display: grid; width: 22px; height: 22px; flex: 0 0 auto; place-items: center; padding: 0; color: #878792; border: 0; border-radius: 5px; background: transparent; cursor: pointer; transition: background-color 140ms ease, color 140ms ease; }
.local-terminal__actions > button svg { width: 12px; height: 12px; }
.local-terminal__actions > button:hover:not(:disabled) { background: rgba(255, 255, 255, .07); color: #e6e6eb; }
.local-terminal__actions > button:disabled { opacity: .3; cursor: default; }
.local-terminal__tabs { display: flex; flex: 0 0 auto; gap: 1px; padding: 0 6px; overflow-x: auto; background: #18181b; border-bottom: 1px solid var(--lt-line-soft); }
.local-terminal__tab { position: relative; display: flex; align-items: stretch; flex: 0 0 auto; }
.local-terminal__tab > button:first-child { position: relative; display: flex; align-items: center; gap: 5px; height: 26px; padding: 0 4px 0 8px; color: #7b7b86; border: 0; background: transparent; cursor: pointer; font: 10px var(--font-sans, system-ui, sans-serif); white-space: nowrap; transition: color 160ms ease; }
.local-terminal__tab > button:first-child:hover { color: #c5c5ce; }
.local-terminal__tab.is-active > button:first-child { color: #e8e8ee; }
.local-terminal__tab.is-active > button:first-child::after { content: ''; position: absolute; right: 3px; bottom: 0; left: 8px; height: 1.5px; border-radius: 1px; background: #dcdce2; opacity: .8; }
.local-terminal__tab-close { display: grid; place-items: center; align-self: center; width: 16px; height: 16px; margin-right: 3px; padding: 0; color: #8b8b96; border: 0; border-radius: 3px; background: transparent; cursor: pointer; opacity: 0; transition: opacity 140ms ease, background-color 140ms ease, color 140ms ease; }
.local-terminal__tab-close svg { width: 8px; height: 8px; }
.local-terminal__tab:hover .local-terminal__tab-close,
.local-terminal__tab.is-active .local-terminal__tab-close { opacity: .55; }
.local-terminal__tab-close:hover,
.local-terminal__tab-close:focus-visible { opacity: 1; background: rgba(255, 255, 255, .08); color: #ececf1; }
.local-terminal__tabs i { width: 5px; height: 5px; border-radius: 50%; background: #5f5f69; }
.local-terminal__error { display: flex; flex: 0 0 auto; align-items: center; justify-content: space-between; gap: 10px; padding: 7px 12px; background: color-mix(in srgb, #e06c75 11%, var(--lt-bg)); border-bottom: 1px solid color-mix(in srgb, #e06c75 22%, transparent); color: #e8b5ae; font-size: 10.5px; }
.local-terminal__error button { flex: 0 0 auto; padding: 2px 0; color: #f0c4be; border: 0; background: transparent; text-decoration: underline; text-underline-offset: 2px; white-space: nowrap; cursor: pointer; font: inherit; }
.local-terminal__error button:disabled { opacity: .5; cursor: default; }
/* 画布只裁剪、不构成滚动容器：栏位较窄时 xterm 的隐藏输入框会落在画布外，overflow: hidden 仍会被焦点滚动带走，把终端内容裁掉一截。 */
.local-terminal__panes { flex: 1; min-height: 0; min-width: 0; display: flex; overflow: clip; background: var(--lt-bg); }
.local-terminal__panes.is-split { gap: 1px; background: var(--lt-line-soft); }
.local-terminal__pane { position: relative; flex: 1 1 0; min-width: 0; min-height: 0; overflow: clip; padding: 7px 8px 0 12px; background: var(--lt-bg); cursor: text; }
.local-terminal__panes.is-split .local-terminal__pane.active::before { content: ''; position: absolute; top: 0; left: 0; right: 0; height: 1.5px; background: #6ea8fe; opacity: .75; }
/* 内边距放在分栏上而不是 .xterm 上：.xterm 与视口的底色来源不同，
   在 .xterm 上留白会在终端四周露出一圈异色「边框」。 */
.local-terminal__pane :deep(.xterm) { height: 100%; background-color: var(--lt-bg); }
.local-terminal__pane :deep(.xterm-viewport),
.local-terminal__pane :deep(.xterm-screen) { background-color: var(--lt-bg) !important; }
.local-terminal__empty { position: absolute; inset: 34px 10px 22px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 8px; color: #777781; font-size: 11.5px; text-align: center; pointer-events: none; }
.local-terminal__empty button { height: 26px; margin-top: 2px; padding: 0 10px; pointer-events: auto; color: #dedee4; border: 1px solid rgba(255, 255, 255, .12); border-radius: 5px; background: rgba(255, 255, 255, .05); cursor: pointer; font-size: 10.5px; transition: background-color 140ms ease, border-color 140ms ease; }
.local-terminal__empty button:hover { background: rgba(255, 255, 255, .09); border-color: rgba(255, 255, 255, .2); }
.local-terminal__footer { display: flex; align-items: center; gap: 8px; flex: 0 0 22px; padding: 0 12px; background: rgba(0, 0, 0, .16); border-top: 1px solid var(--lt-line-soft); }
.local-terminal__cwd { overflow: hidden; color: #62626c; text-overflow: ellipsis; white-space: nowrap; font: 9.5px var(--font-mono, Consolas, monospace); }
.local-terminal__split-badge { padding: 0 6px; border-radius: 999px; background: rgba(255, 255, 255, .05); color: #9d9da7; font-size: 9px; }
.local-terminal button:focus-visible { outline: 2px solid color-mix(in srgb, #6ea8fe 55%, transparent); outline-offset: 1px; }
</style>

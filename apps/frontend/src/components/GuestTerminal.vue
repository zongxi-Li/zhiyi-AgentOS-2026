<template>
  <section class="guest-terminal" aria-label="rCore 终端">
    <header class="guest-terminal__header">
      <span class="guest-terminal__status" :class="statusClass" role="status">
        <svg class="guest-terminal__status-glyph" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m3.6 5.4 2.6 2.6-2.6 2.6" /><path d="M8.6 10.8h3.8" /></svg>{{ statusLabel }}
      </span>
      <div class="guest-terminal__actions">
        <button v-if="!connected" type="button" :aria-label="status === '未连接' ? '连接 rCore Guest' : '重试连接 rCore Guest'"
          :title="busy ? '正在连接' : status === '未连接' ? '连接 rCore Guest' : '重试连接 rCore Guest'" :disabled="busy" @click="connect">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M12 5v14M5 12h14" /></svg>
        </button>
        <button type="button" aria-label="清空终端显示" title="清空显示（保留 Shell 会话）" :disabled="!connected" @click="clearDisplay">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="m7 21-4.3-4.3c-1-1-1-2.5 0-3.4l9.6-9.6c1-1 2.5-1 3.4 0l5.6 5.6c1 1 1 2.5 0 3.4L13 21" />
            <path d="M22 21H7" />
          </svg>
        </button>
      </div>
    </header>

    <div v-if="error" class="guest-terminal__error" role="alert">
      <span>{{ error }}</span><button type="button" :disabled="busy" @click="connect">重试</button>
    </div>

    <div ref="surface" class="guest-terminal__surface" aria-label="rCore Guest 命令行" @pointerdown="focusTerminal" />

    <div v-if="!connected && !error" class="guest-terminal__empty">
      <BrandLoader v-if="busy" :size="36" compact :title="status" />
      <BrandEmpty v-else :size="56" compact title="rCore Guest 终端"
        :text="status === '未连接' ? '点击右上角「＋」连接 rCore Guest。' : status === 'Guest 终端已退出' ? '点击右上角「＋」开始新的会话。' : status" />
    </div>

    <footer class="guest-terminal__footer">
      <span class="guest-terminal__identity" :title="identity">{{ identity }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Terminal } from '@xterm/xterm'
import { FitAddon } from '@xterm/addon-fit'
import BrandEmpty from '@/components/common/BrandEmpty.vue'
import BrandLoader from '@/components/common/BrandLoader.vue'
import { terminalSettings } from '@/components/terminal/terminalPrefs'
import '@xterm/xterm/css/xterm.css'
import { apiUrl, localFetch } from '@/platform/api'

const props = defineProps<{ active: boolean }>()
const surface = ref<HTMLElement | null>(null)
const status = ref('未连接')
const connected = ref(false)
const busy = ref(false)
const error = ref('')
const pid = ref<number | null>(null)
const lifetime = new AbortController()
const settings = terminalSettings.value
const terminal = new Terminal({
  convertEol: true,
  cursorBlink: settings.cursorBlink,
  fontSize: settings.fontSize,
  lineHeight: 1.24,
  scrollback: 1500,
  fontFamily: 'Cascadia Code, Consolas, Microsoft YaHei, monospace',
  cursorStyle: 'bar',
  theme: {
    background: '#161619', foreground: '#d7dae0', cursor: '#e8e8ee', cursorAccent: '#161619', selectionBackground: '#334051',
    black: '#27272a', red: '#f07178', green: '#8bcb78', yellow: '#d9b86c', blue: '#82aaff', magenta: '#c099e8', cyan: '#7cc8cf', white: '#d7dae0',
  },
})
const fit = new FitAddon()
let pending = ''
let timer: ReturnType<typeof setTimeout> | undefined
const observer = new ResizeObserver(() => { if (props.active) fit.fit() })

const statusLabel = computed(() => {
  if (busy.value && !connected.value) return '正在连接'
  if (connected.value) return 'rCore 终端'
  if (status.value === 'Guest 终端已退出') return '已退出'
  return 'rCore 终端'
})
const statusClass = computed(() => ({
  'is-running': connected.value,
  'is-exited': status.value === 'Guest 终端已退出',
}))
const identity = computed(() => pid.value ? `rCore Guest · PID ${pid.value}` : 'rCore Guest')

async function rpc<T>(operation: string, parameters = {}): Promise<T> {
  const response = await localFetch(apiUrl(`/ai/chat/guest-terminal/${operation}`), {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(parameters),
    signal: AbortSignal.any([lifetime.signal, AbortSignal.timeout(12000)]),
  })
  if (!response.ok) {
    const payload = await response.json().catch(() => null)
    throw new Error(payload?.detail?.message || `终端请求失败（HTTP ${response.status}）`)
  }
  return response.json()
}

function schedule(delay: number) {
  clearTimeout(timer)
  if (props.active && connected.value && !lifetime.signal.aborted) timer = setTimeout(exchange, delay)
}

function disconnected(message: string, exited = false) {
  connected.value = false
  pending = ''
  pid.value = null
  if (exited) {
    error.value = ''
    status.value = 'Guest 终端已退出'
    return
  }
  status.value = /AOB hello handshake/i.test(message)
    ? 'Guest 握手超时，请确认 rCore 已以 OSCODE=1 启动，且 Bridge 端口配置一致。'
    : message
  error.value = status.value
}

async function exchange() {
  if (busy.value || !props.active || !connected.value) return
  busy.value = true
  let delay = 250
  try {
    const input = pending.slice(0, 32)
    const result = await rpc<{ accepted: number; closed: boolean; output_b64: string }>('exchange', { input })
    if (result.accepted < 0 || result.accepted > input.length) throw new Error('Guest 返回的输入长度无效')
    pending = pending.slice(result.accepted)
    if (result.output_b64) terminal.write(Uint8Array.from(atob(result.output_b64), value => value.charCodeAt(0)))
    if (result.closed) disconnected('Guest 终端已退出', true)
    delay = pending || result.output_b64 ? 35 : 250
  } catch (cause) {
    disconnected(cause instanceof Error ? cause.message : 'Guest 终端连接中断')
  } finally {
    busy.value = false
    schedule(delay)
  }
}

async function connect() {
  busy.value = true
  error.value = ''
  status.value = '正在连接 rCore Guest…'
  try {
    const result = await rpc<{ pid: number }>('open')
    connected.value = true
    pid.value = result.pid
    status.value = `rCore Guest · PID ${result.pid}`
    if (props.active) terminal.focus()
  } catch (cause) {
    disconnected(cause instanceof Error ? cause.message : '无法连接 Guest 终端')
  } finally {
    busy.value = false
    schedule(0)
  }
}

function clearDisplay() {
  if (!connected.value) return
  terminal.clear()
  if (props.active) terminal.focus()
}

function focusTerminal() {
  if (props.active) terminal.focus()
}

onMounted(() => {
  terminal.loadAddon(fit)
  terminal.open(surface.value!)
  observer.observe(surface.value!)
  terminal.onData(data => {
    if (!connected.value || data.includes('\x1b') || !/^[\x08\x0a\x0d\x20-\x7e\x7f]+$/.test(data)) return
    if (pending.length + data.length > 8192) return
    pending += data
    if (!busy.value) schedule(0)
  })
})
watch(() => props.active, async active => {
  clearTimeout(timer)
  if (!active) return
  await nextTick()
  fit.fit()
  schedule(0)
})
onBeforeUnmount(() => {
  lifetime.abort()
  clearTimeout(timer)
  observer.disconnect()
  terminal.dispose()
})
</script>

<style scoped>
.guest-terminal {
  --gt-bg: #161619;
  --gt-line-soft: rgba(255, 255, 255, .045);
  --gt-text: #d7dae0;
  --gt-muted: #8b8b96;
  position: relative;
  display: flex;
  flex: 1;
  min-width: 0;
  min-height: 0;
  flex-direction: column;
  background: var(--gt-bg);
  color: var(--gt-text);
  font-family: var(--font-sans, system-ui, sans-serif);
}
.guest-terminal__header {
  position: relative;
  z-index: 1;
  display: flex;
  flex: 0 0 34px;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 0 6px 0 12px;
  background: linear-gradient(180deg, #1c1c21 0%, #18181b 100%);
  border-bottom: 1px solid var(--gt-line-soft);
}
.guest-terminal__status { display: inline-flex; min-width: 0; align-items: center; gap: 6px; overflow: hidden; color: #a6a6b1; font-size: 11px; letter-spacing: .02em; white-space: nowrap; text-overflow: ellipsis; }
.guest-terminal__status-glyph { width: 13px; height: 13px; flex: 0 0 auto; color: #6f6f7a; transition: color 200ms ease; }
.guest-terminal__status.is-running .guest-terminal__status-glyph { color: #7fbf76; }
.guest-terminal__status.is-exited { color: #8b8b96; }
.guest-terminal__status.is-exited .guest-terminal__status-glyph { color: #b5766f; }
.guest-terminal__actions { display: flex; flex: 0 0 auto; align-items: center; gap: 1px; }
.guest-terminal__actions > button { display: grid; width: 22px; height: 22px; flex: 0 0 auto; place-items: center; padding: 0; color: #878792; border: 0; border-radius: 5px; background: transparent; cursor: pointer; transition: background-color 140ms ease, color 140ms ease; }
.guest-terminal__actions > button svg { width: 12px; height: 12px; }
.guest-terminal__actions > button:hover:not(:disabled) { background: rgba(255, 255, 255, .07); color: #e6e6eb; }
.guest-terminal__actions > button:disabled { opacity: .3; cursor: default; }
.guest-terminal__error { display: flex; flex: 0 0 auto; align-items: center; justify-content: space-between; gap: 10px; padding: 7px 12px; background: color-mix(in srgb, #e06c75 11%, var(--gt-bg)); border-bottom: 1px solid color-mix(in srgb, #e06c75 22%, transparent); color: #e8b5ae; font-size: 10.5px; }
.guest-terminal__error button { flex: 0 0 auto; padding: 2px 0; color: #f0c4be; border: 0; background: transparent; text-decoration: underline; text-underline-offset: 2px; white-space: nowrap; cursor: pointer; font: inherit; }
.guest-terminal__error button:disabled { opacity: .5; cursor: default; }
/* 画布只裁剪、不构成滚动容器：栏位较窄时 xterm 的隐藏输入框会落在画布外，overflow: hidden 仍会被焦点滚动带走，把终端内容裁掉一截。 */
.guest-terminal__surface { position: relative; flex: 1; min-height: 0; min-width: 0; overflow: clip; padding: 7px 8px 0 12px; background: var(--gt-bg); cursor: text; }
/* 内边距放在画布上而不是 .xterm 上：.xterm 与视口的底色来源不同，在 .xterm 上留白会在终端四周露出一圈异色「边框」。 */
.guest-terminal__surface :deep(.xterm) { height: 100%; background-color: var(--gt-bg); }
.guest-terminal__surface :deep(.xterm-viewport),
.guest-terminal__surface :deep(.xterm-screen) { background-color: var(--gt-bg) !important; }
.guest-terminal__empty { position: absolute; inset: 34px 10px 22px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 8px; color: #777781; font-size: 11.5px; text-align: center; pointer-events: none; }
.guest-terminal__footer { display: flex; align-items: center; gap: 8px; flex: 0 0 22px; padding: 0 12px; background: rgba(0, 0, 0, .16); border-top: 1px solid var(--gt-line-soft); }
.guest-terminal__identity { overflow: hidden; color: #62626c; text-overflow: ellipsis; white-space: nowrap; font: 9.5px var(--font-mono, Consolas, monospace); }
.guest-terminal button:focus-visible { outline: 2px solid color-mix(in srgb, #6ea8fe 55%, transparent); outline-offset: 1px; }
</style>

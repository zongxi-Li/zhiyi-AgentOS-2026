<template>
  <section class="guest-files" aria-label="rCore Guest 文件">
    <header class="guest-files__header">
      <div class="guest-files__heading">
        <el-icon aria-hidden="true"><FolderOpened /></el-icon>
        <strong>Guest 文件</strong>
        <span class="guest-files__count" :title="`共 ${files.length} 个文件`">{{ visibleFiles.length }}</span>
        <span class="guest-files__connection" :class="`is-${connection}`" role="status"><i aria-hidden="true"></i>{{ connectionLabel }}</span>
      </div>
      <button class="guest-files__icon-button" type="button" aria-label="刷新 Guest 文件" title="刷新" :disabled="loading" @click="loadFiles">
        <el-icon :class="{ 'is-spinning': loading }"><Refresh /></el-icon>
      </button>
    </header>

    <div class="guest-files__sources" aria-label="Guest 文件来源">
      <button type="button" :aria-pressed="source === 'agent'" @click="source = 'agent'">Agent 文件</button>
      <button type="button" :aria-pressed="source === 'root'" @click="source = 'root'">Guest 根目录</button>
    </div>
    <GuestFileWatch v-if="source === 'agent' && activeTab?.fileId" :active="props.active" :file-id="activeTab.fileId" @report-ready="loadFiles" @open-report="openFile" />

    <label class="guest-files__search">
      <el-icon aria-hidden="true"><Search /></el-icon>
      <input v-model="filterText" type="search" aria-label="筛选 Guest 文件" placeholder="筛选文件名" />
      <button v-if="filterText" type="button" aria-label="清除筛选" @click="filterText = ''">×</button>
    </label>

    <div class="guest-files__list" role="listbox" aria-label="Guest 文件列表" :aria-busy="loading">
      <p v-if="loading && !files.length" class="guest-files__message" role="status">正在读取 Guest 文件…</p>
      <div v-else-if="error && !files.length" class="guest-files__message is-error" role="alert">
        <span>{{ error }}</span>
        <button type="button" @click="loadFiles">重试</button>
      </div>
      <p v-else-if="visibleFiles.length === 0" class="guest-files__message">
        {{ filterText ? (hasMore ? '已加载的文件中没有匹配项' : '没有匹配的文件') : '暂无文件' }}
      </p>
      <button
        v-for="file in visibleFiles"
        :key="file.name"
        class="guest-files__file"
        :class="{ 'is-active': activePath === file.name, 'is-open': openPaths.includes(file.name) }"
        type="button"
        role="option"
        :aria-selected="activePath === file.name"
        :title="file.name"
        @click="openFile(file.name)"
      >
        <el-icon aria-hidden="true"><Document /></el-icon>
        <span>{{ file.name }}</span>
        <span v-if="openPaths.includes(file.name)" class="guest-files__opened-mark" aria-hidden="true"></span>
      </button>
      <p v-if="listError" class="guest-files__message is-error" role="alert">{{ listError }}</p>
      <button v-if="hasMore" class="guest-files__more" type="button" :disabled="loadingMore" @click="loadNextPage">
        {{ loadingMore ? '正在加载…' : '加载更多文件' }}
      </button>
    </div>

    <section class="guest-files__preview" aria-label="Guest 文件预览">
      <nav v-if="tabs.length" class="guest-files__tabs" role="tablist" aria-label="已打开的 Guest 文件">
        <div v-for="tab in tabs" :key="tab.path" class="guest-files__tab" :class="{ 'is-active': tab.path === activePath }">
          <button type="button" role="tab" :aria-selected="tab.path === activePath" :title="tab.path" @click="activePath = tab.path">{{ tab.path }}</button>
          <button type="button" :aria-label="`关闭 ${tab.path}`" title="关闭" @click="closeTab(tab.path)">×</button>
        </div>
      </nav>

      <div v-if="!activeTab" class="guest-files__empty-preview">
        <el-icon aria-hidden="true"><Document /></el-icon>
        <span>选择文件以预览</span>
      </div>
      <div v-else class="guest-files__document" :aria-busy="activeTab.loading">
        <div class="guest-files__document-toolbar">
          <el-icon aria-hidden="true"><Document /></el-icon>
          <span class="guest-files__document-path" :title="activeTab.path"><span class="guest-files__document-dir">{{ pathDir(activeTab.path) }}</span><span class="guest-files__document-name">{{ pathBase(activeTab.path) }}</span></span>
          <template v-if="!activeTab.unsupported">
            <span class="guest-files__document-meta">{{ activeLines.length }} 行</span>
            <button type="button" class="guest-files__ghost-button" title="复制文件内容" aria-label="复制文件内容" :disabled="!activeTab.content" @click="copyActive">{{ copied ? '已复制' : '复制' }}</button>
            <button type="button" class="guest-files__ghost-button" :disabled="activeTab.loading" title="重新读取" aria-label="重新读取文件" @click="reloadActive">重新读取</button>
          </template>
        </div>
        <p v-if="activeTab.unsupported" class="guest-files__message" role="status">此文件无法作为 UTF-8 文本预览</p>
        <p v-else-if="activeTab.loading && !activeTab.content" class="guest-files__message" role="status">正在读取文件…</p>
        <div v-else-if="activeTab.error && !activeTab.content" class="guest-files__preview-error" role="alert">
          <span>{{ activeTab.error }}</span>
          <button type="button" @click="reloadActive">重试</button>
        </div>
        <div v-else class="guest-files__code-scroll">
          <div v-if="activeTab.error" class="guest-files__inline-error" role="alert">{{ activeTab.error }}</div>
          <div v-for="(line, index) in activeLines" :key="index" class="guest-files__line">
            <span class="guest-files__line-number" aria-hidden="true">{{ index + 1 }}</span>
            <span class="guest-files__line-text">{{ line || ' ' }}</span>
          </div>
          <p v-if="activeTab.loading" class="guest-files__message" role="status">正在继续读取…</p>
          <button v-else-if="!activeTab.eof" class="guest-files__read-more" type="button" @click="readMore(activeTab)">继续读取</button>
          <p v-else class="guest-files__eof">Guest 文件读取完成</p>
        </div>
      </div>
    </section>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { Document, FolderOpened, Refresh, Search } from '@element-plus/icons-vue'
import { apiUrl, localFetch } from '@/platform/api'
import GuestFileWatch from './GuestFileWatch.vue'

interface GuestFileEntry { name: string; file_id?: number }
interface GuestFileListing { entries: GuestFileEntry[]; next_offset: number; has_more: boolean }
interface GuestFileTab {
  path: string
  content: string
  nextOffset: number
  eof: boolean
  loading: boolean
  unsupported: boolean
  error: string
  generation: number
  fileId?: number
}

const props = withDefaults(defineProps<{ active?: boolean; streaming?: boolean }>(), { active: true })
const source = ref<'agent' | 'root'>('agent')
const decoders = new WeakMap<GuestFileTab, TextDecoder>()
const files = ref<GuestFileEntry[]>([])
const tabs = ref<GuestFileTab[]>([])
const activePath = ref('')
const filterText = ref('')
const loading = ref(false)
const loadingMore = ref(false)
const error = ref('')
const listError = ref('')
const connection = ref<'checking' | 'connected' | 'offline' | 'outdated'>('checking')
const hasMore = ref(false)
const nextFileOffset = ref(0)
const connectionLabel = computed(() => ({ checking: '连接中', connected: '已连接', offline: '未连接', outdated: '服务待更新' })[connection.value])
const visibleFiles = computed(() => {
  const query = filterText.value.trim().toLocaleLowerCase()
  return query ? files.value.filter(file => file.name.toLocaleLowerCase().includes(query)) : files.value
})
const activeTab = computed(() => tabs.value.find(tab => tab.path === activePath.value) || null)
const activeLines = computed(() => activeTab.value ? activeTab.value.content.split('\n') : [])
const openPaths = computed(() => tabs.value.map(tab => tab.path))
const copied = ref(false)
let copiedTimer = 0
const pathBase = (path: string): string => path.split('/').pop() || path
const pathDir = (path: string): string => (path.includes('/') ? path.slice(0, path.lastIndexOf('/') + 1) : '')
let listingGeneration = 0

const detailMessage = (cause: any): string => {
  const detail = cause?.response?.data?.detail
  return typeof detail?.message === 'string' ? detail.message
    : typeof detail === 'string' ? detail
      : cause?.message || '无法连接 rCore Guest'
}

async function guestRequest<T>(path: string, signal?: AbortSignal): Promise<T> {
  const response = await localFetch(apiUrl(path), { signal })
  const payload = await response.json().catch(() => ({}))
  if (!response.ok) {
    const outdated = response.status === 404 && payload?.detail === 'Not Found'
    throw Object.assign(new Error(outdated ? '当前桌面服务尚未加载此接口' : detailMessage({ response: { data: payload } })), {
      code: outdated ? 'GUEST_API_OUTDATED' : payload?.detail?.code
    })
  }
  return payload as T
}

function listPath(offset: number): string {
  return source.value === 'agent' ? `/ai/chat/guest-agent-files?after=${offset}` : `/ai/chat/guest-files?offset=${offset}`
}

async function loadFiles(): Promise<void> {
  const generation = ++listingGeneration
  loading.value = true
  error.value = ''
  listError.value = ''
  files.value = []
  hasMore.value = false
  nextFileOffset.value = 0
  connection.value = 'checking'
  try {
    const next: GuestFileEntry[] = []
    const page = await guestRequest<GuestFileListing>(listPath(0))
    if (generation !== listingGeneration) return
    next.push(...(Array.isArray(page.entries) ? page.entries : []))
    files.value = next
    nextFileOffset.value = Number(page.next_offset) || 0
    hasMore.value = Boolean(page.has_more)
    connection.value = 'connected'
    // Keep the preview pane useful on first open instead of leaving a large
    // empty state until the user discovers that a file must be selected.
    if (!activePath.value && next[0]) openFile(next[0].name)
  } catch (cause) {
    if (generation !== listingGeneration) return
    error.value = detailMessage(cause)
    connection.value = cause instanceof Error && 'code' in cause && cause.code === 'GUEST_API_OUTDATED' ? 'outdated' : 'offline'
  } finally {
    if (generation === listingGeneration) loading.value = false
  }
}

async function loadNextPage(): Promise<void> {
  if (loadingMore.value || !files.value.length) return
  loadingMore.value = true
  listError.value = ''
  const generation = listingGeneration
  try {
    const page = await guestRequest<GuestFileListing>(listPath(nextFileOffset.value))
    if (generation !== listingGeneration) return
    const existing = new Set(files.value.map(file => file.name))
    files.value = [...files.value, ...page.entries.filter(file => !existing.has(file.name))]
    nextFileOffset.value = Number(page.next_offset) || nextFileOffset.value + page.entries.length
    hasMore.value = Boolean(page.has_more)
    loadingMore.value = false
  } catch (cause) {
    if (generation === listingGeneration) listError.value = detailMessage(cause)
  } finally {
    loadingMore.value = false
  }
}

async function readMore(tab: GuestFileTab, reset = false): Promise<void> {
  if (tab.loading || tab.unsupported) return
  const generation = ++tab.generation
  tab.loading = true
  tab.error = ''
  if (reset) {
    tab.content = ''
    tab.nextOffset = 0
    tab.eof = false
    decoders.delete(tab)
  }
  try {
    const path = tab.fileId === undefined
      ? `/ai/chat/guest-file?path=${encodeURIComponent(tab.path)}&offset=${tab.nextOffset}&limit=256`
      : `/ai/chat/guest-agent-file?file_id=${tab.fileId}&offset=${tab.nextOffset}`
    const result = await guestRequest<{ content?: string; content_b64?: string; next_offset: number; eof: boolean }>(path)
    if (generation !== tab.generation) return
    if (typeof result.content_b64 === 'string') {
      const decoder = decoders.get(tab) ?? new TextDecoder('utf-8', { fatal: true })
      decoders.set(tab, decoder)
      const bytes = Uint8Array.from(atob(result.content_b64), value => value.charCodeAt(0))
      try {
        tab.content += decoder.decode(bytes, { stream: !result.eof })
      } catch {
        tab.unsupported = true
        return
      }
    } else {
      tab.content += result.content ?? ''
    }
    tab.nextOffset = result.next_offset
    tab.eof = result.eof
    if (!result.eof && result.next_offset === 0) tab.error = 'Guest 返回了无效的读取位置'
  } catch (cause) {
    if (generation !== tab.generation) return
    if (cause instanceof Error && 'code' in cause && cause.code === 'FILE_BINARY') {
      tab.unsupported = true
    } else {
      tab.error = detailMessage(cause)
    }
  } finally {
    if (generation === tab.generation) tab.loading = false
  }
}

function openFile(path: string, id?: number): void {
  let tab = tabs.value.find(item => item.path === path)
  if (!tab) {
    const fileId = id ?? files.value.find(file => file.name === path)?.file_id
    tabs.value = [...tabs.value, { path, fileId, content: '', nextOffset: 0, eof: false, loading: false, unsupported: false, error: '', generation: 0 }]
    tab = tabs.value.find(item => item.path === path)
  }
  activePath.value = path
  if (tab && !tab.content && !tab.loading && !tab.error) void readMore(tab)
}

function closeTab(path: string): void {
  const index = tabs.value.findIndex(tab => tab.path === path)
  if (index < 0) return
  tabs.value[index]!.generation += 1
  tabs.value.splice(index, 1)
  if (activePath.value === path) activePath.value = tabs.value[Math.max(0, index - 1)]?.path || ''
}

function reloadActive(): void {
  if (activeTab.value) void readMore(activeTab.value, true)
}

async function copyActive(): Promise<void> {
  const content = activeTab.value?.content
  if (!content) return
  try {
    await navigator.clipboard.writeText(content)
    copied.value = true
    window.clearTimeout(copiedTimer)
    copiedTimer = window.setTimeout(() => { copied.value = false }, 1400)
  } catch {
    copied.value = false
  }
}

watch(activePath, () => { copied.value = false })

function refreshView() {
  tabs.value.forEach(tab => { tab.generation += 1 })
  tabs.value = []
  activePath.value = ''
  void loadFiles()
}

watch(source, refreshView)
watch(() => props.active, active => { if (active) void loadFiles() })
watch(() => props.streaming, (streaming, previous) => {
  if (!streaming && previous && props.active) void loadFiles()
})
onMounted(() => { if (props.active) void loadFiles() })
</script>

<style scoped>
.guest-files__sources { display: flex; gap: 8px; padding: 0 12px 8px; }
.guest-files__sources button { padding: 4px 8px; color: var(--text-muted); border: 1px solid var(--border-light); border-radius: 5px; background: transparent; cursor: pointer; font-size: 12px; }
.guest-files__sources button[aria-pressed='true'] { color: var(--text-primary); background: var(--bg-input); }
/* —— Codex 式右侧文件面板：细栏工具条 + 文件列表 + 行号代码卡片 —— */
.guest-files {
  --gf-hairline: color-mix(in srgb, var(--border-light) 62%, transparent);
  --gf-code-bg: color-mix(in srgb, var(--bg-app) 74%, #0b0d10);
  --gf-row-hover: color-mix(in srgb, var(--border-light) 26%, transparent);
  display: flex;
  flex: 1 1 auto;
  flex-direction: column;
  width: 100%;
  min-width: 0;
  min-height: 0;
  height: 100%;
  color: var(--text-primary);
  font: 12px/1.5 var(--font-sans, sans-serif);
}

/* 顶部工具条：单行细栏，图标 + 标题 + 计数 + 连接状态点 */
.guest-files__header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  min-height: 34px;
  padding: 0 8px 0 12px;
  border-bottom: 1px solid var(--gf-hairline);
}
.guest-files__heading { display: flex; min-width: 0; align-items: center; gap: 7px; }
.guest-files__heading strong { font-size: 12px; font-weight: 600; letter-spacing: 0.01em; white-space: nowrap; }
.guest-files__heading > .el-icon { color: var(--text-muted); font-size: 14px; }
.guest-files__count {
  padding: 0 6px;
  border-radius: 999px;
  background: color-mix(in srgb, var(--border-light) 42%, transparent);
  color: var(--text-secondary);
  font: 10.5px/16px var(--font-mono, monospace);
}
.guest-files__connection {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  overflow: hidden;
  color: var(--text-muted);
  font-size: 10.5px;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.guest-files__connection i { width: 6px; height: 6px; flex: 0 0 auto; border-radius: 50%; background: currentColor; opacity: 0.75; }
.guest-files__connection.is-connected { color: var(--success, #58b88a); }
.guest-files__connection.is-offline { color: var(--danger, #dc6464); }
.guest-files__icon-button {
  display: grid;
  width: 24px;
  height: 24px;
  flex: 0 0 auto;
  place-items: center;
  color: var(--text-muted);
  border: 0;
  border-radius: 6px;
  background: transparent;
  cursor: pointer;
  transition: color 140ms ease, background 140ms ease;
}
.guest-files__icon-button:hover:not(:disabled) { color: var(--text-primary); background: var(--gf-row-hover); }
.guest-files__icon-button:disabled { opacity: 0.5; cursor: default; }

/* 筛选框：无边框内嵌输入，聚焦才亮边 */
.guest-files__search {
  display: flex;
  align-items: center;
  gap: 7px;
  height: 28px;
  margin: 8px 10px 6px;
  padding: 0 9px;
  color: var(--text-muted);
  border: 1px solid transparent;
  border-radius: 7px;
  background: color-mix(in srgb, var(--bg-input) 88%, transparent);
  transition: border-color 140ms ease, background 140ms ease;
}
.guest-files__search:hover { border-color: color-mix(in srgb, var(--border-light) 70%, transparent); }
.guest-files__search:focus-within { border-color: color-mix(in srgb, var(--primary-color) 70%, var(--border-light)); background: var(--bg-input); }
.guest-files__search input { width: 100%; min-width: 0; color: var(--text-primary); outline: 0; border: 0; background: transparent; font: inherit; }
.guest-files__search input::placeholder { color: var(--text-muted); }
.guest-files__search input::-webkit-search-cancel-button { display: none; }
.guest-files__search button { width: 18px; height: 20px; padding: 0; color: var(--text-secondary); border: 0; background: transparent; cursor: pointer; font-size: 15px; line-height: 1; }
.guest-files__search button:hover { color: var(--text-primary); }

/* 文件列表：等宽文件名 + 激活态左侧色条 */
.guest-files__list {
  flex: 0 1 auto;
  max-height: 36%;
  min-height: 72px;
  overflow: auto;
  padding: 0 6px 6px;
  border-bottom: 1px solid var(--gf-hairline);
  scrollbar-width: thin;
}
.guest-files__file {
  position: relative;
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  min-height: 26px;
  padding: 3px 8px 3px 10px;
  color: var(--text-secondary);
  text-align: left;
  border: 0;
  border-radius: 6px;
  background: transparent;
  cursor: pointer;
  font: 11.5px/1.4 var(--font-mono, monospace);
  transition: color 120ms ease, background 120ms ease;
}
.guest-files__file:hover { color: var(--text-primary); background: var(--gf-row-hover); }
.guest-files__file.is-active { color: var(--text-primary); background: color-mix(in srgb, var(--primary-color) 18%, transparent); }
.guest-files__file.is-active::before {
  content: '';
  position: absolute;
  left: 2px;
  top: 6px;
  bottom: 6px;
  width: 2px;
  border-radius: 2px;
  background: var(--primary-color);
}
.guest-files__file > .el-icon { flex: 0 0 auto; color: var(--text-muted); font-size: 13px; }
.guest-files__file span:nth-child(2) { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.guest-files__opened-mark { width: 5px; height: 5px; flex: 0 0 auto; margin-left: auto; border-radius: 50%; background: var(--text-muted); opacity: 0.7; }
.guest-files__message { display: flex; align-items: center; gap: 8px; margin: 0; padding: 10px 9px; color: var(--text-muted); font-size: 11px; overflow-wrap: anywhere; }
.guest-files__message.is-error, .guest-files__preview-error { color: var(--danger, #dc6464); }
.guest-files__message button, .guest-files__preview-error button { flex: 0 0 auto; padding: 0; color: var(--primary-color); border: 0; background: transparent; font: inherit; cursor: pointer; }
.guest-files__more { width: 100%; padding: 7px; color: var(--text-secondary); border: 0; border-radius: 6px; background: transparent; font: inherit; cursor: pointer; }
.guest-files__more:hover:not(:disabled) { color: var(--text-primary); background: var(--gf-row-hover); }
.guest-files__more:disabled { opacity: 0.55; cursor: default; }

/* 预览区：标签页用下划线激活态 */
.guest-files__preview { display: flex; flex: 1 1 auto; flex-direction: column; min-height: 0; }
.guest-files__tabs {
  display: flex;
  flex: 0 0 auto;
  gap: 2px;
  min-height: 30px;
  padding: 0 6px;
  overflow-x: auto;
  border-bottom: 1px solid var(--gf-hairline);
  scrollbar-width: thin;
}
.guest-files__tab {
  display: flex;
  min-width: 0;
  max-width: 190px;
  align-items: center;
  border-bottom: 2px solid transparent;
  transition: background 120ms ease, border-color 120ms ease;
}
.guest-files__tab:hover { background: var(--gf-row-hover); }
.guest-files__tab.is-active { color: var(--text-primary); border-bottom-color: var(--primary-color); }
.guest-files__tab button { min-width: 0; height: 28px; padding: 0 4px 0 9px; overflow: hidden; color: var(--text-muted); text-overflow: ellipsis; white-space: nowrap; border: 0; background: transparent; font: 11.5px var(--font-mono, monospace); cursor: pointer; }
.guest-files__tab.is-active button { color: var(--text-primary); }
.guest-files__tab button:last-child { width: 22px; flex: 0 0 22px; padding: 0; color: var(--text-muted); font: 15px/1 var(--font-sans, sans-serif); border-radius: 4px; }
.guest-files__tab button:last-child:hover { color: var(--text-primary); background: color-mix(in srgb, var(--border-light) 34%, transparent); }

.guest-files__empty-preview { display: grid; flex: 1; place-content: center; justify-items: center; gap: 10px; color: var(--text-muted); font-size: 11px; }
.guest-files__empty-preview .el-icon {
  display: grid;
  width: 38px;
  height: 38px;
  place-items: center;
  border-radius: 10px;
  background: color-mix(in srgb, var(--border-light) 24%, transparent);
  color: var(--text-secondary);
  font-size: 18px;
}

.guest-files__document { display: flex; flex: 1; flex-direction: column; min-height: 0; }
.guest-files__document-toolbar {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: 7px;
  min-height: 32px;
  padding: 0 8px 0 12px;
  border-bottom: 1px solid color-mix(in srgb, var(--border-light) 45%, transparent);
}
.guest-files__document-toolbar > .el-icon { flex: 0 0 auto; color: var(--text-muted); font-size: 13px; }
.guest-files__document-path { min-width: 0; flex: 1; overflow: hidden; font: 11.5px var(--font-mono, monospace); text-overflow: ellipsis; white-space: nowrap; }
.guest-files__document-dir { color: var(--text-muted); }
.guest-files__document-name { color: var(--text-primary); }
.guest-files__document-meta { flex: 0 0 auto; color: var(--text-muted); font: 10.5px var(--font-mono, monospace); }
.guest-files__ghost-button {
  flex: 0 0 auto;
  height: 22px;
  padding: 0 7px;
  color: var(--text-secondary);
  border: 1px solid color-mix(in srgb, var(--border-light) 55%, transparent);
  border-radius: 5px;
  background: transparent;
  font: 11px/1 var(--font-sans, sans-serif);
  cursor: pointer;
  transition: color 120ms ease, background 120ms ease, border-color 120ms ease;
}
.guest-files__ghost-button:hover:not(:disabled) { color: var(--text-primary); border-color: var(--border-hover); background: var(--gf-row-hover); }
.guest-files__ghost-button:disabled { opacity: 0.5; cursor: default; }
.guest-files__preview-error { display: flex; align-items: center; gap: 8px; padding: 12px; font-size: 11px; overflow-wrap: anywhere; }

/* 代码区：粘性行号槽 + 悬停整行高亮 */
.guest-files__code-scroll {
  min-height: 0;
  flex: 1;
  overflow: auto;
  padding: 4px 0 10px;
  color: var(--text-primary);
  background: var(--gf-code-bg);
  font: 11.5px/1.7 var(--font-mono, monospace);
  tab-size: 4;
  scrollbar-width: thin;
}
.guest-files__line { display: grid; grid-template-columns: 46px minmax(0, 1fr); min-height: 19px; }
.guest-files__line:hover { background: color-mix(in srgb, var(--border-light) 18%, transparent); }
.guest-files__line-number {
  position: sticky;
  left: 0;
  display: block;
  padding: 0 12px 0 0;
  color: var(--text-disabled, #5a5a5a);
  text-align: right;
  user-select: none;
  background: var(--gf-code-bg);
}
.guest-files__line:hover .guest-files__line-number { background: color-mix(in srgb, var(--bg-app) 74%, #0b0d10); color: var(--text-muted); }
.guest-files__line-text { min-width: 0; padding-right: 14px; white-space: pre; }
.guest-files__read-more {
  display: block;
  margin: 8px 10px;
  padding: 5px 8px;
  color: var(--text-secondary);
  border: 1px solid color-mix(in srgb, var(--border-light) 55%, transparent);
  border-radius: 5px;
  background: transparent;
  font: inherit;
  cursor: pointer;
}
.guest-files__read-more:hover { color: var(--text-primary); background: var(--gf-row-hover); }
/* 读取完成：Codex 式居中灰条 */
.guest-files__eof {
  display: block;
  margin: 8px 8px 2px;
  padding: 4px 8px;
  border-radius: 5px;
  background: color-mix(in srgb, var(--border-light) 20%, transparent);
  color: var(--text-muted);
  text-align: center;
  font: 10.5px/1.4 var(--font-sans, sans-serif);
}
.guest-files__inline-error { margin: 6px 10px; padding: 5px 8px; border-radius: 5px; background: var(--danger-fade, color-mix(in srgb, var(--danger) 12%, transparent)); color: var(--danger, #dc6464); font: 11px var(--font-sans, sans-serif); overflow-wrap: anywhere; }
.is-spinning { animation: guest-files-spin 0.9s linear infinite; }
@keyframes guest-files-spin { to { transform: rotate(360deg); } }
</style>

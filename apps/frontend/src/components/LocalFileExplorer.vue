<template>
  <section class="local-files" :class="{ 'is-tree-collapsed': treeCollapsed }" aria-label="工作区文件">
    <!-- 预览主区：Codex 式「标签条 + 路径栏 + 正文」，文件树退到右侧侧栏 -->
    <div class="local-files__main">
      <nav class="local-files__tabs" role="tablist" aria-label="已打开的工作区文件">
        <div v-for="tab in tabs" :key="tab.path" class="local-files__tab" :class="{ 'is-active': tab.path === activeKey }">
          <button type="button" role="tab" :aria-selected="tab.path === activeKey" :title="tab.path" @click="activateTab(tab.path)">{{ tab.name }}</button>
          <button type="button" :aria-label="`关闭 ${tab.name}`" title="关闭" @click="closeTab(tab.path)">×</button>
        </div>
        <button
          class="local-files__icon-button local-files__tree-toggle"
          type="button"
          :aria-label="treeCollapsed ? '展开文件树' : '收起文件树'"
          :title="treeCollapsed ? '展开文件树' : '收起文件树'"
          :aria-expanded="!treeCollapsed"
          @click="treeCollapsed = !treeCollapsed"
        >
          <el-icon><Expand v-if="treeCollapsed" /><Fold v-else /></el-icon>
        </button>
      </nav>

      <div v-if="activeTab" class="local-files__pathbar">
        <button type="button" class="local-files__icon-button" aria-label="后退" title="后退" :disabled="!canGoBack" @click="stepHistory(-1)">
          <el-icon><ArrowLeft /></el-icon>
        </button>
        <button type="button" class="local-files__icon-button" aria-label="前进" title="前进" :disabled="!canGoForward" @click="stepHistory(1)">
          <el-icon><ArrowRight /></el-icon>
        </button>
        <div class="local-files__crumbs" :title="activeTab.path">
          <button type="button" class="local-files__crumb" :title="workspaceRoot || '工作区根目录'" @click="revealDirectory('.')">{{ workspaceName }}</button>
          <template v-for="segment in pathSegments" :key="segment.path">
            <span class="local-files__crumb-sep" aria-hidden="true">/</span>
            <button
              type="button"
              class="local-files__crumb"
              :class="{ 'is-current': segment.path === activeTab.path }"
              :title="segment.path"
              @click="segment.directory ? revealDirectory(segment.path) : undefined"
            >{{ segment.label }}</button>
          </template>
        </div>
        <span v-if="activeTab.note" class="local-files__document-meta">{{ activeTab.note }}</span>
        <span v-if="activeLines.length" class="local-files__document-meta">{{ activeLines.length }} 行</span>
        <button type="button" class="local-files__ghost-button" title="复制文件内容" aria-label="复制文件内容" :disabled="!activeTab.content" @click="copyActive">{{ copied ? '已复制' : '复制' }}</button>
        <button type="button" class="local-files__ghost-button" title="复制文件路径" aria-label="复制文件路径" @click="copyActivePath">{{ pathCopied ? '已复制路径' : '复制路径' }}</button>
        <button type="button" class="local-files__ghost-button" :disabled="activeTab.loading" title="重新读取" aria-label="重新读取文件" @click="reloadActive">重新读取</button>
      </div>

      <div v-if="!activeTab" class="local-files__empty-preview">
        <el-icon aria-hidden="true"><Document /></el-icon>
        <strong>选择文件以预览</strong>
        <span>从右侧文件树里打开一个文件</span>
      </div>
      <div v-else class="local-files__document" :aria-busy="activeTab.loading">
        <div v-if="activeTab.kind === 'unsupported'" class="local-files__empty-preview">
          <el-icon aria-hidden="true"><Document /></el-icon>
          <strong>暂不支持预览此文件</strong>
          <span>{{ activeTab.reason || '此文件暂不支持预览' }}</span>
          <span>可复制路径后在其他应用中打开</span>
        </div>
        <p v-else-if="activeTab.loading && !activeTab.content" class="local-files__message" role="status">正在读取文件…</p>
        <div v-else-if="activeTab.error && !activeTab.content" class="local-files__preview-error" role="alert">
          <span>{{ activeTab.error }}</span>
          <button type="button" @click="reloadActive">重试</button>
        </div>
        <img v-else-if="activeTab.kind === 'image'" class="local-files__image" :src="activeTab.content" :alt="activeTab.name" />
        <div v-else class="local-files__code-scroll">
          <div v-if="activeTab.error" class="local-files__inline-error" role="alert">{{ activeTab.error }}</div>
          <div v-for="(line, index) in shownLines" :key="index" class="local-files__line">
            <span class="local-files__line-number" aria-hidden="true">{{ index + 1 }}</span>
            <span class="local-files__line-text">{{ line || ' ' }}</span>
          </div>
          <button v-if="activeLines.length > shownLines.length" class="local-files__read-more" type="button"
            @click="activeTab.shownLines += LINE_PAGE">显示更多行（还有 {{ activeLines.length - shownLines.length }} 行）</button>
          <p v-else class="local-files__eof">工作区文件读取完成</p>
        </div>
      </div>
    </div>

    <!-- 文件树侧栏：工作区状态 + 筛选 + 已打开 / 所有文件 -->
    <aside class="local-files__tree" aria-label="工作区文件树">
      <header class="local-files__header">
        <div class="local-files__heading">
          <el-icon aria-hidden="true"><FolderOpened /></el-icon>
          <strong>工作区文件</strong>
          <span class="local-files__count" :title="`根目录共 ${rootEntryCount} 项`">{{ rootEntryCount }}</span>
          <span class="local-files__connection" :class="`is-${connection}`" role="status"><i aria-hidden="true"></i>{{ connectionLabel }}</span>
        </div>
        <button class="local-files__icon-button" type="button" aria-label="刷新工作区文件" title="刷新" :disabled="rootLoading" @click="refresh">
          <el-icon :class="{ 'is-spinning': rootLoading }"><Refresh /></el-icon>
        </button>
      </header>

      <label class="local-files__search">
        <el-icon aria-hidden="true"><Search /></el-icon>
        <input v-model="filterText" type="search" aria-label="筛选已加载的文件" placeholder="筛选文件…" />
        <button v-if="filterText" type="button" aria-label="清除筛选" @click="filterText = ''">×</button>
      </label>

      <div class="local-files__tree-body">
        <div v-if="listError" class="local-files__message is-error" role="alert">
          <span>{{ listError }}</span>
          <button type="button" :disabled="rootLoading" @click="loadDir('.')">重试</button>
        </div>

        <p class="local-files__section">已打开的文件 <span>{{ tabs.length }}</span></p>
        <p v-if="!tabs.length" class="local-files__message">尚未打开文件</p>
        <button
          v-for="tab in tabs"
          :key="`open-${tab.path}`"
          class="local-files__open-item"
          :class="{ 'is-active': activeKey === tab.path }"
          type="button"
          :title="tab.path"
          @click="activateTab(tab.path)"
        >
          <el-icon aria-hidden="true"><Document /></el-icon>
          <span>{{ tab.name }}</span>
        </button>

        <p class="local-files__section">所有文件</p>
        <p v-if="rootLoading && !rootEntryCount" class="local-files__message" role="status">正在读取工作区文件…</p>
        <p v-else-if="connection === 'connected' && !treeRows.length" class="local-files__message">
          {{ filterText ? '已加载的目录中没有匹配项' : '空目录' }}
        </p>
        <template v-for="row in treeRows" :key="row.entry.path">
          <button
            class="local-files__row"
            :class="{ 'is-active': activeKey === row.entry.path, 'is-directory': row.entry.type === 'directory' }"
            type="button"
            role="treeitem"
            :aria-expanded="row.entry.type === 'directory' ? row.expanded : undefined"
            :aria-selected="row.entry.type === 'file' ? activeKey === row.entry.path : undefined"
            :style="{ paddingLeft: `${10 + row.depth * 14}px` }"
            :title="row.entry.type === 'directory' ? `展开或收起 ${row.entry.path}` : row.entry.path"
            @click="activate(row.entry)"
          >
            <span class="local-files__chevron" :class="{ 'is-expanded': row.expanded }" aria-hidden="true">
              <el-icon v-if="row.entry.type === 'directory'"><ArrowRight /></el-icon>
            </span>
            <el-icon aria-hidden="true">
              <FolderOpened v-if="row.entry.type === 'directory' && row.expanded" />
              <Folder v-else-if="row.entry.type === 'directory'" />
              <Document v-else />
            </el-icon>
            <span>{{ row.entry.name }}</span>
            <span v-if="row.loading" class="local-files__inline-status">加载中</span>
            <span v-if="openPaths.has(row.entry.path)" class="local-files__opened-mark" aria-hidden="true"></span>
          </button>
          <div v-if="row.expanded && row.error" class="local-files__message is-error" role="alert">
            <span>{{ row.error }}</span>
            <button type="button" @click="loadDir(row.entry.path)">重试</button>
          </div>
          <p v-else-if="row.expanded && row.empty" class="local-files__message local-files__message--nested">空文件夹</p>
        </template>
      </div>
    </aside>
  </section>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ArrowLeft, ArrowRight, Document, Expand, Fold, Folder, FolderOpened, Refresh, Search } from '@element-plus/icons-vue'
import type { WorkspaceFileEntry } from '@/services/api/agentos/types/workspace'
import {
  LocalWorkspaceError, listLocalWorkspace, previewNote, readLocalWorkspaceFile,
  sortWorkspaceEntries, workspaceFailureMessage, type LocalWorkspaceFailure,
} from '@/features/chat/localWorkspace'

// 长文件分段渲染：内容已整份取回，只是不同时铺开全部行。
const LINE_PAGE = 3000
type ConnectionState = 'checking' | 'connected' | LocalWorkspaceFailure
const CONNECTION_LABELS: Record<ConnectionState, string> = {
  checking: '连接中', connected: '已连接', untrusted: '未信任', denied: '无权限',
  offline: '未连接', outdated: '服务待更新', missing: '已失效', unsupported: '无法读取',
}

interface FileTab {
  path: string
  name: string
  content: string
  kind: string
  note: string
  reason: string
  loading: boolean
  error: string
  shownLines: number
  generation: number
}

interface DirState {
  entries: WorkspaceFileEntry[]
  loading: boolean
  loaded: boolean
  error: string
}

interface TreeRow {
  entry: WorkspaceFileEntry
  depth: number
  expanded: boolean
  loading: boolean
  error: string
  empty: boolean
}

const props = withDefaults(defineProps<{ active?: boolean; streaming?: boolean }>(), { active: true })
const tabs = ref<FileTab[]>([])
const dirs = ref<Record<string, DirState>>({})
const expanded = ref<string[]>([])
const workspaceRoot = ref('')
const activeKey = ref('')
const filterText = ref('')
const listError = ref('')
const connection = ref<ConnectionState>('checking')
const treeCollapsed = ref(false)
const history = ref<string[]>([])
const historyIndex = ref(-1)
const copied = ref(false)
const pathCopied = ref(false)
let copiedTimer = 0
let pathCopiedTimer = 0
const dirGenerations = new Map<string, number>()

const connectionLabel = computed(() => CONNECTION_LABELS[connection.value])
const rootState = computed<DirState | undefined>(() => dirs.value['.'])
const rootLoading = computed(() => rootState.value?.loading ?? false)
const rootEntryCount = computed(() => rootState.value?.entries.length ?? 0)
const workspaceName = computed(() => workspaceRoot.value.replace(/[\\/]+$/, '').split(/[\\/]/).pop() || '工作区')
const activeTab = computed(() => tabs.value.find(tab => tab.path === activeKey.value) || null)
const openPaths = computed(() => new Set(tabs.value.map(tab => tab.path)))
const activeLines = computed(() => {
  const tab = activeTab.value
  return tab && tab.kind !== 'image' && tab.kind !== 'unsupported' ? tab.content.split('\n') : []
})
const shownLines = computed(() => activeLines.value.slice(0, activeTab.value?.shownLines ?? LINE_PAGE))
const pathSegments = computed(() => {
  const path = activeTab.value?.path
  if (!path) return []
  const parts = path.split('/')
  return parts.map((label, index) => {
    const segmentPath = parts.slice(0, index + 1).join('/')
    return { label, path: segmentPath, directory: index < parts.length - 1 }
  })
})
const hasHistory = (delta: -1 | 1): boolean => {
  for (let index = historyIndex.value + delta; index >= 0 && index < history.value.length; index += delta) {
    if (tabs.value.some(tab => tab.path === history.value[index])) return true
  }
  return false
}
const canGoBack = computed(() => hasHistory(-1))
const canGoForward = computed(() => hasHistory(1))

// 只渲染已加载的目录；筛选只检查已取回的节点，不触发整树扫描。
const treeRows = computed<TreeRow[]>(() => {
  const query = filterText.value.trim().toLocaleLowerCase()
  const expandedSet = new Set(expanded.value)
  const rows: TreeRow[] = []
  const collect = (path: string, depth: number): boolean => {
    const dir = dirs.value[path]
    if (!dir) return false
    let matched = false
    for (const entry of dir.entries) {
      const isDirectory = entry.type === 'directory'
      const isExpanded = isDirectory && expandedSet.has(entry.path)
      const child = isExpanded ? dirs.value[entry.path] : undefined
      const start = rows.length
      rows.push({
        entry,
        depth,
        expanded: isExpanded,
        loading: child?.loading ?? false,
        error: child?.error ?? '',
        empty: Boolean(child?.loaded && !child.loading && !child.entries.length),
      })
      const childMatched = isExpanded ? collect(entry.path, depth + 1) : false
      const selfMatched = !query || entry.name.toLocaleLowerCase().includes(query)
      if (selfMatched || childMatched) matched = true
      else rows.splice(start)
    }
    return matched
  }
  collect('.', 0)
  return rows
})

const failureText = (cause: unknown, fallback: string): string =>
  cause instanceof LocalWorkspaceError ? workspaceFailureMessage(cause) : fallback

async function loadDir(path: string): Promise<void> {
  const generation = (dirGenerations.get(path) ?? 0) + 1
  dirGenerations.set(path, generation)
  const previous = dirs.value[path]
  dirs.value = {
    ...dirs.value,
    [path]: { entries: previous?.entries ?? [], loading: true, loaded: previous?.loaded ?? false, error: '' },
  }
  if (path === '.') {
    connection.value = 'checking'
    listError.value = ''
  }
  try {
    const page = await listLocalWorkspace(path)
    if (dirGenerations.get(path) !== generation) return
    workspaceRoot.value = page.workspaceRoot || workspaceRoot.value
    dirs.value = {
      ...dirs.value,
      [path]: { entries: sortWorkspaceEntries(page.entries || []), loading: false, loaded: true, error: '' },
    }
    if (path === '.') connection.value = 'connected'
  } catch (cause) {
    if (dirGenerations.get(path) !== generation) return
    const message = failureText(cause, '无法读取工作区文件')
    if (path === '.') {
      dirs.value = { ...dirs.value, [path]: { entries: [], loading: false, loaded: false, error: message } }
      listError.value = message
      if (cause instanceof LocalWorkspaceError) {
        // 服务可达只是目录没了：授权与连接状态如实保留。
        connection.value = cause.failure === 'missing' ? 'connected' : cause.failure
      } else {
        connection.value = 'offline'
      }
    } else {
      dirs.value = {
        ...dirs.value,
        [path]: { entries: previous?.entries ?? [], loading: false, loaded: previous?.loaded ?? false, error: message },
      }
    }
  }
}

function toggleDirectory(path: string): void {
  if (expanded.value.includes(path)) {
    expanded.value = expanded.value.filter(item => item !== path)
    return
  }
  expanded.value = [...expanded.value, path]
  if (!dirs.value[path]?.loaded && !dirs.value[path]?.loading) void loadDir(path)
}

function activate(entry: WorkspaceFileEntry): void {
  if (entry.type === 'directory') toggleDirectory(entry.path)
  else openFile(entry)
}

// 路径栏点目录段：把这一层在文件树里展开到可见。
async function revealDirectory(path: string): Promise<void> {
  if (path === '.') return
  const parts = path.split('/')
  for (let index = 1; index <= parts.length; index += 1) {
    const prefix = parts.slice(0, index).join('/')
    if (!expanded.value.includes(prefix)) expanded.value = [...expanded.value, prefix]
    if (!dirs.value[prefix]?.loaded && !dirs.value[prefix]?.loading) await loadDir(prefix)
  }
}

function pushHistory(path: string): void {
  const next = history.value.slice(0, historyIndex.value + 1)
  if (next[next.length - 1] === path) return
  next.push(path)
  history.value = next
  historyIndex.value = next.length - 1
}

function stepHistory(delta: -1 | 1): void {
  let index = historyIndex.value + delta
  while (index >= 0 && index < history.value.length) {
    const path = history.value[index]!
    if (tabs.value.some(tab => tab.path === path)) {
      historyIndex.value = index
      activeKey.value = path
      return
    }
    index += delta
  }
}

function activateTab(path: string): void {
  activeKey.value = path
  pushHistory(path)
}

function reloadActive(): void {
  if (activeTab.value) void readTab(activeTab.value)
}

async function readTab(tab: FileTab): Promise<void> {
  if (tab.loading) return
  const generation = ++tab.generation
  tab.loading = true
  tab.error = ''
  try {
    const file = await readLocalWorkspaceFile(tab.path)
    if (generation !== tab.generation) return
    // 预览与复制统一用 LF；原始字节不改动。
    tab.content = (file.content || '').replace(/\r\n?/g, '\n')
    tab.kind = file.kind || 'text'
    tab.note = previewNote(file)
    tab.reason = file.reason || ''
    tab.shownLines = LINE_PAGE
  } catch (cause) {
    if (generation !== tab.generation) return
    tab.error = failureText(cause, '无法读取文件')
  } finally {
    if (generation === tab.generation) tab.loading = false
  }
}

function openFile(entry: WorkspaceFileEntry): void {
  let tab = tabs.value.find(item => item.path === entry.path)
  if (!tab) {
    tabs.value = [...tabs.value, { path: entry.path, name: entry.name, content: '', kind: 'text', note: '', reason: '',
      loading: false, error: '', shownLines: LINE_PAGE, generation: 0 }]
    // Mutations must go through the reactive item the list holds, not the plain object just created.
    tab = tabs.value.find(item => item.path === entry.path)!
  }
  activeKey.value = entry.path
  pushHistory(entry.path)
  if (!tab.content && !tab.reason && !tab.error) void readTab(tab)
}

function closeTab(path: string): void {
  const index = tabs.value.findIndex(tab => tab.path === path)
  if (index < 0) return
  tabs.value[index]!.generation += 1
  tabs.value.splice(index, 1)
  if (activeKey.value === path) activeKey.value = tabs.value[Math.max(0, index - 1)]?.path || ''
}

// 一轮对话结束后目录和已打开的文件都可能被改动：整页重读，不保留旧内容。
function refresh(): void {
  void loadDir('.')
  for (const path of expanded.value) {
    if (dirs.value[path]?.loaded) void loadDir(path)
  }
  for (const tab of tabs.value) void readTab(tab)
}

// 信任的目录换了，旧工作区的路径与内容全部作废。
function onAuthorizationChanged(): void {
  for (const tab of tabs.value) tab.generation += 1
  dirGenerations.clear()
  tabs.value = []
  dirs.value = {}
  expanded.value = []
  activeKey.value = ''
  history.value = []
  historyIndex.value = -1
  filterText.value = ''
  if (props.active) void loadDir('.')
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

async function copyActivePath(): Promise<void> {
  const tab = activeTab.value
  if (!tab) return
  const root = workspaceRoot.value.replace(/[\\/]+$/, '')
  const absolute = root ? `${root}/${tab.path}` : tab.path
  try {
    await navigator.clipboard.writeText(absolute)
    pathCopied.value = true
    window.clearTimeout(pathCopiedTimer)
    pathCopiedTimer = window.setTimeout(() => { pathCopied.value = false }, 1400)
  } catch {
    pathCopied.value = false
  }
}

watch(activeKey, () => {
  copied.value = false
  pathCopied.value = false
})
watch(() => props.active, active => { if (active) void loadDir('.') })
watch(() => props.streaming, (streaming, previous) => {
  if (!streaming && previous && props.active) refresh()
})
onMounted(() => {
  window.addEventListener('workspace-authorization-changed', onAuthorizationChanged)
  if (props.active) void loadDir('.')
})
onBeforeUnmount(() => {
  dirGenerations.clear()
  window.clearTimeout(copiedTimer)
  window.clearTimeout(pathCopiedTimer)
  window.removeEventListener('workspace-authorization-changed', onAuthorizationChanged)
})
</script>

<style scoped>
/* —— Codex 式文件预览：左侧预览主区（标签条 + 路径栏 + 正文）+ 右侧文件树侧栏 —— */
.local-files {
  --lf-code-bg: color-mix(in srgb, var(--bg-app) 74%, #0b0d10);
  --lf-row-hover: color-mix(in srgb, var(--border-light) 26%, transparent);
  --lf-tree-bg: color-mix(in srgb, var(--bg-app) 46%, transparent);
  display: flex;
  flex: 1 1 auto;
  width: 100%;
  min-width: 0;
  min-height: 0;
  height: 100%;
  color: var(--text-primary);
  font: 12px/1.5 var(--font-sans, sans-serif);
}

.local-files__main {
  display: flex;
  flex: 1 1 auto;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
}

.local-files__tree {
  display: flex;
  flex: 0 0 auto;
  flex-direction: column;
  width: clamp(170px, 34%, 248px);
  min-height: 0;
  background: var(--lf-tree-bg);
}

.local-files.is-tree-collapsed .local-files__tree { display: none; }

.local-files__header {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  min-height: 34px;
  padding: 0 8px 0 12px;
}
.local-files__heading { display: flex; min-width: 0; align-items: center; gap: 7px; }
.local-files__heading strong { font-size: 12px; font-weight: 600; letter-spacing: 0.01em; white-space: nowrap; }
.local-files__heading > .el-icon { flex: 0 0 auto; color: var(--text-muted); font-size: 14px; }
.local-files__count {
  flex: 0 0 auto;
  padding: 0 6px;
  border-radius: 999px;
  background: color-mix(in srgb, var(--border-light) 42%, transparent);
  color: var(--text-secondary);
  font: 10.5px/16px var(--font-mono, monospace);
}
.local-files__connection {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  overflow: hidden;
  color: var(--text-muted);
  font-size: 10.5px;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.local-files__connection i { width: 6px; height: 6px; flex: 0 0 auto; border-radius: 50%; background: currentColor; opacity: 0.75; }
.local-files__connection.is-connected { color: var(--success, #58b88a); }
.local-files__connection.is-untrusted, .local-files__connection.is-denied { color: var(--warning, #d9b86c); }
.local-files__connection.is-offline { color: var(--danger, #dc6464); }
.local-files__icon-button {
  display: grid;
  width: 24px;
  height: 24px;
  flex: 0 0 auto;
  place-items: center;
  padding: 0;
  color: var(--text-muted);
  border: 0;
  border-radius: 6px;
  background: transparent;
  cursor: pointer;
  transition: color 140ms ease, background 140ms ease;
}
.local-files__icon-button:hover:not(:disabled) { color: var(--text-primary); background: var(--lf-row-hover); }
.local-files__icon-button:disabled { opacity: 0.4; cursor: default; }

/* 顶部标签条：与 Codex 同一形态，激活态用底部色条；右端是文件树开关 */
.local-files__tabs {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  gap: 2px;
  min-height: 32px;
  padding: 0 6px;
  overflow-x: auto;
  scrollbar-width: none;
}
.local-files__tabs::-webkit-scrollbar { display: none; }
.local-files__tab {
  display: flex;
  min-width: 0;
  max-width: 190px;
  flex: 0 0 auto;
  align-items: center;
  border-bottom: 2px solid transparent;
  transition: background 120ms ease, border-color 120ms ease;
}
.local-files__tab:hover { background: var(--lf-row-hover); }
.local-files__tab.is-active { color: var(--text-primary); border-bottom-color: var(--primary-color); }
.local-files__tab button { min-width: 0; height: 28px; padding: 0 4px 0 9px; overflow: hidden; color: var(--text-muted); text-overflow: ellipsis; white-space: nowrap; border: 0; background: transparent; font: 11.5px var(--font-mono, monospace); cursor: pointer; }
.local-files__tab.is-active button { color: var(--text-primary); }
.local-files__tab button:last-child { width: 22px; flex: 0 0 22px; padding: 0; color: var(--text-muted); font: 15px/1 var(--font-sans, sans-serif); border-radius: 4px; }
.local-files__tab button:last-child:hover { color: var(--text-primary); background: color-mix(in srgb, var(--border-light) 34%, transparent); }
.local-files__tree-toggle { margin-left: auto; }

/* 路径栏：后退/前进 + 面包屑 + 元信息 + 操作 */
.local-files__pathbar {
  display: flex;
  min-width: 0;
  flex: 0 0 auto;
  align-items: center;
  gap: 6px;
  min-height: 32px;
  padding: 0 8px 0 6px;
  border-bottom: 1px solid color-mix(in srgb, var(--border-light) 45%, transparent);
}
.local-files__crumbs { display: flex; min-width: 0; flex: 1; align-items: center; gap: 1px; overflow-x: auto; white-space: nowrap; scrollbar-width: none; }
.local-files__crumbs::-webkit-scrollbar { display: none; }
.local-files__crumb {
  max-width: 180px;
  flex: 0 0 auto;
  padding: 2px 5px;
  overflow: hidden;
  color: var(--text-muted);
  border: 0;
  border-radius: 4px;
  background: transparent;
  cursor: pointer;
  font: 11.5px/1.5 var(--font-mono, monospace);
  text-overflow: ellipsis;
  transition: color 140ms ease, background 140ms ease;
}
.local-files__crumb:hover { color: var(--text-primary); background: var(--lf-row-hover); }
.local-files__crumb.is-current { color: var(--text-primary); cursor: default; }
.local-files__crumb-sep { flex: 0 0 auto; color: var(--text-disabled, #5a5a5a); font: 11.5px var(--font-mono, monospace); }
.local-files__document-meta { flex: 0 0 auto; padding: 0 6px; border-radius: 999px; background: color-mix(in srgb, var(--border-light) 42%, transparent); color: var(--text-muted); font: 10.5px/16px var(--font-mono, monospace); }
.local-files__ghost-button {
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
.local-files__ghost-button:hover:not(:disabled) { color: var(--text-primary); border-color: var(--border-hover); background: var(--lf-row-hover); }
.local-files__ghost-button:disabled { opacity: 0.5; cursor: default; }

/* 空态与不支持态：Codex 式居中图标 + 主副文案 */
.local-files__empty-preview { display: grid; flex: 1; place-content: center; justify-items: center; gap: 8px; padding: 24px; color: var(--text-muted); font-size: 11px; text-align: center; }
.local-files__empty-preview strong { color: var(--text-primary); font-size: 12.5px; font-weight: 600; }
.local-files__empty-preview .el-icon {
  display: grid;
  width: 38px;
  height: 38px;
  place-items: center;
  border-radius: 10px;
  background: color-mix(in srgb, var(--border-light) 24%, transparent);
  color: var(--text-secondary);
  font-size: 18px;
}

.local-files__document { display: flex; flex: 1; flex-direction: column; min-height: 0; }
.local-files__preview-error { display: flex; align-items: center; gap: 8px; padding: 12px; font-size: 11px; color: var(--danger, #dc6464); overflow-wrap: anywhere; }
.local-files__preview-error button { flex: 0 0 auto; padding: 0; color: var(--primary-color); border: 0; background: transparent; font: inherit; cursor: pointer; }

/* 代码区：粘性行号槽 + 悬停整行高亮 */
.local-files__code-scroll {
  min-height: 0;
  flex: 1;
  overflow: auto;
  padding: 4px 0 10px;
  color: var(--text-primary);
  background: var(--lf-code-bg);
  font: 11.5px/1.7 var(--font-mono, monospace);
  tab-size: 4;
}
.local-files__line { display: grid; grid-template-columns: 46px minmax(0, 1fr); min-height: 19px; }
.local-files__line:hover { background: color-mix(in srgb, var(--border-light) 18%, transparent); }
.local-files__line-number {
  position: sticky;
  left: 0;
  display: block;
  padding: 0 12px 0 0;
  color: var(--text-disabled, #5a5a5a);
  text-align: right;
  user-select: none;
  background: var(--lf-code-bg);
}
.local-files__line:hover .local-files__line-number { background: color-mix(in srgb, var(--bg-app) 74%, #0b0d10); color: var(--text-muted); }
.local-files__line-text { min-width: 0; padding-right: 14px; white-space: pre; }
.local-files__image { display: block; max-width: 100%; max-height: 100%; margin: auto; padding: 12px; object-fit: contain; }
.local-files__read-more {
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
.local-files__read-more:hover { color: var(--text-primary); background: var(--lf-row-hover); }
.local-files__eof {
  display: block;
  margin: 8px 8px 2px;
  padding: 4px 8px;
  border-radius: 5px;
  background: color-mix(in srgb, var(--border-light) 20%, transparent);
  color: var(--text-muted);
  text-align: center;
  font: 10.5px/1.4 var(--font-sans, sans-serif);
}
.local-files__inline-error { margin: 6px 10px; padding: 5px 8px; border-radius: 5px; background: var(--danger-fade, color-mix(in srgb, var(--danger) 12%, transparent)); color: var(--danger, #dc6464); font: 11px var(--font-sans, sans-serif); overflow-wrap: anywhere; }

/* 文件树侧栏：筛选框 + 分组标题 + 缩进行 */
.local-files__search {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  gap: 7px;
  height: 28px;
  margin: 2px 10px 6px;
  padding: 0 9px;
  color: var(--text-muted);
  border: 1px solid transparent;
  border-radius: 7px;
  background: color-mix(in srgb, var(--bg-input) 88%, transparent);
  transition: border-color 140ms ease, background 140ms ease;
}
.local-files__search:hover { border-color: color-mix(in srgb, var(--border-light) 70%, transparent); }
.local-files__search:focus-within { border-color: color-mix(in srgb, var(--primary-color) 70%, var(--border-light)); background: var(--bg-input); }
.local-files__search input { width: 100%; min-width: 0; color: var(--text-primary); outline: 0; border: 0; background: transparent; font: inherit; }
.local-files__search input::placeholder { color: var(--text-muted); }
.local-files__search input::-webkit-search-cancel-button { display: none; }
.local-files__search button { width: 18px; height: 20px; padding: 0; color: var(--text-secondary); border: 0; background: transparent; cursor: pointer; font-size: 15px; line-height: 1; }
.local-files__search button:hover { color: var(--text-primary); }

.local-files__tree-body { display: flex; flex: 1 1 auto; flex-direction: column; min-height: 0; overflow: auto; padding: 0 6px 8px; }
.local-files__section {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 8px 0 4px;
  padding: 0 6px;
  color: var(--text-muted);
  font-size: 10.5px;
  font-weight: 600;
  letter-spacing: 0.04em;
}
.local-files__section span { min-width: 16px; padding: 0 5px; border-radius: 4px; background: color-mix(in srgb, var(--border-light) 42%, transparent); color: var(--text-secondary); font: 10px/15px var(--font-mono, monospace); text-align: center; }
.local-files__row,
.local-files__open-item {
  position: relative;
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  gap: 6px;
  width: 100%;
  min-height: 24px;
  padding: 2px 8px 2px 10px;
  color: var(--text-secondary);
  text-align: left;
  border: 0;
  border-radius: 6px;
  background: transparent;
  cursor: pointer;
  font: 11.5px/1.4 var(--font-mono, monospace);
  transition: color 120ms ease, background 120ms ease;
}
.local-files__row:hover,
.local-files__open-item:hover { color: var(--text-primary); background: var(--lf-row-hover); }
.local-files__row.is-directory { color: var(--text-primary); }
.local-files__row.is-active,
.local-files__open-item.is-active { background: color-mix(in srgb, var(--primary-color) 18%, transparent); }
.local-files__row.is-active::before,
.local-files__open-item.is-active::before {
  content: '';
  position: absolute;
  left: 2px;
  top: 5px;
  bottom: 5px;
  width: 2px;
  border-radius: 2px;
  background: var(--primary-color);
}
.local-files__row > .el-icon,
.local-files__open-item > .el-icon { flex: 0 0 auto; color: var(--text-muted); font-size: 13px; }
.local-files__row.is-directory > .el-icon { color: var(--primary-color); opacity: 0.8; }
.local-files__row > span:not(.local-files__chevron):not(.local-files__opened-mark):not(.local-files__inline-status),
.local-files__open-item > span:not(.local-files__opened-mark) { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.local-files__inline-status { flex: 0 0 auto; margin-left: auto; color: var(--text-muted); font: 10px/1.4 var(--font-sans, sans-serif); }
.local-files__chevron { display: grid; width: 12px; height: 12px; flex: 0 0 auto; place-items: center; color: var(--text-muted); font-size: 10px; transition: transform 140ms ease; }
.local-files__chevron.is-expanded { transform: rotate(90deg); }
.local-files__opened-mark { width: 5px; height: 5px; flex: 0 0 auto; margin-left: auto; border-radius: 50%; background: var(--text-muted); opacity: 0.7; }
.local-files__message { display: flex; align-items: center; gap: 8px; margin: 0; padding: 8px 9px; color: var(--text-muted); font-size: 11px; overflow-wrap: anywhere; }
.local-files__message--nested { padding-left: 24px; }
.local-files__message.is-error { color: var(--danger, #dc6464); }
.local-files__message button { flex: 0 0 auto; padding: 0; color: var(--primary-color); border: 0; background: transparent; font: inherit; cursor: pointer; }
.local-files__message button:disabled { opacity: 0.5; cursor: default; }

.is-spinning { animation: local-files-spin 0.9s linear infinite; }
@keyframes local-files-spin { to { transform: rotate(360deg); } }
.local-files button:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 1px; }
.local-files__search:focus-within { outline: none; }
</style>

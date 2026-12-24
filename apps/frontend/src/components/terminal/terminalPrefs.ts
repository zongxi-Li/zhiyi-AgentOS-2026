/**
 * 终端偏好与任务：两个宿主（右侧栏终端、底部终端坞）共用同一份数据。
 * 存在 localStorage——终端服务只管 PTY，不持有 UI 偏好。
 */
import { ref } from 'vue'

export interface TerminalSettings {
  /** 新建终端默认使用的 Shell（空串 = 用服务返回的第一个）。 */
  defaultProfileId: string
  fontSize: number
  scrollback: number
  cursorBlink: boolean
}

export interface TerminalTask {
  id: string
  label: string
  /** 回车前写入会话的命令原文。 */
  command: string
  /** 留空则用默认 Shell。 */
  profileId?: string
  /** 留空则用当前工作区。 */
  cwd?: string
}

const SETTINGS_KEY = 'kinlin.terminal.settings.v1'
const TASKS_KEY = 'kinlin.terminal.tasks.v1'

const DEFAULT_SETTINGS: TerminalSettings = { defaultProfileId: '', fontSize: 13, scrollback: 5000, cursorBlink: true }

function readJson<T>(key: string, fallback: T): T {
  try {
    const raw = localStorage.getItem(key)
    return raw ? { ...fallback, ...JSON.parse(raw) } : fallback
  } catch { return fallback }
}

function readSettings(): TerminalSettings {
  const stored = readJson<Partial<TerminalSettings>>(SETTINGS_KEY, {})
  const clamp = (value: unknown, min: number, max: number, fallback: number) => (
    typeof value === 'number' && Number.isFinite(value) ? Math.min(max, Math.max(min, Math.round(value))) : fallback
  )
  return {
    defaultProfileId: typeof stored.defaultProfileId === 'string' ? stored.defaultProfileId : DEFAULT_SETTINGS.defaultProfileId,
    fontSize: clamp(stored.fontSize, 10, 22, DEFAULT_SETTINGS.fontSize),
    scrollback: clamp(stored.scrollback, 500, 50000, DEFAULT_SETTINGS.scrollback),
    cursorBlink: stored.cursorBlink === undefined ? DEFAULT_SETTINGS.cursorBlink : Boolean(stored.cursorBlink)
  }
}

function readTasks(): TerminalTask[] {
  try {
    const raw = JSON.parse(localStorage.getItem(TASKS_KEY) || '[]')
    if (!Array.isArray(raw)) return []
    return raw
      .filter((task): task is TerminalTask => Boolean(task) && typeof task.label === 'string' && typeof task.command === 'string')
      .map((task, index) => ({
        id: typeof task.id === 'string' && task.id ? task.id : `task-${index}-${Date.now()}`,
        label: task.label.trim() || task.command.trim(),
        command: task.command,
        profileId: task.profileId || undefined,
        cwd: task.cwd || undefined
      }))
      .filter(task => task.command.trim().length > 0)
  } catch { return [] }
}

export const terminalSettings = ref<TerminalSettings>(readSettings())
export const terminalTasks = ref<TerminalTask[]>(readTasks())

export function saveTerminalSettings(patch: Partial<TerminalSettings>) {
  terminalSettings.value = { ...terminalSettings.value, ...patch }
  try { localStorage.setItem(SETTINGS_KEY, JSON.stringify(terminalSettings.value)) } catch { /* 隐私模式下不落盘也能用。 */ }
}

export function saveTerminalTasks(tasks: TerminalTask[]) {
  terminalTasks.value = tasks
  try { localStorage.setItem(TASKS_KEY, JSON.stringify(tasks)) } catch { /* 同上。 */ }
}

export function createTaskId() {
  return `task-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 7)}`
}

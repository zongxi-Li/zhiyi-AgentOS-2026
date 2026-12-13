/** 本机工作区文件浏览：只读，读取用户当前信任的目录。根由服务端授权决定，前端只传工作区相对路径。 */
import { apiUrl, localFetch } from '@/platform/api'
import type { WorkspaceFileListing, WorkspaceFileReadResponse } from '@/services/api/agentos/types/workspace'

const BASE = '/api/agentos/v2/workspaces/current'

export type LocalWorkspaceFailure = 'outdated' | 'untrusted' | 'denied' | 'missing' | 'unsupported' | 'offline'

export class LocalWorkspaceError extends Error {
  constructor(message: string, readonly failure: LocalWorkspaceFailure) {
    super(message)
  }
}

/** 服务端给的原因只留在错误对象里供排查；界面按失败类别显示固定提示。 */
function detailMessage(payload: unknown): string {
  const source = (payload ?? {}) as { detail?: unknown; message?: unknown }
  const detail = source.detail
  if (typeof detail === 'string') return detail
  if (detail && typeof detail === 'object' && typeof (detail as { message?: unknown }).message === 'string') {
    return (detail as { message: string }).message
  }
  return typeof source.message === 'string' ? `HTTP ${source.message}` : ''
}

const notFound = (payload: unknown) => {
  const source = (payload ?? {}) as { detail?: unknown; error?: unknown }
  return source.detail === 'Not Found' || source.error === 'Not Found'
}

export function classifyWorkspaceFailure(status: number, payload: unknown): LocalWorkspaceFailure {
  // 未加载的路由只回一个裸的 Not Found；路径不存在时服务端会带上具体原因。
  if (status === 404) return notFound(payload) ? 'outdated' : 'missing'
  if (status === 409) return 'untrusted'
  if (status === 413 || status === 415) return 'unsupported'
  if (status === 401 || status === 403) return 'denied'
  return 'offline'
}

const FAILURE_HINTS: Record<LocalWorkspaceFailure, string> = {
  outdated: '当前服务尚未加载此接口，重启知弈服务后重试',
  untrusted: '尚未信任工作区，或该目录已不可用：请在输入框上方的工作区选择器里选择并信任一个目录',
  denied: '没有读取权限：请确认已登录，并已信任当前工作区',
  missing: '目录或文件已不存在，刷新后重试',
  unsupported: '此文件无法预览（不是文本，或超过预览上限）',
  offline: '本地服务暂时无法读取工作区，请稍后重试',
}

export function workspaceFailureMessage(error: LocalWorkspaceError): string {
  return FAILURE_HINTS[error.failure]
}

async function request(path: string, signal?: AbortSignal): Promise<unknown> {
  const response = await localFetch(apiUrl(path), { signal })
  const payload = await response.json().catch(() => ({}))
  if (!response.ok) {
    const failure = classifyWorkspaceFailure(response.status, payload)
    throw new LocalWorkspaceError(detailMessage(payload) || `HTTP ${response.status}`, failure)
  }
  return payload
}

export function listLocalWorkspace(path: string, signal?: AbortSignal): Promise<WorkspaceFileListing> {
  return request(`${BASE}/files?path=${encodeURIComponent(path)}`, signal) as Promise<WorkspaceFileListing>
}

export function readLocalWorkspaceFile(path: string, signal?: AbortSignal): Promise<WorkspaceFileReadResponse> {
  return request(`${BASE}/file?path=${encodeURIComponent(path)}`, signal) as Promise<WorkspaceFileReadResponse>
}

export function joinWorkspacePath(directory: string, name: string): string {
  return directory === '.' ? name : `${directory}/${name}`
}

export function parentWorkspacePath(path: string): string {
  const separator = path.lastIndexOf('/')
  return separator < 0 ? '.' : path.slice(0, separator)
}

/** 目录在前、文件在后，各组内按自然序排列；名称比较不区分大小写。 */
export function sortWorkspaceEntries<T extends { name: string; type: string }>(entries: readonly T[]): T[] {
  const order = (entry: T) => entry.type === 'directory' ? 0 : 1
  return [...entries].sort((a, b) => order(a) - order(b)
    || a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: 'base' }))
}

/** 预览载荷的可读标注：提取文本标来源格式，非 UTF-8 文本标编码。 */
export function previewNote(file: Pick<WorkspaceFileReadResponse, 'kind' | 'encoding' | 'mime' | 'format'>): string {
  if (file.kind === 'extracted') return `提取文本${file.format ? ` · ${file.format}` : ''}`
  if (file.kind === 'image') return file.mime || '图片'
  return file.encoding && file.encoding.toLowerCase() !== 'utf-8' ? file.encoding : ''
}

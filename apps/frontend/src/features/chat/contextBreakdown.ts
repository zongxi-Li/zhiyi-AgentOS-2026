/**
 * 侧边栏「上下文构成」的前端估算（Phase 0：纯前端，不改后端协议）。
 *
 * 口径约定（与 docs/开发记录/PR-CTX-04、PR-CTX-05 一致）：
 * - 窗口占用只认供应商实测水位，本模块不产生任何「窗口百分比」。
 * - 分类大小统一用 **UTF-8 字节保守上界**（与后端 `contextFixedTokens` / `_upper_bound` 同一单位），
 *   不换算成供应商 Token，也不按实测值缩放（PR-CTX-05 明确禁止按字节比例缩放）。
 * - 分类占比只在「估算总量」内部计算，不与 Token 窗口相除。
 * - 只保留摘要/计数的类别标记为 `partial`，界面必须显示「数值偏低」。
 */
import type { ContextComposition as BackendContextComposition } from '@zhiyi/shared/chat-stream'
import type { Message } from './message'

/** 后端上界口径里每张图片的固定额度（`runtime.py` 的 `images(m) * 8192`）。 */
export const IMAGE_UNIT_QUOTA = 8192

export const CONTEXT_UNIT_LABEL = 'UTF-8 字节保守上界'

export const CONTEXT_BUCKET_LABELS: Record<string, string> = {
  terminal: '终端',
  files: '文件',
  otherTools: '其他工具',
  reasoning: '思考',
  images: '图片',
  messages: '消息',
  compaction: '历史摘要',
  other: '其他协议项'
}

export const CONTEXT_RULE_LABELS: Record<string, string> = {
  system: '系统提示词',
  workspaceRules: '工作区规则',
  toolCatalog: '工具清单',
  runtimeNotes: '运行说明',
  tools: '工具定义'
}

/** 分类桶 / 配置段对应的线性小图标（见 `ChatContextIcon.vue`）。 */
export const CONTEXT_BUCKET_ICONS: Record<string, string> = {
  terminal: 'terminal',
  files: 'file',
  otherTools: 'code',
  reasoning: 'brain',
  images: 'image',
  messages: 'chat',
  compaction: 'archive',
  other: 'dots',
  rules: 'sliders'
}

export const CONTEXT_RULE_ICONS: Record<string, string> = {
  system: 'sliders',
  workspaceRules: 'folder',
  toolCatalog: 'list',
  runtimeNotes: 'info',
  tools: 'braces',
  fixed: 'sliders'
}

export function contextIconName(id: string): string {
  return CONTEXT_BUCKET_ICONS[id] ?? CONTEXT_RULE_ICONS[id] ?? 'dots'
}

/** 比例色块图的典型尺寸；实际渲染按容器宽度重算，高度固定。 */
export const CONTEXT_MAP_WIDTH = 320
export const CONTEXT_MAP_HEIGHT = 96

export interface ContextMapTile {
  id: string
  /** 归一化坐标与宽高（0..1），相对整块色块区。 */
  x: number
  y: number
  width: number
  height: number
}

function worstAspect(
  row: readonly { value: number }[], rowSum: number, side: number, restSum: number, restArea: number
): number {
  if (rowSum <= 0 || side <= 0 || restSum <= 0 || restArea <= 0) return Infinity
  const thickness = ((rowSum / restSum) * restArea) / side
  if (thickness <= 0) return Infinity
  let worst = 0
  for (const item of row) {
    const length = ((item.value / restSum) * restArea) / thickness
    const ratio = length > thickness ? length / thickness : thickness / Math.max(0.0001, length)
    if (ratio > worst) worst = ratio
  }
  return worst
}

/**
 * 把分类总量拆成面积成比例的矩形（Bruls squarified treemap），
 * 复刻 OpenCode 上下文面板的「已用上下文」比例图。
 */
export function layoutContextMap(
  categories: readonly { id: string; units: number }[],
  width = CONTEXT_MAP_WIDTH,
  height = CONTEXT_MAP_HEIGHT
): ContextMapTile[] {
  const list = categories
    .filter(category => category.units > 0)
    .map(category => ({ id: category.id, value: category.units }))
    .sort((a, b) => b.value - a.value)
  const total = list.reduce((sum, item) => sum + item.value, 0)
  if (!list.length || total <= 0 || width <= 0 || height <= 0) return []

  const tiles: ContextMapTile[] = []
  let x = 0
  let y = 0
  let w = width
  let h = height
  let remaining = total
  let index = 0
  while (index < list.length) {
    const horizontal = w >= h
    const side = horizontal ? h : w
    const area = w * h
    const row: { id: string; value: number }[] = [list[index++]!]
    let rowSum = row[0]!.value
    while (index < list.length) {
      const candidate = list[index]!
      const current = worstAspect(row, rowSum, side, remaining, area)
      row.push(candidate)
      if (worstAspect(row, rowSum + candidate.value, side, remaining, area) <= current) {
        rowSum += candidate.value
        index += 1
      } else {
        row.pop()
        break
      }
    }
    if (remaining < rowSum) remaining = rowSum
    const fraction = Math.min(1, rowSum / remaining)
    if (horizontal) {
      const stripWidth = w * fraction
      let cursor = y
      for (const item of row) {
        const tileHeight = h * (item.value / rowSum)
        tiles.push({ id: item.id, x: x / width, y: cursor / height, width: stripWidth / width, height: tileHeight / height })
        cursor += tileHeight
      }
      x += stripWidth
      w = Math.max(0, w - stripWidth)
    } else {
      const stripHeight = h * fraction
      let cursor = x
      for (const item of row) {
        const tileWidth = w * (item.value / rowSum)
        tiles.push({ id: item.id, x: cursor / width, y: y / height, width: tileWidth / width, height: stripHeight / height })
        cursor += tileWidth
      }
      y += stripHeight
      h = Math.max(0, h - stripHeight)
    }
    remaining -= rowSum
  }
  return tiles
}

const IMAGE_EXTENSIONS = ['.jpg', '.jpeg', '.png', '.gif', '.webp']
const FILE_ACTIVITY_KINDS = new Set(['file_read', 'file_list', 'file_write', 'file_patch'])
const encoder = new TextEncoder()

const units = (value: unknown): number =>
  typeof value === 'string' && value.length > 0 ? encoder.encode(value).length : 0

const isImageUrl = (url: unknown): boolean =>
  typeof url === 'string' && url.length > 0 && IMAGE_EXTENSIONS.some(ext => url.toLowerCase().includes(ext))

export type ContextCategoryId =
  | 'terminal' | 'files' | 'otherTools' | 'reasoning' | 'images' | 'messages'

export interface ContextCategory {
  id: ContextCategoryId
  label: string
  /** UTF-8 字节保守上界；图片按固定额度计入。 */
  units: number
  /** 计入的条目数（消息数 / 工具调用数 / 图片数）。 */
  items: number
  /** `full` = 该类别正文在前端完整保留；`partial` = 只有摘要或计数，数值偏低。 */
  coverage: 'full' | 'partial'
  detail: string
  /** 贡献最大的那条消息，用于点击跳转。 */
  topMessageId: Message['id'] | null
}

export interface ContextComposition {
  categories: ContextCategory[]
  totalUnits: number
  hasPartial: boolean
  unitLabel: string
}

interface Bucket {
  units: number
  items: number
  coverage: 'full' | 'partial'
  byMessage: Map<string, { id: Message['id']; units: number }>
}

const CATEGORY_META: Record<ContextCategoryId, { label: string; detail: string }> = {
  terminal: { label: '终端', detail: '命令与 stdout/stderr 全文' },
  files: { label: '文件', detail: '只保留摘要与路径，文件正文未入库，数值偏低' },
  otherTools: { label: '其他工具', detail: '只保留工具描述，输出正文未入库，数值偏低' },
  reasoning: { label: '思考', detail: '思考正文' },
  images: { label: '图片', detail: `每张按后端上界计 ${IMAGE_UNIT_QUOTA}` },
  messages: { label: '消息', detail: '用户与助手正文' }
}

const ORDER: ContextCategoryId[] = ['terminal', 'files', 'otherTools', 'reasoning', 'images', 'messages']

function emptyBucket(): Bucket {
  return { units: 0, items: 0, coverage: 'full', byMessage: new Map() }
}

function add(bucket: Bucket, messageId: Message['id'], amount: number, partial = false): void {
  if (amount <= 0) return
  bucket.units += amount
  if (partial) bucket.coverage = 'partial'
  const key = String(messageId)
  const entry = bucket.byMessage.get(key)
  if (entry) entry.units += amount
  else bucket.byMessage.set(key, { id: messageId, units: amount })
}

/** 助手正文优先取 transcript 的 text 块，避免与 `content` 重复计数。 */
function messageTextUnits(message: Message): number {
  if (message.role === 'assistant' && message.transcript?.length) {
    return message.transcript
      .filter(block => block.kind === 'text')
      .reduce((sum, block) => sum + units(block.text), 0)
  }
  return units(message.content)
}

function reasoningUnits(message: Message): number {
  if (message.transcript?.length) {
    const fromTranscript = message.transcript
      .filter(block => block.kind === 'reasoning')
      .reduce((sum, block) => sum + units(block.text), 0)
    if (fromTranscript > 0) return fromTranscript
  }
  return units(message.reasoningContent)
}

function topMessageId(bucket: Bucket): Message['id'] | null {
  let top: { id: Message['id']; units: number } | null = null
  for (const entry of bucket.byMessage.values()) {
    if (!top || entry.units > top.units) top = entry
  }
  return top ? top.id : null
}

/** 按语义类别估算当前对话占用的构成；单位是 UTF-8 字节保守上界，不是供应商 Token。 */
export function contextComposition(messages: readonly Message[]): ContextComposition {
  const buckets = new Map<ContextCategoryId, Bucket>()
  for (const id of ORDER) buckets.set(id, emptyBucket())
  const bucket = (id: ContextCategoryId) => buckets.get(id)!

  for (const message of messages) {
    const text = messageTextUnits(message)
    if (text > 0) {
      bucket('messages').items += 1
      add(bucket('messages'), message.id, text)
    }

    const reasoning = reasoningUnits(message)
    if (reasoning > 0) {
      bucket('reasoning').items += 1
      add(bucket('reasoning'), message.id, reasoning)
    }

    if (isImageUrl(message.fileUrl)) {
      bucket('images').items += 1
      add(bucket('images'), message.id, IMAGE_UNIT_QUOTA)
    }

    for (const item of message.executionSummary || []) {
      const terminal = item.terminal
      if (terminal) {
        const amount = units(terminal.command) + units(terminal.cwd)
          + units(terminal.stdout) + units(terminal.stderr)
        bucket('terminal').items += 1
        // 终端输出被截断时正文不完整，只能算下界。
        add(bucket('terminal'), message.id, amount + units(item.description), terminal.truncated === true)
        continue
      }
      const activity = item.activity
      if (activity && FILE_ACTIVITY_KINDS.has(activity.kind)) {
        bucket('files').items += 1
        add(bucket('files'), message.id,
          units(item.description) + units(activity.summary) + units(activity.relativePath), true)
        continue
      }
      if (activity?.kind === 'terminal') {
        bucket('terminal').items += 1
        add(bucket('terminal'), message.id, units(item.description), true)
        continue
      }
      if (typeof item.stage === 'string' && item.stage.startsWith('tool:')) {
        bucket('otherTools').items += 1
        add(bucket('otherTools'), message.id, units(item.description), true)
      }
    }
  }

  const categories: ContextCategory[] = []
  let totalUnits = 0
  let hasPartial = false
  for (const id of ORDER) {
    const entry = buckets.get(id)!
    if (entry.units <= 0) continue
    totalUnits += entry.units
    if (entry.coverage === 'partial') hasPartial = true
    categories.push({
      id,
      label: CATEGORY_META[id].label,
      units: entry.units,
      items: entry.items,
      coverage: entry.coverage,
      detail: CATEGORY_META[id].detail,
      topMessageId: topMessageId(entry)
    })
  }
  categories.sort((a, b) => b.units - a.units)

  return { categories, totalUnits, hasPartial, unitLabel: CONTEXT_UNIT_LABEL }
}

export interface ContextStep {
  /** 时间条序号（从 1 起）。 */
  index: number
  messageId: Message['id']
  /** 模型调用轮次（仅后端逐步记录时提供）。 */
  turn?: number
  /** 这次调用的输入 + 输出；只有供应商实测才给值。 */
  used: number | null
  /**
   * 相对上一条有实测水位的增量，压缩后可以为负。
   * 第一条实测没有可比较的前值，按「从空上下文起算」记为自身水位。
   */
  delta: number | null
  /** 该次调用缓存命中比例；供应商未返回统计时为 null。 */
  cacheRatio: number | null
}

/**
 * 实测水位序列。新消息逐次记录 `contextSteps`（每次模型调用一条），
 * 旧消息只有每轮最后一次调用或单张水位，按单条回落。
 */
export function contextTimeline(messages: readonly Message[]): ContextStep[] {
  const steps: ContextStep[] = []
  let previous: number | null = null
  let index = 0

  for (const message of messages) {
    if (message.role !== 'assistant') continue
    const recorded = message.contextSteps?.length ? message.contextSteps : null
    if (recorded) {
      for (const step of recorded) {
        if (!Number.isFinite(step.prompt) || step.prompt < 0) continue
        const completion = typeof step.completion === 'number' && Number.isFinite(step.completion) ? step.completion : 0
        const used = step.prompt + completion
        index += 1
        steps.push({
          index,
          messageId: message.id,
          ...(typeof step.turn === 'number' ? { turn: step.turn } : {}),
          used,
          delta: previous === null ? used : used - previous,
          cacheRatio: typeof step.cacheRead === 'number' && Number.isFinite(step.cacheRead)
            && step.cacheRead >= 0 && step.prompt > 0 ? Math.min(1, step.cacheRead / step.prompt) : null
        })
        previous = used
      }
      continue
    }

    index += 1
    const usage = message.contextUsage
    let used: number | null = null
    if (usage && usage.measurement === 'provider' && typeof usage.usedTokens === 'number'
      && Number.isFinite(usage.usedTokens)) {
      used = usage.usedTokens
    } else if (typeof message.lastInputTokens === 'number' && Number.isFinite(message.lastInputTokens)) {
      used = message.lastInputTokens
        + (typeof message.lastOutputTokens === 'number' && Number.isFinite(message.lastOutputTokens)
          ? message.lastOutputTokens : 0)
    }

    const input = message.inputTokens
    const cached = message.cachedTokens
    const reported = message.cacheUsageAvailable !== false
      && typeof cached === 'number' && Number.isFinite(cached) && cached >= 0
      && typeof input === 'number' && Number.isFinite(input) && cached <= input
    const cacheRatio = reported && input! > 0 ? cached! / input! : null

    steps.push({
      index,
      messageId: message.id,
      used,
      delta: used === null ? null : previous === null ? used : used - previous,
      cacheRatio
    })
    if (used !== null) previous = used
  }

  return steps
}

export interface ContextRules {
  /** 系统提示词 + 全部工具 schema 的合并上界，后端不拆项。 */
  units: number | null
  method: string | null
  methodLabel: string
  sourceMessageId: Message['id'] | null
}

const methodLabel = (method: string | null): string => {
  if (!method) return '未标注方法'
  if (method.includes('utf8-upper-bound')) return 'UTF-8 保守上界'
  if (method.startsWith('single-request-usage')) return '单次用量校准上界'
  return method
}

/** 「配置与规则」目前只有后端给出的合并固定开销，技能与 MCP 指令不在提示词里，不做假拆分。 */
export function contextRules(messages: readonly Message[]): ContextRules {
  for (let i = messages.length - 1; i >= 0; i -= 1) {
    const message = messages[i]!
    if (message.role !== 'assistant') continue
    if (typeof message.contextFixedTokens === 'number' && Number.isFinite(message.contextFixedTokens)
      && message.contextFixedTokens > 0) {
      const method = typeof message.contextTokenMethod === 'string' ? message.contextTokenMethod : null
      return {
        units: message.contextFixedTokens,
        method,
        methodLabel: methodLabel(method),
        sourceMessageId: message.id
      }
    }
  }
  return { units: null, method: null, methodLabel: '未标注方法', sourceMessageId: null }
}

/** 12.3k / 1.2M 这类紧凑写法；与 OpenCode 的 `fmtTok` 同款分档。 */
export function formatContextUnits(value: number): string {
  const abs = Math.abs(value)
  const sign = value < 0 ? '-' : ''
  if (abs >= 1_000_000) return `${sign}${(abs / 1_000_000).toFixed(1).replace(/\.0$/, '')}M`
  if (abs >= 10_000) return `${sign}${Math.round(abs / 1_000)}k`
  if (abs >= 1_000) return `${sign}${(abs / 1_000).toFixed(1)}k`
  return `${sign}${Math.round(abs)}`
}

/** 估算总量内部的占比；分母为 0 时不编造百分比。 */
export function shareLabel(units: number, total: number): string {
  if (!(total > 0) || units <= 0) return '—'
  const percent = (units / total) * 100
  if (percent < 0.1) return '<0.1%'
  if (percent < 1) return `${percent.toFixed(1)}%`
  return `${Math.round(percent)}%`
}

export interface PanelEntry {
  key: string
  label: string
  units: number
  count: number
  /** 后端协议项里可跳转的工具调用标识。 */
  callId?: string
  toolName?: string
  messageId?: Message['id'] | null
}

export interface PanelCategory {
  id: string
  label: string
  units: number
  items: number
  coverage: 'full' | 'partial'
  detail: string
  entries: PanelEntry[]
  /** 估算回落时贡献最大的消息，用于点击跳转。 */
  topMessageId: Message['id'] | null
}

export interface PanelRuleSection {
  id: string
  label: string
  units: number
  count?: number
}

export interface ContextPanelModel {
  source: 'backend' | 'estimate'
  unitLabel: string
  categories: PanelCategory[]
  rules: {
    units: number | null
    sections: PanelRuleSection[]
    methodLabel: string
    merged: boolean
    note: string
  }
  totalUnits: number
  hasPartial: boolean
}

const MESSAGE_BUCKETS = new Set(['messages', 'reasoning', 'images'])

/** 面板模型：有后端快照就用协议项分类；没有时退回前端估算。 */
export function contextPanelModel(
  messages: readonly Message[],
  composition?: BackendContextComposition | null
): ContextPanelModel {
  if (composition) {
    const estimate = contextComposition(messages)
    const unitLabel = UNIT_LOOKUP[composition.unit] ?? CONTEXT_UNIT_LABEL
    // Sum the buckets we render so the ratios always add up to 100%.
    const sessionUnits = composition.session.buckets.reduce((sum, bucket) => sum + bucket.units, 0)
    const categories: PanelCategory[] = composition.session.buckets.map(bucket => {
      const id = bucket.id in CONTEXT_BUCKET_LABELS ? bucket.id : 'other'
      const topMessageId = MESSAGE_BUCKETS.has(id)
        ? estimate.categories.find(category => category.id === bucket.id)?.topMessageId ?? null
        : null
      return {
        id: bucket.id,
        label: CONTEXT_BUCKET_LABELS[bucket.id] ?? bucket.id,
        units: bucket.units,
        items: bucket.items,
        coverage: 'full',
        detail: `模型输入协议项 · ${unitLabel}`,
        entries: bucket.entries.map((entry, index) => ({
          key: `${bucket.id}:${index}`,
          label: entry.label,
          units: entry.units,
          count: entry.count ?? 1,
          ...(entry.ref?.callId ? { callId: entry.ref.callId, toolName: entry.ref.toolName } : {})
        })),
        topMessageId
      }
    })
    const sections: PanelRuleSection[] = composition.rules.sections.map(section => ({
      id: section.id,
      label: CONTEXT_RULE_LABELS[section.id] ?? section.id,
      units: section.units,
      ...(typeof section.count === 'number' ? { count: section.count } : {})
    }))
    return {
      source: 'backend',
      unitLabel,
      categories,
      rules: {
        units: composition.rules.units,
        sections,
        methodLabel: 'UTF-8 保守上界',
        merged: false,
        note: '系统提示词、工作区规则、工具清单、运行说明与工具定义来自模型输入组装点；技能与 MCP 指令不在提示词里，不做拆分。'
      },
      totalUnits: sessionUnits + composition.rules.units,
      hasPartial: false
    }
  }

  const estimate = contextComposition(messages)
  const rulesEstimate = contextRules(messages)
  const categories: PanelCategory[] = estimate.categories.map(category => ({
    id: category.id,
    label: category.label,
    units: category.units,
    items: category.items,
    coverage: category.coverage,
    detail: category.detail,
    entries: [],
    topMessageId: category.topMessageId
  }))
  const units = rulesEstimate.units
  return {
    source: 'estimate',
    unitLabel: estimate.unitLabel,
    categories,
    rules: {
      units,
      sections: [{ id: 'fixed', label: '固定开销', units: units ?? 0 }],
      methodLabel: rulesEstimate.methodLabel,
      merged: true,
      note: `系统提示词与工具定义${units === null ? '暂无统计' : `按 ${rulesEstimate.methodLabel} 合并给出`}；技能与 MCP 指令不在提示词里，不做拆分。`
    },
    totalUnits: estimate.totalUnits + (units ?? 0),
    hasPartial: estimate.hasPartial
  }
}

const UNIT_LOOKUP: Record<string, string> = { 'bytes-upper-bound': CONTEXT_UNIT_LABEL }

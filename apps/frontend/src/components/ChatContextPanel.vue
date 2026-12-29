<!--
  右侧信息栏的「上下文构成」面板（OpenCode 统一 Context 页签样式复刻）。
  有后端快照（模型输入协议项的 UTF-8 字节上界分类 + 工具调用引用）时优先使用；
  没有时退回前端估算。顶部窗口占用与缓存命中率始终由 ChatView 用供应商实测渲染。
-->
<template>
  <section class="ctx-panel" aria-label="上下文构成">
    <!-- 已用上下文：面积成比例的比例色块，点击跳到贡献最大的工具调用或消息 -->
    <div class="ctx-section" aria-label="已用上下文">
      <header class="ctx-section__head">
        <span class="ctx-section__title">已用上下文</span>
        <span class="ctx-section__meta">{{ model.unitLabel }}</span>
      </header>
      <div ref="trayRef" class="ctx-map-tray">
        <div
          v-if="mapTiles.length"
          class="ctx-map"
          :class="{ 'is-focusing': hoveredCategory !== null }"
          :style="{ height: `${mapHeight}px` }"
          role="list"
        >
          <button
            v-for="tile in mapTiles"
            :key="tile.id"
            type="button"
            role="listitem"
            class="ctx-map__cell"
            :class="[`is-${tile.id}`, {
              'is-hover': hoveredCategory === tile.id && tile.focusable,
              'is-static': !tile.selectable,
              'is-compact': !tile.showName,
              'is-tall': tile.tall
            }]"
            :style="{ left: tile.left, top: tile.top, width: tile.width, height: tile.height }"
            :title="tileTitle(tile)"
            :aria-label="tileTitle(tile)"
            :aria-disabled="!tile.selectable"
            @mouseenter="focusTile(tile)"
            @mouseleave="blurTile(tile)"
            @focus="focusTile(tile)"
            @blur="blurTile(tile)"
            @click="selectTile(tile)"
          >
            <span class="ctx-map__card">
              <template v-if="tile.showName">
                <span class="ctx-map__top">
                  <ChatContextIcon :name="tile.icon" :size="12" />
                  <span class="ctx-map__name">{{ tile.label }}</span>
                </span>
                <span v-if="tile.showValue" class="ctx-map__bottom">
                  <strong class="ctx-map__pct">{{ shareLabel(tile.units, estimatedTotal) }}</strong>
                  <em v-if="tile.tall" class="ctx-map__units">{{ formatContextUnits(tile.units) }}</em>
                </span>
              </template>
              <template v-else-if="tile.compactShare">
                <ChatContextIcon :name="tile.icon" :size="13" />
                <strong class="ctx-map__pct">{{ shareLabel(tile.units, estimatedTotal) }}</strong>
              </template>
              <ChatContextIcon v-else :name="tile.icon" :size="13" />
            </span>
          </button>
        </div>
        <BrandEmpty v-else class="ctx-panel__empty" :size="32" compact text="发送消息后按类别估算占用" />
      </div>
    </div>

    <!-- 随时间新增：每次实测模型调用的水位、增量与缓存命中 -->
    <div class="ctx-section" aria-label="随时间新增">
      <header class="ctx-section__head">
        <span class="ctx-section__title">随时间新增</span>
        <span class="ctx-panel__modes" role="group" aria-label="时间条口径">
          <button
            v-for="option in TIME_MODES"
            :key="option.id"
            type="button"
            :class="{ 'is-active': mode === option.id }"
            @click="mode = option.id"
          >{{ option.label }}</button>
        </span>
      </header>
      <div v-if="bars.length" class="ctx-strip-card">
        <div class="ctx-strip" role="list">
          <button
            v-for="bar in bars"
            :key="bar.step.index"
            type="button"
            role="listitem"
            class="ctx-strip__bar"
            :class="{
              'is-negative': bar.negative,
              'is-unmeasured': bar.unmeasured,
              'is-peak': bar.peak,
              'is-cache': mode === 'cache' && !bar.unmeasured,
              'is-miss': bar.miss,
              'is-hover': hoveredStep === bar.step.index
            }"
            :title="barTitle(bar)"
            :aria-label="barTitle(bar)"
            @mouseenter="hoveredStep = bar.step.index"
            @mouseleave="hoveredStep = null"
            @focus="hoveredStep = bar.step.index"
            @blur="hoveredStep = null"
            @click="emit('select-message', bar.step.messageId)"
          >
            <span :style="barStyle(bar)"></span>
          </button>
        </div>
        <footer class="ctx-strip__foot">
          <span>{{ footLeft }}</span>
          <span>{{ footMiddle }}</span>
          <span>{{ footRight }}</span>
        </footer>
      </div>
      <BrandEmpty v-else class="ctx-panel__empty" :size="32" compact text="还没有助手回复" />
      <p class="ctx-panel__hint">{{ timelineHint }}</p>
    </div>

    <!-- 会话：分类明细，可展开到条目并跳到对应工具输出 -->
    <div v-if="model.categories.length" class="ctx-section" aria-label="会话构成">
      <header class="ctx-section__head">
        <span class="ctx-section__title">会话</span>
        <span class="ctx-section__meta">{{ formatContextUnits(sessionUnits) }}</span>
      </header>
      <ul class="ctx-table" :class="{ 'is-focusing': hoveredCategory !== null }">
        <li
          v-for="category in model.categories"
          :key="category.id"
          class="ctx-table__item"
          :class="{ 'is-hover': hoveredCategory === category.id, 'is-open': expandedCategory === category.id }"
          @mouseenter="hoveredCategory = category.id"
          @mouseleave="hoveredCategory = null"
        >
          <div class="ctx-table__row">
            <button
              v-if="category.entries.length"
              type="button"
              class="ctx-table__name"
              :aria-expanded="expandedCategory === category.id"
              :title="category.detail"
              @click="toggleCategory(category.id)"
            >
              <ChatContextIcon :name="contextIconName(category.id)" :size="14" :class="`is-${category.id}`" />
              <span class="ctx-table__label">{{ category.label }}</span>
              <em v-if="category.coverage === 'partial'" class="is-warn">偏低</em>
              <span class="ctx-table__caret" aria-hidden="true"><ChatContextIcon name="chevron" :size="12" /></span>
            </button>
            <span v-else class="ctx-table__name" :title="category.detail">
              <ChatContextIcon :name="contextIconName(category.id)" :size="14" :class="`is-${category.id}`" />
              <span class="ctx-table__label">{{ category.label }}</span>
              <em v-if="category.coverage === 'partial'" class="is-warn">偏低</em>
            </span>
            <span class="ctx-table__bar" aria-hidden="true">
              <i :class="`is-${category.id}`" :style="{ width: `${rowWidth(category.units)}%` }"></i>
            </span>
            <span class="ctx-table__value">{{ formatContextUnits(category.units) }}</span>
            <span class="ctx-table__share">{{ shareLabel(category.units, estimatedTotal) }}</span>
          </div>
          <ul v-if="expandedCategory === category.id" class="ctx-entries">
            <li v-for="entry in category.entries" :key="entry.key">
              <button
                v-if="entry.callId"
                type="button"
                class="ctx-entries__row is-link"
                :title="entryTitle(entry)"
                @click="selectEntry(entry)"
              >
                <span class="ctx-entries__label">{{ entry.label }}</span>
                <span v-if="entry.count > 1" class="ctx-entries__count">×{{ entry.count }}</span>
                <span class="ctx-entries__units">{{ formatContextUnits(entry.units) }}</span>
                <span class="ctx-entries__arrow" aria-hidden="true"><ChatContextIcon name="chevron" :size="12" /></span>
              </button>
              <span v-else class="ctx-entries__row" :title="entryTitle(entry)">
                <span class="ctx-entries__label">{{ entry.label }}</span>
                <span v-if="entry.count > 1" class="ctx-entries__count">×{{ entry.count }}</span>
                <span class="ctx-entries__units">{{ formatContextUnits(entry.units) }}</span>
                <span class="ctx-entries__arrow" aria-hidden="true"></span>
              </span>
            </li>
          </ul>
        </li>
      </ul>
    </div>

    <!-- 配置与规则：后端按组装段拆分；没有快照时只显示合并固定开销 -->
    <div class="ctx-section" aria-label="配置与规则">
      <header class="ctx-section__head">
        <span class="ctx-section__title">配置与规则</span>
        <span class="ctx-section__meta">{{ model.rules.units === null ? '未统计' : formatContextUnits(model.rules.units) }}</span>
      </header>
      <ul class="ctx-table ctx-table--rules">
        <li v-for="section in model.rules.sections" :key="section.id" class="ctx-table__item">
          <div class="ctx-table__row">
            <span class="ctx-table__name" :title="section.id">
              <ChatContextIcon :name="contextIconName(section.id)" :size="14" :class="`is-${section.id}`" />
              <span class="ctx-table__label">{{ section.label }}</span>
              <em v-if="section.count !== undefined">{{ section.count }} 个</em>
              <em v-else-if="model.rules.merged">合并</em>
            </span>
            <span class="ctx-table__bar" aria-hidden="true">
              <i class="is-rules" :style="{ width: `${rowWidth(section.units)}%` }"></i>
            </span>
            <span class="ctx-table__value">{{ model.rules.units === null ? '—' : formatContextUnits(section.units) }}</span>
            <span class="ctx-table__share">{{ model.rules.units === null ? '—' : shareLabel(section.units, estimatedTotal) }}</span>
          </div>
        </li>
      </ul>
      <p class="ctx-panel__hint">{{ model.rules.note }}</p>
    </div>

    <p class="ctx-panel__note">
      分类为估算（{{ model.unitLabel }}），{{ model.source === 'backend' ? '来自最近一次模型输入的协议项快照' : '由前端按对话内容估算' }}，不是供应商 Token，占比只在估算总量内部计算；窗口占用以上方实测水位为准。
      <template v-if="model.hasPartial">标「偏低」的类别只保留了摘要或计数。</template>
    </p>
  </section>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import type { ContextComposition } from '@zhiyi/shared/chat-stream'
import type { Message } from '@/features/chat/message'
import ChatContextIcon from '@/components/ChatContextIcon.vue'
import BrandEmpty from '@/components/common/BrandEmpty.vue'
import {
  CONTEXT_MAP_HEIGHT, CONTEXT_MAP_WIDTH, contextIconName, contextPanelModel, contextTimeline, formatContextUnits,
  layoutContextMap, shareLabel,
  type ContextStep, type PanelCategory, type PanelEntry
} from '@/features/chat/contextBreakdown'

const props = defineProps<{ messages: readonly Message[]; composition?: ContextComposition | null }>()
const emit = defineEmits<{
  (event: 'select-message', messageId: Message['id']): void
  (event: 'select-tool', ref: { callId: string; toolName?: string }): void
}>()

type TimeMode = 'added' | 'total' | 'cache'
const TIME_MODES: Array<{ id: TimeMode; label: string }> = [
  { id: 'added', label: '新增' },
  { id: 'total', label: '总计' },
  { id: 'cache', label: '缓存' }
]
const mapHeight = CONTEXT_MAP_HEIGHT
const TRAY_CHROME = 8

const mode = ref<TimeMode>('added')
const hoveredCategory = ref<string | null>(null)
const hoveredStep = ref<number | null>(null)
const expandedCategory = ref<string | null>(null)
const trayRef = ref<HTMLElement | null>(null)
const trayWidth = ref(CONTEXT_MAP_WIDTH + TRAY_CHROME)

// The treemap follows the actual tray width; without layout (tests) it keeps the canonical width.
const measureTray = () => {
  const width = trayRef.value?.clientWidth ?? 0
  if (width > 0) trayWidth.value = width
}
let resizeObserver: ResizeObserver | null = null
onMounted(() => {
  measureTray()
  if (typeof ResizeObserver !== 'undefined' && trayRef.value) {
    resizeObserver = new ResizeObserver(measureTray)
    resizeObserver.observe(trayRef.value)
  }
})
onBeforeUnmount(() => {
  resizeObserver?.disconnect()
  resizeObserver = null
})

const model = computed(() => contextPanelModel(props.messages, props.composition))
const steps = computed(() => contextTimeline(props.messages))
const sessionUnits = computed(() => model.value.categories.reduce((sum, category) => sum + category.units, 0))
/** 分类占比的分母：会话估算 + 配置与规则，全部同单位。 */
const estimatedTotal = computed(() => model.value.totalUnits)

interface MapEntry {
  id: string
  label: string
  icon: string
  units: number
  items: number
  detail: string
  category: PanelCategory | null
  focusable: boolean
  selectable: boolean
}

interface MapTileView extends MapEntry {
  left: string
  top: string
  width: string
  height: string
  showName: boolean
  showValue: boolean
  tall: boolean
  compactShare: boolean
}

/** 占比低于 1.8% 的类别像 OpenCode 面板一样并入「其他」色块；合计不足 0.8% 时省略。 */
const SMALL_TILE_ID = 'small'
const SMALL_SHARE = 0.018
const SMALL_MIN_SHARE = 0.008

/**
 * 色块面积与占比同分母（会话 + 配置与规则）：把规则合成一块静态色块，面积才与数字一致；
 * 静态汇总块不参与悬停联动，避免把明细行全部压暗。
 */
const mapEntries = computed<MapEntry[]>(() => {
  const total = estimatedTotal.value
  const categories = model.value.categories
  const entry = (category: PanelCategory): MapEntry => ({
    id: category.id,
    label: category.label,
    icon: contextIconName(category.id),
    units: category.units,
    items: category.items,
    detail: category.detail,
    category,
    focusable: true,
    selectable: canSelectCategory(category)
  })
  const large: MapEntry[] = []
  let smallUnits = 0
  if (total > 0) {
    for (const category of categories) {
      if (category.units / total < SMALL_SHARE) smallUnits += category.units
      else large.push(entry(category))
    }
  } else {
    categories.forEach(category => large.push(entry(category)))
  }
  if (smallUnits > 0 && smallUnits / total >= SMALL_MIN_SHARE) {
    large.push({
      id: SMALL_TILE_ID, label: '其他', icon: 'dots', units: smallUnits, items: 0,
      detail: '占比低于 1.8% 的类别合计', category: null, focusable: false, selectable: false
    })
  }
  const entries = large.length ? large : categories.map(entry)
  const rules = model.value.rules
  if (rules.units !== null && rules.units > 0) {
    entries.push({
      id: 'rules', label: '配置', icon: contextIconName('rules'), units: rules.units,
      items: rules.sections.length, detail: `配置与规则 · ${rules.note}`,
      category: null, focusable: false, selectable: false
    })
  }
  return entries
})

const mapTiles = computed<MapTileView[]>(() => {
  const entries = mapEntries.value
  const byId = new Map(entries.map(entry => [entry.id, entry]))
  const width = Math.max(120, trayWidth.value - TRAY_CHROME)
  return layoutContextMap(entries, width, CONTEXT_MAP_HEIGHT).flatMap(tile => {
    const entry = byId.get(tile.id)
    if (!entry) return []
    const pxW = tile.width * width
    const pxH = tile.height * CONTEXT_MAP_HEIGHT
    const labelChars = Math.min(Math.max(entry.label.length, 2), 6)
    const showName = pxW >= labelChars * 10.5 + 29 && pxH >= 26
    const showValue = pxW >= 46 && pxH >= 44
    const tall = pxW >= 96 && pxH >= 62
    const compact = !showName
    const compactShare = compact && pxW >= 46 && pxH >= 60
    return [{
      ...entry,
      left: `${tile.x * 100}%`,
      top: `${tile.y * 100}%`,
      width: `${tile.width * 100}%`,
      height: `${tile.height * 100}%`,
      showName,
      showValue,
      tall,
      compactShare
    }]
  })
})

const hasCallSteps = computed(() => props.messages.some(message =>
  message.role === 'assistant' && (message.contextSteps?.length || 0) > 0))
const timelineHint = computed(() => hasCallSteps.value
  ? '每根柱子是一次模型调用的实测水位（输入 + 输出）；点击跳到对应回复。'
  : '旧消息只保留每轮最后一次调用；新回复会按每次模型调用逐条记录（输入 + 输出）。')

interface BarView {
  step: ContextStep
  value: number | null
  ratio: number
  negative: boolean
  unmeasured: boolean
  peak: boolean
  miss: boolean
}

const bars = computed<BarView[]>(() => {
  if (mode.value === 'cache') {
    return steps.value.map(step => {
      const ratio = step.cacheRatio
      return {
        step,
        value: ratio,
        ratio: ratio === null ? 0 : Math.max(0.035, Math.min(1, ratio)),
        negative: false,
        unmeasured: ratio === null,
        peak: false,
        miss: ratio !== null && ratio < 0.65
      }
    })
  }
  const values = steps.value.map(step => (mode.value === 'added' ? step.delta : step.used))
  const max = values.reduce((peakValue, value) => Math.max(peakValue, Math.abs(value ?? 0)), 0)
  const peakValue = values.reduce((peakValue, value) => Math.max(peakValue, value ?? 0), 0)
  return steps.value.map((step, index) => {
    const value = values[index] ?? null
    const ratio = value !== null && max > 0 ? Math.abs(value) / max : 0
    return {
      step,
      value,
      ratio: value === null ? 0 : Math.max(0.04, ratio),
      negative: mode.value === 'added' && (value ?? 0) < 0,
      unmeasured: value === null,
      peak: value !== null && peakValue > 0 && value === peakValue,
      miss: false
    }
  })
})

const measuredBars = computed(() => bars.value.filter(bar => !bar.unmeasured))

const footLeft = computed(() => {
  if (mode.value === 'cache') return '0–100%'
  const first = measuredBars.value[0]
  return first ? `#${first.step.index} · ${formatContextUnits(first.value!)}` : '暂无实测'
})

const footMiddle = computed(() => {
  if (mode.value === 'cache') {
    const ratios = measuredBars.value.map(bar => bar.value!)
    if (!ratios.length) return '未统计'
    const average = ratios.reduce((sum, ratio) => sum + ratio, 0) / ratios.length
    return `平均 ${(average * 100).toFixed(0)}%`
  }
  if (mode.value === 'total') return steps.value.length ? `共 ${steps.value.length} 次调用` : ''
  const peak = measuredBars.value.reduce<BarView | null>(
    (best, bar) => (!best || bar.value! > best.value! ? bar : best), null)
  return peak && peak.value! > 0 ? `峰值 +${formatContextUnits(peak.value!)}` : ''
})

const footRight = computed(() => {
  const last = measuredBars.value[measuredBars.value.length - 1]
  if (mode.value === 'cache') return last ? `最近 ${(last.value! * 100).toFixed(0)}%` : '—'
  return last ? `#${last.step.index} · ${formatContextUnits(last.value!)}` : '暂无实测'
})

const rowWidth = (units: number): number => {
  const total = estimatedTotal.value
  return total > 0 ? Math.max(2, Math.round((units / total) * 100)) : 0
}

const canSelectCategory = (category: PanelCategory): boolean =>
  category.entries.some(entry => Boolean(entry.callId)) || category.topMessageId !== null

const tileTitle = (tile: MapTileView): string =>
  `${tile.label} · ${formatContextUnits(tile.units)} · ${shareLabel(tile.units, estimatedTotal.value)}`
  + (tile.items > 0 ? ` · ${tile.items} 项` : '') + ` · ${tile.detail}`

const focusTile = (tile: MapTileView) => {
  if (tile.focusable) hoveredCategory.value = tile.id
}

const blurTile = (tile: MapTileView) => {
  if (hoveredCategory.value === tile.id) hoveredCategory.value = null
}

const selectTile = (tile: MapTileView) => {
  if (tile.category) selectCategory(tile.category)
}

const entryTitle = (entry: PanelEntry): string =>
  `${entry.toolName ? `${entry.toolName} · ` : ''}${entry.label} · ${formatContextUnits(entry.units)}`
  + (entry.count > 1 ? ` · ×${entry.count}` : '')

const barTitle = (bar: BarView): string => {
  const { step, value } = bar
  const head = `#${step.index}${step.turn ? ` · 第 ${step.turn} 次调用` : ''}`
  if (mode.value === 'cache') {
    return value === null ? `${head} · 未返回缓存统计` : `${head} · 缓存命中 ${(value * 100).toFixed(1)}%`
  }
  if (value === null) return `${head} · 未返回实测水位`
  const parts = [`${head} · ${mode.value === 'added' ? '增量' : '水位'} ${formatContextUnits(value)}`]
  if (step.delta !== null && mode.value === 'total') {
    parts.push(`较上一条实测 ${step.delta >= 0 ? '+' : ''}${formatContextUnits(step.delta)}`)
  }
  if (step.cacheRatio !== null) parts.push(`缓存命中 ${(step.cacheRatio * 100).toFixed(1)}%`)
  return parts.join(' · ')
}

const barStyle = (bar: BarView): Record<string, string> =>
  bar.unmeasured ? { height: '2px' } : { height: `${Math.max(5, Math.round(bar.ratio * 100))}%` }

const selectTool = (entry: PanelEntry) => {
  if (!entry.callId) return
  emit('select-tool', { callId: entry.callId, ...(entry.toolName ? { toolName: entry.toolName } : {}) })
}

const selectEntry = (entry: PanelEntry) => {
  if (entry.callId) selectTool(entry)
  else if (entry.messageId !== null && entry.messageId !== undefined) emit('select-message', entry.messageId)
}

const selectCategory = (category: PanelCategory) => {
  const target = category.entries.find(entry => Boolean(entry.callId))
  if (target) {
    selectTool(target)
    return
  }
  if (category.topMessageId !== null) emit('select-message', category.topMessageId)
}

const toggleCategory = (id: string) => {
  expandedCategory.value = expandedCategory.value === id ? null : id
}
</script>

<style scoped>
.ctx-panel {
  --ctx-tray: color-mix(in srgb, var(--bg-input) 45%, var(--bg-card));
  --ctx-card: color-mix(in srgb, var(--bg-input) 78%, var(--bg-card));
  --ctx-card-border: color-mix(in srgb, var(--border-light) 72%, transparent);
  --ctx-border-weak: color-mix(in srgb, var(--border-light) 42%, transparent);
  --ctx-row-line: color-mix(in srgb, var(--border-light) 48%, transparent);
  --ctx-row-hover: color-mix(in srgb, var(--text-primary) 6%, transparent);
  --ctx-inset: color-mix(in srgb, var(--bg-input) 62%, transparent);
  --ctx-track: color-mix(in srgb, var(--border-light) 46%, transparent);
  --ctx-strong: var(--text-primary);
  --ctx-muted: var(--text-muted);
  --ctx-faint: color-mix(in srgb, var(--text-muted) 70%, transparent);
  display: grid;
  gap: 14px;
  min-width: 0;
  padding: 2px 0 0;
  color: var(--text-primary);
}

/* —— 分区标题：左侧标题、右侧总量/口径 —— */
.ctx-section { display: grid; gap: 6px; min-width: 0; }

.ctx-section__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  min-height: 18px;
}

.ctx-section__title {
  font-size: 11.5px;
  font-weight: 400;
  letter-spacing: 0.02em;
  color: var(--ctx-muted);
}

.ctx-section__meta {
  font-size: 10.5px;
  color: var(--ctx-faint);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.ctx-panel__empty,
.ctx-panel__hint,
.ctx-panel__note {
  margin: 0;
  font-size: 10px;
  line-height: 1.6;
  color: var(--ctx-faint);
  overflow-wrap: anywhere;
}

.ctx-panel__note { color: var(--ctx-muted); }

.ctx-panel__modes { display: inline-flex; gap: 1px; }

.ctx-panel__modes button {
  padding: 1px 5px;
  border: 0;
  border-radius: 4px;
  background: transparent;
  color: var(--ctx-faint);
  font-size: 10.5px;
  line-height: 16px;
  cursor: pointer;
  transition: background-color 140ms var(--ease-out, ease-out), color 140ms var(--ease-out, ease-out);
}

.ctx-panel__modes button:hover { color: var(--ctx-strong); }

.ctx-panel__modes button.is-active {
  color: var(--ctx-strong);
  font-weight: 500;
}

.ctx-panel__modes button:focus-visible,
.ctx-map__cell:focus-visible,
.ctx-strip__bar:focus-visible,
.ctx-table__name:focus-visible,
.ctx-entries__row.is-link:focus-visible {
  outline: 2px solid var(--accent-color, var(--primary-color));
  outline-offset: 1px;
}

/* —— 已用上下文：内嵌托盘 + 面积成比例色块（squarified treemap）—— */
.ctx-map-tray {
  box-sizing: border-box;
  min-height: 58px;
  padding: 3px;
  border-radius: 8px;
  background: var(--ctx-tray);
  border: 1px solid var(--ctx-border-weak);
}

.ctx-map-tray > .ctx-panel__empty { padding: 14px 8px; text-align: center; }

.ctx-map {
  position: relative;
  width: 100%;
}

.ctx-map__cell {
  position: absolute;
  box-sizing: border-box;
  padding: 1px;
  border: 0;
  background: transparent;
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
  -webkit-tap-highlight-color: transparent;
}

.ctx-map__cell.is-static { cursor: default; }

.ctx-map__card {
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 4px;
  width: 100%;
  height: 100%;
  padding: 6px 7px;
  border-radius: 5px;
  overflow: hidden;
  color: var(--ctx-strong);
  background:
    linear-gradient(180deg, rgb(255 255 255 / 6%), transparent 55%),
    color-mix(in srgb, var(--ctx-tint) 24%, var(--ctx-tray));
  border: 1px solid color-mix(in srgb, var(--ctx-tint) 34%, var(--ctx-border-weak));
  transition: background-color 140ms var(--ease-out, ease-out), border-color 140ms var(--ease-out, ease-out),
    opacity 140ms var(--ease-out, ease-out);
}

.ctx-map__cell:not(.is-tall) .ctx-map__card {
  gap: 2px;
  padding: 5px 6px;
}

.ctx-map__cell:not(.is-tall) .ctx-map__name { font-size: 10.5px; }
.ctx-map__cell:not(.is-tall) .ctx-map__top { gap: 4px; }

.ctx-map__cell.is-compact .ctx-map__card {
  align-items: center;
  justify-content: center;
  gap: 3px;
  padding: 4px;
}

.ctx-map__cell:not(.is-static):hover .ctx-map__card,
.ctx-map__cell.is-hover .ctx-map__card {
  background:
    linear-gradient(180deg, rgb(255 255 255 / 7%), transparent 55%),
    color-mix(in srgb, var(--ctx-tint) 34%, var(--ctx-tray));
  border-color: color-mix(in srgb, var(--ctx-tint) 52%, var(--ctx-border-weak));
}

.ctx-map.is-focusing .ctx-map__cell:not(.is-hover) .ctx-map__card { opacity: 0.45; }

.ctx-map__top {
  display: flex;
  align-items: center;
  gap: 5px;
  min-width: 0;
}

.ctx-map__top :deep(.ctx-icon) { color: color-mix(in srgb, var(--ctx-tint) 68%, var(--ctx-strong)); }

.ctx-map__name {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 11px;
  font-weight: 500;
  line-height: 14px;
  letter-spacing: -0.01em;
}

.ctx-map__bottom {
  display: flex;
  align-items: baseline;
  gap: 5px;
  min-width: 0;
}

.ctx-map__pct {
  font-size: 11.5px;
  font-weight: 500;
  line-height: 14px;
  letter-spacing: -0.02em;
  font-variant-numeric: tabular-nums;
  color: var(--ctx-strong);
}

.ctx-map__cell.is-tall .ctx-map__pct { font-size: 15px; line-height: 17px; }

.ctx-map__units {
  font-style: normal;
  font-size: 10px;
  line-height: 14px;
  font-variant-numeric: tabular-nums;
  color: var(--ctx-faint);
  white-space: nowrap;
}

.ctx-map__cell.is-compact :deep(.ctx-icon) { color: color-mix(in srgb, var(--ctx-tint) 68%, var(--ctx-strong)); }

/* —— 随时间新增：内嵌托盘 + 点阵底纹 + 柱状条 —— */
.ctx-strip-card {
  box-sizing: border-box;
  display: grid;
  gap: 5px;
  padding: 8px 10px 6px;
  border-radius: 8px;
  border: 1px solid var(--ctx-border-weak);
  background-color: var(--ctx-tray);
  background-image: radial-gradient(circle, color-mix(in srgb, var(--text-muted) 26%, transparent) 1px, transparent 1.2px);
  background-size: 6px 6px;
  background-position: 1px 1px;
}

.ctx-strip {
  display: flex;
  align-items: flex-end;
  gap: 2px;
  height: 46px;
}

.ctx-strip__bar {
  flex: 1 1 0;
  min-width: 1px;
  max-width: 30px;
  height: 100%;
  display: flex;
  align-items: flex-end;
  padding: 0;
  border: 0;
  background: transparent;
  cursor: pointer;
}

.ctx-strip__bar > span {
  display: block;
  width: 100%;
  min-height: 2px;
  border-radius: 1.5px;
  background: var(--accent-color, var(--primary-color));
  opacity: 0.78;
  transition: height 240ms var(--ease-out, ease-out), opacity 140ms var(--ease-out, ease-out);
}

.ctx-strip__bar.is-peak > span { opacity: 0.98; }
.ctx-strip__bar.is-negative > span { background: var(--warning); opacity: 0.82; }

.ctx-strip__bar.is-cache > span {
  background: color-mix(in srgb, var(--text-muted) 78%, transparent);
  opacity: 0.78;
}
.ctx-strip__bar.is-cache.is-miss > span { background: var(--warning); opacity: 0.86; }

.ctx-strip__bar.is-unmeasured > span {
  min-height: 2px;
  height: 2px !important;
  border-radius: 1px;
  background: color-mix(in srgb, var(--text-muted) 42%, transparent);
  opacity: 0.8;
}

.ctx-strip__bar:hover > span,
.ctx-strip__bar.is-hover > span { opacity: 1; }
.ctx-strip__bar.is-unmeasured { cursor: default; }
.ctx-strip__bar.is-unmeasured:hover > span { opacity: 0.8; }

.ctx-strip__foot {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  font-size: 10px;
  line-height: 14px;
  color: var(--ctx-faint);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.ctx-strip__foot > span:last-child { color: var(--ctx-muted); }

/* —— 会话 / 配置与规则：圆角明细卡 —— */
.ctx-table {
  margin: 0;
  padding: 0;
  list-style: none;
  border-radius: 8px;
  background: var(--ctx-card);
  border: 1px solid var(--ctx-card-border);
  overflow: hidden;
}

.ctx-table__item { min-width: 0; }

.ctx-table__item + .ctx-table__item > .ctx-table__row {
  border-top: 1px solid var(--ctx-row-line);
}

.ctx-table__row {
  box-sizing: border-box;
  display: grid;
  grid-template-columns: minmax(0, 1fr) 52px 46px 34px;
  align-items: center;
  column-gap: 8px;
  min-height: 32px;
  padding: 0 10px 0 11px;
  transition: background-color 140ms var(--ease-out, ease-out), opacity 140ms var(--ease-out, ease-out);
}

.ctx-table__item.is-hover > .ctx-table__row { background: var(--ctx-row-hover); }

.ctx-table.is-focusing .ctx-table__item:not(.is-hover) > .ctx-table__row { opacity: 0.58; }

.ctx-table__name {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--ctx-strong);
  font: inherit;
  font-size: 12px;
  line-height: 16px;
  text-align: left;
}

button.ctx-table__name { cursor: pointer; }

.ctx-table__name :deep(.ctx-icon) {
  color: color-mix(in srgb, var(--ctx-tint, var(--ctx-muted)) 68%, var(--ctx-strong));
}

.ctx-table__label {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ctx-table__name em {
  flex: none;
  font-style: normal;
  font-size: 9.5px;
  line-height: 14px;
  letter-spacing: 0.02em;
  color: var(--ctx-faint);
  white-space: nowrap;
}

.ctx-table__name em.is-warn { color: var(--warning); opacity: 0.9; }

.ctx-table__caret {
  flex: none;
  display: inline-flex;
  align-items: center;
  color: var(--ctx-faint);
  opacity: 0;
  transition: transform 140ms var(--ease-out, ease-out), opacity 140ms var(--ease-out, ease-out);
}

.ctx-table__item:hover .ctx-table__caret,
.ctx-table__item.is-open .ctx-table__caret,
button.ctx-table__name:focus-visible .ctx-table__caret { opacity: 1; }
button.ctx-table__name:hover .ctx-table__caret { color: var(--ctx-muted); }
.ctx-table__item.is-open .ctx-table__caret { transform: rotate(90deg); }

.ctx-table__bar {
  display: block;
  height: 4px;
  border-radius: 999px;
  background: var(--ctx-track);
  overflow: hidden;
}

.ctx-table__bar > i {
  display: block;
  height: 100%;
  min-width: 2px;
  border-radius: inherit;
  background: color-mix(in srgb, var(--ctx-tint, var(--ctx-muted)) 72%, var(--ctx-strong));
}

.ctx-table__value {
  font-size: 12px;
  font-weight: 500;
  line-height: 16px;
  font-variant-numeric: tabular-nums;
  text-align: right;
  color: var(--ctx-strong);
  white-space: nowrap;
}

.ctx-table__share {
  font-size: 10px;
  line-height: 14px;
  font-variant-numeric: tabular-nums;
  text-align: right;
  color: var(--ctx-faint);
  white-space: nowrap;
}

/* —— 展开条目：缩进的工具调用明细，可点击联动 —— */
.ctx-entries {
  margin: 0;
  padding: 3px 0;
  list-style: none;
  display: grid;
  gap: 0;
  background: var(--ctx-inset);
  border-top: 1px solid var(--ctx-row-line);
}

.ctx-entries__row {
  box-sizing: border-box;
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto 42px 12px;
  align-items: center;
  column-gap: 6px;
  width: 100%;
  min-height: 26px;
  padding: 0 10px 0 33px;
  border: 0;
  background: transparent;
  color: var(--ctx-muted);
  font: inherit;
  font-size: 11.5px;
  line-height: 16px;
  text-align: left;
}

.ctx-entries__row.is-link {
  cursor: pointer;
  transition: background-color 140ms var(--ease-out, ease-out), color 140ms var(--ease-out, ease-out);
}

.ctx-entries__row.is-link:hover {
  background: var(--ctx-row-hover);
  color: var(--ctx-strong);
}

.ctx-entries__label {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ctx-entries__count { color: var(--ctx-faint); font-size: 10px; font-variant-numeric: tabular-nums; }

.ctx-entries__units {
  font-size: 10.5px;
  font-variant-numeric: tabular-nums;
  text-align: right;
  color: var(--ctx-muted);
}

.ctx-entries__arrow {
  display: inline-flex;
  align-items: center;
  color: var(--ctx-faint);
  opacity: 0;
  transition: opacity 140ms var(--ease-out, ease-out);
}

.ctx-entries__row.is-link:hover .ctx-entries__arrow,
.ctx-entries__row.is-link:focus-visible .ctx-entries__arrow { opacity: 1; }

/* 分类色：仅用色相区分，不承载数值含义 */
.is-terminal { --ctx-tint: #3ec39a; }
.is-files { --ctx-tint: #4c9be8; }
.is-otherTools { --ctx-tint: #9d86f0; }
.is-reasoning { --ctx-tint: #e0ac4a; }
.is-images { --ctx-tint: #e0854d; }
.is-messages { --ctx-tint: #9fb3c8; }
.is-compaction { --ctx-tint: #6fb2c4; }
.is-other { --ctx-tint: #7d8794; }
.is-system { --ctx-tint: #98a2b3; }
.is-workspaceRules { --ctx-tint: #d1b04e; }
.is-toolCatalog { --ctx-tint: #5b9fe0; }
.is-runtimeNotes { --ctx-tint: #56b7b0; }
.is-tools { --ctx-tint: #a58be8; }
.is-fixed { --ctx-tint: #98a2b3; }
.is-rules { --ctx-tint: #98a2b3; }
.is-small { --ctx-tint: #8a94a3; }

@media (prefers-reduced-motion: reduce) {
  .ctx-map__card,
  .ctx-strip__bar > span,
  .ctx-table__row,
  .ctx-table__caret,
  .ctx-entries__row,
  .ctx-entries__arrow,
  .ctx-panel__modes button {
    transition: none;
  }
}
</style>

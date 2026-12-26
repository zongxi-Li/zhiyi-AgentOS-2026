<!--
  右侧信息栏的「上下文构成」面板。
  有后端快照（模型输入协议项的 UTF-8 字节上界分类 + 工具调用引用）时优先使用；
  没有时退回前端估算。顶部窗口占用与缓存命中率始终由 ChatView 用供应商实测渲染。
-->
<template>
  <section class="ctx-panel" aria-label="上下文构成">
    <!-- 已用上下文：按类别占比的比例色块，点击跳到贡献最大的工具调用或消息 -->
    <div class="ctx-panel__block" aria-label="已用上下文">
      <header class="ctx-panel__head">
        <span>已用上下文</span>
        <span class="ctx-panel__unit">{{ model.unitLabel }}</span>
      </header>
      <div v-if="model.categories.length" class="ctx-map" role="list">
        <button
          v-for="category in model.categories"
          :key="category.id"
          type="button"
          role="listitem"
          class="ctx-map__cell"
          :class="[`is-${category.id}`, {
            'is-partial': category.coverage === 'partial',
            'is-static': !canSelectCategory(category),
            'is-hover': hoveredCategory === category.id
          }]"
          :style="{ flexGrow: category.units }"
          :title="cellTitle(category)"
          :aria-label="cellTitle(category)"
          :aria-disabled="!canSelectCategory(category)"
          @mouseenter="hoveredCategory = category.id"
          @mouseleave="hoveredCategory = null"
          @focus="hoveredCategory = category.id"
          @blur="hoveredCategory = null"
          @click="selectCategory(category)"
        >
          <span class="ctx-map__name">{{ category.label }}</span>
          <span class="ctx-map__share">{{ shareLabel(category.units, estimatedTotal) }}</span>
        </button>
      </div>
      <p v-else class="ctx-panel__empty">发送消息后按类别估算占用</p>
    </div>

    <!-- 随时间新增：每次实测模型调用的水位序列 -->
    <div class="ctx-panel__block" aria-label="随时间新增">
      <header class="ctx-panel__head">
        <span>随时间新增</span>
        <span class="ctx-panel__modes" role="group" aria-label="时间条口径">
          <button type="button" :class="{ 'is-active': mode === 'added' }" @click="mode = 'added'">新增</button>
          <button type="button" :class="{ 'is-active': mode === 'total' }" @click="mode = 'total'">总计</button>
        </span>
      </header>
      <div v-if="bars.length" class="ctx-strip" role="list">
        <button
          v-for="bar in bars"
          :key="bar.step.index"
          type="button"
          role="listitem"
          class="ctx-strip__bar"
          :class="{ 'is-negative': bar.negative, 'is-unmeasured': bar.value === null, 'is-hover': hoveredStep === bar.step.index }"
          :title="barTitle(bar)"
          :aria-label="barTitle(bar)"
          @mouseenter="hoveredStep = bar.step.index"
          @mouseleave="hoveredStep = null"
          @focus="hoveredStep = bar.step.index"
          @blur="hoveredStep = null"
          @click="emit('select-message', bar.step.messageId)"
        >
          <span :style="{ height: `${Math.round(bar.ratio * 100)}%` }"></span>
        </button>
      </div>
      <p v-else class="ctx-panel__empty">还没有助手回复</p>
      <footer v-if="bars.length" class="ctx-strip__foot">
        <span>{{ firstLabel }}</span>
        <span v-if="peakLabel">{{ peakLabel }}</span>
        <span>{{ lastLabel }}</span>
      </footer>
      <p class="ctx-panel__hint">{{ timelineHint }}</p>
    </div>

    <!-- 会话：分类明细，可展开到条目并跳到对应工具输出 -->
    <div v-if="model.categories.length" class="ctx-panel__block" aria-label="会话构成">
      <header class="ctx-panel__head">
        <span>会话</span>
        <span class="ctx-panel__unit">{{ formatContextUnits(sessionUnits) }}</span>
      </header>
      <ul class="ctx-table">
        <li
          v-for="category in model.categories"
          :key="category.id"
          class="ctx-table__item"
        >
          <div
            class="ctx-table__row"
            :class="{ 'is-hover': hoveredCategory === category.id }"
            @mouseenter="hoveredCategory = category.id"
            @mouseleave="hoveredCategory = null"
          >
            <button
              v-if="category.entries.length"
              type="button"
              class="ctx-table__name"
              :aria-expanded="expandedCategory === category.id"
              :title="category.detail"
              @click="toggleCategory(category.id)"
            >
              <span class="ctx-dot" :class="`is-${category.id}`"></span>
              {{ category.label }}
              <em v-if="category.coverage === 'partial'" class="is-warn">偏低</em>
              <span class="ctx-table__caret" :class="{ 'is-open': expandedCategory === category.id }" aria-hidden="true">›</span>
            </button>
            <span v-else class="ctx-table__name" :title="category.detail">
              <span class="ctx-dot" :class="`is-${category.id}`"></span>
              {{ category.label }}
              <em v-if="category.coverage === 'partial'" class="is-warn">偏低</em>
            </span>
            <span class="ctx-table__bar"><i :class="`is-${category.id}`" :style="{ width: `${rowWidth(category.units)}%` }"></i></span>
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
              </button>
              <span v-else class="ctx-entries__row" :title="entryTitle(entry)">
                <span class="ctx-entries__label">{{ entry.label }}</span>
                <span v-if="entry.count > 1" class="ctx-entries__count">×{{ entry.count }}</span>
                <span class="ctx-entries__units">{{ formatContextUnits(entry.units) }}</span>
              </span>
            </li>
          </ul>
        </li>
      </ul>
    </div>

    <!-- 配置与规则：后端按组装段拆分；没有快照时只显示合并固定开销 -->
    <div class="ctx-panel__block" aria-label="配置与规则">
      <header class="ctx-panel__head">
        <span>配置与规则</span>
        <span class="ctx-panel__unit">{{ model.rules.units === null ? '未统计' : formatContextUnits(model.rules.units) }}</span>
      </header>
      <ul class="ctx-table">
        <li v-for="section in model.rules.sections" :key="section.id" class="ctx-table__row is-static-row">
          <span class="ctx-table__name" :title="section.id">
            <span class="ctx-dot is-rules"></span>
            {{ section.label }}
            <em v-if="section.count !== undefined">{{ section.count }} 个</em>
            <em v-else-if="model.rules.merged">合并</em>
          </span>
          <span class="ctx-table__bar"><i class="is-rules" :style="{ width: `${rowWidth(section.units)}%` }"></i></span>
          <span class="ctx-table__value">{{ model.rules.units === null ? '—' : formatContextUnits(section.units) }}</span>
          <span class="ctx-table__share">{{ model.rules.units === null ? '—' : shareLabel(section.units, estimatedTotal) }}</span>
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
import { computed, ref } from 'vue'
import type { ContextComposition } from '@zhiyi/shared/chat-stream'
import type { Message } from '@/features/chat/message'
import {
  contextPanelModel, contextTimeline, formatContextUnits, shareLabel,
  type ContextStep, type PanelCategory, type PanelEntry
} from '@/features/chat/contextBreakdown'

const props = defineProps<{ messages: readonly Message[]; composition?: ContextComposition | null }>()
const emit = defineEmits<{
  (event: 'select-message', messageId: Message['id']): void
  (event: 'select-tool', ref: { callId: string; toolName?: string }): void
}>()

const mode = ref<'added' | 'total'>('added')
const hoveredCategory = ref<string | null>(null)
const hoveredStep = ref<number | null>(null)
const expandedCategory = ref<string | null>(null)

const model = computed(() => contextPanelModel(props.messages, props.composition))
const steps = computed(() => contextTimeline(props.messages))
const sessionUnits = computed(() => model.value.categories.reduce((sum, category) => sum + category.units, 0))
/** 分类占比的分母：会话估算 + 配置与规则，全部同单位。 */
const estimatedTotal = computed(() => model.value.totalUnits)

const hasCallSteps = computed(() => props.messages.some(message =>
  message.role === 'assistant' && (message.contextSteps?.length || 0) > 0))
const timelineHint = computed(() => hasCallSteps.value
  ? '每根柱子是一次模型调用的实测水位（输入 + 输出）；点击跳到对应回复。'
  : '旧消息只保留每轮最后一次调用；新回复会按每次模型调用逐条记录（输入 + 输出）。')

const bars = computed(() => {
  const values = steps.value.map(step => (mode.value === 'added' ? step.delta : step.used))
  const max = values.reduce((peak, value) => Math.max(peak, Math.abs(value ?? 0)), 0)
  return steps.value.map((step, index) => {
    const value = values[index] ?? null
    return {
      step,
      value,
      ratio: value !== null && max > 0 ? Math.abs(value) / max : 0,
      negative: (value ?? 0) < 0
    }
  })
})

const measuredBars = computed(() => bars.value.filter(bar => bar.value !== null))

const firstLabel = computed(() => {
  const first = measuredBars.value[0]
  return first ? `#${first.step.index} · ${formatContextUnits(first.value!)}` : '暂无实测'
})

const lastLabel = computed(() => {
  const last = measuredBars.value[measuredBars.value.length - 1]
  return last ? `#${last.step.index} · ${formatContextUnits(last.value!)}` : '暂无实测'
})

const peakLabel = computed(() => {
  const peak = measuredBars.value.reduce<typeof measuredBars.value[number] | null>(
    (best, bar) => (!best || Math.abs(bar.value!) > Math.abs(best.value!) ? bar : best), null)
  if (!peak || mode.value !== 'added') return ''
  return `峰值 ${peak.value! >= 0 ? '+' : ''}${formatContextUnits(peak.value!)}`
})

const rowWidth = (units: number): number => {
  const total = estimatedTotal.value
  return total > 0 ? Math.max(2, Math.round((units / total) * 100)) : 0
}

const canSelectCategory = (category: PanelCategory): boolean =>
  category.entries.some(entry => Boolean(entry.callId)) || category.topMessageId !== null

const cellTitle = (category: PanelCategory): string =>
  `${category.label} · ${formatContextUnits(category.units)} · ${shareLabel(category.units, estimatedTotal.value)}`
  + ` · ${category.items} 项 · ${category.detail}`

const entryTitle = (entry: PanelEntry): string =>
  `${entry.toolName ? `${entry.toolName} · ` : ''}${entry.label} · ${formatContextUnits(entry.units)}`
  + (entry.count > 1 ? ` · ×${entry.count}` : '')

const barTitle = (bar: { step: ContextStep; value: number | null }): string => {
  const { step, value } = bar
  if (value === null) return `#${step.index} · 未返回实测水位`
  const parts = [`#${step.index}${step.turn ? ` · 第 ${step.turn} 次调用` : ''}`,
    `${mode.value === 'added' ? '增量' : '水位'} ${formatContextUnits(value)}`]
  if (step.delta !== null && mode.value === 'total') {
    parts.push(`较上一条实测 ${step.delta >= 0 ? '+' : ''}${formatContextUnits(step.delta)}`)
  }
  if (step.cacheRatio !== null) parts.push(`缓存命中 ${(step.cacheRatio * 100).toFixed(1)}%`)
  return parts.join(' · ')
}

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
  display: grid;
  gap: 12px;
  padding: 10px 12px 12px;
  border: 1px solid color-mix(in srgb, var(--border-light) 55%, transparent);
  border-radius: 8px;
  background: color-mix(in srgb, var(--bg-input) 72%, transparent);
}

.ctx-panel__block { display: grid; gap: 6px; min-width: 0; }

.ctx-panel__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  color: var(--text-muted);
  font-size: 10.5px;
  letter-spacing: 0.04em;
}

.ctx-panel__unit { font-variant-numeric: tabular-nums; }

.ctx-panel__modes { display: inline-flex; gap: 2px; }

.ctx-panel__modes button {
  padding: 1px 6px;
  border: 0;
  border-radius: 4px;
  background: transparent;
  color: var(--text-muted);
  font-size: 10px;
  cursor: pointer;
  transition: background-color 140ms var(--ease-out, ease-out), color 140ms var(--ease-out, ease-out);
}

.ctx-panel__modes button:hover { color: var(--text-primary); }

.ctx-panel__modes button.is-active {
  background: color-mix(in srgb, var(--border-light) 42%, transparent);
  color: var(--text-secondary);
}

.ctx-panel__modes button:focus-visible,
.ctx-map__cell:focus-visible,
.ctx-strip__bar:focus-visible,
.ctx-table__name:focus-visible,
.ctx-entries__row.is-link:focus-visible {
  outline: 2px solid var(--primary-color);
  outline-offset: 1px;
}

.ctx-panel__empty,
.ctx-panel__hint,
.ctx-panel__note {
  margin: 0;
  font-size: 10px;
  line-height: 1.55;
  color: var(--text-muted);
  overflow-wrap: anywhere;
}

.ctx-panel__note { color: var(--text-secondary); }

/* —— 已用上下文：比例色块 —— */
.ctx-map {
  display: flex;
  gap: 2px;
  min-height: 62px;
  padding: 3px;
  border-radius: 6px;
  background: color-mix(in srgb, var(--border-light) 26%, transparent);
  overflow: hidden;
}

.ctx-map__cell {
  flex: 1 1 0;
  min-width: 46px;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 4px;
  padding: 6px 7px;
  border: 1px solid color-mix(in srgb, var(--ctx-tint) 38%, transparent);
  border-radius: 4px;
  background: color-mix(in srgb, var(--ctx-tint) 20%, transparent);
  color: var(--text-primary);
  text-align: left;
  cursor: pointer;
  transition: background-color 140ms var(--ease-out, ease-out), border-color 140ms var(--ease-out, ease-out);
}

.ctx-map__cell.is-partial { border-style: dashed; }
.ctx-map__cell.is-static { cursor: default; }
.ctx-map__cell:hover,
.ctx-map__cell.is-hover { background: color-mix(in srgb, var(--ctx-tint) 32%, transparent); }

.ctx-map__name { font-size: 11px; font-weight: 500; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.ctx-map__share { font-size: 10.5px; color: var(--text-secondary); font-variant-numeric: tabular-nums; }

/* —— 随时间新增：柱状时间条 —— */
.ctx-strip {
  display: flex;
  align-items: flex-end;
  gap: 2px;
  height: 56px;
  padding: 4px;
  border-radius: 6px;
  background: color-mix(in srgb, var(--border-light) 26%, transparent);
}

.ctx-strip__bar {
  flex: 1 1 0;
  min-width: 4px;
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
  border-radius: 2px 2px 0 0;
  background: var(--primary-color);
  transition: height 240ms var(--ease-out, ease-out), opacity 140ms var(--ease-out, ease-out);
}

.ctx-strip__bar.is-negative > span { background: var(--warning); }
.ctx-strip__bar.is-unmeasured { cursor: default; }
.ctx-strip__bar.is-unmeasured > span {
  min-height: 0;
  height: 100% !important;
  background: transparent;
  border: 1px dashed color-mix(in srgb, var(--border-light) 60%, transparent);
  border-radius: 2px;
}
.ctx-strip__bar:hover > span,
.ctx-strip__bar.is-hover > span { opacity: 0.78; }

.ctx-strip__foot {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  font-size: 10px;
  color: var(--text-muted);
  font-variant-numeric: tabular-nums;
}

/* —— 会话 / 配置与规则：明细表 —— */
.ctx-table { margin: 0; padding: 0; display: grid; gap: 2px; list-style: none; }
.ctx-table__item { display: grid; gap: 2px; min-width: 0; }

.ctx-table__row {
  display: grid;
  grid-template-columns: minmax(76px, 1fr) 44px 52px 44px;
  align-items: center;
  gap: 8px;
  min-height: 22px;
  font-size: 11.5px;
  border-radius: 4px;
  transition: background-color 140ms var(--ease-out, ease-out);
}

.ctx-table__row.is-hover { background: color-mix(in srgb, var(--border-light) 22%, transparent); }
.ctx-table__row.is-static-row { cursor: default; }

.ctx-table__name {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--text-primary);
  font-size: 11.5px;
  text-align: left;
  white-space: nowrap;
}

button.ctx-table__name { cursor: pointer; }

.ctx-table__name em {
  font-style: normal;
  font-size: 9.5px;
  padding: 0 4px;
  border-radius: 3px;
  background: color-mix(in srgb, var(--border-light) 42%, transparent);
  color: var(--text-secondary);
}

.ctx-table__name em.is-warn {
  background: color-mix(in srgb, var(--warning) 18%, transparent);
  color: var(--warning);
}

.ctx-table__caret {
  flex: 0 0 auto;
  margin-left: 1px;
  font-size: 12px;
  color: var(--text-muted);
  transition: transform 140ms var(--ease-out, ease-out);
}

.ctx-table__caret.is-open { transform: rotate(90deg); }

.ctx-table__bar {
  height: 3px;
  border-radius: 999px;
  background: color-mix(in srgb, var(--border-light) 42%, transparent);
  overflow: hidden;
}

.ctx-table__bar > i { display: block; height: 100%; border-radius: inherit; background: var(--ctx-tint, var(--primary-color)); }

.ctx-table__value,
.ctx-table__share {
  font-family: var(--font-mono, monospace);
  font-variant-numeric: tabular-nums;
  text-align: right;
  color: var(--text-primary);
}

.ctx-table__share { color: var(--text-muted); }

/* —— 会话条目：展开后的工具调用/消息条目，可点击联动 —— */
.ctx-entries {
  margin: 0 0 4px;
  padding: 2px 0 2px 13px;
  display: grid;
  gap: 1px;
  list-style: none;
  border-left: 1px solid color-mix(in srgb, var(--border-light) 45%, transparent);
}

.ctx-entries__row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto auto;
  align-items: center;
  gap: 6px;
  width: 100%;
  min-height: 20px;
  padding: 0 4px;
  border: 0;
  border-radius: 4px;
  background: transparent;
  color: var(--text-secondary);
  font-size: 10.5px;
  text-align: left;
}

.ctx-entries__row.is-link { cursor: pointer; transition: background-color 140ms var(--ease-out, ease-out), color 140ms var(--ease-out, ease-out); }
.ctx-entries__row.is-link:hover { background: color-mix(in srgb, var(--border-light) 22%, transparent); color: var(--text-primary); }

.ctx-entries__label { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ctx-entries__count { color: var(--text-muted); font-variant-numeric: tabular-nums; }

.ctx-entries__units {
  font-family: var(--font-mono, monospace);
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

.ctx-dot { flex: 0 0 auto; width: 7px; height: 7px; border-radius: 2px; background: var(--ctx-tint, var(--primary-color)); }

/* 类别色：与 OpenCode 的分类色块同思路，仅用色相区分，不承载数值含义 */
.is-terminal { --ctx-tint: #4f8ef7; }
.is-files { --ctx-tint: #3fb68b; }
.is-otherTools { --ctx-tint: #8b7fd6; }
.is-reasoning { --ctx-tint: #d19a3c; }
.is-images { --ctx-tint: #d1607a; }
.is-messages { --ctx-tint: #5aa9c4; }
.is-compaction { --ctx-tint: #9a8f7a; }
.is-other { --ctx-tint: #7d8794; }
.is-rules { --ctx-tint: #7d8794; }
</style>

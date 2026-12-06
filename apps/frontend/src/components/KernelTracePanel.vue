<template>
  <section class="kernel-trace" aria-label="内核执行轨迹">
    <header class="kernel-trace__header">
      <div><strong>内核执行轨迹</strong><span class="kernel-trace__live" v-if="running">{{ running }} 项进行中</span></div>
      <p>当前会话 · {{ entries.length }} 次调用 · {{ failures }} 次失败</p>
    </header>
    <div class="kernel-trace__controls">
      <input v-model="search" type="search" aria-label="搜索内核轨迹" placeholder="搜索工具、PID、Domain、Context…" />
      <label><input v-model="onlyProblems" type="checkbox" />仅异常</label>
    </div>
    <template v-if="entries.length">
      <div class="kernel-trace__overview" aria-label="按调用顺序排列的轨迹概览">
        <div class="kernel-trace__lanes">
          <div v-for="lane in kernelTraceLanes" :key="lane.id" class="kernel-trace__lane">
            <span>{{ lane.label }}</span>
            <div class="kernel-trace__marks" :style="{ gridTemplateColumns: `repeat(${Math.max(visible.length, 1)}, 18px)` }">
              <template v-for="entry in visible" :key="entry.id">
                <button v-if="entry.lane === lane.id" type="button" class="kernel-trace__mark"
                  :class="[`lane-${lane.id}`, `tone-${kernelTraceStatus(entry.item).tone}`, { 'is-selected': selected === entry.id }]"
                  :aria-label="`定位第 ${entry.ordinal} 次调用：${entry.label}，${kernelTraceStatus(entry.item).label}`"
                  :title="`#${entry.ordinal} ${entry.label} · ${kernelTraceStatus(entry.item).label} · ${traceDuration(entry.item.durationMs)}`"
                  @click="locate(entry.id)" />
                <span v-else aria-hidden="true" />
              </template>
            </div>
          </div>
        </div>
      </div>
      <p class="kernel-trace__note">横向按调用顺序排列，非时间比例。Host 调用记录与 Guest Monitor 采样分别展示；未采集的内核行为不作推断。</p>
      <div class="kernel-trace__filters" aria-label="轨迹分类">
        <button v-for="lane in [{ id: 'all', label: '全部' }, ...kernelTraceLanes]" :key="lane.id"
          type="button" :aria-pressed="category === lane.id" @click="category = lane.id">{{ lane.label }}</button>
      </div>
      <div class="kernel-trace__events">
        <p v-if="!visible.length" class="kernel-trace__empty" role="status">没有匹配的轨迹记录</p>
        <details v-for="entry in visible" :key="entry.id" :ref="el => remember(entry.id, el)"
          class="kernel-trace__event" :class="[`lane-${entry.lane}`, `tone-${kernelTraceStatus(entry.item).tone}`]"
          :open="selected === entry.id">
          <summary>
            <span class="kernel-trace__dot" aria-hidden="true"></span>
            <span class="kernel-trace__ordinal">{{ String(entry.ordinal).padStart(2, '0') }}</span>
            <span class="kernel-trace__event-main"><strong>{{ entry.label }}</strong><code>{{ entry.tool }}</code></span>
            <span class="kernel-trace__event-state"><span>{{ kernelTraceStatus(entry.item).label }}</span><small>{{ traceDuration(entry.item.durationMs) }}</small></span>
          </summary>
          <div class="kernel-trace__detail">
            <p v-if="entry.identity" class="kernel-trace__identity">{{ entry.identity }}</p>
            <p>{{ entry.item.activity?.summary || entry.item.description }}</p>
            <div v-if="entry.item.activity?.monitorTrace" class="kernel-trace__monitor">
              <div><span>01 · 等待</span><strong>{{ traceDuration(entry.item.activity.monitorTrace.wait_ms) }}</strong>
                <small>调度 {{ entry.item.activity.monitorTrace.dispatches_at_wait }} → {{ entry.item.activity.monitorTrace.dispatches_at_wake }}</small>
                <small>{{ entry.item.activity.monitorTrace.dispatches_at_wait === entry.item.activity.monitorTrace.dispatches_at_wake ? '等待期间调度计数未增长' : '等待期间调度计数有变化' }}</small></div>
              <div><span>02 · 唤醒</span><strong>{{ entry.item.activity.monitorTrace.event === 'heartbeat' ? '心跳' : `文件 #${entry.item.activity.monitorTrace.event_source} 变更` }}</strong>
                <small>累计 {{ entry.item.activity.monitorTrace.wakeups }} 次</small></div>
              <div><span>03 · 查询</span><strong>命中 {{ entry.item.activity.monitorTrace.match_count }} 项</strong>
                <small v-if="entry.item.activity.monitorTrace.file_id">文件 #{{ entry.item.activity.monitorTrace.file_id }}</small></div>
            </div>
            <div v-if="entry.item.activity?.monitorTrace?.context" class="kernel-trace__context">
              <strong>Agent Context Path #{{ entry.item.activity.monitorTrace.context.sequence }}</strong>
              <span>tool {{ entry.item.activity.monitorTrace.context.tool_id }} · errno {{ entry.item.activity.monitorTrace.context.errno }} · version {{ entry.item.activity.monitorTrace.context.version }}</span>
              <span>Guest 时间 {{ entry.item.activity.monitorTrace.context.timestamp_ms }} ms · 独立于 Bridge Context</span>
            </div>
            <p v-else-if="entry.item.activity?.monitorTrace" class="kernel-trace__note">Monitor 本地上下文 #{{ entry.item.activity.monitorTrace.monitor_context_sequence }} · 旧记录未提供完整身份凭证</p>
            <p v-if="entry.item.activity?.errorCode" class="kernel-trace__error">{{ entry.item.activity.errorCode }}</p>
            <dl v-if="Object.keys(entry.evidence).length" class="kernel-trace__evidence">
              <template v-for="(value, key) in entry.evidence" :key="key"><dt>{{ key }}</dt><dd>{{ formatValue(value) }}</dd></template>
            </dl>
            <p v-else-if="!entry.item.activity?.monitorTrace" class="kernel-trace__note">这条历史记录未保存结构化内核凭证，以上为调用摘要。</p>
            <code class="kernel-trace__call">{{ entry.item.stage }}</code>
          </div>
        </details>
      </div>
    </template>
    <div v-else class="kernel-trace__empty" role="status"><strong>等待内核执行记录</strong><p>在 rCore Guest 对话中调用内核工具后，这里会展示真实调用与 Monitor 轨迹。</p></div>
  </section>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import type { Message } from '@/stores/chat'
import { kernelTraceLanes, kernelTraceStatus, projectKernelTrace, traceDuration } from '@/features/chat/kernelTrace'

const props = defineProps<{ messages: Pick<Message, 'id' | 'executionSummary'>[] }>()
const search = ref('')
const onlyProblems = ref(false)
const category = ref('all')
const selected = ref('')
const entries = computed(() => projectKernelTrace(props.messages))
const failures = computed(() => entries.value.filter(entry => kernelTraceStatus(entry.item).tone === 'failed').length)
const running = computed(() => entries.value.filter(entry => kernelTraceStatus(entry.item).tone === 'running').length)
const visible = computed(() => entries.value.filter(entry =>
  (category.value === 'all' || entry.lane === category.value)
  && (!onlyProblems.value || ['failed', 'unknown', 'cancelled', 'interrupted'].includes(kernelTraceStatus(entry.item).tone))
  && entry.searchable.includes(search.value.trim().toLowerCase())))
const rows = new Map<string, HTMLDetailsElement>()
function remember(id: string, element: unknown) {
  if (element instanceof HTMLDetailsElement) rows.set(id, element)
  else rows.delete(id)
}
function locate(id: string) {
  selected.value = id
  const row = rows.get(id)
  if (!row) return
  row.open = true
  row.scrollIntoView?.({ block: 'nearest', behavior: 'smooth' })
  row.querySelector('summary')?.focus({ preventScroll: true })
}
const formatValue = (value: unknown) => typeof value === 'object' ? JSON.stringify(value, null, 2) : String(value)
</script>

<style scoped>
.kernel-trace { --kt-border: var(--wb-border-soft, var(--border-light)); display: flex; flex-direction: column; flex: 1; min-width: 0; min-height: 0; color: var(--text-primary); font-size: 12px; }
.kernel-trace__header { padding: 16px 14px 10px; }
.kernel-trace__header > div { display: flex; align-items: center; gap: 10px; }
.kernel-trace__header strong { font-size: 13px; font-weight: 600; }
.kernel-trace__header p { margin: 7px 0 0; color: var(--text-muted); font-size: 11px; }
.kernel-trace__live { color: var(--primary-color, #7da6df); font-size: 11px; }
.kernel-trace__controls { display: flex; align-items: center; gap: 8px; padding: 0 14px 12px; }
.kernel-trace__controls > input { min-width: 0; flex: 1; height: 29px; padding: 0 8px; border: 1px solid var(--kt-border); border-radius: 5px; background: var(--bg-app, transparent); color: var(--text-primary); font: inherit; }
.kernel-trace__controls label { display: flex; flex-shrink: 0; align-items: center; gap: 3px; color: var(--text-secondary); font-size: 11px; }
.kernel-trace__overview { overflow-x: auto; flex-shrink: 0; padding: 9px 14px; border-block: 1px solid var(--kt-border); scrollbar-width: thin; }
.kernel-trace__lanes { min-width: 100%; width: max-content; }
.kernel-trace__lane { display: flex; align-items: center; height: 20px; }
.kernel-trace__lane > span { position: sticky; left: -14px; z-index: 1; width: 46px; flex-shrink: 0; color: var(--text-muted); font-size: 10px; background: var(--bg-app, #1e2127); }
.kernel-trace__marks { display: grid; align-items: center; min-width: 0; gap: 3px; }
.kernel-trace__mark { height: 10px; padding: 0; border: 1px solid transparent; border-radius: 2px; background: var(--lane-color); opacity: .75; cursor: pointer; }
.kernel-trace__mark:hover, .kernel-trace__mark.is-selected { opacity: 1; outline: 1px solid var(--text-primary); outline-offset: 2px; }
.lane-bridge { --lane-color: #78a6d8; }.lane-process { --lane-color: #aa8dce; }.lane-capability { --lane-color: #cba365; }.lane-file { --lane-color: #72b2a0; }.lane-context { --lane-color: #8392bd; }
.kernel-trace__mark.tone-failed, .kernel-trace__mark.tone-unknown { background: var(--danger, #df7777); }
.kernel-trace__mark.tone-running { border-color: var(--lane-color); background: transparent; }
.kernel-trace__mark.tone-pending { background: transparent; border: 1px dashed var(--lane-color); }
.kernel-trace__note { margin: 8px 14px; color: var(--text-muted); font-size: 10px; line-height: 1.65; }
.kernel-trace__filters { display: flex; gap: 3px; padding: 0 14px 9px; flex-wrap: wrap; border-bottom: 1px solid var(--kt-border); }
.kernel-trace__filters button { padding: 4px 6px; border: 0; border-radius: 4px; background: transparent; color: var(--text-secondary); font: inherit; font-size: 11px; cursor: pointer; }
.kernel-trace__filters button[aria-pressed=true] { background: color-mix(in srgb, var(--text-muted) 16%, transparent); color: var(--text-primary); }
.kernel-trace__events { flex: 1; min-height: 0; overflow-y: auto; padding: 0 14px 16px; scrollbar-width: thin; }
.kernel-trace__event { position: relative; border-bottom: 1px solid var(--kt-border); }
.kernel-trace__event::before { content: ''; position: absolute; top: 0; bottom: 0; left: 4px; width: 1px; background: var(--kt-border); }
.kernel-trace__event summary { position: relative; display: flex; align-items: center; gap: 8px; padding: 13px 0; cursor: pointer; list-style: none; }
.kernel-trace__event summary::-webkit-details-marker { display: none; }
.kernel-trace__event summary:hover { background: color-mix(in srgb, var(--text-muted) 5%, transparent); }
.kernel-trace__dot { width: 9px; height: 9px; flex-shrink: 0; border-radius: 50%; background: var(--lane-color); outline: 3px solid var(--bg-app, #1e2127); }
.tone-failed .kernel-trace__dot, .tone-unknown .kernel-trace__dot { background: var(--danger, #df7777); }
.kernel-trace__ordinal { align-self: flex-start; padding-top: 2px; color: var(--text-muted); font: 10px/1.5 var(--font-mono, monospace); }
.kernel-trace__event-main { flex: 1; min-width: 0; display: grid; gap: 5px; }
.kernel-trace__event-main strong { font-size: 12px; font-weight: 500; overflow-wrap: anywhere; }
.kernel-trace__event-main code { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--text-muted); font: 10px var(--font-mono, monospace); }
.kernel-trace__event-state { flex-shrink: 0; display: grid; justify-items: end; gap: 6px; color: var(--text-secondary); font-size: 10px; }
.kernel-trace__event-state small { color: var(--text-muted); font: 10px var(--font-mono, monospace); }
.tone-failed .kernel-trace__event-state > span, .kernel-trace__error { color: var(--danger, #df7777); }
.tone-unknown .kernel-trace__event-state > span, .tone-pending .kernel-trace__event-state > span { color: #cba365; }
.kernel-trace__detail { position: relative; margin-left: 25px; padding: 0 0 13px; overflow-wrap: anywhere; line-height: 1.7; }
.kernel-trace__detail > p { margin: 0 0 10px; }
.kernel-trace__identity { color: var(--text-secondary); font: 10px/1.8 var(--font-mono, monospace); }
.kernel-trace__monitor { display: flex; flex-wrap: wrap; margin: 10px 0; border: 1px solid var(--kt-border); border-radius: 5px; }
.kernel-trace__monitor > div { flex: 1 1 85px; display: grid; align-content: start; gap: 5px; padding: 9px; }
.kernel-trace__monitor span { color: var(--text-muted); font-size: 10px; }.kernel-trace__monitor strong { font-size: 11px; font-weight: 500; }.kernel-trace__monitor small { color: var(--text-secondary); font-size: 10px; }
.kernel-trace__context { display: grid; gap: 2px; margin: 10px 0; padding: 6px 9px; border-left: 2px solid #8392bd; color: var(--text-secondary); font-size: 10px; }.kernel-trace__context strong { font-weight: 500; color: var(--text-primary); }
.kernel-trace__evidence { display: grid; grid-template-columns: minmax(65px, auto) minmax(0, 1fr); gap: 5px 10px; font: 10px/1.7 var(--font-mono, monospace); }.kernel-trace__evidence dt { color: var(--text-muted); overflow-wrap: anywhere; }.kernel-trace__evidence dd { margin: 0; white-space: pre-wrap; }
.kernel-trace__call { display: block; margin-top: 10px; font: 10px/1.6 var(--font-mono, monospace); color: var(--text-muted); overflow-wrap: anywhere; }
.kernel-trace__empty { margin: auto 0; padding: 35px 22px; color: var(--text-muted); text-align: center; line-height: 1.8; }.kernel-trace__empty strong { display: block; color: var(--text-secondary); font-weight: 500; }
button:focus-visible, summary:focus-visible, input:focus-visible { outline: 2px solid var(--primary-color, #7da6df); outline-offset: 2px; }
</style>

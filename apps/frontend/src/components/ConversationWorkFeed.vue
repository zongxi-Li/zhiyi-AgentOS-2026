<!-- 对话工作流侧栏 — 命令/文件执行与审批聚合展示（迁移自主对话区，主区只保留思考与输出） -->
<template>
  <div class="work-feed" :class="{ 'is-empty': !items.length }">
    <BrandEmpty v-if="!items.length" class="work-feed__empty" :size="72" compact
      title="暂无命令与文件执行"
      text="本轮对话还没有调用终端、文件或 Guest 内核工具；发起执行后这里会按顺序列出回执与审批。" />
    <template v-else>
      <section v-if="approvalActivities.length" class="approval-work" aria-label="执行审批">
        <article
          v-for="item in approvalActivities"
          :key="`approval-${item.approval?.approvalId}`"
          class="approval-work__card"
          :class="{ 'is-resolved': item.approval?.status !== 'pending' }"
        >
          <div class="approval-work__title">
            {{ item.approval?.status === 'approved' ? '审批已允许' : item.approval?.status === 'denied' ? '审批已拒绝' : item.approval?.status === 'expired' ? '审批已过期' : item.approval?.operation === 'Run command' ? '需要确认命令执行' : '需要确认文件操作' }}
          </div>
          <div class="approval-work__summary">{{ item.approval?.operationSummary }}</div>
          <div v-if="item.approval?.command" class="approval-work__command">
            <code>$ {{ item.approval.command }}</code>
          </div>
          <div v-if="item.approval?.cwd" class="approval-work__cwd">
            cwd: <code>{{ item.approval.cwd }}</code>
          </div>
          <div v-if="item.approval?.riskNotice" class="approval-work__risk">
            {{ item.approval.riskNotice }}
          </div>
          <div class="approval-work__scope">
            <code>{{ item.approval?.capabilityId }}</code>
            <code v-if="item.approval?.relativePath">{{ item.approval.relativePath }}</code>
          </div>
          <div v-if="item.approval?.status === 'pending'" class="approval-work__actions">
            <button
              type="button"
              class="approval-work__button is-primary"
              :disabled="approvalBusy[item.approval.approvalId]"
              @click="resolveApproval(item, 'allow_once')"
            >允许一次</button>
            <button
              v-if="item.approval?.capabilityId !== 'shell.exec'"
              type="button"
              class="approval-work__button"
              :disabled="approvalBusy[item.approval.approvalId]"
              @click="resolveApproval(item, 'allow_session')"
            >本次会话允许</button>
            <button
              type="button"
              class="approval-work__button is-danger"
              :disabled="approvalBusy[item.approval.approvalId]"
              @click="resolveApproval(item, 'deny')"
            >拒绝</button>
          </div>
          <div v-else class="approval-work__resolved">
            {{ item.approval?.status === 'approved' ? '已允许' : item.approval?.status === 'denied' ? '已拒绝' : item.approval?.status === 'expired' ? '已过期' : '已失效' }}
          </div>
        </article>
      </section>

      <section v-if="terminalActivities.length" class="terminal-work" aria-label="终端工作">
        <div class="terminal-work__header">
          <span class="terminal-work__title">终端工作</span>
          <span class="terminal-work__count">{{ terminalActivities.length }} 次调用</span>
        </div>
        <article
          v-for="item in terminalActivities"
          :key="item.stage"
          class="terminal-work__item"
          :class="{ 'is-failed': item.status === 'failed' || item.status === 'cancelled', 'is-running': item.status === 'running' }"
        >
          <div v-if="item.terminal" class="terminal-work__meta">
            <code class="terminal-work__command">$ {{ item.terminal.command }}</code>
            <span class="terminal-work__cwd">{{ item.terminal.cwd }}</span>
            <span class="terminal-work__exit">
              {{ item.terminal.timedOut ? '超时' : item.terminal.exitCode === null ? '运行中' : `退出码 ${item.terminal.exitCode}` }}
            </span>
          </div>
          <div v-else class="terminal-work__running">
            <!-- 运行中：审批卡里已带命令文本，直接展示；完成后仍无 terminal 载荷（旧数据）则如实标注 -->
            <code v-if="item.approval?.command" class="terminal-work__running-command">$ {{ item.approval.command }}</code>
            <span>{{ item.status === 'completed' || item.status === 'failed' ? '命令已执行，输出未回传' : '正在执行终端命令…' }}</span>
          </div>
          <pre v-if="item.terminal?.stdout" class="terminal-work__output">{{ item.terminal.stdout }}</pre>
          <pre v-if="item.terminal?.stderr" class="terminal-work__output is-stderr">{{ item.terminal.stderr }}</pre>
          <div v-if="item.terminal?.truncated" class="terminal-work__truncated">输出已截断</div>
        </article>
      </section>

      <section v-if="kernelActivities.length" class="file-work kernel-work" aria-label="Guest 内核操作">
        <div class="file-work__header">
          <span class="file-work__title"><i class="kernel-work__glyph" aria-hidden="true"></i>Guest 内核操作</span>
          <span class="file-work__count">
            {{ kernelActivities.length }} 次调用<template v-if="kernelFailureCount"> · <em>{{ kernelFailureCount }} 次失败</em></template>
          </span>
        </div>
        <article
          v-for="item in kernelActivities"
          :key="item.stage"
          class="file-work__item kernel-work__item"
          :class="{ 'is-failed': item.status === 'failed', 'is-running': item.status === 'running' }"
        >
          <div class="file-work__meta kernel-work__head">
            <span class="kernel-work__name">{{ kernelToolLabel(item.stage.split(':')[1]) }}</span>
            <span class="work-pill" :class="`is-${item.status}`">{{ kernelStatusText(item.status) }}</span>
            <span v-if="item.durationMs !== undefined" class="kernel-work__duration">{{ item.durationMs }} ms</span>
          </div>
          <div v-if="item.activity?.summary || item.status === 'failed'" class="file-work__summary kernel-work__summary"
            :class="{ 'file-work__error': item.status === 'failed' }">{{ item.activity?.summary || item.description }}</div>
          <dl v-if="item.activity?.monitorTrace" class="monitor-trace">
            <div class="monitor-trace__row">
              <dt>等待</dt>
              <dd>{{ item.activity.monitorTrace.wait_ms }} ms · 调度次数 {{ item.activity.monitorTrace.dispatches_at_wait }} → {{ item.activity.monitorTrace.dispatches_at_wake }}</dd>
            </div>
            <div class="monitor-trace__row">
              <dt>唤醒</dt>
              <dd>
                {{ item.activity.monitorTrace.event === 'heartbeat' ? '心跳' : `文件 #${item.activity.monitorTrace.event_source} 变更` }}
                · 累计 {{ item.activity.monitorTrace.wakeups }} 次
              </dd>
            </div>
            <div v-if="item.activity.monitorTrace.primary_pid" class="monitor-trace__row">
              <dt>Monitor 进程</dt>
              <dd>
                主 PID #{{ item.activity.monitorTrace.primary_pid }} · 执行 PID #{{ item.activity.monitorTrace.pid }}
                · instance #{{ item.activity.monitorTrace.instance }}
                · {{ item.activity.monitorTrace.domain_role === 'primary' ? '主进程' : 'Domain 子进程' }}
              </dd>
            </div>
            <div class="monitor-trace__row">
              <dt>巡检查询</dt>
              <dd class="monitor-trace__facts">
                <span class="is-key">命中 {{ item.activity.monitorTrace.match_count }} 项</span>
                <span v-if="item.activity.monitorTrace.file_id">文件 #{{ item.activity.monitorTrace.file_id }}</span>
                <template v-if="item.activity.monitorTrace.context">
                  <span>Agent Context Path #{{ item.activity.monitorTrace.context.sequence }}</span>
                  <span>PID #{{ item.activity.monitorTrace.context.pid }} · Domain #{{ item.activity.monitorTrace.context.domain_id }} / generation {{ item.activity.monitorTrace.context.generation }}</span>
                  <span>版本 {{ item.activity.monitorTrace.context.version }} · errno {{ item.activity.monitorTrace.context.errno }}</span>
                </template>
                <span v-else>Monitor 本地上下文 #{{ item.activity.monitorTrace.monitor_context_sequence }}</span>
              </dd>
            </div>
          </dl>
        </article>
      </section>

      <section v-if="fileActivities.length" class="file-work" aria-label="文件工作">
        <div class="file-work__header">
          <span class="file-work__title">文件工作</span>
          <span class="file-work__count">{{ fileActivities.length }} 次调用</span>
        </div>
        <article
          v-for="item in fileActivities"
          :key="`file-${item.stage}`"
          class="file-work__item"
          :class="{ 'is-failed': item.status === 'failed' || item.status === 'cancelled', 'is-running': item.status === 'running' }"
        >
          <div class="file-work__meta">
            <span class="file-work__kind">{{ fileActivityLabel(item.activity?.kind) }}</span>
            <code v-if="item.activity?.relativePath" class="file-work__path">{{ item.activity.relativePath }}</code>
            <span v-if="item.activity?.entryCount !== undefined" class="file-work__count-detail">
              {{ item.activity.entryCount }} 项
            </span>
            <span class="work-pill" :class="`is-${item.status}`">{{ kernelStatusText(item.status) }}</span>
          </div>
          <div class="file-work__summary">
            {{ item.activity?.summary || item.description }}
            <span v-if="item.activity?.addedLines !== undefined || item.activity?.removedLines !== undefined">
              （+{{ item.activity?.addedLines || 0 }} / -{{ item.activity?.removedLines || 0 }}）
            </span>
          </div>
          <div v-if="item.status === 'failed'" class="file-work__error">
            执行失败：{{ item.activity?.errorCode || 'FILE_OPERATION_FAILED' }}
          </div>
        </article>
      </section>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { ElMessage } from 'element-plus'
import BrandEmpty from '@/components/common/BrandEmpty.vue'
import { chatApi, type ChatApprovalDecision } from '@/services/api/chat'
import { wasErrorUserNotified } from '@/utils/request'
import { normalizeExecutionSummary } from '@/features/chat/executionSummary'
import { kernelToolLabel } from '@/utils/transcript-fold'
import type { ToolExecutionActivity } from '@/stores/chat'

interface TerminalExecution {
  command: string
  cwd: string
  exitCode: number | null
  stdout: string
  stderr: string
  timedOut: boolean
  truncated: boolean
  durationMs?: number
}

interface ChatApproval {
  approvalId: string
  toolCallId: string
  invocationId: string
  toolName: string
  capabilityId: string
  relativePath?: string
  operationSummary: string
  createdAt: string
  status: string
  sessionId: string
  operation?: string
  command?: string
  cwd?: string
  riskNotice?: string
}

interface WorkFeedItem {
  stage: string
  status: string
  description: string
  durationMs?: number
  terminal?: TerminalExecution
  activity?: ToolExecutionActivity
  approval?: ChatApproval
}

interface Props {
  items: WorkFeedItem[]
}

const props = defineProps<Props>()
const approvalBusy = ref<Record<string, boolean>>({})
const approvalOutcomes = ref<Record<string, string>>({})
const approvalKey = (approval: ChatApproval) => JSON.stringify([approval.sessionId, approval.approvalId])
const workItems = computed(() => normalizeExecutionSummary(props.items).map(item => {
  const approval = item.approval
  const status = approval && approvalOutcomes.value[approvalKey(approval)]
  return status ? { ...item, approval: { ...approval!, status } } : item
}))

const terminalActivities = computed(() => workItems.value
  .filter(item => item.terminal || item.approval?.status !== 'expired')
  .filter(item => item.stage.split(':')[1] === 'terminal' || item.stage.split(':')[1] === 'run_command'))

const fileActivities = computed(() => workItems.value
  .filter(item => item.activity?.status === 'completed' || item.approval?.status !== 'expired')
  .filter(item => item.activity && item.activity.kind !== 'terminal' && !kernelToolLabel(item.stage.split(':')[1])))

const kernelActivities = computed(() => workItems.value
  .filter(item => kernelToolLabel(item.stage.split(':')[1])))
const kernelFailureCount = computed(() => kernelActivities.value.filter(item => item.status === 'failed').length)
const kernelStatusLabel: Record<string, string> = {
  running: '调用中', completed: '已完成', failed: '失败',
  approval_required: '等待审批', interrupted: '已中断', cancelled: '已取消',
}
const kernelStatusText = (status: string) => kernelStatusLabel[status] || status || '未知'

const approvalActivities = computed(() => workItems.value
  .filter(item => item.approval))

const pendingApprovalCount = computed(() => approvalActivities.value
  .filter(item => item.approval?.status === 'pending').length)
defineExpose({ pendingApprovalCount })

const fileActivityLabel = (kind?: string) => {
  const labels: Record<string, string> = {
    file_read: '读取',
    file_write: '写入',
    file_patch: '修改',
    file_list: '列目录'
  }
  return labels[kind || ''] || kind || '文件操作'
}

const resolveApproval = async (item: WorkFeedItem, decision: ChatApprovalDecision) => {
  const approval = item.approval
  if (!approval || approvalBusy.value[approval.approvalId]) return
  approvalBusy.value = { ...approvalBusy.value, [approval.approvalId]: true }
  try {
    const result = await chatApi.resolveApproval(approval.approvalId, {
      decision,
      sessionId: approval.sessionId,
      invocationId: approval.invocationId,
      capabilityId: approval.capabilityId,
      relativePath: approval.relativePath
    })
    const status = result.status === 'resolved'
      ? (result.decision === 'deny' ? 'denied' : 'approved') : result.status
    if (['approved', 'denied', 'expired'].includes(status)) {
      approvalOutcomes.value = { ...approvalOutcomes.value, [approvalKey(approval)]: status }
      // Parent work feeds may shallow-copy items. Update the underlying matching
      // approval too, so badges and a delayed snapshot do not resurrect a card.
      for (const source of props.items) {
        if (source.approval && approvalKey(source.approval) === approvalKey(approval)) {
          source.approval.status = status
        }
      }
    }
  } catch (error) {
    if (!wasErrorUserNotified(error)) ElMessage.error('审批请求处理失败，请重试')
  } finally {
    const next = { ...approvalBusy.value }
    delete next[approval.approvalId]
    approvalBusy.value = next
  }
}
</script>

<style scoped lang="scss">
.work-feed {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

/* 空态：占满剩余高度并居中，图标 + 标题 + 说明三层，不再缩在顶部留大片空白 */
.work-feed.is-empty {
  min-height: 100%;
  justify-content: center;
}

.work-feed__empty {
  padding: 32px 18px;
}

.work-feed__empty :deep(.brand-empty__title) {
  font-size: 12.5px;
  color: var(--text-secondary);
}

.work-feed__empty :deep(.brand-empty__text) {
  max-width: 260px;
  font-size: 11px;
  line-height: 1.7;
}

.approval-work {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.approval-work__card {
  padding: 10px 12px 11px;
  border: 1px solid color-mix(in srgb, var(--warning) 38%, transparent);
  border-radius: 10px;
  background: color-mix(in srgb, var(--warning) 7%, var(--bg-panel));
}

.approval-work__card.is-resolved {
  border-color: color-mix(in srgb, var(--border-light) 70%, transparent);
  background: var(--bg-panel);
  opacity: 0.86;
}

.approval-work__title {
  color: var(--text-primary);
  font-size: 12px;
  font-weight: 600;
}

.approval-work__summary,
.approval-work__command,
.approval-work__cwd,
.approval-work__risk,
.approval-work__scope,
.approval-work__resolved {
  margin-top: 6px;
  color: var(--text-regular);
  font-size: 12px;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.approval-work__command,
.approval-work__cwd {
  font-family: var(--font-mono, monospace);
  font-size: 11.5px;
}

.approval-work__risk {
  color: var(--warning);
}

.approval-work__scope {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.approval-work__scope code {
  padding: 2px 6px;
  border: 1px solid color-mix(in srgb, var(--border-light) 70%, transparent);
  border-radius: 5px;
  color: var(--text-secondary);
  font-size: 11px;
}

.approval-work__actions {
  display: flex;
  gap: 8px;
  margin-top: 9px;
}

.approval-work__button {
  padding: 4px 10px;
  border: 1px solid color-mix(in srgb, var(--border-light) 75%, transparent);
  border-radius: 7px;
  background: transparent;
  color: var(--text-regular);
  font-size: 12px;
  cursor: pointer;
  transition: background-color 140ms ease, color 140ms ease, border-color 140ms ease;
}

.approval-work__button.is-primary {
  border-color: color-mix(in srgb, var(--primary-color) 45%, transparent);
  color: var(--primary-color);
}

.approval-work__button.is-danger {
  border-color: color-mix(in srgb, var(--danger) 45%, transparent);
  color: var(--danger);
}

.approval-work__button:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

/* ── 区块卡片（L1）：标题行 + 计数，条目之间只靠细分隔线，不各自铺底色 ── */
.terminal-work,
.file-work {
  overflow: hidden;
  border: 1px solid color-mix(in srgb, var(--border-light) 88%, transparent);
  border-radius: 10px;
  background: color-mix(in srgb, var(--bg-panel) 86%, #101317);
}

.terminal-work__header,
.file-work__header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 7px 11px;
  border-bottom: 1px solid color-mix(in srgb, var(--border-light) 55%, transparent);
  color: var(--text-secondary);
  font-size: 11.5px;
}

.terminal-work__title,
.file-work__title {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--text-primary);
  font-size: 11.5px;
  font-weight: 600;
  letter-spacing: 0.02em;
}

.terminal-work__count,
.file-work__count,
.file-work__count-detail {
  color: var(--text-muted);
  font-size: 10.5px;
  font-variant-numeric: tabular-nums;
}

.file-work__count em {
  color: var(--danger);
  font-style: normal;
}

/* ── 条目（L2）：首行结论（名称 + 状态胶囊 + 耗时），次行摘要 ── */
.terminal-work__item,
.file-work__item {
  position: relative;
  padding: 9px 11px 10px;
}

.terminal-work__item + .terminal-work__item,
.file-work__item + .file-work__item {
  border-top: 1px solid color-mix(in srgb, var(--border-light) 38%, transparent);
}

.terminal-work__item:last-child,
.file-work__item:last-child { border-bottom: 0; }

/* 状态只做「左侧色条 + 极淡底」，不再整条通栏铺色 */
.terminal-work__item.is-failed,
.file-work__item.is-failed {
  background: color-mix(in srgb, var(--danger) 4%, transparent);
  box-shadow: inset 2px 0 0 color-mix(in srgb, var(--danger) 70%, transparent);
}

.terminal-work__item.is-running,
.file-work__item.is-running {
  background: color-mix(in srgb, var(--primary-color) 4%, transparent);
  box-shadow: inset 2px 0 0 color-mix(in srgb, var(--primary-color) 70%, transparent);
}

.terminal-work__meta,
.file-work__meta {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  line-height: 1.45;
}

.terminal-work__command {
  color: var(--text-primary);
  font: 12px/1.5 var(--font-mono, monospace);
  overflow-wrap: anywhere;
  text-align: left;
}

.terminal-work__cwd {
  color: var(--text-muted);
  font-size: 11px;
  overflow-wrap: anywhere;
}

.terminal-work__exit {
  margin-left: auto;
  padding: 1px 7px;
  border-radius: 999px;
  color: var(--success);
  background: color-mix(in srgb, var(--success) 12%, transparent);
  font-size: 10.5px;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.terminal-work__item.is-failed .terminal-work__exit {
  color: var(--danger);
  background: color-mix(in srgb, var(--danger) 14%, transparent);
}

.terminal-work__running {
  display: flex;
  flex-direction: column;
  gap: 4px;
  color: var(--text-secondary);
  font-size: 12px;
}

.terminal-work__running-command {
  color: var(--text-primary);
  font: 12px/1.5 var(--font-mono, monospace);
  overflow-wrap: anywhere;
  text-align: left;
}

.terminal-work__output {
  max-height: 220px;
  margin: 8px 0 0;
  padding: 9px 10px;
  overflow: auto;
  border: 1px solid color-mix(in srgb, var(--border-light) 60%, transparent);
  border-radius: 6px;
  color: #d7e2ea;
  background: #101317;
  font: 12px/1.55 var(--font-mono, monospace);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.terminal-work__output.is-stderr { color: #f0b7ad; }
.terminal-work__truncated { margin-top: 6px; color: var(--warning); font-size: 11px; }

.file-work__kind {
  padding: 1px 6px;
  border: 1px solid color-mix(in srgb, var(--border-light) 70%, transparent);
  border-radius: 4px;
  color: var(--text-secondary);
  font-size: 10.5px;
}

.file-work__path {
  color: var(--text-primary);
  font: 12px/1.5 var(--font-mono, monospace);
  overflow-wrap: anywhere;
}

.file-work__meta .work-pill { margin-left: auto; }

.file-work__summary {
  margin-top: 5px;
  color: var(--text-regular);
  font-size: 12px;
  line-height: 1.55;
}

.file-work__error {
  margin-top: 5px;
  color: var(--danger);
  font-size: 11px;
}

/* ── Guest 内核操作：名称在左、状态胶囊在右、耗时贴右 ── */
.kernel-work__glyph {
  width: 6px;
  height: 6px;
  border-radius: 2px;
  background: var(--primary-color);
}

.kernel-work__head { gap: 7px; }

.kernel-work__name {
  color: var(--text-primary);
  font-size: 12px;
  font-weight: 600;
}

.work-pill {
  padding: 1px 7px;
  border-radius: 999px;
  color: var(--text-secondary);
  background: color-mix(in srgb, var(--border-light) 40%, transparent);
  font-size: 10.5px;
  line-height: 1.5;
  white-space: nowrap;
}

.work-pill.is-completed {
  color: var(--success);
  background: color-mix(in srgb, var(--success) 13%, transparent);
}

.work-pill.is-failed,
.work-pill.is-cancelled {
  color: var(--danger);
  background: color-mix(in srgb, var(--danger) 15%, transparent);
}

.work-pill.is-running {
  color: var(--primary-color);
  background: color-mix(in srgb, var(--primary-color) 14%, transparent);
}

.work-pill.is-approval_required {
  color: var(--warning);
  background: color-mix(in srgb, var(--warning) 15%, transparent);
}

.kernel-work__duration {
  margin-left: auto;
  color: var(--text-muted);
  font: 10.5px/1.5 var(--font-mono, monospace);
  font-variant-numeric: tabular-nums;
}

/* 内核回执：等宽、次要色，视觉上退到名称之下 */
.kernel-work__summary {
  color: var(--text-secondary);
  font: 11px/1.6 var(--font-mono, monospace);
  overflow-wrap: anywhere;
}

.kernel-work__summary.file-work__error { color: var(--danger); }

/* ── 证据（L3）：Monitor 轨迹收进内嵌小面板，标签定宽、值走胶囊 ── */
.monitor-trace {
  display: grid;
  gap: 5px;
  margin: 8px 0 0;
  padding: 8px 9px;
  border: 1px solid color-mix(in srgb, var(--border-light) 50%, transparent);
  border-radius: 7px;
  background: color-mix(in srgb, var(--bg-input) 55%, transparent);
  font-size: 11px;
}

.monitor-trace__row {
  display: grid;
  grid-template-columns: 62px minmax(0, 1fr);
  gap: 8px;
  align-items: baseline;
}

.monitor-trace dt {
  color: var(--text-muted);
  font-size: 10.5px;
}

.monitor-trace dd {
  margin: 0;
  color: var(--text-regular);
  line-height: 1.6;
  overflow-wrap: anywhere;
}

.monitor-trace__facts {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 5px;
}

.monitor-trace__facts > span {
  padding: 1px 6px;
  border: 1px solid color-mix(in srgb, var(--border-light) 55%, transparent);
  border-radius: 4px;
  color: var(--text-secondary);
  font: 10.5px/1.55 var(--font-mono, monospace);
}

.monitor-trace__facts > span.is-key {
  border-color: transparent;
  color: var(--text-primary);
  background: color-mix(in srgb, var(--primary-color) 14%, transparent);
}

</style>

<template>
  <div class="lab-topo" role="img" :aria-label="ariaLabel">
    <div class="lab-topo__node is-domain">
      <div class="lab-topo__title">
        <ChatContextIcon name="network" :size="12" />
        <span>域 {{ domainId }}</span>
        <small>代次 {{ generation }}</small>
      </div>
      <div class="lab-topo__chips"><span>成员 <b>{{ members }}</b></span></div>
    </div>

    <div class="lab-topo__children">
      <div class="lab-topo__node is-process">
        <div class="lab-topo__title">
          <ChatContextIcon name="cpu" :size="12" />
          <span>进程 {{ pid }}</span>
          <small>权重 {{ weight }}</small>
        </div>
        <div class="lab-topo__chips">
          <span>调度 <b>{{ dispatches }}</b></span>
          <span>交接 <b>{{ handoffs }}</b></span>
          <span>唤醒 <b>{{ wakeups }}</b></span>
          <span>等待 <b>{{ waitMs }} ms</b></span>
        </div>
      </div>

      <div class="lab-topo__children">
        <div class="lab-topo__node is-path">
          <div class="lab-topo__title">
            <ChatContextIcon name="folder" :size="12" />
            <span>上下文路径</span>
            <small>版本 {{ version }}</small>
          </div>
          <div class="lab-topo__chips">
            <span>帧 <b>{{ frames }}</b></span>
            <span>共享页 <b>{{ shared }}</b></span>
            <span>路径页 <b>{{ pages }}</b></span>
            <span>节点 <b>{{ nodes }}</b></span>
          </div>
        </div>

        <div class="lab-topo__leaves">
          <div class="lab-topo__node is-leaf">
            <div class="lab-topo__title"><span>订阅</span></div>
            <div class="lab-topo__chips">
              <span>订阅 <b>{{ queries }}</b></span>
              <span>计划 <b>{{ plans }}</b></span>
              <span>复用 <b>{{ reuse }}</b></span>
            </div>
          </div>
          <div class="lab-topo__node is-leaf">
            <div class="lab-topo__title"><span>快照</span></div>
            <div class="lab-topo__chips"><span>域内 <b>{{ snapshots }}</b></span></div>
          </div>
          <div class="lab-topo__node is-leaf">
            <div class="lab-topo__title"><span>授权</span></div>
            <div class="lab-topo__chips"><span>租约 <b>{{ grants }}</b></span></div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import ChatContextIcon from '@/components/ChatContextIcon.vue'

type SampleRecord = Record<string, number | string>

const props = defineProps<{ sample: object }>()

const source = computed(() => props.sample as SampleRecord)
const num = (field: string): number => {
  const value = source.value[field]
  return typeof value === 'number' && Number.isFinite(value) ? value : 0
}

const domainId = computed(() => num('domain_id'))
const generation = computed(() => num('generation'))
const members = computed(() => num('members'))
const pid = computed(() => num('pid'))
const weight = computed(() => num('weight'))
const dispatches = computed(() => num('dispatches'))
const handoffs = computed(() => num('handoffs'))
const wakeups = computed(() => num('wakeups'))
const waitMs = computed(() => num('wait_ms'))
const version = computed(() => num('version'))
const frames = computed(() => num('frames'))
const shared = computed(() => num('shared'))
const pages = computed(() => num('pages'))
const nodes = computed(() => num('nodes'))
const queries = computed(() => num('queries'))
const plans = computed(() => num('plans'))
const reuse = computed(() => Math.max(0, queries.value - plans.value))
const snapshots = computed(() => num('snapshots'))
const grants = computed(() => num('grants'))

const ariaLabel = computed(() =>
  `域 ${domainId.value} 代次 ${generation.value} 成员 ${members.value}；进程 ${pid.value} 调度 ${dispatches.value}；`
  + `上下文路径帧 ${frames.value} 节点 ${nodes.value}；订阅 ${queries.value} 快照 ${snapshots.value} 授权 ${grants.value}`)
</script>

<style scoped>
.lab-topo { display: grid; gap: 6px; min-width: 0; container-type: inline-size; }
.lab-topo__children { display: grid; gap: 6px; min-width: 0; margin-left: 11px; padding-left: 13px; border-left: 1px solid var(--lab-line); }
.lab-topo__children > * { position: relative; }
.lab-topo__children > *::before {
  content: '';
  position: absolute;
  left: -13px;
  top: 15px;
  width: 12px;
  height: 1px;
  background: var(--lab-line);
}

.lab-topo__node {
  display: grid;
  gap: 4px;
  min-width: 0;
  padding: 6px 8px 7px;
  border-radius: 7px;
  background: color-mix(in srgb, var(--lab-tone, var(--lab-accent)) 10%, var(--lab-tray));
  border: 1px solid color-mix(in srgb, var(--lab-tone, var(--lab-accent)) 26%, var(--lab-border));
}

.is-domain { --lab-tone: var(--lab-amber); }
.is-process { --lab-tone: var(--lab-teal); }
.is-path { --lab-tone: var(--lab-accent); }
.is-leaf { --lab-tone: var(--lab-violet); }

.lab-topo__title {
  display: flex;
  align-items: center;
  gap: 5px;
  min-width: 0;
  font-size: 11px;
  font-weight: 500;
  line-height: 14px;
  color: var(--text-primary);
}

.lab-topo__title :deep(.ctx-icon) { color: color-mix(in srgb, var(--lab-tone) 66%, var(--text-primary)); }

.lab-topo__title small {
  margin-left: auto;
  font-size: 10px;
  font-weight: 400;
  color: var(--lab-faint);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.lab-topo__chips {
  display: flex;
  flex-wrap: wrap;
  gap: 2px 10px;
  font-size: 10.5px;
  line-height: 14px;
  color: var(--lab-muted);
  font-variant-numeric: tabular-nums;
}

.lab-topo__chips b { font-weight: 500; color: var(--text-primary); }

.lab-topo__leaves {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 6px;
  min-width: 0;
}

@container (max-width: 300px) {
  .lab-topo__leaves { grid-template-columns: minmax(0, 1fr); }
}
</style>

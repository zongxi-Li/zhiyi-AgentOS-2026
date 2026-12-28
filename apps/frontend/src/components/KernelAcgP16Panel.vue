<script setup lang="ts">
import { computed, ref } from 'vue'
import { VideoPlay, Connection, Warning } from '@element-plus/icons-vue'
import { formatP16Percent, p16Evidence } from '@/features/chat/kernelLab/p16Evidence'
import type { P16Probe } from '@/features/chat/kernelLab/useP16GuestProbe'

const props = defineProps<{ probe: P16Probe }>()
const emit = defineEmits<{ runProbe: [] }>()
const selected = ref(0)
const report = computed(() => p16Evidence[selected.value])
const phaseMax = computed(() => Math.max(report.value.stall.ksMs, report.value.stall.kaMs))
const statusText = computed(() => props.probe.state === 'error' ? props.probe.message : ({
  idle: '在当前 Guest 验证阻塞转移、唤醒抢回和资源回收。需启用 acg-adaptive。',
  running: '正在等待 Guest 返回探针结果…',
  passed: '探针通过。阻塞转移、唤醒抢回和资源回收均已验证。',
  unsupported: 'Guest 返回 -38。请启动启用 acg-adaptive 的 P16 内核。',
  failed: '探针未通过。请核对下方回执与 Guest 镜像版本。'
}[props.probe.state]))
</script>

<template>
  <section class="p16-panel" aria-labelledby="p16-title">
    <header class="p16-panel__heading">
      <div>
        <p class="p16-panel__eyebrow">P16 · ACG_WAIT_RUN 4517 · 单核</p>
        <h2 id="p16-title">阻塞感知的单槽继承</h2>
      </div>
      <span class="p16-panel__tag"><Connection aria-hidden="true" /> rCore / QEMU</span>
    </header>

    <article class="p16-panel__card p16-panel__probe">
      <div class="p16-panel__probe-copy">
        <span class="p16-panel__kicker">实时探针 · acg_demo probe ka</span>
        <p role="status" :class="{ 'is-positive': probe.state === 'passed' }">{{ statusText }}</p>
      </div>
      <button type="button" class="p16-panel__run" :disabled="probe.state === 'running'" @click="emit('runProbe')">
        <VideoPlay aria-hidden="true" />{{ probe.state === 'running' ? '运行中' : '运行探针' }}
      </button>
      <details v-if="'receipt' in probe" class="p16-panel__receipt" open>
        <summary>Guest 回执 · PID {{ probe.receipt.pid }} · 退出码 {{ probe.receipt.exit_code }}</summary>
        <pre>boot_id={{ probe.receipt.boot_id }}{{ '\n' }}{{ probe.receipt.output.trim() }}</pre>
      </details>
    </article>

    <div class="p16-panel__kicker">性能档案 · 每轮 8 个配对块</div>
    <nav class="p16-panel__rounds" aria-label="选择 P16 实验轮次">
      <button v-for="(run, index) in p16Evidence" :key="run.name" type="button"
        :aria-pressed="selected === index" @click="selected = index">
        {{ run.name }}
      </button>
    </nav>

    <article class="p16-panel__card">
      <div class="p16-panel__card-title">
        <div><span class="p16-panel__kicker">主实验 · stall</span><h3>超步提交时间</h3></div>
        <span class="p16-panel__result"><Warning aria-hidden="true" /> 未达性能门槛</span>
      </div>
      <div class="p16-panel__metric">
        <strong :class="report.stall.improvement > 0 ? 'is-positive' : 'is-negative'">
          {{ formatP16Percent(report.stall.improvement) }}
        </strong>
        <span>ka 相对 ks 的配对中位改善</span>
      </div>
      <p class="p16-panel__ci">95% 区间 {{ formatP16Percent(report.stall.ci[0]) }} 至 {{ formatP16Percent(report.stall.ci[1]) }} · 正向 {{ report.stall.wins }}/{{ report.blocks }} 块</p>

      <div class="p16-panel__bars" role="img" :aria-label="`stall 超步中位数，固定 ${report.stall.ksMs.toFixed(2)} 毫秒，阻塞感知 ${report.stall.kaMs.toFixed(2)} 毫秒`">
        <div class="p16-panel__bar-row">
          <span>固定 ks</span><div class="p16-panel__track"><i class="is-fixed" :style="{ width: `${100 * report.stall.ksMs / phaseMax}%` }" /></div><b>{{ report.stall.ksMs.toFixed(2) }} ms</b>
        </div>
        <div class="p16-panel__bar-row">
          <span>感知 ka</span><div class="p16-panel__track"><i class="is-adaptive" :style="{ width: `${100 * report.stall.kaMs / phaseMax}%` }" /></div><b>{{ report.stall.kaMs.toFixed(2) }} ms</b>
        </div>
      </div>
      <p class="p16-panel__note">条形图按组取中位数，改善率先按块配对再取中位数。通过门槛要求改善 ≥ 5% 且区间下限 &gt; 0。</p>
    </article>

    <div class="p16-panel__grid">
      <article class="p16-panel__card p16-panel__card--small">
        <span class="p16-panel__kicker">机制回执</span>
        <strong>{{ report.stall.transfers }}/{{ report.blocks }}</strong>
        <p>stall 图记录到阻塞转移</p>
        <small>唤醒抢回 {{ report.stall.preemptions }}/{{ report.blocks }} · B 持槽阻塞 {{ report.stall.loanKsMs.toFixed(2) }} → {{ report.stall.loanKaMs.toFixed(2) }} ms</small>
      </article>
      <article class="p16-panel__card p16-panel__card--small">
        <span class="p16-panel__kicker">纯计算负对照 · cpu4</span>
        <strong :class="report.cpu4.improvement > 0 ? 'is-positive' : 'is-negative'">{{ formatP16Percent(report.cpu4.improvement) }}</strong>
        <p>ka 相对 ks 的超步改善</p>
        <small>95% 区间 {{ formatP16Percent(report.cpu4.ci[0]) }} 至 {{ formatP16Percent(report.cpu4.ci[1]) }} · 正向 {{ report.cpu4.wins }}/{{ report.blocks }} 块</small>
      </article>
    </div>

    <article class="p16-panel__card p16-panel__fairness">
      <div><span class="p16-panel__kicker">域公平性辅助门槛</span><p>CPU 份额误差增量中位数，限值 ±2 个百分点</p></div>
      <div><span>1 : 1</span><b :class="Math.abs(report.fairnessErrorDelta.equal) <= 2 ? 'is-positive' : 'is-negative'">{{ formatP16Percent(report.fairnessErrorDelta.equal, ' pp') }}</b></div>
      <div><span>2 : 1</span><b :class="Math.abs(report.fairnessErrorDelta.double) <= 2 ? 'is-positive' : 'is-negative'">{{ formatP16Percent(report.fairnessErrorDelta.double, ' pp') }}</b></div>
    </article>

    <p class="p16-panel__footnote">串口档案 · {{ report.archive }}<br>两轮均复现了阻塞转移，尚无稳定的超步加速证据。运行探针不会改写档案。</p>
  </section>
</template>

<style scoped>
.p16-panel { display: grid; grid-template-columns: minmax(0, 1fr); gap: 10px; color: var(--text-primary); container-type: inline-size; }
.p16-panel__heading, .p16-panel__card-title, .p16-panel__fairness, .p16-panel__probe { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.p16-panel__heading { padding: 2px 2px 4px; }
.p16-panel__eyebrow, .p16-panel__kicker { margin: 0; color: var(--text-muted); font: 10px/1.5 var(--font-mono, monospace); letter-spacing: .04em; }
.p16-panel h2 { margin: 4px 0 0; font-size: 17px; font-weight: 620; }
.p16-panel h3 { margin: 3px 0 0; font-size: 13px; font-weight: 580; }
.p16-panel__tag { display: inline-flex; align-items: center; gap: 5px; padding: 5px 8px; border: 1px solid var(--border-light); border-radius: 999px; color: var(--text-secondary); font-size: 10px; white-space: nowrap; }
.p16-panel__tag svg { width: 12px; height: 12px; color: var(--primary-color, #a78bfa); }
.p16-panel__rounds { display: flex; gap: 6px; }
.p16-panel button { display: inline-flex; align-items: center; justify-content: center; gap: 6px; padding: 6px 9px; border: 1px solid var(--border-light); border-radius: 6px; background: var(--bg-input); color: var(--text-secondary); font: inherit; cursor: pointer; }
.p16-panel__rounds button { flex: 1; }
.p16-panel button[aria-pressed="true"] { border-color: color-mix(in srgb, var(--primary-color, #a78bfa) 55%, var(--border-light)); background: color-mix(in srgb, var(--primary-color, #a78bfa) 12%, var(--bg-input)); color: var(--text-primary); }
.p16-panel button:focus-visible { outline: 2px solid var(--primary-color, #a78bfa); outline-offset: 2px; }
.p16-panel button:disabled { cursor: progress; opacity: .65; }
.p16-panel__note { margin: 8px 0 0; line-height: 1.5; }
.p16-panel__receipt { width: 100%; min-width: 0; color: var(--text-secondary); font-size: 11px; }
.p16-panel__receipt summary { cursor: pointer; }
.p16-panel__receipt pre { margin: 6px 0 0; padding: 8px; background: var(--bg-input); border-radius: 6px; white-space: pre-wrap; overflow-wrap: anywhere; user-select: text; font: 11px/1.6 var(--font-mono, monospace); }
.p16-panel__card { min-width: 0; padding: 12px; border: 1px solid var(--border-light); border-radius: 9px; background: var(--bg-card); }
.p16-panel__result { display: inline-flex; align-items: center; gap: 4px; color: var(--warning, #d9b66f); font-size: 10px; white-space: nowrap; }
.p16-panel__result svg { width: 13px; height: 13px; }
.p16-panel__metric { display: flex; align-items: baseline; gap: 9px; margin-top: 9px; }
.p16-panel__metric strong { font-size: 24px; font-weight: 650; letter-spacing: -.04em; }
.p16-panel__metric span, .p16-panel__ci, .p16-panel p { color: var(--text-secondary); font-size: 11px; }
.p16-panel__ci { margin: 4px 0 10px; font-variant-numeric: tabular-nums; }
.is-positive { color: var(--success, #75c69a) !important; }
.is-negative { color: var(--danger, #e88787) !important; }
.p16-panel__bars { display: grid; gap: 7px; }
.p16-panel__bar-row { display: grid; grid-template-columns: 62px minmax(40px, 1fr) 74px; align-items: center; gap: 8px; color: var(--text-secondary); font-size: 10px; }
.p16-panel__bar-row b { color: var(--text-primary); font: 10px var(--font-mono, monospace); text-align: right; }
.p16-panel__track { height: 7px; overflow: hidden; border-radius: 999px; background: var(--border-light); }
.p16-panel__track i { display: block; height: 100%; border-radius: inherit; }
.p16-panel__track .is-fixed { background: var(--text-muted); }
.p16-panel__track .is-adaptive { background: var(--primary-color, #a78bfa); }
.p16-panel__grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
.p16-panel__card--small { display: flex; flex-direction: column; align-items: flex-start; gap: 3px; }
.p16-panel__card--small strong { margin-top: 3px; color: var(--primary-color, #a78bfa); font-size: 20px; font-variant-numeric: tabular-nums; }
.p16-panel__card--small p { margin: 0; color: var(--text-primary); font-size: 11px; }
.p16-panel__card--small small { margin-top: 2px; color: var(--text-muted); font-size: 10px; line-height: 1.5; }
.p16-panel__fairness { align-items: flex-start; }
.p16-panel__fairness > div:first-child { flex: 1; min-width: 0; }
.p16-panel__fairness p { margin: 4px 0 0; }
.p16-panel__fairness > div:not(:first-child) { display: grid; gap: 4px; text-align: right; }
.p16-panel__fairness > div > span { color: var(--text-muted); font-size: 10px; }
.p16-panel__fairness b { font: 12px var(--font-mono, monospace); }
.p16-panel__probe { align-items: flex-start; flex-wrap: wrap; }
.p16-panel__probe-copy { flex: 1 1 170px; min-width: 0; }
.p16-panel__probe-copy p { margin: 4px 0 0; line-height: 1.5; }
.p16-panel__run { flex: 0 0 auto; color: var(--text-primary) !important; }
.p16-panel__run svg { width: 13px; height: 13px; color: var(--primary-color, #a78bfa); }
.p16-panel__footnote { margin: 0 2px 4px; color: var(--text-muted) !important; font-size: 10px !important; line-height: 1.5; }
@container (max-width: 350px) { .p16-panel__grid { grid-template-columns: 1fr; } .p16-panel__tag { display: none; } .p16-panel__fairness { flex-wrap: wrap; } .p16-panel__fairness > div:first-child { flex-basis: 100%; } }
</style>

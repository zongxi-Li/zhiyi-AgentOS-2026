<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watchEffect } from 'vue'
import { apiUrl, localFetch } from '@/platform/api'
import LabLivePanel from './lab/LabLivePanel.vue'

defineProps<{ mode: string }>()
const emit = defineEmits<{ (e: 'status', value: 'connecting' | 'live' | 'paused' | 'offline'): void }>()
const fields = ['domain_id', 'generation', 'pid', 'uptime_ms', 'ticks', 'hz', 'dispatches', 'weight', 'heartbeat_ms',
  'handoffs', 'members', 'fair', 'frames', 'shared', 'nodes', 'pages', 'version', 'queries', 'plans', 'snapshots',
  'grants', 'wakeups', 'wait_ms'] as const
type Sample = Record<typeof fields[number], number> & { boot_id: string }
type Knob = 'weight' | 'heartbeat_ms'
const sample = ref<Sample>()
const weight = ref(1)
const heartbeat = ref(0)
const interval = ref(2)
const history = ref<number[]>([])
const loading = ref(false)
const error = ref('')
const notice = ref('')
const updated = ref('')
let timer: ReturnType<typeof setTimeout>
const lifetime = new AbortController()
// 页签上的采样状态点：实时 / 已暂停 / 采样中断 / 正在连接。
watchEffect(() => {
  emit('status', error.value ? 'offline' : !sample.value ? 'connecting' : interval.value > 0 ? 'live' : 'paused')
})
function schedule() {
  clearTimeout(timer)
  if (!lifetime.signal.aborted && !document.hidden && !error.value && interval.value > 0)
    timer = setTimeout(() => refresh(), interval.value * 1000)
}
function changeInterval(value: number) {
  interval.value = value
  schedule()
}
async function refresh(parameter?: Knob) {
  if (loading.value || lifetime.signal.aborted) return
  clearTimeout(timer)
  const old = sample.value
  const value = parameter === 'weight' ? weight.value : heartbeat.value
  if (parameter && (!old || error.value)) return
  loading.value = true
  const request = new AbortController()
  const abort = () => request.abort()
  lifetime.signal.addEventListener('abort', abort, { once: true })
  const deadline = setTimeout(abort, 15000)
  try {
    const response = await localFetch(apiUrl('/ai/chat/guest-lab' + (parameter ? '/tune' : '')), {
      method: parameter ? 'POST' : 'GET',
      ...(parameter && old ? { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({
        boot_id: old.boot_id, domain_id: old.domain_id, generation: old.generation, parameter, value
      }) } : {}),
      cache: 'no-store', signal: request.signal
    })
    const data = await response.json().catch(() => null)
    if (lifetime.signal.aborted) return
    if (!response.ok) throw new Error(data?.detail?.message || (response.status === 404
      ? '当前知弈服务没有实验室接口，请重新启动服务。' : 'Guest 请求失败 · HTTP ' + response.status))
    if (!data || !/^[0-9a-f]{16}$/.test(data.boot_id) || !fields.every(k => Number.isSafeInteger(data[k]) && data[k] >= 0) || !data.hz)
      throw new Error('Guest 采样字段不完整')
    const s: Sample = data
    const changed = !old || old.boot_id !== s.boot_id || old.domain_id !== s.domain_id || old.generation !== s.generation
    if (parameter && (changed || s[parameter] !== value)) throw new Error('内核回读不一致，请刷新')
    if (changed || error.value) {
      weight.value = s.weight
      heartbeat.value = s.heartbeat_ms
      history.value = []
      notice.value = ''
    } else if (s.uptime_ms > old.uptime_ms && s.ticks >= old.ticks) {
      const percent = (s.ticks - old.ticks) * 100000 / (s.hz * (s.uptime_ms - old.uptime_ms))
      history.value = [...history.value.slice(-29), Math.min(100, percent)]
    }
    if (parameter) notice.value = parameter === 'weight' ? '内核已确认权重 ' + s.weight : '内核已确认心跳 ' + s.heartbeat_ms + ' ms'
    sample.value = s
    error.value = ''
    updated.value = new Date().toLocaleTimeString()
  } catch (e) {
    notice.value = ''
    error.value = (e instanceof Error ? e.message : '连接失败') + (parameter ? ' 请刷新确认，未自动重发。' : '')
  } finally {
    clearTimeout(deadline)
    lifetime.signal.removeEventListener('abort', abort)
    loading.value = false
    schedule()
  }
}
function visibility() {
  clearTimeout(timer)
  if (!document.hidden && interval.value && !error.value) refresh()
}
onMounted(() => {
  document.addEventListener('visibilitychange', visibility)
  if (!document.hidden) refresh()
})
onBeforeUnmount(() => {
  lifetime.abort()
  clearTimeout(timer)
  document.removeEventListener('visibilitychange', visibility)
})
</script>

<template>
  <LabLivePanel
    :mode="mode"
    :sample="sample"
    :history="history"
    :error="error"
    :loading="loading"
    :notice="notice"
    :updated="updated"
    :interval="interval"
    v-model:weight="weight"
    v-model:heartbeat="heartbeat"
    @update:interval="changeInterval"
    @refresh="refresh()"
    @tune="refresh"
  />
</template>

import { onScopeDispose, ref } from 'vue'
import { apiUrl, localFetch } from '@/platform/api'

interface Receipt {
  boot_id: string
  pid: number
  exit_code: number
  output: string
}

export type P16Probe =
  | { state: 'idle' | 'running' }
  | { state: 'error'; message: string }
  | { state: 'passed' | 'unsupported' | 'failed'; receipt: Receipt }

const checks = ['auth', 'bounds', 'stale', 'timeout', 'replay', 'transfer', 'preempt', 'park', 'signal', 'ok']

function readReceipt(data: Receipt): P16Probe {
  if (!data || !/^[0-9a-f]{16}$/.test(data.boot_id) || !Number.isSafeInteger(data.pid) || data.pid <= 0 ||
      !Number.isSafeInteger(data.exit_code) || typeof data.output !== 'string') {
    throw new Error('Guest 回执字段不完整，无法确认执行结果。')
  }
  const output = data.output.trim()
  if (output === 'ACG_ERROR code=-38' && data.exit_code !== 0) return { state: 'unsupported', receipt: data }
  const [name, ...flags] = output.split(/\s+/)
  const passed = data.exit_code === 0 && name === 'ACG_RUN_PROBE' &&
    flags.length === checks.length && checks.every(key => flags.includes(`${key}=1`))
  return { state: passed ? 'passed' : 'failed', receipt: data }
}

export function useP16GuestProbe() {
  const probe = ref<P16Probe>({ state: 'idle' })
  let active: AbortController | undefined

  function reset() {
    active?.abort()
    active = undefined
    probe.value = { state: 'idle' }
  }
  onScopeDispose(reset)

  async function run() {
    if (active) return
    const request = active = new AbortController()
    probe.value = { state: 'running' }
    const timer = setTimeout(() => request.abort(), 30000)
    try {
      const response = await localFetch(apiUrl('/ai/chat/guest-lab/acg-probe'), {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}', signal: request.signal
      })
      const data = await response.json().catch(() => null)
      if (active !== request) return
      if (!response.ok) throw new Error(data?.detail?.message || `探针请求失败（HTTP ${response.status}）。`)
      probe.value = readReceipt(data)
    } catch (error) {
      if (active !== request) return
      const message = request.signal.aborted ? '等待超时，结果未知。未自动重发。'
        : error instanceof Error && !(error instanceof TypeError) ? error.message : '无法连接知弈服务，请检查本机服务和 Guest Bridge。'
      probe.value = { state: 'error', message }
    } finally {
      clearTimeout(timer)
      if (active === request) active = undefined
    }
  }
  return { probe, run, reset }
}

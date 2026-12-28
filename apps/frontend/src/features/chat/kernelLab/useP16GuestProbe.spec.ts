import { effectScope, nextTick } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useP16GuestProbe } from './useP16GuestProbe'

const { localFetchMock } = vi.hoisted(() => ({ localFetchMock: vi.fn() }))

vi.mock('@/platform/api', () => ({ apiUrl: (path: string) => path, localFetch: localFetchMock }))

function createProbe() {
  const scope = effectScope()
  const result = scope.run(() => useP16GuestProbe())!
  return { ...result, dispose: () => scope.stop() }
}

describe('P16 Guest probe', () => {
  beforeEach(() => {
    localFetchMock.mockReset()
  })
  afterEach(() => vi.useRealTimers())

  it('validates and preserves a complete real Guest receipt', async () => {
    localFetchMock.mockResolvedValue({
      ok: true,
      json: async () => ({
        boot_id: '0123456789abcdef', pid: 17, exit_code: 0,
        output: 'ACG_RUN_PROBE auth=1 bounds=1 stale=1 timeout=1 replay=1 transfer=1 preempt=1 park=1 signal=1 ok=1\n'
      })
    })
    const probe = createProbe()
    await probe.run()
    expect(probe.probe.value).toMatchObject({
      state: 'passed', receipt: { boot_id: '0123456789abcdef', pid: 17, exit_code: 0 }
    })
    expect(localFetchMock).toHaveBeenCalledWith('/ai/chat/guest-lab/acg-probe', expect.objectContaining({
      method: 'POST', body: '{}'
    }))
    probe.dispose()
  })

  it.each([
    { receipt: { boot_id: 'not-a-boot-id', pid: 17, exit_code: 0, output: 'ACG_RUN_PROBE ok=1' }, state: 'error' },
    { receipt: { boot_id: '0123456789abcdef', pid: -1, exit_code: 0, output: 'ACG_RUN_PROBE ok=1' }, state: 'error' },
    { receipt: { boot_id: '0123456789abcdef', pid: 17, exit_code: 1, output: 'ACG_RUN_PROBE ok=1' }, state: 'failed' }
  ])('rejects invalid or unsuccessful receipt evidence', async ({ receipt, state }) => {
    localFetchMock.mockResolvedValue({ ok: true, json: async () => receipt })
    const probe = createProbe()
    await probe.run()
    expect(probe.probe.value.state).toBe(state)
    probe.dispose()
  })

  it('reports an unsupported kernel distinctly', async () => {
    localFetchMock.mockResolvedValue({
      ok: true, json: async () => ({
        boot_id: '0123456789abcdef', pid: 17, exit_code: 1, output: 'ACG_ERROR code=-38'
      })
    })
    const probe = createProbe()
    await probe.run()
    expect(probe.probe.value.state).toBe('unsupported')
    probe.dispose()
  })

  it('clears an in-flight request when the workspace scope closes', async () => {
    let signal: AbortSignal | undefined
    localFetchMock.mockImplementation((_url: string, init: RequestInit) => {
      signal = init.signal!
      return new Promise(() => {})
    })
    const probe = createProbe()
    void probe.run()
    await nextTick()
    expect(probe.probe.value.state).toBe('running')
    probe.dispose()
    expect(signal?.aborted).toBe(true)
  })

  it('does not issue a second command while a probe result is unresolved', async () => {
    localFetchMock.mockImplementation(() => new Promise(() => {}))
    const probe = createProbe()
    void probe.run()
    void probe.run()
    expect(localFetchMock).toHaveBeenCalledTimes(1)
    probe.dispose()
  })
})

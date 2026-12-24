import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, KeepAlive, nextTick, ref } from 'vue'
import LocalTerminal from './LocalTerminal.vue'
import { terminalActiveId, terminalVisible } from '@/composables/useDesktopTerminal'
import type { TerminalSession } from '@/platform/electron/bridge'

const emulator = vi.hoisted(() => ({ input: null as ((data: string) => void) | null,
  open: vi.fn(), write: vi.fn((_data: string, done?: () => void) => done?.()), dispose: vi.fn(), focus: vi.fn() }))
vi.mock('@xterm/xterm', () => ({ Terminal: class {
  cols = 100; rows = 20
  resize(cols: number, rows: number) { this.cols = cols; this.rows = rows }
  loadAddon() {} open = emulator.open; clear() {} attachCustomKeyEventHandler() {}
  focus = emulator.focus; write = emulator.write; dispose = emulator.dispose
  onData(callback: (data: string) => void) { emulator.input = callback }
} }))
vi.mock('@xterm/addon-fit', () => ({ FitAddon: class { fit() {} } }))
const sample = (id: string, state: 'running' | 'exited' = 'running'): TerminalSession => ({ id, profileId: 'pwsh', profileName: 'PowerShell 7',
  cwd: 'C:\\chosen-project', pid: 42, state, exitCode: state === 'exited' ? 0 : null, cols: 100, rows: 24, createdAt: 'now' })

describe('LocalTerminal', () => {
  let wrapper: ReturnType<typeof mount> | undefined
  let stored: TerminalSession[]
  let api: { profiles: ReturnType<typeof vi.fn>; list: ReturnType<typeof vi.fn>; create: ReturnType<typeof vi.fn>;
    read: ReturnType<typeof vi.fn>; write: ReturnType<typeof vi.fn>; resize: ReturnType<typeof vi.fn>; close: ReturnType<typeof vi.fn> }
  beforeEach(() => {
    vi.clearAllMocks(); emulator.input = null
    terminalVisible.value = false; terminalActiveId.value = null; stored = []
    api = {
      profiles: vi.fn(async () => ({ profiles: [{ id: 'pwsh', name: 'PowerShell 7' }, { id: 'cmd', name: 'Command Prompt' }] })),
      list: vi.fn(async () => ({ sessions: [...stored] })),
      create: vi.fn(async () => { const session = sample(`session-${stored.length + 1}`); stored.push(session); return session }),
      read: vi.fn(async (id: string) => ({ session: stored.find(session => session.id === id)!, cursor: 1,
        truncated: false, chunks: [{ sequence: 1, data: 'PS C:\\chosen-project> ' }] })),
      write: vi.fn(async () => ({})), resize: vi.fn(async () => ({})),
      close: vi.fn(async (id: string) => { stored = stored.filter(session => session.id !== id); return {} })
    }
    Object.assign(window, { kinlinDesktop: { terminal: api } })
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({ workspaceRoot: 'C:/chosen-project' }) })))
  })
  afterEach(() => {
    wrapper?.unmount(); wrapper = undefined
    vi.unstubAllGlobals(); delete window.kinlinDesktop
  })

  async function open(props: { active?: boolean } = { active: true }) {
    wrapper = mount(LocalTerminal, { props })
    await flushPromises(); await nextTick(); await flushPromises()
  }

  it('takes the Shell over from the bottom dock, starts it in the selected workspace and forwards input', async () => {
    terminalVisible.value = true
    await open()
    // One PTY has one size, so the bottom dock yields while this surface renders.
    expect(terminalVisible.value).toBe(false)
    expect(api.create).toHaveBeenCalledWith({ profileId: 'pwsh', cwd: 'C:/chosen-project', cols: 100, rows: 24 })
    expect(emulator.write).toHaveBeenCalledWith('PS C:\\chosen-project> ', expect.any(Function))
    expect(wrapper!.get('[role="status"]').text()).toBe('本机终端')
    expect(wrapper!.get('.local-terminal__cwd').text()).toBe('C:\\chosen-project')
    emulator.input?.('npm test\r'); emulator.input?.('\x03')
    await flushPromises()
    expect(api.write.mock.calls).toEqual([['session-1', 'npm test\r'], ['session-1', '\x03']])
  })

  it('starts the shell at the measured grid instead of resizing after the first prompt', async () => {
    const width = vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(800)
    const height = vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockReturnValue(400)
    try {
      await open()
      expect(api.create).toHaveBeenCalledWith(expect.objectContaining({ cols: 100, rows: 20 }))
    } finally {
      width.mockRestore()
      height.mockRestore()
    }
  })

  it('keeps the Shell session when the conversation view is deactivated and resumed', async () => {
    wrapper = mount(defineComponent({
      setup() { return { shown: ref(true) } },
      render() { return h(KeepAlive, null, [this.shown ? h(LocalTerminal, { active: true }) : null]) }
    }))
    const shown = () => wrapper!.vm.$.setupState as { shown: boolean }
    await flushPromises(); await nextTick(); await flushPromises()
    expect(emulator.open).toHaveBeenCalledTimes(1)

    shown().shown = false
    await nextTick(); await flushPromises()
    // The subtree leaves the document under keep-alive; the surface stops rendering but the Shell stays alive.
    expect(emulator.dispose).toHaveBeenCalled()
    expect(api.close).not.toHaveBeenCalled()

    shown().shown = true
    await nextTick(); await flushPromises(); await nextTick(); await flushPromises()
    expect(api.create).toHaveBeenCalledTimes(1)
    expect(terminalActiveId.value).toBe('session-1')
    expect(emulator.open).toHaveBeenCalledTimes(2)
  })

  it('leaves the tab inactive without touching the terminal service', async () => {
    await open({ active: false })
    expect(api.profiles).not.toHaveBeenCalled()
    expect(api.create).not.toHaveBeenCalled()
    await wrapper!.setProps({ active: true })
    await flushPromises(); await nextTick(); await flushPromises()
    expect(api.create).toHaveBeenCalledTimes(1)
  })

  it('yields while the bottom dock shows the session and takes it back on request', async () => {
    await open()
    terminalVisible.value = true
    await flushPromises()
    expect(wrapper!.get('.local-terminal__empty').text()).toContain('终端正在底部面板显示')
    expect(emulator.dispose).toHaveBeenCalled()

    await wrapper!.get('.local-terminal__empty button').trigger('click')
    await flushPromises(); await nextTick(); await flushPromises()
    expect(terminalVisible.value).toBe(false)
    expect(wrapper!.find('.local-terminal__empty').exists()).toBe(false)
    expect(api.create).toHaveBeenCalledTimes(1)
    expect(emulator.open).toHaveBeenCalledTimes(2)
  })

  it('lists every session of the registry and closes only the requested one', async () => {
    await open()
    await wrapper!.get('[aria-label="新建终端"]').trigger('click')
    await flushPromises(); await nextTick(); await flushPromises()
    expect(wrapper!.findAll('[role="tab"]').map(tab => tab.text())).toEqual(['PowerShell 7', 'PowerShell 7'])
    await wrapper!.get('[aria-label="关闭当前终端"]').trigger('click')
    await flushPromises(); await nextTick(); await flushPromises()
    expect(api.close).toHaveBeenCalledWith('session-2')
    expect(terminalActiveId.value).toBe('session-1')
    expect(wrapper!.findAll('[role="tab"]')).toHaveLength(0)
  })

  it('shows transport errors with a retry and an exited session as it is', async () => {
    api.profiles.mockRejectedValueOnce(new Error('Host unavailable'))
    await open()
    expect(wrapper!.get('[role="alert"]').text()).toContain('Host unavailable')
    expect(api.create).not.toHaveBeenCalled()

    api.read.mockResolvedValue({ session: sample('session-1', 'exited'), cursor: 1, truncated: false, chunks: [] })
    stored = [sample('session-1', 'exited')]
    await wrapper!.get('[role="alert"] button').trigger('click')
    await flushPromises(); await nextTick(); await flushPromises()
    expect(wrapper!.find('[role="alert"]').exists()).toBe(false)
    expect(wrapper!.get('[role="status"]').text()).toBe('已退出 · 0')
    expect(api.create).not.toHaveBeenCalled()
  })

  it('states that the terminal is desktop-only outside the desktop shell', async () => {
    delete window.kinlinDesktop
    await open()
    expect(wrapper!.get('.local-terminal__empty').text()).toContain('终端仅在桌面应用中可用')
    expect(wrapper!.get('[role="status"]').text()).toBe('终端不可用')
    expect(wrapper!.find('[role="alert"]').exists()).toBe(false)
    expect(api.create).not.toHaveBeenCalled()

    // 宿主后来才提供桥时，重新进入面板要按新的状态显示，而不是停在第一次的结论上。
    Object.assign(window, { kinlinDesktop: { terminal: api } })
    await wrapper!.setProps({ active: false })
    await wrapper!.setProps({ active: true })
    await flushPromises(); await nextTick(); await flushPromises()
    expect(wrapper!.find('.local-terminal__empty').exists()).toBe(false)
    expect(wrapper!.get('[role="status"]').text()).toBe('本机终端')
    expect(api.create).toHaveBeenCalledTimes(1)
  })
})

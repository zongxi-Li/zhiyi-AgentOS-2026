import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import GuestFileExplorer from './GuestFileExplorer.vue'

const jsonResponse = (body: unknown, status = 200) => ({
  ok: status >= 200 && status < 300,
  status,
  json: async () => body
}) as Response

describe('GuestFileExplorer', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('lists both Guest file kinds and opens same-name entries independently', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input)
      if (url.endsWith('/guest-workspace/files')) return jsonResponse({
        entries: [{ key: 'agent/1', path: 'hello_doc.txt', fileId: 1 },
          { key: 'root/hello_doc.txt', path: 'hello_doc.txt' }],
        next_cursor: null, warnings: [],
      })
      if (url.includes('/guest-workspace/file?key=agent%2F1&offset=0')) return jsonResponse({
        content_b64: 'aGVsbG93b3Jk', next_offset: 9, eof: true,
      })
      if (url.includes('/guest-workspace/file?key=root%2Fhello_doc.txt&offset=0')) return jsonResponse({
        content: 'root text', next_offset: 9, eof: true,
      })
      throw new Error(`Unexpected request: ${url}`)
    })
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(GuestFileExplorer)
    await flushPromises()
    const files = wrapper.findAll('.guest-files__file')
    expect(files.map(file => file.text())).toEqual(['hello_doc.txt · #1', 'hello_doc.txt · /'])
    expect(wrapper.get('.guest-files__line-text').text()).toBe('helloword')
    await files[1]!.trigger('click')
    await flushPromises()
    expect(wrapper.get('.guest-files__line-text').text()).toBe('root text')
    expect(wrapper.findAll('[role="tab"]')).toHaveLength(2)
    wrapper.unmount()
  })

  it('opens a Guest file into a numbered, read-only preview tab', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input)
      if (url.endsWith('/guest-workspace/files')) return jsonResponse({ entries: [{ key: 'root/patrol.txt', path: 'patrol.txt' }], next_cursor: null, warnings: [] })
      if (url.includes('/guest-workspace/file?')) return jsonResponse({ path: 'patrol.txt', offset: 0, next_offset: 18, eof: true, content: 'patrol complete\nall systems ready' })
      throw new Error(`Unexpected request: ${url}`)
    })
    vi.stubGlobal('fetch', fetchMock)

    const wrapper = mount(GuestFileExplorer)
    await flushPromises()
    expect(wrapper.get('.guest-files__connection').text()).toBe('已连接')
    expect(wrapper.get('.guest-files__tabs').text()).toContain('patrol.txt')
    await wrapper.get('.guest-files__file').trigger('click')
    await flushPromises()

    expect(fetchMock).toHaveBeenCalledTimes(2)
    expect(wrapper.get('.guest-files__tabs').text()).toContain('patrol.txt')
    expect(wrapper.findAll('.guest-files__line-number').map(line => line.text())).toEqual(['1', '2'])
    expect(wrapper.text()).toContain('all systems ready')

    await wrapper.get('[aria-label="关闭 patrol.txt"]').trigger('click')
    expect(wrapper.find('.guest-files__tabs').exists()).toBe(false)
    expect(wrapper.get('.guest-files__empty-preview').text()).toContain('选择文件以预览')
    wrapper.unmount()
  })

  it('keeps file contents in the Guest and reports bridge failures without falling back', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse({
      detail: { code: 'KERNEL_UNAVAILABLE', message: 'Guest is offline' }
    }, 503)))

    const wrapper = mount(GuestFileExplorer)
    await flushPromises()

    expect(wrapper.get('[role="alert"]').text()).toContain('Guest is offline')
    expect(wrapper.get('.guest-files__connection').text()).toBe('未连接')
    expect(wrapper.text()).not.toContain('本机')
    wrapper.unmount()
  })

  it('shows an unsupported preview without text controls for a binary Guest file', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      if (String(input).endsWith('/guest-workspace/files')) {
        return jsonResponse({ entries: [{ key: 'root/until_timeout', path: 'until_timeout' }], next_cursor: null, warnings: [] })
      }
      return jsonResponse({ detail: { code: 'FILE_BINARY', message: 'Guest 文件不是 UTF-8 文本' } }, 415)
    })
    vi.stubGlobal('fetch', fetchMock)

    const wrapper = mount(GuestFileExplorer)
    await flushPromises()
    const preview = wrapper.get('.guest-files__document')
    expect(preview.get('[role="status"]').text()).toBe('此文件无法作为 UTF-8 文本预览')
    expect(preview.find('[role="alert"]').exists()).toBe(false)
    expect(preview.find('.guest-files__document-meta').exists()).toBe(false)
    expect(preview.findAll('button')).toHaveLength(0)
    expect(fetchMock).toHaveBeenCalledTimes(2)
    wrapper.unmount()
  })

  it('can retry a temporary Guest file read failure', async () => {
    vi.stubGlobal('fetch', vi.fn()
      .mockResolvedValueOnce(jsonResponse({ entries: [{ key: 'root/patrol.txt', path: 'patrol.txt' }], next_cursor: null, warnings: [] }))
      .mockResolvedValueOnce(jsonResponse({ detail: { code: 'KERNEL_UNAVAILABLE', message: 'Guest 读取超时' } }, 503))
      .mockResolvedValueOnce(jsonResponse({ content: 'patrol complete', next_offset: 15, eof: true })))

    const wrapper = mount(GuestFileExplorer)
    await flushPromises()

    const alert = wrapper.get('.guest-files__document [role="alert"]')
    expect(alert.text()).toContain('Guest 读取超时')
    expect(alert.get('button').text()).toBe('重试')
    await alert.get('button').trigger('click')
    await flushPromises()

    expect(wrapper.get('.guest-files__line-text').text()).toBe('patrol complete')
    wrapper.unmount()
  })

  it('continues the same Guest file from the returned byte offset', async () => {
    const requests: string[] = []
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input)
      requests.push(url)
      if (url.endsWith('/guest-workspace/files')) return jsonResponse({ entries: [{ key: 'agent/2', path: 'large.txt', fileId: 2 }], next_cursor: null, warnings: [] })
      if (url.endsWith('/guest-file-watch')) return jsonResponse({ state: 'idle' })
      return url.includes('offset=0')
        ? jsonResponse({ content: 'first', next_offset: 5, eof: false })
        : jsonResponse({ content: '\nsecond', next_offset: 12, eof: true })
    }))

    const wrapper = mount(GuestFileExplorer)
    await flushPromises()
    await wrapper.get('.guest-files__file').trigger('click')
    await flushPromises()
    await wrapper.get('.guest-files__read-more').trigger('click')
    await flushPromises()

    expect(requests.some(url => url.includes('offset=5'))).toBe(true)
    expect(wrapper.text()).toContain('first')
    expect(wrapper.text()).toContain('second')
    expect(wrapper.text()).toContain('Guest 文件读取完成')
    wrapper.unmount()
  })
})

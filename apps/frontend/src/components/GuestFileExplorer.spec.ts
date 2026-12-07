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

  it('lists protected Agent files by default and reads their content by file ID', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input)
      if (url.includes('/guest-agent-files')) return jsonResponse({
        entries: [{ name: 'hello_doc.txt', file_id: 1 }], next_offset: 0, has_more: false,
      })
      if (url.includes('/guest-agent-file?file_id=1&offset=0')) return jsonResponse({
        content_b64: 'aGVsbG93b3Jk', next_offset: 9, eof: true,
      })
      throw new Error(`Unexpected request: ${url}`)
    })
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(GuestFileExplorer)
    await flushPromises()
    expect(wrapper.get('.guest-files__file').text()).toBe('hello_doc.txt')
    expect(wrapper.get('.guest-files__line-text').text()).toBe('helloword')
    wrapper.unmount()
  })

  it('opens a Guest file into a numbered, read-only preview tab', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input)
      if (url.includes('/guest-agent-files')) return jsonResponse({ entries: [], next_offset: 0, has_more: false })
      if (url.includes('/guest-files')) return jsonResponse({ entries: [{ name: 'patrol.txt', type: 'file' }], next_offset: 1, has_more: false })
      if (url.includes('/guest-file')) return jsonResponse({ path: 'patrol.txt', offset: 0, next_offset: 18, eof: true, content: 'patrol complete\nall systems ready' })
      throw new Error(`Unexpected request: ${url}`)
    })
    vi.stubGlobal('fetch', fetchMock)

    const wrapper = mount(GuestFileExplorer)
    await flushPromises()
    fetchMock.mockClear()
    await wrapper.get('.guest-files__sources button:last-child').trigger('click')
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
      if (String(input).includes('/guest-agent-files')) return jsonResponse({ entries: [], next_offset: 0, has_more: false })
      if (String(input).includes('/guest-files')) {
        return jsonResponse({ entries: [{ name: 'until_timeout', type: 'file' }], next_offset: 1, has_more: false })
      }
      return jsonResponse({ detail: { code: 'FILE_BINARY', message: 'Guest 文件不是 UTF-8 文本' } }, 415)
    })
    vi.stubGlobal('fetch', fetchMock)

    const wrapper = mount(GuestFileExplorer)
    await flushPromises()
    fetchMock.mockClear()
    await wrapper.get('.guest-files__sources button:last-child').trigger('click')
    await flushPromises()
    await wrapper.get('.guest-files__file').trigger('click')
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
      .mockResolvedValueOnce(jsonResponse({ entries: [{ name: 'patrol.txt', type: 'file' }], next_offset: 1, has_more: false }))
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
      if (url.includes('/guest-agent-files')) return jsonResponse({ entries: [{ name: 'large.txt', file_id: 2 }], next_offset: 0, has_more: false })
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

import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import LocalFileExplorer from './LocalFileExplorer.vue'
import { classifyWorkspaceFailure, parentWorkspacePath, sortWorkspaceEntries } from '@/features/chat/localWorkspace'

const jsonResponse = (body: unknown, status = 200) => ({
  ok: status >= 200 && status < 300,
  status,
  json: async () => body
}) as Response

const BASE = '/api/agentos/v2/workspaces/current'
const ROOT = 'C:\\work\\blog'
type Entry = [name: string, type: 'file' | 'directory']

const listing = (path: string, entries: Entry[]) => jsonResponse({
  workspaceRoot: ROOT, path,
  entries: entries.map(([name, type]) => ({ name, type, path: path === '.' ? name : `${path}/${name}` })),
})
const requestedPath = (input: RequestInfo | URL) => new URL(String(input), 'http://test').searchParams.get('path')
const names = (wrapper: ReturnType<typeof mount>) => wrapper.findAll('.local-files__file').map(file => file.text())
const crumbs = (wrapper: ReturnType<typeof mount>) => wrapper.findAll('.local-files__crumb').map(crumb => crumb.text())

describe('LocalFileExplorer', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('lists the selected workspace with folders first and walks its directories', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input)
      if (url.startsWith(`${BASE}/files`)) {
        const path = requestedPath(input)
        if (path === '.') return listing('.', [['zeta.md', 'file'], ['docs', 'directory'], ['10-notes.md', 'file'], ['2-readme.md', 'file']])
        if (path === 'docs') return listing('docs', [['guide.md', 'file'], ['images', 'directory']])
      }
      throw new Error(`Unexpected request: ${url}`)
    })
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(LocalFileExplorer)
    await flushPromises()

    expect(wrapper.get('.local-files__connection').text()).toBe('已连接')
    expect(names(wrapper)).toEqual(['docs', '2-readme.md', '10-notes.md', 'zeta.md'])
    expect(crumbs(wrapper)).toEqual(['blog'])
    expect(wrapper.get('.local-files__crumb').attributes('title')).toBe(ROOT)
    expect(wrapper.get('.local-files__up').attributes('disabled')).toBeDefined()

    await wrapper.findAll('.local-files__file').find(file => file.text() === 'docs')!.trigger('click')
    await flushPromises()
    expect(names(wrapper)).toEqual(['images', 'guide.md'])
    expect(crumbs(wrapper)).toEqual(['blog', 'docs'])
    expect(wrapper.find('.local-files__up').attributes('disabled')).toBeUndefined()

    await wrapper.get('.local-files__up').trigger('click')
    await flushPromises()
    expect(crumbs(wrapper)).toEqual(['blog'])
    expect(fetchMock.mock.calls.map(([input]) => requestedPath(input))).toEqual(['.', 'docs', '.'])
    wrapper.unmount()
  })

  it('filters the current directory by name and clears with the filter', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => listing('.', [['README.md', 'file'], ['draft.md', 'file'], ['src', 'directory']])))
    const wrapper = mount(LocalFileExplorer)
    await flushPromises()
    await wrapper.get('input[type="search"]').setValue('read')
    expect(names(wrapper)).toEqual(['README.md'])
    await wrapper.get('[aria-label="清除筛选"]').trigger('click')
    expect(names(wrapper)).toEqual(['src', 'draft.md', 'README.md'])
    wrapper.unmount()
  })

  it('opens files into numbered, read-only tabs and closes them', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input)
      if (url.startsWith(`${BASE}/files`)) return listing('.', [['notes.txt', 'file']])
      if (url.startsWith(`${BASE}/file?path=notes.txt`)) {
        return jsonResponse({ workspaceRoot: ROOT, path: 'notes.txt', content: 'first\r\nsecond\r\n', version: 'version-1' })
      }
      throw new Error(`Unexpected request: ${url}`)
    })
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(LocalFileExplorer)
    await flushPromises()
    expect(wrapper.get('.local-files__empty-preview').text()).toContain('选择文件以预览')

    await wrapper.get('.local-files__file').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('[role="tab"]').map(tab => tab.text())).toEqual(['notes.txt'])
    expect(wrapper.findAll('.local-files__line-number').map(line => line.text())).toEqual(['1', '2', '3'])
    expect(wrapper.findAll('.local-files__line-text').map(line => line.text())).toEqual(['first', 'second', ''])
    expect(wrapper.text()).toContain('3 行')
    // Version tokens belong to the editable Workbench chain; the preview never shows or sends them.
    expect(wrapper.text()).not.toContain('version-1')

    await wrapper.get('[aria-label="关闭 notes.txt"]').trigger('click')
    expect(wrapper.find('.local-files__tabs').exists()).toBe(false)
    expect(wrapper.get('.local-files__empty-preview').text()).toContain('选择文件以预览')
    wrapper.unmount()
  })

  it('renders extracted, image, re-encoded and unsupported previews by their payload kind', async () => {
    const files: Record<string, unknown> = {
      'paper.docx': { kind: 'extracted', content: '## 第 1 页\nTitle', format: 'docx', version: null },
      'logo.png': { kind: 'image', content: 'data:image/png;base64,AAAA', mime: 'image/png', version: null },
      'legacy.txt': { content: '中文', encoding: 'gb18030', version: 'v2' },
      'tool.zip': { kind: 'unsupported', content: '', format: 'zip', reason: 'ZIP 压缩包（ZIP，2048 字节）暂不支持预览', version: null },
    }
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input)
      if (url.startsWith(`${BASE}/files`)) return listing('.', [['paper.docx', 'file'], ['logo.png', 'file'], ['legacy.txt', 'file'], ['tool.zip', 'file']])
      return jsonResponse({ workspaceRoot: ROOT, path: requestedPath(input), ...files[requestedPath(input) as string] })
    }))
    const wrapper = mount(LocalFileExplorer)
    await flushPromises()
    const open = async (name: string) => {
      await wrapper.findAll('.local-files__file').find(file => file.text() === name)!.trigger('click')
      await flushPromises()
    }

    await open('paper.docx')
    expect(wrapper.findAll('.local-files__document-meta').map(meta => meta.text())).toEqual(['提取文本 · docx', '2 行'])
    expect(wrapper.get('.local-files__line-text').text()).toBe('## 第 1 页')

    await open('logo.png')
    expect(wrapper.get('img').attributes('src')).toBe('data:image/png;base64,AAAA')
    expect(wrapper.find('.local-files__line').exists()).toBe(false)
    expect(wrapper.get('.local-files__document-meta').text()).toBe('image/png')

    await open('legacy.txt')
    expect(wrapper.get('.local-files__document-meta').text()).toBe('gb18030')

    await open('tool.zip')
    expect(wrapper.get('.local-files__message').text()).toContain('ZIP 压缩包（ZIP，2048 字节）暂不支持预览')
    expect(wrapper.find('[aria-label="复制文件内容"]').exists()).toBe(false)
    expect(wrapper.findAll('[role="tab"]')).toHaveLength(4)
    wrapper.unmount()
  })

  it('reports an untrusted workspace, an unloaded service and a vanished file without inventing content', async () => {
    let reply = jsonResponse({ detail: 'Select a directory before browsing workspace files' }, 409)
    vi.stubGlobal('fetch', vi.fn(async () => reply))
    const wrapper = mount(LocalFileExplorer)
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('尚未信任工作区')
    expect(wrapper.get('.local-files__connection').text()).toBe('未信任')
    expect(wrapper.find('.local-files__file').exists()).toBe(false)

    reply = jsonResponse({ detail: 'Not Found' }, 404)
    await wrapper.get('[role="alert"] button').trigger('click')
    await flushPromises()
    expect(wrapper.get('.local-files__connection').text()).toBe('服务待更新')
    expect(wrapper.get('[role="alert"]').text()).toContain('当前服务尚未加载此接口')

    reply = listing('.', [['gone.txt', 'file']])
    await wrapper.get('[role="alert"] button').trigger('click')
    await flushPromises()
    reply = jsonResponse({ detail: 'workspace path not found' }, 404)
    await wrapper.get('.local-files__file').trigger('click')
    await flushPromises()
    expect(wrapper.get('.local-files__preview-error').text()).toContain('目录或文件已不存在')
    expect(wrapper.find('.local-files__line').exists()).toBe(false)
    wrapper.unmount()
  })

  it('re-reads after a turn finishes and drops everything when the trusted directory changes', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input)
      if (url.startsWith(`${BASE}/files`)) return listing('.', [['notes.txt', 'file']])
      return jsonResponse({ workspaceRoot: ROOT, path: 'notes.txt', content: 'before', version: 'v1' })
    })
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(LocalFileExplorer, { props: { streaming: true } })
    await flushPromises()
    await wrapper.get('.local-files__file').trigger('click')
    await flushPromises()
    expect(wrapper.get('.local-files__line-text').text()).toBe('before')
    const before = fetchMock.mock.calls.length

    await wrapper.setProps({ streaming: false })
    await flushPromises()
    expect(fetchMock.mock.calls.length).toBe(before + 2)

    window.dispatchEvent(new Event('workspace-authorization-changed'))
    await flushPromises()
    expect(wrapper.find('.local-files__tabs').exists()).toBe(false)
    expect(wrapper.get('.local-files__empty-preview').text()).toContain('选择文件以预览')
    expect(requestedPath(fetchMock.mock.calls[fetchMock.mock.calls.length - 1]![0])).toBe('.')
    wrapper.unmount()
  })

  it('renders a long file one page of lines at a time', async () => {
    const content = Array.from({ length: 3005 }, (_, index) => `line ${index + 1}`).join('\n')
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => String(input).startsWith(`${BASE}/files`)
      ? listing('.', [['big.log', 'file']])
      : jsonResponse({ workspaceRoot: ROOT, path: 'big.log', content, version: 'v1' })))
    const wrapper = mount(LocalFileExplorer)
    await flushPromises()
    await wrapper.get('.local-files__file').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.local-files__line')).toHaveLength(3000)
    expect(wrapper.get('.local-files__read-more').text()).toBe('显示更多行（还有 5 行）')
    await wrapper.get('.local-files__read-more').trigger('click')
    expect(wrapper.findAll('.local-files__line')).toHaveLength(3005)
    expect(wrapper.get('.local-files__eof').text()).toBe('工作区文件读取完成')
    wrapper.unmount()
  })

  it('keeps path helpers pure and failure classes distinct', () => {
    const sorted = sortWorkspaceEntries([{ name: 'b.md', type: 'file' }, { name: '10', type: 'directory' },
      { name: 'a.md', type: 'file' }, { name: '2', type: 'directory' }])
    expect(sorted.map(entry => entry.name)).toEqual(['2', '10', 'a.md', 'b.md'])
    expect([parentWorkspacePath('a/b/c'), parentWorkspacePath('a'), parentWorkspacePath('.')]).toEqual(['a/b', '.', '.'])
    expect(classifyWorkspaceFailure(409, {})).toBe('untrusted')
    expect(classifyWorkspaceFailure(404, { detail: 'Not Found' })).toBe('outdated')
    expect(classifyWorkspaceFailure(404, { detail: 'workspace path not found' })).toBe('missing')
    expect(classifyWorkspaceFailure(415, { detail: 'Only text files can be previewed' })).toBe('unsupported')
    expect(classifyWorkspaceFailure(403, { detail: 'workspace access denied' })).toBe('denied')
    expect(classifyWorkspaceFailure(503, { code: 'AGENTOS_UPSTREAM_UNAVAILABLE', message: 'AgentOS service request failed.' })).toBe('offline')
  })
})

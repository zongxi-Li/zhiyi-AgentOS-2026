import { flushPromises } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, expect, it, vi } from 'vitest'
import { scheduleDesktopPreload } from './preload'

const workspace = vi.hoisted(() => ({ load: vi.fn(), setup: vi.fn() }))
vi.mock('@/views/MissionWorkspaceView.vue', () => {
  workspace.load()
  return { default: { setup: workspace.setup } }
})

function fixture() {
  const callbacks = new Map<number, () => void>()
  let id = 0
  vi.stubGlobal('requestIdleCallback', (fn: () => void) => {
    callbacks.set(++id, fn)
    return id
  })
  vi.stubGlobal('cancelIdleCallback', (key: number) => callbacks.delete(key))
  const list = vi.fn(async () => ({ template: '<main />' }))
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/chat', component: { template: '<main />' } },
      { path: '/agentos/acg', component: list }
    ]
  })
  return { router, list, callbacks }
}

afterEach(() => vi.unstubAllGlobals())

it('cancels pending work when the desktop shell closes', async () => {
  const { router, callbacks, list } = fixture()
  await router.push('/chat')
  const cancel = scheduleDesktopPreload(router)
  await flushPromises()
  expect(callbacks.size).toBe(1)
  cancel?.()
  expect(callbacks.size).toBe(0)
  expect(list).not.toHaveBeenCalled()
})

it('loads the opposite surface first and fetches workspace code on a separate idle turn', async () => {
  const { router, callbacks, list } = fixture()
  scheduleDesktopPreload(router)
  expect(callbacks.size).toBe(0)
  await router.push('/chat')
  await flushPromises()
  expect(list).not.toHaveBeenCalled()
  await callbacks.get(1)!()
  expect(list).toHaveBeenCalledOnce()
  expect(workspace.load).not.toHaveBeenCalled()
  callbacks.get(2)!()
  await vi.dynamicImportSettled()
  expect(workspace.load).toHaveBeenCalledOnce()
  expect(workspace.setup).not.toHaveBeenCalled()
  expect(router.currentRoute.value.path).toBe('/chat')
})

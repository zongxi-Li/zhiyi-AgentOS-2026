import { mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import { createNativeWorkbenchRegistry } from './composition'

const loads = vi.hoisted(() => ({ mission: vi.fn(), git: vi.fn(), audit: vi.fn() }))
vi.mock('@/components/workspace/MissionEditor.vue', () => {
  loads.mission()
  return { __esModule: true, default: { props: ['title'], template: '<p>{{ title }}</p>' } }
})
vi.mock('@/components/workbench/WorkspaceGitView.vue', () => {
  loads.git()
  return { default: { template: '<div />' } }
})
vi.mock('./contributions/runtime/RuntimeAuditSidebarView.vue', () => {
  loads.audit()
  return { default: { template: '<div />' } }
})

it('registers workspace tools without importing their views and loads only the selected editor', async () => {
  const registry = createNativeWorkbenchRegistry()
  const editor = registry.getEditors().find(item => item.id === 'project.mission-editor')!
  expect(loads.mission).not.toHaveBeenCalled()
  const wrapper = mount({ components: { Editor: editor.component }, template: '<Editor title="mission.md" />' })
  await vi.dynamicImportSettled()
  expect(wrapper.text()).toBe('mission.md')
  expect(loads.mission).toHaveBeenCalledOnce()
  expect(loads.git).not.toHaveBeenCalled()
  expect(loads.audit).not.toHaveBeenCalled()
  wrapper.unmount()
})

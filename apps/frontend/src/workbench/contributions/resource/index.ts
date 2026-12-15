import { lazyWorkbenchComponent } from '@/workbench/lazyComponent'
import type { WorkbenchContribution } from '@/workbench/types'

const NodeResourceInspector = lazyWorkbenchComponent('NodeResourceInspector', () => import('./NodeResourceInspector.vue'))
const RunResourceInspector = lazyWorkbenchComponent('RunResourceInspector', () => import('./RunResourceInspector.vue'))
const ResourceSidebarView = lazyWorkbenchComponent('ResourceSidebarView', () => import('./ResourceSidebarView.vue'))

export const resourceContribution: WorkbenchContribution = {
  id: 'resource',
  inspectorSections: [
    {
      id: 'resource.node',
      title: 'Resource',
      order: 200,
      component: NodeResourceInspector,
      when: context => Boolean(context.graphNode)
    },
    {
      id: 'resource.run',
      title: 'Resource',
      order: 200,
      component: RunResourceInspector,
      when: context => context.entry?.kind === 'run'
    }
  ],
  secondarySidebarViews: [
    {
      id: 'resource.view',
      title: '资源',
      order: 200,
      component: ResourceSidebarView,
      when: () => true
    }
  ]
}

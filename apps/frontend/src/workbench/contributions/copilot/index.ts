import { lazyWorkbenchComponent } from '@/workbench/lazyComponent'
import type { WorkbenchContribution } from '@/workbench/types'

const AcgCopilotPanel = lazyWorkbenchComponent('AcgCopilotPanel', () => import('@/components/workbench/AcgCopilotPanel.vue'))

export const copilotContribution: WorkbenchContribution = {
  id: 'acg-copilot',
  auxiliaryViews: [
    {
      id: 'acg-copilot.sidebar',
      title: 'ACG Copilot',
      order: 100,
      iconImage: '/logo.svg',
      component: AcgCopilotPanel,
      when: () => true
    }
  ]
}

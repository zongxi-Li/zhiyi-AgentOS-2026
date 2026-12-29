import { projectRunLifecycle } from '@/features/workspace/runLifecycle'
import { computed, type DeepReadonly, type Ref } from 'vue'
import type { AcgDeliverable, AcgFinalArtifact, AcgView, WorkflowRun } from '@/services/api/agentos'
import type { WorkflowProgress } from '@/services/api/workflow'
import { resolveAcgTaskTitle } from '@/utils/acgTaskTitle'

interface UseChatWorkflowPresentationOptions {
  activeWorkflowRun: Ref<WorkflowRun | null>
  activeAcgView: Ref<AcgView | null>
  activeWorkflowRunId: Ref<string>
  progress: { readonly value: DeepReadonly<WorkflowProgress> | null }
  expectedMissionId?: Ref<string>
}

export function useChatWorkflowPresentation({
  activeWorkflowRun,
  activeAcgView,
  activeWorkflowRunId,
  progress,
  expectedMissionId
}: UseChatWorkflowPresentationOptions) {
  const activeAcgAuditEvents = computed(() => {
    const events = [
      ...(activeAcgView.value?.recoveryTrace || []),
      ...(activeAcgView.value?.scheduleTrace || []),
      ...(activeAcgView.value?.contractViolations || [])
    ]
    const seen = new Set<string>()
    return events.filter((event, index) => {
      const key = event.eventId || `${event.eventType}:${event.createdAt || index}`
      if (seen.has(key)) return false
      seen.add(key)
      return true
    })
  })
  const historyText = (value: unknown): string => typeof value === 'string' ? value.trim() : ''
  const workflowHistoryInput = computed(() => {
    return historyText(activeWorkflowRun.value?.title) || '任务原文不属于运行状态，请从原会话查看。'
  })
  const workflowHistoryTitle = computed(() => {
    const run = activeWorkflowRun.value
    if (!run) return 'Agent 历史任务'
    return resolveAcgTaskTitle({
      title: workflowHistoryInput.value,
      workflowId: run.workflowId
    })
  })
  const workflowHistoryStepOutputs = computed<AcgDeliverable[]>(() => {
    const projected = activeAcgView.value?.stepOutputs?.length
      ? activeAcgView.value.stepOutputs
      : activeAcgView.value?.deliverables
    return projected || []
  })
  const workflowHistoryFinalArtifacts = computed<AcgFinalArtifact[]>(() => {
    return activeAcgView.value?.finalArtifacts || []
  })
  const workflowHistoryFinalReport = computed(() => {
    if (historyText(activeAcgView.value?.finalReport)) return activeAcgView.value?.finalReport || null
    return null
  })
  const lifecycle = computed(() => projectRunLifecycle({ missionId: expectedMissionId?.value || activeWorkflowRun.value?.missionId || '',
    runId: activeWorkflowRunId.value, run: activeWorkflowRun.value, progress: progress.value }))
  const activeWorkflowStatus = computed(() => lifecycle.value.normalizedStatus)
  const activeWorkflowStatusLabel = computed(() => lifecycle.value.statusLabel)

  return {
    activeAcgAuditEvents,
    workflowHistoryInput,
    workflowHistoryTitle,
    workflowHistoryStepOutputs,
    workflowHistoryFinalArtifacts,
    workflowHistoryFinalReport,
    lifecycle,
    activeWorkflowStatus,
    activeWorkflowStatusLabel
  }
}

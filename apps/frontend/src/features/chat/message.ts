import type { ChatWorkspaceTarget } from '@/services/api/chat'
import {
  mergeResponseTimings, restoreContextSteps, restoreTranscript, workingContext,
  type ContextStep, type ContextUsage, type ResponseTimings, type TranscriptBlock, type WorkingContext
} from '@zhiyi/shared/chat-stream'

export interface TerminalExecution {
  command: string
  cwd: string
  exitCode: number | null
  stdout: string
  stderr: string
  timedOut: boolean
  truncated: boolean
  durationMs?: number
}

export interface MonitorTrace {
  event: 'file_changed' | 'heartbeat'
  pid: number
  instance: number
  primary_pid?: number
  domain_role?: 'primary' | 'worker'
  event_source: number
  wait_ms: number
  dispatches_at_wait: number
  dispatches_at_wake: number
  wakeups: number
  file_id: number
  match_count: number
  monitor_context_sequence: number
  context?: {
    space: 'agent_context_path'
    pid: number
    instance: number
    domain_id: number
    generation: number
    sequence: number
    version: number
    timestamp_ms: number
    tool_id: number
    errno: number
  }
}

export interface ToolExecutionActivity {
  kind: 'file_read' | 'file_list' | 'file_write' | 'file_patch' | 'terminal' | string
  capabilityId?: string
  relativePath?: string
  status?: string
  summary?: string
  addedLines?: number
  removedLines?: number
  entryCount?: number
  errorCode?: string
  kernelEvidence?: Record<string, unknown>
  patrolTopology?: import('./patrolTopology').PatrolTopology
  monitorTrace?: MonitorTrace
}

export interface ChatApproval {
  approvalId: string
  toolCallId: string
  invocationId: string
  toolName: string
  capabilityId: string
  relativePath?: string
  operationSummary: string
  createdAt: string
  status: 'pending' | 'approved' | 'denied' | 'expired' | string
  sessionId: string
  operation?: string
  command?: string
  cwd?: string
  riskNotice?: string
}

export interface ExecutionSummaryItem {
  stage: string
  status: string
  description: string
  durationMs?: number
  terminal?: TerminalExecution
  activity?: ToolExecutionActivity
  approval?: ChatApproval
}

/** Page-lifetime compaction entry rendered as an inline row in the chat timeline. */
export interface CompactionStatus {
  kind: 'running' | 'success' | 'info' | 'warning'
  title: string
  detail?: string
}

export interface Message {
  workingContext?: WorkingContext
  contextUsage?: ContextUsage
  /** One entry per measured Provider call in this reply (prompt + completion + cache read). */
  contextSteps?: ContextStep[]
  projectionVersion?: number
  archivedItems?: number
  providerRequest?: number
  attemptId?: string
  id: number | string
  role: 'user' | 'assistant'
  content: string
  transcript?: TranscriptBlock[]
  chatExecutionId?: string
  workspaceTarget?: ChatWorkspaceTarget
  chatExecutionState?: string
  fileUrl?: string
  createdAt?: Date
  timestamp?: number
  audioUrl?: string
  animation?: any
  confidence?: number
  tokensUsed?: number
  sources?: any[]
  reasoningPath?: any[]
  modelInfo?: string
  contextFixedTokens?: number
  contextWindowTokens?: number
  cachedTokens?: number
  cacheUsageAvailable?: boolean
  protocolSession?: boolean
  lastInputTokens?: number
  lastOutputTokens?: number
  contextInputTokens?: number
  requestBodyBytes?: number
  responseTimings?: ResponseTimings
  contextMeasurement?: string
  contextTokenMethod?: string
  thinkingState?: 'thinking' | 'complete' | 'error'
  streamError?: string
  streamActivity?: 'receiving' | 'waiting' | 'complete'
  streamPhase?: string
  phaseStartedAt?: number
  lastProviderActivityAt?: number
  lastHeartbeatAt?: number
  thinkingDurationMs?: number
  reasoningContent?: string
  reasoningTruncated?: boolean
  requestedThinkingMode?: string
  effectiveThinkingMode?: string
  effectiveReasoningEffort?: string
  inputTokens?: number
  reasoningTokens?: number
  outputTokens?: number
  latencyMs?: number
  executionSummary?: ExecutionSummaryItem[]
  skillsUsed?: string[]
  trace?: Array<Record<string, unknown>>

  agentMode?: 'default'
  acgTaskId?: string
  workflowRunId?: string
  workflowMissionId?: string
  workflowId?: string
  workflowStatus?: string
  workflowClientRequestId?: string
  runtimeEngine?: string
  implementationId?: string
}

/** Shared persisted fields; callers retain their own stream state and usage authority. */
export function restoreMessageMetadata(metadata: Record<string, any> = {}): Partial<Message> {
  const restored: Partial<Message> = {
    ...(metadata.workspaceTarget === 'rcore' || metadata.workspaceTarget === 'local'
      ? { workspaceTarget: metadata.workspaceTarget } : {}),
    transcript: restoreTranscript(metadata.transcript),
    sources: metadata.sources,
    cachedTokens: metadata.cached_tokens,
    lastInputTokens: metadata.last_input_tokens,
    lastOutputTokens: metadata.last_output_tokens,
    contextSteps: restoreContextSteps(metadata.contextSteps),
    requestBodyBytes: metadata.requestBodyBytes ?? (metadata.contextMeasurement === 'protocol-utf8-upper-bound' ? metadata.contextInputTokens : undefined),
    responseTimings: mergeResponseTimings({}, metadata.responseTimings),
    workingContext: workingContext(metadata.workingContext),
    projectionVersion: metadata.projectionVersion,
    archivedItems: metadata.archivedItems,
    providerRequest: metadata.providerRequest,
    attemptId: metadata.attemptId,
    thinkingDurationMs: metadata.reasoningPhaseMs,
    reasoningContent: metadata.reasoningContent
  }
  for (const key of ['inputTokens', 'reasoningTokens', 'outputTokens', 'latencyMs', 'contextFixedTokens',
    'contextWindowTokens', 'contextInputTokens', 'contextMeasurement', 'contextTokenMethod', 'requestedThinkingMode',
    'effectiveThinkingMode', 'effectiveReasoningEffort', 'reasoningTruncated', 'cacheUsageAvailable', 'protocolSession'] as const) {
    if (metadata[key] !== undefined) (restored as Record<string, unknown>)[key] = metadata[key]
  }
  return restored
}

export interface TranscriptBlock {
  id: string;
  kind: 'text' | 'reasoning' | 'tool' | 'status';
  state: string;
  text?: string;
  callId?: string;
  toolName?: string;
  attemptId?: string;
  truncated?: boolean;
}
export interface StreamEvent {
  event: string;
  requestId?: string;
  sequence?: number;
  data: Record<string, any>;
}
export interface ResponseTimings {
  profileResolveMs?: number;
  catalogBuildMs?: number;
  providerAdapterMs?: number;
  httpClientBuildMs?: number;
  agentConstructionMs?: number;
  journalOpenMs?: number;
  journalReadMs?: number;
  agentBuildMs?: number;
  inputFilterBuildMs?: number;
  sdkRunnerBuildMs?: number;
  contextMeasureMs?: number;
  contextProjectionMs?: number;
  contextSummaryMs?: number;
  sdkRequestBuildMs?: number;
  firstProviderHeadersMs?: number;
  firstProviderFirstByteMs?: number;
  browserFirstReceiveMs?: number;
  browserFirstFrameMs?: number;
  gatewayPrepareMs?: number;
  contextPreparationMs?: number;
  providerHeadersMs?: number;
  providerFirstByteMs?: number;
  providerConnectMs?: number;
  providerTlsMs?: number;
  providerUploadMs?: number;
  providerHeaderWaitMs?: number;
  firstReasoningMs?: number;
  firstContentMs?: number;
}
export interface WorkingContext {
  inputTokens?: number; outputTokens?: number; actualInputTokens?: number; fixedTokens?: number;
  workingSetTriggerTokens?: number; workingSetTargetTokens?: number; hardInputLimit?: number;
  protectedTokens?: number; targetReachable?: boolean;
  summaryCalls?: number; summaryLatencyMs?: number; pruneLatencyMs?: number; prunedChars?: number;
  tokenMethod?: string; status?: string; failureCode?: string; softOverBudget?: boolean; failed?: boolean;
}
export interface ContextUsage {
  usedTokens: number | null;
  maxTokens: number;
  measurement: 'provider' | 'upper-bound' | 'unknown';
  source: 'model' | 'prepared' | 'compaction';
  confirmedTokens?: number;
  projectionVersion?: number;
}
export interface ContextStep {
  turn?: number;
  attemptId?: string;
  prompt: number;
  completion?: number;
  cacheRead?: number;
}
export interface ContextCompositionRef {
  kind: 'tool';
  callId: string;
  toolName?: string;
}
export interface ContextCompositionEntry {
  label: string;
  units: number;
  count?: number;
  ref?: ContextCompositionRef;
}
export interface ContextCompositionBucket {
  id: string;
  units: number;
  items: number;
  entries: ContextCompositionEntry[];
}
export interface ContextCompositionSection {
  id: string;
  units: number;
  count?: number;
}
export interface ContextComposition {
  version: number;
  unit: 'bytes-upper-bound';
  session: { units: number; buckets: ContextCompositionBucket[] };
  rules: { units: number; sections: ContextCompositionSection[] };
}
export function contextUsage(value: unknown): ContextUsage | undefined;
export function contextComposition(value: unknown): ContextComposition | undefined;
export function appendContextStep(steps: readonly ContextStep[] | undefined, payload: unknown): ContextStep[];
export function restoreContextSteps(value: unknown): ContextStep[] | undefined;
export function workingContext(value: unknown): WorkingContext | undefined;
export function mergeResponseTimings(target: ResponseTimings, source: unknown): ResponseTimings;
export function applyTranscript(blocks: TranscriptBlock[], event: StreamEvent): TranscriptBlock[];
export function restoreTranscript(value: unknown): TranscriptBlock[];
export function createStreamBatcher<T extends StreamEvent>(emit: (event: T) => void,
  options?: { delayMs?: number; maxChars?: number; maxEvents?: number }): {
  accept(event: T): void; flush(): void; dispose(): void;
};

export function toolDescription(name: unknown, status: unknown, durationMs?: unknown, errorCode?: unknown): string;

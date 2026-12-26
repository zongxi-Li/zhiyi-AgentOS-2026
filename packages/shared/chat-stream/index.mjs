// Shared by the gateway history projection and browser live view. No I/O or framework state.
const textKinds = { content_delta: 'text', reasoning_delta: 'reasoning' };
const toolStates = {
  tool_start: 'running', tool_result: 'completed', tool_error: 'failed',
  approval_required: 'approval_required', approval_resolved: 'running',
  execution_started: 'running', stdout_delta: 'running', stderr_delta: 'running',
  execution_completed: 'completed', execution_failed: 'failed', execution_cancelled: 'cancelled',
};

export function mergeResponseTimings(target, source) {
  if (!source || typeof source !== 'object') return target;
  for (const key of ['gatewayPrepareMs', 'contextPreparationMs', 'providerHeadersMs', 'providerFirstByteMs',
    'providerConnectMs', 'providerTlsMs', 'providerUploadMs', 'providerHeaderWaitMs', 'firstReasoningMs', 'firstContentMs',
    'profileResolveMs', 'catalogBuildMs', 'journalOpenMs', 'journalReadMs', 'agentBuildMs', 'providerAdapterMs', 'httpClientBuildMs', 'agentConstructionMs',
    'contextMeasureMs', 'contextProjectionMs', 'contextSummaryMs', 'inputFilterBuildMs', 'sdkRunnerBuildMs',
    'sdkRequestBuildMs', 'firstProviderHeadersMs', 'firstProviderFirstByteMs', 'browserFirstReceiveMs', 'browserFirstFrameMs']) {
    if (typeof source[key] === 'number' && Number.isFinite(source[key]) && source[key] >= 0) target[key] = source[key];
  }
  return target;
}

export function workingContext(value) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return undefined;
  const result = {};
  for (const key of ['inputTokens', 'outputTokens', 'actualInputTokens', 'fixedTokens', 'workingSetTriggerTokens', 'workingSetTargetTokens',
    'hardInputLimit', 'protectedTokens', 'summaryCalls', 'summaryLatencyMs', 'pruneLatencyMs', 'prunedChars']) {
    if (typeof value[key] === 'number' && Number.isFinite(value[key]) && value[key] >= 0) result[key] = value[key];
  }
  for (const key of ['tokenMethod', 'status', 'failureCode']) if (typeof value[key] === 'string') result[key] = value[key].slice(0, 100);
  for (const key of ['softOverBudget', 'failed', 'targetReachable']) if (typeof value[key] === 'boolean') result[key] = value[key];
  return Object.keys(result).length ? result : undefined;
}

export function contextUsage(value) {
  if (!value || typeof value !== 'object' || !['provider','upper-bound','unknown'].includes(value.measurement)
      || !['model','prepared','compaction'].includes(value.source)) return undefined;
  const valid = n => typeof n === 'number' && Number.isFinite(n) && n >= 0;
  if (!valid(value.maxTokens) || value.maxTokens <= 0 || (value.usedTokens !== null && !valid(value.usedTokens))) return undefined;
  const result = {usedTokens:value.usedTokens,maxTokens:value.maxTokens,measurement:value.measurement,source:value.source};
  for (const key of ['confirmedTokens','projectionVersion']) if (valid(value[key])) result[key] = value[key];
  return result;
}

const MAX_CONTEXT_STEPS = 128;
const nonNegative = value => typeof value === 'number' && Number.isFinite(value) && value >= 0;

/** One measured Provider call (prompt + completion), never the accumulated turn usage. */
export function appendContextStep(steps, payload) {
  const current = Array.isArray(steps) ? steps : [];
  if (!payload || typeof payload !== 'object' || payload.contextMeasurement !== 'provider-usage'
      || !nonNegative(payload.last_input_tokens)) return current;
  const step = { prompt: payload.last_input_tokens,
    completion: nonNegative(payload.last_output_tokens) ? payload.last_output_tokens : 0 };
  if (nonNegative(payload.turn)) step.turn = payload.turn;
  if (typeof payload.attemptId === 'string' && payload.attemptId) step.attemptId = payload.attemptId.slice(0, 120);
  if (nonNegative(payload.cacheReadTokens)) step.cacheRead = payload.cacheReadTokens;
  const next = current.slice();
  const last = next[next.length - 1];
  // Some providers attach usage to more than one chunk of the same response.
  if (last && step.attemptId && last.attemptId === step.attemptId) next[next.length - 1] = step;
  else next.push(step);
  return next.length > MAX_CONTEXT_STEPS ? next.slice(next.length - MAX_CONTEXT_STEPS) : next;
}

export function restoreContextSteps(value) {
  if (!Array.isArray(value)) return undefined;
  const steps = [];
  for (const item of value) {
    if (!item || typeof item !== 'object' || !nonNegative(item.prompt)) continue;
    const step = { prompt: item.prompt, completion: nonNegative(item.completion) ? item.completion : 0 };
    if (nonNegative(item.turn)) step.turn = item.turn;
    if (typeof item.attemptId === 'string' && item.attemptId) step.attemptId = item.attemptId.slice(0, 120);
    if (nonNegative(item.cacheRead)) step.cacheRead = item.cacheRead;
    steps.push(step);
  }
  return steps.slice(-MAX_CONTEXT_STEPS);
}

/**
 * Whitelist the server's context composition snapshot: UTF-8 byte upper bounds,
 * never Provider tokens. Keeps item references used to jump to tool output.
 */
export function contextComposition(value) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return undefined;
  if (value.version !== 1 || value.unit !== 'bytes-upper-bound') return undefined;
  const session = value.session, rules = value.rules;
  if (!session || typeof session !== 'object' || !nonNegative(session.units) || !Array.isArray(session.buckets)) return undefined;
  if (!rules || typeof rules !== 'object' || !nonNegative(rules.units) || !Array.isArray(rules.sections)) return undefined;
  const buckets = [];
  for (const bucket of session.buckets.slice(0, 16)) {
    if (!bucket || typeof bucket !== 'object' || typeof bucket.id !== 'string' || !bucket.id || !nonNegative(bucket.units)) continue;
    const entries = [];
    if (Array.isArray(bucket.entries)) for (const entry of bucket.entries.slice(0, 24)) {
      if (!entry || typeof entry !== 'object' || typeof entry.label !== 'string' || !nonNegative(entry.units)) continue;
      const clean = { label: entry.label.slice(0, 120), units: entry.units };
      if (nonNegative(entry.count) && entry.count > 0) clean.count = entry.count;
      const ref = entry.ref;
      if (ref && typeof ref === 'object' && ref.kind === 'tool' && typeof ref.callId === 'string' && ref.callId) {
        clean.ref = { kind: 'tool', callId: ref.callId.slice(0, 200),
          ...(typeof ref.toolName === 'string' && ref.toolName ? { toolName: ref.toolName.slice(0, 100) } : {}) };
      }
      entries.push(clean);
    }
    buckets.push({ id: bucket.id.slice(0, 32), units: bucket.units,
      items: nonNegative(bucket.items) ? bucket.items : entries.length, entries });
  }
  const sections = [];
  for (const section of rules.sections.slice(0, 16)) {
    if (!section || typeof section !== 'object' || typeof section.id !== 'string' || !section.id || !nonNegative(section.units)) continue;
    const clean = { id: section.id.slice(0, 32), units: section.units };
    if (nonNegative(section.count)) clean.count = section.count;
    sections.push(clean);
  }
  return { version: 1, unit: 'bytes-upper-bound', session: { units: session.units, buckets }, rules: { units: rules.units, sections } };
}

export function applyTranscript(blocks, event) {
  const data = event.data || {};
  const close = (state = 'completed') => {
    for (const block of blocks) if (block.state === 'streaming') block.state = state;
  };
  const kind = textKinds[event.event];
  if (kind && typeof data.delta === 'string' && data.delta) {
    let block = blocks.at(-1);
    if (!block || block.kind !== kind || block.state !== 'streaming'
      || (data.partId && block.id !== data.partId)) {
      close();
      block = { id: data.partId || `${event.requestId || 'legacy'}:part:${blocks.length}`,
        kind, text: '', state: 'streaming', attemptId: data.attemptId };
      blocks.push(block);
    }
    block.text += data.delta;
    if (data.truncated) block.truncated = true;
  } else if (Object.hasOwn(toolStates, event.event)) {
    close();
    const callId = String(data.callId || data.approval?.toolCallId || data.toolName || 'unknown');
    const nextState = event.event === 'tool_result' && data.activity?.status === 'running' ? 'background' : toolStates[event.event];
    let block = blocks.find(item => item.kind === 'tool' && item.callId === callId);
    if (!block) {
      block = { id: `tool:${callId}`, kind: 'tool', callId,
        toolName: String(data.toolName || data.approval?.toolName || 'tool'), state: nextState };
      blocks.push(block);
    }
    // A late start/approval notification must not reopen a confirmed result.
    if (!['completed', 'failed', 'cancelled'].includes(block.state)) block.state = nextState;
  } else if (event.event === 'model_phase' && data.phase === 'retrying') {
    close('interrupted');
    blocks.push({ id: `${data.attemptId || event.requestId}:retry:${blocks.length}`, kind: 'status',
      text: `模型连接中断，重试当前请求（${data.retryAttempt || 1}/1）`, state: 'completed', attemptId: data.attemptId });
  }
  else if (event.event === 'model_phase' && data.phase === 'waiting') close();
  else if (event.event === 'reasoning_end') {
    for (const block of blocks) if (block.kind === 'reasoning' && block.state === 'streaming') block.state = 'completed';
  } else if (event.event === 'done' || event.event === 'error') {
    const state = event.event === 'done' && (!data.status || data.status === 'completed') ? 'completed' : 'interrupted';
    close(state);
    for (const block of blocks) if (block.kind === 'tool' && ['running', 'approval_required'].includes(block.state)) block.state = 'interrupted';
  }
  return blocks;
}

export function restoreTranscript(value) {
  if (!Array.isArray(value)) return [];
  return value.filter(block => block && typeof block.id === 'string'
    && ['text', 'reasoning', 'tool', 'status'].includes(block.kind) && typeof block.state === 'string'
    && (block.kind === 'tool' ? typeof block.callId === 'string' : typeof block.text === 'string'))
    .map(block => ({ ...block }));
}

// Never merge across a structural boundary; controls and terminal events flush immediately.
export function createStreamBatcher(emit, { delayMs = 16, maxChars = 4096, maxEvents = 128 } = {}) {
  let pending;
  let count = 0;
  let timer;
  const flush = () => {
    clearTimeout(timer); timer = undefined;
    const event = pending; pending = undefined; count = 0;
    if (event) emit(event);
  };
  return {
    accept(event) {
      if (!textKinds[event.event] || typeof event.data?.delta !== 'string') { flush(); emit(event); return; }
      if (pending && (pending.event !== event.event || pending.requestId !== event.requestId
        || pending.data.partId !== event.data.partId || pending.data.attemptId !== event.data.attemptId)) flush();
      if (pending) pending = { ...event, data: { ...event.data, delta: pending.data.delta + event.data.delta } };
      else pending = { ...event, data: { ...event.data } };
      count++;
      if (pending.data.delta.length >= maxChars || count >= maxEvents || delayMs <= 0) flush();
      else if (!timer) timer = setTimeout(flush, delayMs);
    },
    flush,
    dispose() { clearTimeout(timer); pending = undefined; timer = undefined; count = 0; },
  };
}

const toolDescriptions = {
  completed: '调用完成', failed: '调用失败', running: '调用中', approval_required: '等待确认',
  cancelled: '已取消', interrupted: '已中断', background: '后台执行中'
};

export function toolDescription(name, status, durationMs, errorCode) {
  const detail = status === 'completed' && typeof durationMs === 'number' ? '（' + durationMs + 'ms）'
    : status === 'failed' && errorCode ? '：' + errorCode : '';
  return String(name || '工具') + ' ' + (Object.hasOwn(toolDescriptions, status) ? toolDescriptions[status] : '状态未知') + detail;
}

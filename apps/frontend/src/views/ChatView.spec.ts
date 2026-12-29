import { reactive } from 'vue'
import { flushPromises, shallowMount, type VueWrapper } from '@vue/test-utils'
import { createMemoryHistory, createRouter, type Router } from 'vue-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { agentosApi, type AcgView, type WorkflowRun } from '@/services/api/agentos'
import { workflowApi, type WorkflowProgress } from '@/services/api/workflow'
import { conversationApi } from '@/services/api/conversation'
import WorkflowProgressBar from '@/components/agentos/WorkflowProgressBar.vue'
import GenericArtifactPanel from '@/features/acg/GenericArtifactPanel.vue'
import ChatView from './ChatView.vue'
import { fileApi } from '@/services/api/file'
import NativeWorkspacePicker from '@/components/platform/NativeWorkspacePicker.vue'
import { capabilitiesFixture } from '@/test/fixtures/runCapabilities'

let chatStoreMock: ReturnType<typeof createChatStoreMock>

// 右侧栏「文件 / 轨迹 / 终端」面板各有独立测试；这里只确认每种执行目标挂的是哪一个面板。
const { panel } = vi.hoisted(() => ({ panel: (name: string) => ({
  default: { name, props: ['active', 'streaming', 'messages', 'target'], render: () => null }
}) }))
vi.mock('@/components/GuestFileExplorer.vue', () => panel('GuestFileExplorer'))
vi.mock('@/components/GuestTerminal.vue', () => panel('GuestTerminal'))
vi.mock('@/components/KernelTracePanel.vue', () => panel('KernelTracePanel'))
vi.mock('@/components/LocalFileExplorer.vue', () => panel('LocalFileExplorer'))
vi.mock('@/components/LocalTerminal.vue', () => panel('LocalTerminal'))

vi.mock('vue-i18n', () => ({ useI18n: () => ({ t: (key: string) => key }) }))
vi.mock('@/stores/chat', () => ({ useChatStore: () => chatStoreMock }))
vi.mock('@/services/api/conversation', () => ({
  conversationApi: {
    getUserConversations: vi.fn()
  }
}))
vi.mock('@/services/api/workflow', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/services/api/workflow')>()
  return {
    ...actual,
    workflowApi: {
      ...actual.workflowApi,
      startWorkflow: vi.fn(),
      getWorkflowProgress: vi.fn()
    }
  }
})

const binding = (conversationId: string, runId: string, status = 'pending') => ({
  conversationId,
  missionId: `mission_${runId}`,
  messageId: `message_${runId}`,
  taskId: `task_${runId}`,
  acgTaskId: runId,
  runId,
  workflowId: 'legal_case_analysis_v1',
  clientRequestId: `request_${runId}`,
  source: 'agent' as const,
  createdAt: '2026-07-22T00:00:00Z',
  status
})

function createChatStoreMock() {
  const bindings: Record<string, ReturnType<typeof binding>[]> = {}
  return reactive({
    approvalMode: 'ask' as 'ask' | 'auto' | 'full',
    messages: [] as Array<Record<string, unknown>>,
    loading: false,
    isStreaming: false,
    isLoadingConversation: false,
    contextId: null as string | null,
    conversationWorkspaceMode: null as 'agent' | 'chat' | null,
    workspaceTarget: 'local' as 'local' | 'rcore',
    migrateDraftBindings: vi.fn(),
    contextUsedTokens: null as number | null,
    contextUsageState: null as any,
    contextCompositionState: null as any,
    contextMeasurement: 'usage',
    nextContextTokens: null as number | null,
    contextWindowTokens: null as number | null,
    contextModel: null as string | null,
    contextModels: {} as Record<string, number>,
    workflowBindings: bindings,
    upgradeToWorkflow: vi.fn(),
    startAgentRun: vi.fn(),
    pendingMissionLaunch: vi.fn(() => null),
    resumeMissionLaunch: vi.fn(),
    getActiveWorkflowBinding: vi.fn((conversationId: string) =>
      [...(bindings[conversationId] || [])].reverse().find(item => !['completed', 'failed', 'cancelled'].includes(item.status))
    ),
    getLatestWorkflowBinding: vi.fn((conversationId: string) => [...(bindings[conversationId] || [])].reverse()[0]),
    updateWorkflowBindingStatus: vi.fn(),
    markWorkflowBindingInvalid: vi.fn(),
    loadHistory: vi.fn(async (contextId: string) => { chatStoreMock.contextId = contextId }),
    clearMessages: vi.fn(() => {
      chatStoreMock.messages = []
      chatStoreMock.contextId = null
    }),
    fetchContextWindows: vi.fn(async () => {}),
    sendMessageStream: vi.fn(),
    compactContext: vi.fn(),
    cancelMessageStream: vi.fn()
  })
}

const progress = (overrides: Partial<WorkflowProgress> = {}): WorkflowProgress => ({
  missionId: `mission_${overrides.runId || 'run_1'}`, taskId: 'task_run_1', runId: 'run_1', workflowId: 'legal_case_analysis_v1', status: 'running',
  phase: 'planning', message: '正在规划', percent: null,
  totalSteps: 0, pendingSteps: 0, runningSteps: 0, waitingReviewSteps: 0,
  retryingSteps: 0, failedSteps: 0, completedSteps: 0, cancelledSteps: 0,
  currentStepId: null, activeStepIds: [], recoveryCount: 0,
  startedAt: '2026-07-22T00:00:00Z', updatedAt: '2026-07-22T00:00:01Z',
  progress: 0, percentage: 0,
  ...overrides
})

const run = (runId = 'run_1'): WorkflowRun => ({
  runId, missionId: `mission_${runId}`, taskId: `task_${runId}`, workflowId: 'legal_case_analysis_v1', domain: 'legal',
  status: 'completed', reviewMode: 'human_in_loop', input: {}, output: {}, steps: [], checkpoints: [], trace: []
})

const acg = (runId = 'run_1'): AcgView => ({
  runId, status: 'completed', engine: 'acg', acgBlueprint: null,
  completedStepIds: [], activeStepIds: [], stepStates: [],
  provenance: { productions: [], consumptions: [], interactions: [] }, interactions: [],
  contractViolations: [], recoveryTrace: [], scheduleTrace: [], deliverables: [], finalReport: null,
  lowEntropyMetrics: {
    averageSavingRatio: 0, effectiveSavingRatio: 0, tokensAvailable: 0, tokensDelivered: 0,
    tokensSaved: 0, recoveryCount: 0, interactionCount: 0, contractViolationCount: 0,
    integrityStatus: 'valid'
  }
})

const buttonStub = {
  props: ['disabled', 'loading'], emits: ['click'],
  template: '<button type="button" :disabled="disabled" @click="$emit(\'click\')"><slot /></button>'
}
const inputStub = {
  name: 'ElInput', props: ['modelValue'], emits: ['update:modelValue'],
  template: '<textarea :value="modelValue" @input="$emit(\'update:modelValue\', $event.target.value)" />'
}

const mountPage = async (query = '?workspace=agent&contextId=conversation_1'): Promise<{ wrapper: VueWrapper; router: Router }> => {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/chat', component: { template: '<div />' } }]
  })
  await router.push(`/chat${query}`)
  await router.isReady()
  const wrapper = shallowMount(ChatView, {
    global: {
      plugins: [router],
      mocks: { $t: (key: string) => key },
      stubs: {
        FormalExecutionControls: false,
        GuestFileExplorer: true,
        FileManager: { name: 'FileManager', template: '<div />' },
        PermissionSelector: false,
        GenericArtifactPanel: { ...GenericArtifactPanel, name: 'GenericArtifactPanel', template: '<div />' },
        'el-button': buttonStub,
        'el-input': inputStub,
        'el-icon': true,
        'el-drawer': true,
        'el-dialog': true,
        'el-select': true,
        'el-option': true,
        'el-tag': true,
        'el-collapse': true,
        'el-collapse-item': true,
        'el-avatar': true
      }
    }
  })
  await flushPromises()
  await vi.dynamicImportSettled()
  await flushPromises()
  return { wrapper, router }
}

describe('ChatView ACG progress integration', () => {
  beforeEach(() => {
    localStorage.clear()
    // 信息栏登录默认收起；本组断言均针对展开态卡片，先以用户显式展开的偏好落盘
    localStorage.setItem('chat.chat_info_collapsed.v2', '0')
    sessionStorage.clear()
    chatStoreMock = createChatStoreMock()
    vi.clearAllMocks()
    vi.stubGlobal('ResizeObserver', class {
      observe() {}
      disconnect() {}
    })
    Object.defineProperty(window, 'matchMedia', {
      configurable: true,
      value: vi.fn(() => ({ matches: true, addEventListener: vi.fn(), removeEventListener: vi.fn() }))
    })
    HTMLElement.prototype.scrollTo = vi.fn()
    vi.spyOn(agentosApi, 'getMissionWorkspace').mockRejectedValue(new Error('Workspace not supplied by fixture'))
    vi.mocked(workflowApi.getWorkflowProgress).mockResolvedValue(progress())
    vi.spyOn(agentosApi, 'getWorkflowRun').mockImplementation(async id => run(id))
    vi.spyOn(agentosApi, 'getAcgView').mockResolvedValue(acg())
    chatStoreMock.upgradeToWorkflow.mockResolvedValue({
      response: {
        accepted: true,
        acgTaskId: 'run_1',
        task: { taskId: 'task_run_1', status: 'pending' },
        run: { runId: 'run_1', workflowId: 'legal_case_analysis_v1', status: 'pending' }
      },
      binding: binding('conversation_1', 'run_1')
    })
  })

  it('migrates approval selection beside input tools and removes the microphone', async () => {
    const { wrapper } = await mountPage()
    expect(wrapper.find('.left-actions .permission-selector').exists()).toBe(true)
    expect(wrapper.find('[aria-label="语音输入"]').exists()).toBe(false)
    await wrapper.get('[aria-label="访问权限"]').trigger('click')
    await wrapper.findAll('[role="menuitemradio"]')[1].trigger('click')
    expect(chatStoreMock.approvalMode).toBe('auto')
    expect(wrapper.get('[aria-label="访问权限"]').text()).toContain('帮我批准')
  })

  it('inserts a file into the existing draft without sending a blank turn', async () => {
    const { wrapper } = await mountPage('?workspace=chat')
    const download = vi.spyOn(fileApi, 'downloadFile').mockResolvedValue({
      arrayBuffer: async () => new TextEncoder().encode('hello world').buffer
    } as Blob)
    try {
      const input = wrapper.get('.composer-card textarea')
      await input.setValue('summarize')
      wrapper.getComponent({ name: 'FileManager' }).vm.$emit('fileSelected', {name:'notes.txt', type:'general'})
      await flushPromises()
      expect((input.element as HTMLTextAreaElement).value).toContain('summarize')
      expect((input.element as HTMLTextAreaElement).value).toContain('hello world')
      expect(chatStoreMock.sendMessageStream).not.toHaveBeenCalled()
    } finally { wrapper.unmount(); download.mockRestore() }
  })

  it('uses one combined send/stop control', async () => {
    const { wrapper } = await mountPage('?workspace=chat')

    expect(wrapper.find('.composer-cancel').exists()).toBe(false)
    expect(wrapper.get('.composer-send').classes()).not.toContain('is-stop')

    chatStoreMock.isStreaming = true
    await flushPromises()

    const button = wrapper.get('.composer-send')
    expect(button.classes()).toContain('is-stop')
    expect(button.find('.composer-stop-square').exists()).toBe(true)
    await button.trigger('click')
    expect(chatStoreMock.cancelMessageStream).toHaveBeenCalledTimes(1)
  })

  it('writes the first chat context into the URL, preserving queries, without reloading its messages', async () => {
    chatStoreMock.sendMessageStream.mockImplementation(async () => {
      chatStoreMock.messages.push({ id: 'reply', role: 'assistant', content: 'original reply' })
      chatStoreMock.contextId = 'ctx-first'
    })
    const { wrapper, router } = await mountPage('?workspace=chat&keep=value')
    await wrapper.get('.composer-card textarea').setValue('hello')
    await wrapper.get('.composer-send').trigger('click'); await flushPromises()
    expect(router.currentRoute.value.query).toEqual({ workspace: 'chat', keep: 'value', contextId: 'ctx-first' })
    expect(chatStoreMock.messages[0].content).toBe('original reply')
    expect(chatStoreMock.loadHistory).not.toHaveBeenCalled()
    expect(chatStoreMock.migrateDraftBindings).toHaveBeenCalledWith(expect.stringMatching(/^draft:/), 'ctx-first')
    wrapper.unmount()
  })

  it('restores the same context on refresh without merging a persisted unrelated draft or launching anything', async () => {
    localStorage.setItem('chat.workflow_draft_conversation_id', 'draft:unproven')
    const uuid = vi.spyOn(crypto, 'randomUUID')
    const { wrapper, router } = await mountPage('?workspace=chat&contextId=ctx-original&keep=value')
    expect(chatStoreMock.loadHistory).toHaveBeenCalledTimes(1)
    expect(chatStoreMock.loadHistory).toHaveBeenCalledWith('ctx-original')
    expect(router.currentRoute.value.query.contextId).toBe('ctx-original')
    expect(chatStoreMock.migrateDraftBindings).not.toHaveBeenCalled()
    expect(chatStoreMock.startAgentRun).not.toHaveBeenCalled()
    expect(chatStoreMock.upgradeToWorkflow).not.toHaveBeenCalled()
    expect(chatStoreMock.sendMessageStream).not.toHaveBeenCalled()
    expect(uuid).not.toHaveBeenCalled()
    uuid.mockRestore(); wrapper.unmount()
  })

  it.each(['chat', 'agent'] as const)('consumes the Shell new-conversation route intent in %s mode exactly once', async mode => {
    localStorage.setItem('chat.workflow_draft_conversation_id', 'draft:old')
    chatStoreMock.contextId = 'ctx-old'
    chatStoreMock.messages.push({ id: 'old-message', role: 'assistant', content: 'old' })
    chatStoreMock.workflowBindings['ctx-old'] = [binding('ctx-old', 'run-old')]
    const oldDraftBinding = { ...binding('ctx-old', 'run-old-draft'), conversationAliases: ['draft:old'] }
    chatStoreMock.workflowBindings['ctx-old'].push(oldDraftBinding)

    const { wrapper, router } = await mountPage(`?workspace=${mode}&contextId=ctx-old&missionId=mission-old&runId=run-old&newConversation=1&keep=value`)
    const newDraftId = localStorage.getItem('chat.workflow_draft_conversation_id')

    expect(newDraftId).toMatch(/^draft:/)
    expect(newDraftId).not.toBe('draft:old')
    expect(chatStoreMock.clearMessages).toHaveBeenCalledTimes(1)
    expect(chatStoreMock.workflowBindings['ctx-old']).toEqual(expect.arrayContaining([
      expect.objectContaining({
        conversationId: 'ctx-old', runId: 'run-old-draft', conversationAliases: ['draft:old']
      })
    ]))
    expect(router.currentRoute.value.query).toEqual({ workspace: 'chat', keep: 'value' })
    expect(chatStoreMock.startAgentRun).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('resets a reused ChatView when Shell changes workspace mode and does not clear twice', async () => {
    localStorage.setItem('chat.workflow_draft_conversation_id', 'draft:before-mode')
    chatStoreMock.contextId = 'ctx-before-mode'
    const { wrapper, router } = await mountPage('?workspace=chat&contextId=ctx-before-mode')
    const before = localStorage.getItem('chat.workflow_draft_conversation_id')
    chatStoreMock.clearMessages.mockClear()

    window.dispatchEvent(new CustomEvent('workspace-mode-change', { detail: { mode: 'agent' } }))
    await router.replace({ path: '/chat', query: { workspace: 'agent', newConversation: '1', keep: 'value' } })
    await flushPromises()

    expect(localStorage.getItem('chat.workflow_draft_conversation_id')).not.toBe(before)
    expect(chatStoreMock.clearMessages).toHaveBeenCalledTimes(1)
    expect(router.currentRoute.value.query).toEqual({ workspace: 'chat', keep: 'value' })
    wrapper.unmount()
  })

  it('consumes a same-mode Shell new-chat route marker in an already mounted ChatView', async () => {
    localStorage.setItem('chat.workflow_draft_conversation_id', 'draft:previous')
    chatStoreMock.contextId = 'ctx-previous'
    const { wrapper, router } = await mountPage('?workspace=chat&contextId=ctx-previous')
    const previousDraft = localStorage.getItem('chat.workflow_draft_conversation_id')
    chatStoreMock.clearMessages.mockClear()

    await router.push({ path: '/chat', query: { workspace: 'chat', newConversation: '1' } })
    await flushPromises()

    expect(localStorage.getItem('chat.workflow_draft_conversation_id')).not.toBe(previousDraft)
    expect(chatStoreMock.clearMessages).toHaveBeenCalledTimes(1)
    expect(router.currentRoute.value.query).toEqual({ workspace: 'chat' })
    wrapper.unmount()
  })

  it('restores only the new draft task and still resolves the old task through its original context', async () => {
    localStorage.setItem('chat.workflow_draft_conversation_id', 'draft:old')
    chatStoreMock.contextId = 'ctx-old'
    chatStoreMock.workflowBindings['ctx-old'] = [{
      ...binding('ctx-old', 'run-old'), missionId: 'mission_run-old',
      conversationAliases: ['draft:old']
    }]
    const { wrapper, router } = await mountPage('?workspace=agent&contextId=ctx-old')
    expect(workflowApi.getWorkflowProgress).toHaveBeenCalledWith('run-old', expect.any(Object))
    chatStoreMock.clearMessages()
    chatStoreMock.migrateDraftBindings.mockClear()
    await router.push({ path: '/chat', query: { workspace: 'agent', newConversation: '1' } })
    await flushPromises()
    const newDraft = localStorage.getItem('chat.workflow_draft_conversation_id')!
    expect(newDraft).not.toBe('draft:old')
    chatStoreMock.workflowBindings[newDraft] = [
      { ...binding(newDraft, 'run-new'), missionId: 'mission_run-new' }
    ]
    await router.push({ path: '/chat', query: { workspace: 'agent', missionId: 'mission_run-new', runId: 'run-new' } })
    await flushPromises()
    expect(chatStoreMock.getActiveWorkflowBinding).toHaveBeenCalledWith(newDraft)
    expect(workflowApi.getWorkflowProgress).toHaveBeenCalledWith('run-new', expect.any(Object))
    expect(router.currentRoute.value.query.runId).toBe('run-new')

    vi.mocked(workflowApi.getWorkflowProgress).mockClear()
    await router.push({ path: '/chat', query: { workspace: 'agent', contextId: 'ctx-old' } })
    await flushPromises()
    expect(workflowApi.getWorkflowProgress).toHaveBeenCalledWith('run-old', expect.any(Object))
    expect(workflowApi.getWorkflowProgress).not.toHaveBeenCalledWith('run-new', expect.any(Object))
    expect(chatStoreMock.getActiveWorkflowBinding).toHaveBeenCalledWith('ctx-old')
    wrapper.unmount()
  })

  it.each(['chat', 'agent'] as const)('does not let an obsolete %s composer failure restore old input or unlock a newer send', async mode => {
    let failOld!: (error: Error) => void
    let finishNew!: () => void
    const send = chatStoreMock.sendMessageStream
    send
      .mockImplementationOnce(() => new Promise<void>((_ok, fail) => { failOld = fail }))
      .mockImplementationOnce(() => new Promise<void>(ok => { finishNew = ok }))
    const { wrapper, router } = await mountPage(`?workspace=${mode}`)
    await wrapper.get('.composer-card textarea').setValue('old input')
    await wrapper.get('.composer-send').trigger('click')
    await router.push(`/chat?workspace=${mode}&newConversation=1`); await flushPromises()
    await wrapper.get('.composer-card textarea').setValue('new input')
    await wrapper.get('.composer-send').trigger('click')
    failOld(new Error('obsolete failure')); await flushPromises()
    expect((wrapper.get('.composer-card textarea').element as HTMLTextAreaElement).value).toBe('')
    await wrapper.get('.composer-card textarea').setValue('third input')
    await wrapper.get('.composer-send').trigger('click')
    expect(send).toHaveBeenCalledTimes(2)
    finishNew(); await flushPromises(); wrapper.unmount()
  })

  it('rejects an explicit Run from another Mission without falling back or creating a binding', async () => {
    chatStoreMock.workflowBindings.conversation_1 = [binding('conversation_1', 'fallback')]
    vi.mocked(agentosApi.getWorkflowRun).mockResolvedValue({ ...run('selected'), missionId: 'other-mission' })
    const { wrapper, router } = await mountPage('?workspace=agent&contextId=conversation_1&missionId=expected&runId=selected')
    expect(workflowApi.getWorkflowProgress).not.toHaveBeenCalled()
    expect(agentosApi.getAcgView).not.toHaveBeenCalled()
    expect(router.currentRoute.value.query.runId).toBe('selected')
    expect(chatStoreMock.workflowBindings.conversation_1).toHaveLength(1)
    expect(chatStoreMock.startAgentRun).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('keeps the explicitly selected superseded Run while a successor binding exists', async () => {
    chatStoreMock.workflowBindings.conversation_1 = [binding('conversation_1', 'old', 'superseded'), binding('conversation_1', 'latest', 'running')]
    vi.mocked(agentosApi.getWorkflowRun).mockResolvedValue({ ...run('old'), status: 'superseded', lineage: { supersededByRunId: 'latest' } })
    vi.mocked(agentosApi.getAcgView).mockResolvedValue(acg('old'))
    vi.mocked(workflowApi.getWorkflowProgress).mockResolvedValue(progress({ runId: 'old', status: 'superseded' }))
    const { wrapper, router } = await mountPage('?workspace=agent&contextId=conversation_1&runId=old')
    expect(router.currentRoute.value.query.runId).toBe('old')
    expect(workflowApi.getWorkflowProgress).toHaveBeenCalledTimes(1)
    expect(workflowApi.getWorkflowProgress).toHaveBeenCalledWith('old', expect.any(Object))
    expect(agentosApi.getWorkflowRun).toHaveBeenCalledTimes(1)
    expect(agentosApi.getWorkflowRun).toHaveBeenCalledWith('old')
    wrapper.unmount()
  })

  it('selects a backend-verified active binding before a newer terminal binding', async () => {
    chatStoreMock.workflowBindings.conversation_1 = [binding('conversation_1', 'active', 'running'), binding('conversation_1', 'terminal', 'succeeded')]
    vi.mocked(agentosApi.getWorkflowRun).mockImplementation(async id => ({ ...run(id), status: id === 'active' ? 'waiting_review' : 'succeeded' }))
    vi.mocked(workflowApi.getWorkflowProgress).mockResolvedValue(progress({ runId: 'active', status: 'waiting_review' }))
    vi.mocked(agentosApi.getAcgView).mockResolvedValue(acg('active'))
    const { wrapper, router } = await mountPage()
    expect(router.currentRoute.value.query.runId).toBe('active')
    expect(workflowApi.getWorkflowProgress).toHaveBeenCalledWith('active', expect.any(Object))
    expect(chatStoreMock.startAgentRun).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('resolves an explicit Mission using its existing projection and pins the verified Run in the URL', async () => {
    const workspace = vi.spyOn(agentosApi, 'getMissionWorkspace').mockResolvedValue({
      mission: { missionId: 'mission_run_1' }, activeRun: { runId: 'run_1' }
    } as any)
    const { wrapper, router } = await mountPage('?workspace=agent&contextId=conversation_1&missionId=mission_run_1&keep=value')
    expect(workspace).toHaveBeenCalledWith('mission_run_1')
    expect(router.currentRoute.value.query).toEqual({ workspace: 'agent', contextId: 'conversation_1', missionId: 'mission_run_1', keep: 'value', runId: 'run_1' })
    expect(chatStoreMock.workflowBindings.conversation_1).toBeUndefined()
    expect(chatStoreMock.startAgentRun).not.toHaveBeenCalled()
    wrapper.unmount(); workspace.mockRestore()
  })

  it.each(['chat', 'agent'])('uses the Chat interface for current and legacy workspace=%s URLs', async workspace => {
    localStorage.setItem('layout.workspace_mode', 'agent')
    const { wrapper } = await mountPage(`?workspace=${workspace}`)
    expect(wrapper.find('.hero-greeting').exists()).toBe(true)
    expect(wrapper.find('.chat-workspace-header').exists()).toBe(true)
    expect(wrapper.find('.chat-info-dock').exists()).toBe(true)
    expect(wrapper.find('.agent-panel').exists()).toBe(false)
    expect(wrapper.find('.composer-agent-mode').exists()).toBe(false)
    expect(wrapper.find('.context-panel-dock').exists()).toBe(false)
    expect(wrapper.find('.workflow-acg-dock').exists()).toBe(false)
    await wrapper.get('.composer-tools-toggle').trigger('click')
    expect(wrapper.get('.composer-tools-menu').text()).toContain('添加文件')
    wrapper.unmount()
  })

  it('keeps secondary composer controls behind the Codex-style tools button', async () => {
    const { wrapper } = await mountPage('?workspace=chat')

    expect(wrapper.find('.composer-tools-menu').exists()).toBe(false)

    await wrapper.get('.composer-tools-toggle').trigger('click')

    expect(wrapper.get('.composer-tools-menu').text()).toContain('添加文件')
    expect(wrapper.get('.composer-tools-menu').text()).toContain('模型设置')

    await wrapper.get('.composer-tools-toggle').trigger('click')
    expect(wrapper.find('.composer-tools-menu').exists()).toBe(false)
    wrapper.unmount()
  })

  it('keeps the Chat conversation info rail and real session data on legacy URLs', async () => {
    vi.mocked(conversationApi.getUserConversations).mockResolvedValue([
      {
        id: 'conv_1',
        userId: 'user_1',
        contextId: 'conversation_1',
        title: '**你好你好**',
        createdAt: '2026-10-02T14:53:00+08:00',
        updatedAt: '2026-10-02T14:55:00+08:00'
      }
    ])
    chatStoreMock.contextId = 'conversation_1'
    chatStoreMock.contextUsedTokens = 1280
    chatStoreMock.contextWindowTokens = 128000
    chatStoreMock.messages = [
      { id: 1, role: 'user', content: '你好', createdAt: new Date('2026-10-02T14:53:00+08:00'), tokensUsed: 120 },
      {
        id: 2,
        role: 'assistant',
        content: '你好！有什么可以帮你的？',
        createdAt: new Date('2026-10-02T14:55:00+08:00'),
        modelInfo: 'deepseek-flash',
        tokensUsed: 340,
        sources: [{ title: '产品白皮书', url: 'https://example.com/whitepaper' }]
      }
    ] as Array<Record<string, unknown>>

    vi.useFakeTimers()
    try {
      const { wrapper } = await mountPage('?workspace=chat&contextId=conversation_1')
      // 信息卡元数据走 600ms 防抖刷新（首轮回复后后端才生成标题）
      await vi.advanceTimersByTimeAsync(700)
      await flushPromises()

      expect(wrapper.find('.chat-info-dock').exists()).toBe(true)
      expect(wrapper.get('.chat-info-card__title').text()).toBe('你好你好')
      const metrics = wrapper.get('.chat-info-card__metrics').text()
      expect(metrics).toContain('deepseek-flash')
      expect(metrics).toContain('2 条 · 1 轮')
      expect(metrics).toContain('460')
        expect(metrics).toContain('上下文窗口')
      expect(wrapper.get('.chat-info-card__sources').text()).toContain('产品白皮书')

      // 停靠宽度可调整并持久化：键盘 ±8 步进写回 localStorage 与行内样式
      const dock = wrapper.get('.chat-info-dock')
      const readDockWidth = () => Number(dock.attributes('style')?.match(/width:\s*(\d+)px/)?.[1] || 0)
      const widthBefore = readDockWidth()
      expect(widthBefore).toBeGreaterThan(0)
      expect(localStorage.getItem('chat.chat_info_width')).toBeNull()

      await dock.get('.chat-info-dock__resizer').trigger('keydown', { key: 'ArrowLeft' })
      await flushPromises()
      expect(readDockWidth()).toBe(widthBefore + 8)
      expect(localStorage.getItem('chat.chat_info_width')).toBe(String(widthBefore + 8))

      // 收起后仅剩窄轨，可再展开
      await dock.get('.chat-info-dock__collapse').trigger('click')
      await flushPromises()
      expect(wrapper.find('.chat-info-card').exists()).toBe(false)
      expect(localStorage.getItem('chat.chat_info_collapsed.v2')).toBe('1')
      await wrapper.get('.chat-info-dock__expand').trigger('click')
      await flushPromises()
      expect(wrapper.find('.chat-info-card').exists()).toBe(true)
      wrapper.unmount()

      const agentPage = await mountPage('?workspace=agent&contextId=conversation_1')
      expect(agentPage.wrapper.find('.chat-info-dock').exists()).toBe(true)
      agentPage.wrapper.unmount()
    } finally {
      vi.useRealTimers()
    }
  })

  it('shows the pi-web style conversation history in the dock and on the minimap rail', async () => {
    chatStoreMock.contextId = 'conversation_1'
    chatStoreMock.messages = [
      { id: 11, role: 'user', content: '第一轮的问题', createdAt: new Date('2026-12-26T10:00:00Z') },
      { id: 12, role: 'assistant', content: '## 第一轮要点\n\n说明文字', createdAt: new Date('2026-12-26T10:00:05Z') },
      { id: 13, role: 'user', content: '第二轮的问题', createdAt: new Date('2026-12-26T10:01:00Z') },
      {
        id: 14, role: 'assistant', content: '', createdAt: new Date('2026-12-26T10:01:05Z'),
        transcript: [
          { id: 'tool-1', kind: 'tool', state: 'completed', toolName: 'read' },
          { id: 'text-1', kind: 'text', state: 'complete', text: '第二轮的回答' }
        ]
      }
    ] as Array<Record<string, unknown>>
    const { wrapper } = await mountPage('?workspace=chat&contextId=conversation_1')
    await flushPromises()

    const historyTab = wrapper.findAll('.chat-info-dock__tabs button').find(button => button.text() === '历史')!
    expect(historyTab).toBeTruthy()
    await historyTab.trigger('click')
    expect(historyTab.attributes('aria-selected')).toBe('true')
    expect(wrapper.get('.chat-panel').classes()).toContain('has-minimap')

    const historyPanel = wrapper.findComponent({ name: 'ChatHistoryPanel' })
    expect(historyPanel.exists()).toBe(true)
    expect(historyPanel.props('nodes')).toHaveLength(2)
    expect(historyPanel.props('activeIndex')).toBe(0)
    const nodes = historyPanel.props('nodes') as any[]
    expect(nodes[0].userText).toBe('第一轮的问题')
    expect(nodes[0].assistants[0].outline).toEqual([
      { kind: 'heading', level: 2, text: '第一轮要点', headingIndex: 0 }
    ])
    expect(nodes[1].toolCount).toBe(1)
    expect(nodes[1].assistants[0].outline).toEqual([{ kind: 'paragraph', text: '第二轮的回答' }])

    const minimap = wrapper.findComponent({ name: 'ChatMinimap' })
    expect(minimap.exists()).toBe(true)
    expect(minimap.props('nodes')).toHaveLength(2)
    expect(minimap.props('locked')).toBe(false)

    // 从历史列表点击第二轮：滚动对话并高亮该轮用户消息
    historyPanel.vm.$emit('select-turn', 1)
    await flushPromises()
    expect(HTMLElement.prototype.scrollTo).toHaveBeenCalledWith(expect.objectContaining({ behavior: 'smooth' }))
    expect(historyPanel.props('activeIndex')).toBe(1)
    expect(wrapper.findAll('.message-row.rail-flash').map(row => row.attributes('data-message-id'))).toEqual(['13'])

    // 悬停预览锁定持久化，并传给轨道
    minimap.vm.$emit('toggle-lock')
    await flushPromises()
    expect(minimap.props('locked')).toBe(true)
    expect(localStorage.getItem('chat.minimap_preview_locked')).toBe('1')
    wrapper.unmount()
  })

  it('collapses when dragged past 280px and restores the previous preferred width', async () => {
    const { wrapper } = await mountPage('?workspace=chat')
    try {
      const dock = wrapper.get('.chat-info-dock')
      const handle = dock.get('.chat-info-dock__resizer')
      const width = Number(handle.attributes('aria-valuenow'))
      handle.element.dispatchEvent(new MouseEvent('pointerdown', { clientX: 500, button: 0 }))
      window.dispatchEvent(new MouseEvent('pointermove', { clientX: 500 + width - 280 }))
      await flushPromises()
      expect(handle.attributes('aria-valuenow')).toBe('280')
      window.dispatchEvent(new MouseEvent('pointermove', { clientX: 500 + width - 260 }))
      window.dispatchEvent(new MouseEvent('pointerup'))
      await flushPromises()
      expect((dock.element as HTMLElement).style.width).toBe('32px')
      expect(localStorage.getItem('chat.chat_info_collapsed.v2')).toBe('1')
      await dock.get('.chat-info-dock__expand').trigger('click')
      expect((dock.element as HTMLElement).style.width).toBe(`${width}px`)
      expect(localStorage.getItem('chat.chat_info_width')).toBeNull()
    } finally { wrapper.unmount() }
  })

  it('pulls the collapsed rail left, snaps short pulls open and ignores cancelled drags', async () => {
    localStorage.setItem('chat.chat_info_collapsed.v2', '1')
    const { wrapper } = await mountPage('?workspace=chat')
    try {
      const dock = wrapper.get('.chat-info-dock')
      const width = () => (dock.element as HTMLElement).style.width
      const pull = async (distance: number) => {
        dock.get('.chat-info-dock__rail').element.dispatchEvent(new MouseEvent('pointerdown', { clientX: 800 }))
        window.dispatchEvent(new MouseEvent('pointermove', { clientX: 800 - distance }))
        await flushPromises()
      }
      await pull(5)
      window.dispatchEvent(new MouseEvent('pointerup'))
      expect(width()).toBe('32px')
      await pull(100)
      expect(width()).toBe('132px')
      window.dispatchEvent(new MouseEvent('pointercancel'))
      await flushPromises()
      expect(width()).toBe('32px')
      expect(localStorage.getItem('chat.chat_info_collapsed.v2')).toBe('1')
      await pull(100)
      window.dispatchEvent(new MouseEvent('pointerup'))
      await flushPromises()
      expect(width()).toBe('280px')
      await dock.get('.chat-info-dock__collapse').trigger('click')
      await pull(350)
      expect(width()).toBe('382px')
      window.dispatchEvent(new MouseEvent('pointerup'))
      await flushPromises()
      expect(width()).toBe('382px')
      expect(localStorage.getItem('chat.chat_info_width')).toBe('382')
      expect(localStorage.getItem('chat.chat_info_collapsed.v2')).toBe('0')
    } finally { wrapper.unmount() }
  })

  it('compresses and folds after a wide-screen expand, respecting narrow overrides until 920px', async () => {
    const { wrapper } = await mountPage('?workspace=chat')
    try {
      const main = wrapper.get('.chat-main').element
      const dock = wrapper.get('.chat-info-dock')
      const resize = async (width: number) => {
        Object.defineProperty(main, 'clientWidth', { configurable: true, value: width })
        window.dispatchEvent(new Event('resize'))
        await flushPromises()
        return (dock.element as HTMLElement).style.width
      }
      const original = await resize(1100)
      expect(await resize(850)).toBe('290px')
      await dock.get('.chat-info-dock__collapse').trigger('click')
      await dock.get('.chat-info-dock__expand').trigger('click')
      expect(await resize(839)).toBe('32px')
      expect(await resize(919)).toBe('32px')
      expect(localStorage.getItem('chat.chat_info_collapsed.v2')).toBe('0')
      expect(await resize(920)).toBe(original)
      expect(await resize(800)).toBe('32px')
      await dock.get('.chat-info-dock__expand').trigger('click')
      expect(await resize(790)).toBe('280px')
      expect(await resize(920)).toBe(original)
      expect(await resize(839)).toBe('32px')
    } finally { wrapper.unmount() }
  })

  it('sends messages on legacy Agent URLs through Chat without creating a Mission', async () => {
    const { wrapper } = await mountPage('?workspace=agent')
    await wrapper.get('.composer-card textarea').setValue('制定一个跨部门产品发布计划')
    await wrapper.get('.composer-send').trigger('click')
    await flushPromises()
    expect(chatStoreMock.sendMessageStream).toHaveBeenCalledWith('制定一个跨部门产品发布计划', 'default', expect.any(Object), 'chat')
    expect(chatStoreMock.startAgentRun).not.toHaveBeenCalled()
    expect(chatStoreMock.upgradeToWorkflow).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('keeps OScode file modification activity while Workbench views stay out of the conversation', async () => {
    const executionSummary = [{
      stage: 'tool:patch_file:call_1', status: 'completed', description: '文件已修改',
      activity: { kind: 'file_patch', capabilityId: 'fs.patch', relativePath: 'src/hello.txt', addedLines: 1, removedLines: 1 }
    }]
    chatStoreMock.messages = [{ id: 'file-edit', role: 'assistant', content: '文件已更新', executionSummary }]
    chatStoreMock.workflowBindings.conversation_1 = [binding('conversation_1', 'run_1')]
    const { wrapper } = await mountPage('?workspace=chat&contextId=conversation_1')
    const bubble = wrapper.findComponent({ name: 'MessageBubble' })
    expect(bubble.props('message')).toMatchObject({ content: '文件已更新', executionSummary })
    expect(wrapper.find('.workflow-history-detail').exists()).toBe(false)
    expect(wrapper.find('.context-panel-dock').exists()).toBe(false)
    expect(wrapper.find('.workflow-acg-dock').exists()).toBe(false)
    expect(bubble.props('message')).toMatchObject({ executionSummary })
    expect(chatStoreMock.startAgentRun).not.toHaveBeenCalled()
    // 命令/文件工作迁入右侧信息栏「命令与执行」页签：气泡不再渲染工作块
    expect(wrapper.get('.chat-info-dock__tabs').text()).toContain('命令与执行')
    const feed = wrapper.findComponent({ name: 'ConversationWorkFeed' })
    expect(feed.exists()).toBe(true)
    expect(feed.props('items')).toHaveLength(1)
    expect(feed.props('items')[0]).toMatchObject({ stage: 'tool:patch_file:call_1' })
    wrapper.unmount()
  })

  it('routes /compact through manual compaction without sending it as a model message', async () => {
    const { wrapper } = await mountPage('?workspace=chat')
    await wrapper.get('.composer-card textarea').setValue('/compact')
    await wrapper.get('.composer-send').trigger('click')
    await flushPromises()
    expect(chatStoreMock.compactContext).toHaveBeenCalledWith(expect.any(Object))
    expect(chatStoreMock.sendMessageStream).not.toHaveBeenCalled()
    expect(chatStoreMock.startAgentRun).not.toHaveBeenCalled()
    expect((wrapper.get('.composer-card textarea').element as HTMLTextAreaElement).value).toBe('')
    wrapper.unmount()
  })

  it('shows the scroll-to-bottom button when scrolled away and jumps to the latest message on click', async () => {
    chatStoreMock.messages = [{ id: 'm-1', role: 'assistant', content: '第一条回复' }]
    const { wrapper } = await mountPage('?workspace=chat&contextId=conversation_1')
    // 挂载时会排一次 rAF 的初始贴底（snapToBottom）。先把它放完，
    // 否则它会在我们模拟用户上滚之后才触发，把「已接管」重新恢复成跟随。
    await new Promise(resolve => requestAnimationFrame(() => resolve(null)))
    await flushPromises()
    const feed = wrapper.get('.messages')
    const element = feed.element as HTMLElement
    // 状态机（与 OpenCode 原版一致）在 handleScroll / pin 入口检查 isConnected，
    // shallowMount 的根节点默认不在 document 里；整棵子树挂上去，保持 Vue patch 的父子关系。
    document.body.appendChild(wrapper.element)
    const defineMetric = (key: string, value: number) => Object.defineProperty(element, key, { configurable: true, value })
    defineMetric('scrollHeight', 3000)
    defineMetric('clientHeight', 600)

    // 初始贴底：按钮不出现。
    // 新语义（OpenCode 状态机）下「是否贴底」按几何判定：maxScroll = 3000 - 600 = 2400，
    // 任何不在底部的 scroll 事件都算用户接管，所以初始必须真的停在底部。
    defineMetric('scrollTop', 2400)
    await feed.trigger('scroll')
    expect(wrapper.find('[data-testid="chat-scroll-to-bottom"]').exists()).toBe(false)

    // 主动上滚脱离底部：按钮出现，期间到达的新消息计入未读徽标
    defineMetric('scrollTop', 1500)
    await feed.trigger('scroll')
    expect(wrapper.find('[data-testid="chat-scroll-to-bottom"]').exists()).toBe(true)

    chatStoreMock.messages.push({ id: 'm-2', role: 'assistant', content: '第二条回复' })
    await flushPromises()
    expect(wrapper.get('[data-testid="chat-scroll-to-bottom"]').text()).toContain('1')

    // 点击回底：滚动到最新消息。
    // 该 spec 全局把 matchMedia 打成 matches:true（减少动态效果），因此补间直接落位，
    // 不做逐帧动画。补间会把目标钳到最大可滚动量（3000 - 600），避免滚过头。
    await wrapper.get('[data-testid="chat-scroll-to-bottom"]').trigger('click')
    await new Promise(resolve => requestAnimationFrame(() => resolve(null)))
    await flushPromises()
    expect(element.scrollTo).toHaveBeenLastCalledWith(expect.objectContaining({ top: 2400 }))
    wrapper.element.remove()
    wrapper.unmount()
  })

  it('shows the next input estimate separately from accumulated tool-loop usage', async () => {
    chatStoreMock.contextUsedTokens = 93146
    chatStoreMock.nextContextTokens = 11381
    chatStoreMock.contextWindowTokens = 1_000_000
    const { wrapper } = await mountPage('?workspace=chat')
    const metrics = wrapper.get('.chat-info-card__metrics').text()
    expect(metrics).toContain('下次上下文估算')
    expect(metrics).toContain('≈ 1.1%')
    expect(metrics).toContain('11k / 1m Token')
    wrapper.unmount()
  })

  it('shows a completed cache hit rate while a later response streams', async () => {
    chatStoreMock.isStreaming = true
    chatStoreMock.messages = [
      { id: 1, role: 'assistant', content: 'done', inputTokens: 1000, cachedTokens: 800, cacheUsageAvailable: true },
      { id: 2, role: 'user', content: 'continue' }, { id: 3, role: 'assistant', content: '' },
    ]
    const { wrapper } = await mountPage('?workspace=chat')
    expect(wrapper.get('[aria-label="缓存命中率"]').text()).toContain('80.0%')
    expect(wrapper.get('[aria-label="缓存命中率"]').text()).toContain('上轮缓存命中率')
    expect(wrapper.get('.chat-info-usage__note').text()).toContain('800 / 1,000 输入 Token')
    wrapper.unmount()
  })

  it('does not divide serialized request bytes by a token window', async () => {
    chatStoreMock.contextUsedTokens = 836280
    chatStoreMock.contextMeasurement = 'protocol-utf8-upper-bound'
    chatStoreMock.contextWindowTokens = 1048576
    chatStoreMock.messages = [{id:'old',role:'assistant',content:'answer',contextMeasurement:'protocol-utf8-upper-bound',contextInputTokens:836280}]
    const {wrapper} = await mountPage('?workspace=chat')
    expect(wrapper.get('[aria-label="上下文用量"]').text()).not.toContain('80%')
    wrapper.unmount()
  })
  it('renders the server watermark without inferring it from the latest failed message', async () => {
    chatStoreMock.contextUsageState = {usedTokens:200000,maxTokens:1000000,measurement:'provider',source:'model'}
    chatStoreMock.messages = [{id:'failed',role:'assistant',content:'failed',chatExecutionState:'failed'}]
    const {wrapper} = await mountPage('?workspace=chat')
    const card = wrapper.get('[aria-label="上下文用量"]')
    expect(card.text()).toContain('上下文水位（最近实测）')
    expect(card.text()).toContain('20%')
    expect(card.text()).not.toContain('未知')
    wrapper.unmount()
  })
  it('labels an older measured context as historical after a newer turn failed without usage', async () => {
    chatStoreMock.contextUsedTokens = 207793
    chatStoreMock.contextWindowTokens = 1000000
    chatStoreMock.messages = [
      {id:'old',role:'assistant',content:'old',lastInputTokens:207000,lastOutputTokens:793},
      {id:'failed',role:'assistant',content:'failed',chatExecutionState:'failed'},
    ]
    const {wrapper} = await mountPage('?workspace=chat')
    const context = wrapper.get('[aria-label="上下文用量"]')
    expect(context.text()).toContain('当前上下文（未测量）')
    expect(context.text()).toContain('上次已测 208k Token（历史值）')
    expect(context.text()).toContain('当前占用未知')
    expect(context.text()).not.toContain('20%')
    expect(context.find('[role="progressbar"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('shows response stages with explicit request and turn timing scopes', async () => {
    chatStoreMock.messages = [{ id: 'timed', role: 'assistant', content: 'answer', latencyMs: 57000,
      responseTimings: { gatewayPrepareMs: 12, contextPreparationMs: 40, providerHeadersMs: 17000,
        providerFirstByteMs: 17100, providerConnectMs: 10, providerTlsMs: 20, providerUploadMs: 1,
        providerHeaderWaitMs: 16969, firstReasoningMs: 17200, firstContentMs: 24000 } }]
    const { wrapper } = await mountPage('?workspace=chat')
    const timing = wrapper.get('.chat-info-usage__timings')
    expect(timing.text()).toContain('响应耗时')
    expect(timing.text()).toContain('网关准备12 ms')
    expect(timing.text()).toContain('供应商首字节（最近请求）17.1 秒')
    expect(timing.text()).toContain('连接建立（最近请求）10 ms')
    expect(timing.text()).toContain('TLS 握手（最近请求）20 ms')
    expect(timing.text()).toContain('请求体发送（最近请求）1 ms')
    expect(timing.text()).toContain('首段正文（整轮）24.0 秒')
    expect(timing.text()).toContain('本轮服务端总耗时57.0 秒')
    expect(timing.text()).toContain('不能相加')
    wrapper.unmount()
  })

  it('separates the working budget from model capacity and exposes preparation timings', async () => {
    chatStoreMock.contextWindowTokens=1_000_000
    chatStoreMock.contextUsedTokens=200_000
    chatStoreMock.messages=[{id:'working',role:'assistant',content:'answer',projectionVersion:3,archivedItems:262,
      workingContext:{outputTokens:40000,workingSetTriggerTokens:65536,workingSetTargetTokens:40960,tokenMethod:'utf8-upper-bound'},
      responseTimings:{journalReadMs:5,httpClientBuildMs:1,firstProviderFirstByteMs:3000,browserFirstReceiveMs:3100}}]
    const {wrapper}=await mountPage('?workspace=chat')
    const budget=wrapper.get('[aria-label="工作上下文预算"]').text()
    expect(budget).toContain('40k'); expect(budget).toContain('66k 软触发预算')
    expect(budget).toContain('UTF-8 保守上界'); expect(budget).toContain('已覆盖 262 条')
    expect(budget).toContain('收缩目标'); expect(budget).toContain('41k')
    expect(wrapper.get('[aria-label="上下文用量"]').text()).toContain('20%')
    expect(wrapper.get('.chat-info-usage__timings').text()).toContain('HTTP 客户端构建1 ms')
    wrapper.unmount()
  })

  it('wires the context composition panel to the conversation and jumps on selection', async () => {
    chatStoreMock.messages = [
      { id: 31, role: 'user', content: '问题' },
      { id: 32, role: 'assistant', content: '回答', lastInputTokens: 120000, lastOutputTokens: 3000 }
    ] as Array<Record<string, unknown>>
    const { wrapper } = await mountPage('?workspace=chat')

    const panel = wrapper.findComponent({ name: 'ChatContextPanel' })
    expect(panel.exists()).toBe(true)
    expect(panel.props('messages')).toHaveLength(2)

    panel.vm.$emit('select-message', 32)
    await flushPromises()
    expect(HTMLElement.prototype.scrollTo).toHaveBeenCalledWith(expect.objectContaining({ behavior: 'smooth' }))
    expect(wrapper.get('.message-row[data-message-id="32"]').classes()).toContain('rail-flash')
    wrapper.unmount()
  })

  it('forwards the backend composition and jumps to the tool call behind an entry', async () => {
    chatStoreMock.contextCompositionState = {
      version: 1, unit: 'bytes-upper-bound',
      session: { units: 3000, buckets: [{ id: 'terminal', units: 3000, items: 1, entries: [
        { label: 'npm test', units: 3000, ref: { kind: 'tool', callId: 'call_tool', toolName: 'run_command' } }
      ] }] },
      rules: { units: 800, sections: [{ id: 'system', units: 800 }] }
    }
    chatStoreMock.messages = [
      { id: 41, role: 'user', content: '跑一下测试' },
      { id: 42, role: 'assistant', content: '完成', transcript: [
        { id: 'tool:call_tool', kind: 'tool', callId: 'call_tool', toolName: 'run_command', state: 'completed' }
      ] }
    ] as Array<Record<string, unknown>>
    const { wrapper } = await mountPage('?workspace=chat')

    const panel = wrapper.findComponent({ name: 'ChatContextPanel' })
    expect(panel.props('composition')).toMatchObject({ version: 1 })
    panel.vm.$emit('select-tool', { callId: 'call_tool', toolName: 'run_command' })
    await flushPromises()
    expect(HTMLElement.prototype.scrollTo).toHaveBeenCalledWith(expect.objectContaining({ behavior: 'smooth' }))
    expect(wrapper.get('.message-row[data-message-id="42"]').classes()).toContain('rail-flash')

    // An unknown call id is ignored rather than scrolling to an unrelated place.
    vi.mocked(HTMLElement.prototype.scrollTo).mockClear()
    panel.vm.$emit('select-tool', { callId: 'missing' })
    await flushPromises()
    expect(HTMLElement.prototype.scrollTo).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('follows the tail when a polling tool block joins the live transcript', async () => {
    chatStoreMock.messages=[{id:'polling',role:'assistant',content:'',transcript:[
      {id:'tool:a',kind:'tool',callId:'a',toolName:'get_command_output',state:'background'}]}]
    const {wrapper}=await mountPage('?workspace=chat')
    const scroller=wrapper.get('.messages').element as HTMLElement & {scrollTo: (options:{top:number}) => void}
    // 状态机只在容器真的可滚动、且已挂进 document 时才贴底；jsdom 默认两者都不满足。
    document.body.appendChild(wrapper.element)
    Object.defineProperty(scroller,'scrollHeight',{configurable:true,value:3000})
    Object.defineProperty(scroller,'clientHeight',{configurable:true,value:600})
    Object.defineProperty(scroller,'scrollTop',{configurable:true,value:1000})
    const scrollTo=vi.fn(scroller.scrollTo.bind(scroller))
    scroller.scrollTo=scrollTo
    chatStoreMock.messages[0]!.transcript!.push(
      {id:'tool:b',kind:'tool',callId:'b',toolName:'get_command_output',state:'background'})
    await flushPromises()
    await new Promise(resolve=>requestAnimationFrame(()=>resolve(null)))
    await flushPromises()
    expect(scrollTo).toHaveBeenCalled()
    const lastCall=scrollTo.mock.calls.at(-1)![0] as {top?:number}
    expect(typeof lastCall.top).toBe('number')
    wrapper.element.remove()
    wrapper.unmount()
  })

  it('offers the compact command while typing its prefix', async () => {
    const { wrapper } = await mountPage('?workspace=chat')
    await wrapper.get('.composer-card textarea').setValue('/co')
    const menu = wrapper.get('.composer-command-menu')
    expect(menu.text()).toContain('命令')
    expect(menu.get('.composer-command-menu__name').text()).toBe('/compact')
    await menu.get('.composer-command-menu__item').trigger('click')
    await flushPromises()
    expect(chatStoreMock.compactContext).toHaveBeenCalledOnce()
    expect(chatStoreMock.sendMessageStream).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('keeps ordinary Chat messages on sendMessageStream without launching a Mission', async () => {
    const { wrapper } = await mountPage('?workspace=chat')
    await wrapper.get('.composer-card textarea').setValue('普通对话')
    await wrapper.get('.composer-send').trigger('click')
    await flushPromises()
    expect(chatStoreMock.sendMessageStream).toHaveBeenCalledWith('普通对话', 'default', expect.any(Object), 'chat')
    expect(chatStoreMock.upgradeToWorkflow).not.toHaveBeenCalled()
    expect(chatStoreMock.startAgentRun).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('offers files, trace and terminal on the right dock for either execution target', async () => {
    const { wrapper } = await mountPage('?workspace=chat')
    await flushPromises()
    const labels = () => wrapper.findAll('.chat-info-dock__tabs button').map(button => button.text())
    const tab = (label: string) => wrapper.findAll('.chat-info-dock__tabs button').find(button => button.text() === label)!
    const active = () => wrapper.get('.chat-info-dock__tabs button[aria-selected="true"]').text()
    const mounted = (name: string) => wrapper.findComponent({ name })

    expect(labels()).toEqual(['信息', '历史', '命令与执行', '文件', '执行轨迹', '终端'])
    expect(active()).toContain('信息')
    expect(mounted('LocalFileExplorer').exists()).toBe(true)
    expect(mounted('GuestFileExplorer').exists()).toBe(false)
    expect(mounted('LocalTerminal').exists()).toBe(true)
    await tab('执行轨迹').trigger('click')
    expect(wrapper.get('[aria-label="执行轨迹"]').isVisible()).toBe(true)
    expect(active()).toContain('执行轨迹')
    expect(mounted('KernelTracePanel').attributes('target')).toBe('local')
    expect(mounted('GuestTerminal').exists()).toBe(false)

    chatStoreMock.workspaceTarget = 'rcore'
    await flushPromises()
    expect(labels()).toEqual(['信息', '历史', '命令与执行', '文件', '内核实验室', '协作拓扑', '内核轨迹', 'rCore 终端'])
    await tab('协作拓扑').trigger('click')
    expect(wrapper.get('[role="tabpanel"][aria-label="协作拓扑"]').isVisible()).toBe(true)
    await tab('文件').trigger('click')
    // 对话组与 Guest 组之间有一条分隔线；实验室页签带采样状态点。
    expect(wrapper.findAll('.chat-info-dock__tab-divider')).toHaveLength(1)
    expect(wrapper.find('.chat-info-dock__tab-dot').exists()).toBe(true)
    // 切到 rCore 落在文件页签，Guest 面板接管。
    expect(active()).toContain('文件')
    expect(mounted('GuestFileExplorer').exists()).toBe(true)
    expect(mounted('LocalFileExplorer').exists()).toBe(false)
    expect(mounted('GuestTerminal').exists()).toBe(true)
    expect(mounted('LocalTerminal').exists()).toBe(false)
    const guestFiles = wrapper.get<HTMLElement>('[role="tabpanel"][aria-label="Guest 文件预览"]')
    const guestTerminal = wrapper.get<HTMLElement>('[role="tabpanel"][aria-label="rCore 终端"]')
    const visiblePanels = () => [guestFiles, guestTerminal].filter(panel => panel.element.style.display !== 'none')
      .map(panel => panel.attributes('aria-label'))
    const terminalNode = mounted('GuestTerminal').element
    expect(guestFiles.element.contains(mounted('GuestFileExplorer').element)).toBe(true)
    expect(guestTerminal.element.contains(terminalNode)).toBe(true)
    expect(visiblePanels()).toEqual(['Guest 文件预览'])
    await tab('rCore 终端').trigger('click')
    expect(visiblePanels()).toEqual(['rCore 终端'])
    await tab('文件').trigger('click')
    expect(mounted('GuestTerminal').element).toBe(terminalNode)
    expect(visiblePanels()).toEqual(['Guest 文件预览'])
    await tab('内核轨迹').trigger('click')
    expect(wrapper.get('[aria-label="内核轨迹"]').isVisible()).toBe(true)
    expect(mounted('KernelTracePanel').attributes('target')).toBe('rcore')
    await tab('rCore 终端').trigger('click')
    expect(mounted('KernelTracePanel').exists()).toBe(false)
    await tab('内核实验室').trigger('click')
    expect(wrapper.get('[aria-label="内核实验室"]').isVisible()).toBe(true)
    expect(wrapper.get('[aria-label="rCore 终端"]').isVisible()).toBe(false)
    await tab('内核轨迹').trigger('click')

    chatStoreMock.workspaceTarget = 'local'
    await flushPromises()
    // 切回本机保留当前页签，只把面板换成本机视图。
    expect(labels()).toEqual(['信息', '历史', '命令与执行', '文件', '执行轨迹', '终端'])
    expect(active()).toContain('执行轨迹')
    expect(wrapper.get('[aria-label="执行轨迹"]').isVisible()).toBe(true)
    expect(mounted('KernelTracePanel').attributes('target')).toBe('local')
    expect(mounted('LocalFileExplorer').exists()).toBe(true)
    expect(mounted('GuestFileExplorer').exists()).toBe(false)
    wrapper.unmount()
  })
  it('restores a pending Conversation goal and explicitly resumes through the Store without inventing an operation ID', async () => {
    chatStoreMock.pendingMissionLaunch.mockReturnValue({ operationId: 'original', commandSnapshot: { semantics: { objective: '恢复原需求' } } } as any)
    chatStoreMock.resumeMissionLaunch.mockResolvedValue({ binding: binding('conversation_1', 'run_1') })
    const { wrapper, router } = await mountPage()
    expect((wrapper.get('.composer-card textarea').element as HTMLTextAreaElement).value).toBe('恢复原需求')
    await wrapper.findAll('button').find(button => button.text() === '核对并恢复原提交')!.trigger('click')
    await flushPromises()
    expect(chatStoreMock.resumeMissionLaunch).toHaveBeenCalledWith('conversation_1')
    expect(chatStoreMock.startAgentRun).not.toHaveBeenCalled()
    expect(router.currentRoute.value.query.runId).toBe('run_1')
    wrapper.unmount()
  })

  afterEach(() => {
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })

  it('starts a clean Agent draft without restoring the previous history Run', async () => {
    chatStoreMock.workflowBindings.conversation_1 = [binding('conversation_1', 'run_history', 'completed')]
    vi.mocked(workflowApi.getWorkflowProgress).mockResolvedValue(progress({
      runId: 'run_history',
      taskId: 'task_run_history',
      status: 'completed',
      phase: 'completed'
    }))
    vi.mocked(agentosApi.getWorkflowRun).mockResolvedValue(run('run_history'))
    vi.mocked(agentosApi.getAcgView).mockResolvedValue(acg('run_history'))

    const { wrapper, router } = await mountPage('?workspace=agent&contextId=conversation_1&runId=run_history')
    await flushPromises()
    const previousDraftId = localStorage.getItem('chat.workflow_draft_conversation_id')

    expect(wrapper.find('.workflow-history-detail').exists()).toBe(true)
    window.dispatchEvent(new Event('chat-new-conversation'))
    await flushPromises()

    expect(router.currentRoute.value.query).toEqual({ workspace: 'chat' })
    expect(wrapper.find('.workflow-history-detail').exists()).toBe(false)
    expect(wrapper.get('.chat-panel').classes()).toContain('hero-mode')
    expect(localStorage.getItem('chat.workflow_draft_conversation_id')).not.toBe(previousDraftId)
    expect(chatStoreMock.startAgentRun).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('switches conversation polling without allowing the old Run to overwrite the new one', async () => {
    chatStoreMock.workflowBindings.conversation_1 = [binding('conversation_1', 'run_1')]
    chatStoreMock.workflowBindings.conversation_2 = [binding('conversation_2', 'run_2')]
    let resolveOldProgress!: (value: WorkflowProgress) => void
    const oldProgress = new Promise<WorkflowProgress>(resolve => { resolveOldProgress = resolve })
    vi.mocked(agentosApi.getWorkflowRun).mockImplementation(async runId => ({ ...run(runId), status: 'running' }))
    vi.mocked(workflowApi.getWorkflowProgress).mockImplementation(runId => runId === 'run_1' ? oldProgress : Promise.resolve(progress({
      runId, taskId: `task_${runId}`, percent: 40, phase: 'executing'
    })))
    const { wrapper, router } = await mountPage()
    expect(workflowApi.getWorkflowProgress).toHaveBeenCalledWith('run_1', expect.any(Object))
    vi.mocked(workflowApi.getWorkflowProgress).mockClear()
    await router.push('/chat?workspace=agent&contextId=conversation_2')
    await flushPromises()

    expect(workflowApi.getWorkflowProgress).toHaveBeenCalledWith('run_2', expect.any(Object))
    expect(wrapper.findComponent(WorkflowProgressBar).props('progress')).toEqual(expect.objectContaining({ runId: 'run_2' }))
    resolveOldProgress(progress({ runId: 'run_1', taskId: 'task_run_1', percent: null, phase: 'planning' }))
    await flushPromises()
    expect(wrapper.findComponent(WorkflowProgressBar).props('progress')).toEqual(expect.objectContaining({ runId: 'run_2' }))
    expect(chatStoreMock.startAgentRun).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('treats an explicit history runId as authoritative over a stale conversation binding', async () => {
    chatStoreMock.workflowBindings.conversation_1 = [binding('conversation_1', 'run_old')]
    vi.mocked(workflowApi.getWorkflowProgress).mockImplementation(runId => Promise.resolve(progress({
      runId,
      taskId: `task_${runId}`
    })))
    vi.mocked(agentosApi.getWorkflowRun).mockImplementation(runId => Promise.resolve(run(runId)))
    vi.mocked(agentosApi.getAcgView).mockImplementation(runId => Promise.resolve(acg(runId)))

    const { wrapper, router } = await mountPage('?workspace=agent&contextId=conversation_1&runId=run_selected')
    await flushPromises()

    expect(workflowApi.getWorkflowProgress).toHaveBeenCalledWith('run_selected', expect.any(Object))
    expect(agentosApi.getAcgView).toHaveBeenCalledWith('run_selected', expect.any(Object))
    expect(router.currentRoute.value.query.runId).toBe('run_selected')
    wrapper.unmount()
  })

  it('renders the saved task input and final deliverable when an Agent history run has no chat messages', async () => {
    vi.mocked(agentosApi.getWorkflowRun).mockResolvedValue({
      ...run('run_history'),
      domain: 'general',
      workflowId: 'native_acg_runtime_v1',
      input: { userIntent: '审查软件开发合同并生成可追溯报告' },
      steps: [{
        stepId: 'report_generate',
        name: '生成报告',
        agentName: 'Report Agent',
        status: 'completed',
        output: {
          artifact: {
            artifactId: 'artifact_history',
            type: 'report',
            title: '合同审查报告',
            mediaType: 'text/markdown',
            content: '# 合同审查报告',
            structuredData: { executiveSummary: '发现高风险条款。' }
          }
        }
      }]
    })
    vi.mocked(agentosApi.getAcgView).mockResolvedValue({
      ...acg('run_history'),
      finalArtifacts: [{
        artifactId: 'legacy_projection',
        type: 'report',
        title: 'Workflow final report',
        mediaType: 'text/markdown',
        content: '# Legacy report',
        structuredData: {},
        legacy: true
      }],
      finalReport: null
    })
    vi.mocked(workflowApi.getWorkflowProgress).mockResolvedValue(progress({
      runId: 'run_history',
      taskId: 'task_run_history',
      status: 'completed',
      phase: 'completed',
      totalSteps: 1,
      completedSteps: 1
    }))

    const { wrapper } = await mountPage('?workspace=agent&runId=run_history')
    await flushPromises()

    expect(wrapper.get('.workflow-history-detail').text()).toContain('任务原文不属于运行状态')
    const artifactPanel = wrapper.findComponent({ name: 'GenericArtifactPanel' })
    expect(artifactPanel.props('stepOutputs')).toHaveLength(0)
    expect(artifactPanel.props('finalArtifacts')).toEqual([
      expect.objectContaining({ artifactId: 'legacy_projection', content: '# Legacy report' })
    ])
    expect(chatStoreMock.messages).toHaveLength(0)
    wrapper.unmount()
  })

  it('ends the loading state and retries after both history detail requests fail', async () => {
    vi.mocked(agentosApi.getWorkflowRun).mockRejectedValue(new Error('detail unavailable'))
    vi.mocked(agentosApi.getAcgView).mockRejectedValue(new Error('projection unavailable'))
    vi.mocked(workflowApi.getWorkflowProgress).mockResolvedValue(progress({
      runId: 'run_retry',
      taskId: 'task_run_retry',
      status: 'completed',
      phase: 'completed'
    }))

    const { wrapper } = await mountPage('?workspace=agent&runId=run_retry')
    await flushPromises()

    expect(wrapper.find('.workflow-history-loading').text()).toContain('重新加载')
    expect(wrapper.findComponent({ name: 'BrandEmpty' }).props('title')).toBe('任务详情暂时未能加载')
    expect(wrapper.findComponent({ name: 'BrandLoader' }).exists()).toBe(false)
    expect(wrapper.text()).not.toContain('正在恢复任务详情')

    vi.mocked(agentosApi.getWorkflowRun).mockResolvedValue(run('run_retry'))
    vi.mocked(agentosApi.getAcgView).mockResolvedValue(acg('run_retry'))
    await wrapper.get('.workflow-history-loading button').trigger('click')
    await flushPromises()

    expect(wrapper.find('.workflow-history-loading').exists()).toBe(false)
    expect(wrapper.findComponent({ name: 'GenericArtifactPanel' }).exists()).toBe(true)
    wrapper.unmount()
  })

  it('marks a restored binding invalid on 404 without creating a new Run', async () => {
    chatStoreMock.workflowBindings.conversation_1 = [binding('conversation_1', 'run_missing')]
    vi.mocked(workflowApi.getWorkflowProgress).mockRejectedValue({ response: { status: 404 } })
    const { wrapper } = await mountPage()
    await flushPromises()

    expect(wrapper.findComponent(WorkflowProgressBar).props('syncError')).toContain('不存在或当前账户无权访问')
    expect(chatStoreMock.markWorkflowBindingInvalid).toHaveBeenCalledWith('conversation_1', 'run_missing')
    expect(chatStoreMock.startAgentRun).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('loads terminal Run/ACG exactly once and does not cancel the backend on unmount', async () => {
    chatStoreMock.workflowBindings.conversation_1 = [binding('conversation_1', 'run_1')]
    vi.mocked(workflowApi.getWorkflowProgress).mockResolvedValue(progress({
      phase: 'completed', status: 'completed', percent: 100, totalSteps: 4, completedSteps: 4
    }))
    const { wrapper } = await mountPage()
    await flushPromises()

    expect(agentosApi.getWorkflowRun).toHaveBeenCalledTimes(1)
    expect(agentosApi.getAcgView).toHaveBeenCalledTimes(1)
    wrapper.unmount()
    expect(agentosApi.getWorkflowRun).toHaveBeenCalledTimes(1)
  })

  const dispatchRun = (): WorkflowRun => ({ ...run(), status: 'pending', runtimeRevision: 7,
    actionCapabilities: capabilitiesFixture('run_1', 'mission_run_1', 'pending', 7,
      { canExecuteFormalAction: true, formalActions: ['dispatch'] }),
    formalControl: { status: 'ACTIVATED', permitStatus: 'ISSUED', permitId: 'permit',
      dispatchEnabled: true, dispatchEligible: true, graphId: 'graph', graphVersion: 1 } })
  const dispatchPage = async () => {
    chatStoreMock.workflowBindings.conversation_1 = [binding('conversation_1', 'run_1')]
    vi.mocked(agentosApi.getWorkflowRun).mockResolvedValue(dispatchRun())
    return mountPage('?workspace=chat&contextId=conversation_1&runId=run_1&missionId=mission_run_1')
  }
  const clickDispatch = async (wrapper: VueWrapper) => {
    await wrapper.get('.formal-control__primary').trigger('click'); await flushPromises()
  }
  it.each(['pending', 'running'] as const)('does not infer a handoff from Permit/eligibility or status %s', async status => {
    const page = await dispatchPage()
    vi.mocked(agentosApi.getWorkflowRun).mockResolvedValue({ ...dispatchRun(), status })
    await page.wrapper.get('.formal-control header button').trigger('click'); await flushPromises()
    expect(page.wrapper.text()).not.toContain('是否切换到 Workbench')
    expect(page.router.currentRoute.value.path).toBe('/chat'); page.wrapper.unmount()
  })
  it.each(['ACCEPTED', 'IDEMPOTENT_REPLAY'])('offers an optional verified handoff after %s, once per Dispatch', async status => {
    const post = vi.spyOn(agentosApi, 'submitFormalControl').mockImplementation(async (_m, _r, _a, command) =>
      ({ operationId: command.operationId, status, dispatchId: 'dispatch-1' }))
    const { wrapper, router } = await dispatchPage()
    await clickDispatch(wrapper)
    expect(wrapper.text()).toContain('是否切换到 Workbench')
    expect(router.currentRoute.value.path).toBe('/chat')
    await wrapper.findAll('button').find(b => b.text() === '稍后')!.trigger('click')
    expect(router.currentRoute.value.path).toBe('/chat')
    expect(wrapper.text()).not.toContain('是否切换到 Workbench')
    expect(wrapper.text()).toContain('打开所选 Run 的 Workbench')
    wrapper.unmount()
    const reopened = await dispatchPage(); expect(reopened.wrapper.text()).toContain('打开所选 Run 的 Workbench')
    expect(post).toHaveBeenCalledTimes(1)
    await clickDispatch(reopened.wrapper)
    expect(reopened.wrapper.text()).not.toContain('是否切换到 Workbench')
    expect(post).toHaveBeenCalledTimes(2) // Explicit replay click, never refresh/remount dispatch.
    expect(post.mock.calls[0][3]).toEqual(post.mock.calls[1][3]); reopened.wrapper.unmount()
  })
  it.each([false, true])('validates backend ownership before entering Workbench (wrong owner=%s)', async wrong => {
    vi.spyOn(agentosApi, 'submitFormalControl').mockImplementation(async (_m, _r, _a, command) =>
      ({ operationId: command.operationId, status: 'ACCEPTED', dispatchId: 'dispatch-2' }))
    const { wrapper, router } = await dispatchPage()
    router.addRoute({ path: '/agentos/missions/:missionId/workspace', component: { template: '<div />' } })
    chatStoreMock.messages.push({ id: 'kept', role: 'user', content: 'original conversation' })
    await clickDispatch(wrapper)
    vi.mocked(agentosApi.getWorkflowRun).mockResolvedValue({ ...dispatchRun(), missionId: wrong ? 'foreign' : 'mission_run_1' })
    await wrapper.findAll('button').find(b => b.text() === '进入 Workbench')!.trigger('click'); await flushPromises()
    expect(router.currentRoute.value.path).toBe(wrong ? '/chat' : '/agentos/missions/mission_run_1/workspace')
    if (wrong) expect(wrapper.text()).toContain('无法验证')
    else expect(router.currentRoute.value.query.runId).toBe('run_1')
    expect(chatStoreMock.messages[0].content).toBe('original conversation'); wrapper.unmount()
  })
  it('never shows an obsolete Conversation Dispatch receipt in a newly selected Conversation', async () => {
    let finish!: (value: any) => void
    const post = vi.spyOn(agentosApi, 'submitFormalControl').mockImplementation(() => new Promise(resolve => { finish = resolve }))
    const { wrapper, router } = await dispatchPage()
    await wrapper.get('.formal-control__primary').trigger('click')
    await router.push('/chat?workspace=chat&contextId=conversation_B'); await flushPromises()
    finish({ operationId: post.mock.calls[0][3].operationId, status: 'ACCEPTED', dispatchId: 'late' }); await flushPromises()
    expect(wrapper.text()).not.toContain('是否切换到 Workbench')
    expect(router.currentRoute.value.query.contextId).toBe('conversation_B'); wrapper.unmount()
  })
})

<!-- OScode — 保留原生 Chat 的文件修改、终端与工具审批链路 -->
<template>
  <div class="chat-view detail-interface">
    <div
      ref="chatMainRef"
      class="chat-main"
      :class="[
        {
          'hero-settling': !heroSettled
        }
      ]"
      :style="{ '--composer-clearance': `${composerReservedSpace}px` }"
    >
      <section
        ref="chatPanelRef"
        class="chat-panel"
        :class="{ 'hero-mode': showHeroMode, 'has-minimap': minimapGutterVisible }"
        :style="{ '--hero-scale': heroScale }"
        :aria-busy="isLoadingConversation || isStreamingChat"
      >
        <header class="chat-workspace-header">
          <el-icon aria-hidden="true"><ChatDotRound /></el-icon>
          <span>{{ conversationInfo.title }}</span>
        </header>
        <div class="messages-shell" ref="messagesShellRef">
          <div class="messages overlay-scrollbar-host" ref="messagesRef" data-scrollable>
          <div v-if="showHeroMode" class="empty-state">
            <div
              ref="heroLogoFieldRef"
              class="hero-logo-field"
              :class="{ 'is-pressed': heroLogoPressed, 'is-fullbleed-art': activePack.id === 'ink' }"
              aria-hidden="true"
              @pointermove="handleHeroLogoPointerMove"
              @pointerleave="handleHeroLogoPointerLeave"
              @pointerdown="handleHeroLogoPointerDown"
              @pointerup="handleHeroLogoPointerUp"
              @pointercancel="handleHeroLogoPointerUp"
            >
              <svg class="hero-logo-filter-defs" aria-hidden="true" focusable="false">
                <defs>
                  <filter id="hero-logo-fluid" x="-24%" y="-24%" width="148%" height="148%" color-interpolation-filters="sRGB">
                    <feTurbulence
                      ref="heroLogoTurbulenceRef"
                      type="fractalNoise"
                      baseFrequency="0.012 0.018"
                      numOctaves="2"
                      seed="11"
                      result="hero-logo-noise"
                    />
                    <feDisplacementMap
                      ref="heroLogoDisplacementRef"
                      in="SourceGraphic"
                      in2="hero-logo-noise"
                      scale="0"
                      xChannelSelector="R"
                      yChannelSelector="B"
                    />
                  </filter>
                </defs>
              </svg>
              <img class="hero-watermark" :src="activePack.mark" alt="" />
            </div>
            <h2 class="hero-greeting">{{ heroGreeting }}</h2>
          </div>

          <section v-else-if="showWorkflowHistoryDetail" class="workflow-history-detail" aria-label="协作任务详情">
            <div v-if="!activeWorkflowRun" class="workflow-history-loading" :class="{ 'is-error': workflowResultState === 'error' || workflowResultState === 'partial' }">
              <BrandLoader v-if="workflowResultState === 'loading' || workflowResultState === 'idle'" :size="56" title="正在恢复任务详情…" />
              <template v-else>
                <BrandEmpty :size="56" title="任务详情暂时未能加载" :text="workflowResultError || '请重新加载任务详情。'" />
                <button type="button" @click="retryWorkflowHistoryDetail">重新加载</button>
              </template>
            </div>
            <template v-else>
              <div v-if="workflowResultState === 'partial'" class="workflow-history-partial" role="status">
                <span>{{ workflowResultError }}</span>
                <button type="button" @click="retryWorkflowHistoryDetail">补充加载</button>
              </div>
              <article class="workflow-history-request">
                <header>
                  <div>
                    <span class="workflow-history-eyebrow">历史任务输入</span>
                    <h3>{{ workflowHistoryTitle }}</h3>
                  </div>
                  <div class="workflow-history-identity">
                    <span>{{ activeWorkflowRun.workflowId }}</span>
                    <code>{{ activeWorkflowRun.runId }}</code>
                  </div>
                </header>
                <pre>{{ workflowHistoryInput }}</pre>
              </article>

              <GenericArtifactPanel
                :step-outputs="workflowHistoryStepOutputs"
                :final-artifacts="workflowHistoryFinalArtifacts"
                :final-report="workflowHistoryFinalReport"
                :status="activeWorkflowStatus"
              />
            </template>
          </section>

          <TransitionGroup v-else name="list-item" tag="div" class="message-list">
            <div
              v-for="msg in chatStore.messages"
              :key="msg.id"
              class="message-row"
              :class="[msg.role, { 'rail-flash': minimapFlashMessageId === msg.id }]"
              :data-message-id="String(msg.id)"
              :data-role="msg.role"
            >
              <MessageBubble
                :message="{
                  id: msg.id,
                  role: msg.role,
                  content: msg.content || '',
                  transcript: msg.transcript,
                  createdAt: msg.createdAt || (msg.timestamp ? new Date(msg.timestamp) : new Date()),
                  confidence: msg.confidence,
                  fileUrl: msg.fileUrl,
                  tokensUsed: msg.tokensUsed,
                  sources: msg.sources,
                  reasoningPath: msg.reasoningPath,
                  modelInfo: msg.modelInfo,
                  thinkingState: msg.thinkingState,
                  streamError: msg.streamError,
                  streamActivity: msg.streamActivity,
                  streamPhase: msg.streamPhase,
                  phaseStartedAt: msg.phaseStartedAt,
                  lastProviderActivityAt: msg.lastProviderActivityAt,
                  lastHeartbeatAt: msg.lastHeartbeatAt,
                  thinkingDurationMs: msg.thinkingDurationMs,
                  reasoningContent: msg.reasoningContent,
                  reasoningTruncated: msg.reasoningTruncated,
                  requestedThinkingMode: msg.requestedThinkingMode,
                  effectiveThinkingMode: msg.effectiveThinkingMode,
                  effectiveReasoningEffort: msg.effectiveReasoningEffort,
                  reasoningTokens: msg.reasoningTokens,
                  executionSummary: msg.executionSummary
                }"
              />
            </div>
          </TransitionGroup>
          </div>
          <!-- 自绘 overlay 滚动条（OpenCode ScrollView 同款），挂在 messages-shell 上 -->
          <OverlayScrollbar :container="messagesRef" :mount="messagesShellRef" />
        </div>

        <div ref="composerRef" class="composer" :style="{ bottom: composerDockOffset }">
          <Transition name="scroll-bottom-pop">
            <button
              v-if="showScrollToBottom"
              class="scroll-to-bottom"
              data-testid="chat-scroll-to-bottom"
              type="button"
              aria-label="回到底部"
              :title="pendingMessageCount > 0 ? `回到底部（${pendingMessageCount} 条新消息）` : '回到底部'"
              @click="handleScrollToBottom"
            >
              <el-icon aria-hidden="true"><ArrowDown /></el-icon>
              <span v-if="pendingMessageCount > 0" class="scroll-to-bottom__badge" aria-hidden="true">{{ pendingMessageCount }}</span>
            </button>
          </Transition>
          <div v-if="isSubmittingWorkflow || activeWorkflowRunId" class="chat-workflow-progress">
            <WorkflowProgressBar
              :progress="lifecycle.progress"
              :loading="isSubmittingWorkflow || workflowProgressState.isLoading.value"
              :sync-error="workflowProgressState.syncError.value || (lifecycle.synchronizationState !== 'SYNCED' ? '运行状态正在核对' : null)"
              :lifecycle-label="lifecycle.phaseLabel"
              :lifecycle-phase="lifecycle.phase"
              :progress-observation-state="lifecycle.progressObservationState"
              variant="compact"
            />
            <AgentOsRunSummaryCard
              :lifecycle="lifecycle"
              :progress="workflowProgressState.progress.value"
              :run="activeWorkflowRun"
              :view="activeAcgView"
              :events="activeAcgAuditEvents"
            />
            <p v-if="deliveryStatus !== 'NOT_COMPLETE'" role="status">{{ deliveryStatus === 'READY'
              ? '任务已完成，交付物已登记。' : deliveryStatus === 'MISSING'
              ? '任务已完成，但没有发现可验证的最终交付物。' : '任务已完成，交付物登记状态暂不可验证。' }}</p>
            <button v-if="deliveryStatus === 'READY'" type="button" :disabled="handoffPending" @click="enterSelectedWorkbench(true)">查看交付物</button>
            <label v-if="navigationBindings.length > 1">选择 Run
              <select aria-label="选择任务 Run" :value="activeWorkflowRunId || ''" @change="selectNavigationRun">
                <option v-for="binding in navigationBindings" :key="binding.runId" :value="binding.runId">{{ binding.runId }}</option>
              </select>
            </label>
            <button v-if="verifiedNavigationRun" type="button" :disabled="handoffPending" @click="enterSelectedWorkbench()">打开所选 Run 的 Workbench</button>
            <p v-if="handoffError" role="alert">{{ handoffError }}</p>
          </div>

          <p v-if="workflowStartError" class="chat-workflow-error" role="alert">
            {{ workflowStartError }}
          </p>

          <FormalExecutionControls
            v-if="chatFormalRun"
            :key="`${currentConversationId}:${chatFormalRun.runId}`"
            :run="chatFormalRun" :run-id="chatFormalRun.runId" :mission-id="chatFormalRun.missionId"
            :historical="chatFormalHistorical" :can-cancel="false" :cancel-pending="false" embedded
            @refresh="handleChatReviewConflict" @succeeded="handleFormalSucceeded"
          />
          <div v-if="dispatchPrompt" role="status" class="chat-workflow-progress">
            <p>任务已正式派发，服务端已接受执行命令。是否切换到 Workbench 查看运行过程？</p>
            <button type="button" :disabled="handoffPending" @click="enterDispatchedWorkbench">进入 Workbench</button>
            <button type="button" @click="dispatchPrompt = null">稍后</button>
          </div>
          <WorkflowReviewPanel
            v-if="!chatFormalRun && activeWorkflowRunId && activeWorkflowStatus === 'waiting_review'"
            class="chat-workflow-review"
            :run-id="activeWorkflowRunId"
            :progress="workflowProgressState.progress.value"
            :run="activeWorkflowRun"
            compact
            @reviewed="handleChatWorkflowReviewed"
            @conflict="handleChatReviewConflict"
          />

          <div
            v-if="activeWorkflowRunId"
            class="workflow-run-strip"
            :class="activeWorkflowStatus"
          >
            <span class="workflow-run-strip__state">
              <span class="workflow-run-strip__dot" aria-hidden="true"></span>
              {{ activeWorkflowStatusLabel }}
            </span>
            <code :title="activeWorkflowRunId">{{ activeWorkflowRunId }}</code>
            <span class="workflow-run-strip__workflow">{{ activeWorkflowRun?.workflowId || activeWorkflowBinding?.workflowId || 'WorkflowRun' }}</span>
            <div class="workflow-run-strip__actions">
              <button type="button" @click="openActiveWorkflowOperations">
                <span>查看 ACG</span>
                <el-icon><DArrowRight /></el-icon>
              </button>
              <button type="button" @click="openActiveWorkflowConsole">
                <span>运行控制</span>
                <el-icon><DArrowRight /></el-icon>
              </button>
            </div>
          </div>

          <div class="composer-missions" :class="{ 'is-conversation': !showHeroMode }">
            <button v-if="pendingLaunchForView" type="button" :disabled="isSubmittingWorkflow" @click="resumePendingConversationLaunch">核对并恢复原提交</button>
            <NativeWorkspacePicker v-model:target="chatStore.workspaceTarget"
              :switch-locked="loading || isStreamingChat" class="composer-missions__workspace" />
          </div>

          <!-- Slash-command panel floating above the composer, per the Codex/ZCode reference. -->
          <Transition name="command-menu-pop">
            <div
              v-if="showCompactCommand && !loading"
              class="composer-command-menu"
              role="menu"
              aria-label="可用命令"
            >
              <div class="composer-command-menu__header">命令</div>
              <button
                type="button"
                role="menuitem"
                class="composer-command-menu__item"
                @click="runCompactCommand"
              >
                <span class="composer-command-menu__name">/compact</span>
                <span class="composer-command-menu__desc">压缩当前对话上下文</span>
              </button>
         
            </div>
          </Transition>

          <div class="composer-card">
            <el-input
              v-model="inputText"
              type="textarea"
              :rows="1"
              :autosize="{ minRows: 1, maxRows: 6 }"
              resize="none"
              :placeholder="$t('chat.conversationPlaceholder')"
              @keydown="handleKeydown"
            />
            <!-- Codex-style compaction status row, docked above the composer footer. -->
            <div
              v-if="chatStore.compactionStatus"
              class="compaction-row"
              :class="`is-${chatStore.compactionStatus.kind}`"
              role="status"
              aria-live="polite"
            >
              <span class="compaction-row__icon" aria-hidden="true">
                <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor"
                  stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round">
                  <path d="M3 2.8h10" />
                  <path d="M3 13.2h10" />
                  <path d="M5.6 5.2 8 7.6l2.4-2.4" />
                  <path d="M5.6 10.8 8 8.4l2.4 2.4" />
                </svg>
              </span>
              <span class="compaction-row__body">
                <span class="compaction-row__title">{{ chatStore.compactionStatus.title }}</span>
                <span v-if="chatStore.compactionStatus.detail" class="compaction-row__detail">{{ chatStore.compactionStatus.detail }}</span>
              </span>
            </div>
              <OScodeInbox v-if="chatStore.workspaceTarget !== 'rcore'" ref="inboxRef" :context-id="chatStore.contextId" :busy="isStreamingChat" :draft="inputText" :approval-mode="chatStore.approvalMode"
                @accepted="text => { if (inputText.trim() === text) inputText = '' }"
                @edit="text => { inputText = text }"
                @execution-changed="refreshQueuedExecution" />
              <div class="composer-footer">
                <div class="left-actions">
                <div ref="composerToolsAnchorRef" class="composer-tools-anchor">
                  <button
                    class="composer-icon-action composer-tools-toggle"
                    :class="{ active: composerToolsOpen }"
                    type="button"
                    aria-label="更多输入工具"
                    aria-haspopup="menu"
                    :aria-expanded="composerToolsOpen"
                    title="更多输入工具"
                    @click="toggleComposerTools"
                  >
                    <el-icon><Plus /></el-icon>
                  </button>
                  <Transition name="composer-tools-pop">
                    <div v-if="composerToolsOpen" class="composer-tools-menu" role="menu" aria-label="输入工具">
                      <button class="composer-tools-menu__item" type="button" role="menuitem" @click="openComposerFileManager">
                        <el-icon><UploadFilled /></el-icon>
                        <span>添加文件</span>
                      </button>
                      <div class="composer-tools-menu__runtime">
                        <span class="composer-tools-menu__label">模型设置</span>
                        <ModelRuntimeControls compact />
                      </div>
                    </div>
                  </Transition>
                </div>
                <PermissionSelector v-model="chatStore.approvalMode" />
                <el-tooltip v-if="contextUsage.visible" placement="top" :show-after="200">
                  <template #content>
                    <div class="context-usage-tip">
                      <div>{{ contextUsage.label }}</div>
                      <div>{{ contextUsage.hasUsage ? `${contextUsage.estimated ? '≈ ' : ''}${contextUsage.percent}%` : '用量待统计' }}</div>
                      <div>{{ contextUsage.usedLabel }} / {{ contextUsage.windowLabel }} Token</div>
                      <div v-if="chatStore.isStreaming && !contextUsage.estimated">每次模型调用返回用量后更新；工具运行期间保留最近统计。</div>
                      <div v-if="contextUsage.estimated">新消息会在此基础上追加。</div>
                    </div>
                  </template>
                  <button
                    class="context-usage"
                    :class="contextUsage.level"
                    type="button"
                    :title="contextUsage.label"
                  >
                    {{ contextUsage.hasUsage ? `${contextUsage.estimated ? '≈ ' : ''}${contextUsage.percent}%` : contextUsage.historicalNote ? '待统计' : contextUsage.windowLabel }}
                  </button>
                </el-tooltip>
              </div>
              <div class="right-actions">
                <ModelRuntimeControls composer />
                <span v-if="inputText.length" class="word-count" :class="{ warning: inputText.length > 500 }">
                  {{ inputText.length }} 字
                </span>
                <el-button v-if="inputText.length > 500" text @click="autoSegment">自动分段</el-button>
                <el-button
                  class="composer-send"
                  :class="{ 'is-stop': isStreamingChat }"
                  type="primary"
                  :disabled="isStreamingChat ? false : isSendDisabled"
                  :aria-label="isStreamingChat ? '停止生成' : '发送'"
                  :title="isStreamingChat ? '停止生成' : '发送'"
                  @click="isStreamingChat ? cancelMessageStream() : sendMessage()"
                >
                  <span v-if="isStreamingChat" class="composer-stop-square" aria-hidden="true"></span>
                  <el-icon v-else-if="!loading"><ArrowUp /></el-icon>
                  <el-icon v-else class="is-loading"><Loading /></el-icon>
                </el-button>
              </div>
            </div>
          </div>
        </div>

        <!-- 对话历史导航轨：复刻 pi-web ChatMinimap，位于聊天区右缘（信息栏左侧） -->
        <ChatMinimap
          :nodes="minimapNodes"
          :active-index="minimapActiveIndex"
          :visible="minimapGutterVisible && minimapRailVisible"
          :locked="minimapPreviewLocked"
          @toggle-lock="toggleMinimapPreviewLock"
          @select-turn="handleMinimapSelectTurn"
          @select-assistant="handleMinimapSelectAssistant"
          @select-heading="handleMinimapSelectHeading"
        />
      </section>

      <!-- Chat 模式右侧停靠信息栏：ZCode/DSH 式可拖宽、可收起、宽度持久化 -->
      <aside

        class="chat-info-dock"
        :class="{ collapsed: chatInfoRailVisible, resizing: chatInfoResizing, opening: chatInfoOpening }"
        :style="{ width: `${chatInfoDisplayWidth}px` }"
        aria-label="对话信息"
      >
        <div
          v-if="!chatInfoRailVisible"
          class="chat-info-dock__resizer"
          role="separator"
          aria-label="调整信息栏宽度"
          aria-orientation="vertical"
          :aria-valuemin="CHAT_INFO_MIN_WIDTH"
          :aria-valuemax="chatInfoMaxWidth"
          :aria-valuenow="effectiveChatInfoWidth"
          tabindex="0"
          title="拖动调整宽度，向右拖过最小宽度收起，双击恢复默认"
          @pointerdown="startChatInfoResize"
          @keydown="handleChatInfoResizeKeydown"
          @dblclick="resetChatInfoWidth"
        ><span aria-hidden="true"></span></div>

        <template v-if="!chatInfoRailVisible">
          <header class="chat-info-dock__header">
            <span class="chat-info-dock__eyebrow"><el-icon aria-hidden="true"><ChatDotRound /></el-icon>对话信息</span>
            <button
              type="button"
              class="chat-info-dock__collapse"
              aria-label="收起对话信息栏"
              title="收起对话信息栏"
              @click="setChatInfoCollapsed(true)"
            >
              <el-icon><DArrowRight /></el-icon>
            </button>
          </header>

          <!-- 顶部选择栏：与 Workbench RuntimeInspector 同款页签模式 -->
          <nav class="chat-info-dock__tabs" aria-label="对话信息分区" role="tablist">
            <template v-for="(tab, index) in chatInfoTabs" :key="tab.id">
              <i
                v-if="tabGroupChanged(index)"
                class="chat-info-dock__tab-divider"
                role="separator"
                aria-orientation="vertical"
              ></i>
              <button
                type="button"
                role="tab"
                :aria-selected="chatInfoTab === tab.id"
                :class="{ 'is-active': chatInfoTab === tab.id }"
                @click="chatInfoTab = tab.id"
              ><el-icon aria-hidden="true"><component :is="tab.icon" /></el-icon><span>{{ tab.label }}</span><i
                v-if="tab.id === 'lab'"
                class="chat-info-dock__tab-dot"
                :class="`is-${labStatus}`"
                :title="labStatusTitle"
                aria-hidden="true"
              ></i><span
                v-if="tab.id === 'work' && pendingWorkApprovalCount"
                class="chat-info-dock__tab-badge"
              >{{ pendingWorkApprovalCount }}</span></button>
            </template>
          </nav>

            <div v-show="chatInfoTab === 'info'" class="chat-info-card" role="tabpanel" aria-label="会话信息">
              <span class="chat-info-card__eyebrow">当前对话</span>
              <strong class="chat-info-card__title" :title="conversationInfo.title">{{ conversationInfo.title }}</strong>

              <div class="chat-info-card__metrics">
              <dl class="chat-info-card__overview">
                <div class="chat-info-card__row">
                  <dt>模型</dt>
                  <dd :title="conversationInfo.model">{{ conversationInfo.model }}</dd>
                </div>
                <div class="chat-info-card__row">
                  <dt>消息</dt>
                  <dd>{{ conversationInfo.messageLabel }}</dd>
                </div>
              </dl>

              <section v-if="contextUsage.visible" class="chat-info-usage__context" aria-label="上下文用量">
                <div class="chat-info-usage__heading"><span>{{ contextUsage.label }}</span><span class="chat-info-usage__tag">{{ contextUsage.historicalNote ? '未测量' : contextUsage.estimated ? '估算' : '容量' }}</span></div>
                <div class="chat-info-usage__reading">
                  <strong>{{ contextUsage.hasUsage ? `${contextUsage.estimated ? '≈ ' : ''}${contextUsage.percent}%` : '待统计' }}</strong>
                  <span>{{ contextUsage.hasUsage ? `${contextUsage.usedLabel} / ${contextUsage.windowLabel} Token` : `窗口 ${contextUsage.windowLabel} Token` }}</span>
                </div>
                <div v-if="contextUsage.hasUsage" class="chat-info-usage__track" :class="contextUsage.level" role="progressbar"
                  :aria-label="contextUsage.label" :aria-valuenow="contextUsage.percent" :aria-valuemin="0" :aria-valuemax="100">
                  <span :style="{ width: `${contextUsage.percent}%` }"></span>
                </div>
                <div v-else class="chat-info-usage__track is-empty" aria-hidden="true"></div>
                <p v-if="contextUsage.historicalNote" class="chat-info-usage__measurement-note">{{ contextUsage.historicalNote }}</p>
              </section>

              <div class="chat-info-usage__grid">
                <section class="chat-info-usage__stat" aria-label="累计 Token">
                  <span>累计 Token</span><strong>{{ conversationInfo.tokensLabel }}</strong><small>对话内已记录的总用量</small>
                </section>
                <section class="chat-info-usage__stat" aria-label="缓存命中率">
                  <span>{{ cacheMetric.priorRound ? '上轮缓存命中率' : '缓存命中率' }}</span><strong :class="{ 'is-unavailable': !cacheMetric.available }">{{ cacheMetric.label }}</strong><small>{{ cacheMetric.scope }}</small>
                </section>
              </div>
              <p class="chat-info-usage__note" role="status">{{ cacheMetric.detail }}</p>
              <section v-if="workingSetUsage" class="chat-info-usage__context" aria-label="工作上下文预算">
                <div class="chat-info-usage__heading"><span>最近请求工作集</span><span class="chat-info-usage__tag">{{ workingSetUsage.method }}</span></div>
                <div class="chat-info-usage__reading"><strong>{{ workingSetUsage.used }}</strong><span>/ {{ workingSetUsage.trigger }} 软触发预算</span></div>
                <div v-if="workingSetUsage.ratio" class="chat-info-usage__track" :class="{ danger: workingSetUsage.over }" role="progressbar"
                  aria-label="最近请求工作集占软触发预算比例" :aria-valuenow="Math.min(workingSetUsage.ratio, 100)" :aria-valuemin="0" :aria-valuemax="100">
                  <span :style="{ width: `${Math.min(100, workingSetUsage.ratio)}%` }"></span>
                </div>
                <dl class="chat-info-usage__meta">
                  <div class="chat-info-card__row"><dt>收缩目标</dt><dd>{{ workingSetUsage.target }}</dd></div>
                  <div class="chat-info-card__row"><dt>协议记录</dt><dd>已覆盖 {{ latestAssistantMessage?.archivedItems || 0 }} 条</dd></div>
                  <div class="chat-info-card__row"><dt>整理版本</dt><dd>{{ latestAssistantMessage?.projectionVersion || 0 }} · 模型容量另列于上方</dd></div>
                </dl>
                <p v-if="workingSetUsage.failed" class="chat-info-usage__status is-danger" role="status">本次整理未完成，继续使用上次有效上下文。</p>
                <p v-else-if="workingSetUsage.over" class="chat-info-usage__status is-warning" role="status">当前工作集仍超过软预算，完整内容继续保留。</p>
              </section>
              <details v-if="responseTimingRows.length" class="chat-info-usage__timings">
                <summary>响应耗时</summary>
                <dl class="chat-info-card__overview">
                  <div v-for="row in responseTimingRows" :key="row.label" class="chat-info-card__row"><dt>{{ row.label }}</dt><dd>{{ row.value }}</dd></div>
                </dl>
                <p class="chat-info-usage__note">供应商耗时对应最近一次模型请求；首字节从该请求发出计时，首段内容从本轮 AI 服务准备开始计时，包含前面的等待，不能相加。</p>
              </details>

              <dl class="chat-info-card__timestamps">
                <div v-if="conversationInfo.createdAtLabel" class="chat-info-card__row">
                  <dt>开始</dt>
                  <dd>{{ conversationInfo.createdAtLabel }}</dd>
                </div>
                <div v-if="conversationInfo.updatedAtLabel" class="chat-info-card__row">
                  <dt>最近更新</dt>
                  <dd>{{ conversationInfo.updatedAtLabel }}</dd>
                </div>
              </dl>
              </div>

              <!-- 上下文构成：后端协议项分类 + 逐次实测水位；点击条目或柱子跳到对应工具输出或消息 -->
              <ChatContextPanel
                :messages="chatStore.messages"
                :composition="chatStore.contextCompositionState"
                @select-message="handleContextSelectMessage"
                @select-tool="handleContextSelectTool"
              />

              <template v-if="conversationInfo.sources.length">
                <div class="chat-info-card__rule" role="separator"></div>
                <p class="chat-info-card__section">来源 <span>{{ conversationInfo.sources.length }}</span></p>
                <ul class="chat-info-card__sources">
                  <li v-for="source in conversationInfo.sources" :key="source.key" :title="source.label">
                    <el-icon aria-hidden="true"><Link /></el-icon>
                    <span>{{ source.label }}</span>
                  </li>
                </ul>
              </template>
            </div>

            <!-- 历史：pi-web ChatMinimap 的轮次列表，常驻于对话信息栏，便于窄窗口与键盘访问 -->
            <div v-show="chatInfoTab === 'history'" class="chat-info-dock__files" role="tabpanel" aria-label="对话历史">
              <ChatHistoryPanel
                :nodes="minimapNodes"
                :active-index="minimapActiveIndex"
                :loading="isLoadingConversation"
                :visible="chatInfoTab === 'history'"
                @select-turn="handleMinimapSelectTurn"
                @select-assistant="handleMinimapSelectAssistant"
                @select-heading="handleMinimapSelectHeading"
              />
            </div>

            <!-- 命令/文件执行与审批（自主对话区迁入）：有待审批时切到此页签处理 -->
            <div v-show="chatInfoTab === 'work'" class="chat-info-dock__work" role="tabpanel" aria-label="命令与执行">
              <ConversationWorkFeed :items="conversationWorkItems" />
            </div>
            <!-- 文件 / 轨迹 / 终端：本机与 rCore 共用同一组页签，面板按执行目标切换 -->
            <div v-if="chatInfoTab === 'kernel'" class="chat-info-dock__files" role="tabpanel" :aria-label="guestTarget ? '内核轨迹' : '执行轨迹'">
              <KernelTracePanel :key="currentConversationId" :messages="chatStore.messages" :target="chatInfoTarget" />
            </div>
            <div v-if="guestTarget && chatInfoTab === 'team'" class="chat-info-dock__files" role="tabpanel" aria-label="协作拓扑">
              <GuestTeamTopology :key="currentConversationId" :messages="chatStore.messages" :streaming="isStreamingChat" />
            </div>
            <div v-if="guestTarget && chatInfoTab === 'lab'" class="chat-info-dock__files" role="tabpanel" aria-label="内核实验室">
              <KernelLab :messages="chatStore.messages" :p16-probe="p16Probe"
                @navigate="chatInfoTab = $event" @status="labStatus = $event" @run-probe="runP16GuestProbe" />
            </div>
            <!-- 切换执行目标时连同异步组件的挂载容器一起替换。切换页签时只隐藏，保留终端会话和文件预览。 -->
            <div v-show="chatInfoTab === 'terminal'" :key="guestTarget ? 'guest-terminal' : 'local-terminal'"
              class="chat-info-dock__files" role="tabpanel" :aria-label="guestTarget ? 'rCore 终端' : '终端'">
              <GuestTerminal v-if="guestTarget" :active="chatInfoTab === 'terminal'" />
              <LocalTerminal v-else :active="chatInfoTab === 'terminal'" />
            </div>
            <div v-show="chatInfoTab === 'files'" :key="guestTarget ? 'guest-files' : 'local-files'"
              class="chat-info-dock__files" role="tabpanel" :aria-label="guestTarget ? 'Guest 文件预览' : '工作区文件预览'">
              <GuestFileExplorer v-if="guestTarget" :active="chatInfoTab === 'files'" :streaming="isStreamingChat" />
              <LocalFileExplorer v-else :active="chatInfoTab === 'files'" :streaming="isStreamingChat" />
            </div>
        </template>

        <div v-else class="chat-info-dock__rail" title="向左拖动展开对话信息栏" @pointerdown="startChatInfoResize">
          <button
            type="button"
            class="chat-info-dock__expand"
            @pointerdown.stop
            :class="{ 'has-pending': pendingWorkApprovalCount }"
            :aria-label="pendingWorkApprovalCount ? `展开对话信息栏（${pendingWorkApprovalCount} 项待审批）` : '展开对话信息栏'"
            :title="pendingWorkApprovalCount ? `展开对话信息栏（${pendingWorkApprovalCount} 项待审批）` : '展开对话信息栏'"
            @click="setChatInfoCollapsed(false)"
          >
            <el-icon><DArrowLeft /></el-icon>
          </button>
        </div>
      </aside>
    </div>

    <footer class="chat-workspace-status" aria-label="对话状态">
      <span>{{ isStreamingChat ? '正在回复' : isLoadingConversation ? '正在加载对话' : 'OScode' }}</span>
      <span>{{ conversationInfo.messageLabel }}</span>
      <span class="chat-workspace-status__model">{{ conversationInfo.model }}</span>
    </footer>
    <FileManager v-model="showFileManager" @fileSelected="handleFileSelected" />
  </div>
</template>

<script setup lang="ts">
import { useHeroLogoMotion } from '@/features/chat/useHeroLogoMotion'
import { useChatMinimap } from '@/features/chat/useChatMinimap'
import { extractAttachment } from '@/features/chat/attachmentDraft'
import { computed, defineAsyncComponent, nextTick, onActivated, onDeactivated, onMounted, onUnmounted, ref, watch, type Component } from 'vue'
import { DOCK_RIGHT_DEFAULT, useDockedWorkspaceGeometry } from '@/composables/useDockedWorkspaceGeometry'
import axios from 'axios'
import { useI18n } from 'vue-i18n'
import { useRoute, useRouter } from 'vue-router'
import {
  ArrowDown,
  ArrowDownBold,
  ArrowUp,
  Clock,
  Cpu,
  ChatDotRound,
  DArrowLeft,
  DArrowRight,
  DataAnalysis,
  FolderOpened,
  InfoFilled,
  Link,
  Loading,
  Monitor,
  Operation,
  Plus,
  Share,
  UploadFilled
} from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import type { FileInfo } from '@/services/api/file'
import MessageBubble from '@/components/MessageBubble.vue'
import BrandEmpty from '@/components/common/BrandEmpty.vue'
import BrandLoader from '@/components/common/BrandLoader.vue'
import ChatMinimap from '@/components/ChatMinimap.vue'
import OverlayScrollbar from '@/components/OverlayScrollbar.vue'
import ChatHistoryPanel from '@/components/ChatHistoryPanel.vue'
import ChatContextPanel from '@/components/ChatContextPanel.vue'
import ConversationWorkFeed from '@/components/ConversationWorkFeed.vue'
const KernelLab = defineAsyncComponent(() => import('@/components/KernelLab.vue'))
const KernelTracePanel = defineAsyncComponent(() => import('@/components/KernelTracePanel.vue'))
// 工作区恢复可能早于懒加载结束。让占位节点留在各自的 tabpanel 内，不交给路由级 Suspense。
const GuestFileExplorer = defineAsyncComponent({ loader: () => import('@/components/GuestFileExplorer.vue'), suspensible: false })
const GuestTerminal = defineAsyncComponent({ loader: () => import('@/components/GuestTerminal.vue'), suspensible: false })
const LocalFileExplorer = defineAsyncComponent({ loader: () => import('@/components/LocalFileExplorer.vue'), suspensible: false })
const LocalTerminal = defineAsyncComponent({ loader: () => import('@/components/LocalTerminal.vue'), suspensible: false })
import ModelRuntimeControls from '@/components/ModelRuntimeControls.vue'
import OScodeInbox from '@/components/OScodeInbox.vue'
import PermissionSelector from '@/components/PermissionSelector.vue'
import NativeWorkspacePicker from '@/components/platform/NativeWorkspacePicker.vue'
import FormalExecutionControls from '@/components/workspace/FormalExecutionControls.vue'
import type { FormalOperationSuccess } from '@/features/acg/formalControl'
import { conversationWorkbenchTarget, withRunDeliverableIntent } from '@/features/workspace/navigation'
const FileManager = defineAsyncComponent(() => import('@/components/FileManager.vue').then(module => module.default))
const GuestTeamTopology = defineAsyncComponent(() => import('@/components/GuestTeamTopology.vue'))
import WorkflowProgressBar from '@/components/agentos/WorkflowProgressBar.vue'
const WorkflowReviewPanel = defineAsyncComponent(() => import('@/components/agentos/WorkflowReviewPanel.vue').then(module => module.default))
import AgentOsRunSummaryCard from '@/components/agentos/AgentOsRunSummaryCard.vue'
const RuntimeAuditTimeline = defineAsyncComponent(() => import('@/components/agentos/RuntimeAuditTimeline.vue').then(module => module.default))
const GenericArtifactPanel = defineAsyncComponent(() => import('@/features/acg/GenericArtifactPanel.vue').then(module => module.default))
import {
  agentosApi,
  type AcgView,
  type WorkflowRun
} from '@/services/api/agentos'
import type { WorkflowProgress } from '@/services/api/workflow'
import { workflowApi } from '@/services/api/workflow'
import { conversationApi, type Conversation } from '@/services/api/conversation'
import { useChatStore, type ChatWorkflowBinding, type Message } from '@/stores/chat'
import { conversationCacheMetric } from '@/features/chat/cacheMetrics'
import { normalizeExecutionSummary } from '@/features/chat/executionSummary'
import { useRunDelivery } from '@/composables/useRunDelivery'
import { useChatWorkflowPresentation } from '@/composables/useChatWorkflowPresentation'
import { useWorkflowProgress } from '@/composables/useWorkflowProgress'
import { setConversationWorkspace } from '@/utils/conversationWorkspace'
import { createTweenScroller } from '@/utils/smooth-scroll'
import { useAutoScroll } from '@/features/chat/useAutoScroll'
import { wasErrorUserNotified } from '@/utils/request'
import { plainMissionTitle } from '@/utils/missionTitle'
import { loadModelSettings } from '@/config/modelSettings'
import { belongsToConversation, contextQuery, conversationBindings, isTerminalRunStatus, runMatchesSelection, selectSessionRun } from '@/features/workspace/session'
import { useBrand } from '@/features/brand/useBrand'
import { useP16GuestProbe } from '@/features/chat/kernelLab/useP16GuestProbe'

const { t } = useI18n()
const route = useRoute()
const router = useRouter()
const { activePack } = useBrand()

const chatStore = useChatStore()
const createClientRequestId = (): string => {
  if (typeof crypto.randomUUID === 'function') return crypto.randomUUID()
  const bytes = crypto.getRandomValues(new Uint8Array(16))
  bytes[6] = (bytes[6] & 0x0f) | 0x40
  bytes[8] = (bytes[8] & 0x3f) | 0x80
  const hex = Array.from(bytes, byte => byte.toString(16).padStart(2, '0'))
  return `${hex.slice(0, 4).join('')}-${hex.slice(4, 6).join('')}-${hex.slice(6, 8).join('')}-${hex.slice(8, 10).join('')}-${hex.slice(10).join('')}`
}
const DRAFT_CONVERSATION_KEY = 'chat.workflow_draft_conversation_id'
const draftConversationId = ref(
  localStorage.getItem(DRAFT_CONVERSATION_KEY) || (route.query.contextId || route.query.runId || route.query.missionId || chatStore.contextId ? '' : `draft:${createClientRequestId()}`)
)
if (draftConversationId.value) localStorage.setItem(DRAFT_CONVERSATION_KEY, draftConversationId.value)
let sendingDraftId: string | null = null
let composerGeneration = 0
let viewActive = true
let viewSuspended = false
let savedScrollTop = 0
const isSameConversation = (owner: string, target: string) => owner === target || (
  Boolean(owner && target) && conversationBindings(chatStore.workflowBindings, owner)
    .some(binding => belongsToConversation(binding, target))
)
const isConversationVisible = (owner = currentConversationId.value) => {
  const visibleRoute = router.currentRoute.value
  if (!viewActive || visibleRoute.path !== '/chat' || visibleRoute.query.newConversation === '1') return false
  const context = typeof visibleRoute.query.contextId === 'string' ? visibleRoute.query.contextId.trim() : ''
  return isSameConversation(owner, currentConversationId.value)
    && isSameConversation(owner, context || chatStore.contextId || draftConversationId.value)
}
const ownsComposerRequest = (owner: string, generation: number) =>
  generation === composerGeneration && isSameConversation(owner, currentConversationId.value)
  && (router.currentRoute.value.path !== '/chat' || isConversationVisible(owner))
let selectedConversationId = ''
// A single read result is handed to the existing detail loader, avoiding a second GET on restoration.
let restoredRunDetail: WorkflowRun | null = null
const inputText = ref('')
const loading = ref(false)
const showFileManager = ref(false)
const isRecording = ref(false)
const messagesRef = ref<HTMLElement | null>(null)
/** overlay 滚动条拇指的挂载容器（messages-shell，position: relative）。 */
const messagesShellRef = ref<HTMLElement | null>(null)
const composerRef = ref<HTMLElement | null>(null)
const chatPanelRef = ref<HTMLElement | null>(null)
const chatMainRef = ref<HTMLElement | null>(null)
const {
  heroLogoFieldRef, heroLogoTurbulenceRef, heroLogoDisplacementRef, heroLogoPressed,
  handleHeroLogoPointerMove, handleHeroLogoPointerLeave, handleHeroLogoPointerDown, handleHeroLogoPointerUp
} = useHeroLogoMotion()
// —— Hero 区等比缩放 ——
// 设计基准：面板内容宽 960px 时 1:1 呈现（列宽 600px）。面板更窄（右侧信息栏展开、窗口缩小）
// 时按同一系数同步收窄列宽并缩小字号 / 内距 / 控件尺寸，避免「卡片只剩一条缝、footer 还按
// 原尺寸硬挤成两行」。系数下限 0.78，保证文案仍可读；上限 0.90 = 用户裁定欢迎块整体调小，
// 宽面板下不再呈现原始 1.0 尺寸。
const HERO_SCALE_BASE_WIDTH = 960
const HERO_SCALE_MIN = 0.78
const HERO_SCALE_MAX = 0.9
const heroScale = ref(HERO_SCALE_MAX)
let heroScaleObserver: ResizeObserver | null = null
let heroScaleFrame = 0
const measureHeroScale = () => {
  const width = chatPanelRef.value?.clientWidth || 0
  if (width <= 0) return
  const scale = Math.min(HERO_SCALE_MAX, Math.max(HERO_SCALE_MIN, width / HERO_SCALE_BASE_WIDTH))
  const next = Math.round(scale * 100) / 100
  if (Math.abs(next - heroScale.value) >= 0.01) heroScale.value = next
}
const scheduleHeroScaleMeasure = () => {
  if (heroScaleFrame) return
  heroScaleFrame = requestAnimationFrame(() => {
    heroScaleFrame = 0
    measureHeroScale()
  })
}
// —— 自动跟随滚动（OpenCode auto-scroll 同款状态机）——
// 流式增长时在 ResizeObserver 回调里同帧贴底，看不到「先跳上去再追回来」；
// 只有用户意图（滚轮上滚、选中文本）才暂停，滚到底自动恢复。
const autoScroll = useAutoScroll({
  container: messagesRef,
  working: () => chatStore.isStreaming,
  onUserInteracted: () => {
    // 用户接管：停掉回底补间，并清掉程序化标记（不重新判定，避免在 dispatch 内递归）。
    bottomTweener?.cancel()
    autoScroll.clearProgrammatic()
  }
})
const isNearBottom = computed(() => !autoScroll.userScrolled.value)
const pendingMessageCount = ref(0)
const WORKFLOW_PANEL_HEIGHT_KEY = 'chat.workflow_panel_height'
const WORKFLOW_PANEL_OPEN_KEY = 'chat.workflow_panel_open_v2'
const WORKFLOW_PANEL_DEFAULT_HEIGHT = 280
const WORKFLOW_PANEL_MIN_HEIGHT = 180
const CONTEXT_PANEL_HEIGHT_KEY = 'chat.context_panel_height'
const CONTEXT_PANEL_OPEN_KEY = 'chat.context_panel_open'
const CONTEXT_PANEL_DEFAULT_HEIGHT = 250
const CONTEXT_PANEL_MIN_HEIGHT = 170
const CONTEXT_PANEL_MAX_HEIGHT = 420
// —— Chat 模式右侧停靠信息栏（ZCode/DSH 式：拖宽 + 收起 + 持久化）——
// v2：登录默认收起；只有用户显式开关才落盘（待审批自动展开不写偏好）。
const CHAT_INFO_COLLAPSED_KEY = 'chat.chat_info_collapsed.v2'
const CHAT_INFO_WIDTH_KEY = 'chat.chat_info_width'
const CHAT_INFO_DEFAULT_WIDTH = DOCK_RIGHT_DEFAULT
const CHAT_INFO_MIN_WIDTH = 280
const CHAT_INFO_MAX_WIDTH = 960
// 收起态细条宽度：用户裁定从 44 收窄到 32，只保留展开按钮的通过性
const CHAT_INFO_COLLAPSED_WIDTH = 32
const CHAT_INFO_MIN_CONVERSATION_WIDTH = 560
// 窄窗口自动收起：信息栏最小宽 + 对话区保底宽都放不下时整体收起；回差 80 避免临界点反复开合。
const CHAT_INFO_COLLAPSE_MAIN_WIDTH = CHAT_INFO_MIN_WIDTH + CHAT_INFO_MIN_CONVERSATION_WIDTH
const CHAT_INFO_RESTORE_MAIN_WIDTH = CHAT_INFO_COLLAPSE_MAIN_WIDTH + 80
const chatInfoCollapsed = ref(localStorage.getItem(CHAT_INFO_COLLAPSED_KEY) !== '0')
// 自动收起只改内存态、不落盘：窄窗口不该污染用户保存的「展开」偏好。
const chatInfoAutoCollapsed = ref(false)
let chatInfoViewportOverride = false
const chatInfoPanelCollapsed = computed(() => chatInfoCollapsed.value || chatInfoAutoCollapsed.value)
const dockGeometry = useDockedWorkspaceGeometry()
const chatInfoWidth = dockGeometry.rightWidth
const chatInfoResizing = ref(false)
const chatInfoViewportWidth = ref(window.innerWidth)
const chatInfoMainWidth = ref(0)
let chatInfoResizeObserver: ResizeObserver | null = null
const storedWorkflowPanelHeight = Number(localStorage.getItem(WORKFLOW_PANEL_HEIGHT_KEY))
const workflowPanelHeight = ref(
  Number.isFinite(storedWorkflowPanelHeight) && storedWorkflowPanelHeight >= WORKFLOW_PANEL_MIN_HEIGHT
    ? storedWorkflowPanelHeight
    : WORKFLOW_PANEL_DEFAULT_HEIGHT
)
const workflowPanelResizing = ref(false)
const workflowPanelOpen = ref(localStorage.getItem(WORKFLOW_PANEL_OPEN_KEY) === '1')
const storedContextPanelHeight = Number(localStorage.getItem(CONTEXT_PANEL_HEIGHT_KEY))
const contextPanelHeight = ref(
  Number.isFinite(storedContextPanelHeight) && storedContextPanelHeight >= CONTEXT_PANEL_MIN_HEIGHT && storedContextPanelHeight <= CONTEXT_PANEL_MAX_HEIGHT
    ? storedContextPanelHeight
    : CONTEXT_PANEL_DEFAULT_HEIGHT
)
const contextPanelOpen = ref(localStorage.getItem(CONTEXT_PANEL_OPEN_KEY) === '1')
const contextPanelClosing = ref(false)
const contextPanelResizing = ref(false)
const contextPanelTab = ref<'lineage' | 'nodes' | 'steps'>('lineage')
const activeWorkflowRunId = ref('')
const activeWorkflowBinding = ref<ChatWorkflowBinding | null>(null)
const activeWorkflowRun = ref<WorkflowRun | null>(null)
const activeAcgView = ref<AcgView | null>(null)
const isSubmittingWorkflow = ref(false)
const isLoadingWorkflowResult = ref(false)
type WorkflowResultState = 'idle' | 'loading' | 'ready' | 'partial' | 'error'
type WorkflowResultCacheEntry = { run?: WorkflowRun; view?: AcgView }
const workflowResultState = ref<WorkflowResultState>('idle')
const workflowResultError = ref<string | null>(null)
const workflowStartError = ref<string | null>(null)
const currentConversationId = computed(() => {
  if (route.query.newConversation === '1') return ''
  const routeContextId = typeof route.query.contextId === 'string' ? route.query.contextId.trim() : ''
  return routeContextId || chatStore.contextId || draftConversationId.value
})
const navigationBindings = computed(() => conversationBindings(chatStore.workflowBindings, currentConversationId.value)
  .filter(binding => !binding.invalidAt))
const selectNavigationRun = (event: Event) => {
  const binding = navigationBindings.value.find(item => item.runId === (event.target as HTMLSelectElement).value)
  if (binding) void router.push({ path: '/chat', query: { ...route.query, missionId: binding.missionId, runId: binding.runId } })
}
const verifiedNavigationRun = computed(() => {
  const run = activeWorkflowRun.value
  if (!run || run.runId !== activeWorkflowRunId.value || !isConversationVisible()) return null
  const matches = conversationBindings(chatStore.workflowBindings, currentConversationId.value)
    .filter(binding => !binding.invalidAt && binding.runId === run.runId)
  const owners = new Set(Object.values(chatStore.workflowBindings).flat().filter(binding =>
    !binding.invalidAt && binding.runId === run.runId).map(binding => `${binding.conversationId}\u0000${binding.missionId}`))
  return owners.size === 1 && matches.length === 1 && matches[0].missionId === run.missionId ? run : null
})
const deliveryStatus = useRunDelivery(computed(() => ({ conversationId: currentConversationId.value,
  run: verifiedNavigationRun.value, visible: route.path === '/chat' && isConversationVisible() })))
const chatFormalRun = computed(() => verifiedNavigationRun.value?.formalControl ? verifiedNavigationRun.value : null)
const chatFormalHistorical = computed(() => Boolean(chatFormalRun.value?.lineage?.supersededByRunId)
  || ['completed', 'succeeded', 'failed', 'cancelled', 'superseded'].includes(chatFormalRun.value?.status || ''))
const dispatchPrompt = ref<(FormalOperationSuccess & { conversationId: string }) | null>(null)
const handoffPending = ref(false)
const handoffError = ref('')
const promptedDispatches = new Set<string>()
watch([currentConversationId, activeWorkflowRunId], () => {
  handoffGeneration++
  dispatchPrompt.value = null
  handoffPending.value = false
  handoffError.value = ''
}, { flush: 'sync' })
const handleFormalSucceeded = (event: FormalOperationSuccess) => {
  const run = chatFormalRun.value
  if (!run || chatFormalHistorical.value || event.action !== 'dispatch' || !event.dispatchId
    || !['ACCEPTED', 'IDEMPOTENT_REPLAY'].includes(event.status)
    || run.runId !== event.runId || run.missionId !== event.missionId) return
  const key = `agentos.chat.dispatch-prompt.v1:${event.runId}:${event.dispatchId}`
  if (promptedDispatches.has(key)) return
  try { if (sessionStorage.getItem(key)) return; sessionStorage.setItem(key, '1') } catch { /* local dedup remains available */ }
  promptedDispatches.add(key)
  handoffError.value = ''
  dispatchPrompt.value = { ...event, conversationId: currentConversationId.value }
}
let handoffGeneration = 0
const enterDispatchedWorkbench = () => enterSelectedWorkbench()
const enterSelectedWorkbench = async (deliverable = false) => {
  const run = verifiedNavigationRun.value
  if (!run || handoffPending.value) return
  const prompt = { conversationId: currentConversationId.value, runId: run.runId, missionId: run.missionId }
  const generation = ++handoffGeneration
  const sourceRoute = route.fullPath
  handoffPending.value = true
  handoffError.value = ''
  try {
    const index = chatStore.workflowBindings
    const target = await conversationWorkbenchTarget(index, currentConversationId.value,
      activeWorkflowRunId.value, agentosApi.getWorkflowRun)
    if (generation !== handoffGeneration || sourceRoute !== route.fullPath || !isConversationVisible(prompt.conversationId)
      || currentConversationId.value !== prompt.conversationId || activeWorkflowRunId.value !== prompt.runId) return
    if (index !== chatStore.workflowBindings || !target || target.query.runId !== prompt.runId
      || !verifiedNavigationRun.value || verifiedNavigationRun.value.missionId !== prompt.missionId) {
      handoffError.value = '无法验证当前对话与任务归属，请刷新后重试。'
      return
    }
    await router.push(deliverable ? withRunDeliverableIntent(target, prompt.missionId) : target)
  } catch {
    if (generation === handoffGeneration) handoffError.value = '无法进入 Workbench，请核对任务归属后重试。'
  } finally { if (generation === handoffGeneration) handoffPending.value = false }
}
const isStreamingChat = computed(() => chatStore.isStreaming)
const cancelMessageStream = () => {
  const cancel = (chatStore as typeof chatStore & { cancelMessageStream?: () => unknown }).cancelMessageStream
  if (typeof cancel === 'function') void cancel()
}
const isLoadingConversation = computed(() => chatStore.isLoadingConversation)
const workflowProgressState = useWorkflowProgress({
  intervalMs: 2000,
  onProgressChanged: handleWorkflowProgressChanged,
  onTerminal: handleWorkflowTerminal
})
const hasActiveWorkflow = computed(() => Boolean(activeWorkflowRunId.value))
const showWorkflowHistoryDetail = computed(() => Boolean(activeWorkflowRunId.value) && chatStore.messages.length === 0)
const showHeroMode = computed(() => {
  return chatStore.messages.length === 0
    && !isSubmittingWorkflow.value
    && !activeWorkflowRunId.value
})
const composerDockOffset = computed(() => {
  // hero 态由 CSS 的 top 定位在标语下方；会话态贴底停靠
  if (showHeroMode.value) return 'auto'
  return '0px'
})
const composerHeight = ref(180)
const composerReservedSpace = computed(() => {
  if (showHeroMode.value) return 0
  const dockHeight = 0
  return Math.ceil(composerHeight.value + dockHeight + 24)
})
let workflowPanelResizeStartY = 0
let workflowPanelResizeStartHeight = WORKFLOW_PANEL_DEFAULT_HEIGHT
let workflowPanelResizeMaxHeight = Number.MAX_SAFE_INTEGER
let contextPanelResizeStartY = 0
let contextPanelResizeStartHeight = CONTEXT_PANEL_DEFAULT_HEIGHT
let workflowResultController: AbortController | null = null
let workflowResultGeneration = 0
let workflowResultInFlight: { runId: string; promise: Promise<boolean> } | null = null
let workflowResultRetryTimer: ReturnType<typeof window.setTimeout> | null = null
let workflowResultRetryCount = 0
let conversationGeneration = 0
const terminalResultLoaded = new Set<string>()
const workflowResultCache = new Map<string, WorkflowResultCacheEntry>()
let composerResizeObserver: ResizeObserver | undefined

const {
  displayAcgBlueprint,
  displayCompletedStepIds,
  activeAcgAuditEvents,
  contextNodes,
  contextEdges,
  contextStepNodes,
  contextObjective,
  workflowHistoryInput,
  workflowHistoryTitle,
  workflowHistoryStepOutputs,
  workflowHistoryFinalArtifacts,
  workflowHistoryFinalReport,
  lifecycle,
  activeWorkflowStatus,
  activeWorkflowStatusLabel,
  contextTabs,
  contextNodeLabel,
  contextEdgeLabel,
  contextNodeTypeLabel
} = useChatWorkflowPresentation({
  activeWorkflowRun,
  activeAcgView,
  activeWorkflowRunId,
  progress: workflowProgressState.progress,
  expectedMissionId: computed(() => activeWorkflowBinding.value?.missionId || activeWorkflowRun.value?.missionId || ''),
  messages: computed(() => chatStore.messages)
})
// —— 信息栏停靠宽度：拖拽/键盘/双击复位，镜像 agent-panel 的交互 ——
const chatInfoResizeStartX = ref(0)
let chatInfoResizeStartWidth = CHAT_INFO_MIN_WIDTH
const chatInfoDragWidth = ref<number | null>(null)
let chatInfoDragFromRail = false
let chatInfoPointerId: number | undefined
const chatInfoOpening = computed(() => chatInfoResizing.value && chatInfoDragFromRail && chatInfoDragWidth.value !== null)
const chatInfoRailVisible = computed(() => chatInfoPanelCollapsed.value && !chatInfoOpening.value)

const defaultChatInfoWidth = () => {
  return clampChatInfoWidth(CHAT_INFO_DEFAULT_WIDTH)
}

const clampChatInfoWidth = (width: number) => {
  const mainWidth = chatInfoMainWidth.value || chatInfoViewportWidth.value
  const maxWidth = Math.max(
    CHAT_INFO_MIN_WIDTH,
    Math.min(CHAT_INFO_MAX_WIDTH, Math.floor(chatInfoViewportWidth.value * 0.45), mainWidth - CHAT_INFO_MIN_CONVERSATION_WIDTH)
  )
  return Math.min(maxWidth, Math.max(CHAT_INFO_MIN_WIDTH, Math.round(width)))
}

const chatInfoMaxWidth = computed(() => clampChatInfoWidth(CHAT_INFO_MAX_WIDTH))
const effectiveChatInfoWidth = computed(() => clampChatInfoWidth(chatInfoDragWidth.value ?? chatInfoWidth.value))
const chatInfoDisplayWidth = computed(() => {
  if (chatInfoRailVisible.value) return CHAT_INFO_COLLAPSED_WIDTH
  // 拉出时跟手显示，松手才吸附到最小可用宽度。
  if (chatInfoOpening.value) return Math.min(chatInfoDragWidth.value!, chatInfoMaxWidth.value)
  return effectiveChatInfoWidth.value
})

const persistChatInfoWidth = () => {
  localStorage.setItem(CHAT_INFO_WIDTH_KEY, String(chatInfoWidth.value))
  dockGeometry.persist({ rightWidth: chatInfoWidth.value })
}

const handleChatInfoResizeMove = (event: PointerEvent) => {
  if (!chatInfoResizing.value || event.pointerId !== chatInfoPointerId) return
  const width = chatInfoResizeStartWidth + chatInfoResizeStartX.value - event.clientX
  if (chatInfoDragFromRail) {
    chatInfoDragWidth.value = width >= CHAT_INFO_COLLAPSED_WIDTH + 12 ? width : null
    return
  }
  // 先判断原始拖动距离，折叠时保留本次拖动前的展开宽度。
  if (width < CHAT_INFO_MIN_WIDTH) {
    chatInfoDragWidth.value = null
    stopChatInfoResize()
    setChatInfoCollapsed(true)
    return
  }
  chatInfoDragWidth.value = width
}

const stopChatInfoResize = (event?: PointerEvent) => {
  if (!chatInfoResizing.value || (event && event.pointerId !== chatInfoPointerId)) return
  chatInfoResizing.value = false
  if (chatInfoDragWidth.value !== null && event?.type === 'pointerup') {
    if (chatInfoDragFromRail) setChatInfoCollapsed(false)
    chatInfoWidth.value = effectiveChatInfoWidth.value
    persistChatInfoWidth()
  }
  chatInfoDragFromRail = false
  chatInfoPointerId = undefined
  chatInfoDragWidth.value = null
  document.body.style.cursor = ''
  document.body.style.userSelect = ''
  window.removeEventListener('pointermove', handleChatInfoResizeMove)
  window.removeEventListener('pointerup', stopChatInfoResize)
  window.removeEventListener('pointercancel', stopChatInfoResize)
}

const startChatInfoResize = (event: PointerEvent) => {
  if (event.button !== 0 || chatInfoResizing.value) return
  event.preventDefault()
  chatInfoPointerId = event.pointerId
  chatInfoDragFromRail = chatInfoPanelCollapsed.value
  // 拉出时窄轨会被内容替换，由始终存在的 aside 捕获指针。
  const dock = (event.currentTarget as HTMLElement).parentElement
  if (chatInfoDragFromRail && event.isTrusted && dock?.isConnected) {
    dock.setPointerCapture?.(event.pointerId)
  }
  chatInfoResizeStartX.value = event.clientX
  chatInfoResizeStartWidth = chatInfoDragFromRail ? CHAT_INFO_COLLAPSED_WIDTH : effectiveChatInfoWidth.value
  chatInfoResizing.value = true
  document.body.style.cursor = 'col-resize'
  document.body.style.userSelect = 'none'
  window.addEventListener('pointermove', handleChatInfoResizeMove)
  window.addEventListener('pointerup', stopChatInfoResize)
  window.addEventListener('pointercancel', stopChatInfoResize)
}

const resetChatInfoWidth = () => {
  chatInfoWidth.value = defaultChatInfoWidth()
  persistChatInfoWidth()
}

const handleChatInfoResizeKeydown = (event: KeyboardEvent) => {
  if (event.key === 'Home') {
    chatInfoWidth.value = CHAT_INFO_MIN_WIDTH
  } else if (event.key === 'End') {
    chatInfoWidth.value = chatInfoMaxWidth.value
  } else if (event.key === 'ArrowLeft') {
    chatInfoWidth.value = clampChatInfoWidth(effectiveChatInfoWidth.value + 8)
  } else if (event.key === 'ArrowRight') {
    if (effectiveChatInfoWidth.value === CHAT_INFO_MIN_WIDTH) {
      event.preventDefault()
      setChatInfoCollapsed(true)
      return
    }
    chatInfoWidth.value = clampChatInfoWidth(effectiveChatInfoWidth.value - 8)
  } else {
    return
  }

  event.preventDefault()
  persistChatInfoWidth()
}

// persist=false 用于程序化开合（如待审批自动展开）：不落盘，登录默认仍以用户显式选择为准。
const setChatInfoCollapsed = (value: boolean, persist = true) => {
  chatInfoCollapsed.value = value
  // 窄窗口里主动展开（用户点击或待审批自动展开）视为接管：本次窄窗口内不再自动收起。
  if (!value) {
    const mainWidth = chatInfoMainWidth.value || chatInfoViewportWidth.value
    chatInfoViewportOverride = chatInfoAutoCollapsed.value || mainWidth < CHAT_INFO_COLLAPSE_MAIN_WIDTH
    chatInfoAutoCollapsed.value = false
  }
  if (persist) localStorage.setItem(CHAT_INFO_COLLAPSED_KEY, value ? '1' : '0')
}

// 窄窗口自动收起：信息栏压到最小宽后对话区仍不足保底宽度时整体收起，窗口拉回再恢复。
const syncChatInfoWithViewport = () => {
  const mainWidth = chatInfoMainWidth.value || chatInfoViewportWidth.value
  if (mainWidth >= CHAT_INFO_RESTORE_MAIN_WIDTH) {
    chatInfoViewportOverride = false
    chatInfoAutoCollapsed.value = false
    return
  }
  if (mainWidth >= CHAT_INFO_COLLAPSE_MAIN_WIDTH) return
  if (chatInfoViewportOverride || chatInfoCollapsed.value) return
  chatInfoAutoCollapsed.value = true
}

// 视口变化时回收超宽的信息栏，保证消息列可用宽度
const handleChatInfoViewportResize = () => {
  chatInfoViewportWidth.value = window.innerWidth
  chatInfoMainWidth.value = chatMainRef.value?.clientWidth || 0
  syncChatInfoWithViewport()
}
watch([chatInfoViewportWidth, chatInfoMainWidth], syncChatInfoWithViewport)

const getWorkflowPanelHardMaxHeight = () => {
  const panelHeight = chatPanelRef.value?.clientHeight || window.innerHeight
  const topPanelHeight = contextPanelOpen.value ? contextPanelHeight.value : 30
  // The composer is absolutely positioned and follows the ACG panel edge,
  // so reserving its height here prevents the panel from ever reaching the top.
  const availableHeight = Math.max(0, panelHeight - topPanelHeight)
  return Math.max(WORKFLOW_PANEL_MIN_HEIGHT, Math.floor(availableHeight))
}

const clampWorkflowPanelHeight = (height: number, maxHeight = getWorkflowPanelHardMaxHeight()) => {
  const safeMaxHeight = Math.max(WORKFLOW_PANEL_MIN_HEIGHT, maxHeight)
  return Math.min(safeMaxHeight, Math.max(WORKFLOW_PANEL_MIN_HEIGHT, Math.round(height)))
}

const handleWorkflowPanelViewportResize = () => {
  const nextHeight = clampWorkflowPanelHeight(workflowPanelHeight.value)
  if (nextHeight !== workflowPanelHeight.value) workflowPanelHeight.value = nextHeight
}

const persistWorkflowPanelHeight = () => {
  localStorage.setItem(WORKFLOW_PANEL_HEIGHT_KEY, String(workflowPanelHeight.value))
}

const handleWorkflowPanelResizeMove = (event: PointerEvent) => {
  if (!workflowPanelResizing.value) return
  workflowPanelHeight.value = clampWorkflowPanelHeight(
    workflowPanelResizeStartHeight + workflowPanelResizeStartY - event.clientY,
    workflowPanelResizeMaxHeight
  )
}

const stopWorkflowPanelResize = () => {
  if (!workflowPanelResizing.value) return
  workflowPanelResizing.value = false
  persistWorkflowPanelHeight()
  document.body.style.cursor = ''
  document.body.style.userSelect = ''
  window.removeEventListener('pointermove', handleWorkflowPanelResizeMove)
  window.removeEventListener('pointerup', stopWorkflowPanelResize)
  window.removeEventListener('pointercancel', stopWorkflowPanelResize)
}

const startWorkflowPanelResize = (event: PointerEvent) => {
  if (event.button !== 0) return
  event.preventDefault()
  workflowPanelResizeStartY = event.clientY
  workflowPanelResizeStartHeight = workflowPanelHeight.value
  workflowPanelResizeMaxHeight = getWorkflowPanelHardMaxHeight()
  workflowPanelResizing.value = true
  document.body.style.cursor = 'row-resize'
  document.body.style.userSelect = 'none'
  window.addEventListener('pointermove', handleWorkflowPanelResizeMove)
  window.addEventListener('pointerup', stopWorkflowPanelResize)
  window.addEventListener('pointercancel', stopWorkflowPanelResize)
}

const resetWorkflowPanelHeight = () => {
  workflowPanelHeight.value = clampWorkflowPanelHeight(WORKFLOW_PANEL_DEFAULT_HEIGHT)
  persistWorkflowPanelHeight()
}

const setWorkflowPanelOpen = (open: boolean) => {
  workflowPanelOpen.value = open
  localStorage.setItem(WORKFLOW_PANEL_OPEN_KEY, open ? '1' : '0')
}

const toggleWorkflowPanel = () => {
  const open = !workflowPanelOpen.value
  setWorkflowPanelOpen(open)
  if (open && activeWorkflowRunId.value) void loadActiveAcgView(activeWorkflowRunId.value)
}

const handleWorkflowPanelResizeKeydown = (event: KeyboardEvent) => {
  const step = event.shiftKey ? 24 : 8
  if (event.key === 'Home') {
    workflowPanelHeight.value = WORKFLOW_PANEL_MIN_HEIGHT
  } else if (event.key === 'End') {
    workflowPanelHeight.value = getWorkflowPanelHardMaxHeight()
  } else if (event.key === 'ArrowUp') {
    workflowPanelHeight.value = clampWorkflowPanelHeight(
      workflowPanelHeight.value + step,
      getWorkflowPanelHardMaxHeight()
    )
  } else if (event.key === 'ArrowDown') {
    workflowPanelHeight.value = clampWorkflowPanelHeight(workflowPanelHeight.value - step)
  } else {
    return
  }
  event.preventDefault()
  persistWorkflowPanelHeight()
}

const clampContextPanelHeight = (height: number) => {
  return Math.min(CONTEXT_PANEL_MAX_HEIGHT, Math.max(CONTEXT_PANEL_MIN_HEIGHT, Math.round(height)))
}

const persistContextPanelHeight = () => {
  localStorage.setItem(CONTEXT_PANEL_HEIGHT_KEY, String(contextPanelHeight.value))
}

const handleContextPanelResizeMove = (event: PointerEvent) => {
  if (!contextPanelResizing.value) return
  contextPanelHeight.value = clampContextPanelHeight(
    contextPanelResizeStartHeight + event.clientY - contextPanelResizeStartY
  )
}

const stopContextPanelResize = () => {
  if (!contextPanelResizing.value) return
  contextPanelResizing.value = false
  persistContextPanelHeight()
  document.body.style.cursor = ''
  document.body.style.userSelect = ''
  window.removeEventListener('pointermove', handleContextPanelResizeMove)
  window.removeEventListener('pointerup', stopContextPanelResize)
  window.removeEventListener('pointercancel', stopContextPanelResize)
}

const startContextPanelResize = (event: PointerEvent) => {
  if (event.button !== 0) return
  event.preventDefault()
  contextPanelResizeStartY = event.clientY
  contextPanelResizeStartHeight = contextPanelHeight.value
  contextPanelResizing.value = true
  document.body.style.cursor = 'row-resize'
  document.body.style.userSelect = 'none'
  window.addEventListener('pointermove', handleContextPanelResizeMove)
  window.addEventListener('pointerup', stopContextPanelResize)
  window.addEventListener('pointercancel', stopContextPanelResize)
}

const resetContextPanelHeight = () => {
  contextPanelHeight.value = CONTEXT_PANEL_DEFAULT_HEIGHT
  persistContextPanelHeight()
}

const setContextPanelOpen = (open: boolean) => {
  if (open && activeWorkflowRunId.value && !activeAcgView.value) void loadActiveAcgView(activeWorkflowRunId.value)
  if (open) contextPanelClosing.value = false
  else if (contextPanelOpen.value) contextPanelClosing.value = true
  contextPanelOpen.value = open
  localStorage.setItem(CONTEXT_PANEL_OPEN_KEY, open ? '1' : '0')
}

const finishContextPanelClose = () => {
  contextPanelClosing.value = false
}

const handleContextPanelResizeKeydown = (event: KeyboardEvent) => {
  const step = event.shiftKey ? 24 : 8
  if (event.key === 'Home') {
    contextPanelHeight.value = CONTEXT_PANEL_MIN_HEIGHT
  } else if (event.key === 'End') {
    contextPanelHeight.value = CONTEXT_PANEL_MAX_HEIGHT
  } else if (event.key === 'ArrowUp') {
    contextPanelHeight.value = clampContextPanelHeight(contextPanelHeight.value - step)
  } else if (event.key === 'ArrowDown') {
    contextPanelHeight.value = clampContextPanelHeight(contextPanelHeight.value + step)
  } else {
    return
  }
  event.preventDefault()
  persistContextPanelHeight()
}

const invalidateWorkflowResultRequest = (preserveResult = false) => {
  workflowResultGeneration += 1
  workflowResultController?.abort()
  workflowResultController = null
  workflowResultInFlight = null
  if (workflowResultRetryTimer !== null) window.clearTimeout(workflowResultRetryTimer)
  workflowResultRetryTimer = null
  workflowResultRetryCount = 0
  isLoadingWorkflowResult.value = false
  if (!preserveResult) {
    workflowResultState.value = 'idle'
    workflowResultError.value = null
  }
}

const scheduleWorkflowResultRetry = (runId: string) => {
  if (workflowResultRetryCount >= 2 || workflowResultRetryTimer !== null) return
  workflowResultRetryCount += 1
  workflowResultRetryTimer = window.setTimeout(() => {
    workflowResultRetryTimer = null
    if (runId === activeWorkflowRunId.value) void loadActiveAcgView(runId)
  }, workflowResultRetryCount * 1500)
}

const loadActiveAcgView = (runId = activeWorkflowRunId.value, force = false): Promise<boolean> => {
  if (!viewActive) return Promise.resolve(false)
  if (!runId || runId !== activeWorkflowRunId.value) return Promise.resolve(false)
  if (workflowResultInFlight?.runId === runId) {
    const inFlight = workflowResultInFlight.promise
    if (!force) return inFlight
    return inFlight.then(() => (
      runId === activeWorkflowRunId.value
        ? loadActiveAcgView(runId, true)
        : false
    ))
  }
  const requestGeneration = ++workflowResultGeneration
  workflowResultController?.abort()
  workflowResultController = new AbortController()
  const signal = workflowResultController.signal
  isLoadingWorkflowResult.value = true
  if (!activeWorkflowRun.value && !activeAcgView.value) workflowResultState.value = 'loading'
  workflowResultError.value = null

  const pending = (async () => {
    const runPromise = restoredRunDetail?.runId === runId
      ? Promise.resolve(restoredRunDetail) : agentosApi.getWorkflowRun(runId, { signal })
    restoredRunDetail = null
    const [runResult, viewResult] = await Promise.allSettled([
      runPromise,
      agentosApi.getAcgView(runId, { signal, run: runPromise })
    ])
    if (requestGeneration !== workflowResultGeneration || runId !== activeWorkflowRunId.value) return false

    if (runResult.status === 'fulfilled') {
      const expectedMission = typeof route.query.missionId === 'string' ? route.query.missionId
        : activeWorkflowBinding.value?.missionId
      if (!runMatchesSelection(runResult.value, runId, expectedMission)) {
        workflowProgressState.reset()
        activeWorkflowRunId.value = ''
        activeWorkflowBinding.value = null
        activeWorkflowRun.value = null
        activeAcgView.value = null
        workflowStartError.value = '运行记录与指定任务不匹配，未恢复关联'
        return false
      }
      activeWorkflowRun.value = runResult.value
      syncWorkflowMessageStatus(runResult.value.runId, runResult.value.status)
    }
    if (viewResult.status === 'fulfilled') activeAcgView.value = viewResult.value

    const cached = workflowResultCache.get(runId) || {}
    workflowResultCache.set(runId, {
      run: activeWorkflowRun.value || cached.run,
      view: activeAcgView.value || cached.view
    })

    const hasRun = Boolean(activeWorkflowRun.value)
    const hasView = Boolean(activeAcgView.value)
    if (hasRun && hasView) {
      workflowResultRetryCount = 0
      workflowResultState.value = 'ready'
      workflowResultError.value = null
      return true
    }

    const rejected = [runResult, viewResult].filter(result => result.status === 'rejected')
    const wasCancelled = rejected.length > 0
      && rejected.every(result => result.status === 'rejected' && axios.isCancel(result.reason))
    workflowResultState.value = hasRun || hasView ? 'partial' : 'error'
    workflowResultError.value = hasRun
      ? '运行详情已恢复，动态拓扑暂时未能加载。'
      : hasView
        ? '动态拓扑已恢复，任务报告暂时未能加载。'
        : '任务报告和动态拓扑均暂时未能加载。'
    if (!wasCancelled) {
      scheduleWorkflowResultRetry(runId)
      if (force) ElMessage.warning('ACG 最终结果暂时未能完整加载')
    }
    return false
  })().finally(() => {
    if (requestGeneration === workflowResultGeneration) {
      workflowResultController = null
      workflowResultInFlight = null
      isLoadingWorkflowResult.value = false
    }
  })
  workflowResultInFlight = { runId, promise: pending }
  return pending
}

const retryWorkflowHistoryDetail = () => {
  if (!activeWorkflowRunId.value) return
  if (workflowResultRetryTimer !== null) window.clearTimeout(workflowResultRetryTimer)
  workflowResultRetryTimer = null
  workflowResultRetryCount = 0
  void loadActiveAcgView(activeWorkflowRunId.value, true)
}

function handleWorkflowProgressChanged(current: WorkflowProgress, previous: WorkflowProgress | null) {
  if (current.runId !== activeWorkflowRunId.value) return
  const conversationId = currentConversationId.value
  const detail = activeWorkflowRun.value
  if (detail && (current.missionId !== detail.missionId || current.runtimeRevision !== undefined
    && detail.runtimeRevision !== undefined && current.runtimeRevision < detail.runtimeRevision)) return
  if (detail && current.runtimeRevision !== undefined && current.runtimeRevision > (detail.runtimeRevision ?? -1)) void loadActiveAcgView(current.runId)
  chatStore.updateWorkflowBindingStatus(conversationId, current.runId, detail?.status || current.status)
  if (activeWorkflowBinding.value?.runId === current.runId) {
    activeWorkflowBinding.value = { ...activeWorkflowBinding.value, status: detail?.status || current.status }
  }
  syncWorkflowMessageStatus(current.runId, detail?.status || current.status)

  const phaseChanged = previous?.phase !== current.phase
  if (current.phase === 'review' && phaseChanged) {
    void loadActiveAcgView(current.runId)
  } else if (workflowPanelOpen.value && phaseChanged && current.phase === 'executing') {
    void loadActiveAcgView(current.runId)
  }
}

async function handleWorkflowTerminal(progress: WorkflowProgress): Promise<void> {
  if (progress.runId !== activeWorkflowRunId.value || terminalResultLoaded.has(progress.runId)) return
  const loaded = await loadActiveAcgView(progress.runId, true)
  if (loaded) {
    terminalResultLoaded.add(progress.runId)
    window.dispatchEvent(new Event('history-refresh'))
  }
}

const syncWorkflowMessageStatus = (runId: string, status: string) => {
  chatStore.messages.forEach(message => {
    if (message.workflowRunId === runId) message.workflowStatus = status
  })
}

const openActiveWorkflowOperations = () => {
  if (!activeWorkflowRunId.value) return
  void router.push({ path: '/agentos/acg', query: { runId: activeWorkflowRunId.value } })
}

const openActiveWorkflowConsole = () => {
  if (!activeWorkflowRunId.value) return
  void router.push({ path: '/history', query: { tab: 'acg', runId: activeWorkflowRunId.value } })
}

const handleChatWorkflowReviewed = async (run: WorkflowRun) => {
  if (run.runId !== activeWorkflowRunId.value) return
  activeWorkflowRun.value = run
  syncWorkflowMessageStatus(run.runId, run.status)
  chatStore.updateWorkflowBindingStatus(currentConversationId.value, run.runId, run.status)
  await workflowProgressState.refresh()
  await loadActiveAcgView(run.runId)
}

const handleChatReviewConflict = async () => {
  await workflowProgressState.refresh()
  if (activeWorkflowRunId.value) await loadActiveAcgView(activeWorkflowRunId.value)
}

const heroGreeting = computed(() => {
  const hour = new Date().getHours()
  if (hour < 5) return '夜深了，把任务交给 Agent 值守吧'
  if (hour < 9) return '早上好呀，新的一天开始啦'
  if (hour < 12) return '上午好，把想法交给 Agent 去执行'
  if (hour < 14) return '中午好，休息之余也可以派个任务'
  if (hour < 18) return '下午好，继续推进手头的事'
  return '晚上好，适合深度工作的时段'
})
const formatContextTokens = (value: number): string => {
  if (value >= 1_000_000) return `${(value / 1_000_000).toFixed(1).replace(/\.0$/, '')}m`
  if (value >= 1_000) return `${Math.round(value / 1_000)}k`
  return String(value)
}

const contextUsage = computed(() => {
  const state = chatStore.contextUsageState
  const replies = [...chatStore.messages].reverse().filter(message => message.role === 'assistant')
  const measured = replies.find(message => typeof (message.lastInputTokens ?? message.inputTokens) === 'number')
  const historicalNote = !state && measured && replies[0] !== measured
    ? `上次已测 ${formatContextTokens((measured.lastInputTokens ?? measured.inputTokens)! + (measured.lastOutputTokens ?? measured.outputTokens ?? 0))} Token（历史值）。最近一轮未返回用量，当前占用未知。` : ''
  const nextEstimated = !state && typeof chatStore.nextContextTokens === 'number'
  const estimated = state?.measurement === 'upper-bound' || nextEstimated
  const used = state ? state.usedTokens : nextEstimated ? chatStore.nextContextTokens
    : historicalNote || chatStore.contextMeasurement === 'protocol-utf8-upper-bound' ? null : chatStore.contextUsedTokens
  const label = state ? state.measurement === 'provider' ? '上下文水位（最近实测）'
    : state.measurement === 'upper-bound' ? '当前上下文（估算上界）' : '当前上下文（未测量）'
    : nextEstimated ? '下次上下文估算（保守上界）' : historicalNote ? '当前上下文（未测量）' : chatStore.isStreaming ? '上下文占用（最近模型调用）' : '上下文窗口'
  const windowTokens = state?.maxTokens ?? chatStore.contextWindowTokens
  if (typeof used !== 'number' || typeof windowTokens !== 'number' || windowTokens <= 0) {
    const knownWindow = typeof windowTokens === 'number' && windowTokens > 0
    return { visible: knownWindow, hasUsage: false, percent: 0, level: 'normal', usedLabel: '待统计',
      windowLabel: knownWindow ? formatContextTokens(windowTokens) : '未知', estimated, label, historicalNote }
  }
  const ratio = Math.min(1, used / windowTokens)
  // 保留一位小数（21.3%）；整数仍显示整数。
  const percent = Math.round(ratio * 1000) / 10
  const level = ratio >= 0.9 ? 'danger' : ratio >= 0.7 ? 'warning' : 'normal'
  return {
    visible: true,
    hasUsage: true,
    estimated,
    label,
    historicalNote: nextEstimated ? '' : historicalNote,
    percent,
    level,
    usedLabel: formatContextTokens(used),
    windowLabel: formatContextTokens(windowTokens)
  }
})

const latestAssistantMessage = computed(() => [...chatStore.messages]
  .reverse()
  .find(message => message.role === 'assistant'))
const workingSetUsage = computed(() => {
  const context = latestAssistantMessage.value?.workingContext
  if (!context?.workingSetTriggerTokens || typeof context.outputTokens !== 'number') return null
  const actual = typeof context.actualInputTokens === 'number'
  const usedTokens = context.actualInputTokens ?? context.outputTokens
  const triggerTokens = context.workingSetTriggerTokens
  return {used: formatContextTokens(usedTokens), trigger: formatContextTokens(triggerTokens),
    target: formatContextTokens(context.workingSetTargetTokens || 0),
    method: actual ? '供应商单次用量' : context.tokenMethod?.startsWith('single-request-usage') ? '单次用量校准上界'
      : context.tokenMethod?.includes('utf8-upper-bound') ? 'UTF-8 保守上界' : 'Tokenizer 估算',
    over: actual ? usedTokens > triggerTokens : context.softOverBudget, failed: context.failed,
    ratio: triggerTokens > 0 ? Math.round((usedTokens / triggerTokens) * 100) : 0}
})
const responseTimingRows = computed(() => {
  const message = latestAssistantMessage.value
  const timings = message?.responseTimings || {}
  const labels = {gatewayPrepareMs:'网关准备',contextPreparationMs:'本地请求准备',providerHeadersMs:'供应商响应头（最近请求）',
    profileResolveMs:'配置解析',journalOpenMs:'协议库打开',journalReadMs:'投影及增量日志读取',agentBuildMs:'Agent 与 HTTP 客户端构建',
    catalogBuildMs:'工具目录准备',providerAdapterMs:'模型参数解析',httpClientBuildMs:'HTTP 客户端构建',agentConstructionMs:'Agent 与工具 schema 构建',
    inputFilterBuildMs:'上下文过滤器构建',sdkRunnerBuildMs:'SDK 执行器初始化',
    contextMeasureMs:'工作输入测量',contextProjectionMs:'工作输入整理',contextSummaryMs:'摘要调用',sdkRequestBuildMs:'SDK 请求构建（最近请求）',
    firstProviderHeadersMs:'供应商响应头（首次请求）',firstProviderFirstByteMs:'供应商首字节（首次请求）',
    browserFirstReceiveMs:'浏览器首段接收（本轮）',browserFirstFrameMs:'首段 DOM 提交及帧回调（本轮）',
    providerConnectMs:'连接建立（最近请求）',providerTlsMs:'TLS 握手（最近请求）',
    providerUploadMs:'请求体发送（最近请求）',providerHeaderWaitMs:'发送后等待响应头（最近请求）',
    providerFirstByteMs:'供应商首字节（最近请求）',firstReasoningMs:'首段进展（整轮）',firstContentMs:'首段正文（整轮）'} as const
  const rows: Array<{label:string;value:string}> = Object.entries(labels).flatMap(([key,label]) => {
    const ms = timings[key as keyof typeof labels]
    return typeof ms === 'number' ? [{label,value:ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} 秒`}] : []
  })
  if (typeof message?.latencyMs === 'number') rows.push({label:'本轮服务端总耗时',value:`${(message.latencyMs / 1000).toFixed(1)} 秒`})
  return rows
})
const cacheMetric = computed(() => conversationCacheMetric(chatStore.messages, chatStore.isStreaming))

// —— 命令/文件执行与审批（自主对话区迁入信息栏）：按消息顺序聚合全对话工作项 ——
const conversationWorkItems = computed(() => normalizeExecutionSummary(chatStore.messages
  .flatMap(message => (message.executionSummary || []).map(item => ({ ...item })))))
const pendingWorkApprovalCount = computed(() => conversationWorkItems.value
  .filter(item => item.approval?.status === 'pending').length)

// 信息栏顶部选择栏（RuntimeInspector 同款页签）：对话组（信息 / 历史 / 命令与执行 / 文件）
// 与 Guest 组（内核实验室 / 内核轨迹 / rCore 终端）之间画一条分隔线，避免七个页签平铺成一排。
type ChatInfoTab = 'info' | 'history' | 'work' | 'files' | 'kernel' | 'terminal' | 'lab' | 'team'
const chatInfoTarget = computed(() => chatStore.workspaceTarget)
const guestTarget = computed(() => chatInfoTarget.value === 'rcore')
const chatInfoTabs = computed<Array<{ id: ChatInfoTab; label: string; group: 'chat' | 'guest'; icon: Component }>>(() => [
  { id: 'info', label: '信息', group: 'chat', icon: InfoFilled },
  { id: 'history', label: '历史', group: 'chat', icon: Clock },
  { id: 'work', label: '命令与执行', group: 'chat', icon: Operation },
  { id: 'files', label: '文件', group: 'chat', icon: FolderOpened },
  ...(guestTarget.value
    ? [
        { id: 'lab' as const, label: '内核实验室', group: 'guest' as const, icon: DataAnalysis },
        { id: 'team' as const, label: '协作拓扑', group: 'guest' as const, icon: Share },
        { id: 'kernel' as const, label: '内核轨迹', group: 'guest' as const, icon: Cpu },
        { id: 'terminal' as const, label: 'rCore 终端', group: 'guest' as const, icon: Monitor }
      ]
    : [
        { id: 'kernel' as const, label: '执行轨迹', group: 'chat' as const, icon: Share },
        { id: 'terminal' as const, label: '终端', group: 'chat' as const, icon: Monitor }
      ])
])
const tabGroupChanged = (index: number): boolean =>
  index > 0 && chatInfoTabs.value[index - 1]?.group !== chatInfoTabs.value[index]?.group
// 内核实验室的采样状态（由 KernelLive 实时上报），显示为页签上的状态点。
const labStatus = ref<'connecting' | 'live' | 'paused' | 'offline'>('connecting')
const labStatusTitle = computed(() => ({
  live: '实时采样中', paused: '采样已暂停', offline: '采样中断', connecting: '正在连接'
}[labStatus.value]))
const chatInfoTab = ref<ChatInfoTab>(guestTarget.value ? 'files' : 'info')
const { probe: p16Probe, run: runP16GuestProbe, reset: resetP16Probe } = useP16GuestProbe()

watch(chatInfoTarget, target => {
  resetP16Probe()
  // 切到 rCore 时落在文件页签；切回本机保留当前页签，只把面板换成本机视图。
  if (target === 'rcore') chatInfoTab.value = 'files'
  else if (chatInfoTab.value === 'lab' || chatInfoTab.value === 'team') chatInfoTab.value = 'info'
})

// 有待审批而信息栏收起时自动展开并切到「命令与执行」，避免审批被藏住卡住整轮对话
watch(pendingWorkApprovalCount, (count, previous) => {
  if (count > previous && (chatInfoPanelCollapsed.value || chatInfoTab.value !== 'work')) {
    if (chatInfoPanelCollapsed.value) setChatInfoCollapsed(false, false)
    chatInfoTab.value = 'work'
  }
})

// —— 对话信息栏（Chat 模式右侧）：所有取值都来自当前会话的真实消息与对话元数据 ——
const conversationMeta = ref<Conversation | null>(null)
let conversationMetaController: AbortController | null = null
let conversationMetaTimer: number | null = null

const loadConversationMeta = async () => {
  if (!viewActive) return
  const conversationKey = currentConversationId.value
  if (!conversationKey || conversationKey.startsWith('draft:')) {
    conversationMeta.value = null
    return
  }
  conversationMetaController?.abort()
  const controller = new AbortController()
  conversationMetaController = controller
  try {
    const userId = localStorage.getItem('userId') || undefined
    const conversations = await conversationApi.getUserConversations(userId, undefined, { signal: controller.signal })
    if (controller.signal.aborted) return
    conversationMeta.value = conversations.find(item => (item.contextId || item.id) === conversationKey) || null
  } catch {
    // 元数据加载失败只影响信息卡展示，不打断对话
  }
}

watch(
  [currentConversationId, () => chatStore.messages.length],
  () => {
    if (conversationMetaTimer) window.clearTimeout(conversationMetaTimer)
    if (!viewActive) return
    // 标题由后端在首轮回复后生成，留出短暂窗口再刷新
    conversationMetaTimer = window.setTimeout(() => { void loadConversationMeta() }, 600)
  },
  { immediate: true }
)

const formatInfoTime = (value?: string | Date): string => {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  return date.toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })
}

const conversationInfo = computed(() => {
  const meta = conversationMeta.value
  const firstUserMessage = chatStore.messages.find(message => message.role === 'user')
  const title = plainMissionTitle(meta?.title, '') || plainMissionTitle(firstUserMessage?.content, '新对话')
  const model = String(latestAssistantMessage.value?.modelInfo || '') || (() => {
    try {
      const settings = loadModelSettings()
      const connection = settings.providerConnections?.[settings.provider]
      return connection?.selectedModel || settings.selectedModel || '系统默认模型'
    } catch {
      return '系统默认模型'
    }
  })()
  const rounds = chatStore.messages.filter(message => message.role === 'user').length
  const tokensTotal = chatStore.messages.reduce((sum, message) => {
    if (typeof message.tokensUsed === 'number') return sum + message.tokensUsed
    if (typeof message.inputTokens === 'number' || typeof message.outputTokens === 'number') {
      return sum + (message.inputTokens || 0) + (message.outputTokens || 0)
    }
    return sum
  }, 0)
  const seenSources = new Set<string>()
  const sources: Array<{ key: string; label: string }> = []
  for (const message of chatStore.messages) {
    for (const source of message.sources || []) {
      const label = String(source?.title || source?.filename || '').trim()
      if (!label) continue
      const key = String(source?.citationId || source?.url || label)
      if (seenSources.has(key)) continue
      seenSources.add(key)
      sources.push({ key, label })
    }
  }
  return {
    title,
    model,
    messageLabel: `${chatStore.messages.length} 条 · ${rounds} 轮`,
    tokensLabel: tokensTotal > 0 ? tokensTotal.toLocaleString('zh-CN') : '—',
    createdAtLabel: formatInfoTime(meta?.createdAt || chatStore.messages[0]?.createdAt),
    updatedAtLabel: formatInfoTime(meta?.updatedAt || latestAssistantMessage.value?.createdAt),
    sources: sources.slice(0, 4)
  }
})

const showScrollToBottom = computed(() => !isNearBottom.value && chatStore.messages.length > 0)
const isSendDisabled = computed(() => loading.value || (!inputText.value.trim() && !isRecording.value))
const showCompactCommand = computed(() => {
  const command = inputText.value.trim().toLowerCase()
  return command.startsWith('/') && '/compact'.startsWith(command)
})
const runCompactCommand = () => {
  inputText.value = '/compact'
  return sendMessage()
}
const isWorkflowTerminal = computed(() => lifecycle.value.isTerminal)
const isWorkflowUnavailable = computed(() =>
  workflowProgressState.syncError.value === '该运行记录不存在或当前账户无权访问'
)
const isWorkflowUpgradeDisabled = computed(() =>
  isSubmittingWorkflow.value
  || (Boolean(activeWorkflowRunId.value) && !isWorkflowTerminal.value && !isWorkflowUnavailable.value)
  || !inputText.value.trim()
)

const resetWorkspace = async () => {
  ++composerGeneration
  sendingDraftId = null
  loading.value = false
  isSubmittingWorkflow.value = false
  chatStore.clearMessages()
  draftConversationId.value = `draft:${createClientRequestId()}`
  localStorage.setItem(DRAFT_CONVERSATION_KEY, draftConversationId.value)

  conversationGeneration += 1
  workflowProgressState.reset()
  invalidateWorkflowResultRequest()
  selectedConversationId = ''
  restoredRunDetail = null
  activeWorkflowRunId.value = ''
  activeWorkflowBinding.value = null
  activeWorkflowRun.value = null
  activeAcgView.value = null
  workflowStartError.value = null
  pendingMessageCount.value = 0

  const {
    runId: _runId,
    missionId: _missionId,
    contextId: _contextId,
    newConversation: _newConversation,
    ...remainingQuery
  } = route.query
  await router.replace({
    path: '/chat',
    query: { ...remainingQuery, workspace: 'chat' }
  })
}

const handleNewConversation = () => {
  void resetWorkspace()
}

// Shell sends this route intent even when ChatView is not mounted (for example,
// when the user starts a conversation from History). It is consumed exactly once.
watch(
  () => route.query.newConversation,
  intent => {
    if (intent === '1') void resetWorkspace()
  },
  { immediate: true }
)

const composerToolsAnchorRef = ref<HTMLElement | null>(null)
const composerToolsOpen = ref(false)

const toggleComposerTools = () => {
  composerToolsOpen.value = !composerToolsOpen.value
}

const openComposerFileManager = () => {
  composerToolsOpen.value = false
  showFileManager.value = true
}

const autoSegment = () => {
  if (inputText.value.length <= 500) return
  const segments = inputText.value.match(/.{1,500}/g) || []
  inputText.value = segments.join('\n\n---\n\n')
  ElMessage.success(t('chat.autoSegment'))
}

const handleComposerOutsideClick = (event: MouseEvent) => {
  const target = event.target as Node
  if (composerToolsOpen.value && !composerToolsAnchorRef.value?.contains(target)) {
    composerToolsOpen.value = false
  }
}

const animateComposerToConversation = async (startRect: DOMRect) => {
  await nextTick()
  const composer = composerRef.value
  if (!composer || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return

  const endRect = composer.getBoundingClientRect()
  const offsetX = startRect.left - endRect.left
  const offsetY = startRect.top - endRect.top
  if (Math.abs(offsetX) < 1 && Math.abs(offsetY) < 1) return

  const animation = composer.animate(
    [
      { transform: `translate(${offsetX}px, ${offsetY}px)`, opacity: 0.98 },
      { transform: 'translate(0, 0)', opacity: 1 }
    ],
    {
      duration: 480,
      easing: 'cubic-bezier(0.22, 1, 0.36, 1)',
      fill: 'both'
    }
  )

  try {
    await animation.finished
  } catch {
    // The animation may be cancelled when switching routes or roles.
  } finally {
    animation.cancel()
  }
}

const sendMessage = async () => {
  if (loading.value) return
  if (!inputText.value.trim() && !isRecording.value) return

  loading.value = true
  const generation = ++composerGeneration
  const userText = inputText.value.trim()
  inputText.value = ''
  const composerStartRect = chatStore.messages.length === 0
    ? composerRef.value?.getBoundingClientRect()
    : undefined

  try {
    if (/^\/compact$/i.test(userText)) {
      await chatStore.compactContext(loadModelSettings())
      return
    }
    if (/^\/compact\s/i.test(userText)) {
      ElMessage.info('输入 /compact 并发送即可压缩上下文，无需额外参数。')
      inputText.value = userText
      return
    }
    sendingDraftId = !chatStore.contextId && !route.query.contextId && currentConversationId.value.startsWith('draft:')
      ? currentConversationId.value : null
    const sendPromise = chatStore.sendMessageStream(userText, 'default', loadModelSettings(), 'chat')
    if (composerStartRect) {
      await animateComposerToConversation(composerStartRect)
    }
    await sendPromise
    if (generation !== composerGeneration) return
    scrollToBottom()
  } catch (err: any) {
    if (generation !== composerGeneration) return
    if (!wasErrorUserNotified(err)) ElMessage.error(err.message || '发送消息失败')
    inputText.value = userText
  } finally {
    if (generation === composerGeneration) {
      sendingDraftId = null
      loading.value = false
    }
  }
}

const activateWorkflowRun = async (
  runId: string,
  binding: ChatWorkflowBinding | null,
  fresh: boolean,
  conversationId: string
) => {
  if (!isSameConversation(conversationId, currentConversationId.value)
    || (binding && !belongsToConversation(binding, conversationId))) return
  conversationGeneration += 1
  workflowProgressState.reset()
  invalidateWorkflowResultRequest()
  activeWorkflowRunId.value = runId
  selectedConversationId = conversationId
  activeWorkflowBinding.value = binding
  activeWorkflowRun.value = null
  activeAcgView.value = null
  workflowStartError.value = null
  if (isConversationVisible(conversationId)) {
    void workflowProgressState.start(runId, { fresh, expectedMissionId: binding?.missionId })
    await router.replace({ path: '/chat', query: { ...route.query, runId } })
  }
}

const workflowStartErrorMessage = (error: unknown) => {
  if (axios.isAxiosError(error)) {
    if (error.response?.status === 409) return '本次提交发生冲突，已保留原身份；请核对创建结果'
    if (error.response?.status === 503 || !error.response) return 'ACG 任务暂时不可用，请稍后重试'
  }
  if (error instanceof Error && error.name === 'WorkflowApiContractError') {
    return 'ACG 启动响应契约无效'
  }
  if (error instanceof Error && error.name === 'MissionLaunchStateError') return error.message
  return 'ACG 任务未能启动'
}

const upgradeChatToWorkflow = async () => {
  if (isSubmittingWorkflow.value || (activeWorkflowRunId.value && !isWorkflowTerminal.value)) return
  const userText = inputText.value.trim()
  if (!userText) {
    ElMessage.warning('请输入要升级为 Workflow 的内容')
    return
  }

  const conversationId = currentConversationId.value
  const generation = composerGeneration
  isSubmittingWorkflow.value = true
  workflowStartError.value = null
  inputText.value = ''
  try {
    const startWorkflow = chatStore.upgradeToWorkflow
    const result = await startWorkflow(userText, {
      policyProfile: 'conversation-workspace',
      conversationId,
      execution: {
        thinkingMode: loadModelSettings().thinkingMode,
        reasoningEffort: loadModelSettings().reasoningEffort
      }
    })
    if (!ownsComposerRequest(conversationId, generation)) return
    if (result) {
      await activateWorkflowRun(result.binding.runId, result.binding, true, conversationId)
      if (ownsComposerRequest(conversationId, generation) && isConversationVisible(conversationId)) {
        ElMessage.success(`已创建 WorkflowRun：${result.binding.runId}`)
      }
    }
    if (ownsComposerRequest(conversationId, generation)) scrollToBottom()
  } catch (error: unknown) {
    if (!ownsComposerRequest(conversationId, generation)) return
    inputText.value = userText
    workflowStartError.value = workflowStartErrorMessage(error)
    pendingLaunchForView.value = chatStore.pendingMissionLaunch(conversationId)
  } finally {
    if (ownsComposerRequest(conversationId, generation)) isSubmittingWorkflow.value = false
  }
}

const pendingLaunchForView = ref<ReturnType<typeof chatStore.pendingMissionLaunch>>(null)
const resumePendingConversationLaunch = async () => {
  if (isSubmittingWorkflow.value) return
  const conversationId = currentConversationId.value
  const generation = composerGeneration
  isSubmittingWorkflow.value = true
  try {
    const result = await chatStore.resumeMissionLaunch(conversationId)
    if (!ownsComposerRequest(conversationId, generation)) return
    if (result) {
      pendingLaunchForView.value = null
      await activateWorkflowRun(result.binding.runId, result.binding, true, conversationId)
    }
  } catch (error) { if (ownsComposerRequest(conversationId, generation)) workflowStartError.value = workflowStartErrorMessage(error) }
  finally { if (ownsComposerRequest(conversationId, generation)) isSubmittingWorkflow.value = false }
}
// Store history may already contain the route target. Identity changes must still
// retire the previous composer's callbacks, even when no history fetch is needed.
watch(currentConversationId, (id, previous) => {
  if (isSameConversation(previous, id)) return
  // The existing first-send proof migrates Draft bindings in the context watcher
  // below. Do not retire that request before it can establish the Alias.
  if (previous === sendingDraftId && previous === draftConversationId.value
    && !route.query.contextId && !chatStore.isLoadingConversation && id === chatStore.contextId) return
  ++composerGeneration
  sendingDraftId = null
  loading.value = false
  isSubmittingWorkflow.value = false
  inputText.value = ''
  workflowStartError.value = null
}, { flush: 'sync' })
watch(currentConversationId, id => {
  try {
    pendingLaunchForView.value = chatStore.pendingMissionLaunch(id)
    if (pendingLaunchForView.value && !inputText.value) inputText.value = pendingLaunchForView.value.commandSnapshot.semantics?.objective || ''
  } catch (error) { workflowStartError.value = workflowStartErrorMessage(error) }
}, { immediate: true })

const startVoiceInput = () => {
  isRecording.value = true
}

const stopVoiceInput = () => {
  isRecording.value = false
}

const inboxRef = ref<InstanceType<typeof OScodeInbox> | null>(null)
const refreshQueuedExecution = async () => {
  const context = chatStore.contextId
  if (context && !chatStore.isStreaming) await chatStore.loadHistory(context)
}

const handleKeydown = (event: KeyboardEvent) => {
  if (event.isComposing || event.keyCode === 229) return
  if (event.key !== 'Enter') return

  if (event.ctrlKey || event.shiftKey) {
    event.preventDefault()
    const textarea = event.target as HTMLTextAreaElement
    const cursorPosition = textarea.selectionStart
    const textBefore = inputText.value.substring(0, cursorPosition)
    const textAfter = inputText.value.substring(cursorPosition)
    inputText.value = `${textBefore}\n${textAfter}`

    nextTick(() => {
      textarea.selectionStart = cursorPosition + 1
      textarea.selectionEnd = cursorPosition + 1
    })
    return
  }

  event.preventDefault()
  if (isStreamingChat.value) void inboxRef.value?.submit('next-step')
  else sendMessage()
}

// Insert visible text into the draft. Only the normal Send action starts a turn.
const handleFileSelected = async (file: FileInfo) => {
  if (loading.value || isStreamingChat.value) {
    ElMessage.warning('请等待本轮回复结束后再插入文件')
    return
  }
  const generation = ++composerGeneration
  loading.value = true
  try {
    const text = await extractAttachment(file)
    if (generation !== composerGeneration) return
    if (!text?.trim() || text.includes('\0')) throw new Error('无法提取文件正文')
    const draft = [inputText.value, '【附件 ' + file.name + '】\n' + text + '\n【附件结束】'].filter(Boolean).join('\n\n')
    if (draft.length > 1000000) throw new Error('附件和草稿超过消息长度限制')
    inputText.value = draft
    showFileManager.value = false
    ElMessage.success('已插入正文，请检查后发送')
  } catch (error) {
    if (generation === composerGeneration) ElMessage.error(error instanceof TypeError
      ? '请选择 UTF-8 文本或可提取正文的文档' : (error as Error).message || '无法读取文件')
  } finally {
    if (generation === composerGeneration) loading.value = false
  }
}

let pendingScrollFrame: number | null = null

const {
  nodes: minimapNodes, activeIndex: minimapActiveIndex, visible: minimapRailVisible,
  flashMessageId: minimapFlashMessageId, flashMessage: flashMinimapMessage,
  previewLocked: minimapPreviewLocked,
  togglePreviewLock: toggleMinimapPreviewLock,
  measureNow: measureMinimap, scrollToTurn, scrollToAssistant, scrollToHeading
} = useChatMinimap(() => chatStore.messages, messagesRef)

// 对话态始终为右侧历史导航轨留出 36px，滚动条与 composer 随之内收（同 pi-web）
const minimapGutterVisible = computed(() =>
  !showHeroMode.value && !showWorkflowHistoryDetail.value && chatStore.messages.length > 0)
const handleMinimapSelectTurn = (index: number, behavior: ScrollBehavior = 'smooth') => scrollToTurn(index, behavior)
const handleMinimapSelectAssistant = (turnIndex: number, assistantIndex: number) => scrollToAssistant(turnIndex, assistantIndex)
const handleMinimapSelectHeading = (turnIndex: number, assistantIndex: number, headingIndex: number) =>
  scrollToHeading(turnIndex, assistantIndex, headingIndex)

// 上下文构成面板的联动：色块与时间条指向具体消息或工具调用，滚动并高亮落点。
const scrollToMessageElement = (messageId: Message['id'], target?: HTMLElement | null) => {
  const container = messagesRef.value
  if (!container) return
  const row = [...container.querySelectorAll<HTMLElement>('.message-row[data-message-id]')]
    .find(element => element.dataset.messageId === String(messageId))
  if (!row) return
  const anchor = target && row.contains(target) ? target : row
  const top = anchor.getBoundingClientRect().top - container.getBoundingClientRect().top + container.scrollTop
  container.scrollTo({ top: Math.max(0, top - container.clientHeight * 0.3), behavior: 'smooth' })
  flashMinimapMessage(messageId)
  return anchor
}

const handleContextSelectMessage = (messageId: Message['id']) => {
  scrollToMessageElement(messageId)
}

const handleContextSelectTool = (ref: { callId: string; toolName?: string }) => {
  const container = messagesRef.value
  if (!container || !ref.callId) return
  const message = chatStore.messages.find(item =>
    item.transcript?.some(block => block.kind === 'tool' && block.callId === ref.callId)
    || item.executionSummary?.some(entry => entry.stage.startsWith('tool:') && entry.stage.endsWith(`:${ref.callId}`)))
  if (!message) return
  const row = [...container.querySelectorAll<HTMLElement>('.message-row[data-message-id]')]
    .find(element => element.dataset.messageId === String(message.id))
  const block = row
    ? [...row.querySelectorAll<HTMLElement>('[data-call-id]')].find(element => element.dataset.callId === ref.callId) ?? null
    : null
  if (block) {
    // 展开折叠的工具块（含外层重复组），让落点可见。
    for (let node: HTMLElement | null = block; node && node !== row; node = node.parentElement) {
      if (node.tagName === 'DETAILS') (node as HTMLDetailsElement).open = true
    }
  }
  const anchor = scrollToMessageElement(message.id, block)
  if (anchor && block) {
    block.classList.remove('ctx-target-flash')
    void block.offsetWidth
    block.classList.add('ctx-target-flash')
    window.setTimeout(() => block.classList.remove('ctx-target-flash'), 1600)
  }
}

// 滚动分两种场景：
// - snap：首屏/历史切换/新消息落位，交给状态机立刻 pin，不做动画；
// - smooth：回到底部按钮等离散跳转，固定时长 easeOutCubic。
// 流式增长不再走动画：状态机在 ResizeObserver 回调里同帧贴底（见 useAutoScroll）。
let bottomTweener: ReturnType<typeof createTweenScroller> | null = null
let tweenerContainer: HTMLElement | null = null

const ensureTweener = () => {
  const el = messagesRef.value
  if (!el) return null
  if (tweenerContainer !== el || !bottomTweener) {
    bottomTweener?.cancel()
    bottomTweener = createTweenScroller(el)
    tweenerContainer = el
  }
  return el
}

// scrollHeight 必须在 DOM 落定后读取，沿用原有的 rAF + nextTick 两段延迟。
const scheduleScroll = (run: () => void) => {
  if (pendingScrollFrame !== null) window.cancelAnimationFrame(pendingScrollFrame)
  pendingScrollFrame = window.requestAnimationFrame(() => {
    pendingScrollFrame = null
    void nextTick(() => {
      if (!viewActive || !messagesRef.value) return
      run()
    })
  })
}

/** 立刻贴底并恢复跟随，不做动画。 */
const snapToBottom = () => {
  scheduleScroll(() => {
    bottomTweener?.cancel()
    autoScroll.resume()
  })
}

/** 带缓动贴底（回到底部按钮）。动画期间标记为程序化滚动，结束后按几何重新判定。 */
const smoothToBottom = () => {
  scheduleScroll(() => {
    const el = ensureTweener()
    if (!el) return
    autoScroll.beginProgrammatic()
    bottomTweener?.scrollTo(el.scrollHeight, {
      duration: 360,
      onDone: () => autoScroll.endProgrammatic()
    })
  })
}

const scrollToBottom = (behavior: ScrollBehavior = 'auto') => {
  if (behavior === 'smooth') {
    smoothToBottom()
    return
  }
  snapToBottom()
}

const handleScrollToBottom = () => {
  pendingMessageCount.value = 0
  scrollToBottom('smooth')
}

watch(
  () => chatStore.messages.length,
  (newLen, oldLen) => {
    if (newLen === 0) {
      setContextPanelOpen(false)
      setWorkflowPanelOpen(false)
      return
    }
    if (newLen <= oldLen) return
    const latest = chatStore.messages[newLen - 1]
    const isUserMessage = latest?.role === 'user'

    // 消息行整体增删：重新观测新的子节点，否则 ResizeObserver 只盯旧节点。
    autoScroll.reobserve()

    if (isNearBottom.value || isUserMessage) {
      // 新消息整体落位：一次性跳转用 snap，不做动画。
      snapToBottom()
      return
    }

    pendingMessageCount.value = Math.min(99, pendingMessageCount.value + 1)
  }
)

// 尾部增长签名：正文、思考、时间线新增块与尾块文本任一变化都触发跟随。
// transcript 由 applyTranscript 原地修改，按引用 watch 不会触发，必须比对长度与尾块标识。
const tailGrowthSignature = computed(() => {
  const last = chatStore.messages[chatStore.messages.length - 1]
  if (!last) return ''
  const transcript = last.transcript || []
  const tail = transcript[transcript.length - 1]
  return [chatStore.messages.length, last.content.length, (last.reasoningContent || '').length,
    transcript.length, tail?.id || '', (tail?.text || '').length].join('|')
})

watch(tailGrowthSignature, () => {
  // 流式增长：交给状态机在布局后同帧贴底；内容未触发尺寸变化时这里补一次测量。
  autoScroll.notifyContentGrew()
}, { flush: 'post' })

// 跟随状态由状态机维护（滚轮上滚 / 选中文本 → 暂停；滚到底 → 恢复）。
// 这里只负责把「未读计数」和补间动画跟状态对齐。
watch(autoScroll.userScrolled, scrolled => {
  if (!scrolled) pendingMessageCount.value = 0
})

// 触摸与键盘意图比 scroll 事件更早到达：先一步停掉回底补间，避免跟用户抢滚动条。
// 滚轮由状态机自己处理（会顺带暂停跟随）。
const cancelScrollAnimations = () => {
  bottomTweener?.cancel()
  autoScroll.clearProgrammatic()
}

const bindMessagesScroll = () => {
  if (!messagesRef.value) return
  const el = messagesRef.value
  el.removeEventListener('touchstart', cancelScrollAnimations)
  el.addEventListener('touchstart', cancelScrollAnimations, { passive: true })
  el.removeEventListener('keydown', cancelScrollAnimations)
  el.addEventListener('keydown', cancelScrollAnimations)
}

watch(
  () => route.query.contextId,
  async contextId => {
    if (!viewActive || route.query.newConversation === '1') return
    const targetContextId = typeof contextId === 'string' ? contextId.trim() : ''
    if (!targetContextId) return
    if (chatStore.contextId === targetContextId) return

    await chatStore.loadHistory(targetContextId)
    scrollToBottom()
  },
  { immediate: true }
)

const restoreWorkflowForConversation = async (resume = false) => {
  if (!isConversationVisible() || route.query.newConversation === '1') return
  const conversationId = currentConversationId.value
  const bindings = conversationBindings(chatStore.workflowBindings, conversationId)
  const selectedRunId = selectedConversationId === conversationId ? activeWorkflowRun.value?.runId : undefined
  const selectedBinding = selectedConversationId === conversationId && activeWorkflowRun.value
    ? activeWorkflowBinding.value : null
  let binding = selectedBinding || chatStore.getActiveWorkflowBinding(conversationId)
    || chatStore.getLatestWorkflowBinding(conversationId)
  const routeRunId = typeof route.query.runId === 'string' ? route.query.runId.trim() : ''
  const missionId = typeof route.query.missionId === 'string' ? route.query.missionId.trim() : ''
  let runId = routeRunId || (selectedConversationId === conversationId ? activeWorkflowRun.value?.runId : '') || binding?.runId || ''

  if (runId && runId === activeWorkflowRunId.value && workflowProgressState.runId.value === runId
    && (!missionId || activeWorkflowRun.value?.missionId === missionId)) {
    if (resume) {
      await workflowProgressState.refresh()
      await loadActiveAcgView(runId, true)
    }
    return
  }

  const restoreGeneration = ++conversationGeneration
  restoredRunDetail = null
  workflowProgressState.reset()
  invalidateWorkflowResultRequest()
  activeWorkflowRunId.value = ''
  activeWorkflowBinding.value = null
  activeWorkflowRun.value = null
  activeAcgView.value = null
  workflowStartError.value = null
  if (missionId && !routeRunId) {
    // Resolve the canonical Mission projection without creating a Run or replacing explicit history.
    try {
      const workspace = await agentosApi.getMissionWorkspace(missionId)
      if (restoreGeneration !== conversationGeneration) return
      runId = workspace.mission.missionId === missionId ? workspace.activeRun?.runId || '' : ''
      binding = binding?.runId === runId && binding.missionId === missionId ? binding : undefined
    } catch {
      if (restoreGeneration === conversationGeneration) workflowStartError.value = '任务关联暂时未能恢复'
      return
    }
  }
  if (!runId) return

  const candidateIds = routeRunId || missionId ? [runId]
    : [...new Set([selectedRunId, ...bindings.filter(item => !item.invalidAt).map(item => item.runId)].filter((id): id is string => Boolean(id)))]
  const results = await Promise.allSettled(candidateIds.map(id => agentosApi.getWorkflowRun(id)))
  if (restoreGeneration !== conversationGeneration) return
  const verified = results.flatMap((result, i) => {
    if (result.status !== 'fulfilled') return []
    const expectedMission = missionId || bindings.find(item => item.runId === candidateIds[i])?.missionId
    return runMatchesSelection(result.value, candidateIds[i], expectedMission) ? [result.value] : []
  })
  const resolved = selectSessionRun({
    explicitRunId: routeRunId || (missionId ? runId : undefined), explicitMissionId: missionId || undefined,
    selectedRunId, verified, bindings,
    historicalRunId: [...bindings].reverse().find(item => !item.invalidAt && verified.some(run => run.runId === item.runId))?.runId
  })
  if (resolved) {
    runId = resolved.runId
    binding = bindings.find(item => item.runId === runId) || undefined
    restoredRunDetail = resolved
  } else if (!(routeRunId && results[0]?.status === 'rejected')) {
    workflowStartError.value = '运行记录与指定任务不匹配或不可访问，未恢复关联'
    return
  }
  // An explicit unavailable history ID may show the existing retry UI, but is never a verified binding.
  if (!resolved) binding = undefined

  activeWorkflowRunId.value = runId
  selectedConversationId = conversationId
  activeWorkflowBinding.value = binding?.runId === runId ? binding : null
  const cachedResult = workflowResultCache.get(runId)
  if (cachedResult && resolved) {
    activeWorkflowRun.value = resolved
    activeAcgView.value = cachedResult.view || null
    workflowResultState.value = cachedResult.run && cachedResult.view ? 'ready' : 'partial'
  }
  await workflowProgressState.start(runId, { fresh: false, expectedMissionId: resolved?.missionId || binding?.missionId })
  if (restoreGeneration !== conversationGeneration || runId !== activeWorkflowRunId.value) return
  if ((!activeWorkflowRun.value || !activeAcgView.value) && !isLoadingWorkflowResult.value) {
    await loadActiveAcgView(runId)
  }
  if (restoreGeneration !== conversationGeneration || runId !== activeWorkflowRunId.value) return
  if (!routeRunId && resolved && isConversationVisible(conversationId)) {
    await router.replace({ query: { ...route.query, runId } })
  }
}

watch(
  [currentConversationId, () => route.query.runId, () => route.query.missionId],
  () => { void restoreWorkflowForConversation() },
  { immediate: true }
)

watch(
  () => chatStore.contextId,
  (contextId, previous) => {
    if (!contextId || contextId.startsWith('draft:') || chatStore.isLoadingConversation) return
    // Only a context emitted by this draft's first send proves ownership. A saved draft key is insufficient.
    if (!previous && sendingDraftId && !route.query.contextId && sendingDraftId === draftConversationId.value) {
      chatStore.migrateDraftBindings(sendingDraftId, contextId)
    }
    if (isConversationVisible() && !previous && !route.query.contextId) {
      setConversationWorkspace(contextId, chatStore.conversationWorkspaceMode || 'chat')
      void router.replace({ query: contextQuery(route.query, contextId) })
    }
  },
  { flush: 'sync' }
)

watch(
  () => workflowProgressState.syncError.value,
  error => {
    if (error !== '该运行记录不存在或当前账户无权访问') return
    const binding = activeWorkflowBinding.value
    if (!binding) return
    chatStore.markWorkflowBindingInvalid(binding.conversationId, binding.runId)
    activeWorkflowBinding.value = { ...binding, invalidAt: new Date().toISOString() }
  }
)

// 英雄区锚定在容器高度的 57%，若挂载/出现瞬间面板高度未稳定（残留的工作流
// 状态让 showHeroMode 晚一拍翻真、面板先按内容高度排布再撑满），整块英雄区
// 会从高处滑到中心。因此英雄区每次出现都重新布防：面板高度连续 3 帧不变才
// 显示，400ms 兜底。
const heroSettled = ref(false)
let heroSettleFrame = 0
let heroSettleTimer: ReturnType<typeof setTimeout> | undefined
const startHeroSettleCheck = () => {
  cancelAnimationFrame(heroSettleFrame)
  if (heroSettleTimer) clearTimeout(heroSettleTimer)
  heroSettled.value = false
  let lastHeight = -1
  let stableFrames = 0
  const tick = () => {
    const panel = chatPanelRef.value
    const height = panel ? Math.round(panel.getBoundingClientRect().height) : 0
    stableFrames = height > 0 && height === lastHeight ? stableFrames + 1 : 0
    lastHeight = height
    if (stableFrames >= 3) {
      heroSettled.value = true
      return
    }
    heroSettleFrame = requestAnimationFrame(tick)
  }
  heroSettleFrame = requestAnimationFrame(tick)
  heroSettleTimer = setTimeout(() => {
    cancelAnimationFrame(heroSettleFrame)
    heroSettled.value = true
  }, 400)
}
watch(showHeroMode, value => {
  if (value) startHeroSettleCheck()
  scheduleHeroScaleMeasure()
})
onMounted(() => {
  if (showHeroMode.value) startHeroSettleCheck()
})
onUnmounted(() => {
  cancelAnimationFrame(heroSettleFrame)
  if (heroSettleTimer) clearTimeout(heroSettleTimer)
  conversationMetaController?.abort()
  if (conversationMetaTimer !== null) {
    window.clearTimeout(conversationMetaTimer)
    conversationMetaTimer = null
  }
})

const attachViewEvents = () => {
  window.addEventListener('chat-new-conversation', handleNewConversation)
  window.addEventListener('resize', handleWorkflowPanelViewportResize)
  window.addEventListener('resize', handleChatInfoViewportResize)
  window.addEventListener('pointerdown', handleComposerOutsideClick)
}
const detachViewEvents = () => {
  window.removeEventListener('chat-new-conversation', handleNewConversation)
  window.removeEventListener('resize', handleWorkflowPanelViewportResize)
  window.removeEventListener('resize', handleChatInfoViewportResize)
  window.removeEventListener('pointerdown', handleComposerOutsideClick)
}
onMounted(async () => {
  attachViewEvents()
  if (showHeroMode.value) {
    setContextPanelOpen(false)
    setWorkflowPanelOpen(false)
  }
  // Measure available space without replacing the user's shared dock preference.
  handleChatInfoViewportResize()
  if (typeof ResizeObserver !== 'undefined' && chatMainRef.value) {
    chatInfoResizeObserver = new ResizeObserver(handleChatInfoViewportResize)
    chatInfoResizeObserver.observe(chatMainRef.value)
  }
  workflowPanelHeight.value = clampWorkflowPanelHeight(workflowPanelHeight.value)

  if (composerRef.value) {
    composerResizeObserver = new ResizeObserver(entries => {
      const height = entries[0]?.borderBoxSize?.[0]?.blockSize || entries[0]?.contentRect.height
      if (height) composerHeight.value = Math.ceil(height)
    })
    composerResizeObserver.observe(composerRef.value)
  }

  // Hero 等比缩放跟随面板可用宽度（信息栏展开/收起、拖宽都会触发）
  if (typeof ResizeObserver !== 'undefined' && chatPanelRef.value) {
    heroScaleObserver = new ResizeObserver(scheduleHeroScaleMeasure)
    heroScaleObserver.observe(chatPanelRef.value)
  }
  scheduleHeroScaleMeasure()



  void chatStore.fetchContextWindows()

  bindMessagesScroll()
})

onDeactivated(() => {
  viewActive = false
  viewSuspended = true
  savedScrollTop = messagesRef.value?.scrollTop || 0
  detachViewEvents()
  conversationGeneration += 1
  workflowProgressState.stop()
  invalidateWorkflowResultRequest(true)
  conversationMetaController?.abort()
  if (conversationMetaTimer !== null) window.clearTimeout(conversationMetaTimer)
  conversationMetaTimer = null
  chatInfoResizeObserver?.disconnect()
  composerResizeObserver?.disconnect()
  heroScaleObserver?.disconnect()
  cancelAnimationFrame(heroScaleFrame)
  heroScaleFrame = 0
  stopChatInfoResize()
  stopWorkflowPanelResize()
  stopContextPanelResize()
  if (pendingScrollFrame !== null) window.cancelAnimationFrame(pendingScrollFrame)
  pendingScrollFrame = null
  bottomTweener?.cancel()
  cancelAnimationFrame(heroSettleFrame)
  if (heroSettleTimer) clearTimeout(heroSettleTimer)
})
onActivated(async () => {
  if (!viewSuspended) return
  viewSuspended = false
  viewActive = true
  attachViewEvents()
  handleChatInfoViewportResize()
  if (chatMainRef.value) chatInfoResizeObserver?.observe(chatMainRef.value)
  if (composerRef.value) composerResizeObserver?.observe(composerRef.value)
  if (chatPanelRef.value) heroScaleObserver?.observe(chatPanelRef.value)
  scheduleHeroScaleMeasure()
  if (chatStore.contextId && !route.query.contextId) {
    await router.replace({ path: '/chat', query: contextQuery(route.query, chatStore.contextId) })
  }
  void restoreWorkflowForConversation(true)
  void loadConversationMeta()
  await nextTick()
  if (messagesRef.value) messagesRef.value.scrollTop = savedScrollTop
  measureMinimap()
  if (showHeroMode.value) startHeroSettleCheck()
})
onUnmounted(() => {
  ++composerGeneration
  viewActive = false
  detachViewEvents()
  stopChatInfoResize()
  chatInfoResizeObserver?.disconnect()
  chatInfoResizeObserver = null
  composerResizeObserver?.disconnect()
  heroScaleObserver?.disconnect()
  heroScaleObserver = null
  cancelAnimationFrame(heroScaleFrame)
  heroScaleFrame = 0
  stopWorkflowPanelResize()
  stopContextPanelResize()
  if (pendingScrollFrame !== null) window.cancelAnimationFrame(pendingScrollFrame)
  pendingScrollFrame = null
  workflowProgressState.reset()
  invalidateWorkflowResultRequest()
  bottomTweener?.cancel()
  if (messagesRef.value) {
    const el = messagesRef.value
    el.removeEventListener('touchstart', cancelScrollAnimations)
    el.removeEventListener('keydown', cancelScrollAnimations)
  }
})
</script>

<style scoped src="../features/chat/styles/commands.css"></style>
<style scoped src="../features/chat/styles/layout.css"></style>
<style scoped src="../features/chat/styles/info-dock.css"></style>
<style scoped src="../features/chat/styles/conversation.css"></style>
<style scoped src="../features/chat/styles/composer.css"></style>
<style scoped src="../features/chat/styles/hero.css"></style>

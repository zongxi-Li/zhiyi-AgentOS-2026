<!-- 个人设置页面 — 延续 AgentOS 深色工作区，并采用侧栏分组 + 单列设置内容的结构。 -->
<template>
  <div class="settings-view">
    <aside class="settings-rail" aria-label="设置导航">
      <button class="back-to-app" type="button" @click="goBack">
        <el-icon><ArrowLeft /></el-icon>
        返回
      </button>
      <div class="settings-search">
        <el-icon aria-hidden="true"><Search /></el-icon>
        <input v-model="searchTerm" type="search" placeholder="搜索设置..." aria-label="搜索设置" />
      </div>

      <nav class="settings-nav">
        <section v-for="section in visibleSections" :key="section.label" class="settings-nav-section">
          <h2>{{ section.label }}</h2>
          <button
            v-for="item in section.items"
            :key="item.id"
            class="settings-nav-item"
            :class="{ active: activeTab === item.id && !item.route }"
            type="button"
            @click="selectSettingsItem(item)"
          >
            <el-icon><component :is="item.icon" /></el-icon>
            <span>{{ item.label }}</span>
            <el-icon v-if="item.route" class="item-arrow"><ArrowLeft /></el-icon>
          </button>
        </section>
        <p v-if="!visibleSections.length" class="settings-empty">没有匹配的设置</p>
      </nav>
    </aside>

    <main class="settings-content" :class="{ 'settings-content--flush': activeTab === 'profile', 'settings-content--model': activeTab === 'model' }">
      <header v-if="activeTab !== 'profile'" class="settings-header">
        <h1>{{ currentTab.label }}</h1>
        <div class="settings-header-actions">
          <span class="save-state" :class="{ saved: lastSaved }">
            <i aria-hidden="true"></i>
            {{ lastSaved ? `已保存 ${lastSavedText}` : '本地设置' }}
          </span>
          <el-button type="primary" class="header-save" @click="saveSettings">
            <el-icon><Check /></el-icon>
            保存设置
          </el-button>
        </div>
      </header>

      <section v-if="activeTab === 'general'" class="settings-section">
        <div class="section-label">权限</div>
        <div class="setting-card">
          <div class="setting-row">
            <div>
              <strong>默认权限</strong>
              <p>默认情况下，知弈可以读取和编辑当前工作空间中的文件。</p>
            </div>
            <el-switch v-model="settings.defaultPermission" aria-label="默认权限" />
          </div>
          <div class="setting-row">
            <div>
              <strong>完整访问权限</strong>
              <p>允许任务在需要时访问工作空间之外的文件，使用前请确认任务边界。</p>
            </div>
            <el-switch v-model="settings.fullAccess" aria-label="完整访问权限" />
          </div>
        </div>

        <div class="section-label">常规</div>
        <div class="setting-card">
          <div class="setting-row setting-row-control">
            <div>
              <strong>无项目任务文件夹</strong>
              <p>在项目外启动的任务默认存储数据的位置。</p>
            </div>
            <el-input v-model="settings.workspaceFolder" class="inline-input" aria-label="无项目任务文件夹" />
          </div>
          <div class="setting-row setting-row-control">
            <div>
              <strong>语言</strong>
              <p>应用界面使用的语言。</p>
            </div>
            <el-select v-model="settings.language" class="inline-select" @change="handleLanguageChange">
              <el-option label="简体中文" value="zh-CN" />
              <el-option label="English" value="en" />
            </el-select>
          </div>
          <div class="setting-row setting-row-control">
            <div>
              <strong>界面缩放</strong>
              <p>调整界面文字与控件的整体尺寸，等同 Ctrl+滚轮缩放。</p>
            </div>
            <div class="compact-slider">
              <el-slider v-model="uiZoomLevelModel" :min="UI_ZOOM_MIN_LEVEL" :max="UI_ZOOM_MAX_LEVEL" :step="0.01" aria-label="界面缩放" />
              <span>{{ uiZoomPercentage(uiZoomLevelModel) }}%</span>
            </div>
          </div>
        </div>
      </section>

      <section v-else-if="activeTab === 'appearance'" class="settings-section">
        <div class="section-label">视觉风格</div>
        <div class="setting-card appearance-card">
          <div class="setting-row appearance-row">
            <div>
              <strong>颜色模式</strong>
              <p>使用浅色或深色模式，或跟随系统设置</p>
            </div>
            <div class="color-mode-picker" role="radiogroup" aria-label="颜色模式">
              <button
                v-for="mode in colorModeOptions"
                :key="mode.id"
                class="color-mode-option"
                :class="[{ active: settings.colorMode === mode.id }, `is-${mode.id}`]"
                type="button"
                role="radio"
                :aria-checked="settings.colorMode === mode.id"
                :aria-label="mode.label"
                :title="mode.label"
                @click="selectColorMode(mode.id)"
              >
                <span class="color-mode-thumb" aria-hidden="true">
                  <template v-if="mode.id === 'system'">
                    <span class="color-mode-half is-light">
                      <i class="cm-dot"></i>
                      <i class="cm-line"></i>
                      <i class="cm-line is-short"></i>
                    </span>
                    <span class="color-mode-half is-dark">
                      <i class="cm-dot"></i>
                      <i class="cm-line"></i>
                      <i class="cm-line is-short"></i>
                      <i class="cm-accent"></i>
                    </span>
                  </template>
                  <span v-else class="color-mode-mock" :class="`is-${mode.id}`">
                    <i class="cm-dot"></i>
                    <i class="cm-line"></i>
                    <i class="cm-line is-short"></i>
                    <i class="cm-accent"></i>
                  </span>
                </span>
              </button>
            </div>
          </div>
          <div class="setting-row setting-row-control appearance-row">
            <div>
              <strong>主题</strong>
              <p>先选择一个预设，再以它为基础调整界面色彩</p>
            </div>
            <el-select
              v-model="settings.colorScheme"
              class="theme-select"
              aria-label="选择主题"
              @change="handleThemeChange"
            >
              <template #prefix>
                <span class="theme-aa" :style="{ '--theme-accent': activeThemeOption.accent }">Aa</span>
              </template>
              <el-option v-for="theme in themeOptions" :key="theme.id" :value="theme.id" :label="theme.label">
                <div class="theme-select-option">
                  <span class="theme-aa" :style="{ '--theme-accent': theme.accent }">Aa</span>
                  <span class="theme-select-name">{{ theme.label }}</span>
                  <span class="theme-select-en">{{ theme.nameEn }}</span>
                  <el-icon v-if="settings.colorScheme === theme.id" class="theme-select-check"><Check /></el-icon>
                </div>
              </el-option>
            </el-select>
          </div>
          <div v-for="row in themeDetailRows" :key="row.label" class="setting-row appearance-row color-row">
            <div>
              <strong>{{ row.label }}</strong>
              <p>{{ row.desc }}</p>
            </div>
            <span class="color-chip" :title="row.value">
              <i :style="{ background: row.value }"></i>
              <code>{{ row.value }}</code>
            </span>
          </div>
        </div>

        <div class="section-label">Logo</div>
        <div class="brand-picker">
          <button
            v-for="pack in themedBrandOptions"
            :key="pack.id"
            class="brand-option"
            :class="{ active: settings.brand === pack.id }"
            type="button"
            :aria-label="`选择品牌标 ${pack.label}`"
            @click="settings.brand = pack.id; applyBrand()"
          >
            <span class="brand-preview">
              <img :src="pack.main" alt="" aria-hidden="true" />
            </span>
            <span class="brand-option-footer">
              <strong>{{ pack.label }}</strong>
              <el-icon v-if="settings.brand === pack.id"><Check /></el-icon>
            </span>
          </button>
        </div>

        <div class="section-label">界面</div>
        <div class="setting-card">
          <div class="setting-row setting-row-control">
            <div>
              <strong>对话字体大小</strong>
              <p>调整聊天区消息与回复文字的字号，拖动即可在对话中预览。</p>
            </div>
            <div class="chat-font-control">
              <span class="chat-font-sample" aria-hidden="true">A</span>
              <el-slider
                v-model="chatFontSizeModel"
                :min="CHAT_FONT_SIZE_MIN"
                :max="CHAT_FONT_SIZE_MAX"
                :step="CHAT_FONT_SIZE_STEP"
                :show-tooltip="false"
                aria-label="对话字体大小"
              />
              <span class="chat-font-sample chat-font-sample--lg" aria-hidden="true">A</span>
              <span class="chat-font-value">{{ settings.chatFontSize }}px</span>
            </div>
          </div>
          <div class="setting-row">
            <div>
              <strong>紧凑侧边栏</strong>
              <p>减少导航留白，为工作区保留更多空间。</p>
            </div>
            <el-switch v-model="settings.compactSidebar" aria-label="紧凑侧边栏" />
          </div>
          <div class="setting-row">
            <div>
              <strong>显示底部状态栏</strong>
              <p>在编辑器底部显示当前工作区状态。</p>
            </div>
            <el-switch v-model="settings.showStatusBar" aria-label="显示底部状态栏" />
          </div>
          <div class="setting-row">
            <div>
              <strong>知宝悬浮助手</strong>
              <p>在界面右下角显示知宝悬浮球与快捷面板，可查进度、聊两句或记任务。开关即时生效，无需保存。</p>
            </div>
            <el-switch v-model="settings.companionEnabled" aria-label="知宝悬浮助手" @change="handleCompanionToggle" />
          </div>
        </div>
      </section>

      <section v-else-if="activeTab === 'privacy'" class="settings-section">
        <div class="section-label">隐私与数据</div>
        <div class="setting-card">
          <div class="setting-row setting-row-control">
            <div>
              <strong>存储位置</strong>
              <p>对话记录和本地偏好设置保存的位置。</p>
            </div>
            <el-radio-group v-model="settings.storageLocation" class="segmented-control">
              <el-radio-button label="local">本地</el-radio-button>
              <el-radio-button label="cloud">云端</el-radio-button>
            </el-radio-group>
          </div>
          <div class="setting-row setting-row-control">
            <div>
              <strong>自动删除记录</strong>
              <p>自动清理旧对话，释放本地存储空间。</p>
            </div>
            <el-select v-model="settings.autoDelete" class="inline-select">
              <el-option label="永不删除" value="never" />
              <el-option label="7天后删除" value="7" />
              <el-option label="30天后删除" value="30" />
            </el-select>
          </div>
        </div>
      </section>

      <section v-else-if="activeTab === 'chat'" class="settings-section">
        <div class="section-label">对话体验</div>
        <div class="setting-card">
          <div class="setting-row">
            <div>
              <strong>自动发送</strong>
              <p>输入后按回车直接发送消息。</p>
            </div>
            <el-switch v-model="settings.autoSend" aria-label="自动发送" />
          </div>
          <div class="setting-row">
            <div>
              <strong>消息提示音</strong>
              <p>AI 回复完成后播放提示音。</p>
            </div>
            <el-switch v-model="settings.messageSound" aria-label="消息提示音" />
          </div>
          <div class="setting-row setting-row-control">
            <div>
              <strong>历史保留时长</strong>
              <p>控制本地历史对话的保留时间。</p>
            </div>
            <el-select v-model="settings.historyRetention" class="inline-select">
              <el-option label="1天" value="1" />
              <el-option label="7天" value="7" />
              <el-option label="30天" value="30" />
              <el-option label="永久" value="forever" />
            </el-select>
          </div>
        </div>
      </section>

      <section v-else-if="activeTab === 'model'" class="settings-section model-section">
        <div class="model-current">
          <span class="model-current-dot" :class="`is-${currentModelOverview.tone}`" aria-hidden="true"></span>
          <span class="model-current-label">当前模型</span>
          <strong class="model-current-name">{{ currentModelOverview.title }}</strong>
          <code v-if="currentModelOverview.model" class="model-current-model">{{ currentModelOverview.model }}</code>
          <span class="model-current-detail">{{ currentModelOverview.detail }}</span>
          <span class="model-current-status" :class="`is-${currentModelOverview.tone}`">{{ currentModelOverview.status }}</span>
        </div>

        <div class="model-workspace">
          <aside class="model-provider-rail" aria-label="模型供应商">
            <div class="rail-head">
              <span>供应商</span>
              <button type="button" class="rail-add" aria-label="新增服务端供应商" title="新增服务端供应商" @click="openAddServerProfileFromRail">
                <el-icon><Plus /></el-icon>
              </button>
            </div>
            <div class="rail-list" role="radiogroup" aria-label="模型服务商">
              <button
                v-for="provider in modelProviderPresets"
                :key="provider.id"
                class="rail-provider"
                :class="[`provider-tint--${providerTone(provider.id)}`, { active: modelSettings.provider === provider.id }]"
                type="button"
                role="radio"
                :aria-checked="modelSettings.provider === provider.id"
                @click="selectProvider(provider.id)"
              >
                <span class="provider-mark" :class="`provider-tint--${providerTone(provider.id)}`">
                  <img v-if="providerLogoSrc(provider.id)" :src="providerLogoSrc(provider.id)" alt="" class="provider-logo" draggable="false" />
                  <el-icon v-else-if="provider.id === 'system'" class="provider-mark-symbol"><Cpu /></el-icon>
                  <el-icon v-else class="provider-mark-symbol"><SetUp /></el-icon>
                </span>
                <span class="rail-copy">
                  <strong>{{ provider.name }}</strong>
                  <small :title="providerRailMeta(provider)">{{ providerRailMeta(provider) }}</small>
                </span>
                <span class="rail-state" aria-hidden="true">
                  <el-icon v-if="modelSettings.provider === provider.id"><Check /></el-icon>
                </span>
              </button>
            </div>
            <div class="rail-foot">
              <el-icon><Lock /></el-icon>
              <span>本地直连仅存本机</span>
            </div>
          </aside>

          <div class="model-detail">
            <div v-if="modelSettings.provider !== 'system'" class="model-panel connection-panel local-model-panel">
              <div class="panel-head">
                <div class="panel-title">
                  <span class="provider-mark panel-mark" :class="`provider-tint--${providerTone(activeProvider.id)}`">
                    <img v-if="providerLogoSrc(activeProvider.id)" :src="providerLogoSrc(activeProvider.id)" alt="" class="provider-logo" draggable="false" />
                    <el-icon v-else-if="activeProvider.id === 'system'" class="provider-mark-symbol"><Cpu /></el-icon>
                    <el-icon v-else class="provider-mark-symbol"><SetUp /></el-icon>
                  </span>
                  <div>
                    <h2>{{ activeProvider.name }} · 模型</h2>
                    <p>{{ activeProvider.description }}，配置仅保存在当前设备。</p>
                  </div>
                </div>
                <span class="panel-badge">本地直连</span>
              </div>

              <div class="model-section-body">
                <div class="model-subhead">
                  <div>
                    <h3>可用模型</h3>
                    <p>点击模型设为默认，也可以从服务商目录添加或手动输入模型 ID。</p>
                  </div>
                  <span class="model-count">{{ localModelRows.length }} 个</span>
                </div>
                <div v-if="localModelRows.length" class="model-card-list" role="radiogroup" aria-label="可用模型">
                  <div
                    v-for="row in localModelRows"
                    :key="row.id"
                    class="model-card"
                    :class="{ active: modelSettings.selectedModel === row.id }"
                    role="radio"
                    :aria-checked="modelSettings.selectedModel === row.id"
                    tabindex="0"
                    @click="selectLocalModel(row.id)"
                    @keydown.enter.prevent="selectLocalModel(row.id)"
                    @keydown.space.prevent="selectLocalModel(row.id)"
                  >
                    <span class="model-card-radio" aria-hidden="true">
                      <el-icon v-if="modelSettings.selectedModel === row.id"><Check /></el-icon>
                    </span>
                    <span class="model-card-copy">
                      <code>{{ row.id }}</code>
                      <span class="model-card-tags">
                        <span v-if="modelSettings.selectedModel === row.id" class="model-badge model-badge--primary">默认模型</span>
                        <span v-if="row.source === 'catalog'" class="model-badge">服务商目录</span>
                        <span v-else class="model-badge">已添加</span>
                      </span>
                    </span>
                    <button
                      v-if="row.removable"
                      type="button"
                      class="model-remove-btn"
                      :aria-label="`移除模型 ${row.id}`"
                      @click.stop="removeLocalModel(row.id)"
                    >
                      <el-icon><Close /></el-icon>
                    </button>
                  </div>
                </div>
                <div v-else class="model-empty">
                  <template v-if="modelCatalogLoading">
                    <strong>正在读取服务商模型目录…</strong>
                    <span>也可以直接输入模型 ID 手动添加。</span>
                  </template>
                  <template v-else>
                    <strong>还没有模型</strong>
                    <span>输入模型 ID 手动添加；如服务商目录可用，也会列在这里。</span>
                  </template>
                </div>
                <div class="model-add-row">
                  <el-input v-model="localModelInput" placeholder="输入模型 ID，例如 deepseek-chat" @keydown.enter.prevent="addLocalModel" />
                  <el-button class="model-add-btn" @click="addLocalModel">
                    <el-icon><Plus /></el-icon>
                    添加
                  </el-button>
                </div>
              </div>

              <div class="local-config-section">
                <div class="model-subhead">
                  <div>
                    <h3>连接配置</h3>
                    <p>浏览器将直接调用此服务，API 地址与密钥仅保存在当前设备。</p>
                  </div>
                </div>
                <div class="connection-form">
                  <el-form-item label="API 地址" required>
                    <el-input v-model="modelSettings.baseUrl" placeholder="https://api.example.com/v1" />
                  </el-form-item>
                  <el-form-item label="API Key" required>
                    <el-input v-model="modelSettings.apiKey" type="password" show-password autocomplete="off" placeholder="输入服务商 API Key" />
                  </el-form-item>
                </div>
              </div>

              <div class="panel-note">
                <el-icon><InfoFilled /></el-icon>
                <span>本地连接只保存在此浏览器中，不会同步到服务端或其他设备。</span>
              </div>
            </div>

            <div v-else class="model-panel server-provider-panel">
              <div class="panel-head server-panel-head">
                <div class="panel-title">
                  <span class="panel-icon panel-icon--server"><el-icon><Connection /></el-icon></span>
                  <div>
                    <div class="panel-title-line">
                      <h2>{{ activeProvider.name }} · 服务端模型</h2>
                      <span class="panel-count">{{ serverProfiles.length }}</span>
                    </div>
                    <p>由部署统一管理，供所有对话与任务共享；切换供应商后立即生效。</p>
                  </div>
                </div>
                <el-button
                  class="add-profile-trigger"
                  :class="{ 'is-open': showAddServerProfile }"
                  @click="toggleAddServerProfile"
                >
                  <el-icon><component :is="showAddServerProfile ? Close : Plus" /></el-icon>
                  {{ showAddServerProfile ? '收起表单' : '新增供应商' }}
                </el-button>
              </div>

              <transition name="panel-reveal">
                <div v-if="showAddServerProfile" class="server-profile-form">
                  <div class="form-head">
                    <div>
                      <h3>新建供应商</h3>
                      <p>可先检测可用模型并验证连通性，确认无误后再保存到服务端。</p>
                    </div>
                    <button type="button" class="form-close" aria-label="关闭新增供应商表单" @click="closeAddServerProfile">
                      <el-icon><Close /></el-icon>
                    </button>
                  </div>
                  <div class="connection-form server-form-grid">
                    <el-form-item label="名称" required>
                      <el-input v-model="serverProfileDraft.name" placeholder="例如 glm-payg" />
                    </el-form-item>
                    <el-form-item label="类型" required>
                      <el-select v-model="serverProfileDraft.provider" class="wide-control">
                        <el-option v-for="p in serverProviderTypes" :key="p.value" :label="p.label" :value="p.value" />
                      </el-select>
                    </el-form-item>
                    <el-form-item label="API 地址" required class="form-field--full">
                      <el-input v-model="serverProfileDraft.base_url" placeholder="https://open.bigmodel.cn/api/paas/v4" />
                    </el-form-item>
                    <el-form-item label="模型" required class="model-probe-item form-field--full">
                      <div class="model-probe-field">
                        <el-select
                          v-if="serverProbeModels.length"
                          v-model="serverProfileDraft.model"
                          filterable
                          allow-create
                          default-first-option
                          placeholder="选择或输入模型"
                        >
                          <template v-if="serverProbeGoModels.length">
                            <el-option-group label="订阅内模型（OpenCode Go）">
                              <el-option v-for="m in serverProbeGoModels" :key="m" :label="m" :value="m" />
                            </el-option-group>
                            <el-option-group v-if="serverProbeNonGoModels.length" label="按余额计费">
                              <el-option v-for="m in serverProbeNonGoModels" :key="m" :label="m" :value="m" />
                            </el-option-group>
                          </template>
                          <template v-else>
                            <el-option v-for="m in serverProbeModels" :key="m" :label="m" :value="m" />
                          </template>
                        </el-select>
                        <el-input v-else v-model="serverProfileDraft.model" placeholder="glm-5.3-flash（可点右侧检测自动获取）" />
                        <el-button class="probe-action" :loading="serverProbeBusy" @click="probeServerModels">检测模型</el-button>
                        <el-button
                          class="probe-action probe-action--verify"
                          :loading="serverVerifyBusy"
                          :disabled="!serverProfileDraft.model.trim()"
                          @click="verifyServerModel"
                        >验证模型</el-button>
                      </div>
                      <div v-if="serverProbeHint" class="model-probe-hint">{{ serverProbeHint }}</div>
                      <div v-if="serverVerifyResult" class="model-probe-hint" :class="{ 'probe-verify-ok': serverVerifyResult.ok, 'probe-verify-fail': !serverVerifyResult.ok }">{{ serverVerifyResult.text }}</div>
                    </el-form-item>
                    <el-form-item label="API Key" required>
                      <el-input v-model="serverProfileDraft.api_key" type="password" show-password autocomplete="off" placeholder="留空则改用右侧密钥环境变量名" />
                    </el-form-item>
                    <el-form-item label="密钥环境变量名">
                      <el-input v-model="serverProfileDraft.api_key_env" placeholder="例如 GLM_API_KEY（支持 *_FILE）" />
                    </el-form-item>
                  </div>
                  <div class="form-actions">
                    <span class="form-actions-hint">保存后回到供应商列表，点击卡片即可切换为当前供应商。</span>
                    <div class="form-actions-buttons">
                      <el-button class="form-cancel" @click="closeAddServerProfile">取消</el-button>
                      <el-button type="primary" class="form-submit" :loading="serverActionBusy" @click="addServerProfile">保存到服务端</el-button>
                    </div>
                  </div>
                </div>
              </transition>

              <div class="server-model-section">
                <div class="model-subhead">
                  <div>
                    <h3>当前供应商模型</h3>
                    <p>当前生效的服务端供应商及其可用模型目录。</p>
                  </div>
                  <span class="model-count">{{ systemModelRows.length }} 个</span>
                </div>
                <div v-if="systemModelRows.length" class="system-model-grid">
                  <div
                    v-for="model in systemModelRows"
                    :key="model.id"
                    class="system-model-card"
                    :class="{ 'is-default': model.isDefault }"
                  >
                    <span class="system-model-dot" aria-hidden="true"></span>
                    <div class="system-model-copy">
                      <code>{{ model.id }}</code>
                      <div class="model-card-tags">
                        <span
                          v-for="tag in model.tags"
                          :key="tag"
                          class="model-badge"
                          :class="{ 'model-badge--ok': tag === '当前生效', 'model-badge--primary': tag === '配置模型' }"
                        >{{ tag }}</span>
                      </div>
                    </div>
                  </div>
                </div>
                <div v-else class="model-empty">
                  <strong>{{ serverProfilesLoading || modelCatalogLoading ? '正在读取模型目录…' : '还没有可用的服务端模型' }}</strong>
                  <span v-if="!serverProfilesLoading && !modelCatalogLoading">添加并启用一个服务端供应商后，这里会显示它的模型。</span>
                </div>
              </div>

              <div class="server-profile-section">
                <div class="model-subhead">
                  <div>
                    <h3>服务端供应商</h3>
                    <p>测试现有连接，或把另一家设为当前供应商。</p>
                  </div>
                  <span class="model-count">{{ serverProfiles.length }}</span>
                </div>
                <div class="server-profile-list" role="radiogroup" aria-label="服务端供应商" v-loading="serverProfilesLoading">
                  <div v-if="!serverProfilesLoading && !serverProfiles.length" class="server-profile-empty">
                    <span class="server-profile-empty-icon"><el-icon><Connection /></el-icon></span>
                    <strong>还没有服务端供应商</strong>
                    <p>点击右上角「新增供应商」，添加第一个可用连接。</p>
                  </div>
                  <div
                    v-for="profile in serverProfiles"
                    :key="profile.name"
                    class="server-profile-item"
                    :class="[
                      `provider-tint--${providerTone(profile.provider)}`,
                      { active: profile.active, unusable: !profile.usable }
                    ]"
                    role="radio"
                    :aria-checked="profile.active"
                    :aria-disabled="!profile.usable"
                    :tabindex="profile.usable && !profile.active ? 0 : -1"
                    @click="switchServerProfile(profile)"
                    @keydown.enter.prevent="switchServerProfile(profile)"
                    @keydown.space.prevent="switchServerProfile(profile)"
                  >
                    <span class="server-profile-mark" :class="`provider-tint--${providerTone(profile.provider)}`">
                      <img v-if="providerLogoSrc(profile.provider)" :src="providerLogoSrc(profile.provider)" alt="" class="provider-logo" draggable="false" />
                      <el-icon v-else class="provider-mark-symbol"><SetUp /></el-icon>
                    </span>
                    <span class="server-profile-copy">
                      <span class="server-profile-title">
                        <strong>{{ profile.name }}</strong>
                        <span class="server-state server-state--neutral">{{ providerTypeLabel(profile.provider) }}</span>
                        <span v-if="profile.active" class="server-state server-state--active">当前</span>
                        <span v-else-if="!profile.usable" class="server-state server-state--warn">缺密钥</span>
                      </span>
                      <span class="server-profile-meta">
                        <span class="meta-model-wrap">
                          <span class="meta-model-label">模型</span>
                          <code class="meta-model" :title="profile.model">{{ profile.model }}</code>
                        </span>
                        <span class="meta-host" :title="profile.base_url">{{ profileHost(profile.base_url) }}</span>
                      </span>
                      <span v-if="catalogModelsForProvider(profile.provider).length" class="profile-model-chips">
                        <span class="profile-model-chips-label">目录</span>
                        <span v-for="model in catalogModelsForProvider(profile.provider)" :key="model" class="meta-chip">{{ model }}</span>
                      </span>
                    </span>
                    <span class="server-profile-side">
                      <span v-if="serverTestResults[profile.name]" class="server-test-result" :class="{ ok: serverTestResults[profile.name].ok }">
                        <el-icon v-if="serverTestResults[profile.name].text.startsWith('测试中')" class="is-loading"><Loading /></el-icon>
                        {{ serverTestResults[profile.name].text }}
                      </span>
                      <el-button size="small" class="profile-action-btn" :disabled="serverActionBusy" @click.stop="testServerProfile(profile)">测试</el-button>
                      <span v-if="profile.active" class="profile-active-indicator">
                        <i aria-hidden="true"></i>使用中
                      </span>
                      <el-button
                        v-else-if="profile.usable"
                        size="small"
                        class="profile-action-btn profile-switch-btn"
                        :disabled="serverActionBusy"
                        @click.stop="switchServerProfile(profile)"
                      >启用</el-button>
                    </span>
                  </div>
                </div>
              </div>

              <div class="panel-note">
                <el-icon><InfoFilled /></el-icon>
                <span>服务端供应商对新对话与新任务即时生效，无需重启；切换影响整个部署。</span>
              </div>
            </div>
          </div>
        </div>
      </section>


      <section v-else-if="activeTab === 'voice'" class="settings-section">
        <div class="section-label">语音输出</div>
        <div class="setting-card">
          <div class="setting-row setting-row-control">
            <div>
              <strong>语音类型</strong>
              <p>选择语音讲解时使用的声音。</p>
            </div>
            <el-select v-model="settings.voice" class="inline-select">
              <el-option label="默认助手" value="default" />
              <el-option label="女声A" value="female" />
              <el-option label="男声A" value="male" />
              <el-option label="女声B" value="gentle" />
              <el-option label="男声B" value="lively" />
            </el-select>
          </div>
          <div class="setting-row setting-row-control">
            <div>
              <strong>语速</strong>
              <p>调整语音播放的速度。</p>
            </div>
            <div class="compact-slider">
              <el-slider v-model="settings.speed" :min="0.5" :max="2.0" :step="0.1" aria-label="语速" />
              <span>{{ settings.speed.toFixed(1) }}x</span>
            </div>
          </div>
          <div class="setting-row setting-row-control">
            <div>
              <strong>音调</strong>
              <p>调整语音输出的音调。</p>
            </div>
            <div class="compact-slider">
              <el-slider v-model="settings.pitch" :min="0.5" :max="2.0" :step="0.1" aria-label="音调" />
              <span>{{ settings.pitch.toFixed(1) }}x</span>
            </div>
          </div>
        </div>
      </section>

      <section v-else-if="activeTab === 'profile'" class="settings-profile" aria-label="个人资料">
        <UserProfileView embedded />
      </section>

      <footer v-if="activeTab !== 'profile'" class="settings-footer">
        <div class="hint"><el-icon><InfoFilled /></el-icon><span>{{ inlineHint }}</span></div>
        <div class="actions">
          <el-button @click="resetSettings">恢复默认</el-button>
          <el-button type="primary" @click="saveSettings">保存设置</el-button>
        </div>
      </footer>
    </main>
  </div>
</template>

<script setup lang="ts">
import { localFetch } from '@/platform/api'
import { computed, defineAsyncComponent, onMounted, ref, watch, type Component } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute, useRouter } from 'vue-router'
import { useUserStore } from '@/stores/user'
import { apiUrl } from '@/platform/api'
import { ArrowLeft, Brush, ChatDotRound, Check, Close, Connection, Cpu, InfoFilled, Key, Loading, Lock, Microphone, Plus, Search, SetUp, Setting, User } from '@element-plus/icons-vue'
import { isColorMode, useTheme, type ColorMode } from '@/composables/useTheme'
import { UI_ZOOM_BASE, UI_ZOOM_MAX_LEVEL, UI_ZOOM_MIN_LEVEL, UI_ZOOM_STORAGE_KEY, setUiZoomLevel, uiZoomPercentage, uiZoomState } from '@/composables/useUiZoom'
import { colorSchemes, isDarkColorScheme, type ColorSchemeId } from '@/themes/presets'
import { useBrand } from '@/features/brand/useBrand'
import { DEFAULT_BRAND_ID, type BrandId } from '@/features/brand/brandPacks'
import { APP_SETTINGS_SAVED_EVENT, applyCompanionEnabled } from '@/features/companion/enabled'
import {
  CHAT_FONT_SIZE_DEFAULT,
  CHAT_FONT_SIZE_MAX,
  CHAT_FONT_SIZE_MIN,
  CHAT_FONT_SIZE_STEP,
  applyChatFontSize,
  normalizeChatFontSize
} from '@/features/chat/chatFontSize'
import {
  applyProviderPreset,
  getDefaultModelSettings,
  loadModelSettings,
  modelProviderPresets,
  saveModelSettings,
  type ModelProviderId,
  type ModelProviderPreset
} from '@/config/modelSettings'

type TabId = 'general' | 'appearance' | 'privacy' | 'chat' | 'model' | 'voice' | 'profile'
type NavigationItem = {
  id: TabId | 'profile'
  label: string
  icon: Component
  route?: string
}

interface AppSettings {
  colorScheme: ColorSchemeId
  colorMode: ColorMode
  brand: BrandId
  language: 'zh-CN' | 'en'
  primaryColor: string
  defaultPermission: boolean
  fullAccess: boolean
  workspaceFolder: string
  compactSidebar: boolean
  chatFontSize: number
  showStatusBar: boolean
  companionEnabled: boolean
  storageLocation: 'local' | 'cloud'
  autoDelete: 'never' | '7' | '30'
  autoSend: boolean
  messageSound: boolean
  historyRetention: '1' | '7' | '30' | 'forever'
  voice: 'default' | 'female' | 'male' | 'gentle' | 'lively'
  speed: number
  pitch: number
}

const { locale } = useI18n()
const { currentScheme, setColorMode } = useTheme()
const { themedBrandOptions, setBrand } = useBrand()
const router = useRouter()
const route = useRoute()
const userStore = useUserStore()
const UserProfileView = defineAsyncComponent(() => import('@/views/UserView.vue'))

const tabs = [
  { id: 'general' as TabId, label: '常规', icon: Setting },
  { id: 'appearance' as TabId, label: '外观', icon: Brush },
  { id: 'privacy' as TabId, label: '隐私', icon: Lock },
  { id: 'chat' as TabId, label: '对话', icon: ChatDotRound },
  { id: 'model' as TabId, label: '模型', icon: Cpu },
  { id: 'voice' as TabId, label: '语音', icon: Microphone },
  { id: 'profile' as TabId, label: '个人资料', icon: User }
]

const settingsSections: Array<{ label: string; items: NavigationItem[] }> = [
  {
    label: '偏好',
    items: [
      { id: 'general', label: '常规', icon: Setting },
      { id: 'appearance', label: '外观', icon: Brush },
      { id: 'voice', label: '语音', icon: Microphone },
      { id: 'privacy', label: '隐私', icon: Key }
    ]
  },
  {
    label: '工作区',
    items: [
      { id: 'chat', label: '对话', icon: ChatDotRound },
      { id: 'model', label: '模型', icon: Cpu }
    ]
  }
]

const THEME_TONES: Record<string, string> = {
  'codex-dark': 'dark',
  'one-dark-modern': 'dark',
  'catppuccin-mocha': 'dark',
  'claude-warm': 'light',
  'blue-purple': 'light',
  'tea-green': 'soft'
}

const colorModeOptions: Array<{ id: ColorMode; label: string }> = [
  { id: 'light', label: '浅色' },
  { id: 'system', label: '跟随系统' },
  { id: 'dark', label: '深色' }
]

const themeOptions = colorSchemes.map((theme) => ({
  id: theme.id,
  label: theme.name,
  nameEn: theme.nameEn,
  tone: THEME_TONES[theme.id] || 'light',
  accent: theme.previewColor,
  bgApp: theme.variables['--bg-app'],
  bgPanel: theme.variables['--bg-sidebar'],
  bgCard: theme.variables['--bg-card'],
  fg: theme.variables['--text-primary'],
  border: theme.variables['--border-light']
}))

const activeThemeOption = computed(() => themeOptions.find((theme) => theme.id === settings.value.colorScheme) || themeOptions[0])

const themeDetailRows = computed(() => [
  { label: '强调色', desc: '设置高亮显示和选中控件的颜色。', value: activeThemeOption.value.accent },
  { label: '背景', desc: '设置应用内容的背景颜色。', value: activeThemeOption.value.bgApp },
  { label: '前景', desc: '选择主要文本颜色。', value: activeThemeOption.value.fg }
])

const defaultSettings = (): AppSettings => ({
  colorScheme: 'codex-dark',
  colorMode: 'dark',
  brand: DEFAULT_BRAND_ID,
  language: 'zh-CN',
  primaryColor: '#4f46e5',
  defaultPermission: true,
  fullAccess: false,
  workspaceFolder: '',
  compactSidebar: false,
  chatFontSize: CHAT_FONT_SIZE_DEFAULT,
  showStatusBar: true,
  companionEnabled: true,
  storageLocation: 'local',
  autoDelete: 'never',
  autoSend: false,
  messageSound: true,
  historyRetention: '7',
  voice: 'default',
  speed: 1.0,
  pitch: 1.0
})

const settings = ref<AppSettings>(defaultSettings())
const chatFontSizeModel = computed({
  get: () => settings.value.chatFontSize,
  set: (value: number) => {
    settings.value.chatFontSize = normalizeChatFontSize(value)
    applyChatFontSize(settings.value.chatFontSize)
  }
})
const modelSettings = ref(getDefaultModelSettings())
const tabIds: TabId[] = ['general', 'appearance', 'privacy', 'chat', 'model', 'voice', 'profile']
const isTabId = (value: unknown): value is TabId => typeof value === 'string' && tabIds.includes(value as TabId)
const activeTab = ref<TabId>(isTabId(route.query.tab) ? route.query.tab : 'general')
const searchTerm = ref('')
const lastSaved = ref<Date | null>(null)
const inlineHint = ref('修改后点击“保存设置”即可生效。')

const currentTab = computed(() => tabs.find((tab) => tab.id === activeTab.value) || tabs[0])
const visibleSections = computed(() => {
  const query = searchTerm.value.trim().toLowerCase()
  if (!query) return settingsSections
  return settingsSections
    .map((section) => ({
      ...section,
      items: section.items.filter((item) => item.label.toLowerCase().includes(query))
    }))
    .filter((section) => section.items.length)
})
const lastSavedText = computed(() => {
  if (!lastSaved.value) return '尚未保存'
  return lastSaved.value.toLocaleTimeString('zh-CN', { hour12: false })
})

function applyTheme(): void {
  settings.value.colorScheme = setColorMode(settings.value.colorMode, settings.value.colorScheme)
}

function handleThemeChange(schemeId: ColorSchemeId): void {
  settings.value.colorMode = isDarkColorScheme(schemeId) ? 'dark' : 'light'
  applyTheme()
}

function selectColorMode(mode: ColorMode): void {
  settings.value.colorMode = mode
  applyTheme()
}

// 跟随系统时，操作系统明暗切换会由 useTheme 应用新方案，这里同步下拉与色值展示。
watch(currentScheme, (schemeId) => {
  if (settings.value.colorMode === 'system' && settings.value.colorScheme !== schemeId) {
    settings.value.colorScheme = schemeId
  }
})

// 品牌标与主题同口径：卡片点击即应用（滤镜 + favicon），「保存设置」统一落盘。
function applyBrand(): void {
  setBrand(settings.value.brand)
}

// 界面缩放：档位是唯一事实源（Ctrl+滚轮/快捷键与滑杆共用，持久化在独立键）。
const uiZoomLevelModel = computed({
  get: () => uiZoomState.level,
  set: (level: number) => setUiZoomLevel(level)
})

// 旧版「字体大小」(12–20px) 从未真正生效（只写了无人消费的 CSS 变量），
// 迁移为整体缩放档位：14px = 100%。直接写存储键——本组件挂载早于 App.vue
// 的缩放初始化，此时 setUiZoomLevel 还是空操作，由启动读取存储值生效。
const LEGACY_BASE_FONT_SIZE = 14

function migrateLegacyFontSize(legacy: unknown): void {
  const px = Number(legacy)
  if (!Number.isFinite(px) || px === LEGACY_BASE_FONT_SIZE) return
  if (localStorage.getItem(UI_ZOOM_STORAGE_KEY) !== null) return
  const level = Math.log(px / LEGACY_BASE_FONT_SIZE) / Math.log(UI_ZOOM_BASE)
  localStorage.setItem(UI_ZOOM_STORAGE_KEY, String(level))
  setUiZoomLevel(level)
}

function handleLanguageChange(newLang: 'zh-CN' | 'en'): void {
  locale.value = newLang
  inlineHint.value = `语言已切换为 ${newLang === 'zh-CN' ? '简体中文' : 'English'}，记得保存设置。`
}

// 知宝开关即时生效：翻转即写盘并广播（v-model 已先更新草稿，change 时读草稿即新值），
// 不等「保存设置」；其余设置项仍走统一的保存口径。
function handleCompanionToggle(): void {
  applyCompanionEnabled(settings.value.companionEnabled)
}

function goBack(): void {
  if (window.history.length > 1) {
    router.back()
    return
  }
  void router.push('/chat')
}

function selectSettingsItem(item: NavigationItem): void {
  if (item.route) {
    router.push(item.route)
    return
  }
  activeTab.value = item.id as TabId
  if (route.query.tab) {
    void router.replace({ path: '/settings', query: {} })
  }
}

watch(() => route.query.tab, value => {
  if (isTabId(value) && value !== activeTab.value) {
    activeTab.value = value
  }
})

function loadSettings(): void {
  const saved = localStorage.getItem('appSettings')
  if (!saved) return
  try {
    const parsed = JSON.parse(saved) as Partial<AppSettings> & { theme?: unknown; fontSize?: unknown }
    const { theme: _legacyTheme, fontSize: _legacyFontSize, ...savedSettings } = parsed
    migrateLegacyFontSize(parsed.fontSize)
    const merged = { ...defaultSettings(), ...savedSettings } as AppSettings
    merged.chatFontSize = normalizeChatFontSize(merged.chatFontSize)
    if (!isColorMode(parsed.colorMode)) {
      merged.colorMode = isDarkColorScheme(merged.colorScheme) ? 'dark' : 'light'
    }
    settings.value = merged
    locale.value = settings.value.language
    applyTheme()
    applyBrand()
    applyChatFontSize(settings.value.chatFontSize)
    inlineHint.value = '已读取本地设置。'
  } catch {
    settings.value = defaultSettings()
    inlineHint.value = '本地设置解析失败，已使用默认配置。'
  }
}

function saveSettings(): void {
  if (modelSettings.value.provider !== 'system') {
    if (!modelSettings.value.baseUrl.trim() || !modelSettings.value.apiKey.trim() || !modelSettings.value.selectedModel.trim()) {
      activeTab.value = 'model'
      inlineHint.value = '请完整填写 API 地址、API Key 和默认模型。'
      return
    }
    if (!/^https?:\/\//i.test(modelSettings.value.baseUrl.trim())) {
      activeTab.value = 'model'
      inlineHint.value = 'API 地址必须以 http:// 或 https:// 开头。'
      return
    }
  }
  localStorage.setItem('appSettings', JSON.stringify(settings.value))
  window.dispatchEvent(new CustomEvent(APP_SETTINGS_SAVED_EVENT))
  saveModelSettings(modelSettings.value)
  applyTheme()
  applyChatFontSize(settings.value.chatFontSize)
  lastSaved.value = new Date()
  inlineHint.value = '设置已保存。'
}

function resetSettings(): void {
  settings.value = defaultSettings()
  modelSettings.value = getDefaultModelSettings()
  locale.value = 'zh-CN'
  localStorage.removeItem('appSettings')
  window.dispatchEvent(new CustomEvent(APP_SETTINGS_SAVED_EVENT))
  localStorage.removeItem(UI_ZOOM_STORAGE_KEY)
  setUiZoomLevel(0)
  saveModelSettings(modelSettings.value)
  applyTheme()
  applyBrand()
  applyChatFontSize(settings.value.chatFontSize)
  lastSaved.value = new Date()
  inlineHint.value = '已恢复默认设置。'
}

onMounted(() => {
  loadSettings()
  modelSettings.value = loadModelSettings()
  void userStore.loadCurrentUser()
  if (activeTab.value === 'model') {
    void loadServerProfiles()
    void loadModelCatalog()
  }
})

function selectProvider(provider: ModelProviderId): void {
  modelSettings.value = applyProviderPreset(modelSettings.value, provider)
  inlineHint.value = provider === 'system' ? '已选择服务端默认模型。' : '请检查 API Key 后保存设置。'
  if (provider === 'system') {
    if (!serverProfiles.value.length) void loadServerProfiles()
    if (!providerModelCatalog.value.length && !chatModelCatalog.value) void loadModelCatalog()
  }
}

// ---- 服务端供应商档案（热切换，无需重启） ----

interface ServerProfile {
  name: string
  provider: string
  base_url: string
  model: string
  key_source: string
  usable: boolean
  active: boolean
}

const serverProfiles = ref<ServerProfile[]>([])
const serverProfilesLoading = ref(false)
const serverActionBusy = ref(false)
const showAddServerProfile = ref(false)
const serverTestResults = ref<Record<string, { ok: boolean; text: string }>>({})
const serverProviderTypes = [
  { value: 'glm', label: '智谱 GLM' },
  { value: 'deepseek', label: 'DeepSeek' },
  { value: 'qwen', label: '通义千问' },
  { value: 'openai-compatible', label: 'OpenAI 兼容' }
]
const serverProfileDraft = ref({ name: '', provider: 'openai-compatible', base_url: '', model: '', api_key: '', api_key_env: '' })
// 草稿模型探测：地址+密钥填好后可一键拉取端点模型清单，免去盲填模型 ID。
const serverProbeBusy = ref(false)
const serverProbeModels = ref<string[]>([])
const serverProbeHint = ref('')
// 订阅内模型（OpenCode 目录的 go 字段）：分组展示并优先自动选中，误选余额计费模型会 402。
const serverProbeGoModels = ref<string[]>([])
const serverProbeNonGoModels = computed(() => {
  const covered = new Set(serverProbeGoModels.value)
  return serverProbeModels.value.filter(m => !covered.has(m))
})
// 单模型真实验证：目录接口没有权限元数据，"能不能用"只有真实调用能回答。
const serverVerifyBusy = ref(false)
const serverVerifyResult = ref<{ ok: boolean; text: string } | null>(null)

// ---- 模型页展示辅助：服务商品牌色、单字徽标与当前来源概览 ----

const PROVIDER_TONES: Record<string, string> = {
  system: 'system',
  qwen: 'qwen',
  deepseek: 'deepseek',
  glm: 'glm',
  openai: 'openai',
  custom: 'custom',
  'openai-compatible': 'custom'
}

function providerTone(provider: string): string {
  return PROVIDER_TONES[provider] || 'slate'
}

// 供应商官方 Logo：服务端与本地直连使用同一套品牌图
const PROVIDER_LOGO_SOURCES: Record<string, string> = {
  qwen: '/provider-logos/qwen.svg',
  deepseek: '/provider-logos/deepseek.svg',
  glm: '/provider-logos/glm.svg',
  openai: '/provider-logos/openai.svg'
}

function providerLogoSrc(provider: string): string {
  return PROVIDER_LOGO_SOURCES[provider] || ''
}

function providerTypeLabel(provider: string): string {
  return serverProviderTypes.find(item => item.value === provider)?.label || provider || '自定义'
}

// ---- 服务端模型目录与双栏模型页辅助 ----

interface ProviderModelCatalogEntry {
  provider: string
  models: string[]
  status?: string
}

interface ChatModelCatalogPayload {
  models?: string[]
  default_model?: string
  provider?: string
}

interface LocalModelRow {
  id: string
  source: 'manual' | 'catalog'
  removable: boolean
}

interface SystemModelRow {
  id: string
  tags: string[]
  isDefault: boolean
}

const providerModelCatalog = ref<ProviderModelCatalogEntry[]>([])
const chatModelCatalog = ref<{ models: string[]; default_model: string; provider: string } | null>(null)
const modelCatalogLoading = ref(false)
const localModelInput = ref('')

const activeServerProfile = computed(() => serverProfiles.value.find(profile => profile.active) || null)

function catalogModelsForProvider(provider: string): string[] {
  if (!provider) return []
  const entry = providerModelCatalog.value.find(item => item.provider === provider)
  return Array.isArray(entry?.models) ? entry.models.filter(model => typeof model === 'string' && model.trim()) : []
}

function providerRailMeta(provider: ModelProviderPreset): string {
  if (provider.id === 'system') {
    const active = activeServerProfile.value
    if (!active) return '服务端统一调度'
    const activeModel = chatModelCatalog.value?.default_model?.trim() || active.model
    return `${active.name} · ${activeModel}`
  }
  if (modelSettings.value.provider === provider.id) {
    return modelSettings.value.selectedModel.trim() || '尚未选择模型'
  }
  const saved = modelSettings.value.providerConnections?.[provider.id as Exclude<ModelProviderId, 'system'>]
  if (saved) return saved.selectedModel?.trim() || saved.models?.[0] || profileHost(saved.baseUrl)
  return profileHost(provider.baseUrl) || '浏览器直连'
}

const localModelRows = computed<LocalModelRow[]>(() => {
  if (modelSettings.value.provider === 'system') return []
  const rows: LocalModelRow[] = []
  const seen = new Set<string>()
  for (const raw of modelSettings.value.models) {
    const id = raw.trim()
    if (!id || seen.has(id)) continue
    seen.add(id)
    rows.push({ id, source: 'manual', removable: true })
  }
  for (const id of catalogModelsForProvider(modelSettings.value.provider)) {
    if (seen.has(id)) continue
    seen.add(id)
    rows.push({ id, source: 'catalog', removable: false })
  }
  return rows
})

const systemModelRows = computed<SystemModelRow[]>(() => {
  const active = activeServerProfile.value
  if (!active) return []
  const configured = active.model.trim()
  const chatDefault = chatModelCatalog.value?.default_model?.trim() || ''
  const catalog = catalogModelsForProvider(active.provider)
  const chatModels = chatModelCatalog.value?.models || []
  const candidates: Array<{ id: string; fromCatalog: boolean }> = []
  if (configured) candidates.push({ id: configured, fromCatalog: false })
  for (const id of catalog) candidates.push({ id, fromCatalog: true })
  for (const id of chatModels) candidates.push({ id, fromCatalog: true })
  const seen = new Set<string>()
  const rows: SystemModelRow[] = []
  for (const item of candidates) {
    const id = item.id.trim()
    if (!id || seen.has(id)) continue
    seen.add(id)
    const isDefault = chatDefault ? id === chatDefault : id === configured
    const tags: string[] = []
    if (id === configured) tags.push('配置模型')
    if (isDefault) tags.push('当前生效')
    if (item.fromCatalog) tags.push('服务端目录')
    rows.push({ id, tags, isDefault })
  }
  return rows
})

function selectLocalModel(model: string): void {
  const id = model.trim()
  if (!id) return
  if (!modelSettings.value.models.includes(id)) {
    modelSettings.value.models = [...modelSettings.value.models, id]
  }
  modelSettings.value.selectedModel = id
  inlineHint.value = `已选择默认模型 ${id}，保存后生效。`
}

function addLocalModel(): void {
  const model = localModelInput.value.trim()
  if (!model) return
  if (!modelSettings.value.models.includes(model)) {
    modelSettings.value.models = [...modelSettings.value.models, model]
  }
  if (!modelSettings.value.selectedModel.trim()) {
    modelSettings.value.selectedModel = model
  }
  localModelInput.value = ''
  inlineHint.value = `已添加模型 ${model}，保存后生效。`
}

function removeLocalModel(model: string): void {
  modelSettings.value.models = modelSettings.value.models.filter(item => item !== model)
  if (modelSettings.value.selectedModel === model) {
    modelSettings.value.selectedModel = modelSettings.value.models[0] || ''
  }
}

function openAddServerProfileFromRail(): void {
  if (modelSettings.value.provider !== 'system') {
    modelSettings.value = applyProviderPreset(modelSettings.value, 'system')
    if (!serverProfiles.value.length) void loadServerProfiles()
  }
  if (!providerModelCatalog.value.length && !chatModelCatalog.value) void loadModelCatalog()
  if (!showAddServerProfile.value) toggleAddServerProfile()
}

const activeProvider = computed(() => (
  modelProviderPresets.find(provider => provider.id === modelSettings.value.provider) || modelProviderPresets[0]
))

const currentModelOverview = computed(() => {
  if (modelSettings.value.provider === 'system') {
    const active = serverProfiles.value.find(profile => profile.active)
    if (active) {
      return {
        title: '系统默认',
        model: chatModelCatalog.value?.default_model?.trim() || active.model,
        detail: `服务端统一调度 · 当前由 ${active.name}（${providerTypeLabel(active.provider)}）提供服务`,
        status: '服务端生效中',
        tone: 'ok'
      }
    }
    return {
      title: '系统默认',
      model: '',
      detail: serverProfilesLoading.value ? '正在读取服务端供应商配置…' : '服务端尚未激活可用的供应商。',
      status: serverProfilesLoading.value ? '读取中' : '未配置',
      tone: serverProfilesLoading.value ? 'idle' : 'warn'
    }
  }
  const baseUrl = modelSettings.value.baseUrl.trim()
  const selectedModel = modelSettings.value.selectedModel.trim()
  const complete = Boolean(baseUrl && selectedModel && modelSettings.value.apiKey.trim())
  return {
    title: activeProvider.value.name,
    model: selectedModel,
    detail: baseUrl ? `浏览器直连 · ${profileHost(baseUrl)}` : '浏览器直连 · 尚未填写 API 地址',
    status: complete ? '本地配置就绪' : '待完善配置',
    tone: complete ? 'ok' : 'warn'
  }
})

function profileHost(url: string): string {
  try {
    return new URL(url).host
  } catch {
    return url
  }
}

async function serverFetch(path: string, init?: RequestInit): Promise<Response> {

  return localFetch(apiUrl(path), {
    ...init,
    headers: {
      'Content-Type': 'application/json',
      ...init?.headers
    }
  })
}

async function loadServerProfiles(): Promise<void> {
  serverProfilesLoading.value = true
  try {
    const response = await serverFetch('/ai/llm/profiles')
    if (!response.ok) return
    const data = await response.json() as { profiles?: ServerProfile[] }
    serverProfiles.value = Array.isArray(data.profiles) ? data.profiles : []
  } catch {
    // 服务端不可达时保持空列表，提示交给 el-loading 消失后的空态
  } finally {
    serverProfilesLoading.value = false
  }
}

async function loadModelCatalog(): Promise<void> {
  modelCatalogLoading.value = true
  try {
    const [catalogResult, chatResult] = await Promise.allSettled([
      serverFetch('/ai/llm/provider-models'),
      serverFetch('/ai/chat/models')
    ])
    if (catalogResult.status === 'fulfilled' && catalogResult.value.ok) {
      const data = await catalogResult.value.json().catch(() => ({})) as { catalogs?: ProviderModelCatalogEntry[] }
      providerModelCatalog.value = Array.isArray(data.catalogs)
        ? data.catalogs.filter(item => item && typeof item.provider === 'string' && Array.isArray(item.models))
        : []
    }
    if (chatResult.status === 'fulfilled' && chatResult.value.ok) {
      const data = await chatResult.value.json().catch(() => ({})) as ChatModelCatalogPayload
      chatModelCatalog.value = {
        models: Array.isArray(data.models) ? data.models.filter((model): model is string => typeof model === 'string') : [],
        default_model: typeof data.default_model === 'string' ? data.default_model : '',
        provider: typeof data.provider === 'string' ? data.provider : ''
      }
    }
  } catch {
    // 模型目录读取失败时，仍保留服务端配置模型与本地已添加模型。
  } finally {
    modelCatalogLoading.value = false
  }
}

async function switchServerProfile(profile: ServerProfile): Promise<void> {
  if (profile.active || !profile.usable || serverActionBusy.value) return
  serverActionBusy.value = true
  try {
    const response = await serverFetch('/ai/llm/profiles/active', {
      method: 'POST',
      body: JSON.stringify({ name: profile.name })
    })
    const data = await response.json().catch(() => ({})) as { profiles?: ServerProfile[]; detail?: string }
    if (!response.ok) {
      inlineHint.value = data.detail || '切换失败，请稍后再试。'
      return
    }
    serverProfiles.value = Array.isArray(data.profiles) ? data.profiles : []
    serverTestResults.value = {}
    void loadModelCatalog()
    inlineHint.value = `已切换到 ${profile.name}，新对话与新任务立即生效。`
  } catch {
    inlineHint.value = '切换失败，服务端不可达。'
  } finally {
    serverActionBusy.value = false
  }
}

async function testServerProfile(profile: ServerProfile): Promise<void> {
  if (serverActionBusy.value) return
  serverActionBusy.value = true
  serverTestResults.value = { ...serverTestResults.value, [profile.name]: { ok: true, text: '测试中…' } }
  try {
    const response = await serverFetch('/ai/llm/profiles/test', {
      method: 'POST',
      body: JSON.stringify({ name: profile.name })
    })
    const data = await response.json().catch(() => ({})) as { ok?: boolean; error?: string; latency_ms?: number | null; detail?: string }
    if (!response.ok) {
      serverTestResults.value = { ...serverTestResults.value, [profile.name]: { ok: false, text: data.detail || '测试失败' } }
      return
    }
    serverTestResults.value = {
      ...serverTestResults.value,
      [profile.name]: data.ok
        ? { ok: true, text: `连通 ${data.latency_ms ?? '?'}ms` }
        : { ok: false, text: data.error || '连通失败' }
    }
  } catch {
    serverTestResults.value = { ...serverTestResults.value, [profile.name]: { ok: false, text: '服务端不可达' } }
  } finally {
    serverActionBusy.value = false
  }
}

function toggleAddServerProfile(): void {
  showAddServerProfile.value = !showAddServerProfile.value
  if (showAddServerProfile.value) {
    serverProbeModels.value = []
    serverProbeGoModels.value = []
    serverProbeHint.value = ''
    serverVerifyResult.value = null
  }
}

function closeAddServerProfile(): void {
  showAddServerProfile.value = false
}

async function probeServerModels(): Promise<void> {
  const draft = serverProfileDraft.value
  if (serverProbeBusy.value) return
  if (!draft.base_url.trim() || (!draft.api_key.trim() && !draft.api_key_env.trim())) {
    inlineHint.value = '请先填写 API 地址与 API Key，再检测模型。'
    return
  }
  serverProbeBusy.value = true
  serverProbeHint.value = '检测中…'
  try {
    const response = await serverFetch('/ai/llm/profiles/probe', {
      method: 'POST',
      body: JSON.stringify({
        base_url: draft.base_url.trim(),
        api_key: draft.api_key.trim(),
        api_key_env: draft.api_key_env.trim()
      })
    })
    const data = await response.json().catch(() => ({})) as {
      ok?: boolean
      models?: string[]
      go_covered?: string[]
      total_detected?: number
      provider_suggestion?: string
      error?: string
      detail?: string
      latency_ms?: number | null
    }
    if (!response.ok) {
      serverProbeModels.value = []
      serverProbeGoModels.value = []
      serverProbeHint.value = data.detail || '检测失败，请手动填写模型。'
      return
    }
    if (!data.ok) {
      // 端点不实现 GET /models 等探测失败：回落自由填写
      serverProbeModels.value = []
      serverProbeGoModels.value = []
      serverProbeHint.value = `检测失败（${data.error || '未知错误'}），请手动填写模型。`
      return
    }
    serverProbeModels.value = Array.isArray(data.models) ? data.models : []
    serverProbeGoModels.value = Array.isArray(data.go_covered) ? data.go_covered : []
    if (data.provider_suggestion) serverProfileDraft.value.provider = data.provider_suggestion
    if (serverProbeModels.value.length) {
      if (!serverProbeModels.value.includes(serverProfileDraft.value.model)) {
        // 优先自动选中订阅内模型：余额计费模型在空余额账户下必然 402
        serverProfileDraft.value.model = serverProbeGoModels.value[0] ?? serverProbeModels.value[0]
      }
      // 聚合网关的目录混有 embedding/video 等非对话条目，服务端已按 type 剔除。
      const total = typeof data.total_detected === 'number' ? data.total_detected : serverProbeModels.value.length
      const filteredNote = total > serverProbeModels.value.length ? `，已过滤 ${total - serverProbeModels.value.length} 个非对话模型` : ''
      const goNote = serverProbeGoModels.value.length
        ? `，其中 ${serverProbeGoModels.value.length} 个在订阅内`
        : ''
      serverProbeHint.value = `已检测到 ${serverProbeModels.value.length} 个模型${goNote}${filteredNote}（${data.latency_ms ?? '?'}ms）。`
    } else {
      serverProbeHint.value = '该端点未返回模型清单，请手动填写模型。'
    }
  } catch {
    serverProbeModels.value = []
    serverProbeHint.value = '检测失败，服务端不可达，请手动填写模型。'
  } finally {
    serverProbeBusy.value = false
  }
}

async function verifyServerModel(): Promise<void> {
  const draft = serverProfileDraft.value
  if (serverVerifyBusy.value || serverProbeBusy.value) return
  if (!draft.base_url.trim() || (!draft.api_key.trim() && !draft.api_key_env.trim())) {
    inlineHint.value = '请先填写 API 地址与 API Key，再验证模型。'
    return
  }
  serverVerifyBusy.value = true
  serverVerifyResult.value = null
  try {
    const response = await serverFetch('/ai/llm/profiles/verify-model', {
      method: 'POST',
      body: JSON.stringify({
        base_url: draft.base_url.trim(),
        api_key: draft.api_key.trim(),
        api_key_env: draft.api_key_env.trim(),
        model: draft.model.trim()
      })
    })
    const data = await response.json().catch(() => ({})) as { ok?: boolean; error?: string; latency_ms?: number; detail?: string }
    if (!response.ok) {
      serverVerifyResult.value = { ok: false, text: data.detail || '验证失败。' }
      return
    }
    serverVerifyResult.value = data.ok
      ? { ok: true, text: `验证通过（${data.latency_ms ?? '?'}ms），该模型可正常调用。` }
      : { ok: false, text: `验证失败：${data.error || '未知错误'}` }
  } catch {
    serverVerifyResult.value = { ok: false, text: '验证失败，服务端不可达。' }
  } finally {
    serverVerifyBusy.value = false
  }
}

async function addServerProfile(): Promise<void> {
  const draft = serverProfileDraft.value
  if (!draft.name.trim() || !draft.base_url.trim() || !draft.model.trim()) {
    inlineHint.value = '请完整填写名称、API 地址和模型。'
    return
  }
  if (!draft.api_key.trim() && !draft.api_key_env.trim()) {
    inlineHint.value = '请填写 API Key，或指定服务端已有的密钥环境变量名。'
    return
  }
  serverActionBusy.value = true
  try {
    const response = await serverFetch('/ai/llm/profiles', {
      method: 'POST',
      body: JSON.stringify({ ...draft, name: draft.name.trim() })
    })
    const data = await response.json().catch(() => ({})) as { profiles?: ServerProfile[]; detail?: string }
    if (!response.ok) {
      inlineHint.value = data.detail || '保存失败，请检查填写内容。'
      return
    }
    serverProfiles.value = Array.isArray(data.profiles) ? data.profiles : []
    void loadModelCatalog()
    serverProfileDraft.value = { name: '', provider: 'openai-compatible', base_url: '', model: '', api_key: '', api_key_env: '' }
    serverProbeModels.value = []
    serverProbeGoModels.value = []
    serverProbeHint.value = ''
    serverVerifyResult.value = null
    showAddServerProfile.value = false
    inlineHint.value = '供应商已保存，点击对应卡片即可切换。'
  } catch {
    inlineHint.value = '保存失败，服务端不可达。'
  } finally {
    serverActionBusy.value = false
  }
}

watch(activeTab, (tab) => {
  if (tab !== 'model') return
  if (!serverProfiles.value.length) void loadServerProfiles()
  void loadModelCatalog()
})

// 换地址后旧候选清单即失效，回落自由填写，避免张冠李戴的模型列表
watch(() => serverProfileDraft.value.base_url, () => {
  serverProbeModels.value = []
  serverProbeGoModels.value = []
  serverProbeHint.value = ''
  serverVerifyResult.value = null
})
// 换模型后旧验证结论不再成立
watch(() => serverProfileDraft.value.model, () => {
  serverVerifyResult.value = null
})

</script>


<style scoped>
/* 个人设置视觉层：窄侧栏承载定位，主区域保持安静的纵向阅读节奏。 */
.settings-view {
  width: 100%;
  height: 100%;
  min-height: 0;
  padding: 0;
  display: grid;
  grid-template-columns: minmax(210px, 250px) minmax(0, 1fr);
  overflow: hidden;
  background: var(--bg-app);
  color: var(--text-primary);
}

.settings-rail {
  min-width: 0;
  min-height: 0;
  padding: 22px 12px 14px;
  display: flex;
  flex-direction: column;
  background: color-mix(in srgb, var(--bg-sidebar) 78%, var(--bg-app));
}

.back-to-app,
.settings-nav-item {
  border: 1px solid transparent;
  background: transparent;
  color: var(--text-secondary);
  font: inherit;
  cursor: pointer;
  transition: var(--transition);
}

.back-to-app {
  min-height: 34px;
  padding: 0 10px;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  align-self: flex-start;
  border-radius: var(--radius-control);
  font-size: 12px;
}

.back-to-app:hover,
.back-to-app:focus-visible {
  color: var(--text-primary);
  background: var(--bg-input);
}

.back-to-app .el-icon {
  font-size: 15px;
}

.settings-search {
  height: 36px;
  margin: 18px 0 14px;
  padding: 0 11px;
  display: flex;
  align-items: center;
  gap: 8px;
  border-radius: 10px;
  background: color-mix(in srgb, var(--bg-input) 88%, transparent);
  color: var(--text-muted);
}

.settings-search:focus-within {
  box-shadow: 0 0 0 1px var(--primary-color) inset;
  color: var(--primary-color);
}

.settings-search input {
  width: 100%;
  min-width: 0;
  border: 0;
  outline: 0;
  background: transparent;
  color: var(--text-primary);
  font: inherit;
  font-size: 12px;
}

.settings-search input::placeholder {
  color: var(--text-muted);
}

.settings-nav {
  min-height: 0;
  flex: 1;
  overflow-y: auto;
  padding: 0 1px 12px;
}

.settings-nav-section {
  margin-bottom: 20px;
}

.settings-nav-section h2 {
  padding: 0 10px;
  margin: 0 0 7px;
  color: var(--text-muted);
  font: 600 11px/1.4 var(--font-sans);
  letter-spacing: .04em;
}

.settings-nav-item {
  width: 100%;
  min-height: 35px;
  padding: 0 10px;
  display: flex;
  align-items: center;
  gap: 9px;
  border-radius: 9px;
  text-align: left;
  font-size: 12px;
}

.settings-nav-item .el-icon {
  flex: 0 0 16px;
  color: var(--text-muted);
  font-size: 15px;
}

.settings-nav-item:hover,
.settings-nav-item:focus-visible {
  color: var(--text-primary);
  background: var(--bg-input);
}

.settings-nav-item:hover .el-icon,
.settings-nav-item:focus-visible .el-icon {
  color: var(--primary-color);
}

/* 选中态 = VS Code 列表选中式：柔和中性圆角底 + 文字提亮，无强调色、无竖条 */
.settings-nav-item.active {
  color: var(--text-primary);
  font-weight: 500;
  background: color-mix(in srgb, var(--text-primary) 9%, transparent);
  box-shadow: none;
}

.settings-nav-item.active .el-icon {
  color: var(--text-primary);
}

.settings-nav-item .item-arrow {
  margin-left: auto;
  color: var(--text-muted);
  font-size: 12px;
  transform: rotate(180deg);
}

.settings-empty {
  padding: 12px 10px;
  color: var(--text-muted);
  font-size: 12px;
}

.settings-content {
  min-width: 0;
  min-height: 0;
  overflow-y: auto;
  overflow-x: hidden;
  padding: 42px clamp(24px, 5vw, 76px) 56px;
}

.settings-header,
.settings-section,
.settings-footer {
  width: min(100%, 1400px);
  margin: 0 auto;
}

/* 个人资料的留白交给内容层，滚动层铺满主栏直到窗口右缘。 */
.settings-content.settings-content--flush {
  --profile-content-padding: 42px clamp(24px, 5vw, 76px) 56px;
  padding: 0;
  overflow: hidden;
}

.settings-profile {
  width: 100%;
  height: 100%;
  min-height: 0;
}

/* 页头只留页名：去眉题与副标题后，标题与右侧保存操作同一行垂直居中。 */
.settings-header {
  padding-bottom: 22px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 24px;
}

.settings-header h1 {
  margin: 0;
  color: var(--text-primary);
  font-size: clamp(23px, 2.2vw, 30px);
  line-height: 1.15;
}

.settings-header-actions {
  display: flex;
  align-items: center;
  gap: 14px;
  flex-shrink: 0;
}

.save-state {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--text-muted);
  font-size: 11px;
  white-space: nowrap;
}

.save-state i {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--text-muted);
}

.save-state.saved i { background: var(--success); }

.header-save {
  height: 34px;
  padding: 0 13px;
  border-radius: 8px;
  font-size: 12px;
}

.settings-section {
  padding-top: 30px;
}

.section-label {
  margin: 0 0 10px;
  color: var(--text-primary);
  font-size: 13px;
  font-weight: 650;
}

.settings-section > .section-label:not(:first-child) {
  margin-top: 30px;
}

.setting-card {
  overflow: hidden;
  border: 1px solid var(--border-light);
  border-radius: 13px;
  background: color-mix(in srgb, var(--surface-solid) 92%, transparent);
}

.setting-row {
  min-height: 78px;
  padding: 15px 16px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 24px;
}

.setting-row:last-child { border-bottom: 0; }

.setting-row > div:first-child {
  min-width: 0;
}

.setting-row strong {
  display: block;
  color: var(--text-primary);
  font-size: 12px;
  font-weight: 650;
}

.setting-row p {
  max-width: 620px;
  margin: 4px 0 0;
  color: var(--text-secondary);
  font-size: 11px;
  line-height: 1.45;
  text-wrap: pretty;
}

.setting-row-control { min-height: 72px; }

.inline-input,
.inline-select {
  width: min(100%, 280px);
  flex: 0 0 280px;
}

.compact-slider {
  width: min(100%, 250px);
  display: flex;
  align-items: center;
  gap: 12px;
  flex: 0 0 250px;
}

.compact-slider .el-slider { flex: 1; }

.compact-slider > span {
  width: 40px;
  color: var(--text-secondary);
  font: 11px var(--font-mono);
  text-align: right;
}

/* 对话字体大小：与界面缩放同款紧凑滑杆，两端用 A 字号示意变化方向 */
.chat-font-control {
  width: min(100%, 300px);
  display: flex;
  align-items: center;
  gap: 10px;
  flex: 0 0 300px;
}

.chat-font-control .el-slider {
  flex: 1;
  min-width: 0;
}

.chat-font-sample {
  flex: none;
  color: var(--text-muted);
  font-size: 11px;
  font-weight: 600;
  line-height: 1;
}

.chat-font-sample--lg {
  color: var(--text-primary);
  font-size: 17px;
}

.chat-font-value {
  width: 40px;
  flex: none;
  color: var(--text-secondary);
  font: 11px var(--font-mono);
  text-align: right;
}

/* 外观 · 视觉风格：参考 Codex 设置页的「分组行 + 缩略预览 + 胶囊控件」选择方式。 */
.appearance-card .setting-row {
  min-height: 74px;
  padding: 15px 20px;
  gap: 32px;
}

.appearance-card .setting-row + .setting-row {
  border-top: 1px solid color-mix(in srgb, var(--border-light) 72%, transparent);
}

.appearance-card .setting-row strong { font-size: 13px; }
.appearance-card .setting-row p { max-width: 560px; font-size: 11.5px; }

/* 颜色模式：三枚带真实界面缩略的切换按钮，选中态用主题强调色描边。 */
.color-mode-picker {
  display: flex;
  align-items: center;
  gap: 10px;
  flex: none;
}

.color-mode-option {
  padding: 2px;
  border: 1px solid var(--border-light);
  border-radius: 10px;
  background: color-mix(in srgb, var(--bg-input) 82%, transparent);
  cursor: pointer;
  line-height: 0;
  transition: var(--transition);
}

.color-mode-option:hover,
.color-mode-option:focus-visible {
  border-color: var(--border-hover);
  transform: translateY(-1px);
}

.color-mode-option.active {
  border-color: var(--accent-color);
  box-shadow: 0 0 0 1px var(--accent-color), 0 0 0 4px color-mix(in srgb, var(--accent-color) 15%, transparent);
}

.color-mode-thumb {
  position: relative;
  width: 64px;
  height: 42px;
  display: block;
  overflow: hidden;
  border-radius: 7px;
  background: #f7f7f9;
}

.color-mode-mock,
.color-mode-half {
  position: absolute;
  inset: 0;
  display: block;
}

.color-mode-mock.is-light,
.color-mode-half.is-light { background: #f7f7f9; }

.color-mode-mock.is-dark,
.color-mode-half.is-dark { background: #1b1b1e; }

.color-mode-half.is-dark {
  clip-path: polygon(58% 0, 100% 0, 100% 100%, 42% 100%);
}

.cm-dot,
.cm-line,
.cm-accent {
  position: absolute;
  display: block;
  border-radius: 999px;
}

.cm-dot {
  top: 8px;
  left: 9px;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #c8c8cf;
}

.cm-line {
  top: 19px;
  left: 9px;
  width: 25px;
  height: 3px;
  background: #c8c8cf;
}

.cm-line.is-short {
  top: 25px;
  width: 16px;
  opacity: .65;
}

.cm-accent {
  right: 9px;
  bottom: 8px;
  width: 13px;
  height: 3px;
  background: #61afef;
}

.color-mode-mock.is-dark .cm-dot,
.color-mode-mock.is-dark .cm-line,
.color-mode-half.is-dark .cm-dot,
.color-mode-half.is-dark .cm-line {
  background: #5d5d65;
}

.color-mode-half.is-light .cm-dot,
.color-mode-half.is-light .cm-line { background: #c8c8cf; }

.color-mode-half.is-dark .cm-accent { background: #61afef; }

/* 主题下拉：选中项 = Aa 色章 + 中文名，胶囊外形对齐 Codex 的外观设置。 */
.theme-select {
  width: 236px;
  flex: 0 0 236px;
}

.theme-select :deep(.el-select__wrapper) {
  min-height: 38px;
  padding: 0 12px 0 8px;
  gap: 8px;
  border: 1px solid color-mix(in srgb, var(--text-primary) 8%, var(--border-light)) !important;
  border-radius: 999px !important;
  background: color-mix(in srgb, var(--bg-input) 78%, transparent) !important;
  box-shadow: none !important;
  transition: var(--transition);
}

.theme-select :deep(.el-select__wrapper:hover) {
  border-color: var(--border-hover) !important;
  background: color-mix(in srgb, var(--bg-input) 92%, transparent) !important;
}

.theme-select :deep(.el-select__wrapper.is-focused) {
  border-color: var(--accent-color) !important;
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent-color) 14%, transparent) !important;
}

.theme-select :deep(.el-select__prefix) {
  margin-right: 0;
}

.theme-select :deep(.el-select__caret) {
  color: var(--text-muted);
}

.theme-select :deep(.el-select__selected-item),
.theme-select :deep(.el-select__placeholder) {
  color: var(--text-primary);
  font-size: 12px;
  font-weight: 550;
}

.theme-select-option {
  display: flex;
  align-items: center;
  gap: 9px;
  min-width: 0;
}

.theme-aa {
  flex: none;
  width: 24px;
  height: 24px;
  display: grid;
  place-items: center;
  border-radius: 7px;
  background: color-mix(in srgb, var(--theme-accent, var(--accent-color)) 24%, transparent);
  color: color-mix(in srgb, var(--theme-accent, var(--accent-color)) 68%, var(--text-primary));
  font-size: 10px;
  font-weight: 700;
  letter-spacing: -0.02em;
  box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--theme-accent, var(--accent-color)) 22%, transparent);
}

.theme-select-name {
  color: var(--text-primary);
  font-weight: 600;
  white-space: nowrap;
}

.theme-select-en {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  color: var(--text-muted);
  font-size: 11px;
  white-space: nowrap;
}

.theme-select-check {
  margin-left: auto;
  color: var(--accent-color);
}

/* 主题色值：只读胶囊，色点 + HEX 紧贴右侧，像 Codex 的强调色/背景/前景值。 */
.color-chip {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  min-width: 132px;
  height: 36px;
  padding: 0 14px 0 7px;
  flex: none;
  border: 1px solid color-mix(in srgb, var(--text-primary) 10%, var(--border-light));
  border-radius: 999px;
  background: color-mix(in srgb, var(--bg-input) 72%, transparent);
}

.color-chip i {
  width: 22px;
  height: 22px;
  flex: none;
  border-radius: 50%;
  box-shadow: inset 0 0 0 1px rgba(127, 127, 127, 0.3), 0 0 0 2px color-mix(in srgb, var(--bg-input) 80%, transparent);
}

.color-chip code {
  color: var(--text-regular);
  font: 11px var(--font-mono);
  letter-spacing: .01em;
  text-transform: uppercase;
}

/* Logo 三选卡：小而紧的品牌标选项，点击即预览生效（弈章随主题换深浅变体）。 */
.brand-picker {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
}

.brand-option {
  min-width: 196px;
  padding: 10px 14px 10px 10px;
  display: flex;
  align-items: center;
  gap: 12px;
  border: 1px solid var(--border-light);
  border-radius: 12px;
  background: color-mix(in srgb, var(--surface-solid) 78%, transparent);
  color: var(--text-secondary);
  cursor: pointer;
  text-align: left;
  transition: var(--transition);
}

.brand-option:hover,
.brand-option:focus-visible {
  border-color: var(--border-hover);
  background: var(--surface-solid);
  transform: translateY(-1px);
}

.brand-option.active {
  border-color: var(--accent-color);
  box-shadow: 0 0 0 1px var(--accent-color), 0 0 0 4px color-mix(in srgb, var(--accent-color) 12%, transparent);
}

.brand-preview {
  flex: none;
  width: 48px;
  height: 48px;
  display: grid;
  place-items: center;
  overflow: hidden;
  border-radius: 10px;
  background: var(--bg-panel);
}

.brand-preview img {
  width: 34px;
  height: 34px;
  object-fit: contain;
}

.brand-option-footer {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 12px;
}

.brand-option-footer strong {
  overflow: hidden;
  color: var(--text-primary);
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.brand-option-footer .el-icon {
  flex: none;
  color: var(--accent-color);
}

/* ---- 模型设置：左侧供应商导航、右侧对应模型的主从布局，参考 CC Switch 的紧凑列表式界面 ---- */
.settings-content--model {
  display: flex;
  flex-direction: column;
}

.settings-content--model > .model-section {
  flex: 1 0 auto;
  min-height: 0;
}

.model-section {
  padding-top: 18px;
  display: flex;
  flex-direction: column;
  gap: 18px;
  /* CC Switch 质感令牌（全部映射到项目既有主题变量，6 套主题通用）：
     中性灰骨架 + 1px 描边，彩色只落在主色与语义色上。
     列表是「紧贴」而非独立卡片：外层一个圆角描边容器，行间用 1px 发丝线分隔，
     当前项用主色 soft 底标记。 */
  --ccs-surface: var(--surface-solid);
  --ccs-border: color-mix(in srgb, var(--border-light) 90%, transparent);
  --ccs-tint: color-mix(in srgb, var(--primary-color) 10%, var(--surface-solid));
  --ccs-radius-panel: 10px;
  --ccs-badge-h: 18px;
}

.model-section > * { min-width: 0; }

/* 当前来源：一条低存在感的状态带 */
.model-current {
  min-height: 40px;
  padding: 8px 12px;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px 9px;
  border: 1px solid var(--ccs-border);
  border-radius: var(--ccs-radius-panel);
  background: var(--ccs-surface);
  font-size: 11.5px;
  line-height: 1.5;
}

.model-current-dot {
  width: 6px;
  height: 6px;
  flex: none;
  border-radius: 50%;
  background: var(--text-muted);
}

.model-current-dot.is-ok { background: var(--success); }
.model-current-dot.is-warn { background: var(--warning); }

.model-current-label {
  color: var(--text-muted);
  font-weight: 550;
}

.model-current-name {
  color: var(--text-primary);
  font-size: 12px;
  font-weight: 650;
}

.model-current-model {
  max-width: 260px;
  padding: 0 6px;
  overflow: hidden;
  border: 0;
  border-radius: 5px;
  background: color-mix(in srgb, var(--bg-input) 62%, transparent);
  color: var(--text-regular, var(--text-secondary));
  font: 500 10.5px/1.65 var(--font-mono);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.model-current-detail {
  min-width: 0;
  flex: 1 1 200px;
  overflow: hidden;
  color: var(--text-secondary);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.model-current-status {
  margin-left: auto;
  flex: none;
  color: var(--text-muted);
  font-size: 11px;
  font-weight: 600;
  white-space: nowrap;
}

.model-current-status.is-ok { color: var(--success); }
.model-current-status.is-warn { color: var(--warning); }

/* 主从工作区：左栏供应商列表，右栏当前供应商的模型与配置 */
.model-workspace {
  min-width: 0;
  flex: 1 0 auto;
  display: grid;
  grid-template-columns: 236px minmax(0, 1fr);
  gap: 18px;
  align-items: stretch;
}

.model-provider-rail {
  min-width: 0;
  padding: 8px;
  display: flex;
  flex-direction: column;
  border: 1px solid var(--ccs-border);
  border-radius: var(--ccs-radius-panel);
  background: var(--bg-sidebar);
}

.rail-head {
  padding: 2px 4px 8px 8px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  color: var(--text-muted);
  font-size: 11px;
  font-weight: 600;
  line-height: 1.4;
  letter-spacing: 0.04em;
}

.rail-add {
  width: 24px;
  height: 24px;
  display: grid;
  place-items: center;
  border: 0;
  border-radius: 7px;
  background: transparent;
  color: var(--text-muted);
  cursor: pointer;
  transition: var(--transition);
}

.rail-add:hover,
.rail-add:focus-visible {
  background: color-mix(in srgb, var(--text-primary) 8%, transparent);
  color: var(--text-primary);
}

.rail-add .el-icon { font-size: 13px; }

.rail-list {
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.rail-provider {
  position: relative;
  width: 100%;
  min-width: 0;
  min-height: 52px;
  padding: 8px 10px;
  display: flex;
  align-items: center;
  gap: 9px;
  border: 0;
  border-radius: 9px;
  background: transparent;
  color: var(--text-primary);
  text-align: left;
  cursor: pointer;
  transition: var(--transition);
}

.rail-provider:hover {
  background: color-mix(in srgb, var(--text-primary) 5%, transparent);
}

.rail-provider:focus-visible {
  outline: 2px solid var(--primary-color);
  outline-offset: 2px;
}

.rail-provider.active {
  background: color-mix(in srgb, var(--text-primary) 9%, transparent);
}

.rail-provider .provider-mark {
  width: 30px;
  height: 30px;
  border-radius: 8px;
  font-size: 11.5px;
}

.rail-copy {
  min-width: 0;
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 1px;
}

.rail-copy strong {
  overflow: hidden;
  color: var(--text-primary);
  font-size: 12.5px;
  font-weight: 600;
  line-height: 1.35;
  letter-spacing: -0.005em;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.rail-copy small {
  overflow: hidden;
  color: var(--text-muted);
  font-size: 10.5px;
  line-height: 1.4;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.rail-provider.active .rail-copy small { color: var(--text-secondary); }

.rail-state {
  width: 18px;
  height: 18px;
  flex: none;
  display: grid;
  place-items: center;
  border: 1px solid color-mix(in srgb, var(--text-primary) 14%, var(--border-light));
  border-radius: 50%;
  color: transparent;
  font-size: 11px;
  transition: var(--transition);
}

.rail-provider.active .rail-state {
  border-color: var(--primary-color);
  background: var(--primary-color);
  color: var(--on-primary);
}

.rail-foot {
  margin-top: auto;
  padding: 12px 6px 4px;
  display: flex;
  align-items: center;
  gap: 6px;
  color: var(--text-muted);
  font-size: 10.5px;
  line-height: 1.4;
}

.rail-foot .el-icon { font-size: 11px; }

.model-detail {
  min-width: 0;
  min-height: 0;
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  border: 1px solid var(--ccs-border);
  border-radius: var(--ccs-radius-panel);
  background: var(--bg-sidebar);
}

.model-detail > .model-panel { flex: 1; }

/* 配置面板：无边框平面容器，内容直接铺在页面底色上 */
.model-panel {
  overflow: visible;
  border: 0;
  border-radius: 0;
  background: transparent;
}

.panel-head {
  padding: 2px 2px 12px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  border-bottom: 0;
}

.panel-title {
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 10px;
}

.panel-title > div { min-width: 0; }

.panel-title-line {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 7px;
}

.model-panel .panel-title h2 {
  margin: 0;
  color: var(--text-primary);
  font-size: 13.5px;
  font-weight: 650;
  line-height: 1.4;
  letter-spacing: -0.005em;
}

.model-panel .panel-title p {
  margin: 2px 0 0;
  color: var(--text-secondary);
  font-size: 11.5px;
  line-height: 1.5;
  text-wrap: pretty;
}

.panel-count {
  min-width: 19px;
  height: 18px;
  padding: 0 5px;
  display: inline-grid;
  place-items: center;
  border: 0;
  border-radius: 999px;
  background: color-mix(in srgb, var(--bg-input) 68%, transparent);
  color: var(--text-secondary);
  font: 600 10px/1 var(--font-mono);
}

.panel-icon {
  flex: none;
  width: 32px;
  height: 32px;
  display: grid;
  place-items: center;
  border: 0;
  border-radius: 8px;
  background: color-mix(in srgb, var(--bg-input) 62%, transparent);
  color: var(--text-secondary);
  font-size: 15px;
}

.panel-mark {
  width: 32px;
  height: 32px;
  border-radius: 8px;
  font-size: 12px;
}

.panel-badge {
  flex: none;
  padding: 2px 8px;
  border: 0;
  border-radius: 999px;
  background: color-mix(in srgb, var(--bg-input) 66%, transparent);
  color: var(--text-secondary);
  font-size: 10px;
  font-weight: 550;
  line-height: 1.55;
  white-space: nowrap;
}

/* 供应商配色与官方 Logo 图标块 */
.provider-tint--system { --tone: var(--primary-color); }
.provider-tint--qwen { --tone: #6f69f7; }
.provider-tint--deepseek { --tone: #4d6bfe; }
.provider-tint--glm { --tone: #4c63f5; }
.provider-tint--openai { --tone: #ffffff; --provider-tile-bg: #202123; }
.provider-tint--custom { --tone: #8b93a7; }
.provider-tint--slate { --tone: #8b93a7; }

.provider-mark,
.server-profile-mark {
  flex: none;
  display: grid;
  place-items: center;
  overflow: hidden;
  border: 0;
  background: var(--provider-tile-bg, color-mix(in srgb, var(--tone, var(--primary-color)) 15%, var(--surface-solid)));
  color: color-mix(in srgb, var(--tone, var(--primary-color)) 72%, var(--text-primary));
  font-weight: 700;
  line-height: 1;
  letter-spacing: -0.01em;
}

.provider-logo {
  width: 20px;
  height: 20px;
  display: block;
  flex: none;
  object-fit: contain;
  pointer-events: none;
  user-select: none;
}

.provider-mark-symbol {
  color: var(--text-secondary);
  font-size: 16px;
}

.provider-tint--system .provider-mark-symbol {
  color: var(--primary-color);
}

.provider-tint--custom .provider-mark-symbol,
.provider-tint--slate .provider-mark-symbol {
  color: var(--text-muted);
}

/* 右侧内容区：分区标题与模型列表 */
.model-section-body { padding: 0 2px; }

.model-subhead {
  margin-bottom: 10px;
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.model-subhead h3 {
  margin: 0;
  color: var(--text-primary);
  font-size: 12.5px;
  font-weight: 650;
  line-height: 1.4;
}

.model-subhead p {
  margin: 3px 0 0;
  color: var(--text-secondary);
  font-size: 11px;
  line-height: 1.5;
  text-wrap: pretty;
}

.model-count {
  flex: none;
  padding: 1px 7px;
  border: 0;
  border-radius: 999px;
  background: color-mix(in srgb, var(--bg-input) 66%, transparent);
  color: var(--text-muted);
  font: 600 10px/17px var(--font-mono);
}

/* 紧贴列表：外层一个圆角描边容器，行间用 1px 发丝线分隔，不做独立卡片。 */
.model-card-list {
  display: flex;
  flex-direction: column;
  gap: 1px;
  overflow: hidden;
  border: 1px solid var(--ccs-border);
  border-radius: var(--ccs-radius-panel);
  background: var(--ccs-border);
}

.model-card {
  min-height: 52px;
  padding: 9px 12px;
  display: flex;
  align-items: center;
  gap: 10px;
  border: 0;
  border-radius: 0;
  background: var(--ccs-surface);
  cursor: pointer;
  transition: var(--transition);
}

.model-card:hover {
  background: color-mix(in srgb, var(--text-primary) 5%, var(--surface-solid));
}

.model-card:focus-visible {
  outline: 2px solid var(--primary-color);
  outline-offset: -2px;
}

.model-card.active {
  background: var(--ccs-tint);
}

.model-card-radio {
  width: 18px;
  height: 18px;
  flex: none;
  display: grid;
  place-items: center;
  border: 1px solid color-mix(in srgb, var(--text-primary) 16%, var(--border-light));
  border-radius: 50%;
  color: transparent;
  font-size: 11px;
  transition: var(--transition);
}

.model-card.active .model-card-radio {
  border-color: var(--primary-color);
  background: var(--primary-color);
  color: var(--on-primary);
}

.model-card-copy {
  min-width: 0;
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.model-card-copy code {
  overflow-wrap: anywhere;
  color: var(--text-primary);
  font: 500 12px/1.45 var(--font-mono);
}

.model-card-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.model-badge {
  height: var(--ccs-badge-h);
  padding: 0 7px;
  display: inline-flex;
  align-items: center;
  border: 0;
  border-radius: 999px;
  background: color-mix(in srgb, var(--bg-input) 68%, transparent);
  color: var(--text-muted);
  font-size: 10.5px;
  font-weight: 550;
  line-height: 1;
  white-space: nowrap;
}

.model-badge--primary {
  background: color-mix(in srgb, var(--primary-color) 14%, transparent);
  color: color-mix(in srgb, var(--primary-color) 76%, var(--text-primary));
}

.model-badge--ok {
  background: color-mix(in srgb, var(--success) 13%, transparent);
  color: var(--success);
}

.model-remove-btn {
  width: 24px;
  height: 24px;
  flex: none;
  display: grid;
  place-items: center;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--text-muted);
  font-size: 12px;
  cursor: pointer;
  transition: var(--transition);
}

.model-remove-btn:hover,
.model-remove-btn:focus-visible {
  background: color-mix(in srgb, var(--danger) 10%, transparent);
  color: var(--danger);
}

.model-empty {
  padding: 16px 14px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 3px;
  border: 1px solid color-mix(in srgb, var(--border-light) 60%, transparent);
  border-radius: var(--ccs-radius-panel);
  background: color-mix(in srgb, var(--surface-solid) 46%, transparent);
  color: var(--text-secondary);
  font-size: 11px;
  line-height: 1.5;
  text-align: center;
}

.model-empty strong {
  color: var(--text-primary);
  font-size: 12px;
  font-weight: 600;
}

.model-add-row {
  margin-top: 8px;
  display: flex;
  align-items: center;
  gap: 8px;
}

.model-add-row :deep(.el-input) {
  min-width: 0;
  flex: 1;
}

.model-add-row :deep(.el-input__wrapper) {
  min-height: 36px;
  padding: 0 12px;
  border: 1px solid transparent !important;
  border-radius: 9px !important;
  background: color-mix(in srgb, var(--bg-input) 82%, var(--surface-solid)) !important;
  box-shadow: none !important;
  transition: var(--transition);
}

.model-add-row :deep(.el-input__wrapper:hover) {
  border-color: transparent !important;
  background: color-mix(in srgb, var(--bg-input) 72%, var(--surface-solid)) !important;
}

.model-add-row :deep(.el-input__wrapper.is-focus) {
  border-color: color-mix(in srgb, var(--primary-color) 72%, var(--border-light)) !important;
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--primary-color) 13%, transparent) !important;
}

.model-add-row :deep(.el-input__inner) {
  height: 34px;
  color: var(--text-primary);
  font-size: 12px;
}

.model-add-row :deep(.el-input__inner::placeholder) { color: var(--text-disabled); }

.model-add-btn.el-button {
  height: 36px;
  margin-left: 0;
  padding: 0 13px;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  flex: none;
  border: 0;
  border-radius: 9px;
  background: color-mix(in srgb, var(--surface-solid) 80%, transparent);
  color: var(--text-secondary);
  font-size: 12px;
  font-weight: 600;
  box-shadow: none;
}

.model-add-btn.el-button .el-icon {
  margin: 0;
  font-size: 12px;
}

.model-add-btn.el-button:hover,
.model-add-btn.el-button:focus-visible {
  border-color: transparent;
  background: color-mix(in srgb, var(--surface-solid) 96%, var(--text-primary) 5%);
  color: var(--text-primary);
  box-shadow: none;
}

/* 本地直连：下方连接配置 */
.local-config-section {
  margin-top: 14px;
  padding: 14px 2px 0;
  border-top: 0;
}

.local-config-section .connection-form {
  padding: 12px 0 0;
}

.add-profile-trigger.el-button {
  height: 32px;
  padding: 0 12px;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  flex: none;
  border: 0;
  border-radius: 8px;
  background: var(--primary-color);
  color: var(--on-primary);
  font-size: 12px;
  font-weight: 600;
  box-shadow: none;
  transition: var(--transition);
}

.add-profile-trigger.el-button .el-icon {
  margin: 0;
  color: currentColor;
  font-size: 13px;
}

.add-profile-trigger.el-button:hover,
.add-profile-trigger.el-button:focus-visible {
  border-color: transparent;
  background: var(--primary-hover);
  color: var(--on-primary);
  box-shadow: none;
}

.add-profile-trigger.el-button.is-open {
  border-color: transparent;
  background: color-mix(in srgb, var(--surface-solid) 82%, transparent);
  color: var(--text-secondary);
}

.add-profile-trigger.el-button.is-open:hover,
.add-profile-trigger.el-button.is-open:focus-visible {
  border-color: transparent;
  background: color-mix(in srgb, var(--surface-solid) 96%, var(--text-primary) 5%);
  color: var(--text-primary);
  box-shadow: none;
}

/* 新增供应商：内嵌于列表上方的独立编辑区，字段按「身份 → 端点 → 模型 → 凭据」排列 */
.server-profile-form {
  margin: 0 2px 14px;
  padding: 16px;
  border: 0;
  border-radius: 12px;
  background: color-mix(in srgb, var(--surface-solid) 72%, transparent);
}

.form-head {
  margin-bottom: 14px;
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.form-head h3 {
  margin: 0;
  color: var(--text-primary);
  font-size: 13px;
  font-weight: 650;
  line-height: 1.4;
}

.form-head p {
  margin: 3px 0 0;
  color: var(--text-secondary);
  font-size: 11.5px;
  line-height: 1.5;
}

.form-close {
  flex: none;
  width: 26px;
  height: 26px;
  display: grid;
  place-items: center;
  border: 0;
  border-radius: 7px;
  background: transparent;
  color: var(--text-muted);
  font-size: 13px;
  cursor: pointer;
  transition: var(--transition);
}

.form-close:hover,
.form-close:focus-visible {
  border-color: transparent;
  background: color-mix(in srgb, var(--text-primary) 8%, transparent);
  color: var(--text-primary);
}

.form-actions {
  margin-top: 2px;
  padding-top: 14px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  border-top: 0;
}

.form-actions-hint {
  min-width: 0;
  color: var(--text-muted);
  font-size: 11px;
  line-height: 1.5;
}

.form-actions-buttons {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: none;
}

.form-actions-buttons .el-button {
  height: 32px;
  margin-left: 0;
  padding: 0 14px;
  border-radius: 8px;
  font-size: 12px;
  font-weight: 600;
}

.form-cancel {
  border-color: transparent;
  background: transparent;
  color: var(--text-secondary);
}

.form-cancel:hover {
  border-color: transparent;
  background: color-mix(in srgb, var(--text-primary) 8%, transparent);
  color: var(--text-primary);
}

.form-submit { box-shadow: none; }

.connection-form {
  padding: 16px 16px 2px;
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0 16px;
}

.server-form-grid {
  padding: 0;
  gap: 0 14px;
}

.server-form-grid .form-field--full { grid-column: 1 / -1; }

.connection-form :deep(.el-form-item) {
  display: block;
  margin-bottom: 14px;
}

.connection-form :deep(.el-form-item__label) {
  display: block;
  width: auto;
  height: auto;
  margin-bottom: 6px;
  padding: 0;
  color: var(--text-secondary);
  font-size: 11.5px;
  font-weight: 600;
  line-height: 1.35;
}

.connection-form :deep(.el-form-item__content) {
  display: block;
  line-height: normal;
}

.connection-form :deep(.el-select) { width: 100%; }
.wide-control { width: 100%; }

.connection-form :deep(.model-probe-item .el-form-item__content) { flex-wrap: wrap; }

/* 模型探测行：候选下拉/手填输入 + 检测按钮同排，检测结果提示单独换行 */
.model-probe-field {
  width: 100%;
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto auto;
  gap: 8px;
  align-items: center;
}

.model-probe-field :deep(.el-button + .el-button) { margin-left: 0; }

.probe-action.el-button {
  height: 34px;
  margin-left: 0;
  padding: 0 12px;
  border: 0;
  border-radius: 8px;
  background: color-mix(in srgb, var(--surface-solid) 80%, transparent);
  color: var(--text-secondary);
  font-size: 11.5px;
  font-weight: 550;
}

.probe-action.el-button:hover {
  border-color: transparent;
  background: color-mix(in srgb, var(--surface-solid) 96%, var(--text-primary) 5%);
  color: var(--text-primary);
}

.probe-action--verify.el-button {
  background: color-mix(in srgb, var(--primary-color) 11%, transparent);
  color: color-mix(in srgb, var(--primary-color) 72%, var(--text-primary));
}

.probe-action--verify.el-button:hover {
  border-color: transparent;
  background: color-mix(in srgb, var(--primary-color) 18%, transparent);
  color: var(--text-primary);
}

.probe-action.is-disabled.el-button,
.probe-action.is-disabled.el-button:hover {
  background: transparent;
  color: var(--text-disabled);
}

.model-probe-hint {
  width: 100%;
  margin-top: 6px;
  padding: 7px 10px;
  border: 0;
  border-radius: 7px;
  background: color-mix(in srgb, var(--bg-input) 56%, transparent);
  color: var(--text-secondary);
  font-size: 10.5px;
  line-height: 1.5;
}

.model-probe-hint.probe-verify-ok {
  background: color-mix(in srgb, var(--success) 11%, transparent);
  color: var(--success);
}

.model-probe-hint.probe-verify-fail {
  background: color-mix(in srgb, var(--danger) 11%, transparent);
  color: var(--danger);
}

/* 服务端模型目录与供应商列表 */
.server-model-section { padding: 0 2px; }

.system-model-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 1px;
  overflow: hidden;
  border: 1px solid var(--ccs-border);
  border-radius: var(--ccs-radius-panel);
  background: var(--ccs-border);
}

.system-model-card {
  min-width: 0;
  padding: 10px 12px;
  display: flex;
  align-items: flex-start;
  gap: 9px;
  border: 0;
  border-radius: 0;
  background: var(--ccs-surface);
  transition: var(--transition);
}

.system-model-card.is-default {
  background: var(--ccs-tint);
}

.system-model-dot {
  width: 7px;
  height: 7px;
  margin-top: 5px;
  flex: none;
  border-radius: 50%;
  background: var(--text-disabled);
}

.system-model-card.is-default .system-model-dot {
  background: var(--success);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--success) 14%, transparent);
}

.system-model-copy {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.system-model-copy code {
  overflow-wrap: anywhere;
  color: var(--text-primary);
  font: 500 11.5px/1.45 var(--font-mono);
}

.server-profile-section {
  margin-top: 16px;
  padding: 0 2px;
  border-top: 0;
}

.server-profile-section .model-subhead { padding: 0; }

.server-profile-list {
  min-height: 60px;
  display: flex;
  flex-direction: column;
  gap: 1px;
  overflow: hidden;
  border: 1px solid var(--ccs-border);
  border-radius: var(--ccs-radius-panel);
  background: var(--ccs-border);
}

.server-profile-item {
  position: relative;
  min-width: 0;
  min-height: 62px;
  padding: 10px 12px 10px 13px;
  display: flex;
  align-items: center;
  gap: 11px;
  border: 0;
  border-radius: 0;
  background: var(--ccs-surface);
  cursor: pointer;
  transition: var(--transition);
}

.server-profile-item:not(.active):not(.unusable):hover {
  background: color-mix(in srgb, var(--text-primary) 5%, var(--surface-solid));
}

.server-profile-item:focus-visible {
  outline: 2px solid var(--primary-color);
  outline-offset: -2px;
}

.server-profile-item.active {
  background: var(--ccs-tint);
  cursor: default;
}

.server-profile-item.unusable {
  background: color-mix(in srgb, var(--surface-solid) 52%, transparent);
  cursor: not-allowed;
}

.server-profile-mark {
  width: 34px;
  height: 34px;
  border-radius: 8px;
  font-size: 12.5px;
}

.server-profile-item.unusable .server-profile-mark { opacity: 0.62; }

.server-profile-copy {
  min-width: 0;
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.server-profile-title {
  min-width: 0;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 3px 6px;
}

.server-profile-title strong {
  overflow: hidden;
  color: var(--text-primary);
  font-size: 13px;
  font-weight: 600;
  line-height: 1.4;
  letter-spacing: -0.005em;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.server-profile-item.unusable .server-profile-title strong { color: var(--text-secondary); }

.server-state {
  height: var(--ccs-badge-h);
  padding: 0 7px;
  display: inline-flex;
  align-items: center;
  flex: none;
  border-radius: 999px;
  font-size: 10.5px;
  font-weight: 600;
  line-height: 1;
  white-space: nowrap;
}

.server-state--neutral {
  background: color-mix(in srgb, var(--bg-input) 62%, transparent);
  color: var(--text-muted);
  font-weight: 550;
}

.server-state--active {
  background: color-mix(in srgb, var(--success) 12%, transparent);
  color: var(--success);
}

.server-state--warn {
  background: color-mix(in srgb, var(--warning) 12%, transparent);
  color: var(--warning);
}

.server-profile-meta {
  min-width: 0;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px 8px;
  color: var(--text-secondary);
  font-size: 11px;
  line-height: 1.45;
}

.meta-model-wrap {
  min-width: 0;
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

.meta-model-label {
  flex: none;
  padding: 0 5px;
  border-radius: 5px;
  background: color-mix(in srgb, var(--text-primary) 6%, transparent);
  color: var(--text-muted);
  font-size: 9.5px;
  line-height: 16px;
}

.meta-model {
  min-width: 0;
  max-width: 320px;
  overflow: hidden;
  color: var(--text-primary);
  font: 500 11px/1.45 var(--font-mono);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.meta-host {
  min-width: 0;
  max-width: 100%;
  overflow: hidden;
  color: var(--text-muted);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.profile-model-chips {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px;
}

.profile-model-chips-label {
  color: var(--text-muted);
  font-size: 10px;
}

.meta-chip {
  padding: 0 7px;
  border: 0;
  border-radius: 5px;
  background: color-mix(in srgb, var(--bg-input) 58%, transparent);
  color: var(--text-secondary);
  font: 500 10px/18px var(--font-mono);
  white-space: nowrap;
}

.server-profile-side {
  min-width: 146px;
  margin-left: auto;
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 6px;
  flex: 0 0 auto;
}

.server-profile-side :deep(.el-button + .el-button) { margin-left: 0; }

.server-test-result {
  max-width: 124px;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  overflow: hidden;
  color: var(--text-secondary);
  font-size: 10.5px;
  line-height: 1.4;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.server-test-result.ok { color: var(--success); }

.server-test-result .el-icon {
  flex: none;
  font-size: 12px;
}

.profile-action-btn.el-button {
  height: 28px;
  margin-left: 0;
  padding: 0 10px;
  border-color: transparent;
  border-radius: 7px;
  background: transparent;
  color: var(--text-secondary);
  font-size: 11.5px;
  font-weight: 550;
}

.profile-action-btn.el-button:hover {
  border-color: transparent;
  background: color-mix(in srgb, var(--text-primary) 6%, transparent);
  color: var(--text-primary);
}

.profile-action-btn.is-disabled.el-button,
.profile-action-btn.is-disabled.el-button:hover {
  border-color: transparent;
  background: transparent;
  color: var(--text-disabled);
}

.profile-switch-btn.el-button,
.profile-switch-btn.el-button:hover,
.profile-switch-btn.el-button:focus-visible {
  padding: 0 12px;
  border: 0;
  background: var(--primary-color);
  color: var(--on-primary);
  font-weight: 600;
  box-shadow: none;
}

.profile-switch-btn.el-button:hover,
.profile-switch-btn.el-button:focus-visible {
  border-color: transparent;
  background: var(--primary-hover);
  color: var(--on-primary);
}

.profile-switch-btn.is-disabled.el-button,
.profile-switch-btn.is-disabled.el-button:hover {
  border-color: transparent;
  background: transparent;
  color: var(--text-disabled);
}

.profile-active-indicator {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 0 4px;
  color: var(--text-primary);
  font-size: 11.5px;
  font-weight: 550;
  white-space: nowrap;
}

.profile-active-indicator i {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--success);
}

.server-profile-empty {
  padding: 24px 16px 26px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  border: 0;
  border-radius: 0;
  background: var(--ccs-surface);
  text-align: center;
}

.server-profile-empty-icon {
  width: 36px;
  height: 36px;
  margin-bottom: 4px;
  display: grid;
  place-items: center;
  border: 0;
  border-radius: 9px;
  background: color-mix(in srgb, var(--bg-input) 60%, transparent);
  color: var(--text-muted);
  font-size: 16px;
}

.server-profile-empty strong {
  color: var(--text-primary);
  font-size: 12.5px;
  font-weight: 600;
}

.server-profile-empty p {
  margin: 0;
  color: var(--text-secondary);
  font-size: 11.5px;
  line-height: 1.5;
}

/* 面板底部说明：弱化脚注，不额外画分隔边框 */
.panel-note {
  padding: 12px 2px 0;
  display: flex;
  align-items: flex-start;
  gap: 6px;
  border-top: 0;
  color: var(--text-muted);
  font-size: 11px;
  line-height: 1.5;
}

.panel-note .el-icon {
  flex: none;
  margin-top: 2px;
  color: var(--text-muted);
  font-size: 12px;
}

/* 面板展开动画：保持轻量位移动画，减少突兀的内容跳入 */
.panel-reveal-enter-active,
.panel-reveal-leave-active {
  transition: opacity 180ms var(--ease-out), transform 180ms var(--ease-out);
}

.panel-reveal-enter-from,
.panel-reveal-leave-to {
  opacity: 0;
  transform: translateY(-6px);
}

.settings-footer {
  padding-top: 24px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}

.hint {
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 7px;
  color: var(--text-muted);
  font-size: 11px;
}

.hint span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.hint .el-icon { color: var(--text-secondary); }
.actions { display: flex; gap: 8px; flex-shrink: 0; }
.actions :deep(.el-button) { height: 34px; padding: 0 13px; border-radius: 8px; font-size: 12px; }

.setting-row :deep(.el-input__wrapper),
.setting-row :deep(.el-select .el-input__wrapper),
.setting-row :deep(.el-select__wrapper) {
  min-height: 34px;
  border: 1px solid var(--border-light) !important;
  border-radius: 8px !important;
  background: var(--bg-input) !important;
  box-shadow: none !important;
}

.setting-row :deep(.el-input__inner) {
  color: var(--text-primary);
  font-size: 11px;
}

.setting-row :deep(.el-input__inner::placeholder) { color: var(--text-disabled); }

/* 模型配置表单输入：比普通设置项略高，焦点态用主题色描边 + 柔和外环 */
.connection-form :deep(.el-input__wrapper),
.connection-form :deep(.el-select__wrapper) {
  min-height: 38px;
  padding: 0 12px;
  border: 1px solid transparent !important;
  border-radius: 9px !important;
  background: color-mix(in srgb, var(--bg-input) 82%, var(--surface-solid)) !important;
  box-shadow: none !important;
  transition: var(--transition);
}

.connection-form :deep(.el-input__wrapper:hover),
.connection-form :deep(.el-select__wrapper:hover) {
  border-color: transparent !important;
  background: color-mix(in srgb, var(--bg-input) 72%, var(--surface-solid)) !important;
}

.connection-form :deep(.el-input__wrapper.is-focus),
.connection-form :deep(.el-select__wrapper.is-focused) {
  border-color: color-mix(in srgb, var(--primary-color) 72%, var(--border-light)) !important;
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--primary-color) 13%, transparent) !important;
}

.connection-form :deep(.el-input__inner) {
  height: 36px;
  color: var(--text-primary);
  font-size: 12px;
}

.connection-form :deep(.el-input__inner::placeholder) { color: var(--text-disabled); }
.connection-form :deep(.el-select__placeholder) { color: var(--text-disabled); font-size: 12px; }
.connection-form :deep(.el-select__selected-item) { color: var(--text-primary); font-size: 12px; }
.connection-form :deep(.el-select__selected-item.el-select__placeholder) { color: var(--text-disabled); }
.connection-form :deep(.el-select__caret),
.connection-form :deep(.el-input__suffix) { color: var(--text-muted); }

.setting-row :deep(.el-radio-button__inner) {
  padding: 8px 11px;
  border-color: var(--border-light);
  background: var(--bg-input);
  color: var(--text-secondary);
  font-size: 11px;
  box-shadow: none;
}

.setting-row :deep(.el-radio-button:first-child .el-radio-button__inner) { border-radius: 7px 0 0 7px; }
.setting-row :deep(.el-radio-button:last-child .el-radio-button__inner) { border-radius: 0 7px 7px 0; }
.setting-row :deep(.el-radio-button__original-radio:checked + .el-radio-button__inner) { color: var(--on-primary); background: var(--primary-color); border-color: var(--primary-color); box-shadow: none; }
.setting-row :deep(.el-switch.is-checked .el-switch__core) { border-color: var(--primary-color); background: var(--primary-color); }

@media (max-width: 980px) {
  .settings-view { grid-template-columns: 190px minmax(0, 1fr); }
  .settings-content { padding-right: 28px; padding-left: 28px; }
  .settings-content.settings-content--flush { --profile-content-padding: 42px 28px 56px; }
  .model-workspace { grid-template-columns: 210px minmax(0, 1fr); gap: 14px; }
}

@media (max-width: 860px) {
  .model-workspace { grid-template-columns: 1fr; }
  .rail-list { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 4px; }
  .rail-foot { margin-top: 4px; padding-top: 8px; }
  .panel-head { flex-wrap: wrap; }
  .server-profile-item { flex-wrap: wrap; }
  .server-profile-side {
    flex: 0 0 calc(100% - 45px);
    min-width: 0;
    margin-left: 45px;
    flex-wrap: wrap;
    justify-content: flex-start;
  }
  .form-actions { align-items: flex-start; flex-direction: column; }
  .form-actions-buttons { align-self: flex-end; }
}

@media (max-width: 700px) {
  .settings-view { display: block; overflow: auto; }
  .settings-rail { min-height: auto; padding: 12px; border-right: 0; }
  .settings-nav { display: flex; gap: 12px; overflow-x: auto; padding-bottom: 2px; }
  .settings-nav-section { min-width: max-content; margin: 0; }
  .settings-nav-section h2 { display: none; }
  .settings-nav-item { width: auto; min-height: 32px; padding: 0 9px; white-space: nowrap; }
  .settings-nav-item .item-arrow { display: none; }
  .settings-search { margin: 12px 0 10px; }
  .settings-content { height: auto; overflow: visible; padding: 26px 16px 36px; }
  .settings-content.settings-content--model { display: block; }
  .settings-content.settings-content--flush { --profile-content-padding: 26px 16px 36px; overflow: visible; }
  .settings-profile { height: auto; }
  .settings-header { align-items: flex-start; flex-direction: column; gap: 18px; }
  .settings-header-actions { width: 100%; justify-content: space-between; }
  .setting-row,
  .setting-row-control { align-items: flex-start; flex-direction: column; gap: 12px; }
  .appearance-card .setting-row { padding: 14px 16px; gap: 12px; }
  .theme-select { width: 100%; flex-basis: auto; }
  .color-chip { align-self: flex-start; }
  .brand-option { flex: 1 1 180px; }
  .inline-input, .inline-select, .compact-slider, .chat-font-control { width: 100%; flex-basis: auto; }
  .compact-slider, .chat-font-control { max-width: none; }

  .model-section { padding-top: 12px; gap: 16px; }
  .model-current { padding: 9px 11px; }
  .model-current-detail { flex-basis: 100%; white-space: normal; }
  .model-current-status { margin-left: 0; }
  .panel-head { padding: 2px 2px 12px; }
  .model-section-body { padding: 0 2px; }
  .local-config-section { padding: 14px 2px 0; }
  .server-model-section { padding: 0 2px; }
  .server-profile-section { padding: 0 2px; }
  .system-model-grid { grid-template-columns: 1fr; }
  .server-profile-form { margin: 0 2px 14px; padding: 14px; }
  .panel-note { padding: 12px 2px 0; }
  .connection-form { grid-template-columns: 1fr; padding: 14px 14px 2px; }
  .local-config-section .connection-form { padding: 12px 0 0; }
  .server-form-grid { padding: 0; gap: 0; }
  .form-actions-buttons { align-self: stretch; justify-content: flex-end; }
  .settings-footer { align-items: stretch; flex-direction: column; }
  .actions { justify-content: flex-end; }
}

@media (max-width: 540px) {
  .rail-list { grid-template-columns: 1fr; }
  .panel-title { align-items: flex-start; }
  .server-panel-head .add-profile-trigger { width: 100%; justify-content: center; }
  .server-profile-side { flex-basis: 100%; margin-left: 0; }
  .server-profile-empty { padding: 24px 12px 26px; }
  .model-add-row { flex-wrap: wrap; }
  .model-add-btn.el-button { width: 100%; justify-content: center; }
  .model-probe-field { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .model-probe-field > :first-child { grid-column: 1 / -1; }
  .probe-action { width: 100%; }
  .form-actions-buttons { width: 100%; }
  .form-actions-buttons .el-button { flex: 1; }
}

@media (prefers-reduced-motion: reduce) {
  .settings-view *, .settings-view *::before, .settings-view *::after { transition-duration: 0.01ms !important; animation-duration: 0.01ms !important; }
}
</style>

import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

const settingsViewSource = readFileSync(resolve(process.cwd(), 'src/views/SettingsView.vue'), 'utf8')
const routerSource = readFileSync(resolve(process.cwd(), 'src/router/index.ts'), 'utf8')

describe('SettingsView desktop layout', () => {
  it('uses a wider content canvas to avoid oversized side margins', () => {
    expect(settingsViewSource).toContain('width: min(100%, 1400px)')
  })
})

describe('SettingsView shell integration', () => {
  it('uses a subtle neutral fill for the selected settings nav item (no accent bar, no primary tint)', () => {
    // 选中态 = VS Code 列表选中式：柔和中性圆角底 + 文字提亮，无强调色、无竖条。
    const activeBlock = settingsViewSource.match(/\.settings-nav-item\.active\s*\{[^}]*\}/)?.[0] ?? ''
    expect(activeBlock).toContain('color-mix(in srgb, var(--text-primary)')
    expect(activeBlock).not.toContain('var(--primary-color)')
    expect(settingsViewSource).not.toMatch(/\.settings-nav-item\.active::before/)
  })

  it('renders under the shared top bar (its drag region moves the frameless window)', () => {
    // /settings 曾带 hideNavigation，把 AppTopBar（唯一成熟拖拽区）整体卸载，
    // 无边框窗口在设置页拖不动；页面内自建拖拽区两轮尝试均无效，
    // 已改回公用顶栏。此断言防止 hideNavigation 回归。
    const routeBlock = routerSource.slice(
      routerSource.indexOf("path: '/settings'"),
      routerSource.indexOf("path: '/rag'")
    )
    expect(routeBlock.length).toBeGreaterThan(0)
    expect(routeBlock).not.toMatch(/hideNavigation:\s*true/)
  })

  it('keeps sidebar entries unique per settings tab', () => {
    const navSource = settingsViewSource.slice(
      settingsViewSource.indexOf('const settingsSections'),
      settingsViewSource.indexOf('const THEME_TONES')
    )
    const ids = Array.from(navSource.matchAll(/id: '([a-z]+)'/g), match => match[1])
    expect(ids.length).toBeGreaterThan(0)
    expect(new Set(ids).size).toBe(ids.length)
  })
})

describe('SettingsView provider probe', () => {
  it('offers a draft-model probe button that calls the probe endpoint', () => {
    // 新增供应商表单：地址+密钥填好后可一键探测模型清单，不必盲填模型 ID。
    expect(settingsViewSource).toContain("await serverFetch('/ai/llm/profiles/probe'")
    expect(settingsViewSource).toContain('@click="probeServerModels"')
    expect(settingsViewSource).toContain('检测模型')
  })

  it('renders detected models as a searchable select and falls back to free input on failure', () => {
    // 探测成功 → el-select 可搜可自填；失败/未探测 → el-input 手填 + 提示回落。
    const modelBlock = settingsViewSource.match(/<el-form-item label="模型"[^>]*>[\s\S]*?<\/el-form-item>/)?.[0] ?? ''
    expect(modelBlock).toContain('v-if="serverProbeModels.length"')
    expect(modelBlock).toContain('filterable')
    expect(modelBlock).toContain('allow-create')
    expect(modelBlock).toContain('v-else')
    expect(modelBlock).toContain('serverProbeHint')
    expect(settingsViewSource).toContain('请手动填写')
  })

  it('applies the server-suggested provider type after a successful probe', () => {
    // 建议类型由官方域名判定（opencode.ai → openai-compatible），探测成功后自动归位。
    expect(settingsViewSource).toContain('provider_suggestion')
    expect(settingsViewSource).toMatch(/serverProfileDraft\.value\.provider\s*=\s*data\.provider_suggestion/)
  })

  it('filters non-chat catalog entries out of the detected list', () => {
    // 聚合网关返回全量目录（含 embedding/video 等非对话条目），按 type 剔除后提示过滤数。
    expect(settingsViewSource).toContain('total_detected')
    expect(settingsViewSource).toContain('已过滤')
  })

  it('verifies the selected draft model with a real minimal completion', () => {
    // 目录无权限元数据，"能不能用"只有真实调用能回答：验证按钮走生产适配层。
    expect(settingsViewSource).toContain("await serverFetch('/ai/llm/profiles/verify-model'")
    expect(settingsViewSource).toContain('@click="verifyServerModel"')
    expect(settingsViewSource).toContain('验证模型')
  })

  it('groups subscription-covered models first and auto-selects one', () => {
    // OpenCode 目录的 go 字段标记订阅内模型：分组展示（订阅内排前）、
    // 自动选中首个订阅内模型（余额计费模型误选会 402）。
    expect(settingsViewSource).toContain('go_covered')
    expect(settingsViewSource).toContain('el-option-group')
    expect(settingsViewSource).toContain('订阅内模型')
    expect(settingsViewSource).toMatch(/serverProbeGoModels\.value\[0\]\s*\?\?\s*serverProbeModels\.value\[0\]/)
  })
})

describe('SettingsView header', () => {
  it('keeps only the page title in the header (no eyebrow, no subtitle)', () => {
    // 页头只留页名：PERSONAL SETTINGS 眉题与 description 副标题都已移除，
    // 标题与右侧保存操作同排，避免每页顶部堆两行小字。
    const headerBlock = settingsViewSource.slice(
      settingsViewSource.indexOf('class="settings-header"'),
      settingsViewSource.indexOf('class="settings-header-actions"')
    )
    expect(headerBlock).toContain('<h1>{{ currentTab.label }}</h1>')
    expect(headerBlock).not.toContain('PERSONAL SETTINGS')
    expect(headerBlock).not.toContain('currentTab.description')
    expect(settingsViewSource).not.toContain('settings-eyebrow')
  })
})

describe('SettingsView brand picker', () => {
  it('offers the three brand packs in the appearance tab and applies on click', () => {
    // Logo 三选卡与主题卡片同构：点击即预览生效（主题变体 + favicon），保存设置统一落盘。
    expect(settingsViewSource).toContain('const { themedBrandOptions, setBrand } = useBrand()')
    expect(settingsViewSource).toContain('v-for="pack in themedBrandOptions"')
    expect(settingsViewSource).toContain('@click="settings.brand = pack.id; applyBrand()"')
  })

  it('defaults the brand to ember and persists it inside appSettings', () => {
    // 默认 ember = 2026-11-09 既有视觉零变化；brand 随整份 appSettings 落盘，
    // 启动链路由 main.ts 的 initBrand 消费。
    expect(settingsViewSource).toContain('brand: DEFAULT_BRAND_ID')
    expect(settingsViewSource).toContain("localStorage.setItem('appSettings', JSON.stringify(settings.value))")
  })
})

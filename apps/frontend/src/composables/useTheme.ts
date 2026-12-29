import { ref } from 'vue'
import { getColorScheme, isDarkColorScheme, type ColorSchemeId } from '@/themes/presets'

export type ColorMode = 'light' | 'system' | 'dark'

const currentScheme = ref<ColorSchemeId>('codex-dark')
const currentColorMode = ref<ColorMode>('dark')
const CODEX_DARK_MIGRATION_KEY = 'theme.codex_dark_v1'
const PUBLIC_LIGHT_SCHEME_KEY = 'theme.public_light_scheme'
const PUBLIC_LAST_DARK_SCHEME_KEY = 'theme.public_last_dark_scheme'

function isColorSchemeId(value: unknown): value is ColorSchemeId {
  return value === 'codex-dark' || value === 'one-dark-modern' || value === 'catppuccin-mocha' || value === 'claude-warm' || value === 'tea-green' || value === 'blue-purple'
}

export function isColorMode(value: unknown): value is ColorMode {
  return value === 'light' || value === 'system' || value === 'dark'
}

function savedSchemeForTone(dark: boolean): ColorSchemeId {
  try {
    const saved = localStorage.getItem(dark ? PUBLIC_LAST_DARK_SCHEME_KEY : PUBLIC_LIGHT_SCHEME_KEY)
    if (isColorSchemeId(saved) && isDarkColorScheme(saved) === dark) return saved
  } catch {
    // 存储不可用时回退默认方案。
  }
  return dark ? 'codex-dark' : 'blue-purple'
}

function systemPrefersDark(): boolean {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return true
  return window.matchMedia('(prefers-color-scheme: dark)').matches
}

/** 把颜色模式（含跟随系统）解析成同明暗阵营里最近使用的具体方案。 */
export function resolveSchemeForColorMode(mode: ColorMode, preferred?: ColorSchemeId): ColorSchemeId {
  const dark = mode === 'system' ? systemPrefersDark() : mode === 'dark'
  if (preferred && isDarkColorScheme(preferred) === dark) return preferred
  return savedSchemeForTone(dark)
}

export function applyFontSize(fontSize: number): void {
  const normalizedSize = Math.min(20, Math.max(12, Number.isFinite(fontSize) ? fontSize : 14))
  const root = document.documentElement

  root.style.setProperty('--font-size-base', `${normalizedSize}px`)
  root.style.setProperty('--el-font-size-base', `${normalizedSize}px`)
  root.style.setProperty('--el-font-size-large', `${normalizedSize + 2}px`)
  root.style.setProperty('--el-font-size-small', `${Math.max(11, normalizedSize - 2)}px`)
  root.style.setProperty('--el-font-size-extra-small', `${Math.max(10, normalizedSize - 3)}px`)
  root.style.fontSize = `${normalizedSize}px`
}

function applySchemeVariables(schemeId: ColorSchemeId): void {
  const scheme = getColorScheme(schemeId)
  const root = document.documentElement
  for (const [key, value] of Object.entries(scheme.variables)) {
    root.style.setProperty(key, value)
  }
  // Keep the semantic layer derived from the active scheme, so legacy pages can
  // consume one vocabulary instead of baking a light-only surface into CSS.
  const isDark = isDarkColorScheme(scheme.id)
  const darkTopbarKeys = [
    '--app-topbar-bg',
    '--app-topbar-text',
    '--app-topbar-muted',
    '--app-topbar-border',
    '--app-topbar-hover',
    '--app-topbar-active',
    '--app-topbar-focus-ring',
    '--app-topbar-focus-border',
    '--app-topbar-input-bg',
    '--app-topbar-input-bg-hover',
    '--app-topbar-input-border',
    '--app-topbar-kbd-bg',
    '--app-topbar-logo-bg'
  ]
  if (isDark) {
    for (const key of darkTopbarKeys) {
      root.style.setProperty(key, scheme.variables[key])
    }
  } else {
    for (const key of darkTopbarKeys) {
      root.style.removeProperty(key)
    }
  }
  root.style.setProperty('--surface-solid', 'var(--bg-card)')
  root.style.setProperty('--surface-raised', 'color-mix(in srgb, var(--bg-card) 88%, transparent)')
  root.style.setProperty('--surface-subtle', 'color-mix(in srgb, var(--bg-panel) 80%, transparent)')
  root.style.setProperty('--surface-hover', 'var(--bg-panel)')
  root.style.setProperty('--overlay-backdrop', scheme.variables['--overlay-backdrop'] ?? (isDark ? 'rgba(8, 9, 18, 0.72)' : 'rgba(31, 30, 29, 0.42)'))
  root.style.setProperty('--shadow-color', scheme.variables['--shadow-color'] ?? (isDark ? 'rgba(8, 9, 18, 0.22)' : 'rgba(31, 30, 29, 0.08)'))
  // 浅色强调色（如 Catppuccin Mauve）配白字对比度不足，方案自带 --on-primary 时以方案为准。
  root.style.setProperty('--on-primary', scheme.variables['--on-primary'] ?? '#FFFFFF')
  root.style.setProperty('--border-color', 'var(--border-light)')
  root.style.setProperty('--color-primary', 'var(--primary-color)')
  root.style.setProperty('--success-fade', 'color-mix(in srgb, var(--success) 12%, transparent)')
  root.style.setProperty('--warning-fade', 'color-mix(in srgb, var(--warning) 12%, transparent)')
  root.style.setProperty('--danger-fade', 'color-mix(in srgb, var(--danger) 12%, transparent)')
  root.style.setProperty('--info-fade', 'color-mix(in srgb, var(--info) 12%, transparent)')
  // Element Plus keeps its own palette. Without these aliases, a palette switch
  // can leave selects, popovers, and disabled fields on the previous scheme.
  root.style.setProperty('--el-bg-color', 'var(--bg-card)')
  root.style.setProperty('--el-bg-color-page', 'var(--bg-app)')
  root.style.setProperty('--el-bg-color-overlay', 'var(--bg-panel)')
  root.style.setProperty('--el-fill-color-blank', 'var(--bg-card)')
  root.style.setProperty('--el-fill-color', 'var(--bg-panel)')
  root.style.setProperty('--el-fill-color-light', 'var(--bg-input)')
  root.style.setProperty('--el-fill-color-lighter', 'var(--bg-panel)')
  root.style.setProperty('--el-fill-color-extra-light', 'var(--bg-input)')
  root.style.setProperty('--el-fill-color-dark', 'var(--bg-input)')
  root.style.setProperty('--el-fill-color-darker', 'var(--bg-app)')
  root.style.setProperty('--el-fill-color-disabled', 'var(--bg-input)')
  root.style.setProperty('--el-text-color-primary', 'var(--text-primary)')
  root.style.setProperty('--el-text-color-regular', 'var(--text-regular)')
  root.style.setProperty('--el-text-color-secondary', 'var(--text-secondary)')
  root.style.setProperty('--el-text-color-placeholder', 'var(--text-muted)')
  root.style.setProperty('--el-text-color-disabled', 'var(--text-disabled)')
  root.style.setProperty('--el-border-color', 'var(--border-light)')
  root.style.setProperty('--el-border-color-light', 'var(--border-light)')
  root.style.setProperty('--el-border-color-lighter', 'var(--border-light)')
  root.style.setProperty('--el-border-color-extra-light', 'var(--border-light)')
  root.style.setProperty('--el-border-color-dark', 'var(--border-hover)')
  root.style.setProperty('--el-border-color-darker', 'var(--border-hover)')
  root.style.setProperty('--el-mask-color', 'var(--overlay-backdrop)')
  for (const status of ['success', 'warning', 'danger', 'info']) {
    root.style.setProperty(`--el-color-${status}`, `var(--${status})`)
    root.style.setProperty(`--el-color-${status}-light-3`, `color-mix(in srgb, var(--${status}) 72%, var(--bg-card))`)
    root.style.setProperty(`--el-color-${status}-light-5`, `color-mix(in srgb, var(--${status}) 52%, var(--bg-card))`)
    root.style.setProperty(`--el-color-${status}-light-7`, `color-mix(in srgb, var(--${status}) 30%, var(--bg-card))`)
    root.style.setProperty(`--el-color-${status}-light-8`, `color-mix(in srgb, var(--${status}) 20%, var(--bg-card))`)
    root.style.setProperty(`--el-color-${status}-light-9`, `color-mix(in srgb, var(--${status}) 12%, var(--bg-card))`)
    root.style.setProperty(`--el-color-${status}-dark-2`, `color-mix(in srgb, var(--${status}) 82%, #000000)`)
  }
  // 弈章等主题变体资产由 useBrand 监听 data-color-scheme 即时换图，这里只负责写属性。
  root.dataset.colorScheme = scheme.id
  // 明暗阵营统一由 useTheme 声明，组件派生阴影/高光时不再按主题 ID 分别硬编码。
  root.dataset.colorTone = isDark ? 'dark' : 'light'
  root.style.colorScheme = isDark ? 'dark' : 'light'
  document.body.style.backgroundImage = scheme.bodyBackground
  document.body.style.backgroundColor = scheme.variables['--bg-app']
  // 记住明暗两个阵营各自最后使用的方案，颜色模式切换时零丢失去回切。
  try {
    localStorage.setItem(isDark ? PUBLIC_LAST_DARK_SCHEME_KEY : PUBLIC_LIGHT_SCHEME_KEY, scheme.id)
  } catch {
    // 存储不可用时仅影响跨明暗模式的记忆，不影响当前主题应用。
  }
  currentScheme.value = scheme.id
}

let systemThemeMedia: MediaQueryList | null = null

function ensureSystemThemeListener(): void {
  if (systemThemeMedia || typeof window === 'undefined' || typeof window.matchMedia !== 'function') return
  systemThemeMedia = window.matchMedia('(prefers-color-scheme: dark)')
  const handleSystemChange = (): void => {
    if (currentColorMode.value !== 'system') return
    applySchemeVariables(resolveSchemeForColorMode('system'))
  }
  if (typeof systemThemeMedia.addEventListener === 'function') {
    systemThemeMedia.addEventListener('change', handleSystemChange)
  } else if (typeof systemThemeMedia.addListener === 'function') {
    systemThemeMedia.addListener(handleSystemChange)
  }
}

export function useTheme() {
  function applyColorScheme(schemeId: ColorSchemeId): void {
    currentColorMode.value = isDarkColorScheme(schemeId) ? 'dark' : 'light'
    applySchemeVariables(schemeId)
  }

  function setColorMode(mode: ColorMode, preferred?: ColorSchemeId): ColorSchemeId {
    currentColorMode.value = mode
    const schemeId = resolveSchemeForColorMode(mode, preferred ?? currentScheme.value)
    applySchemeVariables(schemeId)
    return schemeId
  }

  function setPersistedColorScheme(schemeId: ColorSchemeId): void {
    applyColorScheme(schemeId)

    let settings: Record<string, unknown> = {}
    const saved = localStorage.getItem('appSettings')
    if (saved) {
      try {
        const parsed = JSON.parse(saved)
        if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) settings = parsed as Record<string, unknown>
      } catch {
        settings = {}
      }
    }
    settings.colorScheme = schemeId
    settings.colorMode = isDarkColorScheme(schemeId) ? 'dark' : 'light'
    localStorage.setItem('appSettings', JSON.stringify(settings))
  }

  function toggleColorScheme(): void {
    const nextIsDark = !isDarkColorScheme(currentScheme.value)
    setPersistedColorScheme(savedSchemeForTone(nextIsDark))
  }

  return {
    currentScheme,
    currentColorMode,
    applyColorScheme,
    setColorMode,
    setPersistedColorScheme,
    toggleColorScheme
  }
}

export function initTheme(): void {
  const saved = localStorage.getItem('appSettings')
  if (!saved) {
    localStorage.setItem(CODEX_DARK_MIGRATION_KEY, '1')
    currentColorMode.value = 'dark'
    applySchemeVariables('codex-dark')
    applyFontSize(14)
    ensureSystemThemeListener()
    return
  }
  try {
    const parsed = JSON.parse(saved)
    if (!localStorage.getItem(CODEX_DARK_MIGRATION_KEY)) {
      parsed.colorScheme = 'codex-dark'
      parsed.colorMode = 'dark'
      localStorage.setItem('appSettings', JSON.stringify(parsed))
      localStorage.setItem(CODEX_DARK_MIGRATION_KEY, '1')
    }
    const savedScheme: ColorSchemeId = isColorSchemeId(parsed.colorScheme) ? parsed.colorScheme : 'codex-dark'
    const savedMode: ColorMode = isColorMode(parsed.colorMode)
      ? parsed.colorMode
      : isDarkColorScheme(savedScheme) ? 'dark' : 'light'
    currentColorMode.value = savedMode
    applySchemeVariables(resolveSchemeForColorMode(savedMode, savedScheme))
    applyFontSize(Number(parsed.fontSize) || 14)
  } catch {
    currentColorMode.value = 'dark'
    applySchemeVariables('codex-dark')
    applyFontSize(14)
  }
  ensureSystemThemeListener()
}

export { type ColorSchemeId }

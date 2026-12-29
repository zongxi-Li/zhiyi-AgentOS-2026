import { computed } from 'vue'
import { isDarkColorScheme } from '@/themes/presets'
import { useTheme } from './useTheme'

/**
 * 公开介绍页与认证页的明暗状态——直接跟随工作台主题（单一事实源）。
 *
 * 2026-11-14 用户裁定：操作界面是暗色介绍页就暗色，浅色就都浅色。
 * 取代原先「公开页独立浅色、sessionStorage 共享」的设计。
 * 页面上的明暗切换按钮直接改全局主题并持久化（appSettings.colorScheme），
 * 工作台与设置页随之同步；浅色/暗色方案记忆由 useTheme 统一维护。
 */
export function usePublicTheme() {
  const { currentScheme, toggleColorScheme } = useTheme()

  const isDarkTheme = computed(() => isDarkColorScheme(currentScheme.value))
  const themeToggleLabel = computed(() => `切换到${isDarkTheme.value ? '明亮' : '黑暗'}模式`)

  return { isDarkTheme, themeToggleLabel, toggleTheme: toggleColorScheme }
}

import { describe, expect, it } from 'vitest'
import { colorSchemes, DARK_COLOR_SCHEMES, isDarkColorScheme } from './presets'

const SEM_KEYS = [
  '--sem-success',
  '--sem-running',
  '--sem-waiting',
  '--sem-retry',
  '--sem-failed',
  '--sem-artifact',
  '--sem-flow',
  '--sem-text-1',
  '--sem-text-2',
  '--sem-text-3'
]

describe('color scheme semantic tokens', () => {
  it('every scheme defines the full semantic token set', () => {
    expect(colorSchemes).toHaveLength(6)
    for (const scheme of colorSchemes) {
      for (const key of SEM_KEYS) {
        const value = scheme.variables[key]
        expect(value, `${scheme.id} missing ${key}`).toBeTruthy()
      }
    }
  })

  it('light schemes carry darkened variants distinct from the dark spec values', () => {
    const dark = colorSchemes.filter(scheme => isDarkColorScheme(scheme.id))
    const light = colorSchemes.filter(scheme => !dark.includes(scheme))
    for (const scheme of light) {
      expect(scheme.variables['--sem-running'], scheme.id).not.toBe('#6EA8FE')
      expect(scheme.variables['--sem-text-1'], scheme.id).toMatch(/^var\(--text-/)
    }
    for (const scheme of dark) {
      // VS Code 系两套沿用统一暗色规范；Catppuccin 用自己的 Mocha 调色板。
      if (scheme.id === 'catppuccin-mocha') {
        expect(scheme.variables['--sem-running']).toBe('#89B4FA')
        expect(scheme.variables['--sem-success']).toBe('#A6E3A1')
        continue
      }
      expect(scheme.variables['--sem-running']).toBe('#6EA8FE')
      expect(scheme.variables['--sem-success']).toBe('#8BCB78')
    }
  })

  it('Catppuccin Mocha 用浅色强调色，--on-primary 必须是深色才够对比度', () => {
    const mocha = colorSchemes.find(scheme => scheme.id === 'catppuccin-mocha')
    expect(mocha).toBeTruthy()
    expect(mocha!.variables['--primary-color']).toBe('#CBA6F7')
    // #CBA6F7 上压白字只有 2.03:1；压 Base 深色为 8.08:1。
    expect(mocha!.variables['--on-primary']).toBe('#1E1E2E')
    expect(DARK_COLOR_SCHEMES).toContain('catppuccin-mocha')
  })
})

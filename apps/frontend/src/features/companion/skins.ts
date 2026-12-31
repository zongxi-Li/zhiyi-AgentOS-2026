import { buildDiySkin, DEFAULT_CUSTOMIZATION } from './customization'
import type { CompanionState, SkinManifest } from './types'

const REQUIRED_STATES: CompanionState[] = ['idle', 'listening', 'thinking', 'working', 'happy', 'alert', 'sleeping', 'error']

/**
 * 内置皮肤清单。资源与逻辑分离：
 * 业务层只发 8 个语义状态，具体形象状态由 skin.stateMap 声明。
 * DIY 皮肤是占位清单，运行时由 SkinRegistry.upsert() 换成用户配置。
 */
export const DEFAULT_COMPANION_SKIN_ID = 'companion-brand'

export const BUILTIN_SKINS: SkinManifest[] = [
  {
    id: DEFAULT_COMPANION_SKIN_ID,
    version: '1.0.0',
    label: '项目标识',
    rendererType: 'brand-svg',
    fallbackSkinId: 'companion-static',
    stateMap: {
      idle: 'idle',
      listening: 'listening',
      thinking: 'thinking',
      working: 'working',
      happy: 'happy',
      alert: 'alert',
      sleeping: 'sleeping',
      error: 'error'
    }
  },
  {
    id: 'companion-static',
    version: '1.0.0',
    label: '轻量 SVG',
    rendererType: 'inline-svg',
    fallbackSkinId: null,
    stateMap: {
      idle: 'idle',
      listening: 'listening',
      thinking: 'thinking',
      working: 'working',
      happy: 'happy',
      alert: 'alert',
      sleeping: 'sleeping',
      error: 'error'
    }
  },
  {
    id: 'companion-grok',
    version: '1.0.0',
    label: '动效 SVG',
    rendererType: 'grok-svg',
    fallbackSkinId: 'companion-static',
    stateMap: {
      idle: 'idle',
      listening: 'listening',
      thinking: 'thinking',
      working: 'working',
      happy: 'happy',
      alert: 'alerting',
      sleeping: 'sleeping',
      error: 'sad'
    }
  },
  buildDiySkin(DEFAULT_CUSTOMIZATION)
]

export class SkinRegistry {
  private readonly skins = new Map<string, SkinManifest>()

  constructor(manifests: SkinManifest[] = BUILTIN_SKINS) {
    manifests.forEach(skin => this.register(skin))
  }

  register(skin: SkinManifest): void {
    if (this.skins.has(skin.id)) throw new Error(`Duplicate companion skin: ${skin.id}`)
    this.validate(skin)
    this.skins.set(skin.id, skin)
  }

  /** DIY 皮肤每次编辑都会重建 manifest，因此允许覆盖；其余皮肤仍禁止重名。 */
  upsert(skin: SkinManifest): void {
    this.validate(skin)
    this.skins.set(skin.id, skin)
  }

  private validate(skin: SkinManifest): void {
    if (!skin.stateMap || Object.keys(skin.stateMap).length !== REQUIRED_STATES.length
      || !REQUIRED_STATES.every(state => typeof skin.stateMap[state] === 'string' && skin.stateMap[state].trim())) {
      throw new Error(`Incomplete companion stateMap: ${skin.id}`)
    }
  }

  resolve(skinId: string | null): SkinManifest {
    const found = skinId ? this.skins.get(skinId) : undefined
    const fallback = this.skins.get('companion-static')
    if (!fallback) throw new Error('Companion static skin is missing')
    return found ?? fallback
  }

  list(): SkinManifest[] {
    return [...this.skins.values()]
  }
}

export const defaultSkinRegistry = new SkinRegistry()

// v2：默认形象改为项目标识；旧版 v1 记录（蓝色小团子等）不再沿用，用户主动重选后仍可保存。
export const COMPANION_SKIN_STORAGE_KEY = 'companion.skin_id.v2'

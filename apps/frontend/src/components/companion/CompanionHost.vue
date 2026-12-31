<template>
  <Teleport to="body">
    <div
      class="companion-root"
      :class="{ 'is-expanded': expanded, 'is-dragging': dragging }"
      :style="rootStyle"
      :data-state="state"
      :data-speaking="speaking ? '1' : '0'"
      :data-listening="listening ? '1' : '0'"
      :data-motion="customization.motion ? '1' : '0'"
      data-testid="companion-root"
    >
      <section v-if="expanded" class="companion-panel" aria-label="虚拟伙伴面板">
        <header class="companion-header">
          <div>
            <span class="companion-name" data-testid="companion-name">{{ personaName }}</span>
            <span class="companion-state" data-testid="companion-state">{{ stateLabel }}</span>
          </div>
          <button type="button" data-testid="companion-collapse" @click="toggleExpanded">收起</button>
        </header>

        <!-- 面板有三种互斥形态：日常对话 / 设置 / 形象工坊。
             设置与工坊都是「编辑模式」，关闭后互动状态、消息与养成数值原样保留。 -->
        <CompanionSettings
          v-if="settingsOpen"
          :skins="skins"
          :skin-id="skinId"
          :wake-supported="wakeSupported"
          :wake-enabled="wakeEnabled"
          :wake-words="wakeWords"
          :wake-error="wakeError"
          @skin-change="onSkinChange"
          @open-diy="openCustomizer"
          @toggle-wake="onWakeToggle"
          @close="closeSettings"
        />
        <template v-else-if="!customizerOpen">
          <CompanionPetBar
            :level="level"
            :title="title"
            :affinity-percent="affinityPercent"
            :energy="pet.energy"
            :mood-label="moodLabel"
            :streak-days="pet.streakDays"
            :achievement-labels="achievementLabels"
            :achievement-count="pet.achievements.length"
            @interact="interact"
          />

          <CompanionDialogue
            :messages="messages"
            :pending="pending"
            :card="card"
            :phase="voicePhase"
            :interim="interim"
            :hint="hint"
            :muted="muted"
            :level="voiceLevel"
            @dismiss-card="card = null"
            @toggle-voice="toggleVoice"
            @toggle-mute="toggleMute"
            @submit="handleUtterance"
          />
        </template>
        <CompanionCustomizer
          v-else
          :value="customization"
          :voices="voiceOptions"
          @preview="onCustomizationPreview"
          @apply="onCustomizationApply"
          @audition="onAudition"
          @close="closeCustomizer"
        />

        <footer v-if="!customizerOpen" class="companion-footer">
          <button
            type="button"
            class="companion-settings-btn"
            data-testid="companion-settings-open"
            @click="toggleSettings"
          >{{ settingsOpen ? '完成' : '设置' }}</button>
        </footer>
        <button
          v-if="position"
          type="button"
          class="companion-reset"
          data-testid="companion-reset-position"
          @click="resetPosition"
        >回到右下角</button>
      </section>

      <CompanionBubble :text="bubble?.text ?? ''" :tone="bubble?.tone ?? 'chat'" />

      <div
        ref="stageRef"
        class="companion-avatar"
        data-testid="companion-avatar"
        role="button"
        tabindex="0"
        :aria-label="expanded ? `收起${personaName}` : `展开${personaName}`"
        :aria-expanded="expanded"
        title="点一下叫我，拖动可以挪位置"
        @click="onAvatarClick"
        @keydown.enter="onAvatarClick"
        @keydown.space.prevent="onAvatarClick"
        @pointerdown="onPointerDown"
      >
        <span v-if="state === 'sleeping'" class="companion-zzz" aria-hidden="true">z z Z</span>
        <span
          v-for="fx in effects"
          :key="fx.id"
          class="companion-fx"
          :style="{ left: `${fx.left}%`, animationDelay: `${fx.delay}ms` }"
          aria-hidden="true"
        >{{ fx.glyph }}</span>
      </div>
    </div>
  </Teleport>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import CompanionBubble from './CompanionBubble.vue'
import CompanionCustomizer from './CompanionCustomizer.vue'
import CompanionDialogue from './CompanionDialogue.vue'
import CompanionPetBar from './CompanionPetBar.vue'
import CompanionSettings from './CompanionSettings.vue'
import { createDesktopPort, type TrayAction } from '@/features/companion/adapters/desktop'
import { saveCustomization } from '@/features/companion/customization'
import { useCompanionAppearance } from '@/features/companion/useCompanionAppearance'
import { useBrand } from '@/features/brand/useBrand'
import { IdleChoreographer } from '@/features/companion/idleBehavior'
import {
  IdleFallback, ProactivityQueue, STATE_LABEL, resolveState
} from '@/features/companion/companionState'
import { useCompanionConversation } from '@/features/companion/useCompanionConversation'
import { useCompanionRuntime } from '@/features/companion/useCompanionRuntime'
import { useCompanionPosition } from '@/features/companion/useCompanionPosition'
import type { RuntimeEvent } from '@/workbench/runtime/runtimeEvents'
import {
  ACHIEVEMENTS, MOOD_LABEL, levelOf, levelProgress, loadPetProfile, moodOf,
  savePetProfile, titleOf, applyPetAction, type PetAction, type PetProfile, type PetStorage
} from '@/features/companion/pet'
import { matchCompanionCommand, type CommandMatch } from '@/features/companion/speechCommands'
import { VoiceEngine, voiceHint, type VoiceOption, type VoicePhase } from '@/features/companion/voice'
import { buildWakeWords, WakeWordListener } from '@/features/companion/wakeWord'
import type {
  CompanionCustomization, CompanionState
} from '@/features/companion/types'

const EXPANDED_KEY = 'companion.expanded.v1'
const QUIET_KEY = 'companion.quiet.v1'
/** 语音唤醒默认开启；用户明确关掉后才写 0。 */
const WAKE_KEY = 'companion.wake.v1'
const IDLE_TICK_MS = 15_000
const BUBBLE_TTL_MS = 3600

const storage = ((): PetStorage | null => {
  try { return typeof localStorage === 'undefined' ? null : localStorage } catch { return null }
})()
const readFlag = (key: string): boolean => {
  try { return localStorage.getItem(key) === '1' } catch { return false }
}
const writeFlag = (key: string, value: boolean): void => {
  try { localStorage.setItem(key, value ? '1' : '0') } catch { /* storage is optional */ }
}
const readWakeFlag = (): boolean => {
  try {
    const raw = localStorage.getItem(WAKE_KEY)
    return raw === null ? true : raw === '1'
  } catch { return true }
}
const reduceMotion = (): boolean => {
  try {
    return typeof window.matchMedia === 'function'
      && window.matchMedia('(prefers-reduced-motion: reduce)').matches
  } catch { return false }
}

const stageRef = ref<HTMLElement | null>(null)
const expanded = ref(readFlag(EXPANDED_KEY))
const quiet = ref(readFlag(QUIET_KEY))
const state = ref<CompanionState>('idle')
const pet = ref<PetProfile>(loadPetProfile(storage, Date.now()))
const restingBecauseIdle = ref(false)
const bubble = ref<{ text: string; tone: 'chat' | 'effect' | 'achievement' } | null>(null)

const settingsOpen = ref(false)
const voicePhase = ref<VoicePhase>('idle')
const interim = ref('')
const voiceError = ref('')
const speaking = ref(false)
const listening = ref(false)
const effects = ref<{ id: number; glyph: string; left: number; delay: number }[]>([])
const wakeEnabled = ref(readWakeFlag())
const wakeError = ref('')
const wakeArmed = ref(false)

const placement = useCompanionPosition({
  stage: stageRef, expanded, storage,
  onAdjusted: () => showBubble('这边有点挤，我挪回来一点～')
})
const { position, dragging, rootStyle, ensurePanelVisible, onPointerDown } = placement

const appearance = useCompanionAppearance({
  stage: stageRef, storage,
  state: () => state.value, speaking: () => speaking.value, listening: () => listening.value
})
const { customization, skinId, skins, editing: customizerOpen, applySkin } = appearance
const { activePack } = useBrand()
// 切换项目品牌或深浅主题时，项目标识皮肤跟随即时刷新。
watch(() => activePack.value.main, () => {
  if (skinId.value === 'companion-brand') void applySkin('companion-brand')
})
const muted = computed(() => customization.value.voice.muted)
watch(() => customization.value.voice.voiceURI, () => stopSpeaking())
watch(muted, value => { if (value) stopSpeaking() })

const voice = new VoiceEngine()
const voiceCaps = ref(voice.capabilities)
/** 系统声线列表：首次往往是空的，等 voiceschanged 再填。 */
const voiceOptions = ref<VoiceOption[]>(voice.listVoices())
const personaName = computed(() => customization.value.name)
const stateLabel = computed(() => STATE_LABEL[state.value])
const wakeSupported = computed(() => voiceCaps.value.recognition)
const wakeWords = computed(() => buildWakeWords(personaName.value))
const level = computed(() => levelOf(pet.value.affinity))
const title = computed(() => titleOf(level.value))
const affinityPercent = computed(() => levelProgress(pet.value.affinity))
const moodLabel = computed(() => MOOD_LABEL[moodOf(pet.value, Date.now(), state.value)])
const achievementLabels = computed(() =>
  pet.value.achievements
    .map(id => ACHIEVEMENTS.find(item => item.id === id)?.label)
    .filter((label): label is string => Boolean(label))
    .slice(-3)
)
const hint = computed(() => voiceHint(voiceCaps.value, voicePhase.value, voiceError.value))
const voiceLevel = computed(() => 0.36 + Math.min(0.5, interim.value.length / 48))

const idleFallback = new IdleFallback(5000)
const queue = new ProactivityQueue(4000)
const choreographer = new IdleChoreographer()
const desktop = createDesktopPort()

/**
 * 常驻唤醒监听：与 VoiceEngine 共用同一个浏览器宿主。
 * 只在「闲着」时收音——朗读与手动聆听期间必须闭麦，否则会把自己的
 * 声音当成召唤，或跟手动麦克风抢同一路音频。
 */
const wake = new WakeWordListener({
  createRecognition: () => (voiceCaps.value.recognition ? voice.createRecognition() : null),
  words: () => wakeWords.value,
  onWake: rest => handleWake(rest),
  onBlocked: reason => {
    wakeArmed.value = false
    wakeError.value = reason === 'denied'
      ? '麦克风权限没开，语音唤醒用不了。'
      : '语音唤醒暂时不可用，稍后再试试。'
  }
})

const conversation = useCompanionConversation({
  persona: () => ({ name: customization.value.name, lines: customization.value.lines }),
  onReply: text => { showBubble(text); speakReply(text) },
  onState: next => applyState(next, true),
  onTurn: turn => trackAction(turn.intent === 'progress_query' ? 'progress' : turn.intent === 'task_dispatch' ? 'task' : 'chat')
})
const { messages, pending, card, pushMessage, send, enableModelReplies } = conversation
let disposed = false
let fxSeq = 0
let bubbleTimer: ReturnType<typeof setTimeout> | null = null
let idleTimer: ReturnType<typeof setInterval> | null = null
let hiddenAt = 0
let unsubscribeTray: (() => void) | null = null
let unsubscribeVoices: (() => void) | null = null
const effectTimers = new Set<ReturnType<typeof setTimeout>>()

const showBubble = (text: string, tone: 'chat' | 'effect' | 'achievement' = 'chat'): void => {
  bubble.value = { text, tone }
  if (bubbleTimer !== null) clearTimeout(bubbleTimer)
  bubbleTimer = setTimeout(() => { bubble.value = null }, BUBBLE_TTL_MS)
}

const spawnEffects = (glyph: string, count = 3): void => {
  if (!customization.value.motion || reduceMotion()) return
  for (let i = 0; i < count; i += 1) {
    const id = ++fxSeq
    effects.value = [...effects.value, {
      id, glyph, left: 14 + Math.random() * 54, delay: i * 90
    }]
    const timer = setTimeout(() => {
      effects.value = effects.value.filter(item => item.id !== id)
      effectTimers.delete(timer)
    }, 1700)
    effectTimers.add(timer)
  }
}

const setSpeaking = (on: boolean): void => {
  speaking.value = on
  appearance.setSpeaking(on)
}
const setListening = (on: boolean): void => {
  listening.value = on
  appearance.setListening(on)
}

/**
 * 打断朗读是切换声线、静音、免打扰共用的收尾动作：
 * 取消合成之外还要复位口型与语音相位，否则脸会停在「正在说」。
 */
const stopSpeaking = (): void => {
  voice.cancelSpeak()
  setSpeaking(false)
  if (voicePhase.value === 'speaking') voicePhase.value = 'idle'
}

/** 朗读只发生在用户主动互动后；闲时搭话与免打扰状态一律不出声。 */
const speakText = (text: string, settings: CompanionCustomization['voice']): boolean => {
  if (quiet.value || muted.value || !voiceCaps.value.synthesis) return false
  return voice.speak(text, { ...settings, muted: false }, () => {
    voicePhase.value = 'speaking'
    setSpeaking(true)
  }, () => {
    setSpeaking(false)
    if (voicePhase.value === 'speaking') voicePhase.value = 'idle'
  })
}

const speakReply = (text: string): void => {
  speakText(text, customization.value.voice)
}

/** 试听用工坊里的草稿声线说话，不写入配置；保存后才成为默认声音。 */
const onAudition = (settings: CompanionCustomization['voice']): void => {
  stopSpeaking()
  if (!speakText(`你好，我是${personaName.value}，这是我现在的声音。`, settings)) {
    showBubble('这个环境暂时不能试听声音。')
  }
}

const trayVoicePhase = (): 'idle' | 'listening' | 'speaking' =>
  voicePhase.value === 'listening' || voicePhase.value === 'recognizing' ? 'listening'
    : voicePhase.value === 'speaking' ? 'speaking' : 'idle'

const publishDesktopState = (): void => {
  desktop.publishState({
    state: state.value,
    label: STATE_LABEL[state.value],
    level: level.value,
    affinity: pet.value.affinity,
    quiet: quiet.value,
    name: personaName.value,
    voice: trayVoicePhase()
  })
}

// 托盘 tooltip 要跟着朗读/聆听和 DIY 改名走，但不新建任何 IPC 通道。
watch(voicePhase, () => publishDesktopState())
watch(personaName, () => publishDesktopState())

const scheduleFallback = (): void => {
  idleFallback.schedule(() => {
    if (disposed) return
    transientState = null
    refreshState()
  })
}

let transientState: CompanionState | null = null
const runtime = useCompanionRuntime({ onChange: () => refreshState(), onNotice: (event, mapped) => notifyRuntime(event, mapped) })

/** Runtime facts, current input and brief expressions have independent lifetimes. */
const refreshState = (): void => {
  if (disposed) return
  const fact = runtime.state.value
  const interaction = pending.value ? 'thinking' : listening.value ? 'listening'
    : transientState ?? (restingBecauseIdle.value ? 'sleeping' : 'idle')
  state.value = fact === 'error' || fact === 'alert' ? fact
    : pending.value || listening.value ? interaction : fact ? resolveState(fact, interaction) : interaction
  appearance.setState(state.value)
  publishDesktopState()
}
watch([pending, listening, speaking], refreshState)

const applyState = (next: CompanionState, replace = false): void => {
  transientState = replace ? next : resolveState(transientState ?? 'idle', next)
  refreshState()
  scheduleFallback()
}

/** 互动的开心表情不覆盖告警/思考/跟进中：宠物再活泼也不打断正事。 */
const NO_INTERRUPT: CompanionState[] = ['error', 'alert', 'working', 'thinking']
const flashPetState = (next: CompanionState): void => {
  if (NO_INTERRUPT.includes(state.value)) return
  applyState(next, true)
}

const recordAchievements = (names: string): void => {
  if (!names) return
  showBubble(`解锁成就：${names}`, 'achievement')
  spawnEffects('★', 5)
  if (!quiet.value) desktop.notifyIfBackground(`${personaName.value} · 解锁成就`, names)
}

/** speak=false 用于页面加载 / 长时间离开后的自动问候：没有用户手势时不自动出声。 */
const interact = (action: PetAction, speak = true): void => {
  const result = applyPetAction(pet.value, action, Date.now())
  pet.value = result.profile
  savePetProfile(storage, pet.value)
  restingBecauseIdle.value = false
  const names = result.unlocked.map(item => item.label).join('、')
  if (names) recordAchievements(names)
  else {
    showBubble(result.message, result.tone === 'cooldown' ? 'chat' : 'effect')
    if (result.tone !== 'cooldown') spawnEffects('✦')
  }
  if (result.state) flashPetState(result.state)
  if (speak) speakReply(result.message)
  publishDesktopState()
}

/** 对话带来的成长只记数、不弹气泡，避免盖掉真正的回复。 */
const trackAction = (action: PetAction): void => {
  const result = applyPetAction(pet.value, action, Date.now())
  pet.value = result.profile
  savePetProfile(storage, pet.value)
  restingBecauseIdle.value = false
  recordAchievements(result.unlocked.map(item => item.label).join('、'))
  publishDesktopState()
}

/** 只消费上游已订阅的运行时事件，不新建长连接；无 webhook 也不新建推送协议。 */
const notifyRuntime = (event: RuntimeEvent, mapped: 'error' | 'alert'): void => {
  const cancelled = event.eventType === 'run.cancelled' || event.eventType === 'run.superseded'
  const notice = queue.enqueue({
    id: `${event.runId}:${event.eventId}`,
    priority: mapped === 'error' ? 5 : 4,
    text: mapped === 'error'
      ? '有个运行出问题了，去工作台看看 Trace 吧。'
      : cancelled ? '当前运行已取消或被新运行替代，可以去工作台查看详情。'
        : '有个运行等待人工复核，抽空看一眼？',
    state: mapped,
    at: Date.now()
  })
  if (!notice) return
  pushMessage('companion', notice.text)
  if (!quiet.value) desktop.notifyIfBackground(`${personaName.value} · ${STATE_LABEL[mapped]}`, notice.text)
}

watch(expanded, isOpen => { if (!isOpen) appearance.cancelEdit() })

const toggleExpanded = (): boolean => {
  expanded.value = !expanded.value
  writeFlag(EXPANDED_KEY, expanded.value)
  if (!expanded.value) return false
  applyState('listening')
  return ensurePanelVisible()
}

/**
 * 点头像是「叫它过来/让它退下」，不是摸头，因此不占用摸头冷却：
 * 用户展开面板后立刻点「摸摸头」不该被判成刷数值。
 * 这里也是唤醒监听的布防点：浏览器要求麦克风会话由用户手势发起。
 */
const onAvatarClick = (): void => {
  if (placement.isClickSuppressed()) return
  const moved = toggleExpanded()
  if (expanded.value) {
    armWake()
    flashPetState('happy')
    showBubble(moved ? '我往里挪了挪，这样面板能看全～' : '我来啦，想说什么直接说就好。')
    speakReply(moved ? '我往里挪了挪，这样面板能看全。' : '我来啦，想说什么直接说就好。')
    spawnEffects('✦', 2)
  } else {
    showBubble('我先退到角落，拖动可以挪位置。')
  }
}

const onSkinChange = (id: string): void => {
  skinId.value = id
  void applySkin(id)
}

const cycleSkin = (): void => {
  const list = skins.value
  const index = list.findIndex(item => item.id === skinId.value)
  const next = list[(index + 1 + list.length) % list.length]
  if (next) { skinId.value = next.id; void applySkin(next.id) }
}

/** 打开工坊先看 DIY 皮肤；未保存就收起时还原到原来的形象。 */
const openCustomizer = (): void => {
  settingsOpen.value = false
  appearance.beginEdit()
  expanded.value = true
  writeFlag(EXPANDED_KEY, true)
  ensurePanelVisible()
}

const closeCustomizer = (): void => { appearance.cancelEdit() }
const onCustomizationPreview = (value: CompanionCustomization): void => { appearance.preview(value) }
const onCustomizationApply = (value: CompanionCustomization): void => {
  appearance.save(value)
  spawnEffects('★', 4)
  showBubble(`好，以后我就是${value.name}啦。`, 'effect')
  speakReply(`好，以后我就是${value.name}啦。`)
}

const toggleSettings = (): void => {
  if (settingsOpen.value) {
    settingsOpen.value = false
    return
  }
  if (customizerOpen.value) closeCustomizer()
  settingsOpen.value = true
  expanded.value = true
  writeFlag(EXPANDED_KEY, true)
  ensurePanelVisible()
}

const closeSettings = (): void => {
  settingsOpen.value = false
}

const onQuietChange = (): void => {
  writeFlag(QUIET_KEY, quiet.value)
  showBubble(quiet.value ? '好，我先安静待着。' : '我回来啦，有事叫我。')
  if (quiet.value) {
    choreographer.reset()
    stopSpeaking()
  }
  publishDesktopState()
}

const toggleMute = (): void => {
  closeCustomizerRestores()
  const nextMuted = !muted.value
  customization.value = {
    ...customization.value,
    voice: { ...customization.value.voice, muted: nextMuted }
  }
  saveCustomization(storage, customization.value)
  if (muted.value) stopSpeaking()
  showBubble(muted.value ? '好，我只用气泡回答你。' : '声音打开啦。')
}

const resetPosition = (): void => {
  placement.reset()
  showBubble('回到老位置啦。')
}

/**
 * 唤醒监听的收音窗口：只在「闲着」时开。
 * 免打扰、朗读、手动聆听任意一个发生，都立刻闭麦。
 */
const syncWake = (): void => {
  if (!wakeArmed.value) return
  const idle = !quiet.value && !pending.value && voicePhase.value === 'idle' && !speaking.value
  if (idle) wake.resume()
  else wake.pause()
}

watch([voicePhase, speaking, quiet, pending], syncWake)

/** 浏览器要求麦克风会话由用户手势发起：点头像/开设置时才布防。 */
const armWake = (): void => {
  if (wakeArmed.value || !wakeEnabled.value || !voiceCaps.value.recognition) return
  if (wake.start()) wakeArmed.value = true
}

const onWakeToggle = (enabled: boolean): void => {
  wakeEnabled.value = enabled
  writeFlag(WAKE_KEY, enabled)
  wakeError.value = ''
  if (enabled) {
    armWake()
    showBubble(wakeArmed.value ? '好，以后叫我名字就行。' : '这个环境暂时开不了语音唤醒。')
  } else {
    wake.stop()
    wakeArmed.value = false
    showBubble('好，语音唤醒先关掉。')
  }
}

/**
 * 被叫醒：面板展开、状态点亮；唤醒词后面如果直接跟了话，
 * 一句话直达对话，不必先唤醒再重复一遍。
 */
const handleWake = (rest: string): void => {
  if (disposed) return
  settingsOpen.value = false
  closeCustomizerRestores()
  expanded.value = true
  writeFlag(EXPANDED_KEY, true)
  ensurePanelVisible()
  applyState('listening', true)
  if (rest) {
    showBubble('我在。')
    handleUtterance(rest)
    return
  }
  showBubble('我在，说吧。')
  startListening()
}

/** 只在确实开着工坊时才还原形象，避免每次唤醒都白挂一次渲染器。 */
const closeCustomizerRestores = (): void => {
  if (!customizerOpen.value) return
  closeCustomizer()
}

const startListening = (): void => {
  closeCustomizerRestores()
  settingsOpen.value = false
  // 手动聆听与常驻唤醒共用麦克风：先让唤醒闭麦，结束后由 syncWake 拉回。
  wake.pause()
  voiceError.value = ''
  interim.value = ''
  voice.start({
    onPhase(phase) {
      voicePhase.value = phase
      setListening(phase === 'listening' || phase === 'recognizing')
      setSpeaking(phase === 'speaking')
      if (phase === 'speaking') voicePhase.value = 'speaking'
    },
    onInterim(text) { interim.value = text },
    onFinal(text) { interim.value = ''; handleUtterance(text) },
    onError(message) {
      voiceError.value = message
      showBubble(message, 'chat')
      setListening(false)
    }
  })
  if (!voiceCaps.value.recognition) {
    voicePhase.value = 'unsupported'
    voiceError.value = '这个环境暂时不能语音输入，可以点「改用文字」继续对话。'
  }
}

const stopListening = (): void => {
  voice.stop()
  setListening(false)
  voicePhase.value = 'idle'
}

const toggleVoice = (): void => {
  if (voicePhase.value === 'speaking') {
    stopSpeaking()
    showBubble('好，我不说啦。')
    return
  }
  if (voicePhase.value === 'listening' || voicePhase.value === 'recognizing') {
    stopListening()
    return
  }
  startListening()
}

const toggleVoiceMuteFromCommand = (on: boolean): void => {
  if (muted.value !== on) toggleMute()
}

const runCommand = (match: CommandMatch): void => {
  switch (match.id) {
    case 'collapse':
      expanded.value = false
      writeFlag(EXPANDED_KEY, false)
      break
    case 'summon':
      expanded.value = true
      writeFlag(EXPANDED_KEY, true)
      applyState('listening', true)
      break
    case 'quiet-on': quiet.value = true; onQuietChange(); break
    case 'quiet-off': quiet.value = false; onQuietChange(); break
    case 'mute-on': toggleVoiceMuteFromCommand(true); break
    case 'mute-off': toggleVoiceMuteFromCommand(false); break
    case 'stop-speaking':
      stopSpeaking()
      break
    case 'reset-position': resetPosition(); break
    case 'open-customizer': openCustomizer(); break
    case 'close-customizer': closeCustomizer(); break
    case 'next-skin': cycleSkin(); break
    case 'interact-pat': interact('pat'); break
    case 'interact-feed': interact('feed'); break
    case 'interact-play': interact('play'); break
  }
  pushMessage('companion', match.reply)
  showBubble(match.reply, 'effect')
  if (match.id !== 'stop-speaking') speakReply(match.reply)
}

/** 语音识别结果先过控制命令，再进入既有意图编排，不改执行链路。 */
const handleUtterance = (text: string): void => {
  const value = text.trim()
  if (!value) return
  const command = matchCompanionCommand(value)
  if (command) { pushMessage('user', value); runCommand(command); return }
  void send(value)
}

const handleTrayAction = (action: TrayAction): void => {
  switch (action) {
    case 'toggle': toggleExpanded(); break
    case 'summon':
      expanded.value = true
      writeFlag(EXPANDED_KEY, true)
      applyState('listening', true)
      showBubble('我在，叫我做什么？')
      speakReply('我在，叫我做什么？')
      break
    case 'progress':
      expanded.value = true
      writeFlag(EXPANDED_KEY, true)
      void send('现在的任务进度怎么样了？')
      break
    case 'quiet':
      quiet.value = !quiet.value
      onQuietChange()
      break
    case 'focus':
      expanded.value = true
      writeFlag(EXPANDED_KEY, true)
      break
    case 'voice':
      expanded.value = true
      writeFlag(EXPANDED_KEY, true)
      ensurePanelVisible()
      toggleVoice()
      break
  }
}

const handleKeydown = (event: KeyboardEvent): void => {
  const target = event.target as HTMLElement | null
  const typing = Boolean(target && (
    ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName) || target.isContentEditable
  ))
  if (event.key === 'Escape' && expanded.value) {
    expanded.value = false
    writeFlag(EXPANDED_KEY, false)
    return
  }
  if (typing) return
  if ((event.ctrlKey || event.metaKey) && event.shiftKey && event.key.toLowerCase() === 'k') {
    event.preventDefault()
    toggleExpanded()
  }
  // R 兜底：只在面板展开、无修饰键时接管，避免吞掉页面其它输入。
  if (expanded.value && event.key.toLowerCase() === 'r' && !event.repeat
    && !event.ctrlKey && !event.metaKey && !event.altKey && voicePhase.value === 'idle') {
    event.preventDefault()
    toggleVoice()
  }
}

const tickIdle = (): void => {
  if (disposed || pending.value || listening.value || speaking.value || runtime.state.value) return
  const now = Date.now()
  const decision = choreographer.observe({
    now,
    lastInteractionAt: pet.value.lastInteractionAt,
    state: state.value,
    mood: moodOf(pet.value, now, state.value),
    quiet: quiet.value,
    hidden: typeof document === 'undefined' ? false : document.hidden
  })
  restingBecauseIdle.value = decision.sleep
  if (decision.sleep && state.value !== 'sleeping' && !NO_INTERRUPT.includes(state.value)) {
    state.value = 'sleeping'
    appearance.setState('sleeping')
    publishDesktopState()
  }
  if (decision.line) showBubble(decision.line)
}

const handleVisibility = (): void => {
  if (document.hidden) {
    hiddenAt = Date.now()
    return
  }
  if (hiddenAt > 0 && Date.now() - hiddenAt > 30 * 60_000) {
    interact('visit', false)
    showBubble('你回来啦，我一直在这儿。')
  }
  hiddenAt = 0
}

onMounted(() => {
  runtime.start()
  window.addEventListener('keydown', handleKeydown)
  placement.mount()
  document.addEventListener('visibilitychange', handleVisibility)
  unsubscribeTray = desktop.onTrayAction(handleTrayAction)
  // 声线列表是异步就绪的（Chrome 首次返回空数组），补齐后工坊才有得选。
  unsubscribeVoices = voice.onVoicesChanged(() => {
    voiceOptions.value = voice.listVoices()
  })
  voiceOptions.value = voice.listVoices()
  void applySkin(skinId.value)
  // 模型回复是默认档：异步接上流式通道，接不上就先用本地话术兜底。
  void enableModelReplies()
  // 刷新后若记住的是「展开态 + 靠左位置」，watch 不会触发，这里补一次避让。
  if (expanded.value) ensurePanelVisible()
  interact('visit', false)
  publishDesktopState()
  idleTimer = setInterval(tickIdle, IDLE_TICK_MS)
})

onBeforeUnmount(() => {
  disposed = true
  wake.dispose()
  runtime.dispose()
  window.removeEventListener('keydown', handleKeydown)
  placement.dispose()
  document.removeEventListener('visibilitychange', handleVisibility)
  unsubscribeTray?.()
  unsubscribeTray = null
  unsubscribeVoices?.()
  unsubscribeVoices = null
  idleFallback.clear()
  choreographer.reset()
  queue.reset()
  if (bubbleTimer !== null) clearTimeout(bubbleTimer)
  if (idleTimer !== null) clearInterval(idleTimer)
  effectTimers.forEach(timer => clearTimeout(timer))
  effectTimers.clear()
  voice.dispose()
  conversation.dispose()
  appearance.dispose()
})
</script>

<style scoped>
.companion-root {
  position: fixed; right: 24px; bottom: 24px; z-index: 2100;
  display: flex; flex-direction: column; align-items: flex-end; gap: 8px;
}
.companion-avatar {
  position: relative;
  width: 64px; height: 64px; box-sizing: border-box;
  border-radius: 50%; overflow: hidden;
  background: var(--bg-card); border: 1px solid var(--border-color-base, rgba(128, 128, 128, 0.3));
  cursor: grab; touch-action: none; user-select: none;
  transition: width 180ms ease, height 180ms ease, box-shadow 180ms ease;
  animation: companion-bob 3.6s ease-in-out infinite;
}
.companion-root.is-expanded .companion-avatar { width: 76px; height: 76px; }
.companion-avatar :deep(.companion-brand-svg) { display: block; }
.companion-brand-svg image { pointer-events: none; }
.companion-root.is-dragging .companion-avatar { cursor: grabbing; animation: none; box-shadow: 0 10px 26px rgba(0, 0, 0, 0.16); }
.companion-root[data-state="error"] .companion-avatar,
.companion-root[data-state="alert"] .companion-avatar {
  box-shadow: 0 0 0 3px var(--accent-fade, rgba(76, 141, 255, 0.16));
  animation: companion-wiggle 620ms ease-in-out infinite;
}
.companion-root[data-state="sleeping"] .companion-avatar { animation-duration: 6s; }
.companion-root[data-state="happy"] .companion-avatar { animation-duration: 1.5s; }
.companion-root[data-speaking="1"] .companion-avatar {
  box-shadow: 0 0 0 2px var(--accent-fade, rgba(76, 141, 255, 0.2)), 0 0 24px var(--primary-color, #4c8dff);
  animation-duration: 1.1s;
}
.companion-root[data-listening="1"] .companion-avatar { animation-duration: 1.8s; }
.companion-zzz {
  position: absolute; top: 4px; right: 6px; font-size: 10px; letter-spacing: 1px;
  color: var(--text-muted, var(--text-secondary)); pointer-events: none;
}
.companion-fx {
  position: absolute; bottom: 30%; font-size: 13px; line-height: 1; pointer-events: none;
  color: var(--primary-color, #4c8dff);
  animation: companion-float 1.6s ease-out forwards;
}
.companion-panel {
  width: min(320px, calc(100vw - 48px)); box-sizing: border-box; padding: 10px;
  display: flex; flex-direction: column; gap: 9px;
  /* 预留角色 76px、气泡与间距；小窗口/被拖到屏幕上方时面板内部滚动，整体不越界。 */
  max-height: max(240px, calc(100vh - var(--companion-bottom, 24px) - 132px));
  overflow-y: auto; overscroll-behavior: contain;
  background: var(--bg-glass, var(--bg-card)); color: var(--text-primary);
  border: 1px solid var(--border-color-base, rgba(128, 128, 128, 0.3)); border-radius: 12px;
  box-shadow: 0 12px 36px rgba(0, 0, 0, 0.12);
  animation: companion-panel-in 220ms ease-out;
}
.companion-header { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.companion-name { font-size: 13px; font-weight: 500; margin-right: 8px; }
.companion-state { font-size: 11px; color: var(--text-muted, var(--text-secondary)); }
.companion-header button, .companion-settings-btn {
  font: inherit; font-size: 12px; padding: 3px 7px; cursor: pointer;
  color: var(--text-regular, var(--text-primary)); background: var(--bg-panel, var(--bg-card));
  border: 1px solid var(--border-color-base, rgba(128, 128, 128, 0.3)); border-radius: 6px;
}
.companion-root[data-motion="0"] .companion-avatar,
.companion-root[data-motion="0"] .companion-panel,
.companion-root[data-motion="0"] .companion-fx,
.companion-root[data-motion="0"] :deep(.companion-face-ring) { animation: none !important; transition: none; }
.companion-footer { display: flex; align-items: center; justify-content: flex-end; gap: 5px; flex-wrap: wrap; }
.companion-reset {
  align-self: flex-start; font: inherit; font-size: 11px; padding: 2px 0; cursor: pointer;
  color: var(--text-muted, var(--text-secondary)); background: none; border: none;
}
.companion-reset:hover { color: var(--primary-color, #4c8dff); }
/* 表情层的光晕由渲染器动态创建，需要 :deep 才能命中。 */
.companion-avatar :deep(.companion-face-ring) { transform-origin: 100px 100px; }
.companion-avatar :deep(svg[data-companion-listening="1"] .companion-face-ring) {
  animation: companion-ring 1.4s ease-out infinite;
}
.companion-avatar :deep(svg[data-companion-speaking="1"] .companion-face-ring) {
  animation: companion-ring 900ms ease-out infinite;
  opacity: 0.3;
}
@keyframes companion-bob {
  0%, 100% { transform: translateY(0); }
  50% { transform: translateY(-4px); }
}
@keyframes companion-wiggle {
  0%, 100% { transform: rotate(0); }
  25% { transform: rotate(-4deg); }
  75% { transform: rotate(4deg); }
}
@keyframes companion-ring {
  0% { opacity: 0.55; transform: scale(0.94); }
  100% { opacity: 0; transform: scale(1.12); }
}
@keyframes companion-float {
  0% { opacity: 0; transform: translateY(6px) scale(0.7); }
  25% { opacity: 1; }
  100% { opacity: 0; transform: translateY(-38px) scale(1.15); }
}
@keyframes companion-panel-in {
  from { opacity: 0; transform: translateY(8px) scale(0.98); }
  to { opacity: 1; transform: none; }
}
@media (prefers-reduced-motion: reduce) {
  .companion-avatar, .companion-panel, .companion-fx { animation: none; transition: none; }
  .companion-fx { display: none; }
  .companion-avatar :deep(svg[data-companion-listening="1"] .companion-face-ring),
  .companion-avatar :deep(svg[data-companion-speaking="1"] .companion-face-ring) { animation: none; opacity: 0.25; }
}
</style>

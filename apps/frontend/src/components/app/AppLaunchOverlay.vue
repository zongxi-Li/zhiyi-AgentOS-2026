<!--
  启动/过渡页：纯视觉入口，不参与鉴权。

  登录页由 /login 单一路由与守卫负责（账号保存在浏览器本机）；后端 N03 仍是
  本机单用户 LocalIdentity。这里刻意不做登录表单、不写 token、不请求后端健康
  接口、也不改变路由。它只负责在登录成功后盖住异步加载的应用壳，提供品牌感
  与「进入工作台」的可控入口：到时自动收起、可点击/按 Esc 立即跳过、每个
  浏览器会话只出现一次。

  视觉：品牌标坐在「执行图」舞台中央——外环自绘一周，六个节点依次点亮并由
  细边相连，对应多 Agent 在同一张图上就位。进度条是到时自动进入的倒计时，
  不是伪造的加载百分比。
-->
<template>
  <Teleport to="body">
    <Transition name="launch-overlay-fade">
      <div
        v-if="visible"
        class="launch-overlay"
        data-testid="app-launch-overlay"
        role="status"
        aria-live="polite"
        aria-label="知弈 AgentOS 启动页"
        :style="{ '--launch-duration': `${durationMs}ms` }"
      >
        <div class="launch-backdrop" aria-hidden="true">
          <i class="launch-backdrop__grid" />
          <i class="launch-backdrop__blob launch-backdrop__blob--a" />
          <i class="launch-backdrop__blob launch-backdrop__blob--b" />
          <i class="launch-backdrop__vignette" />
        </div>

        <section class="launch-card">
          <span class="launch-card__sheen" aria-hidden="true" />

          <header class="launch-stage" aria-hidden="true">
            <svg class="launch-stage__orbit" viewBox="0 0 132 132" fill="none">
              <circle class="launch-stage__track" cx="66" cy="66" r="60" />
              <circle class="launch-stage__arc" cx="66" cy="66" r="60" />
              <line
                v-for="(node, index) in orbitNodes"
                :key="`edge-${index}`"
                class="launch-stage__edge"
                :x1="node.x"
                :y1="node.y"
                :x2="orbitNodes[(index + 1) % orbitNodes.length].x"
                :y2="orbitNodes[(index + 1) % orbitNodes.length].y"
                :style="{ '--i': index }"
              />
              <circle
                v-for="(node, index) in orbitNodes"
                :key="`node-${index}`"
                class="launch-stage__node"
                :cx="node.x"
                :cy="node.y"
                r="3.2"
                :style="{ '--i': index }"
              />
            </svg>
            <div class="launch-stage__mark">
              <span class="launch-stage__mark-scale" :style="{ transform: `scale(${markScale})` }">
                <img :src="activePack.main" alt="" />
              </span>
            </div>
          </header>

          <p class="launch-card__eyebrow">ZHIYI · LOCAL WORKSPACE</p>
          <h1 class="launch-card__title">知弈 AgentOS</h1>
          <p class="launch-card__subtitle">本机工作空间 · 身份已验证</p>

          <div class="launch-card__chips" aria-hidden="true">
            <span v-for="(chip, index) in chips" :key="chip" :style="{ '--i': index }">
              <i />{{ chip }}
            </span>
          </div>

          <div class="launch-progress" aria-hidden="true"><i /></div>
          <p class="launch-card__status">正在准备界面，马上就好…</p>

          <button
            type="button"
            class="launch-enter"
            data-testid="app-launch-enter"
            @click="dismiss"
          >
            <span>进入工作台</span>
            <svg viewBox="0 0 16 16" fill="none" aria-hidden="true">
              <path d="M3.5 8h9M8.5 4l4 4-4 4" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" />
            </svg>
          </button>
          <p class="launch-card__hint">按 Esc 跳过 · 稍后自动进入</p>
        </section>
      </div>
    </Transition>
  </Teleport>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useBrand } from '@/features/brand/useBrand'

/** 每个浏览器会话只显示一次；`?splash=1` 可强制重现，便于验收与演示。 */
const SESSION_KEY = 'kinlin.launchOverlay.v1'
const DEFAULT_MS = 2600
const REDUCED_MS = 700

const visible = ref(false)
const durationMs = ref(DEFAULT_MS)
let timer: number | null = null

const { activePack, activeBrandId } = useBrand()

const chips = ['本机身份', '执行闭环', '虚拟伙伴']

/**
 * 三套标的的画布留白与宽高比差异很大：花环是 1024² 且四周留白约 20%，
 * 弈章是 364×560 竖版，焰标是 100² 方标。舞台用固定方框 + object-fit: contain
 * 兜住宽高比，这里只补偿「画布内留白」造成的视觉偏小，让三套标的的可见大小
 * 接近一致。
 *
 * 花环取 1.28 而非更大：它本身就是环形，套在轨道环里两个同心圆需要明显的大小
 * 差才分得开；再大右缘会贴到节点上。
 */
const MARK_SCALE: Record<string, number> = { wreath: 1.28, ember: 1, ink: 1 }
const markScale = computed(() => MARK_SCALE[activeBrandId.value] ?? 1)

/** 六个等分节点，-90° 起算让第一个节点落在正上方。 */
const orbitNodes = Array.from({ length: 6 }, (_, index) => {
  const angle = ((index * 60 - 90) * Math.PI) / 180
  return {
    x: Number((66 + 60 * Math.cos(angle)).toFixed(2)),
    y: Number((66 + 60 * Math.sin(angle)).toFixed(2))
  }
})

const prefersReducedMotion = (): boolean =>
  typeof window !== 'undefined' && typeof window.matchMedia === 'function'
    ? window.matchMedia('(prefers-reduced-motion: reduce)').matches
    : false

const forceShow = (): boolean => {
  try {
    return new URLSearchParams(window.location.search).get('splash') === '1'
  } catch {
    return false
  }
}

const alreadyShown = (): boolean => {
  try {
    return window.sessionStorage.getItem(SESSION_KEY) !== null
  } catch {
    return false
  }
}

const markShown = (): void => {
  try {
    window.sessionStorage.setItem(SESSION_KEY, '1')
  } catch {
    // 隐私模式或存储被禁用时不影响启动，只退化为每次都显示。
  }
}

const dismiss = (): void => {
  if (timer !== null) {
    window.clearTimeout(timer)
    timer = null
  }
  visible.value = false
  window.removeEventListener('keydown', onKeydown)
}

const onKeydown = (event: KeyboardEvent): void => {
  if (event.key === 'Escape') dismiss()
}

onMounted(() => {
  if (!forceShow() && alreadyShown()) return
  durationMs.value = prefersReducedMotion() ? REDUCED_MS : DEFAULT_MS
  visible.value = true
  markShown()
  window.addEventListener('keydown', onKeydown)
  timer = window.setTimeout(dismiss, durationMs.value)
})

onUnmounted(() => {
  if (timer !== null) {
    window.clearTimeout(timer)
    timer = null
  }
  window.removeEventListener('keydown', onKeydown)
})
</script>

<style scoped>
.launch-overlay {
  position: fixed;
  inset: 0;
  z-index: 4000;
  display: grid;
  place-items: center;
  padding: 24px;
  color: var(--text-primary);
  /* 接近全不透明：冷启动时背后的 Offline 提示/未加载完的界面不应透出来，
     否则启动页会像「盖在故障界面上的一层灰」，破坏独立入口的观感。 */
  background: color-mix(in srgb, var(--bg-app, #181818) 97%, transparent);
  backdrop-filter: blur(24px);
  -webkit-app-region: no-drag;
  overflow: hidden;
}

/* ── 背景层 ─────────────────────────────────────────────────────────── */

.launch-backdrop { position: absolute; inset: 0; pointer-events: none; }

/* 点阵网格：给纯色背景一点「图纸」质感，径向遮罩让它只在中心附近可见。 */
.launch-backdrop__grid {
  position: absolute;
  inset: -40px;
  background-image: radial-gradient(circle at center, color-mix(in srgb, var(--text-primary, #d4d4d4) 20%, transparent) 1px, transparent 1.3px);
  background-size: 24px 24px;
  mask-image: radial-gradient(ellipse 62% 58% at 50% 46%, #000 0%, transparent 78%);
  -webkit-mask-image: radial-gradient(ellipse 62% 58% at 50% 46%, #000 0%, transparent 78%);
  opacity: .6;
}

.launch-backdrop__blob {
  position: absolute;
  border-radius: 50%;
  filter: blur(90px);
  will-change: transform, opacity;
}
.launch-backdrop__blob--a {
  top: -12%;
  left: 50%;
  width: min(680px, 78vw);
  height: min(680px, 78vw);
  margin-left: calc(min(680px, 78vw) / -2);
  background: radial-gradient(circle, color-mix(in srgb, var(--accent-color, #4fc1ff) 22%, transparent), transparent 66%);
  animation: launch-drift-a 14s ease-in-out infinite;
}
.launch-backdrop__blob--b {
  bottom: -22%;
  left: 50%;
  width: min(560px, 70vw);
  height: min(560px, 70vw);
  margin-left: calc(min(560px, 70vw) / -2);
  background: radial-gradient(circle, color-mix(in srgb, var(--primary-color, #0e639c) 34%, transparent), transparent 68%);
  animation: launch-drift-b 17s ease-in-out infinite;
}

/* 暗角：把视线收向卡片，同时压掉背景层在四角露出的边界。 */
.launch-backdrop__vignette {
  position: absolute;
  inset: 0;
  background: radial-gradient(ellipse 78% 72% at 50% 48%, transparent 42%, color-mix(in srgb, var(--bg-app, #181818) 86%, transparent) 100%);
}

/* ── 卡片 ───────────────────────────────────────────────────────────── */

.launch-card {
  position: relative;
  display: grid;
  justify-items: center;
  width: min(452px, 100%);
  padding: 34px 40px 28px;
  border: 1px solid color-mix(in srgb, var(--border-light, #3c3c3c) 82%, transparent);
  border-radius: 22px;
  background:
    linear-gradient(180deg, color-mix(in srgb, var(--text-primary, #d4d4d4) 4%, transparent) 0%, transparent 34%),
    color-mix(in srgb, var(--bg-card, #252526) 92%, transparent);
  box-shadow:
    0 28px 80px rgba(0, 0, 0, .38),
    0 2px 0 0 color-mix(in srgb, var(--text-primary, #d4d4d4) 6%, transparent) inset;
  text-align: center;
  -webkit-app-region: no-drag;
}

/* 顶部一道高光：让卡片像一块有厚度的面板，而不是一张贴纸。 */
.launch-card__sheen {
  position: absolute;
  top: -1px;
  left: 14%;
  right: 14%;
  height: 1px;
  background: linear-gradient(90deg, transparent, color-mix(in srgb, var(--accent-color, #4fc1ff) 62%, transparent), transparent);
  pointer-events: none;
}

/* ── 舞台：品牌标 + 执行图外环 ──────────────────────────────────────── */

.launch-stage {
  position: relative;
  display: grid;
  place-items: center;
  width: 132px;
  height: 132px;
  margin-bottom: 20px;
}

.launch-stage__orbit {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  overflow: visible;
}

.launch-stage__track {
  stroke: color-mix(in srgb, var(--border-light, #3c3c3c) 70%, transparent);
  stroke-width: 1;
}

/* 外环自绘一周：dasharray 等于周长 2πr≈377，偏移从满到 0 即「画出来」。 */
.launch-stage__arc {
  stroke: var(--accent-color, #4fc1ff);
  stroke-width: 1.5;
  stroke-linecap: round;
  stroke-dasharray: 377;
  stroke-dashoffset: 377;
  opacity: .85;
  animation: launch-arc 1100ms cubic-bezier(.32, .72, .28, 1) 180ms forwards;
}

.launch-stage__edge {
  stroke: color-mix(in srgb, var(--accent-color, #4fc1ff) 30%, transparent);
  stroke-width: 1;
  opacity: 0;
  animation: launch-edge-in 420ms var(--ease-out) forwards;
  animation-delay: calc(var(--i) * 90ms + 620ms);
}

.launch-stage__node {
  fill: var(--bg-card, #252526);
  stroke: var(--accent-color, #4fc1ff);
  stroke-width: 1.4;
  opacity: 0;
  transform-box: fill-box;
  transform-origin: center;
  animation: launch-node-in 460ms var(--ease-spring) forwards, launch-node-pulse 2.4s ease-in-out infinite;
  animation-delay: calc(var(--i) * 90ms + 520ms), calc(var(--i) * 300ms + 1500ms);
}

.launch-stage__mark {
  position: relative;
  display: grid;
  place-items: center;
  width: 74px;
  height: 74px;
}

/* 舞台中心的一小片柔光：深色标的（花环、弈章白线版在暗底上）靠它托住对比度，
   否则深色描边会沉进卡片底色里。 */
.launch-stage__mark::before {
  content: '';
  position: absolute;
  inset: -14px;
  border-radius: 50%;
  background: radial-gradient(circle, color-mix(in srgb, var(--text-primary, #d4d4d4) 12%, transparent) 0%, transparent 68%);
  pointer-events: none;
}

/* 缩放必须放在独立 wrapper 上：img 自身带 animation-fill-mode: both 的入场
   动画，其终态 transform 会覆盖内联 transform，导致补偿留白的 scale 失效。

   img 用 absolute + inset:0 而非百分比宽高：wrapper 的 place-items:center 会把
   grid 隐式行变成 auto 尺寸，img 的 height:100% 随之失去确定值并回退到固有比例
   （竖版弈章会撑到 74×114 穿过轨道环），object-fit 也就没有机会生效。
   inset:0 给出确定的 74×74 盒，contain 才能把竖版/方版都正确居中留边。 */
.launch-stage__mark-scale {
  position: absolute;
  inset: 0;
}

.launch-stage__mark img {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: contain;
  filter: drop-shadow(0 6px 16px rgba(0, 0, 0, .42));
  animation: launch-mark-in 700ms cubic-bezier(.2, .8, .2, 1) 60ms both, launch-mark-breathe 3.6s ease-in-out 900ms infinite;
}

/* ── 文案 ───────────────────────────────────────────────────────────── */

.launch-card__eyebrow {
  margin: 0 0 12px;
  font-size: 11px;
  font-weight: 600;
  letter-spacing: .24em;
  color: var(--text-muted, #858585);
  animation: launch-rise 520ms var(--ease-out) 200ms both;
}

.launch-card__title {
  margin: 0 0 8px;
  font-size: 30px;
  font-weight: 600;
  letter-spacing: .045em;
  line-height: 1.2;
  color: var(--text-primary);
  animation: launch-rise 560ms var(--ease-out) 280ms both;
}

.launch-card__subtitle {
  margin: 0;
  font-size: 13px;
  color: var(--text-secondary, #a6a6a6);
  animation: launch-rise 560ms var(--ease-out) 350ms both;
}

.launch-card__chips {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
  margin: 22px 0 24px;
}

.launch-card__chips span {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 11px 4px 9px;
  border: 1px solid var(--border-light, #3c3c3c);
  border-radius: 999px;
  background: color-mix(in srgb, var(--bg-input, #1f1f1f) 60%, transparent);
  font-size: 11px;
  color: var(--text-secondary, #a6a6a6);
  animation: launch-rise 520ms var(--ease-out) both;
  animation-delay: calc(var(--i) * 70ms + 420ms);
}

/* 状态点：与舞台节点同色，暗示「已就位」。 */
.launch-card__chips i {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--accent-color, #4fc1ff);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent-color, #4fc1ff) 16%, transparent);
}

/* ── 进度 ───────────────────────────────────────────────────────────── */

.launch-progress {
  position: relative;
  width: 232px;
  max-width: 100%;
  height: 4px;
  overflow: hidden;
  border-radius: 999px;
  background: color-mix(in srgb, var(--border-light, #3c3c3c) 78%, transparent);
  animation: launch-rise 520ms var(--ease-out) 560ms both;
}

/* 进度条是「到时自动进入」的倒计时，不是加载百分比——所以不显示数字。 */
.launch-progress i {
  display: block;
  width: 100%;
  height: 100%;
  border-radius: inherit;
  background: linear-gradient(90deg, var(--primary-color, #0e639c), var(--accent-color, #4fc1ff));
  transform-origin: left center;
  animation: launch-progress var(--launch-duration, 2600ms) cubic-bezier(.4, 0, .2, 1) forwards;
}

.launch-card__status {
  margin: 12px 0 22px;
  font-size: 12px;
  color: var(--text-muted, #858585);
  animation: launch-rise 520ms var(--ease-out) 620ms both;
}

/* ── 按钮 ───────────────────────────────────────────────────────────── */

.launch-enter {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  min-width: 176px;
  padding: 11px 22px;
  overflow: hidden;
  border: 1px solid color-mix(in srgb, var(--accent-color, #4fc1ff) 46%, transparent);
  border-radius: 11px;
  background: linear-gradient(135deg, var(--primary-color, #0e639c), var(--primary-hover, #1177bb));
  box-shadow:
    0 8px 22px color-mix(in srgb, var(--primary-color, #0e639c) 34%, transparent),
    0 1px 0 0 color-mix(in srgb, #fff 18%, transparent) inset;
  color: #fff;
  font-size: 14px;
  font-weight: 500;
  cursor: pointer;
  transition: transform var(--dur-base, 180ms) var(--ease-out, ease), filter var(--dur-base, 180ms) ease, box-shadow var(--dur-base, 180ms) ease;
  -webkit-app-region: no-drag;
  animation: launch-rise 560ms var(--ease-out) 700ms both;
}

.launch-enter svg {
  width: 15px;
  height: 15px;
  transition: transform var(--dur-base, 180ms) var(--ease-out, ease);
}

.launch-enter:hover {
  filter: brightness(1.1);
  transform: translateY(-1px);
  box-shadow:
    0 12px 28px color-mix(in srgb, var(--primary-color, #0e639c) 42%, transparent),
    0 1px 0 0 color-mix(in srgb, #fff 22%, transparent) inset;
}
.launch-enter:hover svg { transform: translateX(3px); }
.launch-enter:active { transform: translateY(0); filter: brightness(.96); }
.launch-enter:focus-visible { outline: 2px solid var(--border-focus, rgba(79, 193, 255, .68)); outline-offset: 3px; }

.launch-card__hint {
  margin: 14px 0 0;
  /* 用 muted 而非 disabled：disabled 在卡片底色上对比度约 2.3:1，提示文字
     虽然要弱化，但「按 Esc 跳过」是可操作信息，必须读得出来。 */
  font-size: 11px;
  color: var(--text-muted, #858585);
  animation: launch-rise 520ms var(--ease-out) 780ms both;
}

/* ── 进出场 ─────────────────────────────────────────────────────────── */

.launch-overlay-fade-leave-active { transition: opacity 420ms var(--ease-in, ease); }
.launch-overlay-fade-leave-to { opacity: 0; }

.launch-card { animation: launch-card-in 620ms cubic-bezier(.2, .8, .2, 1) both; }

/* ── Keyframes ──────────────────────────────────────────────────────── */

@keyframes launch-card-in {
  from { opacity: 0; transform: translate3d(0, 14px, 0) scale(.985); }
  to { opacity: 1; transform: translate3d(0, 0, 0) scale(1); }
}

@keyframes launch-rise {
  from { opacity: 0; transform: translate3d(0, 10px, 0); }
  to { opacity: 1; transform: translate3d(0, 0, 0); }
}

@keyframes launch-arc {
  to { stroke-dashoffset: 0; }
}

@keyframes launch-edge-in {
  from { opacity: 0; }
  to { opacity: 1; }
}

@keyframes launch-node-in {
  from { opacity: 0; transform: scale(.2); }
  to { opacity: 1; transform: scale(1); }
}

@keyframes launch-node-pulse {
  0%, 100% { stroke-width: 1.4; }
  50% { stroke-width: 2.6; }
}

@keyframes launch-mark-in {
  from { opacity: 0; transform: scale(.82); }
  to { opacity: 1; transform: scale(1); }
}

@keyframes launch-mark-breathe {
  0%, 100% { opacity: .88; }
  50% { opacity: 1; }
}

@keyframes launch-progress {
  from { transform: scaleX(0); }
  to { transform: scaleX(1); }
}

@keyframes launch-drift-a {
  0%, 100% { transform: translate3d(0, 0, 0) scale(1); opacity: .7; }
  50% { transform: translate3d(3%, 4%, 0) scale(1.08); opacity: 1; }
}

@keyframes launch-drift-b {
  0%, 100% { transform: translate3d(0, 0, 0) scale(1.04); opacity: .65; }
  50% { transform: translate3d(-4%, -3%, 0) scale(.96); opacity: .95; }
}

/* ── 无障碍 ─────────────────────────────────────────────────────────── */

@media (prefers-reduced-motion: reduce) {
  .launch-backdrop__blob,
  .launch-card,
  .launch-card__eyebrow,
  .launch-card__title,
  .launch-card__subtitle,
  .launch-card__chips span,
  .launch-progress,
  .launch-card__status,
  .launch-enter,
  .launch-card__hint,
  .launch-stage__mark img,
  .launch-stage__arc,
  .launch-stage__edge,
  .launch-stage__node { animation: none; }

  .launch-stage__arc { stroke-dashoffset: 0; }
  .launch-stage__edge,
  .launch-stage__node { opacity: 1; }
  .launch-progress i { animation-duration: 1ms; }
  .launch-enter,
  .launch-enter svg { transition: none; }
  .launch-overlay-fade-leave-active { transition-duration: 1ms; }
}
</style>

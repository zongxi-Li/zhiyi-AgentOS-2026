import { onDeactivated, onMounted, onUnmounted, ref } from 'vue'

export function useHeroLogoMotion() {
  const heroLogoFieldRef = ref<HTMLElement | null>(null)
  const heroLogoTurbulenceRef = ref<SVGFETurbulenceElement | null>(null)
  const heroLogoDisplacementRef = ref<SVGFEDisplacementMapElement | null>(null)
  const heroLogoPressed = ref(false)

  type HeroLogoMotionState = {
    x: number
    y: number
    intensity: number
    targetX: number
    targetY: number
    targetIntensity: number
    pointerActive: boolean
    pressed: boolean
    frame: number | null
    reducedMotion: boolean
  }

  const heroLogoMotion: HeroLogoMotionState = {
    x: 0,
    y: 0,
    intensity: 0,
    targetX: 0,
    targetY: 0,
    targetIntensity: 0,
    pointerActive: false,
    pressed: false,
    frame: null,
    reducedMotion: false
  }

  const clampHeroLogo = (value: number) => Math.max(-1, Math.min(1, value))

  const scheduleHeroLogoMotion = () => {
    if (heroLogoMotion.reducedMotion || heroLogoMotion.frame !== null || typeof window.requestAnimationFrame !== 'function') return
    heroLogoMotion.frame = window.requestAnimationFrame(animateHeroLogoMotion)
  }

  const animateHeroLogoMotion = (timestamp: number) => {
    heroLogoMotion.frame = null
    const field = heroLogoFieldRef.value
    const logo = field?.querySelector<HTMLImageElement>('.hero-watermark')
    const turbulence = heroLogoTurbulenceRef.value
    const displacement = heroLogoDisplacementRef.value

    if (!field || !logo || !turbulence || !displacement || heroLogoMotion.reducedMotion) return

    const smoothing = heroLogoMotion.intensity > 0.02 ? 0.14 : 0.1
    heroLogoMotion.x += (heroLogoMotion.targetX - heroLogoMotion.x) * smoothing
    heroLogoMotion.y += (heroLogoMotion.targetY - heroLogoMotion.y) * smoothing
    heroLogoMotion.intensity += (heroLogoMotion.targetIntensity - heroLogoMotion.intensity) * smoothing

    const wave = Math.sin(timestamp / 780) * heroLogoMotion.intensity
    const intensity = heroLogoMotion.intensity
    const rotation = heroLogoMotion.x * 2.4 - heroLogoMotion.y * 1.1
    const skewX = heroLogoMotion.x * intensity * 2.2
    const skewY = heroLogoMotion.y * intensity * -1.4
    const scale = 1 + intensity * 0.035
    const displacementScale = 5 + intensity * 24 + wave * 2
    const frequencyX = 0.009 + intensity * 0.006 + wave * 0.0007
    const frequencyY = 0.014 + intensity * 0.007 - wave * 0.0007

    logo.style.transform = `translate3d(${(heroLogoMotion.x * intensity * 4).toFixed(2)}px, ${(heroLogoMotion.y * intensity * 3).toFixed(2)}px, 0) rotate(${rotation.toFixed(2)}deg) skew(${skewX.toFixed(2)}deg, ${skewY.toFixed(2)}deg) scale(${scale.toFixed(4)})`
    displacement.setAttribute('scale', displacementScale.toFixed(2))
    turbulence.setAttribute('baseFrequency', `${frequencyX.toFixed(4)} ${frequencyY.toFixed(4)}`)
    field.style.setProperty('--hero-logo-aura-opacity', (0.12 + intensity * 0.2).toFixed(3))
    field.style.setProperty('--hero-logo-aura-scale', (1 + intensity * 0.12).toFixed(3))

    const settled = Math.abs(heroLogoMotion.targetIntensity - intensity) < 0.006
      && Math.abs(heroLogoMotion.targetX - heroLogoMotion.x) < 0.006
      && Math.abs(heroLogoMotion.targetY - heroLogoMotion.y) < 0.006

    if (heroLogoMotion.pointerActive || heroLogoMotion.pressed || !settled) scheduleHeroLogoMotion()
  }

  const updateHeroLogoPointer = (event: PointerEvent) => {
    const field = heroLogoFieldRef.value
    if (!field || heroLogoMotion.reducedMotion) return

    const rect = field.getBoundingClientRect()
    const x = clampHeroLogo(((event.clientX - rect.left) / rect.width) * 2 - 1)
    const y = clampHeroLogo(((event.clientY - rect.top) / rect.height) * 2 - 1)
    const distance = Math.min(1, Math.hypot(x, y) * 0.72 + 0.08)

    heroLogoMotion.targetX = x
    heroLogoMotion.targetY = y
    heroLogoMotion.targetIntensity = Math.max(distance, heroLogoMotion.pressed ? 0.72 : 0)
    scheduleHeroLogoMotion()
  }

  const handleHeroLogoPointerMove = (event: PointerEvent) => {
    heroLogoMotion.pointerActive = true
    updateHeroLogoPointer(event)
  }

  const handleHeroLogoPointerLeave = () => {
    heroLogoMotion.pointerActive = false
    heroLogoMotion.pressed = false
    heroLogoPressed.value = false
    heroLogoMotion.targetX = 0
    heroLogoMotion.targetY = 0
    heroLogoMotion.targetIntensity = 0
    scheduleHeroLogoMotion()
  }

  const handleHeroLogoPointerDown = (event: PointerEvent) => {
    heroLogoMotion.pointerActive = true
    heroLogoMotion.pressed = true
    heroLogoPressed.value = true
    updateHeroLogoPointer(event)
    const field = event.currentTarget
    if (field instanceof HTMLElement && field.setPointerCapture) field.setPointerCapture(event.pointerId)
  }

  const handleHeroLogoPointerUp = () => {
    heroLogoMotion.pressed = false
    heroLogoPressed.value = false
    heroLogoMotion.targetIntensity = heroLogoMotion.pointerActive
      ? Math.min(heroLogoMotion.targetIntensity, 0.18)
      : 0
    scheduleHeroLogoMotion()
  }

  const stop = () => {
    if (heroLogoMotion.frame !== null) window.cancelAnimationFrame(heroLogoMotion.frame)
    heroLogoMotion.frame = null
  }
  onMounted(() => {
    heroLogoMotion.reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  })
  onDeactivated(stop)
  onUnmounted(stop)

  return {
    heroLogoFieldRef, heroLogoTurbulenceRef, heroLogoDisplacementRef, heroLogoPressed,
    handleHeroLogoPointerMove, handleHeroLogoPointerLeave, handleHeroLogoPointerDown, handleHeroLogoPointerUp
  }
}

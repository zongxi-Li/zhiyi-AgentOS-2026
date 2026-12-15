import { loadRouteLocation, type Router } from 'vue-router'

export const loadMissionWorkspace = () => import('@/views/MissionWorkspaceView.vue')

// Warm only the lazy component. Guards, data requests and mounting belong to
// the actual navigation, which also owns chunk-error recovery.
export function preloadRoute(router: Router, path: string) {
  const route = router.resolve(path)
  const redirect = route.matched[route.matched.length - 1]?.redirect
  const target = typeof redirect === 'string' ? router.resolve(redirect) : route
  return loadRouteLocation(target).catch(() => {})
}

// Keep Vite transforms off the launch path. Only fetch component code here,
// never resolve a Mission, open a document or start an event subscription.
export function scheduleDesktopPreload(router: Router) {
  if (!window.requestIdleCallback) return
  let disposed = false
  let idle: number | undefined
  const schedule = (load: () => void) => {
    if (!disposed) idle = window.requestIdleCallback(load)
  }
  void router.isReady().then(() => {
    schedule(async () => {
      await preloadRoute(router, router.currentRoute.value.path === '/chat' ? '/agentos/acg' : '/chat')
      if (router.currentRoute.value.name !== 'MissionWorkspace') {
        schedule(() => { void loadMissionWorkspace().catch(() => {}) })
      }
    })
  }).catch(() => {})
  return () => {
    disposed = true
    if (idle !== undefined) window.cancelIdleCallback(idle)
  }
}

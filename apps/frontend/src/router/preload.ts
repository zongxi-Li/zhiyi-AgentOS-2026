import { loadRouteLocation, type Router } from 'vue-router'

export const loadMissionWorkspace = () => import('@/views/MissionWorkspaceView.vue')

// Warm only the lazy component. Guards, data requests and mounting belong to
// the actual navigation, which also owns chunk-error recovery.
export function preloadRoute(router: Router, path: string) {
  const route = router.resolve(path)
  const redirect = route.matched[route.matched.length - 1]?.redirect
  const target = typeof redirect === 'string' ? router.resolve(redirect) : route
  void loadRouteLocation(target).catch(() => {})
}

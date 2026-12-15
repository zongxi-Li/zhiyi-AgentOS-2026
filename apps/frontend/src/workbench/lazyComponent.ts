import { defineAsyncComponent, h, type AsyncComponentLoader, type Component } from 'vue'

// Keep the wrapper stable across registry instances. A slow panel should only
// show a placeholder in its own slot, never suspend the entire workspace.
export function lazyWorkbenchComponent(name: string, loader: AsyncComponentLoader<Component>) {
  return Object.assign(defineAsyncComponent({
    loader,
    suspensible: false,
    loadingComponent: () => h('div', { role: 'status', class: 'workbench-panel-loading' }, '正在加载…')
  }), { name })
}

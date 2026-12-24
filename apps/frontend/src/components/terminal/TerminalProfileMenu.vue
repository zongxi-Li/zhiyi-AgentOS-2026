<!-- 终端「＋⌄」菜单：VS Code 式下拉（新建 / 拆分 / 配置文件 / 设置 / 任务） -->
<template>
  <div class="term-menu">
    <button
      type="button"
      class="term-menu__trigger"
      aria-label="新建终端"
      title="新建终端（当前 Shell）· Ctrl+Shift+`"
      :disabled="disabled"
      @click="emit('new')"
    >
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M12 5v14M5 12h14" /></svg>
    </button>
    <button
      ref="chevron"
      type="button"
      class="term-menu__chevron"
      :class="{ 'is-open': open }"
      aria-label="终端操作菜单"
      aria-haspopup="menu"
      :aria-expanded="open"
      title="选择 Shell、拆分终端、任务与设置"
      :disabled="disabled"
      @click="toggle"
    >
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6" /></svg>
    </button>

    <Teleport to="body">
      <div
        v-if="open"
        ref="panel"
        class="term-menu__panel"
        role="menu"
        aria-label="终端操作"
        :style="panelStyle"
        @keydown.esc="close"
      >
        <button type="button" role="menuitem" class="term-menu__item" @click="run('new')">
          <span>新建终端</span><kbd>Ctrl+Shift+`</kbd>
        </button>
        <button type="button" role="menuitem" class="term-menu__item" @click="run('split')">
          <span>拆分终端</span><kbd>Ctrl+Shift+5</kbd>
        </button>

        <div class="term-menu__rule" role="separator"></div>

        <div v-if="!profiles.length" class="term-menu__note">未检测到可用 Shell</div>
        <div v-for="profile in profiles" :key="profile.id" class="term-menu__profile">
          <button type="button" role="menuitem" class="term-menu__item term-menu__item--profile" @click="run('profile', profile.id)">
            <TerminalProfileIcon :profile-id="profile.id" :name="profile.name" />
            <span>{{ profile.name }}</span>
            <em v-if="profile.id === defaultProfileId">默认</em>
          </button>
          <button
            type="button"
            class="term-menu__split"
            :aria-label="`以 ${profile.name} 拆分终端`"
            :title="`以 ${profile.name} 拆分终端`"
            @click="run('split-profile', profile.id)"
          >
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <rect x="3" y="4" width="18" height="16" rx="2.5" /><path d="M12 4v16" />
            </svg>
          </button>
        </div>

        <div class="term-menu__rule" role="separator"></div>
        <button type="button" role="menuitem" class="term-menu__item" @click="run('default-profile')">
          <span>选择默认配置文件</span>
        </button>
        <button type="button" role="menuitem" class="term-menu__item" @click="run('settings')">
          <span>配置终端设置</span>
        </button>

        <div class="term-menu__rule" role="separator"></div>
        <button type="button" role="menuitem" class="term-menu__item" @click="run('run-task')">
          <span>运行任务…</span>
        </button>
        <button type="button" role="menuitem" class="term-menu__item" @click="run('configure-task')">
          <span>配置任务</span>
        </button>
      </div>
    </Teleport>
  </div>
</template>

<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref } from 'vue'
import type { TerminalProfile } from '@/platform/electron/bridge'
import TerminalProfileIcon from './TerminalProfileIcon.vue'

const props = defineProps<{
  profiles: TerminalProfile[]
  defaultProfileId: string
  disabled?: boolean
}>()

const emit = defineEmits<{
  new: []
  split: []
  'new-profile': [profileId: string]
  'split-profile': [profileId: string]
  'default-profile': []
  settings: []
  'run-task': []
  'configure-task': []
}>()

const open = ref(false)
const chevron = ref<HTMLElement | null>(null)
const panel = ref<HTMLElement | null>(null)
const panelStyle = ref<Record<string, string>>({})

function place() {
  const trigger = chevron.value
  if (!trigger) return
  const rect = trigger.getBoundingClientRect()
  const width = 248
  const estimatedHeight = 300
  const left = Math.max(8, Math.min(rect.right - width, window.innerWidth - width - 8))
  const top = rect.bottom + estimatedHeight > window.innerHeight - 8
    ? Math.max(8, rect.top - estimatedHeight - 6)
    : rect.bottom + 6
  panelStyle.value = { left: `${Math.round(left)}px`, top: `${Math.round(top)}px`, width: `${width}px` }
}

function onPointerDown(event: PointerEvent) {
  const target = event.target as Node | null
  if (panel.value?.contains(target) || chevron.value?.contains(target)) return
  close()
}

async function toggle() {
  if (open.value) { close(); return }
  open.value = true
  await nextTick()
  place()
  window.addEventListener('pointerdown', onPointerDown, true)
  window.addEventListener('resize', close)
  panel.value?.querySelector<HTMLElement>('[role="menuitem"]')?.focus()
}

function close() {
  if (!open.value) return
  open.value = false
  window.removeEventListener('pointerdown', onPointerDown, true)
  window.removeEventListener('resize', close)
}

function run(action: string, profileId?: string) {
  close()
  if (action === 'new') emit('new')
  else if (action === 'split') emit('split')
  else if (action === 'profile' && profileId) emit('new-profile', profileId)
  else if (action === 'split-profile' && profileId) emit('split-profile', profileId)
  else if (action === 'default-profile') emit('default-profile')
  else if (action === 'settings') emit('settings')
  else if (action === 'run-task') emit('run-task')
  else if (action === 'configure-task') emit('configure-task')
}

onBeforeUnmount(close)

defineExpose({ close })
</script>

<style scoped>
.term-menu { display: flex; align-items: center; gap: 0; flex: 0 0 auto; }
.term-menu__trigger,
.term-menu__chevron {
  display: grid;
  place-items: center;
  height: 22px;
  padding: 0;
  color: #878792;
  border: 0;
  background: transparent;
  cursor: pointer;
  transition: background-color 140ms ease, color 140ms ease;
}
.term-menu__trigger { width: 22px; border-radius: 5px 0 0 5px; }
.term-menu__chevron { width: 14px; border-radius: 0 5px 5px 0; margin-left: -2px; }
.term-menu__trigger svg { width: 12px; height: 12px; }
.term-menu__chevron svg { width: 9px; height: 9px; transition: transform 160ms var(--ease-out, ease); }
.term-menu__chevron.is-open svg { transform: rotate(180deg); }
.term-menu__trigger:hover:not(:disabled),
.term-menu__chevron:hover:not(:disabled),
.term-menu__chevron.is-open { background: rgba(255, 255, 255, .07); color: #e6e6eb; }
.term-menu__trigger:disabled,
.term-menu__chevron:disabled { opacity: .3; cursor: default; }
.term-menu__trigger:focus-visible,
.term-menu__chevron:focus-visible { outline: 2px solid color-mix(in srgb, #6ea8fe 55%, transparent); outline-offset: 1px; }

.term-menu__panel {
  position: fixed;
  z-index: 4000;
  display: flex;
  flex-direction: column;
  padding: 5px;
  color: #d7dae0;
  background: #202024;
  border: 1px solid rgba(255, 255, 255, .1);
  border-radius: 9px;
  box-shadow: 0 14px 32px rgba(0, 0, 0, .42);
  font-family: var(--font-sans, system-ui, sans-serif);
}
.term-menu__item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  min-height: 28px;
  padding: 4px 9px;
  color: inherit;
  font: inherit;
  font-size: 12px;
  text-align: left;
  border: 0;
  border-radius: 6px;
  background: transparent;
  cursor: pointer;
}
.term-menu__item:hover,
.term-menu__item:focus-visible { background: rgba(255, 255, 255, .08); outline: none; }
.term-menu__item kbd { color: #8b8b96; font: 10.5px var(--font-mono, Consolas, monospace); white-space: nowrap; }
.term-menu__item em { margin-left: 6px; padding: 0 5px; color: #8b8b96; font-size: 10px; font-style: normal; border: 1px solid rgba(255, 255, 255, .1); border-radius: 999px; }
.term-menu__profile { position: relative; display: flex; align-items: center; }
.term-menu__item--profile { flex: 1; min-width: 0; justify-content: flex-start; gap: 7px; }
.term-menu__item--profile span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.term-menu__item--profile em { margin-left: auto; }
.term-menu__split {
  display: grid;
  place-items: center;
  width: 22px;
  height: 22px;
  margin-right: 3px;
  color: #878792;
  border: 0;
  border-radius: 5px;
  background: transparent;
  cursor: pointer;
  opacity: 0;
  transition: opacity 140ms ease, background-color 140ms ease, color 140ms ease;
}
.term-menu__split svg { width: 12px; height: 12px; }
.term-menu__profile:hover .term-menu__split,
.term-menu__split:focus-visible { opacity: 1; }
.term-menu__split:hover { background: rgba(255, 255, 255, .1); color: #e6e6eb; }
.term-menu__rule { height: 1px; margin: 4px 3px; background: rgba(255, 255, 255, .08); }
.term-menu__note { padding: 6px 9px; color: #8b8b96; font-size: 11px; }
</style>

<!-- 终端对话框：设置 / 任务配置 / 运行任务选择 -->
<template>
  <Teleport to="body">
    <div v-if="mode" class="term-dialog__scrim" @pointerdown.self="emit('close')">
      <section class="term-dialog" role="dialog" aria-modal="true" :aria-label="title" @keydown.esc="emit('close')">
        <header class="term-dialog__head">
          <strong>{{ title }}</strong>
          <button type="button" aria-label="关闭" @click="emit('close')">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M18 6 6 18M6 6l12 12" /></svg>
          </button>
        </header>

        <!-- 设置 -->
        <div v-if="mode === 'settings'" class="term-dialog__body">
          <label class="term-dialog__field">
            <span>默认配置文件</span>
            <select v-model="settings.defaultProfileId">
              <option value="">自动（第一个可用 Shell）</option>
              <option v-for="profile in profiles" :key="profile.id" :value="profile.id">{{ profile.name }}</option>
            </select>
          </label>
          <label class="term-dialog__field">
            <span>字号</span>
            <input v-model.number="settings.fontSize" type="number" min="10" max="22" step="1" />
          </label>
          <label class="term-dialog__field">
            <span>回滚行数</span>
            <input v-model.number="settings.scrollback" type="number" min="500" max="50000" step="500" />
          </label>
          <label class="term-dialog__check">
            <input v-model="settings.cursorBlink" type="checkbox" />
            <span>光标闪烁</span>
          </label>
          <p class="term-dialog__hint">字号与回滚行数对新建的终端生效，已打开的会话保持当前设置。</p>
        </div>

        <!-- 任务配置 -->
        <div v-else-if="mode === 'tasks'" class="term-dialog__body">
          <div v-if="!drafts.length" class="term-dialog__empty">
            <BrandEmpty :size="44" compact title="还没有任务">
              新增一个，例如「启动前端」→ <code>npm run dev</code>。
            </BrandEmpty>
          </div>
          <div v-for="(task, index) in drafts" :key="task.id" class="term-dialog__task">
            <input v-model="task.label" type="text" placeholder="名称" aria-label="任务名称" />
            <input v-model="task.command" type="text" placeholder="命令，例如 npm run dev" aria-label="任务命令" />
            <select v-model="task.profileId" aria-label="任务 Shell">
              <option value="">默认 Shell</option>
              <option v-for="profile in profiles" :key="profile.id" :value="profile.id">{{ profile.name }}</option>
            </select>
            <button type="button" class="term-dialog__icon" :aria-label="`删除任务 ${task.label || index + 1}`" @click="drafts.splice(index, 1)">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                <path d="M4 7h16M9 7V5h6v2M6 7l1 12h10l1-12" />
              </svg>
            </button>
          </div>
          <button type="button" class="term-dialog__ghost" @click="addDraft">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M12 5v14M5 12h14" /></svg>
            新增任务
          </button>
        </div>

        <!-- 运行任务 -->
        <div v-else class="term-dialog__body">
          <div v-if="!tasks.length" class="term-dialog__empty">
            <BrandEmpty :size="44" compact text="还没有任务，先去「配置任务」添加一条。" />
          </div>
          <button v-for="task in tasks" :key="task.id" type="button" class="term-dialog__run" @click="emit('run-task', task)">
            <span>{{ task.label }}</span>
            <code>{{ task.command }}</code>
          </button>
        </div>

        <footer class="term-dialog__foot">
          <button v-if="mode === 'run-task'" type="button" class="term-dialog__ghost" @click="emit('configure-task')">配置任务</button>
          <span class="term-dialog__spacer"></span>
          <button type="button" class="term-dialog__ghost" @click="emit('close')">取消</button>
          <button v-if="mode !== 'run-task'" type="button" class="term-dialog__primary" @click="save">保存</button>
        </footer>
      </section>
    </div>
  </Teleport>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import BrandEmpty from '@/components/common/BrandEmpty.vue'
import type { TerminalProfile } from '@/platform/electron/bridge'
import {
  createTaskId, saveTerminalSettings, saveTerminalTasks,
  terminalSettings, terminalTasks, type TerminalTask
} from './terminalPrefs'

const props = defineProps<{
  mode: 'settings' | 'tasks' | 'run-task' | null
  profiles: TerminalProfile[]
}>()

const emit = defineEmits<{
  close: []
  'run-task': [task: TerminalTask]
  'configure-task': []
}>()

const tasks = terminalTasks
const settings = reactive({ ...terminalSettings.value })
const drafts = ref<TerminalTask[]>([])

const title = computed(() => (
  props.mode === 'settings' ? '终端设置' : props.mode === 'tasks' ? '配置任务' : '运行任务'
))

watch(() => props.mode, mode => {
  if (mode === 'settings') Object.assign(settings, terminalSettings.value)
  if (mode === 'tasks') drafts.value = terminalTasks.value.map(task => ({ ...task }))
}, { immediate: true })

function addDraft() {
  drafts.value.push({ id: createTaskId(), label: '', command: '' })
}

function save() {
  if (props.mode === 'settings') {
    saveTerminalSettings({ ...settings })
  } else if (props.mode === 'tasks') {
    saveTerminalTasks(drafts.value
      .filter(task => task.command.trim().length > 0)
      .map(task => ({ ...task, label: task.label.trim() || task.command.trim() })))
  }
  emit('close')
}
</script>

<style scoped>
.term-dialog__scrim {
  position: fixed;
  inset: 0;
  z-index: 5000;
  display: grid;
  place-items: center;
  padding: 16px;
  background: rgba(8, 8, 12, .55);
  backdrop-filter: blur(2px);
}
.term-dialog {
  width: min(520px, 100%);
  max-height: min(560px, calc(100vh - 32px));
  display: flex;
  flex-direction: column;
  color: #d7dae0;
  background: #1c1c21;
  border: 1px solid rgba(255, 255, 255, .1);
  border-radius: 12px;
  box-shadow: 0 24px 60px rgba(0, 0, 0, .5);
  font-family: var(--font-sans, system-ui, sans-serif);
}
.term-dialog__head { display: flex; align-items: center; justify-content: space-between; height: 38px; padding: 0 8px 0 14px; border-bottom: 1px solid rgba(255, 255, 255, .06); }
.term-dialog__head strong { font-size: 12.5px; font-weight: 500; }
.term-dialog__head button { display: grid; place-items: center; width: 24px; height: 24px; color: #878792; border: 0; border-radius: 6px; background: transparent; cursor: pointer; }
.term-dialog__head button:hover { background: rgba(255, 255, 255, .08); color: #e6e6eb; }
.term-dialog__head svg { width: 12px; height: 12px; }
.term-dialog__body { display: flex; flex-direction: column; gap: 10px; padding: 14px; overflow-y: auto; }
.term-dialog__field { display: flex; align-items: center; justify-content: space-between; gap: 12px; font-size: 12px; color: #b9b9c3; }
.term-dialog__field select,
.term-dialog__field input,
.term-dialog__task input,
.term-dialog__task select {
  height: 26px;
  min-width: 0;
  padding: 0 8px;
  color: #e2e2e8;
  background: #161619;
  border: 1px solid rgba(255, 255, 255, .1);
  border-radius: 6px;
  font: 12px var(--font-sans, system-ui, sans-serif);
  outline: none;
}
.term-dialog__field select:focus-visible,
.term-dialog__field input:focus-visible,
.term-dialog__task input:focus-visible,
.term-dialog__task select:focus-visible { border-color: color-mix(in srgb, #6ea8fe 60%, transparent); }
.term-dialog__field select,
.term-dialog__field input { width: 220px; }
.term-dialog__check { display: flex; align-items: center; gap: 8px; font-size: 12px; color: #b9b9c3; }
.term-dialog__hint { margin: 0; color: #777781; font-size: 11px; line-height: 1.6; }
.term-dialog__empty { padding: 18px 4px; color: #8b8b96; font-size: 12px; text-align: center; }
.term-dialog__empty code { color: #b9b9c3; font-family: var(--font-mono, Consolas, monospace); }
.term-dialog__task { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.4fr) minmax(0, .9fr) 26px; gap: 6px; align-items: center; }
.term-dialog__icon { display: grid; place-items: center; width: 26px; height: 26px; color: #878792; border: 0; border-radius: 6px; background: transparent; cursor: pointer; }
.term-dialog__icon:hover { background: rgba(224, 108, 117, .16); color: #f0a9a2; }
.term-dialog__icon svg { width: 13px; height: 13px; }
.term-dialog__run { display: flex; flex-direction: column; gap: 2px; padding: 7px 10px; color: inherit; text-align: left; border: 0; border-radius: 7px; background: transparent; cursor: pointer; }
.term-dialog__run:hover { background: rgba(255, 255, 255, .07); }
.term-dialog__run span { font-size: 12px; }
.term-dialog__run code { color: #8b8b96; font: 11px var(--font-mono, Consolas, monospace); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.term-dialog__foot { display: flex; align-items: center; gap: 8px; padding: 10px 14px; border-top: 1px solid rgba(255, 255, 255, .06); }
.term-dialog__spacer { flex: 1; }
.term-dialog__ghost,
.term-dialog__primary { display: inline-flex; align-items: center; gap: 5px; height: 26px; padding: 0 12px; font: 12px var(--font-sans, system-ui, sans-serif); border-radius: 6px; cursor: pointer; }
.term-dialog__ghost { color: #b9b9c3; border: 1px solid rgba(255, 255, 255, .1); background: transparent; }
.term-dialog__ghost:hover { background: rgba(255, 255, 255, .06); }
.term-dialog__ghost svg { width: 11px; height: 11px; }
.term-dialog__primary { color: #161619; border: 0; background: #d7dae0; }
.term-dialog__primary:hover { background: #f0f0f4; }
.term-dialog__ghost:focus-visible,
.term-dialog__primary:focus-visible,
.term-dialog__run:focus-visible { outline: 2px solid color-mix(in srgb, #6ea8fe 55%, transparent); outline-offset: 1px; }
</style>

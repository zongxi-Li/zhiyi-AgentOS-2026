<!-- Shell 小图标：按 profile 的 id / 名称关键词匹配一套单色线性标，跟终端配色配套 -->
<template>
  <svg class="term-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
    <!-- PowerShell：圆角块 + 提示符 -->
    <template v-if="kind === 'powershell'">
      <rect x="2.5" y="4.5" width="19" height="15" rx="4" />
      <path d="m7 10 2.6 2.4L7 14.8" />
      <path d="M12.4 15h4.2" />
    </template>
    <!-- 命令提示符：直角窗口 + 行列 -->
    <template v-else-if="kind === 'cmd'">
      <rect x="2.5" y="4.5" width="19" height="15" rx="1.6" />
      <path d="M7 10h2.2M7 13.4h2.2M11.8 10h5.4M11.8 13.4h5.4" />
    </template>
    <!-- Git Bash：菱形 + 分支节点 -->
    <template v-else-if="kind === 'git'">
      <path d="M12 2.8 21.2 12 12 21.2 2.8 12z" />
      <path d="M9.4 14.6v-4.2" />
      <circle cx="9.4" cy="9.2" r="1.3" />
      <circle cx="14.6" cy="14.8" r="1.3" />
      <path d="M9.4 12.2c2.2 0 3.4.9 4.2 2.2" />
    </template>
    <!-- WSL / Linux：圆环 + 三道弧 -->
    <template v-else-if="kind === 'linux'">
      <circle cx="12" cy="12" r="9" />
      <path d="M7.6 9.6c1.4-1.5 2.8-2.2 4.4-2.2s3 .7 4.4 2.2" />
      <path d="M8.4 13.2h7.2" />
      <path d="M9.6 16.4h4.8" />
    </template>
    <!-- Node / JavaScript：六边形 -->
    <template v-else-if="kind === 'node'">
      <path d="M12 2.9 20 7.4v9.2l-8 4.5-8-4.5V7.4z" />
      <path d="M9.8 14.6v-5l4.4 5v-5" />
    </template>
    <!-- Python：两条交叠的蛇形 -->
    <template v-else-if="kind === 'python'">
      <path d="M12 3.2c-3 0-4.6 1-4.6 3v2.2h4.8v1.2H6.2c-1.9 0-3.2 1.4-3.2 3.6s1.3 3.6 3.2 3.6h2.4v-2.4c0-1.6 1.2-2.8 2.8-2.8h4.2c1.4 0 2.4-1 2.4-2.4V6.2c0-2-1.6-3-4.6-3z" />
      <path d="M12 20.8c3 0 4.6-1 4.6-3v-2.2h-4.8v-1.2h6c1.9 0 3.2-1.4 3.2-3.6" />
    </template>
    <!-- 兜底：通用终端 -->
    <template v-else>
      <rect x="2.5" y="4.5" width="19" height="15" rx="3" />
      <path d="m7 10 2.6 2.4L7 14.8" />
      <path d="M12.4 15h4.2" />
    </template>
  </svg>
</template>

<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{ profileId?: string; name?: string }>()

const kind = computed(() => {
  const text = `${props.profileId || ''} ${props.name || ''}`.toLowerCase()
  if (/pwsh|powershell/.test(text)) return 'powershell'
  if (/git|bash|mingw|msys/.test(text)) return 'git'
  if (/cmd|command\s*prompt/.test(text)) return 'cmd'
  if (/wsl|ubuntu|debian|linux|fedora/.test(text)) return 'linux'
  if (/node|javascript|\bjs\b/.test(text)) return 'node'
  if (/python|py/.test(text)) return 'python'
  return 'generic'
})
</script>

<style scoped>
.term-icon { width: 13px; height: 13px; flex: 0 0 auto; color: currentColor; opacity: .85; }
</style>

<template>
  <svg
    class="ctx-icon"
    :width="size"
    :height="size"
    viewBox="0 0 16 16"
    fill="none"
    stroke="currentColor"
    :stroke-width="strokeWidth"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
    focusable="false"
  >
    <template v-if="name === 'terminal'">
      <rect x="1.9" y="2.7" width="12.2" height="10.6" rx="2.2" />
      <path d="M4.6 6.1 6.9 8l-2.3 1.9" />
      <path d="M8.4 10.1h3" />
    </template>
    <template v-else-if="name === 'file'">
      <path d="M4.1 2.2h4.9l3.5 3.4v7.2a1 1 0 0 1-1 1H4.1a1 1 0 0 1-1-1V3.2a1 1 0 0 1 1-1Z" />
      <path d="M8.9 2.3v3.4h3.5" />
      <path d="M5.6 9.5h4.8" />
    </template>
    <template v-else-if="name === 'code'">
      <path d="M5.4 5.2 2.8 8l2.6 2.8" />
      <path d="M10.6 5.2 13.2 8l-2.6 2.8" />
      <path d="M9.1 3.8 6.9 12.2" />
    </template>
    <template v-else-if="name === 'brain'">
      <circle cx="8" cy="8.5" r="5.1" />
      <path d="M8 3.4v4.8" />
    </template>
    <template v-else-if="name === 'image'">
      <rect x="2" y="3" width="12" height="10" rx="2.1" />
      <circle cx="5.7" cy="6.4" r="1.05" />
      <path d="M2.7 11.5 5.9 8.6l2.1 1.9 1.9-1.7 3.3 2.9" />
    </template>
    <template v-else-if="name === 'chat'">
      <path d="M3 3.5h10a1 1 0 0 1 1 1v5.8a1 1 0 0 1-1 1H7.3l-2.7 2.4v-2.4H3a1 1 0 0 1-1-1V4.5a1 1 0 0 1 1-1Z" />
    </template>
    <template v-else-if="name === 'archive'">
      <rect x="2.2" y="2.8" width="11.6" height="3.2" rx="0.9" />
      <path d="M3.6 6v6.2a.9.9 0 0 0 .9.9h7a.9.9 0 0 0 .9-.9V6" />
      <path d="M6.4 8.8h3.2" />
    </template>
    <template v-else-if="name === 'sliders'">
      <path d="M2.6 5.4h11" />
      <circle cx="6.1" cy="5.4" r="1.55" />
      <path d="M2.6 10.6h11" />
      <circle cx="9.9" cy="10.6" r="1.55" />
    </template>
    <template v-else-if="name === 'folder'">
      <path d="M2.2 4.4a1.1 1.1 0 0 1 1.1-1.1h2.6l1.4 1.6h5.4a1.1 1.1 0 0 1 1.1 1.1v6.3a1.1 1.1 0 0 1-1.1 1.1H3.3a1.1 1.1 0 0 1-1.1-1.1V4.4Z" />
    </template>
    <template v-else-if="name === 'list'">
      <circle cx="3.2" cy="4.4" r="0.95" fill="currentColor" stroke="none" />
      <circle cx="3.2" cy="8" r="0.95" fill="currentColor" stroke="none" />
      <circle cx="3.2" cy="11.6" r="0.95" fill="currentColor" stroke="none" />
      <path d="M5.7 4.4h7.7M5.7 8h7.7M5.7 11.6h7.7" />
    </template>
    <template v-else-if="name === 'info'">
      <circle cx="8" cy="8" r="5.4" />
      <path d="M8 7.3v3.3" />
      <circle cx="8" cy="5.1" r="0.75" fill="currentColor" stroke="none" />
    </template>
    <template v-else-if="name === 'braces'">
      <path d="M5.4 2.9c-1.2 0-1.6.6-1.6 1.6v1.6c0 .9-.5 1.4-1.4 1.9.9.5 1.4 1 1.4 1.9v1.6c0 1 .4 1.6 1.6 1.6" />
      <path d="M10.6 2.9c1.2 0 1.6.6 1.6 1.6v1.6c0 .9.5 1.4 1.4 1.9-.9.5-1.4 1-1.4 1.9v1.6c0 1-.4 1.6-1.6 1.6" />
    </template>
    <template v-else-if="name === 'chevron'">
      <path d="M6.1 3.7 10.4 8l-4.3 4.3" />
    </template>
    <template v-else-if="name === 'cpu'">
      <rect x="4.4" y="4.4" width="7.2" height="7.2" rx="1.3" />
      <path d="M6.6 2.2v2.2M9.4 2.2v2.2M6.6 11.6v2.2M9.4 11.6v2.2M2.2 6.6h2.2M2.2 9.4h2.2M11.6 6.6h2.2M11.6 9.4h2.2" />
    </template>
    <template v-else-if="name === 'activity'">
      <path d="M1.8 8.4h2.7l1.5-3.6 2.5 6.6 1.9-4.4 1.1 1.4h2.7" />
    </template>
    <template v-else-if="name === 'clock'">
      <circle cx="8" cy="8" r="5.4" />
      <path d="M8 4.9v3.3l2.2 1.3" />
    </template>
    <template v-else-if="name === 'gauge'">
      <path d="M2.9 11.2a5.3 5.3 0 0 1 10.2 0" />
      <path d="M8 11.2 10.3 7.9" />
      <circle cx="8" cy="11.2" r="0.8" fill="currentColor" stroke="none" />
    </template>
    <template v-else-if="name === 'network'">
      <circle cx="8" cy="3.4" r="1.7" />
      <circle cx="3.4" cy="12.2" r="1.7" />
      <circle cx="12.6" cy="12.2" r="1.7" />
      <path d="M7 5 4.3 10.6M9 5l2.7 5.6M5.1 12.2h5.8" />
    </template>
    <template v-else>
      <!-- dots: unattributed / other -->
      <circle cx="8" cy="3.3" r="1" fill="currentColor" stroke="none" />
      <circle cx="12.4" cy="6.4" r="1" fill="currentColor" stroke="none" />
      <circle cx="10.8" cy="11.5" r="1" fill="currentColor" stroke="none" />
      <circle cx="5.2" cy="11.5" r="1" fill="currentColor" stroke="none" />
      <circle cx="3.6" cy="6.4" r="1" fill="currentColor" stroke="none" />
    </template>
  </svg>
</template>

<script setup lang="ts">
withDefaults(defineProps<{ name: string; size?: number; strokeWidth?: number }>(), { size: 14, strokeWidth: 1.35 })
</script>

<style scoped>
.ctx-icon {
  flex: none;
  display: block;
}
</style>

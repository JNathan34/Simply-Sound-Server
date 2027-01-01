<template>
  <span
    v-if="activity"
    class="listening-status"
    :class="{ expanded }"
    :title="description"
  >
    <span v-if="activity.title" class="listening-meter" aria-hidden="true"
      ><i /><i /><i /><i
    /></span>
    <span v-else class="online-dot" aria-hidden="true" />
    <span :class="{ truncate: !expanded }">
      <span
        v-if="activity.title"
        :class="expanded ? 'block text-xs font-semibold text-muted' : 'sr-only'"
        >Listening now
      </span>
      {{ song }}
    </span>
  </span>
</template>
<script setup>
import { computed } from 'vue'
const props = defineProps({ activity: Object, expanded: Boolean })
const song = computed(() =>
  props.activity?.title
    ? [props.activity.title, props.activity.artist].filter(Boolean).join(' · ')
    : 'Online'
)
const description = computed(() =>
  props.activity?.title ? 'Listening to ' + song.value : 'Online'
)
</script>
<style scoped>
.listening-status {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  font-weight: 600;
  color: var(--c-accent);
  min-width: 0;
}
.expanded {
  font-size: 16px;
  overflow-wrap: anywhere;
  background: var(--sound-tint);
  padding: 12px 16px;
  gap: 12px;
  border-radius: 16px;
}
.online-dot {
  width: 8px;
  height: 8px;
  border-radius: 100%;
  background: currentColor;
  flex-shrink: 0;
}
.listening-meter {
  display: flex;
  align-items: center;
  gap: 2px;
  height: 14px;
  flex-shrink: 0;
}
.listening-meter i {
  width: 2px;
  background: currentColor;
  border-radius: 4px;
  height: 65%;
}
.listening-meter i:nth-child(2) {
  height: 100%;
  animation-delay: -0.4s;
}
.listening-meter i:nth-child(3) {
  height: 48%;
  animation-delay: -0.8s;
}
.listening-meter i:nth-child(4) {
  height: 82%;
  animation-delay: -0.2s;
}
@media (prefers-reduced-motion: no-preference) {
  .listening-meter i {
    animation: sound-wave 0.65s ease-in-out infinite alternate;
  }
}
@keyframes sound-wave {
  from {
    transform: scaleY(0.4);
  }
  to {
    transform: scaleY(1);
  }
}
</style>

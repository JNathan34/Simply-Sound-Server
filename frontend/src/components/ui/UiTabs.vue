<template>
  <div class="sound-tabs">
    <div
      ref="list"
      role="tablist"
      class="relative -mb-px flex gap-6 overflow-x-auto overflow-y-hidden pb-px [scrollbar-width:none] sm:gap-7"
    >
      <component
        :is="item.to ? RouterLink : 'button'"
        v-for="item in items"
        :key="item.id"
        :to="item.to || undefined"
        :type="item.to ? undefined : 'button'"
        role="tab"
        :aria-selected="item.id === modelValue"
        class="group relative flex shrink-0 items-center gap-2 pb-3 whitespace-nowrap transition-colors duration-(--dur-fast)"
        v-bind="item.attrs"
        @click="$emit('update:modelValue', item.id)"
      >
        <span
          class="eyebrow transition-colors duration-(--dur-fast)"
          :class="
            item.id === modelValue
              ? '!text-fg'
              : '!text-muted group-hover:!text-fg-3'
          "
          >{{ item.label }}</span
        >
        <UiBadge
          v-if="item.count !== undefined && item.count !== null"
          :tone="item.id === modelValue ? 'accent' : 'neutral'"
        >
          {{ item.count }}
        </UiBadge>
      </component>
    </div>
  </div>
</template>

<script setup>
import { nextTick, onMounted, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { useResizeObserver } from '@vueuse/core'
import UiBadge from './UiBadge.vue'

const props = defineProps({
  items: { type: Array, required: true },
  modelValue: { type: String, default: '' },
})
defineEmits(['update:modelValue'])

const list = ref(null)
function reveal() {
  const row = list.value
  const active = row?.querySelector('[aria-selected="true"]')
  if (!active) return
  const left = active.offsetLeft
  if (left < row.scrollLeft) row.scrollLeft = left
  else if (left + active.offsetWidth > row.scrollLeft + row.clientWidth)
    row.scrollLeft = left + active.offsetWidth - row.clientWidth
}
watch(
  () => [props.modelValue, props.items],
  () => nextTick(reveal),
  { deep: true }
)
useResizeObserver(list, reveal)
onMounted(reveal)
</script>

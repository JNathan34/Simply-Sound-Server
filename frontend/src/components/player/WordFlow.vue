<template>
  <span :aria-label="line.text"
    ><span
      v-for="(chunk, i) in chunks"
      :key="i"
      class="flow-chunk"
      :class="{
        sung: elapsed >= chunk.end,
        voiced: elapsed >= chunk.at && elapsed < chunk.end,
      }"
      :style="progress(chunk)"
      >{{ chunk.value }}</span
    ></span
  >
</template>

<script setup>
import { computed } from 'vue'
import { lyricChunks } from '/src/lib/lrc'
const props = defineProps({
  line: { type: Object, required: true },
  nextTime: Number,
  clock: { type: Function, required: true },
})
const elapsed = computed(() => props.clock() - props.line.time)
const chunks = computed(() => lyricChunks(props.line, props.nextTime))
function progress(chunk) {
  if (elapsed.value < chunk.at || elapsed.value >= chunk.end) return
  const value = (elapsed.value - chunk.at) / (chunk.end - chunk.at)
  return {
    '--fill': `${value * 100}%`,
    '--glow': 0.28 + Math.min(1, value * 6, (1 - value) * 5) * 0.42,
  }
}
</script>

<style scoped>
.flow-chunk {
  color: rgb(255 255 255 / 48%);
}
.sung {
  color: white;
}
.voiced {
  color: transparent;
  background-image: linear-gradient(
    to right,
    white calc(var(--fill) - 0.28em),
    rgb(255 255 255 / 79%) calc(var(--fill) + 0.28em)
  );
  background-clip: text;
  -webkit-background-clip: text;
  text-shadow: 0 0 0.38em rgb(255 255 255 / var(--glow));
}
.voiced:dir(rtl) {
  background-image: linear-gradient(
    to left,
    white calc(var(--fill) - 0.28em),
    rgb(255 255 255 / 79%) calc(var(--fill) + 0.28em)
  );
}
</style>

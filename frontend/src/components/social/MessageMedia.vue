<template>
  <div ref="frame" class="media-frame">
    <video
      v-if="url && message.kind === 'video'"
      :src="url"
      controls
      playsinline
      preload="metadata"
      @error="fail"
    />
    <img
      v-else-if="url"
      :src="url"
      :alt="message.kind === 'gif' ? 'GIF' : 'Shared photo'"
      @error="fail"
    />
    <button
      v-else-if="failed"
      type="button"
      class="sound-btn soft"
      @click="show"
    >
      Retry attachment
    </button>
    <span
      v-else
      class="loader"
      role="status"
      aria-label="Loading attachment"
    ></span>
  </div>
</template>
<script setup>
import { ref, onMounted, onUnmounted } from 'vue'
import API from '/src/model/api'
const props = defineProps({ message: Object })
const frame = ref(null),
  url = ref(''),
  failed = ref(false)
let observer,
  active = true
function release() {
  if (url.value) URL.revokeObjectURL(url.value)
  url.value = ''
}
function fail() {
  release()
  failed.value = true
}
async function show() {
  failed.value = false
  try {
    const data = await API.socialMedia(props.message.id)
    if (active) url.value = URL.createObjectURL(data)
  } catch {
    if (active) fail()
  }
}
onMounted(() => {
  if (!window.IntersectionObserver) return show()
  observer = new IntersectionObserver(
    ([entry]) => {
      if (!entry.isIntersecting || !active) return
      observer.disconnect()
      show()
    },
    { rootMargin: '160px' }
  )
  observer.observe(frame.value)
})
onUnmounted(() => {
  active = false
  observer?.disconnect()
  release()
})
</script>
<style scoped>
.media-frame {
  display: grid;
  place-items: center;
  width: min(16rem, 54vw);
  min-height: 9rem;
  border-radius: 0.8rem;
  overflow: hidden;
  background: #0002;
}
.media-frame :is(video, img) {
  width: 100%;
  max-height: 20rem;
  object-fit: contain;
}
.loader {
  width: 22px;
  height: 22px;
  border: 2px solid #8885;
  border-top-color: currentColor;
  border-radius: 50%;
  animation: rotate 0.8s linear infinite;
}
@keyframes rotate {
  to {
    transform: rotate(1turn);
  }
}
</style>

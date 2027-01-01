<template>
  <video
    v-if="url && message.kind === 'video'"
    :src="url"
    controls
    playsinline
    preload="metadata"
    class="max-h-60 rounded-xl"
  />
  <img
    v-else-if="url"
    :src="url"
    :alt="message.kind === 'gif' ? 'GIF' : 'Shared photo'"
    class="max-h-60 rounded-xl"
  />
  <button
    v-else
    class="inline-flex items-center gap-2"
    :disabled="loading"
    @click="show"
  >
    <AppIcon name="image" :size="18" />{{
      loading ? 'Loading…' : 'View ' + message.kind
    }}
  </button>
</template>
<script setup>
import { ref, onUnmounted } from 'vue'
import AppIcon from '../ui/AppIcon.vue'
import API from '/src/model/api'
import { social } from '/src/model/social'
const props = defineProps({ message: Object })
const url = ref(''),
  loading = ref(false)
let active = true
async function show() {
  loading.value = true
  try {
    const data = await API.socialMedia(props.message.id)
    if (active) url.value = URL.createObjectURL(data)
  } catch (e) {
    social.fail(e)
  } finally {
    loading.value = false
  }
}
onUnmounted(() => {
  active = false
  if (url.value) URL.revokeObjectURL(url.value)
})
</script>

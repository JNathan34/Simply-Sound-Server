<template>
  <UiModal :open="open" :title="title" @close="$emit('close')">
    <label class="sound-input"
      ><AppIcon name="search" :size="19" /><input
        type="search"
        v-model="filter"
        placeholder="Search your library"
        aria-label="Search your library"
    /></label>
    <p v-if="loading" class="p-4 text-muted">Loading music…</p>
    <p v-else-if="!results.length" class="p-4 text-muted">
      {{ filter ? 'No matching songs.' : 'No songs in your library yet.' }}
    </p>
    <button
      v-for="[id, song] in results"
      :key="id"
      class="person-row"
      @click="$emit('choose', id)"
    >
      <CoverArt
        :src="song.hasCover ? song.cover : ''"
        :name="song.title"
        class="size-11"
      />
      <span class="min-w-0 flex-1"
        ><strong class="block truncate">{{ song.title }}</strong
        ><span class="block truncate text-sm text-muted">{{
          song.artist
        }}</span></span
      >
      <AppIcon name="plus" :size="18" />
    </button>
  </UiModal>
</template>
<script setup>
import { computed, ref, watch } from 'vue'
import UiModal from '../ui/UiModal.vue'
import CoverArt from '../ui/CoverArt.vue'
import AppIcon from '../ui/AppIcon.vue'
import { social } from '/src/model/social'
import { rooms } from '/src/model/rooms'
const props = defineProps({ open: Boolean, title: String })
defineEmits(['close', 'choose'])
const filter = ref(''),
  loading = ref(false)
watch(
  () => props.open,
  async (open) => {
    if (!open) return
    loading.value = true
    filter.value = ''
    try {
      await rooms.loadTracks()
    } catch (e) {
      social.fail(e)
    } finally {
      loading.value = false
    }
  }
)
const results = computed(() => {
  const query = filter.value.trim().toLowerCase()
  const found = []
  for (const item of rooms.tracks.value) {
    if ((item[1].title + ' ' + item[1].artist).toLowerCase().includes(query))
      found.push(item)
    if (found.length >= 40) break
  }
  return found
})
</script>

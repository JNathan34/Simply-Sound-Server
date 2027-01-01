<template>
  <UiModal :open="!!sharing" title="Send to a friend" @close="sharing = null">
    <div v-if="sharing" class="flex items-center gap-3 pb-4">
      <CoverArt
        :src="sharing.hasCover ? sharing.cover : ''"
        :name="sharing.title"
        class="size-14"
      />
      <div class="min-w-0">
        <strong class="block truncate">{{ sharing.title }}</strong
        ><small class="text-muted">{{ sharing.artist }}</small>
      </div>
    </div>
    <button
      v-for="p in friends"
      :key="p.id"
      class="person-row"
      :disabled="busy"
      @click="send(p)"
    >
      <Avatar :person="p" />
      <div class="min-w-0 flex-1">
        <strong class="block truncate">{{ p.name }}</strong
        ><small>@{{ p.handle }}</small>
      </div>
      <span class="soft-icon"><AppIcon name="send-chat" :size="18" /></span>
    </button>
    <RouterLink
      v-if="!friends.length"
      :to="{ name: 'Friends' }"
      @click="sharing = null"
      class="sound-btn soft"
      >Find friends</RouterLink
    >
  </UiModal>
</template>
<script setup>
import { ref } from 'vue'
import AppIcon from '../ui/AppIcon.vue'
import CoverArt from '../ui/CoverArt.vue'
import UiModal from '../ui/UiModal.vue'
import Avatar from './Avatar.vue'
import { useUi } from '/src/model/ui'
import { rooms } from '/src/model/rooms'
import { social } from '/src/model/social'
const { sharing, friends } = social
const busy = ref(false)
async function send(p) {
  const song = sharing.value
  busy.value = true
  try {
    await rooms.loadTracks()
    if (!rooms.ids.value.has(song.file)) await rooms.loadTracks(true)
    const track = rooms.ids.value.get(song.file)
    if (!track) {
      useUi().toast('This song is no longer in your library.')
      return
    }
    if (sharing.value !== song) return
    await social.change('send', p.id, { track })
    sharing.value = null
    useUi().toast('Sent to ' + p.name + '.')
  } catch (e) {
    social.fail(e)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="invitation">
    <span class="soft-icon"><AppIcon name="room" :size="23" /></span>
    <div class="min-w-0 flex-1">
      <strong class="block truncate">{{ invite.sender.name }}</strong
      ><span class="text-sm">Invited you to listen together</span>
    </div>
    <div class="flex gap-2">
      <button
        class="sound-btn quiet"
        :disabled="waiting"
        @click="answer(false)"
      >
        Decline
      </button>
      <button class="sound-btn" :disabled="waiting" @click="answer(true)">
        Join
      </button>
    </div>
  </div>
</template>
<script setup>
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import AppIcon from '../ui/AppIcon.vue'
import { social } from '/src/model/social'
import { rooms } from '/src/model/rooms'
import { useUi } from '/src/model/ui'
const props = defineProps({ invite: { type: Object, required: true } })
const router = useRouter(),
  waiting = ref(false)
async function answer(join) {
  waiting.value = true
  try {
    if (!join)
      await social.change('room_decline', 0, { roomId: props.invite.roomId })
    else if (rooms.session.value)
      useUi().toast('Leave your current room before joining another.')
    else if (await rooms.enter(props.invite)) router.push({ name: 'Rooms' })
  } catch (e) {
    social.fail(e)
    social.refresh()
  } finally {
    waiting.value = false
  }
}
</script>

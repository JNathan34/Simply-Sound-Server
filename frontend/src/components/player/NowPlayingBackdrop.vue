<template>
  <!-- The artwork, blown up and blurred. Clipped, or what sticks out lets
       the whole view scroll. -->
  <div
    class="pointer-events-none absolute inset-0 overflow-hidden"
    aria-hidden="true"
  >
    <div
      class="absolute inset-0 transition-colors duration-700"
      :style="{ backgroundColor: tint }"
    />
    <img
      v-if="track?.hasCover"
      :src="track.cover"
      alt=""
      class="absolute inset-0 size-full scale-125 object-cover opacity-55 blur-[90px] saturate-150"
    />
    <!-- A tiny, blurred sample from the visible player gives the lyrics
         their colour without opening a second stream. -->
    <canvas
      v-if="split && video"
      ref="wash"
      width="48"
      height="30"
      class="absolute inset-0 size-full scale-125 blur-[65px] saturate-125 transition-opacity duration-500"
      :class="videoReady ? 'opacity-100' : 'opacity-0'"
    />
    <div
      ref="root"
      class="absolute inset-y-0 left-0 overflow-hidden"
      :class="split ? ['lyrics-picture', { narrow }] : 'w-full'"
    >
      <img
        v-if="split && track?.hasCover"
        :src="track.cover"
        alt=""
        class="absolute inset-0 size-full object-cover"
      />
      <MusicVideo
        v-if="video"
        :ambient="split"
        :key="video"
        :src="video"
        :player="player"
        class="absolute max-w-none transition-opacity duration-(--dur-sheet) ease-out-soft"
        :class="[
          videoReady ? 'opacity-100' : 'opacity-0',
          placement ? '' : 'inset-0 object-cover',
        ]"
        :style="placementStyle"
        @frame="paint"
        @idle="videoReady = false"
        @ready="videoReady = true"
        @failed="onFailed"
      />
    </div>
    <div v-if="split" class="absolute inset-0 lyrics-shade" />
    <div
      v-else
      class="absolute inset-0 bg-linear-to-b from-black/25 via-black/45 to-black/80"
      :class="{ 'bg-black/45': videoReady }"
    />
    <Transition name="fade">
      <KaraokeSmoke v-if="karaoke" :palette="palette" :playing="playing" />
    </Transition>
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { useElementSize } from '@vueuse/core'
import KaraokeSmoke from './KaraokeSmoke.vue'
import MusicVideo from './MusicVideo.vue'
import { coverPicture } from '/src/lib/musicVideo'
import { hueFor } from '/src/lib/format'

const props = defineProps({
  track: { type: Object, default: null },
  palette: { type: Object, default: null },
  split: Boolean,
  narrow: Boolean,
  karaoke: { type: Boolean, default: false },
  playing: { type: Boolean, default: false },
  // The playing song's music video URL ('' for none), and the player it
  // follows (model/player.js).
  video: { type: String, default: '' },
  player: { type: Object, default: null },
  // Black bars burnt into the video's picture (GET /api/music-video).
  crop: { type: Object, default: null },
})
const emit = defineEmits(['video-failed'])

const videoReady = ref(false)
const wash = ref(null)
function paint(frame) {
  // Drawing is sufficient. Never read pixels from cross-origin streams.
  const canvas = wash.value
  if (canvas && frame.videoWidth && frame.readyState >= 2)
    canvas.getContext('2d')?.drawImage(frame, 0, 0, canvas.width, canvas.height)
}
const root = ref(null)
const { width: boxWidth, height: boxHeight } = useElementSize(root)
const placement = computed(() =>
  coverPicture(props.crop, boxWidth.value, boxHeight.value)
)
const placementStyle = computed(() => {
  const box = placement.value
  if (!box) return undefined
  return {
    left: `${box.left}px`,
    top: `${box.top}px`,
    width: `${box.width}px`,
    height: `${box.height}px`,
  }
})
watch(
  () => props.video,
  () => {
    videoReady.value = false
  }
)
function onFailed() {
  videoReady.value = false
  emit('video-failed')
}

const tint = computed(
  () =>
    props.palette?.background ||
    `oklch(0.3 0.06 ${hueFor(props.track?.album || props.track?.title)})`
)
</script>

<style scoped>
.lyrics-picture {
  width: 50%;
  mask-image: linear-gradient(
    to right,
    black 50%,
    rgb(0 0 0 / 90%) 60%,
    transparent 99%
  );
}
@media (min-width: 1280px) {
  .lyrics-picture.narrow {
    width: 39%;
  }
}
.lyrics-shade {
  background:
    linear-gradient(
      to bottom,
      #0009,
      #0001 17%,
      transparent 55%,
      #0002 68%,
      #000c
    ),
    linear-gradient(to right, #0001 24%, rgb(0 0 0 / 62%) 45%, rgb(0 0 0 / 48%));
}
</style>

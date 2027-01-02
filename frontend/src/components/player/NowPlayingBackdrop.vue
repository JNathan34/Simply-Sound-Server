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
    <div
      v-if="split && track?.hasCover"
      class="absolute inset-y-0 left-0 lyrics-picture"
      :class="{ narrow }"
    >
      <img :src="track.cover" alt="" class="size-full object-cover" />
    </div>
    <!-- One full-size stream. Only the area under the words is softened. -->
    <div ref="root" class="absolute inset-0 overflow-hidden">
      <MusicVideo
        v-if="video"
        :key="video"
        :src="video"
        :player="player"
        class="absolute max-w-none transition-opacity duration-(--dur-sheet) ease-out-soft"
        :class="[
          videoReady ? 'opacity-100' : 'opacity-0',
          placement ? '' : 'inset-0 object-cover',
        ]"
        :style="placementStyle"
        @idle="videoReady = false"
        @ready="videoReady = true"
        @failed="onFailed"
      />
    </div>
    <div
      v-if="split"
      class="absolute inset-0 lyrics-shade"
      :class="{ footage: videoReady, narrow }"
    />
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
const emit = defineEmits(['video-failed', 'video-ready'])

const videoReady = ref(false)
watch(videoReady, (value) => emit('video-ready', value), { flush: 'sync' })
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
.lyrics-shade.footage {
  background:
    linear-gradient(to bottom, #0008, transparent 21%, transparent 65%, #000c),
    linear-gradient(to right, #0001 12%, #0003 28%, #0009 45%, #0008);
}
.lyrics-shade.footage::before {
  content: '';
  position: absolute;
  inset: 0;
  backdrop-filter: blur(7px);
  mask-image: linear-gradient(to right, transparent 26%, black 49%);
}
@media (min-width: 1280px) {
  .lyrics-shade.footage.narrow::before {
    mask-image: linear-gradient(to right, transparent 16%, black 37%);
  }
}
</style>

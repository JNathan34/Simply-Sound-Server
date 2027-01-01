<template>
  <!-- Muted: the song keeps the sound (equalizer, normalization and
       lyrics all follow it); the picture is kept in step with it. -->
  <video
    ref="video"
    class="size-full"
    muted
    playsinline
    preload="none"
    disablepictureinpicture
    :aria-label="label || undefined"
    @loadedmetadata="sync(true)"
    @loadeddata="onFrameAvailable"
    @seeked="onSeeked"
    @playing="onFrameAvailable"
    @pause="stopFrames"
    @ended="onEnded"
    @error="fail"
  />
</template>

<script setup>
// A song's music video in Now playing (issue #680, lib/musicVideo.js).
import { onBeforeUnmount, onMounted, shallowRef, watch } from 'vue'
import { videoSyncAction } from '/src/lib/musicVideo'

const props = defineProps({
  src: { type: String, required: true },
  // The app's player (model/player.js): its time, state and speed.
  player: { type: Object, required: true },
  label: { type: String, default: '' },
  ambient: Boolean,
})
const emit = defineEmits(['ready', 'failed', 'idle', 'frame'])
const video = shallowRef(null)
let attached = false
let failed = false
let ready = false
let playRequest, idleTimer, frameTimer

function stopFrames() {
  clearTimeout(frameTimer)
  frameTimer = undefined
}

function onEnded() {
  playRequest = undefined
  stopFrames()
}

// The backdrop samples this same muted stream. No second player or fetch.
function sampleFrame() {
  const el = video.value
  if (!ready || !props.ambient || frameTimer != null) return
  if (el.readyState >= 2 && !el.seeking) emit('frame', el)
  if (props.player.isPlaying.value && !el.paused && !el.ended) {
    frameTimer = setTimeout(() => {
      frameTimer = undefined
      sampleFrame()
    }, 200)
  }
}

function onFrameAvailable() {
  const el = video.value
  if (!attached || el.readyState < 2 || el.seeking) return
  if (!ready) {
    ready = true
    emit('ready')
  }
  sampleFrame()
}

function onSeeked() {
  // A scrub may finish after the song has already paused at another point.
  // Also restart when seeking backwards from the end of a short video.
  if (attached && video.value.paused) sync()
  onFrameAvailable()
}

function release() {
  if (!attached) return
  attached = false
  ready = false
  playRequest = undefined
  clearTimeout(idleTimer)
  idleTimer = undefined
  stopFrames()
  const el = video.value
  el.pause()
  // pause() alone lets browsers keep buffering the file.
  el.removeAttribute('src')
  el.load()
}

function fail() {
  if (!attached) return
  failed = true
  release()
  emit('failed')
}

function sync(initial = false) {
  const el = video.value
  if (!el || !props.src || failed) return
  const player = props.player
  const playing = player.isPlaying.value && !player.isBuffering?.value
  if (!attached) {
    if (!playing) return
    el.muted = true
    el.src = props.src
    attached = true
  }
  if (playing) {
    clearTimeout(idleTimer)
    idleTimer = undefined
  } else if (idleTimer == null) {
    idleTimer = setTimeout(() => {
      release()
      emit('idle')
    }, 15000)
  }
  const rate = player.playbackRate?.value || 1
  if (el.playbackRate !== rate) el.playbackRate = rate
  const audioTime = player.lyricTime?.() ?? player.currentTime.value
  const action = videoSyncAction({
    audioTime,
    videoTime: el.currentTime,
    duration: el.duration,
    playing,
    videoPaused: el.paused,
  })
  const target = initial && audioTime < el.duration ? audioTime : action.seek
  if (
    el.readyState >= 1 &&
    !el.seeking &&
    target != null &&
    target !== el.currentTime
  ) {
    el.currentTime = target
  }
  if (!playing || action.pause) {
    playRequest = undefined
    stopFrames()
    if (!el.paused) el.pause()
  } else if (action.play && !playRequest && !el.ended) {
    // play() initiates loading with preload=none. Ignore any rejection
    // from an earlier play interrupted by pause(), load() or a new source.
    const request = el.play()
    playRequest = request
    request.catch(() => {
      if (playRequest === request) fail()
    })
  }
}

onMounted(() => sync())
watch(
  () => [
    props.player.currentTime.value,
    props.player.isPlaying.value,
    props.player.isBuffering?.value,
    props.player.playbackRate?.value,
  ],
  () => sync()
)
watch(
  () => props.src,
  () => {
    release()
    failed = false
    emit('idle')
    sync()
  }
)
watch(
  () => props.ambient,
  (enabled) => (enabled ? sampleFrame() : stopFrames())
)

onBeforeUnmount(release)
</script>

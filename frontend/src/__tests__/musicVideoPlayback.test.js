import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import {
  createRenderer,
  nextTick,
  ref,
  shallowReactive,
  ssrContextKey,
} from 'vue'
import MusicVideo from '../components/player/MusicVideo.vue'

// Run the component's lifecycle and watchers with a fake media element.
// No browser, network or media files are involved.
let app, props, player, el, emit, component
beforeEach(() => {
  vi.useFakeTimers()
  emit = vi.fn()
  player = {
    isPlaying: ref(false),
    isBuffering: ref(false),
    playbackRate: ref(1),
    currentTime: ref(8),
  }
  props = shallowReactive({ src: '/test/clip', player, ambient: true })
  el = {
    readyState: 0,
    currentTime: 0,
    paused: true,
    ended: false,
    play: vi.fn(() => {
      el.paused = false
      return Promise.resolve()
    }),
    pause: vi.fn(() => {
      el.paused = true
    }),
    removeAttribute: vi.fn((key) => {
      delete el[key]
    }),
    load: vi.fn(() => {
      el.readyState = 0
    }),
  }
  app = createRenderer({
    createComment: () => ({}),
    insert() {},
    remove() {},
  }).createApp({
    setup() {
      component = MusicVideo.setup(props, { expose() {}, emit })
      component.video.value = el
      return () => null
    },
  })
  app.provide(ssrContextKey, {})
  app.mount({})
})

afterEach(() => {
  app?.unmount()
  vi.useRealTimers()
})

async function start() {
  player.isPlaying.value = true
  await nextTick()
  el.duration = 90
  el.readyState = 1
  component.sync(true)
  el.readyState = 2
  component.onFrameAvailable()
}

it('waits for active playback, seeks at metadata, then follows the audio clock and rate', async () => {
  expect(el.src).toBeUndefined()
  expect(el.play).not.toHaveBeenCalled()
  player.lyricTime = () => player.currentTime.value + 0.125
  await start()
  expect(el.src).toBe(props.src)
  expect(el.muted).toBe(true)
  expect(el.currentTime).toBe(8.125)
  expect(emit).toHaveBeenCalledWith('ready')
  expect(emit).toHaveBeenCalledWith('frame', el)
  player.currentTime.value = 34
  player.playbackRate.value = 1.5
  await nextTick()
  expect(el.currentTime).toBe(34.125)
  expect(el.playbackRate).toBe(1.5)
  expect(el.play).toHaveBeenCalledTimes(1)
})

it('aligns the first frame and settles a paused scrub that overlaps an existing seek', async () => {
  player.currentTime.value = 0.25
  await start()
  expect(el.currentTime).toBe(0.25)
  el.seeking = true
  player.currentTime.value = 37
  player.isPlaying.value = false
  await nextTick()
  expect(el.currentTime).toBe(0.25)
  el.seeking = false
  component.onSeeked()
  expect(el.currentTime).toBe(37)
  expect(el.paused).toBe(true)
})

it('samples at most five times a second, stops on demand, and releases on unmount', async () => {
  await start()
  emit.mockClear()
  component.onFrameAvailable()
  vi.advanceTimersByTime(1000)
  expect(emit).toHaveBeenCalledTimes(5)
  props.ambient = false
  await nextTick()
  expect(vi.getTimerCount()).toBe(0)
  props.ambient = true
  await nextTick()
  expect(emit).toHaveBeenCalledTimes(6)
  app.unmount()
  app = null
  expect(el.paused).toBe(true)
  expect(el.src).toBeUndefined()
  expect(el.load).toHaveBeenCalledTimes(1)
  expect(vi.getTimerCount()).toBe(0)
})

it('freezes immediately, keeps short pauses cheap and detaches on long pauses', async () => {
  await start()
  player.isPlaying.value = false
  await nextTick()
  expect(el.paused).toBe(true)
  emit.mockClear()
  vi.advanceTimersByTime(10000)
  expect(emit).not.toHaveBeenCalled()
  player.isPlaying.value = true
  await nextTick()
  vi.advanceTimersByTime(6000)
  expect(el.paused).toBe(false)
  expect(el.load).not.toHaveBeenCalled()
  player.isBuffering.value = true
  await nextTick()
  expect(el.paused).toBe(true)
  vi.advanceTimersByTime(15000)
  expect(el.src).toBeUndefined()
  expect(el.load).toHaveBeenCalledTimes(1)
  expect(emit).toHaveBeenCalledWith('idle')
  expect(vi.getTimerCount()).toBe(0)
  player.isBuffering.value = false
  player.currentTime.value = 70
  await start()
  expect(el.currentTime).toBe(70)
  expect(el.paused).toBe(false)
})

it('holds the end of a short clip, then restarts on rewind', async () => {
  await start()
  player.currentTime.value = 98
  await nextTick()
  expect(el.currentTime).toBeCloseTo(89.95)
  expect(el.paused).toBe(true)
  el.ended = true
  component.onEnded()
  player.currentTime.value = 102
  await nextTick()
  expect(el.play).toHaveBeenCalledTimes(1)
  expect(vi.getTimerCount()).toBe(0)
  player.currentTime.value = 2
  await nextTick()
  expect(el.currentTime).toBe(2)
  el.ended = false
  component.onSeeked()
  expect(el.play).toHaveBeenCalledTimes(2)
})

it('ignores a cancelled play and never retries a broken clip on each time update', async () => {
  let reject
  el.play.mockImplementationOnce(
    () =>
      new Promise((_, fail) => {
        reject = fail
      })
  )
  await start()
  player.currentTime.value = 10
  await nextTick()
  expect(el.play).toHaveBeenCalledTimes(1)
  player.isPlaying.value = false
  await nextTick()
  reject(new Error('interrupted'))
  await nextTick()
  expect(emit).not.toHaveBeenCalledWith('failed')
  el.play.mockRejectedValueOnce(new Error('unsupported'))
  player.isPlaying.value = true
  await nextTick()
  player.currentTime.value = 12
  await nextTick()
  expect(emit).toHaveBeenCalledWith('failed')
  expect(el.src).toBeUndefined()
  expect(el.play).toHaveBeenCalledTimes(2)
  expect(vi.getTimerCount()).toBe(0)
  props.src = '/test/other'
  await nextTick()
  expect(el.src).toBe(props.src)
  expect(el.play).toHaveBeenCalledTimes(3)
})

import { computed, onScopeDispose, ref, shallowRef, watch } from 'vue'
import { useDocumentVisibility, useMediaQuery } from '@vueuse/core'
import API from './api'
import { indexVideos } from '../lib/videoFolder'
import { useMusicVideo, musicVideoCrop } from './musicVideo'

// Only user-supplied direct media, never a web page or an embed. Temporary
// query strings (e.g. expiring links) stay entirely in the current tab.
export function directVideoLink(value, remember = false) {
  if (typeof value !== 'string' || !value.trim() || value.length > 2048)
    return ''
  try {
    const raw = value.trim()
    if (
      !/^https:\/\/[^/@?#]+(?:\/|$)/i.test(raw) ||
      /[\s\\#\x00-\x1f\x7f]|%(?![\da-f]{2})/i.test(raw) ||
      (remember && raw.includes('?'))
    )
      return ''
    const url = new URL(raw)
    if (
      url.protocol !== 'https:' ||
      url.username ||
      url.password ||
      url.hash ||
      url.port === '0' ||
      url.href.length > 2048 ||
      /(^|\.)(youtube\.com|youtu\.be|youtube-nocookie\.com|vimeo\.com|spotify\.com|music\.apple\.com|dailymotion\.com|tiktok\.com)\.?$/i.test(
        url.hostname
      ) ||
      !/\.(mp4|m4v|webm|mov)$/i.test(url.pathname)
    )
      return ''
    return url.href
  } catch {
    return ''
  }
}

export function useLyricsVideo(track, { active, mobile, playVideos }) {
  const visibility = useDocumentVisibility()
  const reduceMotion = useMediaQuery('(prefers-reduced-motion: reduce)')
  const connection = globalThis.navigator?.connection
  const constrained = () =>
    !!connection?.saveData || connection?.type === 'cellular'
  const dataSaver = ref(constrained())
  function checkConnection() {
    dataSaver.value = constrained()
  }
  connection?.addEventListener?.('change', checkConnection)

  const file = computed(() => {
    const tr = track.value
    return active.value && !tr?.isPodcast && !tr?.stream ? tr?.file || '' : ''
  })
  const override = ref(null)
  const auto = computed(
    () =>
      playVideos.value &&
      !mobile.value &&
      !reduceMotion.value &&
      !dataSaver.value
  )
  const enabled = computed(() => override.value ?? auto.value)
  const visible = computed(() => !!file.value && visibility.value === 'visible')
  const dialog = ref(false)
  const ready = ref(false)
  const folder = shallowRef(null)
  const match = computed(() => file.value && folder.value?.match(track.value))
  const folderURL = ref('')
  const local = ref('')
  const saved = ref('')
  const pending = ref(false)
  const checked = ref(false)
  const failed = ref(false)
  const saving = ref(false)
  const saveError = ref(false)
  const visit = ref(0)
  let generation = 0

  function clearLocal() {
    if (local.value.startsWith('blob:')) URL.revokeObjectURL(local.value)
    local.value = ''
  }
  watch(
    file,
    () => {
      generation++
      // A quick close and reopen can resolve to the same filename before the
      // queued lookup runs. Recheck the choice even on that same song.
      visit.value++
      clearLocal()
      override.value = null
      saved.value = ''
      pending.value = checked.value = failed.value = false
      dialog.value = saving.value = saveError.value = false
    },
    { flush: 'sync' }
  )
  onScopeDispose(() => {
    generation++
    connection?.removeEventListener?.('change', checkConnection)
    clearLocal()
  })

  // A private link wins over the shared library video. Resolve that choice
  // before starting either player so the first frames only load once.
  watch(
    [file, visible, enabled, dialog, visit],
    async ([song, shown, on, open]) => {
      if (
        !shown ||
        (!on && !open) ||
        saving.value ||
        pending.value ||
        checked.value
      )
        return
      const id = ++generation
      pending.value = true
      try {
        const { data } = await API.getVideoLink(song)
        if (id === generation) saved.value = directVideoLink(data?.url, true)
      } catch {
        // An older server can still serve a video from the library.
      } finally {
        if (id === generation) {
          checked.value = true
          pending.value = false
        }
      }
    },
    { immediate: true }
  )

  const allowed = computed(
    () => visible.value && enabled.value && !failed.value
  )
  // Only the current song gets an object URL. Saved links and an explicit
  // one-off choice win over automatic matches.
  watch(
    () =>
      allowed.value &&
      checked.value &&
      !local.value &&
      !saved.value &&
      match.value,
    (clip, _, cleanup) => {
      if (!clip) return
      const url = URL.createObjectURL(clip)
      folderURL.value = url
      cleanup(() => {
        URL.revokeObjectURL(url)
        folderURL.value = ''
      })
    },
    { flush: 'sync' }
  )
  function selectFolder(files) {
    folder.value = files ? indexVideos(files) : null
    failed.value = false
    if (match.value && !local.value && !saved.value) chooseVideo(true)
  }
  const looking = ref(false)
  const library = useMusicVideo(
    track,
    () =>
      allowed.value &&
      checked.value &&
      !local.value &&
      !saved.value &&
      !match.value,
    looking
  )
  const src = computed(() =>
    allowed.value
      ? local.value || saved.value || folderURL.value || library.value
      : ''
  )
  watch(
    src,
    () => {
      ready.value = false
    },
    { flush: 'sync' }
  )
  const crop = computed(() =>
    src.value && src.value === library.value ? musicVideoCrop(file.value) : null
  )

  function chooseVideo(value) {
    failed.value = false
    override.value = value
    dialog.value = false
  }
  function openFile(video) {
    if (!video || !file.value) return
    clearLocal()
    local.value = URL.createObjectURL(video)
    chooseVideo(true)
  }
  async function setLink(value, remember) {
    if (!file.value || saving.value) return
    const link = directVideoLink(value, remember)
    if (!link && value !== '') return
    if (remember) {
      const id = ++generation
      saveError.value = false
      saving.value = true
      try {
        const { data } = await API.setVideoLink(file.value, link)
        if (id !== generation) return
        if (data?.url !== link) throw new Error()
        saved.value = link
      } catch {
        if (id === generation) saveError.value = true
        return
      } finally {
        if (id === generation) {
          saving.value = false
          pending.value = false
          checked.value = true
        }
      }
    }
    clearLocal()
    if (!remember) local.value = link
    chooseVideo(!!link)
  }

  return {
    file,
    src,
    crop,
    dialog,
    enabled,
    failed,
    saved,
    local,
    ready,
    folder,
    selectFolder,
    pending: computed(() => pending.value || (looking.value && !src.value)),
    saving,
    saveError,
    chooseVideo,
    openFile,
    setLink,
  }
}

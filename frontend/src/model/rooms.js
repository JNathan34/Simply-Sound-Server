import { computed, shallowRef, watch, ref } from 'vue'
import API from './api'
import {
  usePlayer,
  playRoomTrack,
  queueRoomTrack,
  setRoomRequest,
} from './player'
import { useUi } from './ui'
import { social } from './social'
import { normalizeTrack } from '/src/lib/library'
import { roomSnapshot } from '/src/lib/social'

const session = shallowRef(null),
  tracks = shallowRef(new Map()),
  busy = ref(false)
const warning = ref('')
const ids = computed(
  () => new Map([...tracks.value].map(([id, t]) => [t.file, id]))
)
let cursor = 0,
  loading,
  version = 0,
  timer,
  ack = 0,
  lastSync = 0
function loadTracks(force = false) {
  if (
    !social.account.value ||
    (!force && tracks.value.size && Date.now() - lastSync < 60000)
  )
    return
  if (loading) return loading
  const uid = social.account.value
  loading = API.socialTracks(cursor)
    .then((data) => {
      if (uid !== social.account.value) return
      const next = new Map(data.full ? [] : tracks.value)
      for (const key of data.deleted || []) next.delete(key)
      for (const row of data.tracks) next.set(row.id, normalizeTrack(row))
      tracks.value = next
      cursor = data.cursor
      lastSync = Date.now()
    })
    .finally(() => {
      loading = null
    })
  return loading
}
function reset() {
  version++
  clearTimeout(timer)
  setRoomRequest(null)
  session.value = null
  warning.value = ''
  ack = 0
}
watch(social.account, () => {
  reset()
  tracks.value = new Map()
  cursor = 0
  loading = null
  lastSync = 0
  busy.value = false
})
function queueForHost(player, track, playNow) {
  if (playNow || !player.currentTrack.value) playRoomTrack(track)
  else queueRoomTrack(track)
}

let requests = Promise.resolve()
function requestSongs(songs, playNow) {
  const key = version
  const state = session.value
  if (state.host) {
    for (const song of songs) {
      if (ids.value.has(song.file)) queueForHost(usePlayer(), song, playNow)
      else useUi().toast('Choose a song from the server library.')
    }
    return
  }
  requests = requests
    .then(async () => {
      for (const song of songs) {
        if (key !== version) return
        let id = ids.value.get(song.file)
        if (!id) {
          await loadTracks(true)
          if (key !== version) return
          id = ids.value.get(song.file)
        }
        if (!id) {
          useUi().toast('Choose a song from the server library.')
          continue
        }
        await API.social(playNow ? 'play_now' : 'add', {
          roomId: state.roomId,
          track: id,
        })
      }
    })
    .catch((e) => {
      if (key === version) social.fail(e)
    })
}
function apply(state) {
  const player = usePlayer()
  const prev = session.value
  const members = state.members.length ? state.members : prev?.members || []
  session.value = { ...state, members }
  warning.value = ''
  if (state.host) {
    const current = player.currentTrack.value
    if (current && !ids.value.has(current.file))
      warning.value =
        'Choose a song from your server library so everyone can hear it.'
    for (const item of state.pending) {
      if (item.id <= ack) continue
      const track = tracks.value.get(item.track)
      if (track) queueForHost(player, track, item.playNow)
      else useUi().toast('A requested song is unavailable in your library.')
      ack = item.id
    }
    return
  }
  const track = tracks.value.get(state.track)
  if (!track) {
    if (player.isPlaying.value) player.pause()
    if (state.track) warning.value = 'This song is unavailable in your library.'
    return
  }
  const changed = player.currentTrack.value?.file !== track.file
  if (changed) {
    if (!state.playing) {
      player.pause()
      return
    }
    player.resumeQueue([track], { at: state.position / 1000 })
  }
  if (
    !player.isBuffering.value &&
    player.duration.value > 0 &&
    Math.abs(player.currentTime.value - state.position / 1000) > 1.25
  )
    player.seek(state.position / 1000)
  if (!state.playing && player.isPlaying.value) player.pause()
  else if (
    state.playing &&
    !changed &&
    !player.isPlaying.value &&
    !player.isBuffering.value &&
    !player.playBlocked.value
  )
    player.play()
}
async function tick(key) {
  const state = session.value
  if (!state || key !== version) return
  const lastAck = ack
  try {
    const player = usePlayer()
    if (
      state.host &&
      player.currentTrack.value?.file &&
      !ids.value.has(player.currentTrack.value.file) &&
      Date.now() - lastSync > 15000
    )
      await loadTracks(true)
    if (key !== version) return
    const args = state.host ? { ...roomSnapshot(player, ids.value), ack } : {}
    const next = await API.social(state.host ? 'pulse' : 'poll', {
      roomId: state.roomId,
      roster: state.roster,
      ...args,
    })
    if (key !== version) return
    if (
      ((next.track && !tracks.value.has(next.track)) ||
        next.pending.some((p) => !tracks.value.has(p.track))) &&
      Date.now() - lastSync > 10000
    )
      await loadTracks(true)
    if (key === version) apply(next)
  } catch (e) {
    if (key !== version) return
    if ([403, 404].includes(e.response?.status)) {
      if (!state.host) usePlayer().pause()
      reset()
      useUi().toast('The listening room has closed.')
      social.refresh()
      return
    }
    warning.value = 'Reconnecting to the room…'
  } finally {
    // Only rush the next heartbeat when we consumed a new request. A failed
    // acknowledgement must still use the normal reconnect delay.
    if (key === version)
      timer = setTimeout(() => tick(key), ack > lastAck ? 0 : 1500)
  }
}
async function enter(invite = null) {
  if (busy.value || session.value) return false
  busy.value = true
  const key = ++version
  try {
    await loadTracks(true)
    if (key !== version) return false
    const state = invite
      ? await API.social('room_join', { roomId: invite.roomId })
      : await API.social('room_host', {
          ...roomSnapshot(usePlayer(), ids.value),
          supportsPlayNow: true,
        })
    if (key !== version) return false
    apply(state)
    setRoomRequest(requestSongs)
    timer = setTimeout(() => tick(key), 1500)
    social.refresh()
    return true
  } catch (e) {
    social.fail(e)
    social.refresh()
    return false
  } finally {
    busy.value = false
  }
}
async function leave() {
  const old = session.value
  if (!old || busy.value) return
  busy.value = true
  try {
    await API.social('leave', { roomId: old.roomId })
  } catch (e) {
    if (e.response?.status !== 404) {
      social.fail(e)
      return
    }
  } finally {
    busy.value = false
  }
  if (!old.host) usePlayer().pause()
  reset()
  social.refresh()
}
async function invite(peer) {
  const state = session.value
  if (!state?.host) return
  const action = state.invited.includes(peer) ? 'room_cancel' : 'room_invite'
  const res = await API.social(action, { roomId: state.roomId, peer })
  if (state.roomId === session.value?.roomId)
    session.value = { ...session.value, invited: res.invited }
}
export const rooms = {
  session,
  tracks,
  ids,
  enter,
  leave,
  invite,
  busy,
  warning,
  loadTracks,
}

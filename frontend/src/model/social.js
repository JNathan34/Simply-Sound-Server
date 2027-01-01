import { computed, ref, shallowRef, watch } from 'vue'
import API from './api'
import { useAuth } from './auth'
import { useUi } from './ui'
import { friendsFirst } from '/src/lib/social'

const people = shallowRef([]),
  invitations = shallowRef([]),
  profile = shallowRef(null)
const error = ref(''),
  loaded = ref(false),
  refreshing = ref(false)
const presence = shallowRef(new Map())
const profileActivity = shallowRef(null)
let visiting = null
function watchProfile(id, activity) {
  visiting = id ? { id } : null
  profileActivity.value =
    id && activity?.id === id && !document.hidden ? activity : null
}
const friends = computed(() =>
  friendsFirst(people.value, invitations.value, presence.value)
)
const requests = computed(() =>
  people.value.filter((p) => p.state === 'request')
)
const pending = computed(() =>
  people.value.filter((p) => p.state === 'pending')
)
const unread = computed(
  () =>
    people.value.reduce((n, p) => n + (p.unread || 0), 0) +
    requests.value.length +
    invitations.value.length
)
const account = computed(() => {
  const auth = useAuth()
  return !auth.mustSignIn.value && !auth.authDisabled.value
    ? auth.user.value?.id
    : null
})
let generation = 0,
  seq = 0
function fail(e) {
  const msg = {
    403: 'This action is no longer available.',
    404: 'That person or room is no longer available.',
    409: 'The room or queue is full.',
    413: 'This file is too large.',
    422: 'Check the file or message and try again.',
  }[e?.response?.status]
  useUi().toast(msg || 'Could not reach the server. Try again.', {
    kind: 'error',
  })
}
async function refresh(full = true) {
  if (!account.value) return
  const target = visiting
  const id = ++seq
  refreshing.value = true
  try {
    const [inbox, list] = await Promise.all([
      API.social('room_inbox', {
        foreground: !document.hidden,
        peer: target?.id || 0,
      }),
      full ? API.social('friends') : null,
    ])
    if (id !== seq) return
    const receipts = inbox.people
      .map((p) => p.delivery)
      .filter(Boolean)
      .slice(0, 100)
    // Only confirm previews that actually reached this signed-in client.
    if (receipts.length) API.social('delivered', { receipts }).catch(() => {})
    if (target && visiting === target) {
      profileActivity.value =
        !document.hidden && inbox.profileActivity?.id === target.id
          ? inbox.profileActivity
          : null
    }
    invitations.value = inbox.invitations
    presence.value = new Map(
      (document.hidden ? [] : inbox.presence || []).map((p) => [p.id, p])
    )
    if (list) people.value = list.people
    else {
      const alerts = new Map(inbox.people.map((p) => [p.id, p]))
      people.value = people.value.map((p) => ({
        ...p,
        unread: 0,
        ...alerts.get(p.id),
      }))
    }
    error.value = ''
    loaded.value = true
  } catch (e) {
    if (id === seq) {
      presence.value = new Map()
      profileActivity.value = null
      error.value = 'Could not refresh Friends. Check your connection.'
    }
  } finally {
    if (id === seq) refreshing.value = false
  }
}
async function change(action, peer, args = {}) {
  const user = account.value
  const result = await API.social(action, { peer, ...args })
  if (user !== account.value) return
  if (result.profile && !peer) profile.value = result.profile
  await refresh()
  return result
}
function start(router) {
  return watch(
    account,
    (uid, _, cleanup) => {
      const scope = ++generation
      seq++
      people.value = []
      presence.value = new Map()
      profileActivity.value = null
      invitations.value = []
      profile.value = null
      visiting = null
      loaded.value = false
      error.value = ''
      refreshing.value = false
      if (!uid) return
      API.social('profile')
        .then((r) => {
          if (scope === generation) profile.value = r.profile
        })
        .catch(() => {})
      let cycles = 0,
        run = 0,
        timer
      async function poll() {
        const current = ++run
        clearTimeout(timer)
        if (scope !== generation) return
        if (document.hidden) {
          presence.value = new Map()
          profileActivity.value = null
          return
        }
        const active = ['Friends', 'Rooms'].includes(
          router.currentRoute.value.name
        )
        if (!refreshing.value)
          await refresh(!loaded.value || active || cycles++ % 4 === 0)
        if (scope === generation && current === run && !document.hidden)
          timer = setTimeout(
            poll,
            active
              ? 5500
              : router.currentRoute.value.name === 'Home'
                ? 8000
                : 14000
          )
      }
      // Recalculate the cadence immediately when opening Friends from a slower page.
      const stopRoute = watch(() => router.currentRoute.value.name, poll, {
        immediate: true,
      })
      document.addEventListener('visibilitychange', poll)
      cleanup(() => {
        stopRoute()
        generation++
        seq++
        clearTimeout(timer)
        document.removeEventListener('visibilitychange', poll)
      })
    },
    { immediate: true }
  )
}
const sharing = shallowRef(null)
export function shareSongItem(song) {
  return {
    label: 'Send to a friend',
    icon: 'message',
    hidden: !account.value || !song.file || song.isPodcast || song.stream,
    action: () => {
      sharing.value = song
    },
  }
}
export const social = {
  account,
  watchProfile,
  profileActivity,
  profile,
  friends,
  people,
  requests,
  pending,
  invitations,
  unread,
  error,
  loaded,
  refresh,
  change,
  start,
  fail,
  sharing,
}

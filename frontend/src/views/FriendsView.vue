<template>
  <div
    class="social-page"
    :class="{ 'in-thread': person, 'with-player': player.currentTrack.value }"
  >
    <header class="section-lead">
      <h1>Friends</h1>
      <button
        v-if="account"
        class="round-action primary"
        aria-label="Add friend"
        title="Add friend"
        @click="adding = true"
      >
        <AppIcon name="add-person" :size="22" />
      </button>
    </header>
    <p v-if="!account">Sign in with an individual account to use Friends.</p>
    <template v-else>
      <div v-if="error" role="alert">
        {{ error }}
        <button @click="social.refresh()" class="text-accent">Retry</button>
      </div>
      <div class="friend-layout">
        <section class="friends-list">
          <button
            v-if="profile"
            class="person-row own-profile"
            @click="openProfile()"
          >
            <Avatar :person="profile" :size="48" /><span class="flex-1 min-w-0"
              ><strong class="block truncate">{{
                profile.name || profile.handle
              }}</strong
              ><small>View my profile</small></span
            ><AppIcon name="chevron-right" :size="17" />
          </button>
          <div v-if="!loaded && !error" class="p-4 text-muted">
            Loading friends…
          </div>
          <section v-for="group in groups" :key="group.name">
            <h2 class="social-label">
              {{ group.name }} <span>{{ group.items.length }}</span>
            </h2>
            <template v-for="p in group.items" :key="p.id">
              <RouterLink
                v-if="p.state === 'friend'"
                :to="{ name: 'Friends', params: { peer: p.id } }"
                class="person-row"
                :class="{ chosen: person?.id === p.id }"
              >
                <Avatar :person="p" />
                <span class="min-w-0 flex-1"
                  ><strong class="block truncate">{{ p.name }}</strong>
                  <ListeningStatus :activity="p.activity" />
                  <small
                    v-if="!p.activity || p.unread || hasInvite(p)"
                    :class="{ 'text-accent!': hasInvite(p) }"
                    >{{
                      hasInvite(p)
                        ? 'Room invitation'
                        : p.preview || '@' + p.handle
                    }}</small
                  ></span
                >
                <span v-if="p.unread" class="social-badge">{{ p.unread }}</span>
              </RouterLink>
              <div v-else class="person-row">
                <Avatar :person="p" :size="37" />
                <div class="min-w-0 flex-1">
                  <strong class="block truncate">{{ p.name }}</strong><small
                    >@{{ p.handle }}</small
                  >
                </div>
                <button
                  v-if="p.state === 'request'"
                  class="sound-btn soft"
                  @click="respond('accept', p)"
                >
                  Accept
                </button>
                <button
                  class="round-action"
                  :aria-label="
                    p.state === 'request' ? 'Decline request' : 'Cancel request'
                  "
                  @click="respond('remove', p)"
                >
                  <AppIcon name="x" :size="16" />
                </button>
              </div>
            </template>
          </section>
          <div
            v-if="loaded && !friends.length && !requests.length"
            class="grid gap-4 p-5 text-center lg:hidden"
          >
            <p class="text-muted text-sm">
              Find friends by username to chat and listen together.
            </p>
            <button
              class="sound-btn soft justify-self-center"
              @click="adding = true"
            >
              Find friends
            </button>
          </div>
        </section>
        <section class="friend-detail">
          <Conversation
            v-if="person"
            :key="person.id"
            :person="person"
            @profile="openProfile"
          />
          <div
            v-else
            class="grid h-full content-center gap-5 overflow-auto p-6"
          >
            <template v-if="invitations.length">
              <h2 class="text-xl font-bold">Room invitations</h2>
              <Invitation
                v-for="i in invitations"
                :key="i.eventId"
                :invite="i"
              />
            </template>
            <template v-else>
              <div class="people-art">
                <span><AppIcon name="message" :size="44" /></span
                ><span><AppIcon name="music" :size="38" /></span>
              </div>
              <div class="text-center">
                <h2 class="text-display text-2xl font-bold">
                  {{
                    friends.length
                      ? 'Your conversations'
                      : 'Music is better together'
                  }}
                </h2>
                <p class="mt-2 text-muted">
                  {{
                    friends.length
                      ? 'Choose a friend to chat or share a song.'
                      : 'Add a friend to share music and start listening rooms.'
                  }}
                </p>
              </div>
              <RouterLink
                v-if="friends.length"
                class="sound-btn soft justify-self-center"
                :to="{ name: 'Rooms' }"
                ><AppIcon name="room" :size="18" />Listening rooms</RouterLink
              >
              <button
                v-else
                class="sound-btn justify-self-center"
                @click="adding = true"
              >
                <AppIcon name="add-person" :size="18" />Add friend
              </button>
            </template>
          </div>
        </section>
      </div>
    </template>
    <UiModal :open="adding" title="Add friend" @close="adding = false">
      <label class="sound-input"
        ><AppIcon name="search" :size="20" /><input
          :value="query"
          @input="query = usernameInput($event.target)"
          type="search"
          maxlength="33"
          autocomplete="off"
          placeholder="Search by username"
          aria-label="Find by username"
      /></label>
      <p v-if="searching" class="p-4 text-sm text-muted">Searching…</p>
      <p v-else-if="!results.length" class="p-4 text-sm text-muted">
        {{
          searchError
            ? 'Could not search. Try again.'
            : query.trim()
              ? 'No listeners found. Try another username.'
              : 'Search by username to find someone on this server.'
        }}
      </p>
      <div v-for="p in results" :key="p.id" class="person-row">
        <Avatar :person="p" />
        <div class="min-w-0 flex-1">
          <strong class="block truncate">{{ p.name }}</strong><small
            >@{{ p.handle }}</small
          >
        </div>
        <button
          v-if="p.state === 'friend'"
          class="sound-btn soft"
          @click="chat(p)"
        >
          Message
        </button>
        <button
          v-else-if="p.state === 'request'"
          class="sound-btn"
          @click="respond('accept', p)"
        >
          Accept
        </button>
        <button
          v-else
          class="sound-btn"
          :disabled="p.state === 'pending'"
          @click="respond('invite', p)"
        >
          {{ p.state === 'pending' ? 'Sent' : 'Add' }}
        </button>
      </div>
    </UiModal>
    <UiModal
      :open="!!view"
      :title="
        editing ? 'Edit profile' : owner ? 'My profile' : 'Friend profile'
      "
      @close="closeProfile"
    >
      <div v-if="view" class="grid gap-4">
        <img
          v-if="view.banner"
          :src="avatar(view.banner)"
          alt=""
          class="aspect-[2.5] w-full rounded-2xl object-cover"
        />
        <div class="flex items-center gap-4">
          <span class="relative shrink-0">
            <Avatar :person="view" :size="72" />
            <span
              v-if="activity?.online"
              class="absolute bottom-0.5 right-0.5 size-4 rounded-full bg-[#24cf70] ring-[3px] ring-surface"
              role="img"
              aria-label="Online"
            />
          </span>
          <div class="min-w-0">
            <h2 class="truncate text-2xl font-bold">
              {{ view.name || view.handle }}
            </h2>
            <small class="text-muted"
              >@{{ view.handle
              }}<template v-if="!totals || editing">
                · {{ view.friends }}
                {{ view.friends === 1 ? 'friend' : 'friends' }}</template
              ></small
            >
          </div>
        </div>
        <component
          v-if="activity?.title"
          :is="matchedSong ? 'button' : 'div'"
          class="flex min-w-0 items-center gap-3 rounded-2xl p-3 text-left"
          :class="[
            activity.playing ? 'bg-accent/10' : 'bg-surface-2',
            matchedSong && 'cursor-pointer hover:bg-surface-3',
          ]"
          @click="playActivity"
        >
          <CoverArt
            v-if="matchedSong?.hasCover"
            :src="matchedSong.cover"
            :name="activity.title"
            class="size-14 shrink-0"
            rounded="rounded-xl"
          />
          <span
            v-else
            class="flex size-14 shrink-0 items-center justify-center rounded-xl bg-surface-3"
            ><AppIcon name="music" :size="23"
          /></span>
          <span class="flex min-w-0 flex-1 flex-col">
            <span
              v-if="activity.playing"
              class="flex items-center gap-1.5 text-xs font-bold text-accent"
            >
              <span class="profile-meter" aria-hidden="true"
                ><i /><i /><i /><i
              /></span>
              Listening now
            </span>
            <span v-else class="text-xs font-semibold text-muted"
              >Last played</span
            >
            <strong class="truncate">{{ activity.title }}</strong>
            <span class="truncate text-sm text-muted">{{
              activity.artist
            }}</span>
          </span>
          <AppIcon v-if="matchedSong" name="play" :size="20" />
        </component>
        <form v-if="editing" class="grid gap-4" @submit.prevent="saveProfile">
          <label class="grid gap-2"
            >Display name<input
              v-model="view.name"
              class="sound-input"
              maxlength="40"
          /></label>
          <label class="grid gap-2"
            >Bio<textarea
              v-model="view.bio"
              class="sound-input"
              maxlength="160"
            />
          </label>
          <label class="grid gap-2"
            >Profile photo<input
              type="file"
              accept="image/jpeg,image/png,image/webp"
              class="text-sm file:mr-3 file:cursor-pointer file:text-accent"
              @change="photo"
          /></label>
          <label
            v-if="view.shareStats != null"
            class="flex items-center gap-4 rounded-2xl bg-surface-2 p-4"
          >
            <span class="flex-1">
              <strong>Share listening stats</strong>
              <span class="block text-sm text-muted"
                >Let friends see your song, artist and play counts and estimated
                listening time.</span
              >
            </span>
            <input
              v-model="view.shareStats"
              type="checkbox"
              role="switch"
              aria-label="Share listening stats"
              class="size-5 cursor-pointer accent-accent"
            />
          </label>
          <label
            v-if="view.shareActivity != null"
            class="flex items-center gap-4 rounded-2xl bg-surface-2 p-4"
          >
            <span class="flex-1"
              ><strong>Share listening activity</strong>
              <span class="block text-sm text-muted"
                >Let friends see when you’re online, what’s playing and your
                last song.</span
              ></span
            >
            <input
              v-model="view.shareActivity"
              type="checkbox"
              role="switch"
              aria-label="Share listening activity"
              class="size-5 cursor-pointer accent-accent"
            />
          </label>
          <button class="sound-btn" :disabled="saving">Save profile</button>
        </form>
        <template v-else>
          <p v-if="view.bio" class="whitespace-pre-wrap break-words">
            {{ view.bio }}
          </p>
          <details v-if="totals" class="rounded-2xl bg-surface-2">
            <summary
              class="grid cursor-pointer list-none grid-cols-3 items-center divide-x divide-line-2 py-3 text-center"
              aria-label="Listening stats and details"
            >
              <span v-for="stat in profileStats" :key="stat.label" class="px-1">
                <strong class="block text-lg tabular-nums">{{
                  stat.value
                }}</strong>
                <span class="text-xs text-muted">{{ stat.label }}</span>
              </span>
            </summary>
            <div class="mx-4 border-t border-line-2 py-3 text-sm">
              <strong class="text-accent"
                >{{ totals.plays.toLocaleString() }}
                {{ totals.plays === 1 ? 'play' : 'plays' }} ·
                {{ totals.artists.toLocaleString() }}
                {{ totals.artists === 1 ? 'artist' : 'artists' }}</strong
              >
              <p class="mt-1 text-muted">
                Each song counts once. Listening time is estimated from the
                length of each recorded play.
              </p>
            </div>
          </details>
          <button
            v-for="pin in pins"
            :key="pin.file"
            class="person-row"
            @click="player.setPlaylist([pin], { startIndex: 0, context: null })"
          >
            <AppIcon name="play" />{{ pin.title }} · {{ pin.artist }}
          </button>
          <button v-if="owner" class="sound-btn soft" @click="editing = true">
            Edit profile
          </button>
          <button v-else class="text-danger" @click="remove">
            Remove friend
          </button>
        </template>
      </div>
    </UiModal>
  </div>
</template>
<script setup>
import { computed, watch, ref, onMounted, onBeforeUnmount } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { social } from '/src/model/social'
import { rooms } from '/src/model/rooms'
import { avatar } from '/src/lib/social'
import { usernameInput } from '/src/lib/username'
import API from '/src/model/api'
import { useUi } from '/src/model/ui'
import { usePlayer } from '/src/model/player'
import AppIcon from '/src/components/ui/AppIcon.vue'
import UiModal from '/src/components/ui/UiModal.vue'
import CoverArt from '/src/components/ui/CoverArt.vue'
import { useLibrary } from '/src/model/library'
import { normalizeTrack } from '/src/lib/library'
import Avatar from '/src/components/social/Avatar.vue'
import ListeningStatus from '/src/components/social/ListeningStatus.vue'
import Conversation from '/src/components/social/Conversation.vue'
import Invitation from '/src/components/social/Invitation.vue'
const {
  account,
  profile,
  requests,
  pending,
  friends,
  invitations,
  loaded,
  error,
} = social
const router = useRouter(),
  route = useRoute(),
  player = usePlayer(),
  ui = useUi()
const person = computed(() =>
  friends.value.find((p) => p.id === Number(route.params.peer))
)
const groups = computed(() =>
  [
    { name: 'Requests', items: requests.value },
    { name: 'My friends', items: friends.value },
    { name: 'Sent requests', items: pending.value },
  ].filter((g) => g.items.length)
)
const hasInvite = (p) => invitations.value.some((i) => i.sender.id === p.id)
const adding = ref(false),
  query = ref(''),
  results = ref([]),
  searching = ref(false),
  searchError = ref(false)
watch([query, adding], ([q, open], _, cleanup) => {
  results.value = []
  searchError.value = false
  searching.value = false
  if (!open) {
    query.value = ''
    return
  }
  if (!q.trim()) return
  searching.value = true
  let live = true
  const timer = setTimeout(async () => {
    try {
      const r = await API.social('search', { query: q })
      if (live) results.value = r.people
    } catch {
      if (live) searchError.value = true
    } finally {
      if (live) searching.value = false
    }
  }, 240)
  cleanup(() => {
    live = false
    clearTimeout(timer)
  })
})
function chat(p) {
  adding.value = false
  router.push({ name: 'Friends', params: { peer: p.id } })
}
async function respond(action, p) {
  try {
    await social.change(action, p.id)
    if (action === 'invite') {
      p.state = 'pending'
      ui.toast('Friend request sent.')
    }
    if (action === 'accept') chat(p)
  } catch (e) {
    social.fail(e)
  }
}
const view = ref(null),
  owner = ref(false),
  editing = ref(false),
  saving = ref(false)
const library = useLibrary()
const totals = computed(() =>
  owner.value || view.value?.shareStats ? view.value?.totals : null
)
function listeningTime(seconds) {
  const hours = Math.floor(seconds / 3600)
  const minutes = Math.floor(seconds / 60) % 60
  if (hours >= 10) return hours.toLocaleString() + 'h'
  if (hours) return `${hours}h ${minutes}m`
  return seconds > 0 && seconds < 60 ? '<1m' : minutes + 'm'
}
const profileStats = computed(() => {
  if (!totals.value) return []
  const { tracks, seconds } = totals.value
  const friends = view.value.friends
  return [
    { label: tracks === 1 ? 'Song' : 'Songs', value: tracks.toLocaleString() },
    { label: 'Listening', value: listeningTime(seconds) },
    {
      label: friends === 1 ? 'Friend' : 'Friends',
      value: friends.toLocaleString(),
    },
  ]
})
const activity = computed(() =>
  !owner.value &&
  view.value &&
  social.profileActivity.value?.id === view.value.id
    ? social.profileActivity.value
    : null
)
const lookedUp = ref([])
const matchedSong = computed(() => {
  const song = activity.value
  if (!song?.title) return null
  const matches = (t) =>
    t.title?.toLowerCase() === song.title.toLowerCase() &&
    (t.artist || '').toLowerCase() === (song.artist || '').toLowerCase()
  return (
    library.tracks.value.find(matches) ||
    lookedUp.value.find(matches) ||
    [...rooms.tracks.value.values()].find(matches)
  )
})
// A direct link to chat can open before the library or pinned songs have loaded.
// Watch the labels so the presence pulse won't repeat an unsuccessful lookup.
watch(
  [() => activity.value?.title, () => activity.value?.artist, account],
  async ([title, artist], _, onCleanup) => {
    lookedUp.value = []
    if (!title || matchedSong.value) return
    let current = true
    onCleanup(() => (current = false))
    try {
      const { data } = await API.lookupLibrarySongs([
        { title, artist: artist || '' },
      ])
      if (current) lookedUp.value = (data || []).map(normalizeTrack)
    } catch {
      // The activity still works without library access.
    }
  }
)
function playActivity() {
  if (matchedSong.value)
    player.setPlaylist([matchedSong.value], { startIndex: 0, context: null })
}
let profileRequest = 0
function resetProfile() {
  profileRequest++
  social.watchProfile(null)
  view.value = null
}
onBeforeUnmount(resetProfile)
watch(account, resetProfile)
const pins = computed(() =>
  (view.value?.pins || [])
    .map((id) => rooms.tracks.value.get(id))
    .filter(Boolean)
)
async function openProfile(p) {
  const request = ++profileRequest
  try {
    const r = await API.social('profile', {
      peer: p?.id || 0,
      foreground: !!p && !document.hidden,
    })
    if (request !== profileRequest) return
    social.watchProfile(p?.id, r.profileActivity)
    owner.value = !p
    view.value = { ...r.profile, id: p?.id }
    editing.value = false
    if (r.profile.pins?.length) await rooms.loadTracks()
  } catch (e) {
    social.fail(e)
  }
}
function closeProfile() {
  resetProfile()
  if (route.query.profile) router.replace({ name: 'Friends' })
}
watch(
  [account, () => route.query.profile],
  ([uid, key]) => {
    if (uid && key === 'me') openProfile()
  },
  { immediate: true }
)
async function remove() {
  if (
    !(await ui.confirm({
      title: 'Remove friend?',
      body: 'This deletes the conversation for both of you and cancels room access.',
      confirmLabel: 'Remove',
      danger: true,
    }))
  )
    return
  await respond('remove', view.value)
  closeProfile()
  router.replace({ name: 'Friends' })
}
async function photo(e) {
  const file = e.target.files[0]
  if (!file) return
  const target = view.value
  try {
    if (file.size > 20 * 1024 * 1024) throw new Error()
    const img = await createImageBitmap(file)
    const side = Math.min(img.width, img.height)
    const canvas = document.createElement('canvas')
    canvas.width = canvas.height = 256
    canvas
      .getContext('2d')
      .drawImage(
        img,
        (img.width - side) / 2,
        (img.height - side) / 2,
        side,
        side,
        0,
        0,
        256,
        256
      )
    img.close()
    target.avatar = canvas.toDataURL('image/jpeg', 0.85).split(',')[1]
  } catch {
    ui.toast('Choose a JPEG, PNG or WebP photo under 20 MB.')
  }
}
async function saveProfile() {
  const { name, bio, avatar, banner, pins, shareStats, shareActivity } =
    view.value
  saving.value = true
  try {
    await social.change('update_profile', 0, {
      profile: { name, bio, avatar, banner, pins, shareStats, shareActivity },
    })
    closeProfile()
    ui.toast('Profile saved.')
  } catch (e) {
    social.fail(e)
  } finally {
    saving.value = false
  }
}
onMounted(() => {
  if (route.query.add) adding.value = true
})
</script>

<style scoped>
.profile-meter {
  display: inline-flex;
  gap: 2px;
  align-items: center;
  height: 14px;
}
.profile-meter i {
  height: 12px;
  width: 2px;
  background: currentColor;
  border-radius: 3px;
}
.profile-meter i:nth-child(odd) {
  height: 8px;
}
@media (prefers-reduced-motion: no-preference) {
  .profile-meter i {
    animation: beat 0.48s ease-in-out infinite alternate;
  }
  .profile-meter i:nth-child(2) {
    animation-delay: -0.38s;
  }
  .profile-meter i:nth-child(3) {
    animation-delay: -0.72s;
  }
  .profile-meter i:nth-child(4) {
    animation-delay: -0.24s;
  }
}
@keyframes beat {
  from {
    transform: scaleY(0.25);
  }
  to {
    transform: scaleY(1);
  }
}
</style>

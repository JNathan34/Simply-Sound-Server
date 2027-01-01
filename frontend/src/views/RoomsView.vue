<template>
  <div class="social-page">
    <header class="section-lead">
      <h1>Rooms</h1>
      <RouterLink class="sound-btn soft" :to="{ name: 'Friends' }"
        ><AppIcon name="users" :size="18" />Friends</RouterLink
      >
    </header>
    <p v-if="!account">Sign in with an individual account to use Rooms.</p>
    <template v-else>
      <Invitation
        v-for="invite in invitations"
        :key="invite.eventId"
        :invite="invite"
        class="mb-4"
      />
      <div class="rooms-layout">
        <div class="flex min-w-0 flex-col gap-5">
          <section class="room-stage">
            <img
              v-if="song?.hasCover"
              class="room-back"
              :src="song.cover"
              alt=""
            />
            <div class="relative flex w-full flex-col items-center gap-5">
              <span class="status-chip"
                ><AppIcon name="room" :size="19" />{{
                  session
                    ? session.host
                      ? 'Hosting'
                      : 'Listening together'
                    : 'Listening room'
                }}</span
              >
              <CoverArt
                v-if="song"
                :src="song.hasCover ? song.cover : ''"
                :name="song.title"
                class="room-art"
                rounded="rounded-[24px]"
                shadow
              />
              <div v-else class="record small" aria-hidden="true"><span /></div>
              <div class="max-w-full text-center">
                <h2 class="truncate text-2xl font-bold">
                  {{
                    song?.title ||
                    (session ? 'Ready for a song' : 'Listen together')
                  }}
                </h2>
                <p class="mt-1 truncate text-white/75">
                  {{
                    song
                      ? song.artist || song.album || 'From your library'
                      : session
                        ? 'Play a song from your library'
                        : 'Invite friends and share a queue.'
                  }}
                </p>
              </div>
              <div v-if="session" class="grid w-full max-w-sm gap-4">
                <div class="flex justify-center -space-x-1">
                  <Avatar
                    v-for="p in session.members"
                    :key="p.id"
                    :person="p"
                    :title="p.name"
                    :size="37"
                  />
                </div>
                <div v-if="song" class="mx-auto flex items-center gap-4">
                  <template v-if="session.host">
                    <button
                      class="round-action"
                      aria-label="Previous"
                      @click="player.prev()"
                    >
                      <AppIcon name="prev" />
                    </button>
                    <button
                      class="round-action primary large"
                      :aria-label="player.isPlaying.value ? 'Pause' : 'Play'"
                      @click="player.toggle()"
                    >
                      <AppIcon
                        :name="player.isPlaying.value ? 'pause' : 'play'"
                        :size="25"
                      />
                    </button>
                    <button
                      class="round-action"
                      aria-label="Next"
                      @click="player.next()"
                    >
                      <AppIcon name="next" />
                    </button>
                  </template>
                  <button
                    v-else-if="session.playing && !player.isPlaying.value"
                    class="sound-btn"
                    @click="player.play()"
                  >
                    Resume audio
                  </button>
                  <span v-else>{{
                    session.playing ? 'Playing' : 'Paused by host'
                  }}</span>
                </div>
                <p v-if="warning" role="status" class="text-center">
                  {{ warning }}
                </p>
                <div class="flex flex-wrap justify-center gap-3">
                  <button
                    class="sound-btn quiet"
                    :disabled="busy"
                    @click="rooms.leave()"
                  >
                    {{ session.host ? 'End room' : 'Leave room' }}
                  </button>
                </div>
              </div>
              <button
                v-else
                class="sound-btn"
                :disabled="busy"
                @click="start()"
              >
                <AppIcon name="room" :size="19" />{{
                  busy ? 'Starting…' : 'Start a room'
                }}
              </button>
            </div>
          </section>
          <section
            v-if="
              session && song && player.currentTrack.value?.file === song.file
            "
            class="sound-panel"
          >
            <h2 class="mb-3 text-xl font-bold">Lyrics</h2>
            <div class="h-72">
              <LyricsPanel :player="player" compact :readonly="!session.host" />
            </div>
          </section>
          <section v-if="session" class="sound-panel min-w-0">
            <h2 class="mb-3 text-xl font-bold">Up next</h2>
            <div v-if="queue.length" class="flex gap-4 overflow-x-auto pb-2">
              <button
                v-for="(item, i) in queue"
                :key="i"
                class="w-28 shrink-0 text-left"
                @click="player.setPlaylist([item], { startIndex: 0 })"
              >
                <CoverArt
                  :src="item.hasCover ? item.cover : ''"
                  :name="item.title"
                  class="size-28"
                />
                <strong class="mt-2 block truncate">{{ item.title }}</strong>
                <span class="block truncate text-sm text-muted">{{
                  item.artist
                }}</span>
              </button>
            </div>
            <p v-else class="text-sm text-muted">
              Choose Add to queue from a song’s menu.
            </p>
          </section>
        </div>
        <aside class="room-side">
          <section v-if="session" class="sound-panel">
            <h2 class="text-xl font-bold">
              In the room · {{ session.members.length }}
            </h2>
            <div v-for="p in session.members" :key="p.id" class="person-row">
              <Avatar :person="p" /><strong class="min-w-0 flex-1 truncate">{{
                p.name
              }}</strong
              ><small>{{ p.state === 'host' ? 'Host' : 'Listener' }}</small>
            </div>
          </section>
          <section v-if="!session || session.host" class="sound-panel">
            <h2 class="mb-3 text-xl font-bold">Invite friends</h2>
            <template v-if="friends.length">
              <label class="sound-input"
                ><AppIcon name="search" :size="18" /><input
                  v-model="filter"
                  placeholder="Find a friend"
                  aria-label="Find a friend"
              /></label>
              <div class="mt-2 max-h-72 overflow-auto">
                <div v-for="p in matches" :key="p.id" class="person-row">
                  <Avatar :person="p" /><span class="min-w-0 flex-1"
                    ><strong class="block truncate">{{ p.name }}</strong
                    ><small>@{{ p.handle }}</small></span
                  >
                  <button
                    class="sound-btn soft"
                    :disabled="busy || sending"
                    @click="start(p)"
                  >
                    {{
                      session?.invited.includes(p.id)
                        ? 'Cancel invite'
                        : 'Invite'
                    }}
                  </button>
                </div>
                <p v-if="!matches.length" class="p-3 text-muted">
                  {{
                    filter
                      ? 'No matching friends.'
                      : 'All your friends are here.'
                  }}
                </p>
              </div>
            </template>
            <template v-else
              ><p class="mb-5 text-muted">
                Add a friend to send them a room invite in chat.
              </p>
              <RouterLink :to="{ name: 'Friends' }" class="sound-btn soft"
                >Find friends</RouterLink
              ></template
            >
          </section>
        </aside>
      </div>
    </template>
  </div>
</template>
<script setup>
import { computed, ref, onMounted } from 'vue'
import AppIcon from '/src/components/ui/AppIcon.vue'
import CoverArt from '/src/components/ui/CoverArt.vue'
import Avatar from '/src/components/social/Avatar.vue'
import Invitation from '/src/components/social/Invitation.vue'
import LyricsPanel from '/src/components/player/LyricsPanel.vue'
import { usePlayer } from '/src/model/player'
import { social } from '/src/model/social'
import { rooms } from '/src/model/rooms'
const { account, friends, invitations } = social
const { session, tracks, busy, warning } = rooms
const player = usePlayer(),
  sending = ref(false),
  filter = ref('')
const song = computed(() =>
  session.value && !session.value.host
    ? tracks.value.get(session.value.track)
    : player.currentTrack.value
)
const queue = computed(() => {
  if (session.value?.host) return player.upcoming.value.map((row) => row.track)
  const pending =
    session.value?.pending
      .filter((item) => !item.playNow)
      .map((item) => item.track) || []
  return [...(session.value?.queue || []), ...pending]
    .map((id) => tracks.value.get(id))
    .filter(Boolean)
})
const matches = computed(() =>
  friends.value.filter(
    (p) =>
      !session.value?.members.some((m) => m.id === p.id) &&
      (p.name + ' @' + p.handle)
        .toLowerCase()
        .includes(filter.value.toLowerCase())
  )
)
async function start(p) {
  sending.value = true
  try {
    if (!session.value && !(await rooms.enter())) return
    if (p) await rooms.invite(p.id)
  } catch (e) {
    social.fail(e)
  } finally {
    sending.value = false
  }
}
onMounted(() => social.refresh())
</script>

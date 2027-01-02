<template>
  <div
    class="chat-column"
    @keydown.esc="attachments = false"
    :style="[viewport, { '--thread-accent': colours[colour] }]"
  >
    <header class="flex items-center gap-3 border-b border-line-2 px-4 py-3">
      <RouterLink
        :to="{ name: 'Friends' }"
        class="round-action lg:hidden!"
        aria-label="All friends"
        ><AppIcon name="chevron-left"
      /></RouterLink>
      <button
        class="flex min-w-0 flex-1 items-center gap-3 text-left"
        :aria-label="`View ${person.name}’s profile`"
        @click="$emit('profile', person)"
      >
        <Avatar :person="person" :size="42" />
        <span class="min-w-0"
          ><strong class="block truncate">{{ person.name }}</strong
          ><ListeningStatus
            v-if="person.activity"
            :activity="person.activity"
          /><span v-else class="block truncate text-sm text-muted"
            >@{{ person.handle }}</span
          ></span
        >
      </button>
      <button
        class="sound-btn soft"
        :disabled="working || invited"
        @click="invite"
      >
        <AppIcon name="room" :size="18" /><span class="hidden sm:inline">{{
          invited ? 'Invited' : 'Invite to room'
        }}</span
        ><span class="sm:hidden">{{ invited ? 'Sent' : 'Invite' }}</span>
      </button>
      <UiMenu :items="colourOptions" label="Customise chat" />
    </header>
    <div
      ref="list"
      class="chat-scroll"
      :style="studioStyle"
      :class="{ 'custom-thread': !!studioStyle }"
      @scroll="scrolled"
      @click="attachments = false"
    >
      <button
        v-if="more"
        class="sound-btn quiet mx-auto"
        :disabled="loading"
        @click="read(true)"
      >
        Earlier messages
      </button>
      <div v-if="error" role="alert" class="text-center">
        <button class="sound-btn quiet" @click="read(false)">
          Retry loading messages
        </button>
      </div>
      <div v-else-if="!ready" class="m-auto text-muted">
        Loading conversation…
      </div>
      <div
        v-else-if="!messages.length && !invitation"
        class="m-auto flex flex-col items-center gap-3 text-center"
      >
        <button
          class="flex flex-col items-center gap-3"
          :aria-label="`View ${person.name}’s profile`"
          @click="$emit('profile', person)"
        >
          <Avatar :person="person" :size="76" />
          <span class="text-xl font-bold">{{ person.name }}</span>
        </button>
        <p class="text-sm text-muted">
          Send a message, share a song or listen together.
        </p>
      </div>
      <template v-for="(message, index) in messages" :key="message.id">
        <time
          v-if="message.day !== messages[index - 1]?.day"
          class="chat-day"
          >{{ message.day }}</time
        >
        <div
          class="chat-row group"
          :data-incoming="
            !message.mine && message.status && message.status !== 'seen'
              ? message.id
              : undefined
          "
          :class="{
            mine: message.mine,
            first:
              message.mine !== messages[index - 1]?.mine ||
              message.day !== messages[index - 1]?.day,
          }"
        >
          <div class="bubble">
            <RouterLink
              v-if="message.collection"
              :to="message.collection.to"
              class="flex items-center gap-3 text-left"
            >
              <CoverArt
                :src="collections.get(message.id)?.cover || ''"
                :covers="collections.get(message.id)?.covers || []"
                :name="message.collection.label"
                :icon="
                  message.collection.type === 'album' ? 'music' : 'playlist'
                "
                class="size-16"
              />
              <span class="min-w-0 flex-1">
                <small
                  class="block font-semibold uppercase tracking-wider opacity-75"
                  >{{ message.collection.type }}</small
                >
                <strong class="line-clamp-2">{{
                  collections.get(message.id)?.title ||
                  message.collection.label.split(' — ')[0]
                }}</strong>
                <span class="block truncate text-sm opacity-80">{{
                  message.collection.label.split(' — ').slice(1).join(' — ') ||
                  'Open ' + message.collection.type
                }}</span>
              </span>
              <AppIcon name="chevron-right" :size="18" />
            </RouterLink>
            <button
              v-else-if="message.look"
              type="button"
              class="flex items-center gap-3 text-left"
              @click="copyLook(message.body)"
            >
              <span
                class="size-9 rounded-full"
                :style="{ background: message.look }"
              />
              <span
                ><strong class="block">Simply Sound look</strong
                ><span class="text-sm">Copy code</span></span
              >
            </button>
            <span
              v-else-if="message.kind === 'text'"
              class="chat-text whitespace-pre-wrap"
              dir="auto"
              >{{ message.body }}</span
            >
            <template v-else-if="message.kind === 'song'">
              <button
                v-if="tracks.has(message.body)"
                class="flex max-w-full items-center gap-3 text-left"
                :aria-label="
                  (playing(message.body) ? 'Pause ' : 'Play ') +
                  tracks.get(message.body).title
                "
                @click="play(message.body)"
              >
                <CoverArt
                  :src="
                    tracks.get(message.body).hasCover
                      ? tracks.get(message.body).cover
                      : ''
                  "
                  :name="tracks.get(message.body).title"
                  class="size-16"
                />
                <span class="min-w-0"
                  ><small
                    class="block font-semibold uppercase tracking-wider opacity-75"
                    >Song</small
                  ><strong class="block truncate">{{
                    tracks.get(message.body).title
                  }}</strong
                  ><span class="block truncate text-sm">{{
                    tracks.get(message.body).artist
                  }}</span></span
                >
                <AppIcon
                  :name="playing(message.body) ? 'pause' : 'play'"
                  :size="19"
                />
              </button>
              <span v-else>Song unavailable</span>
            </template>
            <MessageMedia v-else :message="message" />
            <div class="message-stamp">
              <time :title="new Date(message.time).toLocaleString()">{{
                new Date(message.time).toLocaleTimeString([], {
                  hour: '2-digit',
                  minute: '2-digit',
                })
              }}</time>
              <span
                v-if="message.mine"
                class="receipt"
                :class="{ seen: message.status === 'seen' }"
                role="img"
                :aria-label="receiptLabel(message)"
                :title="receiptLabel(message)"
              >
                <svg
                  viewBox="0 0 20 14"
                  width="17"
                  height="12"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="1.8"
                  stroke-linejoin="round"
                  stroke-linecap="round"
                  aria-hidden="true"
                >
                  <path
                    v-if="
                      message.status === 'seen' ||
                      message.status === 'delivered'
                    "
                    d="m1 7 4 4 8-9 M9 9l2 2 8-9"
                  />
                  <path v-else d="m5 7 4 4 8-9" />
                </svg>
              </span>
            </div>
          </div>
          <button
            v-if="message.mine"
            class="p-2 text-muted opacity-60 hover:text-danger focus:opacity-100 sm:opacity-0 sm:group-hover:opacity-100"
            aria-label="Unsend"
            title="Unsend"
            @click="unsend(message)"
          >
            <AppIcon name="trash" :size="16" />
          </button>
        </div>
      </template>
    </div>
    <Invitation v-if="invitation" :invite="invitation" class="mx-3" />
    <div
      v-if="attachments"
      class="chat-tools"
      role="group"
      aria-label="Attachments"
    >
      <button
        type="button"
        @click="choose('image/jpeg,image/png,image/webp,image/gif')"
      >
        <AppIcon name="image" />Photo or GIF
      </button>
      <button type="button" @click="choose('video/mp4')">
        <AppIcon name="film" />Video
      </button>
      <button type="button" aria-label="Share a song" @click="openSongs">
        <AppIcon name="music" />Song
      </button>
    </div>
    <form class="chat-form" @submit.prevent="send()">
      <div class="composer">
        <button
          type="button"
          :title="attachments ? 'Close attachments' : 'Attach'"
          :aria-label="attachments ? 'Close attachments' : 'Attach'"
          :aria-expanded="attachments"
          class="round-action"
          @click="attachments = !attachments"
        >
          <AppIcon
            name="plus"
            :size="22"
            :class="{ 'rotate-45': attachments }"
          />
        </button>
        <input
          ref="upload"
          type="file"
          accept="image/jpeg,image/png,image/webp,image/gif,video/mp4"
          class="hidden"
          @change="attach"
        />
        <textarea
          v-model="draft"
          aria-label="Message"
          placeholder="Message"
          rows="1"
          maxlength="2000"
          class="message-input"
          @focus="attachments = false"
          @keydown.enter.exact="onEnter"
        />
      </div>
      <button
        class="round-action primary"
        aria-label="Send message"
        :disabled="!draft.trim() || working"
      >
        <AppIcon name="send-chat" :size="19" />
      </button>
    </form>
    <ChatStudio
      v-if="studio"
      :initial="colour"
      :name="person.name"
      :busy="savingColour"
      :slot-key="wallpaperSlot"
      :picture="picture"
      @close="studio = false"
      @save="chooseColour"
    />
    <SongPicker
      :open="picker"
      title="Share a song"
      @close="picker = false"
      @choose="send"
    />
  </div>
</template>
<script setup>
import { ref, computed, nextTick, onMounted, onUnmounted, watch } from 'vue'
import AppIcon from '../ui/AppIcon.vue'
import CoverArt from '../ui/CoverArt.vue'
import UiMenu from '../ui/UiMenu.vue'
import { useLibrary } from '/src/model/library'
import Avatar from './Avatar.vue'
import ListeningStatus from './ListeningStatus.vue'
import Invitation from './Invitation.vue'
import MessageMedia from './MessageMedia.vue'
import SongPicker from './SongPicker.vue'
import ChatStudio from './ChatStudio.vue'
import {
  chatStyle,
  parseStyle,
  loadWallpaper,
  saveWallpaper,
} from '/src/lib/chatStyle'
import { social } from '/src/model/social'
import { rooms } from '/src/model/rooms'
import { messagePage, sharedCollection } from '/src/lib/social'
import API from '/src/model/api'
import { usePlayer } from '/src/model/player'
import { useUi } from '/src/model/ui'
const props = defineProps({ person: Object })
defineEmits(['profile'])
const peer = props.person.id
const ui = useUi()
const messages = ref([]),
  ready = ref(false),
  error = ref(false),
  loading = ref(false),
  more = ref(false)
const draft = ref(''),
  attachments = ref(false),
  viewport = ref({}),
  picker = ref(false),
  list = ref(null),
  upload = ref(null),
  working = ref(false)
const { tracks, session } = rooms
const library = useLibrary()
const collections = computed(() => {
  const result = new Map()
  for (const { id, collection } of messages.value) {
    if (!collection) continue
    const q = collection.to.query
    result.set(
      id,
      collection.type === 'playlist'
        ? library.findPlaylist(q.name)
        : library.findAlbum(q.artist, q.title)
    )
  }
  return result
})
const colours = {
  default: null,
  mint: '#27db93',
  ocean: '#50b8ff',
  violet: '#af8eff',
  rose: '#ff7fa6',
  amber: '#ffba52',
}
const colour = ref('default')
const studio = ref(false)
const picture = ref('')
const wallpaperSlot = computed(() => social.account.value + '/' + peer)
const studioStyle = computed(() =>
  chatStyle(parseStyle(colour.value), picture.value)
)
watch(
  [colour, wallpaperSlot],
  async ([key, slot], _, cleanup) => {
    picture.value = ''
    let active = true
    cleanup(() => {
      active = false
      if (picture.value) URL.revokeObjectURL(picture.value)
    })
    const id = parseStyle(key)?.image
    if (!id) return
    const file = await loadWallpaper(slot, id).catch(() => null)
    if (active && file) picture.value = URL.createObjectURL(file)
  },
  { immediate: true }
)
const savingColour = ref(false)
let styleVersion = 0
const colourOptions = computed(() => [
  {
    label: 'Chat studio',
    action: () => {
      studio.value = true
    },
  },
  { heading: 'Quick colours · Only you' },
  ...Object.keys(colours).map((key) => ({
    label: key[0].toUpperCase() + key.slice(1),
    checked: key === colour.value,
    disabled: savingColour.value,
    action: () => chooseColour(key),
  })),
])
async function chooseColour(key) {
  if (savingColour.value) return
  if (key === colour.value) {
    studio.value = false
    return
  }
  savingColour.value = true
  styleVersion++
  try {
    const result = await API.social('chat_style', { peer, text: key })
    if (result.chatStyle !== key) throw new Error()
    if (parseStyle(colour.value)?.image && !parseStyle(key)?.image) {
      saveWallpaper(wallpaperSlot.value, '', null).catch(() => {})
    }
    colour.value = key
    studio.value = false
  } catch {
    ui.toast('Couldn’t save chat colour. Try again.')
  } finally {
    styleVersion++
    savingColour.value = false
  }
}
const dayFormat = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' })
function chatCard(message) {
  message = { ...message, day: dayFormat.format(message.time) }
  if (message.kind !== 'text') return message
  const collection = sharedCollection(message.body, window.location.origin)
  if (collection) return { ...message, collection }
  if (message.body.startsWith('SS1:') && message.body.length <= 1024) {
    try {
      const look = JSON.parse(message.body.slice(4))
      if (
        look &&
        typeof look === 'object' &&
        !Array.isArray(look) &&
        !look.photo
      ) {
        const color = (v, fallback) =>
          Number.isInteger(v)
            ? '#' + (v & 0xffffff).toString(16).padStart(6, '0')
            : fallback
        return {
          ...message,
          look: `linear-gradient(135deg, ${color(look.accent, '#1ed760')}, ${color(look.secondary, '#254333')})`,
        }
      }
    } catch {
      // Leave malformed shares visible as their original text.
    }
  }
  return message
}
async function copyLook(code) {
  try {
    await navigator.clipboard.writeText(code)
    ui.toast('Theme code copied.')
  } catch {
    ui.toast('Clipboard access is unavailable.')
  }
}
const invitation = computed(() =>
  social.invitations.value.find((i) => i.sender.id === peer)
)
const invited = computed(
  () =>
    session.value?.invited.includes(peer) ||
    session.value?.members.some((p) => p.id === peer)
)
let atEnd = true,
  alive = true,
  timer,
  request = 0
function scrolled() {
  const el = list.value
  atEnd = el.scrollHeight - el.scrollTop - el.clientHeight < 70
  scheduleSeen()
}
function receiptLabel(message) {
  return message.status === 'seen'
    ? 'Seen'
    : message.status === 'delivered'
      ? 'Delivered'
      : 'Sent'
}
function openSongs() {
  attachments.value = false
  picker.value = true
}
function choose(accept) {
  attachments.value = false
  upload.value.accept = accept
  upload.value.click()
}
let lastSeen = 0n,
  seenTimer,
  confirming = false
function scheduleSeen() {
  clearTimeout(seenTimer)
  if (alive) seenTimer = setTimeout(confirmSeen, 250)
}
async function confirmSeen() {
  const el = list.value
  if (
    !alive ||
    !el ||
    document.hidden ||
    !document.hasFocus() ||
    confirming ||
    picker.value ||
    document.querySelector('[role="dialog"],dialog[open]')
  )
    return
  const bounds = el.getBoundingClientRect()
  const row = Array.from(el.querySelectorAll('[data-incoming]'))
    .reverse()
    .find((r) => {
      const box = r.getBoundingClientRect()
      const top = Math.max(bounds.top, box.top, 0),
        bottom = Math.min(bounds.bottom, box.bottom, window.innerHeight)
      if (bottom - top < Math.min(20, box.height)) return false
      return r.contains(
        document.elementFromPoint(box.left + 12, (top + bottom) / 2)
      )
    })
  if (!row || BigInt(row.dataset.incoming) <= lastSeen) return
  const key = row.dataset.incoming
  confirming = true
  try {
    await API.social('read', { peer, before: key })
    lastSeen = BigInt(key)
    if (alive) social.refresh()
  } catch {
    /* Retry on the next refresh. */
  } finally {
    confirming = false
  }
}
function adjustViewport() {
  const v = window.visualViewport
  if (v)
    viewport.value = {
      '--chat-height': v.height + 'px',
      '--chat-top': v.offsetTop + 'px',
    }
  if (atEnd && list.value)
    nextTick(() => {
      if (list.value) list.value.scrollTop = list.value.scrollHeight
    })
  scheduleSeen()
}
async function read(older = false) {
  const ticket = ++request,
    version = styleVersion
  if (!alive) return
  loading.value = true
  try {
    const data = await API.social('messages', {
      peer,
      manualRead: true,
      before: older ? messages.value[0].id : 0,
    })
    if (!alive || ticket !== request) return
    if (
      !older &&
      !savingColour.value &&
      version === styleVersion &&
      (Object.hasOwn(colours, data.chatStyle) || parseStyle(data.chatStyle))
    )
      colour.value = data.chatStyle
    const incoming = data.messages.find((m) => !m.mine && m.status === 'sent')
    if (incoming)
      API.social('delivered', { receipts: [incoming.id] }).catch(() => {})
    const oldHeight = list.value.scrollHeight,
      stick = atEnd
    const first = !ready.value
    const latestChanged = data.messages[0]?.id !== messages.value.at(-1)?.id
    if (older || first || messages.value.length <= 50) more.value = data.more
    messages.value = messagePage(
      messages.value,
      data.messages.map(chatCard),
      older
    )
    if (
      (first || latestChanged || older) &&
      messages.value.some((m) => m.collection)
    ) {
      library
        .load()
        .then(async () => {
          if (messages.value.some((m) => m.collection?.type === 'album'))
            await library.ensureAlbums()
          if (
            messages.value.some(
              (m) =>
                m.collection?.type === 'playlist' &&
                !collections.value.get(m.id)
            )
          )
            await library.refreshPlaylists()
        })
        .catch(() => {})
    }
    ready.value = true
    error.value = false
    if (data.messages.some((m) => m.kind === 'song'))
      Promise.resolve(rooms.loadTracks()).catch(social.fail)
    if (!older && (latestChanged || first)) social.refresh()
    await nextTick()
    if (!list.value) return
    if (older) list.value.scrollTop += list.value.scrollHeight - oldHeight
    else if (first || stick) list.value.scrollTop = list.value.scrollHeight
    scheduleSeen()
  } catch (e) {
    if (ticket === request) error.value = true
  } finally {
    if (ticket === request) loading.value = false
  }
}
function onEnter(e) {
  if (!e.isComposing) {
    e.preventDefault()
    send()
  }
}
async function send(id = null, file = null) {
  if (working.value) return
  const text = draft.value.trim()
  if (!id && !file && !text) return
  attachments.value = false
  working.value = true
  try {
    if (file) await API.socialUpload(peer, file)
    else if (id) await API.social('send', { peer, track: id })
    else {
      await API.social('message', { peer, text })
      if (draft.value.trim() === text) draft.value = ''
    }
    if (id) picker.value = false
    atEnd = true
    await read()
  } catch (e) {
    social.fail(e)
  } finally {
    working.value = false
  }
}
function attach(event) {
  const file = event.target.files[0]
  event.target.value = ''
  if (!file) return
  if (file.size > 20 * 1024 * 1024) {
    ui.toast('Choose a file under 20 MB.')
    return
  }
  send(null, file)
}
async function unsend(m) {
  if (
    !(await ui.confirm({
      title: 'Unsend message?',
      body: 'This removes it for both of you.',
      confirmLabel: 'Unsend',
      danger: true,
    }))
  )
    return
  try {
    await API.social('unsend', { peer, before: m.id })
    messages.value = messages.value.filter((row) => row.id !== m.id)
    social.refresh()
  } catch (e) {
    social.fail(e)
  }
}
const player = usePlayer()
function current(id) {
  const file = tracks.value.get(id)?.file
  return !!file && player.currentTrack.value?.file === file
}
function playing(id) {
  return current(id) && player.isPlaying.value
}
function play(id) {
  if (current(id)) return player.toggle()
  player.setPlaylist([tracks.value.get(id)], {
    startIndex: 0,
    context: null,
  })
}
async function invite() {
  working.value = true
  try {
    if (session.value && !session.value.host) {
      ui.toast('Only the host can invite friends.')
      return
    }
    if (!session.value && !(await rooms.enter())) return
    await rooms.invite(peer)
    ui.toast('Room invite sent.')
  } catch (e) {
    social.fail(e)
  } finally {
    working.value = false
  }
}
let resize
onMounted(() => {
  resize = new ResizeObserver(() => {
    if (atEnd && list.value) list.value.scrollTop = list.value.scrollHeight
    scheduleSeen()
  })
  resize.observe(list.value)
  adjustViewport()
  window.visualViewport?.addEventListener('resize', adjustViewport)
  window.visualViewport?.addEventListener('scroll', adjustViewport)
  window.addEventListener('focus', scheduleSeen)
  read()
  timer = setInterval(() => {
    if (!document.hidden && !working.value && !loading.value) read()
  }, 3000)
})
onUnmounted(() => {
  alive = false
  resize?.disconnect()
  clearTimeout(seenTimer)
  window.visualViewport?.removeEventListener('resize', adjustViewport)
  window.visualViewport?.removeEventListener('scroll', adjustViewport)
  window.removeEventListener('focus', scheduleSeen)
  clearInterval(timer)
})
</script>

<template>
  <section class="dj">
    <header>
      <h1>{{ options.name || 'AI DJ' }}</h1>
      <button
        v-if="linked"
        class="sound-btn soft"
        :disabled="!!busy"
        @click="disconnect"
      >
        Disconnect
      </button>
    </header>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-if="!account">Sign in to use AI DJ.</p>
    <div v-else-if="!linked" class="welcome">
      <AppIcon name="sparkle" :size="40" class="text-accent" />
      <h2>Connect ChatGPT</h2>
      <p>
        Use your ChatGPT connection across devices signed in to this Simply
        Sound account. Only connect on a trusted server. Your DJ uses your Codex
        allowance.
      </p>
      <template v-if="code">
        <strong>{{ code }}</strong>
        <button class="sound-btn soft" @click="copy">
          {{ copied ? 'Copied' : 'Copy code' }}
        </button>
        <a
          class="sound-btn"
          href="https://auth.openai.com/codex/device"
          target="_blank"
          rel="noopener noreferrer"
          >Open OpenAI</a
        >
        <button @click="cancel">Cancel</button>
      </template>
      <button v-else class="sound-btn" :disabled="!!busy" @click="run('connect')">
        {{ busy || 'Connect ChatGPT' }}
      </button>
    </div>
    <template v-else>
      <p class="text-muted">
        ChatGPT connected ·
        {{
          options.personal ? 'Listening history on' : 'Listening history off'
        }}
      </p>
      <div v-if="!lines.length" class="welcome">
        <AppIcon name="sparkle" :size="40" class="text-accent" />
        <h2>What’s on your mind?</h2>
        <p>Ask about music or build a mix from your library.</p>
      </div>
      <article v-for="(line, i) in lines" :key="i" :class="{ mine: line.mine }">
        <strong v-if="line.mix">{{ line.mix }}</strong>
        <p>{{ line.text }}</p>
        <button
          v-for="track in line.cards"
          :key="track.id"
          class="song"
          @click="player.setPlaylist([track], { startIndex: 0, context: null })"
        >
          <AppIcon name="play" />{{ track.title }} · {{ track.artist }}
        </button>
      </article>
      <p role="status">{{ busy }}</p>
      <div class="choices">
        <button
          v-for="choice in choices"
          :key="choice"
          class="sound-btn soft"
          :disabled="!!busy"
          @click="run('chat', choice)"
        >
          {{ choice }}
        </button>
      </div>
      <form @submit.prevent="run('chat', draft)">
        <input
          v-model="draft"
          maxlength="900"
          :placeholder="'Ask ' + options.name + '…'"
          aria-label="Message"
          :disabled="!!busy"
        /><button class="sound-btn" :disabled="busy || !draft.trim()">
          Send
        </button>
      </form>
    </template>
  </section>
</template>
<script setup>
import { ref, watch, onBeforeUnmount } from 'vue'
import API from '/src/model/api'
import { social } from '/src/model/social'
import { useLibrary } from '/src/model/library'
import { usePlayer } from '/src/model/player'
import AppIcon from '/src/components/ui/AppIcon.vue'
const { account } = social,
  library = useLibrary(),
  player = usePlayer()
const linked = ref(false),
  busy = ref(''),
  error = ref(''),
  options = ref({}),
  lines = ref([]),
  draft = ref(''),
  choices = ref([]),
  code = ref(''),
  copied = ref(false)
let generation = 0,
  id,
  revision
async function copy() {
  try {
    await navigator.clipboard.writeText(code.value.replace(/[^a-z0-9]/gi, ''))
    copied.value = true
  } catch {
    error.value = 'Select the code above and copy it manually.'
  }
}
async function run(action, text = '') {
  if (!account.value || (busy.value && action !== 'cancel')) return
  const token = ++generation,
    uid = account.value
  busy.value = action === 'chat' ? 'Thinking…' : 'Checking connection…'
  error.value = ''
  try {
    if (action === 'start') {
      const start = await API.djChats(uid, 'start')
      if (token !== generation) return
      linked.value = start.connected
      options.value = start.options
      return
    }
    let data = {},
      tracks = []
    if (action === 'chat') {
      if (!text.trim()) return
      await library.ensureTracks()
      if (token !== generation) return
      tracks = library.tracks.value.slice(0, 600)
      lines.value.push({ mine: true, text })
      draft.value = ''
      choices.value = []
      data = {
        personal: options.value.personal,
        sourceChosen: true,
        source: 'library',
        tracks: tracks.map((t) => (t.artist + ' — ' + t.title).slice(0, 180)),
        turns: lines.value
          .slice(-12)
          .map((l) => ({
            role: l.mine ? 'listener' : 'dj',
            text: l.text,
            songs: (l.cards || [])
              .slice(0, 6)
              .map((t) => t.title.slice(0, 180)),
          })),
      }
    }
    let result = await API.dj(action, data)
    while (token === generation && result.busy) {
      code.value = result.code || ''
      await new Promise((resolve) => setTimeout(resolve, 1200))
      if (token !== generation) return
      result = await API.dj('status')
    }
    if (token !== generation) return
    linked.value = !!result.connected
    if (result.error) {
      error.value = result.error
      return
    }
    if (action === 'chat' && linked.value) {
      const cards = (result.songs || [])
        .map((s) => tracks[s.index])
        .filter(Boolean)
      lines.value.push({
        text: result.message || 'Try another request.',
        cards,
        mix: result.title || '',
      })
      choices.value = options.value.suggestions ? result.options || [] : []
      id ||= crypto.randomUUID()
      const chat = {
        lines: lines.value.map((l) => ({
          ...l,
          cards: (l.cards || []).map((t) => ({
            title: t.title,
            artist: t.artist,
            id: String(t.id),
          })),
        })),
        choices: choices.value,
        source: 'library',
      }
      const saved = await API.djChats(uid, 'save', { id, revision, chat })
      if (token === generation) revision = saved.entry.revision
    }
  } catch (e) {
    if (token === generation)
      error.value =
        e.response?.status === 409
          ? 'Another DJ request is in progress. Try again shortly.'
          : 'Could not complete the request. Check your DJ connection and try again.'
  } finally {
    if (token === generation) {
      busy.value = ''
      code.value = ''
      copied.value = false
    }
  }
}
function cancel() {
  run('cancel')
}
function disconnect() {
  if (
    window.confirm(
      'Disconnect ChatGPT on all devices? Your saved chats will stay in Simply Sound.'
    )
  )
    run('disconnect')
}
function refresh() {
  if (!busy.value) run('start')
}
watch(
  account,
  () => {
    generation++
    linked.value = false
    lines.value = []
    options.value = {}
    choices.value = []
    busy.value = code.value = draft.value = error.value = id = ''
    revision = 0
    refresh()
  },
  { immediate: true }
)
window.addEventListener('focus', refresh)
onBeforeUnmount(() => {
  generation++
  window.removeEventListener('focus', refresh)
})
</script>
<style scoped>
.dj {
  max-width: 780px;
  margin: auto;
  padding: 24px 18px 110px;
  display: grid;
  gap: 16px;
}
header,
form,
.choices,
.song {
  display: flex;
  align-items: center;
  gap: 10px;
}
header {
  justify-content: space-between;
}
h1 {
  font-size: 28px;
  font-weight: 750;
}
h2 {
  font-size: 22px;
  font-weight: 700;
}
.welcome {
  display: grid;
  justify-items: center;
  gap: 18px;
  text-align: center;
  padding: 40px 8%;
  border-radius: 26px;
  background: linear-gradient(145deg, #20cc7024, #8881);
}
.welcome strong {
  font-size: 26px;
  user-select: all;
  letter-spacing: 3px;
}
article,
form {
  background: #8882;
  border-radius: 20px;
  padding: 14px 18px;
  overflow-wrap: anywhere;
}
article {
  justify-self: start;
  max-width: 92%;
  white-space: pre-wrap;
}
.mine {
  justify-self: end;
  background: #20cc702b;
}
form {
  position: sticky;
  bottom: 12px;
  backdrop-filter: blur(30px);
}
input {
  flex: 1;
  min-width: 0;
  background: transparent;
}
.choices {
  flex-wrap: wrap;
}
.song {
  margin-top: 10px;
  text-align: left;
}
</style>

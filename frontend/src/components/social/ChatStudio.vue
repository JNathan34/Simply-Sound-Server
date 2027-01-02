<template>
  <UiModal
    open
    title="Chat studio"
    :description="name + ' · Only you'"
    @close="!busy && $emit('close')"
  >
    <div class="studio-body">
      <div class="custom-thread sample" :style="preview">
        <div class="chat-row"><div class="bubble">What’s on repeat?</div></div>
        <div class="chat-row mine"><div class="bubble">Espresso ☕</div></div>
      </div>
      <div class="studio-tabs">
        <button
          type="button"
          v-for="item in tabs"
          :key="item"
          :aria-pressed="tab === item"
          @click="tab = item"
        >
          {{ item }}
        </button>
      </div>
      <div class="presets" v-if="tab === 'Looks'">
        <button
          v-for="(preset, key) in presets"
          :key="key"
          :style="chatStyle({ look: preset })"
          @click="choose(preset)"
        >
          <span
            v-for="part in ['accent', 'secondary', 'cards']"
            :key="part"
            :style="{ background: hex(preset[part]) }"
          ></span>
          <strong>{{ key }}</strong>
        </button>
      </div>
      <template v-else-if="tab === 'Wallpaper'">
        <div class="scenes">
          <button
            v-for="scene in ['Solid', 'Gradient', 'Aurora', 'Waves', 'Stars']"
            :key="scene"
            :aria-pressed="!pictureUrl && (look.backdrop || 'Solid') === scene"
            @click="chooseScene(scene)"
          >
            {{ scene }}
          </button>
          <label
            >Import<input
              class="sr-only"
              type="file"
              accept="image/gif,image/webp,image/jpeg,image/png"
              @change="pick"
          /></label>
        </div>
        <p class="text-muted text-sm">
          Photos and GIFs stay in this browser. Up to 16 MB.
        </p>
        <label
          >Intensity <input type="range" v-model.number="look.strength" />{{
            look.strength
          }}%</label
        >
        <label v-if="!pictureUrl"
          >Motion <input type="range" v-model.number="look.speed" />{{
            look.speed
          }}%</label
        >
      </template>
      <template v-else-if="tab === 'Colours'">
        <label v-for="(label, k) in parts" :key="k"
          >{{ label }}
          <input
            type="color"
            :value="hex(look[k])"
            @input="look[k] = parseInt($event.target.value.slice(1), 16)"
          />
        </label>
      </template>
      <template v-else>
        <label
          >Rounded corners<input
            type="range"
            max="150"
            v-model.number="look.rounding"
          />{{ look.rounding }}%</label
        >
        <label
          >Text size<input
            type="range"
            min="85"
            max="120"
            v-model.number="look.textSize"
          />{{ look.textSize }}%</label
        >
        <label
          >Bubble opacity<input
            type="range"
            min="80"
            v-model.number="opacity"
          />{{ opacity }}%</label
        >
      </template>
      <p role="alert" v-if="error">{{ error }}</p>
    </div>
    <template #footer>
      <button
        class="sound-btn soft"
        :disabled="busy"
        @click="$emit('save', 'default')"
      >
        Reset to app theme
      </button>
      <button class="sound-btn" :disabled="busy || importing" @click="save">
        Apply to this chat
      </button>
    </template>
  </UiModal>
</template>
<script setup>
import { computed, ref, onUnmounted } from 'vue'
import UiModal from '../ui/UiModal.vue'
import { chatStyle, hex, parseStyle, saveWallpaper } from '/src/lib/chatStyle'
const props = defineProps({
  name: String,
  initial: String,
  busy: Boolean,
  slotKey: String,
  picture: String,
})
const emit = defineEmits(['save', 'close'])
const tabs = ['Looks', 'Wallpaper', 'Colours', 'Bubbles']
const tab = ref(tabs[0])
const parts = {
  accent: 'Accent',
  secondary: 'Sent',
  cards: 'Received',
  canvas: 'Canvas',
}
const presets = {
  Borealis: {
    accent: 0x53f4be,
    secondary: 0x9474fa,
    canvas: 0x061819,
    cards: 0x133033,
    backdrop: 'Aurora',
  },
  Supernova: {
    accent: 0xccaaff,
    secondary: 0x7658fa,
    canvas: 0x100b20,
    cards: 0x251e3d,
    backdrop: 'Stars',
  },
  Sunset: {
    accent: 0xffab76,
    secondary: 0xf64981,
    canvas: 0x210f19,
    cards: 0x38202a,
    backdrop: 'Waves',
  },
  'Blue hour': {
    accent: 0x86c9ff,
    secondary: 0x4376ff,
    canvas: 0x061121,
    cards: 0x152942,
    backdrop: 'Gradient',
    rounding: 55,
  },
}
const initial = parseStyle(props.initial)
const defaults = {
  accent: 0x23dc87,
  secondary: 0x14533d,
  canvas: 0x101215,
  cards: 0x22252b,
  strength: 65,
  speed: 45,
  textSize: 100,
  rounding: 100,
}
const look = ref({ ...defaults, ...initial?.look }),
  opacity = ref(initial?.opacity ?? 100)
const image = ref(initial?.image || ''),
  local = ref(''),
  error = ref(''),
  importing = ref(false)
let file
const pictureUrl = computed(
  () => local.value || (image.value ? props.picture : '')
)
const preview = computed(() =>
  chatStyle({ look: look.value, opacity: opacity.value }, pictureUrl.value)
)
function clearImage() {
  if (local.value) URL.revokeObjectURL(local.value)
  local.value = image.value = error.value = ''
  file = null
}
function chooseScene(scene) {
  clearImage()
  look.value.backdrop = scene
}
function choose(item) {
  clearImage()
  look.value = { ...defaults, ...item }
}
async function pick(event) {
  const input = event.target.files[0]
  if (!input) return
  if (
    !['image/jpeg', 'image/gif', 'image/webp', 'image/png'].includes(
      input.type
    ) ||
    input.size > 16 * 1024 * 1024
  ) {
    error.value = 'Choose a JPEG, PNG, WebP or GIF under 16 MB.'
    return
  }
  importing.value = true
  const url = URL.createObjectURL(input)
  try {
    const test = new Image()
    test.src = url
    await test.decode()
    clearImage()
    image.value = crypto.randomUUID()
    local.value = url
    file = input
    look.value.backdrop = 'Solid'
  } catch {
    URL.revokeObjectURL(url)
    error.value = 'Could not open that image.'
  } finally {
    importing.value = false
  }
}
async function save() {
  try {
    if (file)
      await saveWallpaper(props.slotKey, image.value, file, initial?.image)
    emit(
      'save',
      'CS1:' +
        JSON.stringify({
          look: look.value,
          opacity: opacity.value,
          image: image.value,
        })
    )
  } catch {
    error.value = 'Could not save this wallpaper in the browser.'
  }
}
onUnmounted(clearImage)
</script>
<style scoped>
.studio-body {
  display: grid;
  gap: 16px;
}
.sample {
  display: grid;
  gap: 10px;
  border-radius: 20px;
  padding: 20px;
}
.studio-tabs,
.scenes,
.presets {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 6px;
}
.scenes {
  grid-template-columns: repeat(3, 1fr);
}
.presets {
  grid-template-columns: repeat(2, 1fr);
}
.studio-body button,
.scenes label {
  padding: 10px 6px;
  background: var(--c-surface-2);
  border-radius: 16px;
  font-size: 13px;
  cursor: pointer;
  text-align: center;
}
.studio-body button[aria-pressed='true'] {
  background: var(--c-accent);
  color: var(--c-on-accent);
}
.presets button {
  text-align: left;
  padding: 16px;
  color: var(--canvas-ink);
}
.presets span {
  display: inline-block;
  height: 18px;
  width: 18px;
  border-radius: 50%;
  margin-right: 5px;
}
strong {
  display: block;
  margin-top: 7px;
}
.studio-body > label {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
input[type='range'] {
  flex: 1;
  min-width: 65px;
  accent-color: var(--c-accent);
}
</style>

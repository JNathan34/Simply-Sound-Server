<template>
  <button
    type="button"
    class="visual-toggle"
    :class="{ available: source.src }"
    title="Song video"
    aria-label="Song video"
    aria-haspopup="dialog"
    @click="open"
  >
    <AppIcon :name="source.failed ? 'alert' : 'film'" :size="18" />
    <span class="hidden sm:inline">{{
      source.failed ? 'Video unavailable' : 'Video'
    }}</span>
  </button>
  <dialog
    ref="modal"
    class="visual-dialog"
    aria-labelledby="video-heading"
    @keydown.stop
    @close="source.dialog = false"
    @click.self="modal.close()"
  >
    <form @submit.prevent="source.setLink(link, remember)">
      <div class="flex items-center gap-3">
        <h2 id="video-heading" class="text-display flex-1 text-xl font-bold">
          Song video
        </h2>
        <button
          type="button"
          class="close"
          aria-label="Close"
          @click="modal.close()"
        >
          <AppIcon name="x" :size="20" />
        </button>
      </div>
      <p class="mb-5 truncate text-sm text-muted">{{ title }}</p>
      <div class="visual-options">
        <button
          type="button"
          :aria-pressed="!source.enabled"
          @click="source.chooseVideo(false)"
        >
          <AppIcon name="image" />Cover art
        </button>
        <button
          type="button"
          :aria-pressed="source.enabled && !source.failed"
          @click="source.chooseVideo(true)"
          :disabled="source.pending"
        >
          <AppIcon name="film" />{{ source.failed ? 'Retry video' : 'Video' }}
        </button>
      </div>
      <p class="hint" role="status">
        {{
          source.failed
            ? 'This video couldn’t play. Try another file or stream.'
            : source.pending
              ? 'Checking for a video…'
              : source.enabled && !source.src
                ? 'No video for this song yet. Choose a file or link below.'
                : 'Cover art uses less data. Video follows this song and plays without sound.'
        }}
      </p>
      <button type="button" class="file-button" @click="picker.click()">
        <AppIcon name="folder" /> Choose a video on this device
      </button>
      <input
        ref="picker"
        class="hidden"
        type="file"
        accept="video/mp4,video/webm,video/quicktime,.m4v"
        @change="pick"
      />
      <p class="hint">Plays locally for this song. Nothing is uploaded.</p>

      <label class="block text-sm font-semibold" for="visual-link"
        >Direct video link</label
      >
      <input
        id="visual-link"
        v-model.trim="link"
        class="link-field"
        type="url"
        inputmode="url"
        maxlength="2048"
        autocomplete="off"
        spellcheck="false"
        placeholder="https://your-server/video.mp4"
        :disabled="source.saving"
        aria-describedby="video-link-hint"
      />
      <p id="video-link-hint" class="hint">
        {{
          link && !valid
            ? 'Use an HTTPS link to an MP4, WebM, MOV or M4V file.'
            : 'Use a video you own or have permission to stream. Your browser connects directly to its host.'
        }}
      </p>
      <label
        v-if="canSave"
        class="mb-4 flex cursor-pointer items-center gap-2 text-sm"
      >
        <input
          v-model="remember"
          type="checkbox"
          class="size-4 accent-accent"
        />
        Remember this link on my account
      </label>
      <p v-else-if="valid" class="hint">
        Temporary links only play in this tab.
      </p>
      <p v-if="source.saveError" role="alert" class="mb-3 text-sm text-danger">
        Couldn’t save the change. Try again.
      </p>
      <div class="flex items-center justify-end gap-3">
        <button
          v-if="source.saved"
          type="button"
          class="mr-auto text-sm font-semibold text-danger"
          :disabled="source.saving"
          @click="source.setLink('', true)"
        >
          Remove link
        </button>
        <button type="submit" class="start" :disabled="!valid || source.saving">
          {{
            source.saving ? 'Saving…' : remember ? 'Save and use' : 'Use link'
          }}
        </button>
      </div>
    </form>
  </dialog>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import AppIcon from '../ui/AppIcon.vue'
import { directVideoLink } from '/src/model/lyricsVideo'

const props = defineProps({
  source: { type: Object, required: true },
  title: String,
})
const picker = ref(null)
const modal = ref(null)
const link = ref('')
const remember = ref(false)
const valid = computed(() => !!directVideoLink(link.value))
const canSave = computed(() => !!directVideoLink(link.value, true))

function open() {
  link.value = props.source.local.startsWith('https:')
    ? props.source.local
    : props.source.saved
  remember.value = !!link.value && link.value === props.source.saved
  props.source.saveError = false
  props.source.dialog = true
  modal.value.showModal()
}
function pick(event) {
  props.source.openFile(event.target.files?.[0])
  event.target.value = ''
}
watch(canSave, (can) => {
  if (!can) remember.value = false
})
watch(
  () => props.source.dialog,
  (shown) => {
    if (!shown) modal.value?.close()
  }
)
watch(
  () => props.source.saved,
  (url) => {
    if (props.source.dialog && !link.value) {
      link.value = url
      remember.value = !!url
    }
  }
)
</script>

<style scoped>
.visual-toggle,
.file-button,
.close,
.start,
.visual-options button {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  min-height: 42px;
  padding: 0 15px;
  font-size: 14px;
  font-weight: 600;
  border-radius: 999px;
  cursor: pointer;
}
.visual-toggle,
.close {
  flex-shrink: 0;
  min-width: 42px;
  background: rgb(255 255 255 / 10%);
}
.visual-toggle {
  color: white;
}
.visual-toggle.available svg {
  color: #77f7a5;
}
.visual-toggle:hover {
  background: rgb(255 255 255 / 20%);
}
.close {
  padding: 0;
  background: var(--color-surface-2);
}
.visual-dialog {
  pointer-events: auto;
  margin: auto;
  width: min(420px, calc(100vw - 32px));
  max-height: calc(100dvh - 36px);
  border-radius: 24px;
  color: var(--color-fg);
  background: var(--color-surface);
  box-shadow: 0 24px 90px #0007;
}
.visual-dialog::backdrop {
  background: #000a;
}
form {
  padding: 20px 24px 24px;
}
.visual-options {
  display: flex;
  gap: 8px;
}
.visual-options button,
.file-button,
.link-field {
  border: 1px solid var(--color-line-3);
  flex: 1;
}
.visual-options [aria-pressed='true'] {
  border-color: var(--color-accent);
  color: var(--color-accent);
}
.file-button,
.link-field {
  width: 100%;
}
.link-field {
  margin-top: 8px;
  padding: 10px 12px;
  border-radius: 12px;
  font-size: 14px;
}
.hint {
  color: var(--color-muted);
  font-size: 13px;
  line-height: 1.45;
  margin: 8px 0 18px;
}
.start {
  background: var(--color-accent);
  color: var(--color-on-accent, #101814);
}
button:disabled {
  opacity: 0.5;
  cursor: default;
}
@media (max-width: 639px) {
  .visual-toggle {
    padding: 0;
  }
  .visual-options button {
    padding: 0 6px;
  }
}
</style>

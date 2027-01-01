<template>
  <section class="rounded-panel border border-white/10 bg-white/4 p-4">
    <div class="flex flex-wrap items-center gap-3">
      <div class="min-w-44 flex-1">
        <h2 class="font-semibold">Local files</h2>
        <p class="mt-1 text-sm text-muted">
          Spotify keeps local audio on your device. Choose the original files to add them to this
          {{ collection.kind }} on the server.
        </p>
      </div>
      <UiButton icon="upload" :disabled="busy" @click="choose(null)">Add audio files</UiButton>
    </div>
    <div v-for="row in collection.local_files" :key="row.position"
      class="mt-3 flex items-center gap-3 border-t border-white/10 pt-3">
      <span class="tabular text-sm text-muted">{{ row.position + 1 }}</span>
      <div class="min-w-0 flex-1">
        <p class="truncate font-medium">{{ row.name || 'Local track' }}</p>
        <p class="truncate text-sm text-muted">{{ row.artist }}</p>
      </div>
      <UiButton size="sm" :disabled="busy || added.has(row.position)" @click="choose(row.position)">
        {{ added.has(row.position) ? 'Added' : 'Choose file' }}
      </UiButton>
    </div>
    <input ref="picker" type="file" accept=".mp3,.m4a,.flac,.wav,.ogg,.opus" class="hidden" @change="upload" />
    <p v-if="status" role="status" class="mt-3 break-words text-sm" :class="failed ? 'text-danger' : 'text-muted'">
      {{ status }}
    </p>
  </section>
</template>

<script setup>
import { reactive, ref } from 'vue'
import UiButton from '../ui/UiButton.vue'
import API from '/src/model/api'
import { useLibrary } from '/src/model/library'

const props = defineProps({ collection: { type: Object, required: true } })
const library = useLibrary()
const picker = ref(null)
const status = ref('')
const failed = ref(false)
const busy = ref(false)
const added = reactive(new Set())
let position = null

function choose(slot) {
  position = slot
  picker.value.multiple = slot === null
  picker.value.value = ''
  picker.value.click()
}

async function upload(event) {
  const files = Array.from(event.target.files)
  if (!files.length || busy.value) return
  const { kind, spotify_id: sid } = props.collection
  const errors = []
  let count = 0
  busy.value = true
  failed.value = false
  for (const [index, file] of files.entries()) {
    status.value = `Adding ${index + 1} of ${files.length}…`
    try {
      if (file.size > 96 * 1024 * 1024) throw new Error('Choose a file under 96 MB.')
      await API.importLocalAudio(file, { kind, sid, position })
      if (position !== null) added.add(position)
      count++
    } catch (err) {
      errors.push(`${file.name} — ${err.response?.data?.detail || err.message}`)
    }
  }
  failed.value = errors.length > 0
  status.value = [`${count} of ${files.length} in your library.`, ...errors].join(' ')
  busy.value = false
  if (count) {
    library.refreshSoon(0)
    await library.refreshPlaylists()
  }
}
</script>

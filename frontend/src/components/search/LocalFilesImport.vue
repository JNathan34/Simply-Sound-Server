<template>
  <section class="rounded-panel border border-white/10 bg-white/4 p-4">
    <div class="flex flex-wrap items-center gap-3">
      <div class="min-w-44 flex-1">
        <h2 class="font-semibold">Local files</h2>
        <p class="mt-1 text-sm text-muted">
          <template v-if="pending.length">
            Match {{ pending.length }} local {{ pending.length === 1 ? 'track' : 'tracks' }} by filename.
            Only the files you confirm go to your server.
          </template>
          <template v-else-if="added.size">All listed local tracks added.</template>
          <template v-else>Missing local songs? Select the originals together to add them to this {{ collection.kind }}.</template>
        </p>
      </div>
      <div class="flex flex-wrap gap-2">
        <UiButton v-if="pending.length && supportsFolders" variant="primary" size="sm"
          :disabled="busy" @click="folder.click()">Choose folder</UiButton>
        <UiButton size="sm" :disabled="busy" @click="choose(null)">
          {{ pending.length ? 'Match files' : 'Add audio files' }}
        </UiButton>
      </div>
    </div>

    <div v-if="matches.length" class="mt-4">
      <div class="flex items-center justify-between gap-2">
        <strong>{{ matches.length }} of {{ pending.length }} matched</strong>
        <UiButton size="sm" :disabled="busy" @click="matches = []; status = ''">Clear</UiButton>
      </div>
      <div class="my-2 max-h-72 overflow-y-auto">
        <label v-for="entry in matches" :key="entry.row.position"
          class="flex cursor-pointer items-center gap-3 border-t border-white/10 py-2">
          <input v-model="entry.checked" type="checkbox" :disabled="busy" class="size-4 shrink-0 accent-primary" />
          <span class="min-w-0">
            <span class="block truncate font-medium">{{ entry.row.name }} {{ entry.row.artist ? ' · ' + entry.row.artist : '' }}</span>
            <span class="block truncate text-sm text-muted" :title="entry.file.name">{{ entry.file.name }}</span>
          </span>
        </label>
      </div>
      <UiButton variant="primary" icon="upload" :disabled="busy || !selected.length"
        @click="upload(selected)">Import {{ selected.length }}</UiButton>
    </div>
    <p v-if="status" role="status" class="mt-3 break-words text-sm" :class="failed ? 'text-danger' : 'text-muted'">
      {{ status }}
    </p>
    <details v-if="missing.length" class="mt-3">
      <summary class="cursor-pointer text-sm font-medium">{{ missing.length }} unmatched · Choose individually</summary>
      <div class="max-h-64 overflow-y-auto">
        <div v-for="row in missing" :key="row.position" class="flex items-center gap-3 border-t border-white/10 py-2">
          <span class="tabular text-sm text-muted">{{ row.position + 1 }}</span>
          <div class="min-w-0 flex-1">
            <p class="truncate font-medium">{{ row.name || 'Local track' }}</p>
            <p class="truncate text-sm text-muted">{{ row.artist }}</p>
          </div>
          <UiButton size="sm" :disabled="busy" @click="choose(row)">Choose file</UiButton>
        </div>
      </div>
    </details>
    <input ref="folder" type="file" webkitdirectory multiple class="hidden" @change="picked" />
    <input ref="picker" type="file" accept=".mp3,.m4a,.flac,.wav,.ogg,.opus" class="hidden" @change="picked" />
  </section>
</template>

<script setup>
import { computed, onBeforeUnmount, reactive, ref } from 'vue'
import { v4 as uuid } from 'uuid'
import UiButton from '../ui/UiButton.vue'
import API from '/src/model/api'
import { useAuth } from '/src/model/auth'
import { useLibrary } from '/src/model/library'
import { matchLocalAudio } from '/src/lib/localAudio'

const props = defineProps({ collection: { type: Object, required: true } })
const auth = useAuth()
const library = useLibrary()
const supportsFolders = 'webkitdirectory' in document.createElement('input')
const picker = ref(null)
const folder = ref(null)
const status = ref('')
const failed = ref(false)
const busy = ref(false)
const added = reactive(new Set())
const matches = ref([])
const pending = computed(() => (props.collection.local_files || []).filter(row => !added.has(row.position)))
const missing = computed(() => {
  const positions = new Set(matches.value.map(item => item.row.position))
  return pending.value.filter(row => !positions.has(row.position))
})
const selected = computed(() => matches.value.filter(item => item.checked))
let target = null
let disposed = false
onBeforeUnmount(() => { disposed = true })

function choose(row) {
  target = row
  picker.value.multiple = !row
  picker.value.click()
}

function picked(event) {
  const files = Array.from(event.target.files)
  event.target.value = ''
  if (!files.length || busy.value) return
  if (event.target === picker.value) {
    if (target) return upload([{ row: target, file: files[0] }])
    if (!pending.value.length) return upload(files.map(file => ({ file })))
  }
  const found = matchLocalAudio(pending.value, files)
  const byPosition = new Map(matches.value.map(item => [item.row.position, item]))
  for (const entry of found) byPosition.set(entry.row.position, { ...entry, checked: true })
  matches.value = Array.from(byPosition.values()).sort((a, b) => a.row.position - b.row.position)
  failed.value = false
  status.value = found.length ? '' : 'No clear matches. Try another folder or choose the missing tracks individually.'
}

async function upload(entries) {
  if (busy.value || !entries.length) return
  const { kind, spotify_id: sid } = props.collection
  const account = auth.user.value?.id
  const batch = uuid()
  const errors = []
  let count = 0
  busy.value = true
  failed.value = false
  for (const [index, { file, row }] of entries.entries()) {
    if (disposed) return
    if (account !== auth.user.value?.id) {
      errors.push('Account changed. Reopen this playlist.')
      break
    }
    status.value = 'Adding ' + (index + 1) + ' of ' + entries.length + '…'
    try {
      if (file.size > 96 * 1024 * 1024) throw new Error('Choose a file under 96 MB.')
      await API.importLocalAudio(file, { kind, sid, position: row?.position, batch, account })
      if (row) added.add(row.position)
      count++
    } catch (err) {
      errors.push(file.name + ' — ' + (err.response?.data?.detail || err.message))
      if ([401, 403].includes(err.response?.status)) break
    }
  }
  if (disposed) return
  matches.value = matches.value.filter(item => !added.has(item.row.position))
  failed.value = errors.length > 0
  status.value = [count + ' of ' + entries.length + ' in your library.', ...errors.slice(0, 3)].join(' ')
  busy.value = false
  if (count) {
    library.refreshSoon(0)
    await library.refreshPlaylists()
  }
}
</script>

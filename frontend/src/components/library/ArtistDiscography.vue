<template>
  <div v-if="loading" class="grid grid-cols-2 gap-5 sm:grid-cols-4 lg:grid-cols-5" role="status">
    <UiSkeleton v-for="index in 5" :key="index" class="aspect-square rounded-xl" />
  </div>
  <div v-else-if="failed" class="flex items-center gap-4 text-sm text-muted">
    {{ t('finder.failed') }}
    <UiButton size="sm" @click="load(artistId)">{{ t('common.retry') }}</UiButton>
  </div>
  <div v-else-if="candidates.length && !artistId" class="flex flex-wrap gap-3">
    <UiButton v-for="person in candidates" :key="person.artist_id" @click="load(person.artist_id)">
      <img v-if="person.cover_url" :src="deezerImage(person.cover_url)" alt="" class="size-7 rounded-full" />
      {{ person.name }}
    </UiButton>
  </div>
  <p v-else-if="!albums.length" class="text-sm text-muted">{{ t('finder.noAlbums') }}</p>
  <template v-else>
    <UiChips v-if="types.length > 2" v-model="filter" :items="types" />
    <div class="grid grid-cols-2 gap-x-5 gap-y-7 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 2xl:grid-cols-6">
      <MediaTile
        v-for="album in visible" :key="album.album_id"
        :to="{ name: 'FinderBrowse', query: { artist: artistId, album: album.album_id } }"
        :title="album.name" :name="album.name" :cover="deezerImage(album.cover_url)"
        :subtitle="[album.release_type, album.year].filter(Boolean).join(' · ')" :playable="false"
      >
        <template #overlay>
          <UiIconButton
            :icon="queued.has(album.album_id) ? 'check' : 'download'"
            :label="t('finder.downloadAlbum') + ' · ' + album.name" photo round
            :disabled="busy.has(album.album_id) || queued.has(album.album_id)"
            @click="request(album)"
          />
        </template>
      </MediaTile>
    </div>
  </template>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import MediaTile from './MediaTile.vue'
import UiChips from '../ui/UiChips.vue'
import UiButton from '../ui/UiButton.vue'
import UiIconButton from '../ui/UiIconButton.vue'
import UiSkeleton from '../ui/UiSkeleton.vue'
import { useI18n } from '/src/i18n'
import { deezerImage } from '/src/lib/deezerImage'
import { missingTracks } from '/src/lib/finder'
import API from '/src/model/api'
import { useFinder } from '/src/model/finder'
import { useLibrary } from '/src/model/library'
import { useDownloadManager } from '/src/model/download'
import { useUi } from '/src/model/ui'
import { libraryOnly } from '/src/model/musicPolicy'

const props = defineProps({
  name: { type: String, required: true },
  tracks: { type: Array, required: true },
})
const { t } = useI18n()
const finder = useFinder()
const library = useLibrary()
const dm = useDownloadManager()
const ui = useUi()
const artistId = ref('')
const candidates = ref([])
const albums = ref([])
const filter = ref('')
const failed = ref(false)
const loading = ref(true)
const busy = reactive(new Set())
const queued = reactive(new Set())
const types = computed(() => [
  { id: '', label: t('finder.discography'), count: albums.value.length },
  ...Array.from(new Set(albums.value.map(item => item.release_type).filter(Boolean)), id => ({
    id, label: id, count: albums.value.filter(item => item.release_type === id).length,
  })),
])
const visible = computed(() => albums.value.filter(item => !filter.value || item.release_type === filter.value))

// Several artists can have exactly the same name. Use a saved recording
// to identify the right one, leaving the chooser available if ambiguous.
function creditedArtist(songs, titles) {
  const ids = new Set((songs || [])
    .filter(song => song.deezer_artist_id && titles.has(song.name?.trim().toLowerCase()))
    .map(song => String(song.deezer_artist_id)))
  if (ids.size === 1) return candidates.value.find(item => String(item.artist_id) === [...ids][0])
}

async function load(id = '') {
  loading.value = true
  failed.value = false
  try {
    if (!id) {
      const { data } = await API.finderSearch(props.name)
      const results = data.artists || []
      const exact = results.filter(item => item.name.trim().toLowerCase() === props.name.trim().toLowerCase())
      candidates.value = exact.length ? exact : results
      if (!exact.length) return
      let match = exact.length === 1 ? exact[0] : null
      if (!match) {
        const titles = new Set(props.tracks.map(track => track.title?.trim().toLowerCase()).filter(Boolean))
        match = creditedArtist(data.songs, titles)
        if (!match && titles.size) {
          const title = [...titles][0]
          const lookup = await API.finderSearch(`${props.name} ${title}`).catch(() => null)
          match = creditedArtist(lookup?.data?.songs, new Set([title]))
        }
      }
      if (!match) return
      id = match.artist_id
    }
    artistId.value = id
    const releases = await finder.artistAlbums(id)
    albums.value = [...new Map(releases.map(item => [item.album_id, item])).values()]
  } catch {
    failed.value = true
  } finally {
    loading.value = false
  }
}
onMounted(() => load())

async function request(album) {
  const id = album.album_id
  if (busy.has(id) || libraryOnly.value) return
  busy.add(id)
  try {
    const details = await finder.album(id)
    if (!details?.tracks?.length || libraryOnly.value) throw new Error()
    const missing = missingTracks(details.tracks, library.findTrack)
    const count = missing.length ? await dm.fromSongs(missing) : 0
    queued.add(id)
    ui.toast(count ? t('toast.queuedTracks', { count, name: album.name }) : t('search.inLibrary'), { kind: 'success' })
  } catch (err) {
    ui.toast(err?.response?.data?.detail || t('toast.actionFailed'), { kind: 'error' })
  } finally {
    busy.delete(id)
  }
}
</script>

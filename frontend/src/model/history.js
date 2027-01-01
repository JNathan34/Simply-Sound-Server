// "Jump back in": the albums, playlists and artists played recently.
import { ref } from 'vue'

const LIMIT = 12
const recent = ref([]),
  searches = ref([])
let write = null,
  revision = 0,
  activeOwner = null

// Never adopt the old browser-wide lists. Their owner is unknown.
export async function startHistory(uid, request, onError) {
  if (activeOwner === uid) return
  const generation = ++revision
  activeOwner = uid
  write = null
  recent.value = []
  searches.value = []
  if (!uid) return
  let loaded = false
  const changed = new Set()
  function persist(type, items) {
    if (!loaded) {
      changed.add(type)
      return
    }
    request(uid, type, items).catch(onError)
  }
  write = persist
  try {
    const data = await request(uid)
    if (revision !== generation || data.accountId !== uid) return
    loaded = true
    // A search or play may have already happened during the initial request.
    const previous = (data.web_contexts || []).filter(
      (e) => e.title && ['Album', 'Artist', 'Playlist'].includes(e.route?.name)
    )
    recent.value = [
      ...recent.value,
      ...previous.filter((e) => !recent.value.some((item) => item.id === e.id)),
    ].slice(0, LIMIT)
    if (!changed.has('web_searches') || searches.value.length)
      searches.value = [
        ...new Set([...searches.value, ...(data.web_searches || [])]),
      ].slice(0, 10)
    for (const key of changed)
      persist(key, key === 'web_searches' ? searches.value : recent.value)
  } catch {
    if (generation === revision) {
      activeOwner = null
      onError()
    }
  }
}
function setSearches(items) {
  searches.value = items
  write?.('web_searches', items)
}

function entryId(entry) {
  return `${entry.type}:${entry.title}:${entry.subtitle || ''}`
}

function playlistNameOf(entry) {
  return String(entry?.route?.query?.name || '')
}

/** `entry`: { type, title, subtitle, route, cover } */
function remember(entry) {
  if (!entry?.type || !entry?.title) return
  const id = entryId(entry)
  const next = [
    { ...entry, id, playedAt: Date.now() },
    ...recent.value.filter((item) => item.id !== id),
  ].slice(0, LIMIT)
  recent.value = next
  write?.('web_contexts', next)
}

function retitlePlaylist(previous, name, displayName = name) {
  const from = String(previous || '')
  const to = String(name || '')
  if (!from || !to || (from === to && displayName === to)) return
  const next = []
  const seen = new Set()
  for (const entry of recent.value) {
    let item = entry
    if (entry.type === 'playlist') {
      const listed = playlistNameOf(entry)
      if (listed === from || entry.title === from) {
        const route = entry.route
          ? {
              ...entry.route,
              query: { ...(entry.route.query || {}), name: to },
            }
          : { name: 'Playlist', query: { name: to } }
        item = { ...entry, title: displayName, route }
        item.id = entryId(item)
      }
    }
    if (seen.has(item.id)) continue
    seen.add(item.id)
    next.push(item)
  }
  recent.value = next
  write?.('web_contexts', next)
}

export function useHistory() {
  return { recent, remember, retitlePlaylist, searches, setSearches }
}

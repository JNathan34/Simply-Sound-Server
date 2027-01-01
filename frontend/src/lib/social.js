// Chat ids are nanoseconds. Quote only integer tokens outside strings before
// JSON.parse can round them, including in browsers without reviver.context.
export function readSocial(raw) {
  if (typeof raw !== 'string') return raw
  return JSON.parse(
    raw.replace(/"(?:[^"\\]|\\.)*"|\d{16,}/g, (token) =>
      token.startsWith('"') ? token : '"' + token + '"'
    )
  )
}

// Android shares collections as a human label followed by a same-server URL.
// Rebuild a local route from known fields only. Other URLs stay ordinary text.
export function sharedCollection(text, origin) {
  const lines = text.split('\n')
  let url
  try {
    url = new URL(lines.pop())
  } catch {
    return null
  }
  if (url.origin !== origin || url.username || url.password) return null
  const label = lines[0]?.trim()
  const params = url.searchParams
  const name = params.get('name')
  if (url.pathname === '/library/playlist' && name?.trim())
    return {
      label: label || name,
      type: 'playlist',
      to: { name: 'Playlist', query: { name } },
    }
  const artist = params.get('artist')
  const title = params.get('title')
  if (
    url.pathname === '/library/album' &&
    artist?.trim() &&
    title?.trim() &&
    params.get('albumId')
  )
    return {
      label: label || title,
      type: 'album',
      to: { name: 'Album', query: { artist, title } },
    }
  return null
}

export function avatar(value) {
  if (!value) return ''
  const type = value.startsWith('R0lG')
    ? 'gif'
    : value.startsWith('UklG')
      ? 'webp'
      : value.startsWith('iVB')
        ? 'png'
        : 'jpeg'
  return 'data:image/' + type + ';base64,' + value
}

export function friendsFirst(people, invitations, presence = new Map()) {
  const invited = new Set(invitations.map((r) => r.sender.id))
  const rank = (id) => (presence.get(id)?.title ? 2 : Number(presence.has(id)))
  return people
    .filter((p) => p.state === 'friend')
    .map((p) => ({ ...p, activity: presence.get(p.id) }))
    .sort(
      (a, b) =>
        Number(invited.has(b.id)) - Number(invited.has(a.id)) ||
        Number(!!b.unread) - Number(!!a.unread) ||
        rank(b.id) - rank(a.id)
    )
}

export function messagePage(previous, incoming, older = false) {
  const fresh = [...incoming].reverse()
  if (older)
    return [
      ...fresh.filter((m) => !previous.some((old) => old.id === m.id)),
      ...previous,
    ]
  if (incoming.length < 50) return fresh
  return [...previous.filter((m) => m.id < fresh[0].id), ...fresh]
}

export function roomSnapshot(player, ids) {
  const key = (t) => ids.get(t?.file) || ''
  const track = key(player.currentTrack.value)
  return {
    track,
    playing: !!track && player.isPlaying.value && !player.isBuffering.value,
    position: track
      ? Math.max(0, Math.floor(player.currentTime.value * 1000))
      : 0,
    queue: player.upcoming.value
      .slice(0, 12)
      .map((row) => key(row.track))
      .filter(Boolean),
  }
}

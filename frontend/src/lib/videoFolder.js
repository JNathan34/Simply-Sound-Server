// Only names and File handles from the user's selection. Never read, copy or
// upload an entire folder. Duplicate names must not select an arbitrary clip.
function key(name) {
  return name
    .normalize('NFKC')
    .toLowerCase()
    .replace(/\s*(?:\(|\[)(?:official\s+)?(?:music\s+)?video(?:\)|\])\s*$/i, '')
    .replace(/[^\p{L}\p{N}]+/gu, ' ')
    .trim()
}
function stem(name) {
  return name
    .split(/[\\/]/)
    .pop()
    .replace(/\.[^.]+$/, '')
}

export function indexVideos(files) {
  const byName = new Map()
  let count = 0
  function add(name, file) {
    const id = key(name)
    if (id)
      byName.set(id, byName.has(id) && byName.get(id) !== file ? null : file)
  }
  for (const file of files) {
    if (!/\.(mp4|webm|m4v|mov)$/i.test(file.name)) continue
    count++
    const name = stem(file.name)
    add(name, file)
    const parent = file.webkitRelativePath?.split('/').at(-2)
    if (parent) add(parent + ' ' + name, file)
  }
  return {
    count,
    match(track) {
      const title = track.title || track.name
      const artists = [track.artist, track.artists?.[0]].filter(Boolean)
      const names = title ? artists.map((artist) => artist + ' ' + title) : []
      names.push(stem(track.file || ''), title)
      for (const name of names) {
        if (!name) continue
        const id = key(name)
        if (byName.has(id)) return byName.get(id)
      }
      return null
    },
  }
}

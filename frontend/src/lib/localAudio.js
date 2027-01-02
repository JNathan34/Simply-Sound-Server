const audioExtension = /\.(?:mp3|m4a|flac|wav|ogg|opus)$/i
const trackNumber = /^\s*\d{1,3}(?:\s*[-._]\s*|\s+)/
const key = value => (value || '').normalize('NFD').replace(/\p{M}+/gu, '')
  .toLowerCase().replace(/[^\p{L}\p{N}]+/gu, ' ').trim()

export function eligibleAudio(file) {
  return audioExtension.test(file.name) && file.size > 0 && file.size <= 96 * 1024 * 1024
}

// Match against filenames on the device. Neither directory paths nor the
// rest of a folder's contents need to leave the browser.
export function matchLocalAudio(rows, files) {
  const index = new Map()
  for (const file of files) {
    if (!eligibleAudio(file)) continue
    const stem = file.name.replace(audioExtension, '')
    for (const title of new Set([key(stem), key(stem.replace(trackNumber, ''))])) {
      if (!title) continue
      if (!index.has(title)) index.set(title, new Set())
      index.get(title).add(file)
    }
  }
  const matches = []
  const used = new Map()
  for (const row of rows) {
    const title = key((row.name || '').replace(audioExtension, ''))
    if (!title) continue
    const artist = key(row.artist)
    const named = new Set()
    if (artist) {
      for (const name of [artist + ' ' + title, title + ' ' + artist]) {
        for (const file of index.get(name) || []) named.add(file)
      }
    }
    const candidates = named.size ? named : index.get(title)
    if (candidates?.size !== 1) continue
    const [file] = candidates
    used.set(file, (used.get(file) || 0) + 1)
    matches.push({ row, file })
  }
  return matches.filter(({ file }) => used.get(file) === 1)
}

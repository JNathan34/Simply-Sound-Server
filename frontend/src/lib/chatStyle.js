export function parseStyle(value) {
  if (typeof value !== 'string' || !value.startsWith('CS1:')) return null
  try {
    const style = JSON.parse(value.slice(4))
    return { ...style, look: style.look || {} }
  } catch {
    return null
  }
}
export const hex = (n) => '#' + (n & 0xffffff).toString(16).padStart(6, '0')
const ink = (n) => {
  const rgb = [16, 8, 0]
    .map((shift) => ((n >> shift) & 255) / 255)
    .map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4))
  return rgb[0] * 0.2126 + rgb[1] * 0.7152 + rgb[2] * 0.0722 > 0.179
    ? '#08090b'
    : '#fff'
}
export function chatStyle(style, picture) {
  if (!style) return null
  const l = style.look,
    accent = hex(l.accent ?? 0x23dc87),
    sent = l.secondary ?? 0x14533d,
    received = l.cards ?? 0x22252b,
    canvas = l.canvas ?? 0x101215
  const a =
    'color-mix(in srgb,' + accent + ' ' + (l.strength ?? 65) + '%,transparent)'
  const b =
    'color-mix(in srgb,' +
    hex(sent) +
    ' ' +
    (l.strength ?? 65) +
    '%,transparent)'
  const scenes = {
    Stars:
      'radial-gradient(circle at 10px 15px,' +
      a +
      ' 1px,transparent 1.8px),radial-gradient(circle at 37px 5px,' +
      a +
      ' .6px,transparent 1.5px)',
    Waves:
      'repeating-radial-gradient(ellipse at 15% 140%,transparent 0 33px,' +
      b +
      ' 35px,transparent 37px 50px)',
    Aurora:
      'radial-gradient(ellipse at 5% 20%,' +
      a +
      ',transparent 55%),radial-gradient(ellipse at 95% 80%,' +
      b +
      ',transparent 58%)',
    Gradient: 'linear-gradient(140deg,' + a + ',transparent 60%,' + b + ')',
  }
  const speed = l.speed ?? 45
  const fade =
    'color-mix(in srgb,' +
    hex(canvas) +
    ' ' +
    (100 - (l.strength ?? 65)) +
    '%,transparent)'
  return {
    '--sent': hex(sent),
    '--sent-ink': ink(sent),
    '--received': hex(received),
    '--received-ink': ink(received),
    '--chat-radius': (13 * (l.rounding ?? 100)) / 100 + 'px',
    '--chat-font': (15 * (l.textSize ?? 100)) / 100 + 'px',
    '--chat-opacity': (style.opacity ?? 100) + '%',
    '--thread-accent': accent,
    '--canvas-ink': ink(canvas),
    backgroundColor: hex(canvas),
    backgroundImage: picture
      ? 'linear-gradient(' + fade + ',' + fade + '),url("' + picture + '")'
      : scenes[l.backdrop] || 'none',
    backgroundSize: picture
      ? 'cover'
      : l.backdrop === 'Stars'
        ? '73px 81px,113px 107px'
        : '155% 150%',
    animation:
      !picture && speed && ['Aurora', 'Stars', 'Waves'].includes(l.backdrop)
        ? 'thread-motion ' +
          (64 - 0.52 * speed) +
          's ease-in-out infinite alternate'
        : 'none',
  }
}

// Only a random reference is synced. The original stays in this browser.
async function wallpaper(slot, data) {
  const db = await new Promise((resolve, reject) => {
    const req = indexedDB.open('sound-chat-wallpapers', 1)
    req.onupgradeneeded = () => req.result.createObjectStore('images')
    req.onsuccess = () => resolve(req.result)
    req.onerror = () => reject(req.error)
  })
  try {
    return await new Promise((resolve, reject) => {
      const tx = db.transaction('images', data ? 'readwrite' : 'readonly')
      const store = tx.objectStore('images')
      const request = store.get(slot)
      if (data)
        request.onsuccess = () => {
          // Retain the applied image while a new save is pending or fails.
          const entries = request.result || []
          const next = entries.filter(
            (row) => row.id === data.previous && row.id !== data.id
          )
          if (data.file) next.push({ id: data.id, file: data.file })
          store.put(next, slot)
        }
      tx.oncomplete = () => resolve(request.result)
      tx.onabort = () => reject(tx.error)
    })
  } finally {
    db.close()
  }
}
export async function loadWallpaper(slot, id) {
  const entry = await wallpaper(slot)
  return entry?.find((row) => row.id === id)?.file || null
}
export const saveWallpaper = (slot, id, file, previous) =>
  wallpaper(slot, { id, file, previous })

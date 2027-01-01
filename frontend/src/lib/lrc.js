// LRC (time-synced lyrics) parsing for the Now playing lyrics panel.

const TIME_TAG = /\[(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?\]/g
const WORD_TAG = /<(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?>/g
const seconds = (min, sec, frac = '0') =>
  Number(min) * 60 + Number(sec) + Number(frac) / 10 ** frac.length
// `[offset:+500]`: every line shows that many milliseconds sooner.
const OFFSET_TAG = /^\s*\[offset:\s*([+-]?\d+)\s*\]\s*$/i

/**
 * Parse LRC text into `[{ time, text }]` sorted by time (seconds).
 * A line with several time tags (`[00:10][00:40]Chorus`) yields one
 * entry per tag; metadata tags (`[ar:...]`) and blank lines are skipped,
 * but an `[offset:N]` header moves every line N ms sooner.
 */
export function parseLrc(source) {
  const lines = []
  let offset = 0
  for (const raw of String(source || '').split(/\r?\n/)) {
    const header = raw.match(OFFSET_TAG)
    if (header) offset += Number(header[1]) / 1000
    const tags = [...raw.matchAll(TIME_TAG)]
    if (!tags.length) continue
    const times = tags.map(([, m, s, f]) => seconds(m, s, f))
    const marks = []
    let removed = 0
    const clean = raw
      .replace(TIME_TAG, '')
      .replace(WORD_TAG, (tag, m, s, f, index) => {
        marks.push({ index: index - removed, at: seconds(m, s, f) - times[0] })
        removed += tag.length
        return ''
      })
    const text = clean.trim()
    const leading = clean.length - clean.trimStart().length
    for (const mark of marks) {
      mark.index = Math.min(text.length, Math.max(0, mark.index - leading))
    }
    for (const time of times) {
      lines.push(marks.length ? { time, text, marks } : { time, text })
    }
  }
  if (offset) {
    for (const line of lines) {
      const shifted = line.time - offset
      line.time = Math.max(0, shifted)
      if (shifted < 0 && line.marks) {
        line.marks = line.marks.map((mark) => ({
          ...mark,
          at: mark.at + shifted,
        }))
      }
    }
  }
  return lines.sort((a, b) => a.time - b.time)
}

// Use enhanced LRC when supplied. Otherwise estimate word lengths within the
// line, stopping short of long rests. All times here are relative to the line.
export function lyricChunks({ text, time, marks }, nextTime) {
  const available = nextTime > time ? nextTime - time : Infinity
  if (marks?.length && marks.every((m, i) => !i || m.at >= marks[i - 1].at)) {
    const bounds = text.slice(0, marks[0].index).trim()
      ? [{ index: 0, at: 0 }]
      : []
    for (const mark of marks) {
      const at = Math.max(0, mark.at)
      if (bounds.at(-1)?.at !== at) bounds.push({ ...mark, at })
    }
    const timed = bounds
      .map(({ index, at }, i) => {
        const next = bounds[i + 1]
        const value = text.slice(index, next?.index)
        const end = Math.min(
          available,
          next?.at ?? at + Math.max(0.9, value.length * 0.145)
        )
        return { value, at, end }
      })
      .filter((c) => c.value.trim() && c.end > c.at)
    if (timed.length) return timed
  }
  const words =
    text.match(
      /(?:[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}]|[^\s\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}]+)\s*/gu
    ) || []
  const weights = words.map(
    (word) =>
      3 +
      Math.min(word.trim().length, 10) +
      (/[, .!?;:…]$/.test(word.trim()) ? 2 : 0)
  )
  const total = weights.reduce((a, b) => a + b, 0)
  const span = Math.min(available, Math.max(1.6, total * 0.115))
  let pos = 0
  return words.map((value, i) => {
    const at = (pos * span) / total
    pos += weights[i]
    return { value, at, end: (pos * span) / total }
  })
}

/** Index of the line being sung at `seconds`, or -1 before the first. */
export function activeLineIndex(lines, seconds) {
  let lo = 0
  let hi = lines.length - 1
  let found = -1
  while (lo <= hi) {
    const mid = (lo + hi) >> 1
    if (lines[mid].time <= seconds) {
      found = mid
      lo = mid + 1
    } else {
      hi = mid - 1
    }
  }
  return found
}

// LRC only times the start of a line, so how long it is sung is a guess:
// until the next line, but no longer than a slow singer would need, or a
// line before an untimed solo would crawl across the whole solo.
const SECONDS_PER_CHAR = 0.25
const MIN_SUNG_SECONDS = 3

/** How much of line `index` has been sung at `seconds`, from 0 to 1. */
export function lineProgress(lines, index, seconds) {
  const line = lines[index]
  if (!line) return 0
  const gap = (lines[index + 1]?.time ?? Infinity) - line.time
  const sung = Math.min(
    gap,
    Math.max(MIN_SUNG_SECONDS, line.text.length * SECONDS_PER_CHAR)
  )
  if (sung <= 0) return 1
  return Math.min(1, Math.max(0, (seconds - line.time) / sung))
}

/**
 * Seconds left, whole and capped at `max`, before singing starts again:
 * the dots that count a singer in during an intro or an instrumental gap.
 * 0 while a line is being sung or no words are left.
 */
export function countInBeats(lines, seconds, max = 3) {
  const index = activeLineIndex(lines, seconds)
  if (index >= 0 && lines[index].text) return 0
  const next = lines.slice(index + 1).find((line) => line.text)
  if (!next) return 0
  return Math.min(max, Math.max(0, Math.ceil(next.time - seconds)))
}

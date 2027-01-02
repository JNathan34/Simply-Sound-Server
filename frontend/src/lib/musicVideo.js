// Music videos in Now playing (issue #680): the video plays muted next to
// the song, which keeps the sound (equalizer, normalization, lyrics
// timing all follow the audio). These rules keep the picture in step.

/** How far (s) the picture may drift from the song before it jumps. */
export const DRIFT_LIMIT = 0.35

/**
 * What to do to the <video> so it shows the moment the song is at:
 * `{ seek, play, pause }` — `seek` a time or null. Shorter videos loop in time
 * with the song, including after a seek, late start or resume.
 */
export function videoSyncAction({
  audioTime = 0,
  videoTime = 0,
  duration = 0,
  playing = false,
  videoPaused = true,
}) {
  const end = Number(duration) || 0
  const time = Math.max(0, Number(audioTime) || 0)
  const target = end > 0 ? time % end : time
  const position = Number(videoTime) || 0
  // The two clocks can be on opposite sides of the same loop boundary.
  const delta = Math.abs(target - position)
  const drift = end > 0 ? Math.min(delta, Math.abs(end - delta)) : delta
  return {
    seek: drift > DRIFT_LIMIT ? target : null,
    play: playing && videoPaused,
    pause: !playing && !videoPaused,
  }
}

/**
 * Where to put a video whose picture has black bars burnt in, so the
 * picture alone covers a `boxWidth` x `boxHeight` area (like
 * `object-fit: cover`, but on the picture instead of the whole frame):
 * `{left, top, width, height}` in px, or null to just cover the box
 * (no bars, or nothing measured yet).
 */
export function coverPicture(crop, boxWidth, boxHeight) {
  if (!crop || !(boxWidth > 0) || !(boxHeight > 0)) return null
  const {
    width,
    height,
    x,
    y,
    video_width: frameW,
    video_height: frameH,
  } = crop
  if (!(width > 0 && height > 0 && frameW > 0 && frameH > 0)) return null
  const scale = Math.max(boxWidth / width, boxHeight / height)
  return {
    left: boxWidth / 2 - (x + width / 2) * scale,
    top: boxHeight / 2 - (y + height / 2) * scale,
    width: frameW * scale,
    height: frameH * scale,
  }
}

// ── Music videos on the search page ─────────────────────────────────────

/**
 * What saving the search result `video` does (`video.library` is the
 * library song it belongs to, or null):
 * - 'saved': it already is that song's video;
 * - 'save': the song has no video yet, this one is saved next to it;
 * - 'replace': the song has another video, an admin may swap it;
 * - 'taken': the song has another video, only an admin can swap it;
 * - 'song': the song isn't in the library — download it with the video;
 * - 'queued': that download was asked for (`video.song_queued`).
 */
export function videoSaveAction(video, isAdmin = false) {
  const song = video?.library
  if (!song?.file) return video?.song_queued ? 'queued' : 'song'
  if (song.saved) return 'saved'
  if (!song.has_video) return 'save'
  return isAdmin ? 'replace' : 'taken'
}

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { effectScope, nextTick, ref } from 'vue'
import { directVideoLink, useLyricsVideo } from '../model/lyricsVideo'
import { indexVideos } from '../lib/videoFolder'
import { forgetMusicVideos } from '../model/musicVideo'

const api = vi.hoisted(() => ({
  getVideoLink: vi.fn(),
  getMusicVideo: vi.fn(),
  setVideoLink: vi.fn(),
}))
vi.mock('../model/api', () => ({ default: api }))
const visibility = ref('visible')
const reduced = ref(false)
vi.mock('@vueuse/core', () => ({
  useDocumentVisibility: () => visibility,
  useMediaQuery: () => reduced,
}))

let scope
const url = 'https://media.example/clip.mp4'
const setup = ({ phone = false, show = true, enabled = true } = {}) => {
  const track = ref({ file: 'a.wav' })
  const active = ref(show)
  const mobile = ref(phone)
  const playVideos = ref(enabled)
  const video = scope.run(() =>
    useLyricsVideo(track, { active, mobile, playVideos })
  )
  return { track, active, video, playVideos }
}
async function settle() {
  await nextTick()
  await nextTick()
  await nextTick()
}

beforeEach(() => {
  visibility.value = 'visible'
  reduced.value = false
  scope = effectScope()
  api.getVideoLink.mockResolvedValue({ data: { url: '' } })
  api.getMusicVideo.mockResolvedValue({ data: { url: '/library' } })
  api.setVideoLink.mockImplementation(async (_, url) => ({ data: { url } }))
})
afterEach(() => {
  scope.stop()
  forgetMusicVideos()
  vi.restoreAllMocks()
  vi.resetAllMocks()
  vi.unstubAllGlobals()
})

describe('lyrics media', () => {
  it('uses only direct HTTPS links and never persists query strings', () => {
    expect(directVideoLink(url, true)).toBe(url)
    expect(directVideoLink(url + '?expires=tomorrow')).toBe(
      url + '?expires=tomorrow'
    )
    expect(directVideoLink(url + '?expires=tomorrow', true)).toBe('')
    for (const link of [
      url + '#x',
      'https:///clip.mov',
      'https://user:pass@host/path.mp4',
      'file:///clip.mp4',
      'https://example.com/page',
      'https://youtu.be/url.mp4',
      'http://host/video.mp4',
    ]) {
      expect(directVideoLink(link)).toBe('')
    }
  })
  it.each(['mobile', 'off', 'reduced', 'cellular', 'saveData'])(
    'avoids automatic requests under %s',
    async (mode) => {
      reduced.value = mode === 'reduced'
      vi.stubGlobal('navigator', {
        connection: {
          type: mode === 'cellular' ? 'cellular' : 'wifi',
          saveData: mode === 'saveData',
        },
      })
      const { video } = setup({
        phone: mode === 'mobile',
        enabled: mode !== 'off',
      })
      await settle()
      expect(api.getVideoLink).not.toHaveBeenCalled()
      expect(api.getMusicVideo).not.toHaveBeenCalled()
      video.chooseVideo(true)
      await settle()
      expect(video.src.value).toBe('/library')
    }
  )
  it('only shows a private video in the visible lyrics panel and skips shared media', async () => {
    api.getVideoLink.mockResolvedValue({ data: { url } })
    const { video, active } = setup({ show: false })
    expect(api.getVideoLink).not.toHaveBeenCalled()
    active.value = true
    await settle()
    expect(video.src.value).toBe(url)
    visibility.value = 'hidden'
    expect(video.src.value).toBe('')
    visibility.value = 'visible'
    expect(video.src.value).toBe(url)
    expect(api.getMusicVideo).not.toHaveBeenCalled()
    await video.setLink('', true)
    expect(api.setVideoLink).toHaveBeenCalledWith('a.wav', '')
    expect(video.src.value).toBe('')
  })
  it('ignores results for earlier tracks and releases a local file on close', async () => {
    let resolve
    api.getVideoLink.mockImplementationOnce(
      () =>
        new Promise((r) => {
          resolve = r
        })
    )
    const { track, video, active } = setup()
    track.value = { file: 'b.wav' }
    await settle()
    resolve({ data: { url } })
    await settle()
    expect(video.src.value).toBe('/library')
    const revoke = vi.spyOn(URL, 'revokeObjectURL')
    video.openFile(new Blob(['test']))
    const local = video.src.value
    expect(local).toMatch(/^blob:/)
    active.value = false
    expect(revoke).toHaveBeenCalledWith(local)
    expect(video.src.value).toBe('')
    expect(api.setVideoLink).not.toHaveBeenCalled()
  })
  it('keeps a temporary link in the tab and clears it at the next song', async () => {
    const { track, video } = setup()
    await video.setLink(url + '?token=example', false)
    expect(video.src.value).toBe(url + '?token=example')
    expect(api.setVideoLink).not.toHaveBeenCalled()
    track.value = { file: 'b.wav', isPodcast: true }
    await settle()
    expect(video.src.value).toBe('')
    expect(video.local.value).toBe('')
  })
  it('does not let a late save replace another song', async () => {
    let resolve
    api.setVideoLink.mockImplementationOnce(
      () =>
        new Promise((r) => {
          resolve = r
        })
    )
    const { track, video } = setup()
    const save = video.setLink(url, true)
    track.value = { file: 'b.wav' }
    resolve({ data: { url } })
    await save
    await settle()
    expect(video.src.value).toBe('/library')
    expect(video.saved.value).toBe('')
  })

  it('matches artist and title or a unique filename, never ambiguous videos', () => {
    const clip = { name: 'Artist - Daybreak (Official Video).mp4' }
    const other = {
      name: 'Daybreak.webm',
      webkitRelativePath: 'Local/Another/Daybreak.webm',
    }
    const folder = indexVideos([
      clip,
      other,
      { name: 'Daybreak.mov' },
      { name: '03. Coast.m4v' },
      { name: 'ignore.txt' },
    ])
    expect(folder.count).toBe(4)
    expect(folder.match({ artist: 'artist', title: 'Daybreak' })).toBe(clip)
    expect(folder.match({ artist: 'Another', title: 'Daybreak' })).toBe(other)
    expect(folder.match({ file: 'Daybreak.wav' })).toBeNull()
    expect(folder.match({ file: 'Music/03. Coast.flac' }).name).toBe(
      '03. Coast.m4v'
    )
  })

  it('uses one folder video at a time, releases it on track change and honours explicit picks', async () => {
    const { track, video, active } = setup()
    const revoke = vi.spyOn(URL, 'revokeObjectURL')
    const clip = (name) => Object.assign(new Blob(['test']), { name })
    video.selectFolder([clip('a.mp4'), clip('b.webm')])
    await settle()
    const first = video.src.value
    expect(first).toMatch(/^blob:/)
    expect(api.getMusicVideo).not.toHaveBeenCalled()
    track.value = { file: 'b.wav' }
    await settle()
    expect(revoke).toHaveBeenCalledWith(first)
    const second = video.src.value
    expect(second).toMatch(/^blob:/)
    expect(second).not.toBe(first)
    video.openFile(clip('one.mp4'))
    expect(revoke).toHaveBeenCalledWith(second)
    active.value = false
    expect(video.src.value).toBe('')
    active.value = true
    await settle()
    expect(video.src.value).toMatch(/^blob:/)
    video.selectFolder(null)
    await settle()
    expect(video.src.value).toBe('/library')
    expect(api.setVideoLink).not.toHaveBeenCalled()
  })
})

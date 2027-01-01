import { afterEach, describe, expect, it } from 'vitest'

const { useHistory, startHistory, jumpBackIn } =
  await import('../model/history')

describe('history', () => {
  afterEach(() => {
    startHistory(null)
  })

  it('ignores delayed responses from a different listener', async () => {
    let resolve
    const first = startHistory(
      1,
      () =>
        new Promise((done) => {
          resolve = done
        })
    )
    await startHistory(2, async () => ({ accountId: 2 }))
    resolve({ accountId: 1, web_searches: ['first account'] })
    await first
    expect(useHistory().searches.value).toEqual([])
  })

  it('keeps the last two playlists above four distinct, playable library songs after reload', async () => {
    let items
    await startHistory(8, async (accountId, action, value) => {
      if (action === 'web_contexts') items = value
      return { accountId }
    })
    const history = useHistory()
    for (const title of ['Old', 'Afternoon', 'Evening']) {
      history.remember({
        type: 'playlist',
        title,
        route: { name: 'Playlist', query: { name: title } },
      })
    }
    const files = new Map()
    for (let i = 0; i < 16; i++) {
      const file = i + '.mp3'
      files.set(file, { file, title: 'Track ' + i, artist: 'Sample' })
      history.remember({ type: 'song', title: 'Same title', file })
    }
    history.remember({
      type: 'album',
      title: 'Album',
      route: { name: 'Album' },
    })
    await startHistory(null)
    await startHistory(8, async (accountId) => ({
      accountId,
      web_contexts: items,
    }))
    const library = {
      findPlaylist: (name) => ({ name, title: name }),
      tracksByFile: { value: files },
    }
    const picks = jumpBackIn(history.recent.value, library)
    expect(picks.map((p) => p.title)).toEqual([
      'Evening',
      'Afternoon',
      'Track 15',
      'Track 14',
      'Track 13',
      'Track 12',
    ])
    expect(picks[2].track).toBe(files.get('15.mp3'))
    files.clear()
    expect(jumpBackIn(history.recent.value, library)).toHaveLength(2)
    await startHistory(9, async (accountId) => ({ accountId }))
    expect(jumpBackIn(history.recent.value, library)).toEqual([])
  })

  it('rewrites a renamed playlist in Jump back in', async () => {
    let stored
    await startHistory(1, async (accountId, key, list) => {
      stored = list
      return { accountId }
    })
    const history = useHistory()
    history.remember({
      type: 'playlist',
      title: 'tesdte',
      route: { name: 'Playlist', query: { name: 'tesdte' } },
      cover: '/cover?file=a.mp3',
    })
    history.retitlePlaylist('tesdte', 'Late night')
    expect(history.recent.value).toHaveLength(1)
    expect(history.recent.value[0]).toMatchObject({
      title: 'Late night',
      route: { name: 'Playlist', query: { name: 'Late night' } },
    })
    expect(stored[0].title).toBe('Late night')
  })
})

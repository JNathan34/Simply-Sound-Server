import { afterEach, describe, expect, it } from 'vitest'

const { useHistory, startHistory } = await import('../model/history')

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

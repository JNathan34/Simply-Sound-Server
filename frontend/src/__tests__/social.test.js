import { describe, expect, it } from 'vitest'
import {
  friendsFirst,
  sharedCollection,
  readSocial,
  roomSnapshot,
  messagePage,
  avatar,
} from '../lib/social'
import { entryScript } from '../lib/webUpdate'

it('opens only same-server album and playlist cards with their original names', () => {
  const server = 'https://music.test'
  const parse = (link) => sharedCollection('Listen\n' + link, server)
  expect(parse(server + '/library/playlist?name=A%20%26%20B').to).toEqual({
    name: 'Playlist',
    query: { name: 'A & B' },
  })
  expect(
    parse(server + '/library/album?artist=North&title=Lights&albumId=a').to.name
  ).toBe('Album')
  expect(parse(server + '.invalid/library/playlist?name=Bad')).toBeNull()
  expect(parse('javascript:alert(1)')).toBeNull()
  expect(parse(server + '/library/playlist')).toBeNull()
})

describe('Simply Sound web and mobile social contract', () => {
  it('keeps the exact server identifiers for media, unsend and chat pagination', () => {
    const message = readSocial(
      '{"id":1812345678987654321,"mine":true,"time":1812345678987,"body":"1812345678987654321"}'
    )
    expect(message.id).toBe('1812345678987654321')
    expect(message.body).toBe(message.id)
    expect(message.time).toBe(1812345678987)
  })
  it('puts invitations ahead of unread messages without mixing in requests', () => {
    const people = [
      { id: 1, state: 'friend' },
      { id: 2, state: 'friend', unread: 1 },
      { id: 3, state: 'pending' },
      { id: 4, state: 'friend' },
    ]
    expect(
      friendsFirst(people, [{ sender: { id: 4 } }]).map((p) => p.id)
    ).toEqual([4, 2, 1])
  })
  it('shows only friends and clears their live song on the next idle snapshot', () => {
    const people = [1, 2, 3, 4].map((id) => ({
      id,
      state: id === 4 ? 'request' : 'friend',
    }))
    const activity = new Map([
      [2, { id: 2 }],
      [3, { id: 3, title: 'City lights' }],
      [4, { id: 4 }],
    ])
    const friends = friendsFirst(people, [], activity)
    expect(friends.map((f) => f.id)).toEqual([3, 2, 1])
    expect(friends[0].activity.title).toBe('City lights')
    expect(friendsFirst(people, [], new Map())[2].activity).toBeUndefined()
  })
  it('merges older messages and drops unsent ones when refreshed', () => {
    const old = [{ id: '2' }, { id: '3' }]
    expect(
      messagePage(old, [{ id: '2' }, { id: '1' }], true).map((m) => m.id)
    ).toEqual(['1', '2', '3'])
    expect(messagePage(old, [{ id: '3' }])).toEqual([{ id: '3' }])
  })
  it('uses only visible mobile library IDs and reports milliseconds', () => {
    const player = {
      currentTrack: { value: { file: 'one' } },
      isPlaying: { value: true },
      isBuffering: { value: false },
      currentTime: { value: 1.25 },
      upcoming: {
        value: [{ track: { file: 'two' } }, { track: { file: 'private' } }],
      },
    }
    expect(
      roomSnapshot(
        player,
        new Map([
          ['one', 't1'],
          ['two', 't2'],
        ])
      )
    ).toEqual({ track: 't1', queue: ['t2'], playing: true, position: 1250 })
    expect(roomSnapshot(player, new Map()).playing).toBe(false)
  })
  it('shows the saved photo when present', () => {
    expect(avatar('/9j/')).toBe('data:image/jpeg;base64,/9j/')
    expect(avatar('')).toBe('')
  })
  it('checks the built entry point and ignores unrelated html', () => {
    expect(
      entryScript(
        '<script type="module" crossorigin src="/assets/main-D1_2.js"></script>'
      )
    ).toBe('/assets/main-D1_2.js')
    expect(entryScript('<script src="external.js"></script>')).toBeUndefined()
  })
})

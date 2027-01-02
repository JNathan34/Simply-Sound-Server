import { describe, expect, it } from 'vitest'

import { libraryTabs, openingTab } from '../lib/libraryStart'

describe('opening Library', () => {
  it.each(libraryTabs)('opens the preferred %s tab', (choice) => {
    expect(openingTab('', choice, 'albums')).toBe(choice)
  })

  it('keeps direct links and Back destinations ahead of the default', () => {
    expect(openingTab('playlists', 'artists', 'tracks')).toBe('playlists')
  })

  it('uses the account history only when requested and handles empty accounts', () => {
    expect(openingTab(undefined, 'last', 'artists')).toBe('artists')
    expect(openingTab('', 'last', undefined)).toBe('tracks')
    expect(openingTab('', 'removed', 'invalid')).toBe('tracks')
  })
})

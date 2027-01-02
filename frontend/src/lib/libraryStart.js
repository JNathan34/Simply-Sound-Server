export const libraryTabs = ['tracks', 'albums', 'artists', 'playlists', 'videos']

// Explicit destinations (including shared playlist links) always take priority.
export function openingTab(requested, start, last) {
  if (libraryTabs.includes(requested)) return requested
  if (libraryTabs.includes(start)) return start
  return libraryTabs.includes(last) ? last : 'tracks'
}

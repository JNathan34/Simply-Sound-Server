import { expect, it, vi } from 'vitest'
import { reactive, ref, nextTick } from 'vue'
import { useSharedTrack } from '../model/sharedTrack'

it('resolves one song, rejects unsafe IDs and ignores a late response after navigating', async () => {
  const route = reactive({ query: { track: 't1234567890abcdef' } })
  let finish
  const lookup = vi.fn().mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    .mockResolvedValueOnce({ data: { file: 'right.flac' } }).mockRejectedValueOnce(new Error('not visible'))
  const { id, file, loading } = useSharedTrack(route, ref('tracks'), lookup)
  expect(loading.value).toBe(true)
  route.query.track = 't1234567890abcde0'
  await nextTick()
  finish({ data: { file: 'old.flac' } })
  await nextTick()
  expect(file.value).toBe('right.flac')
  route.query.track = 't1234567890abcde1'
  await nextTick()
  await nextTick()
  expect(file.value).toBe('')
  route.query.track = '../private'
  await nextTick()
  expect(lookup).toHaveBeenCalledTimes(3)
  route.query = {}
  await nextTick()
  expect(id.value).toBe('')
  expect(loading.value).toBe(false)
})

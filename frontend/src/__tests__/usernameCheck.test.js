import { effectScope, nextTick, ref } from 'vue'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { useUsernameCheck } from '../model/useUsernameCheck'

let scope, name, signup, check, state, recheck

beforeEach(() => {
  vi.useFakeTimers()
  scope = effectScope()
  name = ref('')
  signup = ref(true)
  check = vi.fn().mockResolvedValue({ data: { available: true } })
  const result = scope.run(() => useUsernameCheck(name, signup, check))
  state = result.nameState
  recheck = result.recheck
})

afterEach(() => {
  scope.stop()
  vi.useRealTimers()
})

async function type(value, wait = 350) {
  name.value = value
  await nextTick()
  await vi.advanceTimersByTimeAsync(wait)
}

it('only checks a valid username after a pause in typing', async () => {
  await type('ab')
  await type('bad name')
  expect(state.value).toBe('invalid')
  await type('amy', 200)
  await type('amy_2', 349)
  expect(state.value).toBe('checking')
  expect(check).not.toHaveBeenCalled()
  await vi.advanceTimersByTimeAsync(1)
  expect(check).toHaveBeenCalledTimes(1)
  expect(check.mock.calls[0][0]).toBe('amy_2')
  expect(state.value).toBe('available')
})

it('ignores a late result even if the request ignores cancellation', async () => {
  let finish
  check.mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
  check.mockResolvedValueOnce({ data: { available: false } })
  await type('first')
  await type('second')
  expect(check.mock.calls[0][1].aborted).toBe(true)
  finish({ data: { available: true } })
  await nextTick()
  expect(state.value).toBe('taken')
})

it('cancels a pending check on leaving sign up', async () => {
  await type('another', 200)
  signup.value = false
  await nextTick()
  await vi.advanceTimersByTimeAsync(350)
  expect(check).not.toHaveBeenCalled()
  expect(state.value).toBe('idle')
})

it('avoids claiming availability on failure and rechecks after conflicts', async () => {
  check.mockRejectedValueOnce(new Error('Offline'))
  await type('radio')
  expect(state.value).toBe('offline')
  check.mockResolvedValueOnce({ data: { available: false } })
  recheck()
  await nextTick()
  await vi.advanceTimersByTimeAsync(350)
  expect(state.value).toBe('taken')
})

import { ref, watch } from 'vue'

export function useUsernameCheck(username, signup, check) {
  const nameState = ref('idle')
  // A slower response for an earlier spelling must never mark a new one available.
  const checkAgain = ref(0)
  watch([username, signup, checkAgain], ([name, active], _, onCleanup) => {
    if (!active || !name) {
      nameState.value = 'idle'
      return
    }
    if (name.length < 3 && /^[a-zA-Z0-9._-]+$/.test(name)) {
      nameState.value = 'idle'
      return
    }
    if (!/^[a-zA-Z0-9._-]{3,32}$/.test(name)) {
      nameState.value = 'invalid'
      return
    }
    nameState.value = 'checking'
    const controller = new AbortController()
    const { signal } = controller
    const delay = setTimeout(async () => {
      try {
        const { data } = await check(name, signal)
        if (signal.aborted) return
        if (data.available === false) {
          nameState.value = 'taken'
        } else {
          nameState.value = data.available === true ? 'available' : 'offline'
        }
      } catch {
        if (!signal.aborted) nameState.value = 'offline'
      }
    }, 350)
    onCleanup(() => {
      clearTimeout(delay)
      controller.abort()
    })
  })
  return { nameState, recheck: () => checkAgain.value++ }
}

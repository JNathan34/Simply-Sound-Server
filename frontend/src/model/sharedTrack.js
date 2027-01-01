import { computed, ref, watch } from 'vue'

// Resolve the opaque mobile ID under the viewer's own library permissions.
// A link never contains the music file path or a device token.
export function useSharedTrack(route, tab, lookup) {
  const id = computed(() => tab.value === 'tracks' ? String(route.query.track || '') : '')
  const file = ref('')
  const loading = ref(false)
  watch(id, async (value, _, onCleanup) => {
    let stale = false
    onCleanup(() => { stale = true })
    file.value = ''
    loading.value = Boolean(value)
    if (!value) return
    try {
      if (!/^t[0-9a-f]{16}$/.test(value)) return
      const { data } = await lookup(value)
      if (!stale) file.value = data.file || ''
    } catch {
      // An expired or inaccessible song uses the library's empty state.
    } finally {
      if (!stale) loading.value = false
    }
  }, { immediate: true })
  return { id, file, loading }
}

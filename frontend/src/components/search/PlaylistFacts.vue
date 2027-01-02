<template>
  <span ref="label" class="tabular">{{ facts }}</span>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { useElementVisibility } from '@vueuse/core'
import { useI18n } from '/src/i18n'
import API from '/src/model/api'

const props = defineProps({ url: String, count: Number, lengthLabel: String })
const label = ref(null)
const visible = useElementVisibility(label)
const { t } = useI18n()
const stats = ref(null)
const id = computed(
  () =>
    props.url?.match(
      /^https:\/\/(?:www\.)?deezer\.com\/(?:[a-z]{2}\/)?playlist\/(\d+)\/?(?:[?#].*)?$/
    )?.[1]
)
watch(id, () => {
  stats.value = null
})
watch([id, visible], ([key, shown], _, cleanup) => {
  if (!key || !shown || stats.value) return
  let active = true
  const timer = setTimeout(async () => {
    try {
      const result = await API.playlistStats(key)
      if (active) stats.value = result.data
    } catch {
      // Keep the search count and any runtime from a resolved link.
    }
  }, 240)
  cleanup(() => {
    active = false
    clearTimeout(timer)
  })
})
const facts = computed(() => {
  const { duration, fans, nb_tracks } = stats.value || {}
  const minutes = Math.floor(duration / 60)
  const hours = Math.floor(minutes / 60)
  const length =
    duration > 0
      ? hours
        ? t('common.lengthHours', { hours, minutes: minutes % 60 })
        : minutes
          ? t('common.lengthMinutes', { minutes })
          : '<1 min'
      : props.lengthLabel
  return [
    t('common.tracks', { count: nb_tracks || props.count }),
    length,
    Number.isInteger(fans) &&
      (fans === 1 ? '1 fan' : fans.toLocaleString() + ' fans'),
  ]
    .filter(Boolean)
    .join(' · ')
})
</script>

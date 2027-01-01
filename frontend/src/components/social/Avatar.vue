<template>
  <span
    class="person-photo"
    :style="{
      width: size + 'px',
      height: size + 'px',
      fontSize: Math.round(size * 0.36) + 'px',
    }"
    aria-hidden="true"
  >
    <img
      v-if="person?.avatar"
      :src="avatar(person.avatar)"
      alt=""
      class="size-full object-cover"
    />
    <template v-else>{{
      (person?.name || person?.handle || '?')
        .split(/\s+/)
        .slice(0, 2)
        .map((part) => part[0])
        .join('')
        .toUpperCase()
    }}</template>
  </span>
</template>
<script setup>
import { avatar } from '/src/lib/social'
defineProps({ person: Object, size: { type: Number, default: 44 } })
</script>

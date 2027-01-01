<template>
  <img src="/simply-sound.svg" :width="size" :height="size" alt="Simply Sound" class="shrink-0" />
</template>

<script setup>
defineProps({ size: { type: Number, default: 28 } })
</script>

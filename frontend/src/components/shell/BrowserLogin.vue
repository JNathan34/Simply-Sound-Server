<template>
  <div class="flex flex-col items-center gap-4 text-center">
    <div v-if="qr" class="qr-tile" aria-label="Scan with your phone camera">
      <svg :viewBox="'-4 -4 ' + (qr.size + 8) + ' ' + (qr.size + 8)" shape-rendering="crispEdges" role="img" aria-label="Simply Sound sign-in QR code">
        <path :d="qr.d" fill="#101613" />
      </svg>
      <AppLogo class="qr-logo" alt="" aria-hidden="true" />
    </div>
    <div aria-live="polite">
      <h2 class="text-display text-2xl font-bold">{{ title }}</h2>
      <p class="mt-2 text-sm text-muted">{{ description }}</p>
    </div>
    <template v-if="qr">
      <div class="match-number" aria-label="Matching number">{{ entry.number }}</div>
      <span class="text-sm tabular-nums text-muted">Expires in {{ formatCountdown(seconds) }}</span>
    </template>
    <UiButton v-else-if="state !== 'loading'" variant="primary" class="entry-action w-full" @click="start">
      Get a new code
    </UiButton>
    <button class="cursor-pointer py-2 text-sm font-semibold" type="button" @click="$emit('back')">Use email instead</button>
  </div>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import AppLogo from '../ui/AppLogo.vue'
import UiButton from '../ui/UiButton.vue'
import API from '/src/model/api'
import config from '/src/config.js'
import { formatCountdown, qrPath } from '/src/lib/auth'

defineEmits(['back'])
const state = ref('loading')
const entry = ref(null)
const seconds = ref(0)
const labels = {
  loading: ['Getting your code…', ''],
  waiting: ['Log in with your phone', 'Scan the code with your camera. Open Simply Sound and approve only if the numbers match.'],
  denied: ['Sign-in declined', 'This browser is still signed out.'],
  expired: ['Code expired', 'Get a fresh QR code to try again.'],
  error: ['Couldn’t connect', 'Try again in a moment or log in with email.'],
  limited: ['Please wait', 'Too many requests. Try again in two minutes.'],
}
const title = computed(() => labels[state.value][0])
const description = computed(() => labels[state.value][1])
const qr = computed(() => {
  if (state.value !== 'waiting' || !entry.value) return null
  const url = new URL((config.BASEURL || '').replace(/\/$/, '') + '/sign-in/phone.html', window.location.origin)
  url.hash = entry.value.scan
  return qrPath(url.href)
})
let timer, pollTimer, current, disposed = false

function finish(next, cancel = false) {
  clearTimeout(pollTimer)
  clearInterval(timer)
  if (current && cancel) API.pollBrowserLogin({ ...current, cancel: true }).catch(() => {})
  current = null
  entry.value = null
  state.value = next
}

async function start() {
  finish('loading', true)
  try {
    const { data } = await API.startBrowserLogin(Intl.DateTimeFormat().resolvedOptions().timeZone)
    const proof = { scan: data.scan, secret: data.secret }
    if (disposed) return void API.pollBrowserLogin({ ...proof, cancel: true }).catch(() => {})
    current = proof
    entry.value = { scan: data.scan, number: data.number }
    seconds.value = data.seconds
    const until = Date.now() + data.seconds * 1000
    state.value = 'waiting'
    timer = setInterval(() => {
      seconds.value = Math.max(0, Math.ceil((until - Date.now()) / 1000))
      if (!seconds.value) finish('expired', true)
    }, 1000)
    pollTimer = setTimeout(() => poll(proof), 1500)
  } catch (err) {
    finish(err?.response?.status === 429 ? 'limited' : 'error')
  }
}

async function poll(proof) {
  if (current !== proof) return
  try {
    const { data } = await API.pollBrowserLogin(proof)
    if (current !== proof) return
    if (data.state === 'approved') {
      finish('loading')
      window.location.reload()
      return
    }
    if (data.state !== 'waiting') return finish('denied')
  } catch (err) {
    if (current !== proof) return
    if (err?.response?.status === 410) return finish('expired')
    if (err?.response?.status === 409) return window.location.reload()
    if (err?.response && err.response.status < 500) return finish('error', true)
  }
  pollTimer = setTimeout(() => poll(proof), 1500)
}
onMounted(start)
onUnmounted(() => {
  disposed = true
  finish('expired', true)
})
</script>

<style scoped>
.qr-tile {
  display: grid;
  place-items: center;
  background: white;
  padding: 8px;
  border-radius: 22px;
  width: min(248px, 72vw);
}
.qr-tile > svg, .qr-logo {
  grid-area: 1 / 1;
}
.qr-tile > svg {
  width: 100%;
}
.qr-logo {
  width: 18%;
  height: auto;
  padding: 1.6%;
  background: white;
  border-radius: 25%;
  pointer-events: none;
}
.match-number {
  padding: 6px 15px 6px 21px;
  font-size: 23px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  letter-spacing: 6px;
  border-radius: 16px;
  background: var(--color-surface);
}
@media (max-height: 740px) {
  .qr-tile { width: min(208px, 72vw); padding: 6px; }
}
</style>

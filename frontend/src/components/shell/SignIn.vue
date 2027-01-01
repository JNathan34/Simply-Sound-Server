<template>
  <main class="sound-entry flex min-h-dvh items-center justify-center px-6 py-10 text-fg">
    <section class="flex w-full max-w-[360px] flex-col gap-6">
      <header class="flex flex-col items-center text-center">
        <AppLogo :size="120" class="entry-mark" />
        <h1 class="text-display mt-5 text-3xl font-bold tracking-tight">Simply Sound</h1>
        <p v-if="signup || linking || sent" class="mt-2 text-sm text-muted" aria-live="polite">
          {{ signup ? 'Choose a username and request access from the server owner.'
            : linking ? 'Already have a username? Enter your current password and the email you want to use for future logins.'
            : 'Request sent. Log in once the server owner approves your account.' }}
        </p>
      </header>
      <form v-if="localLoginEnabled" class="flex flex-col gap-4" @submit.prevent="submit">
        <UiInput v-if="signup || linking" v-model="username" :label="t('auth.username')"
          icon="user" :autocomplete="signup ? 'off' : 'username'" />
        <UiInput v-model="email" label="Email address" type="email" :autocomplete="linking || signup ? 'email' : 'username'" />
        <UiInput v-model="password" type="password" :label="t('auth.password')" icon="lock"
          :autocomplete="signup ? 'new-password' : 'current-password'" :error="error" />
        <UiButton type="submit" variant="primary" size="lg" class="entry-action"
          :loading="busy" :disabled="!ready">
          {{ signup ? 'Request approval' : linking ? 'Link email and log in' : 'Log in' }}
        </UiButton>
        <button v-if="signup || linking" type="button" class="cursor-pointer py-2 text-sm font-semibold" :disabled="busy" @click="show('login')">Back to login</button>
        <template v-else>
          <button v-if="auth.status.value?.account_requests" type="button"
            class="cursor-pointer rounded-full border border-line-3 py-3 text-sm font-semibold hover:bg-surface"
            :disabled="busy" @click="show('signup')">Sign up</button>
          <button type="button" class="cursor-pointer self-center py-2 text-sm font-medium text-muted hover:text-fg"
            :disabled="busy" @click="show('link')">Link an existing account</button>
        </template>
      </form>
      <p v-else-if="!oidcEnabled" class="text-center text-sm text-muted">Password login is disabled. Contact the server owner.</p>
      <UiButton v-if="oidcEnabled && !localLoginEnabled" variant="secondary" :loading="oidcBusy" @click="startOidc">
        {{ t('auth.oidcSignIn') }}
      </UiButton>
      <p v-if="oidcError" class="text-center text-sm text-danger">{{ t('auth.oidcFailed') }}</p>
    </section>

    <!-- A server upgraded from a version without accounts says so once. -->
    <UiModal
      :open="noticeOpen"
      :title="t('auth.noticeTitle')"
      @close="noticeOpen = false"
    >
      <div class="flex flex-col gap-4 text-sm text-pretty text-fg-2">
        <p>{{ t('auth.noticeBody') }}</p>
        <dl
          v-if="notice"
          class="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 rounded-control border border-line-2 bg-surface-2 px-4 py-3"
        >
          <dt class="text-muted">{{ t('auth.username') }}</dt>
          <dd class="font-mono font-semibold select-all">
            {{ notice.username }}
          </dd>
          <dt class="text-muted">{{ t('auth.password') }}</dt>
          <dd
            class="font-semibold"
            :class="notice.password ? 'font-mono select-all' : ''"
          >
            {{ notice.password || t('auth.noticeKeptPassword') }}
          </dd>
        </dl>
        <p class="text-muted">{{ t('auth.noticeChange') }}</p>
      </div>
      <template #footer>
        <UiButton variant="primary" @click="useNotice">
          {{ t('auth.noticeOk') }}
        </UiButton>
      </template>
    </UiModal>
  </main>
</template>

<script setup>
// Shown instead of the app while this browser isn't signed in (see
// model/auth.js).
import { computed, ref, watch } from 'vue'
import AppLogo from '../ui/AppLogo.vue'
import UiButton from '../ui/UiButton.vue'
import UiInput from '../ui/UiInput.vue'
import UiModal from '../ui/UiModal.vue'
import API from '/src/model/api'
import { useAuth } from '/src/model/auth'
import { useI18n } from '/src/i18n'

const { t } = useI18n()
const auth = useAuth()
const page = ref('login')
const signup = computed(() => page.value === 'signup')
const linking = computed(() => page.value === 'link')
const email = ref('')
const sent = ref(false)
const username = ref('')
const password = ref('')
const busy = ref(false)
const oidcBusy = ref(false)
const error = ref('')

const notice = computed(() => auth.status.value?.notice || null)
const localLoginEnabled = computed(
  () => auth.status.value?.local_login_enabled !== false
)
const oidcEnabled = computed(() => auth.status.value?.oidc_enabled === true)
const ready = computed(() => email.value.trim() && password.value && (page.value === 'login' || username.value.trim()))
const oidcError = computed(
  () => new URLSearchParams(window.location.search).get('auth_error') === 'oidc'
)
const noticeOpen = ref(false)
watch(
  notice,
  (value) => {
    if (value) noticeOpen.value = true
  },
  { immediate: true }
)

function useNotice() {
  show('link')
  username.value = notice.value?.username || username.value
  if (notice.value?.password) password.value = notice.value.password
  noticeOpen.value = false
}

function show(next) {
  page.value = next
  error.value = ''
  sent.value = false
  password.value = ''
}

async function submit() {
  if (!ready.value || busy.value) return
  busy.value = true
  error.value = ''
  if (signup.value) {
    try {
      await API.requestAccount({
        username: username.value.trim(),
        email: email.value.trim(),
        password: password.value,
      })
      show('login')
      sent.value = true
    } catch (err) {
      error.value = err?.response?.data?.detail || 'Could not send your request.'
    } finally {
      busy.value = false
    }
    return
  }
  const result = linking.value
    ? await auth.signIn(username.value.trim(), password.value, email.value.trim())
    : await auth.signIn(email.value.trim(), password.value)
  if (result !== true) {
    if (result === 'Wrong username or password')
      error.value = linking.value ? 'Check your username and current password.' : 'Check your email address and password.'
    else if (result === 'tooMany') error.value = t('auth.tooMany')
    else error.value = String(result)
    busy.value = false
  }
}

function startOidc() {
  oidcBusy.value = true
  window.location.assign('/api/auth/oidc')
}
</script>

<style scoped>
.sound-entry {
  background: linear-gradient(180deg, color-mix(in srgb, #1ed760 9%, var(--color-bg)), var(--color-bg) 52%);
}
.entry-mark {
  width: clamp(86px, 15vh, 132px);
  height: auto;
}
.sound-entry :deep(label + span) {
  min-height: 50px;
  border-radius: 16px;
  background: var(--color-surface);
}
.sound-entry .entry-action {
  min-height: 50px;
  border-radius: 999px;
  color: #07160d;
  background: #1ed760;
}
.sound-entry .entry-action:hover { background: #30e971; }
@media (max-height: 690px) {
  .sound-entry { padding-block: 20px; }
  .entry-mark { width: 80px; }
}
</style>

<template>
  <main class="flex min-h-dvh items-center justify-center bg-bg px-4 text-fg">
    <section
      class="flex w-full max-w-sm flex-col gap-6 rounded-panel border border-line-2 bg-surface p-6 sm:p-8"
    >
      <div class="flex flex-col items-center gap-3 text-center">
        <AppLogo :size="64" />
        <h1 class="text-display text-2xl font-semibold">
          {{ signup ? 'Sign up' : 'Simply Sound' }}
        </h1>
        <p class="text-sm text-muted">{{ signup ? 'The server owner will review your request before you can log in.' : sent ? 'Request sent. Log in once the server owner approves your account.' : signInBody }}</p>
      </div>
      <form
        v-if="localLoginEnabled"
        class="flex flex-col gap-4"
        @submit.prevent="submit"
      >
        <UiInput
          v-if="signup"
          v-model="email"
          label="Email address"
          type="email"
          autocomplete="email"
        />
        <UiInput
          v-model="username"
          :label="signup ? t('auth.username') : 'Email or username'"
          icon="user"
          autocomplete="username"
        />
        <UiInput
          v-model="password"
          type="password"
          :label="t('auth.password')"
          icon="lock"
          :autocomplete="signup ? 'new-password' : 'current-password'"
          :error="error"
        />
        <UiButton
          type="submit"
          variant="primary"
          size="lg"
          :loading="busy"
          :disabled="!username.trim() || !password || (signup && !email.trim())"
        >
          {{ signup ? 'Request approval' : t('auth.signIn') }}
        </UiButton>
        <button
          v-if="auth.status.value?.account_requests"
          type="button"
          class="cursor-pointer py-2 text-sm font-semibold text-accent"
          :disabled="busy"
          @click="toggleSignup"
        >
          {{ signup ? 'Back to login' : 'Sign up' }}
        </button>
      </form>
      <div
        v-if="localLoginEnabled && oidcEnabled"
        class="flex items-center gap-3 text-xs text-faint"
        aria-hidden="true"
      >
        <span class="h-px flex-1 bg-line-2" />
        <span>{{ t('auth.or') }}</span>
        <span class="h-px flex-1 bg-line-2" />
      </div>
      <UiButton
        v-if="oidcEnabled"
        type="button"
        variant="secondary"
        size="lg"
        icon="log-in"
        :loading="oidcBusy"
        @click="startOidc"
      >
        {{ t('auth.oidcSignIn') }}
      </UiButton>
      <p v-if="oidcError" class="text-center text-sm text-danger">
        {{ t('auth.oidcFailed') }}
      </p>
      <p v-if="localLoginEnabled" class="text-center text-[12px] text-faint">
        {{ t('auth.forgotHint') }}
      </p>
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
const signup = ref(false)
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
const signInBody = computed(() =>
  oidcEnabled.value && !localLoginEnabled.value
    ? t('auth.signInBodyOidcOnly')
    : t('auth.signInBody')
)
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
  username.value = notice.value?.username || username.value
  if (notice.value?.password) password.value = notice.value.password
  noticeOpen.value = false
}

function toggleSignup() {
  signup.value = !signup.value
  error.value = ''
  sent.value = false
  password.value = ''
}

async function submit() {
  if (!username.value.trim() || !password.value || busy.value) return
  busy.value = true
  error.value = ''
  if (signup.value) {
    try {
      await API.requestAccount({
        username: username.value.trim(),
        email: email.value.trim(),
        password: password.value,
      })
      toggleSignup()
      sent.value = true
    } catch (err) {
      error.value = err?.response?.data?.detail || 'Could not send your request.'
    } finally {
      busy.value = false
    }
    return
  }
  const result = await auth.signIn(username.value.trim(), password.value)
  if (result !== true) {
    if (result === 'Wrong username or password')
      error.value = t('auth.wrongPassword')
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

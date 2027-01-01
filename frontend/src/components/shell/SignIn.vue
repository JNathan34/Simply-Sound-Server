<template>
  <main class="sound-entry flex min-h-dvh items-center justify-center px-6 py-10 text-fg">
    <section class="flex w-full max-w-[360px] flex-col gap-6">
      <header v-if="page !== 'qr'" class="flex flex-col items-center text-center">
        <AppLogo :size="120" class="entry-mark" />
        <h1 class="text-display mt-5 text-3xl font-bold tracking-tight">{{ recovering ? 'Reset password' : 'Simply Sound' }}</h1>
        <p v-if="recovering || changed" class="mt-2 text-sm text-muted" role="status">
          {{ changed ? 'Password updated. Log in with your new password.'
            : verifying ? 'If ' + email.trim() + ' is linked to an account, a code is on its way. It expires in 10 minutes.'
            : 'Enter the email linked to your Simply Sound account.' }}
        </p>
        <p v-if="signup || linking || sent" class="mt-2 text-sm text-muted" aria-live="polite">
          {{ signup ? 'Choose a username and request access from the server owner.'
            : linking ? 'Already have a username? Enter your current password and the email you want to use for future logins.'
            : 'Request sent. Log in once the server owner approves your account.' }}
        </p>
      </header>
      <BrowserLogin v-if="page === 'qr'" @back="show('login')" />
      <form v-else-if="recovering" class="flex flex-col gap-4" @submit.prevent="resetPassword(false)">
        <UiInput v-if="!verifying" v-model="email" label="Email address" type="email" autocomplete="email" />
        <template v-else>
          <UiInput v-model="code" label="Six-digit code" inputmode="numeric" autocomplete="one-time-code" />
          <UiInput v-model="password" label="New password" type="password" autocomplete="new-password" hint="Use at least 8 characters." />
          <UiInput v-model="confirm" label="Confirm password" type="password" autocomplete="new-password" />
        </template>
        <p v-if="error" class="text-sm text-danger" role="alert">{{ error }}</p>
        <UiButton type="submit" variant="primary" size="lg" class="entry-action" :loading="busy"
          :disabled="!email.trim() || (verifying && (!code || !password || !confirm))">
          {{ verifying ? 'Reset password' : 'Send code' }}
        </UiButton>
        <button v-if="verifying" type="button" class="cursor-pointer py-2 text-sm font-semibold"
          :disabled="busy || seconds > 0" @click="resetPassword(true)">
          {{ seconds ? 'Resend code in ' + seconds + 's' : 'Resend code' }}
        </button>
        <button type="button" class="cursor-pointer py-2 text-sm text-muted" :disabled="busy"
          @click="show(verifying ? 'forgot' : 'login')">{{ verifying ? 'Change email' : 'Back to login' }}</button>
      </form>
      <form v-else-if="localLoginEnabled" class="flex flex-col gap-4" @submit.prevent="submit">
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
          <button v-if="auth.status.value?.browser_login" type="button"
            class="cursor-pointer flex items-center justify-center gap-2 rounded-full border border-line-3 py-3 text-sm font-semibold hover:bg-surface"
            :disabled="busy" @click="show('qr')">
            <svg viewBox="0 0 24 24" width="20" height="20" stroke="currentColor" stroke-width="2" fill="none" aria-hidden="true">
              <path d="M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h3v3h-3zM20 13v4m-7 3h4m3-1v3"/>
            </svg>
            Log in with QR code
          </button>
          <button v-if="auth.status.value?.password_reset" type="button"
            class="cursor-pointer self-center py-2 text-sm font-semibold" :disabled="busy" @click="show('forgot')">
            Forgot password?
          </button>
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
import { computed, onUnmounted, ref, watch } from 'vue'
import AppLogo from '../ui/AppLogo.vue'
import BrowserLogin from './BrowserLogin.vue'
import UiButton from '../ui/UiButton.vue'
import UiInput from '../ui/UiInput.vue'
import UiModal from '../ui/UiModal.vue'
import API from '/src/model/api'
import { useAuth } from '/src/model/auth'
import { useI18n } from '/src/i18n'

const { t } = useI18n()
const auth = useAuth()
const page = ref('login')
const verifying = computed(() => page.value === 'verify')
const recovering = computed(() => page.value === 'forgot' || verifying.value)
const changed = ref(false)
const code = ref('')
const confirm = ref('')
const seconds = ref(0)
let timer
onUnmounted(() => clearInterval(timer))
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

async function resetPassword(resend) {
  if (busy.value) return
  error.value = ''
  busy.value = true
  try {
    if (!verifying.value || resend) {
      await API.requestPasswordReset(email.value.trim())
      page.value = 'verify'
      code.value = ''
      seconds.value = 60
      clearInterval(timer)
      timer = setInterval(() => { if (--seconds.value <= 0) clearInterval(timer) }, 1000)
    } else {
      if (!/^[0-9]{6}$/.test(code.value.trim())) {
        error.value = 'Enter the six digits from the email.'
        return
      }
      if (password.value !== confirm.value) {
        error.value = 'Passwords do not match.'
        return
      }
      await API.confirmPasswordReset(email.value.trim(), code.value.trim(), password.value)
      show('login')
      changed.value = true
    }
  } catch (err) {
    error.value = err?.response?.status === 429 ? 'Too many attempts. Try again in 15 minutes.'
      : err?.response?.data?.detail || 'Unable to reset your password. Try again later.'
  } finally {
    busy.value = false
  }
}

function show(next) {
  clearInterval(timer)
  code.value = ''
  confirm.value = ''
  changed.value = false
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

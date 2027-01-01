<template>
  <main class="sound-entry text-fg">
    <div class="entry-panel">
      <div class="sleeve">
        <div class="brand text-display">
          <AppLogo :size="44" alt="" />
          Simply Sound
        </div>
        <div class="record" aria-hidden="true">
          <div class="record-label">
            <svg viewBox="0 0 100 100" fill="none" stroke="currentColor" stroke-linecap="round">
              <circle cx="50" cy="50" r="47" stroke-opacity=".5" stroke-width=".5"/>
              <circle cx="50" cy="50" r="4" fill="#131416"/>
              <path d="M29 29v4m6-8v12m6-18v24m6-16v8m6-14v20m6-16v12m6-14v16m6-10v4" stroke-width="3.6"/>
              <path d="M39 70h22m-18 4h14" stroke-width="1.5"/>
            </svg>
          </div>
        </div>
      </div>
      <section ref="entry" class="entry-content">
        <header v-if="page !== 'qr' && page !== 'pending'">
          <h1 class="text-display text-3xl font-bold tracking-tight">
            {{ checkingEmail ? 'Verify your email' : choosingPassword ? 'Create a password' : recovering ? 'Reset password' : signup ? 'Sign up' : 'Welcome back' }}
          </h1>
          <p v-if="checkingEmail" class="entry-copy">
            We sent a six-digit code to <strong>{{ email.trim() }}</strong>. It expires in 10 minutes.
          </p>
          <p v-else-if="choosingPassword" class="entry-copy">
            We’ll send a six-digit verification code to <strong>{{ email.trim() }}</strong>.
          </p>
          <p v-else-if="recovering || signup" class="entry-copy">
            {{ signup ? 'Enter your email and choose a username. You’ll set a password next.'
              : verifying ? 'If ' + email.trim() + ' is linked to an account, a code is on its way. It expires in 10 minutes.'
              : 'Enter your email to get a six-digit reset code.' }}
          </p>
          <p v-if="changed" class="entry-copy" role="status">
            Password updated. Log in with your new password.
          </p>
        </header>
        <BrowserLogin v-if="page === 'qr'" @back="show('login')" />
        <div v-else-if="page === 'pending'" class="flex flex-col gap-6">
          <div class="pending-icon"><AppIcon name="clock" :size="32" /></div>
          <div role="status">
            <h1 class="text-display text-3xl font-bold tracking-tight">Pending approval</h1>
            <p class="entry-copy">
              Your request is waiting for the server owner’s approval.
              Once approved, log in again to start listening.
            </p>
          </div>
          <UiButton class="entry-action" variant="primary" size="lg" @click="show('login')">
            Back to login
          </UiButton>
        </div>
        <form v-else-if="checkingEmail" class="flex flex-col gap-4" @submit.prevent="verifySignup">
          <label for="signup-code" class="text-sm font-semibold">Six-digit code</label>
          <input id="signup-code" :value="code" inputmode="numeric" autocomplete="one-time-code"
            class="name-control code-input" placeholder="000000" :readonly="busy"
            :aria-invalid="!!error" @input="updateCode" />
          <p v-if="error" class="text-sm text-danger" role="alert">{{ error }}</p>
          <UiButton type="submit" variant="primary" size="lg" class="entry-action"
            :loading="busy" :disabled="busy || code.length !== 6">Verify and request approval</UiButton>
          <button type="button" class="entry-link disabled:opacity-60" :disabled="busy || seconds > 0"
            @click="sendSignupCode">{{ seconds ? 'Resend code in ' + seconds + 's' : 'Resend code' }}</button>
          <button type="button" class="cursor-pointer py-2 text-sm text-muted" :disabled="busy"
            @click="show('signup')">Change email</button>
        </form>
        <form v-else-if="choosingPassword" class="flex flex-col gap-5" @submit.prevent="sendSignupCode">
          <!-- Associate the password with the email from the previous step for password managers. -->
          <input type="hidden" autocomplete="username" :value="email.trim()" />
          <UiInput v-model="password" :readonly="busy" type="password" :label="t('auth.password')" icon="lock"
            placeholder="At least 8 characters" autocomplete="new-password" :error="passwordError" />
          <UiInput v-model="confirm" :readonly="busy" type="password" label="Confirm password" icon="lock"
            placeholder="Enter your password again" autocomplete="new-password" :error="confirmError"
            @change="confirmEdited = true" />
          <p v-if="error" role="alert" class="text-sm text-danger">{{ error }}</p>
          <UiButton type="submit" variant="primary" size="lg" class="entry-action"
            :loading="busy" :disabled="!passwordsReady">Send code</UiButton>
          <button type="button" class="entry-link text-sm" :disabled="busy" @click="show('signup')">
            Back
          </button>
        </form>
        <form v-else-if="recovering" :key="page" class="flex flex-col gap-4" @submit.prevent="resetPassword(false)">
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
        <form v-else-if="localLoginEnabled" :key="page" class="flex flex-col gap-5" @submit.prevent="submit">
          <UiInput v-if="signup" v-model="email" label="Email address" type="email" inputmode="email" icon="mail"
            placeholder="you@example.com" autocomplete="email" :error="emailError" @change="emailEdited = true" />
          <div v-if="signup" class="username-field">
            <label for="signup-name" class="text-[13px] font-semibold text-fg-3">{{ t('auth.username') }}</label>
            <div class="name-control" :class="nameState">
              <input id="signup-name" :value="username" :readonly="busy" autocomplete="username" autocapitalize="none"
                spellcheck="false" placeholder="Choose a username" aria-describedby="username-status"
                :aria-invalid="nameInvalid" class="min-w-0 flex-1 text-sm outline-none"
                @input="updateUsername" />
              <AppIcon v-if="nameState === 'available'" name="check" class="positive" :size="21" :stroke-width="2.5" />
              <AppIcon v-else-if="nameInvalid" name="alert" class="text-danger" />
            </div>
            <span id="username-status" class="text-xs" aria-live="polite"
              :class="nameInvalid ? 'text-danger' : nameState === 'available' ? 'positive' : 'text-muted'">
              {{ nameMessage }}
            </span>
          </div>
          <template v-else>
            <UiInput v-model.username="email" :readonly="busy" label="Email or username" inputmode="email" icon="mail"
              placeholder="you@example.com" autocomplete="username" />
            <div class="password-field">
              <UiInput v-model="password" :readonly="busy" type="password" :label="t('auth.password')" icon="lock"
                placeholder="Enter your password" autocomplete="current-password" />
              <button v-if="auth.status.value?.password_reset" type="button"
                class="entry-link forgot" :disabled="busy" @click="show('forgot')">Forgot password?</button>
            </div>
          </template>
          <p v-if="error" role="alert" class="text-sm text-danger">{{ error }}</p>
          <UiButton type="submit" variant="primary" size="lg" class="entry-action"
            :loading="busy" :disabled="!ready">
            {{ signup ? 'Next' : 'Log in' }}
          </UiButton>
          <template v-if="!signup && auth.status.value?.browser_login">
            <div class="divider">or</div>
            <button type="button" class="qr-button" :disabled="busy" @click="show('qr')">
              <svg viewBox="0 0 24 24" width="19" height="19" stroke="currentColor" stroke-width="2" fill="none" aria-hidden="true">
                <path d="M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h3v3h-3zM20 13v4m-7 3h4m3-1v3"/>
              </svg>
              Log in with QR code
            </button>
          </template>
          <p v-if="signup || auth.status.value?.account_requests" class="text-center text-sm text-fg-3">
            {{ signup ? 'Already have an account?' : 'New to Simply Sound?' }}
            <button type="button" class="entry-link ml-1" :disabled="busy" @click="show(signup ? 'login' : 'signup')">
              {{ signup ? 'Log in' : 'Sign up' }}
            </button>
          </p>
        </form>
        <p v-else-if="!oidcEnabled" class="text-center text-sm text-muted">Password login is disabled. Contact the server owner.</p>
        <UiButton v-if="oidcEnabled && !localLoginEnabled" variant="secondary" :loading="oidcBusy" @click="startOidc">
          {{ t('auth.oidcSignIn') }}
        </UiButton>
        <p v-if="oidcError" class="text-center text-sm text-danger">{{ t('auth.oidcFailed') }}</p>
      </section>
    </div>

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
import AppIcon from '../ui/AppIcon.vue'
import AppLogo from '../ui/AppLogo.vue'
import BrowserLogin from './BrowserLogin.vue'
import UiButton from '../ui/UiButton.vue'
import UiInput from '../ui/UiInput.vue'
import UiModal from '../ui/UiModal.vue'
import API from '/src/model/api'
import { usernameInput } from '/src/lib/username'
import { useUsernameCheck } from '/src/model/useUsernameCheck'
import { useAuth } from '/src/model/auth'
import { useI18n } from '/src/i18n'

const { t } = useI18n()
const auth = useAuth()
const page = ref('login')
const entry = ref(null)
watch(page, (next) => {
  if (['signup', 'signup-password', 'verify-signup'].includes(next)) {
    entry.value?.querySelector('input:not([type="hidden"])')?.focus()
  }
}, { flush: 'post' })
const verifying = computed(() => page.value === 'verify')
const recovering = computed(() => page.value === 'forgot' || verifying.value)
const changed = ref(false)
const code = ref('')
const confirm = ref('')
const seconds = ref(0)
let timer
onUnmounted(() => clearInterval(timer))
const signup = computed(() => page.value === 'signup')
const choosingPassword = computed(() => page.value === 'signup-password')
const checkingEmail = computed(() => page.value === 'verify-signup')
const email = ref('')
const username = ref('')
const password = ref('')
const emailEdited = ref(false)
const confirmEdited = ref(false)
const busy = ref(false)
const oidcBusy = ref(false)
const error = ref('')

const notice = computed(() => auth.status.value?.notice || null)
const localLoginEnabled = computed(
  () => auth.status.value?.local_login_enabled !== false
)
const oidcEnabled = computed(() => auth.status.value?.oidc_enabled === true)
const { nameState } = useUsernameCheck(username, signup, API.checkUsername)
const nameInvalid = computed(() => ['invalid', 'taken'].includes(nameState.value))
const nameMessage = computed(() => ({
  idle: '3–32 letters, numbers, dots, dashes or underscores.',
  invalid: 'Use 3–32 letters, numbers, dots, dashes or underscores.',
  checking: 'Checking availability…',
  taken: 'That username is taken. Try another.',
  available: 'Username available',
  offline: 'We’ll check your username when you submit.',
})[nameState.value])
const emailValid = computed(() => {
  const value = email.value.trim()
  return value.length <= 254 && /^[^@\s]+@[^@\s.]+(?:\.[^@\s.]+)+$/.test(value)
})
const emailError = computed(() => emailEdited.value && !emailValid.value ? 'Enter a valid email address.' : '')
const ready = computed(() => signup.value
  ? emailValid.value && ['available', 'offline'].includes(nameState.value)
  : !!email.value.trim() && !!password.value)
const passwordLength = computed(() => Array.from(password.value).length)
const passwordError = computed(() =>
  passwordLength.value > 256 ? 'Use 256 characters or fewer.'
    : confirm.value && passwordLength.value < 8 ? 'Use at least 8 characters.' : '')
const confirmError = computed(() =>
  confirm.value !== password.value && (confirmEdited.value || !password.value.startsWith(confirm.value))
    ? 'Passwords do not match.' : '')
const passwordsReady = computed(() =>
  passwordLength.value >= 8 && passwordLength.value <= 256 && password.value === confirm.value)

watch(nameState, state => {
  if (state === 'taken') error.value = ''
})
watch([username, email, password, confirm], () => { error.value = '' }, { flush: 'sync' })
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

function updateUsername(event) {
  username.value = usernameInput(event.target).trim()
  if (event.target.value !== username.value) event.target.value = username.value
}

function useNotice() {
  show('login')
  email.value = notice.value?.username || ''
  if (notice.value?.password) password.value = notice.value.password
  noticeOpen.value = false
}

function startResendTimer(wait = 60) {
  seconds.value = wait
  clearInterval(timer)
  timer = setInterval(() => { if (--seconds.value <= 0) clearInterval(timer) }, 1000)
}

function updateCode(event) {
  code.value = event.target.value.replace(/\D/g, '').slice(0, 6)
  event.target.value = code.value
  error.value = ''
}

async function sendSignupCode() {
  if (busy.value || !passwordsReady.value || (!choosingPassword.value && !checkingEmail.value)) return
  if (checkingEmail.value && seconds.value) return
  error.value = ''
  busy.value = true
  try {
    const { data } = await API.sendSignupCode(username.value.trim(), email.value.trim())
    if (!data?.accepted) throw new Error()
    page.value = 'verify-signup'
    code.value = ''
    startResendTimer()
  } catch (err) {
    const response = err?.response
    if (response?.status === 422) show('signup')
    if (response?.status === 429 && checkingEmail.value)
      startResendTimer(Number(response.headers?.['retry-after']) || 60)
    error.value = response?.data?.detail || 'Could not send a verification email. Try again later.'
  } finally {
    busy.value = false
  }
}

async function verifySignup() {
  if (busy.value || !checkingEmail.value || !passwordsReady.value || !/^[0-9]{6}$/.test(code.value)) return
  busy.value = true
  error.value = ''
  try {
    const { data } = await API.requestAccount({
      username: username.value.trim(), email: email.value.trim(),
      password: password.value, code: code.value,
    })
    if (!data?.pending) throw new Error()
    show('pending')
  } catch (err) {
    if (err?.response?.status === 422) show('signup')
    error.value = err?.response?.data?.detail || 'Could not verify your email. Try again.'
  } finally {
    busy.value = false
  }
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
      startResendTimer()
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
  seconds.value = 0
  code.value = ''
  confirm.value = ''
  confirmEdited.value = false
  emailEdited.value = false
  changed.value = false
  if (next !== 'signup' && next !== 'signup-password') username.value = ''
  if ((next === 'forgot' || next === 'signup') && !email.value.includes('@')) email.value = ''
  page.value = next
  error.value = ''
  password.value = ''
}

async function submit() {
  if (!ready.value || busy.value) return
  if (signup.value) return show('signup-password')
  busy.value = true
  error.value = ''
  const result = await auth.signIn(email.value.trim().replace(/^@/, ''), password.value)
  if (result !== true) {
    if (result === 'pending_approval') show('pending')
    else if (result === 'Wrong username or password')
      error.value = 'Check your email or username and password.'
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
  --positive: #39df7a;
  --field-line: color-mix(in srgb, var(--color-fg) 15%, transparent);
  display: grid;
  min-height: 100dvh;
  place-items: center;
  padding: 32px;
  background: radial-gradient(ellipse at 30% 55%, #1594521a, transparent 60%), var(--color-bg);
}
:global([data-theme="light"] .sound-entry) { --positive: #087638; }
.entry-panel {
  display: grid;
  grid-template-columns: .92fr 1.08fr;
  width: min(100%, 944px);
  min-height: 598px;
  overflow: hidden;
  border: 1px solid color-mix(in srgb, var(--color-fg) 9%, transparent);
  border-radius: 28px;
  background: var(--color-surface);
  box-shadow: 0 26px 75px #0002;
}
.sleeve {
  position: relative;
  overflow: hidden;
  isolation: isolate;
  background:
    radial-gradient(ellipse at 15% 88%, #4bed90, transparent 65%),
    linear-gradient(150deg, #08271e 8%, #0b6040 53%, #12b861);
}
.brand {
  display: flex;
  align-items: center;
  gap: 13px;
  padding: 38px;
  color: white;
  font-size: 24px;
  font-weight: 700;
  letter-spacing: -.045em;
}
/* The grooves and reflected light scale with the record, including at phone widths. */
.record {
  position: absolute;
  width: 126%;
  aspect-ratio: 1;
  left: 9%;
  top: 26%;
  border-radius: 50%;
  border: 3px solid #080e0b;
  background:
    repeating-radial-gradient(circle, #0004 0 1px, #ffffff0d 1.5px, transparent 2px 3px),
    repeating-radial-gradient(circle, transparent 0 10%, #0008 10.2% 10.7%, #ffffff21 11%, transparent 11.4%),
    repeating-conic-gradient(from -40deg, #101315, #2d3938 15deg, #151819 32deg, #070909 68deg, #26302c 97deg, #57635d 108deg, #121716 134deg, #0a0c0c 154deg, #101315 180deg);
  box-shadow: inset 0 0 0 5px #090c0b, inset 0 0 0 6px #404743, -15px 25px 52px #00170d99;
}
.record-label {
  position: absolute;
  inset: 33%;
  border-radius: 50%;
  background: linear-gradient(145deg, #66f197, #1ed760 56%, #07a353);
  color: #07341b;
  box-shadow: 0 0 0 7px #0a0d0c, 0 0 0 8px #ffffff24;
}
.entry-content {
  align-self: center;
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 26px;
  padding: 44px clamp(36px, 5vw, 68px);
}
.entry-copy {
  margin-top: 10px;
  font-size: 14px;
  line-height: 1.5;
  color: var(--color-fg-3);
  overflow-wrap: anywhere;
}
.sound-entry :deep(label + span), .name-control, .qr-button {
  min-height: 48px;
  border-radius: 12px;
  border: 1px solid var(--field-line);
  background: var(--color-bg);
}
.sound-entry :deep(label + span:focus-within), .name-control:focus-within {
  border-color: var(--positive);
  outline: 3px solid color-mix(in srgb, var(--positive) 12%, transparent);
}
.sound-entry :deep(input::placeholder) { color: var(--color-muted); }
.username-field { display: grid; gap: 6px; }
.name-control { display: flex; align-items: center; gap: 8px; padding: 0 13px; }
.code-input { min-width: 0; width: 100%; height: 62px; text-align: center; font: 700 26px monospace; letter-spacing: .36em; text-indent: .36em; }
.name-control.available { border-color: var(--positive); }
.name-control.taken, .name-control.invalid { border-color: var(--color-danger); outline-color: color-mix(in srgb, var(--color-danger) 14%, transparent); }
.positive, .entry-link { color: var(--positive); }
.pending-icon {
  display: grid;
  place-items: center;
  width: 64px;
  height: 64px;
  border-radius: 50%;
  color: var(--positive);
  background: color-mix(in srgb, var(--positive) 12%, transparent);
}
.entry-link { cursor: pointer; font-weight: 700; padding-block: 8px; }
.entry-link:hover { text-decoration: underline; }
.password-field { position: relative; }
.forgot { position: absolute; right: 0; top: -8px; font-size: 13px; }
.entry-action {
  min-height: 48px;
  border-radius: 12px;
  color: #07160d;
  background: #1ed760;
}
.entry-action:disabled { opacity: .72; }
.entry-action:enabled:hover { background: #41e57d; }
.divider {
  display: flex;
  align-items: center;
  gap: 14px;
  color: var(--color-muted);
  font-size: 13px;
  line-height: 1;
}
.divider::before, .divider::after { content: ''; background: var(--field-line); height: 1px; flex: 1; }
.qr-button {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  cursor: pointer;
  font-size: 14px;
  font-weight: 600;
  background: transparent;
}
.qr-button:hover { background: var(--color-surface-2); }
@media (max-width: 820px) {
  .sound-entry { padding: 20px; }
  .entry-panel { grid-template-columns: 1fr; width: min(100%, 460px); min-height: 0; }
  .sleeve { background: linear-gradient(110deg, #08271e, #0b6040 63%, #12b861); }
  .brand { padding: 24px; font-size: 21px; gap: 10px; }
  .brand :deep(img) { width: 36px; }
  .record { width: 48%; top: 50%; left: 72%; transform: translateY(-40%); }
  .entry-content { padding: 30px; }
}
@media (max-width: 510px) {
  .sound-entry { padding: 0; background: var(--color-surface); align-items: start; }
  .entry-panel { width: 100%; border: 0; border-radius: 0; box-shadow: none; }
  .entry-content { padding: 32px 24px; }
  .brand { padding-inline: 20px; font-size: 20px; }
  .sound-entry :deep(input) { font-size: 16px; }
}
</style>

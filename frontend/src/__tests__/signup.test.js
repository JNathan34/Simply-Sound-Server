import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { createRenderer, h, nextTick, proxyRefs, ssrContextKey } from 'vue'
import { renderToString } from 'vue/server-renderer'
import SignIn from '../components/shell/SignIn.vue'
import { usernameInput } from '../lib/username'

const api = vi.hoisted(() => ({
  checkUsername: vi.fn(),
  sendSignupCode: vi.fn(),
  requestAccount: vi.fn(),
}))
vi.mock('/src/model/api', () => ({ default: api }))
vi.mock('/src/model/auth', () => ({
  useAuth: () => ({ status: { value: { account_requests: true } } }),
}))
vi.mock('/src/i18n', () => ({ useI18n: () => ({ t: key => key }) }))
vi.mock('/src/components/shell/BrowserLogin.vue', () => ({ default: {} }))
vi.mock('/src/components/ui/UiModal.vue', () => ({ default: () => null }))

// Mount setup once so the real availability watcher and resend timer can run.
// Vitest compiles the template for SSR, so render it against the same refs.
let app, state, form
const markup = () => renderToString(h({ ...SignIn, setup: () => state }))
const email = 'sam@example.com'
const password = 'password for test'

beforeEach(() => {
  vi.useFakeTimers()
  vi.stubGlobal('window', { location: { search: '' } })
  api.checkUsername.mockResolvedValue({ data: { available: true } })
  api.sendSignupCode.mockResolvedValue({ data: { accepted: true } })
  api.requestAccount.mockResolvedValue({ data: { pending: true } })
  app = createRenderer({ createComment: () => ({}), insert() {}, remove() {} })
    .createApp({
      setup(props, ctx) {
        state = SignIn.setup(props, ctx)
        form = proxyRefs(state)
        return () => null
      },
    })
  app.provide(ssrContextKey, {})
  app.mount({})
  form.show('signup')
  form.email = email
  form.updateUsername({ target: { value: ' @Sam_123 ' } })
})

afterEach(() => {
  app.unmount()
  vi.unstubAllGlobals()
  vi.clearAllMocks()
  vi.useRealTimers()
})

async function goToPasswords() {
  await nextTick()
  await vi.advanceTimersByTimeAsync(350)
  await form.submit()
  expect(form.page).toBe('signup-password')
}

it('asks for email and a bare username first, then validates both passwords before sending any code', async () => {
  const first = await markup()
  expect(first.indexOf('Email address')).toBeLessThan(first.indexOf('signup-name'))
  expect(first).toContain('Next')
  expect(first).not.toContain('>@<')
  expect(first).not.toContain('type="password"')
  await goToPasswords()
  expect(api.checkUsername.mock.calls[0][0]).toBe('Sam_123')
  const second = await markup()
  expect(second.match(/autocomplete="new-password"/g)).toHaveLength(2)
  expect(second).toContain('Confirm password')
  expect(second).not.toContain('signup-name')
  for (const [first, second] of [['short', 'short'], ['a'.repeat(257), 'a'.repeat(257)], [password, ''], [password, password + 'x']]) {
    form.password = first
    form.confirm = second
    expect(form.passwordsReady).toBe(false)
    await form.sendSignupCode()
  }
  expect(await markup()).toContain('Passwords do not match')
  expect(api.sendSignupCode).not.toHaveBeenCalled()
  form.confirm = password
  await form.sendSignupCode()
  expect(api.sendSignupCode).toHaveBeenCalledWith('Sam_123', email)
  expect(form.page).toBe('verify-signup')
  await form.sendSignupCode()
  expect(api.sendSignupCode).toHaveBeenCalledTimes(1)
  form.code = '123'
  await form.verifySignup()
  expect(api.requestAccount).not.toHaveBeenCalled()
  form.code = '012345'
  await form.verifySignup()
  expect(api.requestAccount).toHaveBeenCalledWith({
    username: 'Sam_123', email, password, code: '012345',
  })
  expect(form.page).toBe('pending')
  expect([form.password, form.confirm, form.code]).toEqual(['', '', ''])
})

it('blocks unavailable usernames and malformed email addresses', async () => {
  api.checkUsername.mockResolvedValueOnce({ data: { available: false } })
  await nextTick()
  await vi.advanceTimersByTimeAsync(350)
  await form.submit()
  expect(form.page).toBe('signup')
  form.username = 'Sam_1234'
  form.email = 'sam@'
  await nextTick()
  await vi.advanceTimersByTimeAsync(350)
  await form.submit()
  expect(form.page).toBe('signup')
  expect(api.sendSignupCode).not.toHaveBeenCalled()
})

it('preserves the identity and clears both passwords on Back or a late conflict', async () => {
  await goToPasswords()
  form.confirm = form.password = password
  form.show('signup')
  expect([form.username, form.email, form.password, form.confirm]).toEqual(['Sam_123', email, '', ''])
  await goToPasswords()
  form.confirm = form.password = password
  api.sendSignupCode.mockRejectedValueOnce({ response: { status: 422, data: { detail: 'Name taken' } } })
  await form.sendSignupCode()
  await nextTick()
  expect([form.page, form.error, form.password, form.confirm]).toEqual(['signup', 'Name taken', '', ''])
})

it('clears stale codes on resend or editing and blocks duplicate requests while sending', async () => {
  await goToPasswords()
  form.confirm = form.password = password
  const sending = form.sendSignupCode()
  await form.sendSignupCode()
  await sending
  expect(api.sendSignupCode).toHaveBeenCalledTimes(1)
  form.code = '987654'
  await vi.advanceTimersByTimeAsync(60_000)
  await form.sendSignupCode()
  expect(api.sendSignupCode).toHaveBeenCalledTimes(2)
  expect(form.code).toBe('')
  form.code = '123456'
  form.confirm = 'wrong'
  await form.verifySignup()
  expect(api.requestAccount).not.toHaveBeenCalled()
  form.show('signup')
  expect([form.code, form.password, form.confirm, form.seconds]).toEqual(['', '', '', 0])
  await goToPasswords()
  form.confirm = form.password = password
  await form.sendSignupCode()
  await form.verifySignup()
  expect(api.requestAccount).not.toHaveBeenCalled()
})

it('removes pasted handle prefixes in the field while preserving email and display name searches', () => {
  for (const [value, expected] of [['@Sam_123', 'Sam_123'], ['@', ''], [email, email], ['Sam Wilson', 'Sam Wilson']]) {
    const input = { value }
    expect(usernameInput(input)).toBe(expected)
    expect(input.value).toBe(expected)
  }
})

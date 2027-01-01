// Accept handles copied from a profile without changing an email address or display-name search.
export function usernameInput(input) {
  const value = input.value.replace(/^\s*@+\s*/, '')
  if (value !== input.value) input.value = value
  return value
}

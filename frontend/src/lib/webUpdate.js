// An open player should survive a server update. Offer a refresh only when
// the app shell references a different versioned entry point.
export function entryScript(html) {
  return html.match(
    /<script\b[^>]*\bsrc=["']([^"']*\/assets\/main-[\w-]+\.js)["']/i
  )?.[1]
}

export function watchWebUpdate(notify) {
  const current = entryScript(document.head.innerHTML)
  if (!current) return () => {}
  let last = Date.now(),
    closed = false,
    announced = false
  async function check() {
    if (document.hidden || announced || Date.now() - last < 60000) return
    last = Date.now()
    try {
      const response = await fetch(import.meta.env.BASE_URL, {
        cache: 'no-store',
        headers: { Accept: 'text/html' },
      })
      if (!response.ok) return
      const next = entryScript(await response.text())
      if (next && next !== current && !closed && !announced) {
        announced = true
        notify()
      }
    } catch {
      /* Leave playback alone while offline. */
    }
  }
  const timer = setInterval(check, 15 * 60000)
  document.addEventListener('visibilitychange', check)
  return () => {
    closed = true
    clearInterval(timer)
    document.removeEventListener('visibilitychange', check)
  }
}

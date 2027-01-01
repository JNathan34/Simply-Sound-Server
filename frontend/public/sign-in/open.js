const scan = location.hash.slice(1)
if (/^[A-Za-z0-9_-]{43}$/.test(scan)) {
  const link = document.getElementById('launch')
  link.href = 'simplysound://sign-in/' + scan
  link.hidden = false
} else {
  document.getElementById('note').textContent = 'Scan a new QR code on the browser login screen.'
}

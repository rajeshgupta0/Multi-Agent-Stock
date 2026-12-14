// Apply the saved theme before first paint (no flash). Mirrors src/store/theme.ts.
// A separate file (not inline) so the Content-Security-Policy needs no 'unsafe-inline' script.
try {
  var t = localStorage.getItem('stocksage-theme')
  if (t !== 'light' && t !== 'dark')
    t = window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
  if (t === 'dark') document.documentElement.classList.add('dark')
} catch (e) {}

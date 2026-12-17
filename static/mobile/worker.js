// Network-only navigation. Never persist packets, identities, locations or tiles.
const offline = `<!doctype html>
<html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#103337"><title>OnAir Mobile · Offline</title>
<style>
body{margin:0;min-height:100dvh;display:grid;place-items:center;background:#103337;color:white;font:16px/1.5 system-ui}
main{max-width:22rem;padding:24px}strong{color:#8cdbcb}h1{font-size:24px}
button{color:#103337;background:#8cdbcb;border:none;padding:12px 18px;font:inherit;font-weight:650;border-radius:12px}
</style></head>
<body><main><strong>OnAir Mobile</strong><h1>Keine Verbindung</h1>
<p>OnAir ist gerade nicht erreichbar. Prüfe deine Verbindung und versuche es erneut.</p>
<button onclick="location.reload()">Erneut versuchen</button></main></body></html>`;

self.addEventListener('fetch', event => {
  const request = event.request;
  if (request.method !== 'GET' || request.mode !== 'navigate') return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin || !/^\/mobile(?:\/|$)/.test(url.pathname)) return;
  event.respondWith(fetch(request).catch(() => new Response(offline, {
    headers: {'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store'}
  })));
});

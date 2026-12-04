// Service worker: guarda o app para abrir rapido; imagens ja vistas ficam em cache.
const VERSAO = 'shinobi-hub-v4';
const APP = ['./', 'index.html', 'estilo.css', 'app.js', 'manifest.webmanifest', 'icones/icone-192.png', 'icones/icone-512.png'];
self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(VERSAO).then((c) => c.addAll(APP)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', (e) => {
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== VERSAO).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener('fetch', (e) => {
  const req = e.request;
  if (req.method !== 'GET') return;
  const u = new URL(req.url);
  if (u.origin !== location.origin) return;
  // sons e videos: sempre direto do hub (o navegador pede por partes e nao cabe no cache)
  if (/\.(mp4|ogg|wav|mp3)$/i.test(u.pathname)) return;
  const ehImagem = u.pathname.includes('/dados/') && u.pathname.endsWith('.png');
  if (ehImagem) {
    // imagens: cache primeiro (nao mudam)
    e.respondWith(caches.match(req).then((r) => r || fetch(req).then((resp) => {
      if (resp.ok) { const cp = resp.clone(); caches.open(VERSAO + '-img').then((c) => c.put(req, cp)); }
      return resp;
    })));
  } else {
    // app e json: rede primeiro, cache se estiver sem servidor
    e.respondWith(fetch(req).then((resp) => {
      if (resp.ok) { const cp = resp.clone(); caches.open(VERSAO).then((c) => c.put(req, cp)); }
      return resp;
    }).catch(() => caches.match(req, { ignoreSearch: true })));
  }
});

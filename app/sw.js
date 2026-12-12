// End It offline support. The map's own files: try the network first, fall back to the last copy.
// Map tiles: keep the ones already seen so the map still shows when the network drops.
const APP = 'bb-app-v3', TILES = 'bb-tiles-v1', MAX_TILES = 600;
const SHELL = ['index.html', 'stories.html', 'feed.js', 'theme.css', 'data.js', 'endit.js', 'endit.css', 'report.js', 'manifest.webmanifest', 'icon.svg',
               'vendor/maplibre-gl.js', 'vendor/maplibre-gl.css'];

self.addEventListener('install', e => {
  e.waitUntil(caches.open(APP).then(c => Promise.all(SHELL.map(u => c.add(u).catch(() => null)))).then(() => self.skipWaiting()));
});
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== APP && k !== TILES).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});

async function trimTiles(cache) {
  const keys = await cache.keys();
  for (let i = 0; i < keys.length - MAX_TILES; i++) await cache.delete(keys[i]);
}

self.addEventListener('fetch', e => {
  const req = e.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin === location.origin) {
    if (url.pathname.startsWith('/api/') || url.pathname.endsWith('/review.html')) return;   // always live
    e.respondWith(fetch(req).then(res => {
      if (res.ok) { const copy = res.clone(); caches.open(APP).then(c => c.put(req, copy)); }
      return res;
    }).catch(() => caches.match(req, { ignoreSearch: true }).then(r => r || caches.match('index.html'))));
    return;
  }
  if (/tile|arcgisonline|basemaps|unpkg/.test(url.href)) {           // map pictures and the map library
    e.respondWith(caches.open(TILES).then(c => c.match(req).then(hit => {
      const net = fetch(req).then(res => {
        if (res.ok || res.type === 'opaque') { c.put(req, res.clone()); trimTiles(c); }
        return res;
      }).catch(() => hit);
      return hit || net;
    })));
  }
});

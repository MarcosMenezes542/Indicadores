// Guarda o app no aparelho para abrir sem internet (versão web / iPhone).
// Ao publicar uma atualização, aumente o número da VERSAO.
const VERSAO = 'palco-v1.2.0';
const ARQUIVOS = [
  './', 'index.html', 'manifest.webmanifest', 'css/app.css', 'vendor/capacitor.js',
  'js/app.js', 'js/cifra.js', 'js/config.js', 'js/db.js', 'js/licenca.js', 'js/nativo.js', 'js/voz.js',
  'img/icone.svg', 'img/icone-192.png', 'img/icone-512.png', 'img/apple-touch-icon.png',
];

self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(VERSAO).then((c) => c.addAll(ARQUIVOS)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', (e) => {
  e.waitUntil(
    caches.keys()
      .then((nomes) => Promise.all(nomes.filter((n) => n !== VERSAO).map((n) => caches.delete(n))))
      .then(() => self.clients.claim()),
  );
});

// Internet primeiro (pega atualizações); sem internet, usa a cópia guardada.
self.addEventListener('fetch', (e) => {
  if (e.request.method !== 'GET' || new URL(e.request.url).origin !== location.origin) return;
  e.respondWith(
    fetch(e.request)
      .then((resp) => {
        if (resp.ok) {
          const copia = resp.clone();
          caches.open(VERSAO).then((c) => c.put(e.request, copia));
        }
        return resp;
      })
      .catch(() => caches.match(e.request, { ignoreSearch: true }).then((r) => r || caches.match('index.html'))),
  );
});

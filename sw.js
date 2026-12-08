/* MM Music service worker — app shell cache + in-app offline audio.
   Downloads are stored in this Cache only; nothing is ever written to the
   device's Downloads folder or File Manager. */
var CACHE_NAME = 'mmmusic-offline-v3';
var SHELL = ['./', 'index.html', 'sw.js', 'manifest.json', 'icon-192.png', 'icon-512.png'];

self.addEventListener('install', function (e) {
  e.waitUntil(
    caches.open(CACHE_NAME).then(function (c) {
      return c.addAll(SHELL).catch(function () { /* shell optional */ });
    }).then(function () { return self.skipWaiting(); })
  );
});

self.addEventListener('activate', function (e) {
  e.waitUntil(
    caches.keys().then(function (keys) {
      return Promise.all(keys.filter(function (k) {
        return k !== CACHE_NAME;
      }).map(function (k) { return caches.delete(k); }));
    }).then(function () { return self.clients.claim(); })
  );
});

function isAudioRequest(url) {
  return /\.mp3(\?|$)/i.test(url.pathname)
    || url.pathname.indexOf('/uc') > -1
    || url.pathname.indexOf('/audio') === 0
    || url.hostname === 'drive.google.com'
    || url.hostname === 'docs.google.com'
    || url.hostname.indexOf('googleusercontent.com') > -1;
}

self.addEventListener('fetch', function (e) {
  if (e.request.method !== 'GET') return;
  var url;
  try { url = new URL(e.request.url); } catch (err) { return; }

  // Audio: serve from the offline cache when present, else network.
  // (Cross-origin Drive audio is stored as an opaque response; serving it
  // back to an <audio> element works without CORS.)
  if (isAudioRequest(url)) {
    e.respondWith(
      caches.match(e.request).then(function (hit) {
        if (hit) return hit;
        return fetch(e.request).catch(function () {
          return new Response('', { status: 504, statusText: 'Offline' });
        });
      })
    );
    return;
  }

  // App shell / pages: network-first, fall back to cache when offline.
  if (e.request.mode === 'navigate' || url.origin === self.location.origin) {
    e.respondWith(
      fetch(e.request).then(function (resp) {
        var copy = resp.clone();
        caches.open(CACHE_NAME).then(function (c) { c.put(e.request, copy); });
        return resp;
      }).catch(function () { return caches.match(e.request); })
    );
  }
  // Everything else (API JSONP etc.): pass through to the network.
});

/* ---------- Web Push: new-song notifications ---------- */
self.addEventListener('push', function (e) {
  var data = {};
  try { data = e.data ? e.data.json() : {}; } catch (err) {}
  var title = data.title || 'MM Music';
  var body = data.body || 'သီချင်းအသစ် ရောက်ပြီ!';
  var url = data.url || '/';
  e.waitUntil(self.registration.showNotification(title, {
    body: body,
    icon: 'icon-192.png',
    badge: 'icon-192.png',
    data: { url: url },
    tag: 'mmmusic-new-song'
  }));
});

self.addEventListener('notificationclick', function (e) {
  e.notification.close();
  var url = (e.notification.data && e.notification.data.url) || '/';
  e.waitUntil(clients.matchAll({ type: 'window', includeUncontrolled: true }).then(function (list) {
    for (var i = 0; i < list.length; i++) {
      if ('focus' in list[i]) return list[i].focus();
    }
    if (clients.openWindow) return clients.openWindow(url);
  }));
});

"use strict";
// Service Worker nur für Web-Push (webpush.py). Kein Zwischenspeichern von Seiten: die App lädt immer frisch.
self.addEventListener("push", (event) => {
  let d = {};
  try { d = event.data ? event.data.json() : {}; } catch { d = { body: event.data ? event.data.text() : "" }; }
  event.waitUntil(self.registration.showNotification(d.title || "find-stocks", {
    body: d.body || "", tag: d.tag || undefined, renotify: Boolean(d.tag), icon: "icon-180.png", badge: "icon-180.png", data: { url: d.url || "/" },
  }));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = new URL(event.notification.data?.url || "/", self.location.origin);
  if (url.origin !== self.location.origin) return;   // nur die eigene App öffnen
  event.waitUntil((async () => {
    const wins = await clients.matchAll({ type: "window", includeUncontrolled: true });
    const open = wins.find((w) => new URL(w.url).origin === url.origin);
    if (open) { await open.focus(); return; }
    await clients.openWindow(url.href);
  })());
});

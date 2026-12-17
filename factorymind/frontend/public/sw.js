/* FactoryMind service worker: offline shell + last-known API data for read-only screens, and Web Push. */
const VERSION = "fm-v3";
const SHELL = ["/", "/work-orders", "/assistant", "/manifest.webmanifest", "/icons/icon-192.png"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(VERSION).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== VERSION).map((k) => caches.delete(k)))).then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (e) => {
  const req = e.request;
  if (req.method !== "GET") return; // writes always go to the network
  const url = new URL(req.url);
  if (url.pathname.startsWith("/api/") && (url.pathname.includes("/stream") || url.pathname.includes("/export"))) return;
  if (url.pathname.startsWith("/api/")) {
    // network first, fall back to the last successful response (work orders, assets, PM, manuals list…)
    e.respondWith(
      fetch(req)
        .then((res) => {
          if (res.ok) {
            const copy = res.clone();
            caches.open(VERSION).then((c) => c.put(req, copy));
          }
          return res;
        })
        .catch(() => caches.match(req).then((r) => r || new Response(JSON.stringify({ detail: "offline" }), { status: 503, headers: { "Content-Type": "application/json" } })))
    );
    return;
  }
  if (url.origin !== self.location.origin) return;
  // app shell and static assets: stale-while-revalidate
  e.respondWith(
    caches.match(req).then((cached) => {
      const net = fetch(req)
        .then((res) => {
          if (res.ok) caches.open(VERSION).then((c) => c.put(req, res.clone()));
          return res;
        })
        .catch(() => cached || caches.match("/"));
      return cached || net;
    })
  );
});

self.addEventListener("push", (e) => {
  let data = { title: "FactoryMind", body: "", link: "/" };
  try {
    data = { ...data, ...e.data.json() };
  } catch {
    if (e.data) data.body = e.data.text();
  }
  e.waitUntil(self.registration.showNotification(data.title, { body: data.body, icon: "/icons/icon-192.png", badge: "/icons/icon-192.png", data: { link: data.link || data.url || "/" } }));
});

self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const link = (e.notification.data && e.notification.data.link) || "/";
  e.waitUntil(
    self.clients.matchAll({ type: "window" }).then((wins) => {
      for (const w of wins) if ("focus" in w) return w.navigate(link).then((c) => c && c.focus());
      return self.clients.openWindow(link);
    })
  );
});

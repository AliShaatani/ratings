// Served from the site root so its scope covers /instructor-app.
const CACHE = "instructor-app-3";
const ASSETS = "/assets/ratings/";
const SHELL = [
	"/instructor-app",
	ASSETS + "mobile/vue.js",
	ASSETS + "mobile/app.js",
	ASSETS + "mobile/app.css",
	ASSETS + "mobile/manifest.json",
	ASSETS + "mobile/icon-192.png",
	ASSETS + "brand/brigade-emblem.svg",
	ASSETS + "mobile/icon-32.png",
	ASSETS + "fonts/IBMPlexSansArabic-400.woff2",
	ASSETS + "fonts/IBMPlexSansArabic-600.woff2",
	ASSETS + "fonts/Cairo-Medium.woff2",
	ASSETS + "fonts/Cairo-Bold.woff2",
];

self.addEventListener("install", (event) => {
	self.skipWaiting();
	event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(SHELL)));
});

// A new version drops the files the old one saved.
self.addEventListener("activate", (event) =>
	event.waitUntil(
		caches.keys().then((keys) => Promise.all(keys.filter((key) => key !== CACHE).map((key) => caches.delete(key)))).then(() => self.clients.claim())
	)
);

// The network first, so an update is never hidden; the saved shell only when offline. Data is never saved.
self.addEventListener("fetch", (event) => {
	const url = new URL(event.request.url);
	if (event.request.method !== "GET" || url.origin !== location.origin || !SHELL.includes(url.pathname)) return;
	event.respondWith(
		fetch(url.pathname, { cache: "no-cache", credentials: "same-origin" })
			.then((response) => {
				if (response.ok) {
					const copy = response.clone();
					caches.open(CACHE).then((cache) => cache.put(url.pathname, copy));
				}
				return response;
			})
			.catch(() => caches.match(url.pathname))
	);
});

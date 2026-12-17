import revisions from 'virtual:immutable-revisions';
import { CacheFirst, ExpirationPlugin, NetworkOnly, Serwist } from 'serwist';
import { EMOJI_DATA } from '#lib/emoji-data.ts';
import { NOTIFICATION_TAP, notificationLink } from '#lib/notification-link.ts';
import pdfWorkerUrl from '#lib/pdf.worker.ts?worker&url';
import { version } from '$app/env';
import { assets, immutable, prerendered } from '$app/manifest';
import { asset, resolve } from '$app/paths';
import { self } from '$app/service-worker';

const isNavigation = ({ request }: { request: Request }) =>
    request.mode === 'navigate';

// The shell, by the URL a browser asks for rather than by its file name.
// `/index.html` looks like the obvious spelling and is a trap: `vite preview`
// answers 404 on it while serving `/` fine, so the whole install would fail
// under `pnpm preview` and in the e2e suite — and succeed against nginx and
// Apache, which serve both. Measured, not reasoned.
//
// It is also the root that the build files and the pdf.js folder hang from.
// `resolve()` only takes the app's own routes, so it refuses those paths.
//
// The page at `/` lives in the `(signin)` route group, so that group's id is
// the typed way to name it: `resolve('/')` stopped compiling with the group.
const SHELL = resolve('/(signin)');

// The precached copy of the shell, under an address nobody navigates to.
// Serwist checks its precache before any runtime route. Under `/` itself, the
// precache would answer every navigation to `/`, online too: the start URL of
// the installed app and of every notification. The shell answering would then
// be the running version's, not the deployed one. While a new version waits,
// that kept the old code on screen across reloads, and a module it imports
// that is no longer on the server failed with `Failed to fetch dynamically
// imported module`. Measured in Chrome, with a worker from before 08-26.
//
// The server answers this address with the shell, as it does any SPA path.
const SHELL_COPY = `${SHELL}?app-shell`;

// The home page's screenshots stay out of the precache. They weigh about
// 34 MB in all languages and both themes, the large ones of the lightbox and
// the two formats included. Every deployment would fetch them again. They only
// serve a page that needs the network anyway, to sign in.
const SCREENSHOTS = 'screenshots/';

// The emoji names and keywords stay out too: about 460 kB per language, seven
// languages, for a search that keeps its own copy in IndexedDB once used.
const EMOJI_FILES = new Set(Object.values(EMOJI_DATA));

/** The end of a web app manifest's address. */
const MANIFEST = '.webmanifest';

// The shell, and the whole build behind it. Route chunks were left out at first
// — hash-named and served `immutable`, so a cache-first runtime route could keep
// the ones actually visited and nothing more. Measured: that turns the cold
// start into a coin flip. Under load, one launch in eight came up as the app's
// own error page, and the console named the reason: `Failed to fetch dynamically
// imported module: /_app/immutable/nodes/33.js` — the piece detail, whose code
// this page imports without being that route. A route genuinely never visited
// would have failed every time, with the parts sitting in IndexedDB unread.
//
// It costs 0.92 MB over the wire (3.46 MB raw, 307 files) once. A deployment
// after that fetches only what changed. The deployment that brought in the
// revisions below changed every key, so it fetched everything once more.
//
// The names carry a hash, but each file still gets the hash of its content as
// a revision (see `immutableRevisions` in vite.config.ts). The build sometimes
// keeps a file's name when only its imports change. With no revision, the
// precache kept the old copy of such a file, and that copy asked for a file
// the deployment had deleted: the page could not show until a hard refresh.
//
// The shell has to be spelled out separately because `$app/manifest` cannot
// know about it: adapter-static writes the SPA fallback *after* SvelteKit has
// built this worker, so it appears in neither `immutable` nor `assets`.
//
// The pdf.js worker is missing from `immutable` too: SvelteKit lists what
// Vite's client manifest lists, and that leaves out built workers. Importing it
// here builds the same entry with the same settings, so it gets the same
// hashed name as the one the page starts.
const precacheEntries = [
    { url: SHELL_COPY, revision: version },
    {
        url: pdfWorkerUrl,
        revision: revisions[pdfWorkerUrl.slice(SHELL.length)] ?? null,
    },
    ...immutable
        .filter(({ path }) => !EMOJI_FILES.has(`${SHELL}${path}`))
        .map(({ path }) => ({
            url: `${SHELL}${path}`,
            revision: revisions[path] ?? null,
        })),
    ...assets
        .filter(({ path }) => !path.startsWith(SCREENSHOTS))
        .map(({ path }) => ({ url: asset(path), revision: version })),
    // The web app manifests, which the build writes: an installed app reads
    // its own at each start, offline too. Their paths have no leading slash.
    // While a new version waits for its reload, the browser gets the old
    // manifest, like the rest of the old version.
    ...prerendered
        .filter(({ path }) => path.endsWith(MANIFEST))
        .map(({ path }) => ({ url: `${SHELL}${path}`, revision: version })),
];

const serwist = new Serwist({
    precacheEntries,
    precacheOptions: {
        cleanupOutdatedCaches: true,
        // Fetch every file from the server, never from the browser's HTTP
        // cache. Serwist reads an entry with no revision through that cache,
        // and until 2026-11-21 nginx let it keep build files for a year. A bad
        // copy there, for example an empty file, would go into the precache
        // and stay until a hard refresh. Only new files are fetched at install,
        // so this costs nothing on files the precache already holds.
        fetchOptions: { cache: 'reload' },
    },
    // A deployment installs the new worker and leaves it waiting; the app
    // offers to reload rather than swapping the code under a session that may
    // be mid-form. See `registerServiceWorker` on the client side.
    skipWaiting: false,
    // But it does take charge of the page that installed it, which is a
    // different question and had the same answer by association. The two flags
    // act at different moments: `skipWaiting` decides whether a *new* worker
    // replaces the one already running, and that is the one protecting a session
    // mid-form; this one only applies at activation, which for an update happens
    // after that reload anyway. The single case it changes is the very first
    // install, where there is no old code to swap — the page is running exactly
    // the build the worker has just precached.
    //
    // Left off, that first session is the one session the worker cannot help.
    // Measured: install the app, lose the network, open a section not yet
    // visited, and the route's code is fetched from a network that is gone —
    // `/_app/immutable/nodes/9.js`, ERR_INTERNET_DISCONNECTED — landing on the
    // error page with the precache sitting there unread. Which is the rehearsal
    // cellar, on the day someone is shown the app.
    //
    // Claiming fires `controllerchange`, and the client's reload is gated on the
    // update button having been clicked rather than on that event, so this
    // cannot turn into a reload nobody asked for.
    clientsClaim: true,
    runtimeCaching: [
        // No route for `/_app/immutable/` any more: the precache above holds all
        // of it and answers first, so a cache-first route on the same paths
        // would only ever have stored a second copy of the same bytes.
        //
        // pdf.js fetches a standard font, a colour profile or a codec on
        // demand, when a document turns out to need one — over HTTP, which the
        // offline library never touches: it downloads the PDFs, not what renders
        // them. So a musician who kept their parts offline could still open one
        // and get blank glyphs. These live under a versioned path, so an upgrade
        // is a different URL and cache-first can never go stale.
        {
            matcher: ({ url, sameOrigin }) =>
                sameOrigin && url.pathname.startsWith(`${SHELL}pdfjs/`),
            handler: new CacheFirst({
                cacheName: 'pdfjs-assets',
                plugins: [
                    new ExpirationPlugin({
                        // 45 files per release; two releases' worth, so an
                        // upgrade does not evict what an open session is using.
                        maxEntries: 96,
                        maxAgeFrom: 'last-used',
                        purgeOnQuotaError: true,
                    }),
                ],
            }),
        },
        // Online, a navigation always boots the shell that is deployed right
        // now — nothing is served from a cache, so a deployment takes effect on
        // the next load whether or not the worker has been updated. That holds
        // only because no precached URL is one a page navigates to: see
        // SHELL_COPY. Offline, `fallbacks` below answers with the precached copy.
        //
        // Everything else (/api, /uploads, the S3 hosts) matches no route at
        // all, so this worker never calls `respondWith` for it and the browser
        // fetches it exactly as it would without a worker. That is stronger than
        // a NetworkOnly route: nothing can end up in a cache by accident, and
        // cookie-authenticated API responses in particular stay out of shared
        // storage. The saved queries keep the data offline, in IndexedDB
        // (offline/persister.ts).
        { matcher: isNavigation, handler: new NetworkOnly() },
    ],
    fallbacks: {
        // Serwist pushes this plugin onto *every* runtime strategy that has no
        // error handler of its own, the immutable one included. The per-entry
        // matcher is what keeps an HTML body from being returned as a missing
        // JS chunk — do not drop it for the shorter string form.
        entries: [{ url: SHELL_COPY, matcher: isNavigation }],
    },
});

// Registered before `addEventListeners` because that is the documented order,
// though these two event types are ones Serwist never touches.
self.addEventListener('push', (event) => {
    const data = event.data ? event.data.json() : {};
    event.waitUntil(
        self.registration.showNotification(data.title || 'Fanfaron', {
            body: data.body || '',
            // The band's logo when it has one.
            icon: data.icon || asset('icon-192.png'),
            // Android shows this in the status bar and keeps only its alpha
            // channel. It is the same picture as the native app's status icon.
            badge: asset('badge-96.png'),
            data: { link: notificationLink(data.link) },
        }),
    );
});

self.addEventListener('notificationclick', (event) => {
    event.notification.close();
    event.waitUntil(
        openFromNotification(notificationLink(event.notification.data?.link)),
    );
});

/** Bring the app forward on the page a notification is about. An open window
 *  goes there without a reload. Otherwise a new window opens on it. */
async function openFromNotification(link: string | null): Promise<void> {
    const windows = await self.clients.matchAll({
        type: 'window',
        includeUncontrolled: true,
    });
    const open = windows.find((client) => client.focused) ?? windows[0];
    if (!open) {
        // Without a page, the root: it is the one route that resolves the
        // identity before deciding where to send you, so it lands somewhere
        // sensible whether the session is still valid or not. A band page
        // does the same through its own layout.
        await self.clients.openWindow(link ?? SHELL);
        return;
    }
    if (link) open.postMessage({ type: NOTIFICATION_TAP, link });
    await open.focus();
}

serwist.addEventListeners();

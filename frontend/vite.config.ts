import { createHash } from 'node:crypto';
import {
    createReadStream,
    existsSync,
    readdirSync,
    readFileSync,
} from 'node:fs';
import { extname, join, relative, resolve } from 'node:path';
import { paraglideVitePlugin } from '@inlang/paraglide-js';
import { sentrySvelteKit } from '@sentry/sveltekit/vite';
import adapter from '@sveltejs/adapter-static';
import { sveltekit } from '@sveltejs/kit/vite';
import { vitePreprocess } from '@sveltejs/vite-plugin-svelte';
import tailwindcss from '@tailwindcss/vite';
import type { Plugin, PluginOption } from 'vite';
import { viteStaticCopy } from 'vite-plugin-static-copy';
import { defineConfig } from 'vitest/config';

const pkg = JSON.parse(readFileSync('./package.json', 'utf-8'));

/** The endpoints whose answers the library kept offline saves: the band, the
 *  lists of its pieces and each piece (offline/persister.ts, KEPT_FAMILIES). */
const KEPT_ENDPOINTS = [
    '/api/fanfare/{slug}',
    '/api/fanfare/{slug}/pieces',
    '/api/fanfare/{slug}/pieces/{piece_id}',
    '/api/auth/pieces',
];

/** The keys of an OpenAPI schema that change no answer. */
const PROSE_KEYS = new Set(['description', 'title', 'example', 'examples']);

/** A short hash of the shape of what some GET endpoints answer: their
 *  response schemas and those they refer to, without the prose. A change
 *  elsewhere in the API leaves it as it is. */
function responseShapes(file: string, paths: string[]): string {
    const api = JSON.parse(readFileSync(file, 'utf-8'));
    const schemas: Record<string, unknown> = api.components?.schemas ?? {};
    const found = new Map<string, unknown>();
    const strip = (node: unknown): unknown => {
        if (Array.isArray(node)) return node.map(strip);
        if (node === null || typeof node !== 'object') return node;
        const out: Record<string, unknown> = {};
        for (const [key, value] of Object.entries(node)) {
            if (PROSE_KEYS.has(key)) continue;
            if (key === '$ref' && typeof value === 'string') {
                const name = value.split('/').at(-1) ?? value;
                if (!found.has(name)) {
                    found.set(name, null);
                    found.set(name, strip(schemas[name]));
                }
            }
            out[key] = strip(value);
        }
        return out;
    };
    const answers = paths.map((path) => {
        const responses = api.paths?.[path]?.get?.responses;
        // A renamed endpoint must not drop out of the hash unseen.
        if (!responses) throw new Error(`No GET ${path} in ${file}`);
        return strip(responses);
    });
    const named = [...found].sort(([a], [b]) => a.localeCompare(b));
    return createHash('sha256')
        .update(JSON.stringify([answers, named]))
        .digest('hex')
        .slice(0, 12);
}

const KEPT_API_SCHEMA = responseShapes(
    '../backend/openapi.json',
    KEPT_ENDPOINTS,
);

/** Every endpoint the API answers a GET on. */
function getPaths(file: string): string[] {
    const api = JSON.parse(readFileSync(file, 'utf-8'));
    return Object.keys(api.paths ?? {}).filter((path) => api.paths[path].get);
}

// The API this build talks to, as the shape of every GET answer. The copies of
// queries saved on the device by a build for another API are dropped: their
// shape may lack what this one reads (offline/persister.ts). A change of
// prose or of a write keeps them.
const API_SCHEMA = responseShapes(
    '../backend/openapi.json',
    getPaths('../backend/openapi.json'),
);

// pdf.js ships its fonts, colour profiles and codecs under fixed names —
// `openjpeg.wasm`, `LiberationSans-Regular.ttf` — whose *contents* change with
// every pdfjs-dist release. Unversioned like that, nothing downstream can cache
// them safely: an `immutable` header or a cache-first service worker would serve
// last year's codec for a year. Putting the release in the path makes an upgrade
// a new URL, which is what earns the caching in nginx and in the worker.
const PDFJS_VERSION = JSON.parse(
    readFileSync('./node_modules/pdfjs-dist/package.json', 'utf-8'),
).version;
const PDFJS_BASE = `pdfjs/${PDFJS_VERSION}`;
const PDFJS_DIRS = ['standard_fonts', 'wasm', 'iccs'];

// What the offline library warms so that "kept offline" means "readable
// offline". pdf.js asks for these at *render* time, one document at a time, so
// nothing downloads them until a page is actually drawn — and a musician who
// ticked an instrument, let 200 parts come down and opened none of them would
// reach the gig with blank glyphs.
//
// Enumerated rather than listed by hand: a pdfjs-dist release that adds or drops
// a face is followed with nobody thinking about it, and the failure mode of a
// stale list is a blank glyph, not an error anyone would see.
// `*_nowasm_fallback.js` is left out — 156 kB serving only a browser without
// WebAssembly, of which there are none left. `quickjs-eval.js` stays: that one
// is the glue for its wasm, not a fallback for it.
const PDFJS_ASSETS = PDFJS_DIRS.flatMap((dir) =>
    readdirSync(`node_modules/pdfjs-dist/${dir}`)
        .filter(
            (name) =>
                !name.startsWith('LICENSE') &&
                !name.endsWith('_nowasm_fallback.js'),
        )
        .map((name) => `${dir}/${name}`),
);

// Dev only, for the middleware below. Production serves these off disk, where
// nginx reads its own table.
const DEV_PDFJS_TYPES: Record<string, string> = {
    '.wasm': 'application/wasm',
    '.js': 'text/javascript',
    '.ttf': 'font/ttf',
    '.icc': 'application/vnd.iccprofile',
};

const backendUrl = `http://127.0.0.1:${process.env.API_PROXY_PORT || '8000'}`;

// The app's own origins. On the web the first of each pair is same-origin and
// 'self' would cover it; they are spelled out because the packaged mobile app
// runs on https://localhost and reaches exactly these from there. Both
// environments are listed since one configuration builds both, and naming ours
// grants nothing.
//
// The `s3.` hosts serve everything a band uploads, signed. They were missing
// while only expense receipts lived there, which is why nobody saw it: a
// receipt that fails to load is a small image on a page few people open, and a
// blocked request says nothing to the user. Sheet music moved there since, so
// the omission went from unnoticed to the whole library.
const ORIGINS = [
    'https://fanfaron.app',
    'https://media.fanfaron.app',
    'https://s3.fanfaron.app',
    'https://dev.fanfaron.app',
    'https://media.dev.fanfaron.app',
    'https://s3.dev.fanfaron.app',
] as const;

// Live-reload on a device loads the shell from a laptop on the LAN, whose
// address is only known at run time — and the HMR socket with it.
const dev = process.env.NODE_ENV !== 'production';

const devSources = dev ? (['http:', 'https:', 'ws:', 'wss:'] as const) : [];

// The GlitchTip host the browser reports errors to. The DSN itself comes from
// the backend at run time, but this policy is written into the shell at build
// time, so the host has to be named here.
const ERROR_TRACKING_ORIGIN = 'https://bugs.yaal.coop';

// The service worker precaches every build file, and gives each one the hash
// of its content as a revision. A build file's name alone is not enough to tell
// that its content changed. Vite 8 with SvelteKit 3 sometimes keeps the name of
// a file whose imports point to new names: 14 files of 380 between two builds
// on 2026-11-21. With no revision, the precache kept the old copy for good,
// and it asked for a file the deployment had deleted.
//
// The service worker is built after the client, into the same directory, so
// the client's files are already on disk when this module loads. Anywhere else
// (dev, the client build) the map is empty and the worker falls back to no
// revision.
const REVISIONS_MODULE = 'virtual:immutable-revisions';

/** The files under a directory, as paths relative to `root`. */
function filesUnder(dir: string, root: string): string[] {
    if (!existsSync(dir)) return [];
    return readdirSync(dir, { withFileTypes: true, recursive: true })
        .filter((entry) => entry.isFile())
        .map((entry) => relative(root, join(entry.parentPath, entry.name)));
}

/** The hash of each client build file, for the service worker. */
function immutableRevisions(): Plugin {
    const resolvedId = `\0${REVISIONS_MODULE}`;
    return {
        name: 'fanfaron-immutable-revisions',
        /** Claim the virtual module. */
        resolveId: (id) => (id === REVISIONS_MODULE ? resolvedId : undefined),
        /** Write the virtual module: the map of revisions. */
        load(id) {
            if (id !== resolvedId) return;
            const revisions: Record<string, string> = {};
            if (this.environment.name === 'serviceWorker') {
                const { config } = this.environment;
                const root = resolve(config.root, config.build.outDir);
                // Source maps are uploaded, then deleted: never precached.
                const files = filesUnder(
                    join(root, '_app/immutable'),
                    root,
                ).filter((path) => !path.endsWith('.map'));
                // An empty map would take the worker back to no revision at
                // all, and nothing would say so.
                if (files.length === 0) {
                    this.error(`No build files under ${root}/_app/immutable`);
                }
                for (const path of files) {
                    revisions[path] = createHash('sha256')
                        .update(readFileSync(join(root, path)))
                        .digest('base64url')
                        .slice(0, 16);
                }
            }
            return `export default ${JSON.stringify(revisions)};`;
        },
    };
}

/** Upload the source maps to GlitchTip, when the CI job gives a token. */
function sourceMapUpload(): PluginOption {
    // Only the CI job that builds the deployed web bundle, on main, has the
    // token. Without it, the build stays as it is: in dev, in the e2e suite
    // and in the APK build. Runtime error capture is set up in
    // hooks.client.ts, plugin or not.
    if (!process.env.SENTRY_AUTH_TOKEN) return [];
    // With no URL, the token could go to another server than ours.
    if (!process.env.SENTRY_URL) {
        throw new Error('SENTRY_AUTH_TOKEN is set but SENTRY_URL is not');
    }
    // The plugin adds a debug ID to each build file and uploads the maps, so
    // stack traces show the source. It reads SENTRY_URL, SENTRY_ORG and
    // SENTRY_PROJECT from the environment.
    return sentrySvelteKit({
        // By default the plugin wraps every `load` function. The deployed
        // bundle then differs from the one the e2e suite runs by more than the
        // debug IDs.
        autoInstrument: false,
        // The debug IDs link a file to its map. The app reports its own
        // release, from `version`. A release name written into the bundle
        // would change the bundle at every commit. The upload is still tagged
        // with the commit SHA.
        release: { create: false, finalize: false, inject: false },
        // On by default: it reports to sentry.io how the plugin is used.
        telemetry: false,
        // By default a failed upload is only logged, and the maps are deleted
        // anyway. The job would pass and cache a bundle whose maps never
        // reached GlitchTip. Failing the build lets a rerun upload them.
        errorHandler: (error) => {
            console.error('Source map upload failed:', error);
            process.exitCode = 1;
        },
        sourcemaps: {
            // The browser runs the client files only. The server files are for
            // the build itself and are not deployed.
            assets: ['./.svelte-kit/output/client/**'],
            // The plugin only cleans `.svelte-kit/output` when the adapter is
            // not one it knows. adapter-static has already copied the maps to
            // `build/` by then.
            filesToDeleteAfterUpload: [
                './build/**/*.map',
                './.svelte-kit/output/**/*.map',
            ],
        },
    });
}

// The tests run in Paris, whatever the zone of the machine. Set here, before
// Vitest starts its workers, the zone holds in every pool: forks inherit it,
// and threads share the zone of the process.
if (process.env.VITEST) process.env.TZ = 'Europe/Paris';

export default defineConfig(({ mode }) => ({
    define: {
        __APP_VERSION__: JSON.stringify(pkg.version),
        __API_SCHEMA__: JSON.stringify(API_SCHEMA),
        __KEPT_API_SCHEMA__: JSON.stringify(KEPT_API_SCHEMA),
        // Read by `#lib/pdf.ts`, so the URLs it hands pdf.js and the directory
        // the copy below writes can never drift apart.
        __PDFJS_VERSION__: JSON.stringify(PDFJS_VERSION),
        __PDFJS_ASSETS__: JSON.stringify(PDFJS_ASSETS),
        // Sentry's documented tree-shaking flag. The app reports errors only,
        // and without the Sentry Vite plugin the tracing code falls back to its
        // SvelteKit 2 variant: it subscribes to `$app/stores`, which SvelteKit
        // 3 removed, and the throw left the app blank at startup. Measured with
        // @sentry/sveltekit 11.14.0 and 11.15.0.
        __SENTRY_TRACING__: false,
    },
    plugins: [
        sourceMapUpload(),
        tailwindcss(),
        immutableRevisions(),
        paraglideVitePlugin({
            project: './project.inlang',
            outdir: './src/lib/paraglide',
            strategy: ['localStorage', 'preferredLanguage', 'baseLocale'],
            // The plugin writes one module per language in dev and one per
            // message in a build, into the same folder of the sources. The e2e
            // build runs while the dev server may be running: it asks for the
            // dev's structure, finds nothing to recompile, and leaves the
            // ~1,400 files the dev server has loaded alone. Unset, the plugin
            // picks the structure from NODE_ENV.
            outputStructure:
                process.env.PARAGLIDE_OUTPUT_STRUCTURE === 'locale-modules'
                    ? 'locale-modules'
                    : undefined,
        }),
        // Bundle pdf.js runtime assets locally so PDFs render fully offline
        // (worker is bundled via a `?url` import in PdfViewer). cmaps are CJK-only.
        //
        // stripBase is not optional: this plugin keeps the matched path's
        // directory segments by default, so without it the files land three
        // directories too deep, under a repeated node_modules/pdfjs-dist/…,
        // while pdf.js asks for the flat path. The counts look right either
        // way — only a `find -type f` shows the difference.
        viteStaticCopy({
            targets: [
                {
                    src: 'node_modules/pdfjs-dist/standard_fonts/*',
                    dest: `${PDFJS_BASE}/standard_fonts`,
                    rename: { stripBase: true },
                },
                {
                    src: 'node_modules/pdfjs-dist/wasm/*',
                    dest: `${PDFJS_BASE}/wasm`,
                    rename: { stripBase: true },
                },
                {
                    src: 'node_modules/pdfjs-dist/iccs/*',
                    dest: `${PDFJS_BASE}/iccs`,
                    rename: { stripBase: true },
                },
            ],
        }),
        // viteStaticCopy only runs at build, and its dev-mode middleware never
        // gets a chance: it is inserted from a post-hook, by which point Vite's
        // own middlewares are not in the stack yet, so `findMiddlewareIndex`
        // returns -1 and `splice(-1, 0, …)` drops it *after* SvelteKit's
        // catch-all. Every /pdfjs/ request then answers 404 with
        // `x-sveltekit-page: true`. Registering in the body of configureServer
        // puts this one ahead of the catch-all, which is the whole fix.
        {
            name: 'serve-pdfjs-assets',
            apply: 'serve',
            configureServer(server) {
                server.middlewares.use(`/${PDFJS_BASE}`, (req, res, next) => {
                    const rest = (req.url ?? '/').split('?')[0];
                    // Only the three directories pdf.js is pointed at, and no
                    // traversal out of them.
                    if (!/^\/(standard_fonts|wasm|iccs)\/[\w.-]+$/.test(rest)) {
                        next();
                        return;
                    }
                    const file = join(
                        import.meta.dirname,
                        'node_modules/pdfjs-dist',
                        rest,
                    );
                    if (!existsSync(file)) {
                        next();
                        return;
                    }
                    // pdf.js reads fonts and profiles as array buffers, where
                    // the type is decoration — but it instantiates the codecs
                    // by streaming, and that refuses anything but
                    // application/wasm. Hence a map rather than a guess.
                    res.setHeader(
                        'Content-Type',
                        DEV_PDFJS_TYPES[extname(file)] ??
                            'application/octet-stream',
                    );
                    createReadStream(file).pipe(res);
                });
            },
        },

        sveltekit({
            preprocess: vitePreprocess(),
            adapter: adapter({
                fallback: 'index.html',
                // Writes a .gz beside every asset, at a compression level no
                // per-request setting could afford — nginx serves it through
                // gzip_static and falls back to the plain file on its own. Measured
                // over the shell's critical path: 123.0 kB at the level nginx was
                // compressing on the fly, 106.5 once it is done here instead.
                //
                // It also writes a .br, which nothing serves: Debian packages no
                // brotli module for nginx, and serving .br by hand types a module
                // as text/plain and labels an uncompressed fallback as brotli —
                // both measured, both silent. They cost 6.9 s of build and are kept
                // rather than fought, being exactly what a CDN or a brotli-capable
                // nginx would want on the day there is one.
                //
                // The mobile app reads its files from the APK, so it needs no
                // copies. Android would also strip the .gz extension when it
                // packages them, and the APK build fails on the duplicates.
                precompress: !mode.startsWith('mobile'),
            }),
            paths: { relative: false },
            // The mobile app reads its files through Capacitor's local server,
            // and each file costs about the same there whatever its size: on the
            // FP4, 227 files took 425 ms where the same bytes in 12 files took
            // 30 ms. One bundle shows the first page 0.4 s sooner. The web
            // keeps split files, so a visit downloads only the pages it opens.
            output: {
                bundleStrategy: mode.startsWith('mobile') ? 'single' : 'split',
            },
            // SvelteKit would register the worker from an inline script in the
            // shell, which the packaged app loads too — and inside the WebView the
            // bundle is already local, so a worker there is a moving part with
            // nothing to gain. `registerServiceWorker` does it from the client
            // instead, on the web only.
            serviceWorker: { register: false },
            // Travels in a <meta> tag rather than a response header: the shell's
            // inline bootstrap script is named after the build's own file hashes,
            // so its hash changes every build and no static header could carry it.
            // frame-ancestors is the one directive a meta tag cannot express — the
            // reverse proxies send that one, and the two policies apply together.
            csp: {
                mode: 'hash',
                directives: {
                    'default-src': ['self'],
                    // pdf.js compiles WebAssembly to decode images and fonts.
                    // Nothing else here evaluates anything, and SvelteKit adds the
                    // hash of the bootstrap script it writes into the shell.
                    'script-src': ['self', 'wasm-unsafe-eval'],
                    // Svelte transitions build <style> elements as they run, which
                    // no build-time hash can cover — documented upstream as needing
                    // unsafe-inline. The strictness that matters is in script-src.
                    'style-src': ['self', 'unsafe-inline'],
                    'img-src': [
                        'self',
                        'data:',
                        'blob:',
                        ...ORIGINS,
                        ...devSources,
                    ],
                    'font-src': ['self'],
                    'connect-src': [
                        'self',
                        ...ORIGINS,
                        ERROR_TRACKING_ORIGIN,
                        ...devSources,
                    ],
                    'worker-src': ['self'],
                    'manifest-src': ['self'],
                    'object-src': ['none'],
                    'base-uri': ['self'],
                    'form-action': ['self'],
                },
            },
        }),
    ],
    // pdf.js starts its worker as a module (`type: "module"`). The worker that
    // wraps it (`lib/pdf.worker.ts`) must be built as one.
    worker: { format: 'es' },
    server: {
        // The bundle is the e2e build's, rewritten on every run: the dev
        // server has nothing to reload when it changes.
        watch: { ignored: [`${resolve(import.meta.dirname, 'build')}/**`] },
        proxy: {
            '/api': backendUrl,
            '/uploads': backendUrl,
            '/private-uploads': backendUrl,
        },
    },
    preview: {
        proxy: {
            '/api': backendUrl,
            '/uploads': backendUrl,
            '/private-uploads': backendUrl,
        },
    },
    test: {
        include: ['src/**/*.{test,spec}.{js,ts}'],
        // One process per test file: a test that moves to another time zone
        // with `vi.stubEnv('TZ', …)` changes the zone of its process only.
        // Worker threads share one zone, so the stub does nothing there.
        pool: 'forks',
        // Each test starts with its mocks back to their own implementation,
        // queued answers dropped and spies removed: a test that fails half
        // way leaves nothing to the next one.
        mockReset: true,
        restoreMocks: true,
    },
}));

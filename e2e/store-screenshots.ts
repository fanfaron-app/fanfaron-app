/**
 * Take the store screenshots: every screen, language and device size.
 *
 * For each language, the demo band is seeded (backend/scripts/seed_demo.py) in
 * a database of its own, a backend serves it, and a production build of the
 * app is driven by Playwright. The browser believes it is on
 * https://fanfaron.app, so the app shows its production colours and title.
 * Every request it makes is answered by the local servers; any other request
 * is aborted, so nothing ever reaches production or a third party.
 *
 * Usage, from the repository root:
 *   node e2e/store-screenshots.ts [--locales fr,en] [--devices phone,laptop]
 *                                 [--skip-build]
 * The images go to store/screenshots/<locale>/<device>/. The laptop folder
 * and the dark ones only serve the home page (`just home-screenshots`): no
 * store takes them. `--devices` replaces those folders and keeps the others.
 * Take a light device and its dark twin in the same run: each run seeds the
 * demo again, with dates from that day.
 */

import { type ChildProcess, execFileSync, spawn } from 'node:child_process';
import {
    existsSync,
    mkdirSync,
    readFileSync,
    renameSync,
    rmSync,
} from 'node:fs';
import { connect } from 'node:net';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { parseArgs } from 'node:util';
import {
    type Browser,
    type BrowserContext,
    chromium,
    type Page,
} from '@playwright/test';

const REPO = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const BACKEND = path.join(REPO, 'backend');
const FRONTEND = path.join(REPO, 'frontend');
const OUT = path.join(REPO, 'store', 'screenshots');
const DATABASE = 'fanfaron_store.db';
const MANIFEST = path.join(BACKEND, 'fanfaron_store.json');

const ORIGIN = 'https://fanfaron.app';
const FRONTEND_PORT = 9391;
const BACKEND_PORT = 9392;
const LOCAL = `http://127.0.0.1:${FRONTEND_PORT}`;
// Each seed gets a fresh Redis, on the next of these ports: the one before may
// not have let go of its own yet. A fresh Redis also forgets how many codes
// the demo account asked for, which the backend limits.
const REDIS_PORTS = 9400;

const LOCALES = ['en', 'fr', 'de', 'es', 'it', 'nl', 'pt-PT'];

/** A store's screen size, as a CSS viewport and a pixel ratio. */
interface Device {
    name: string;
    width: number;
    height: number;
    scale: number;
    /** A touch screen, which gets the app's larger touch targets. */
    touch: boolean;
    /** A size that a store takes. The others only serve the home page. */
    store: boolean;
    /** Taken with the system set to the dark theme. */
    dark?: boolean;
}

const DEVICES: Device[] = [
    // Google Play: 9:16, 1080 × 1920, the size its recommendations ask for.
    {
        name: 'phone',
        width: 405,
        height: 720,
        scale: 8 / 3,
        touch: true,
        store: true,
    },
    // App Store, iPhone 6.9-inch: 1320 × 2868.
    {
        name: 'iphone',
        width: 440,
        height: 956,
        scale: 3,
        touch: true,
        store: true,
    },
    // App Store, iPad 13-inch: 2064 × 2752.
    {
        name: 'ipad',
        width: 1032,
        height: 1376,
        scale: 2,
        touch: true,
        store: true,
    },
    // A laptop with a mouse, for the home page only: 2560 × 1600.
    {
        name: 'laptop',
        width: 1280,
        height: 800,
        scale: 2,
        touch: false,
        store: false,
    },
];

// The home page follows the visitor's theme: the phone and the laptop again,
// in the dark theme.
for (const name of ['phone', 'laptop']) {
    const device = DEVICES.find((d) => d.name === name) as Device;
    DEVICES.push({ ...device, name: `${name}-dark`, store: false, dark: true });
}

/** The width from which the app shows a list and an item side by side. */
const WIDE = 840;

/** What the seed reports: the band's slug and the ids the screens open. */
interface Shown {
    slug: string;
    street_party: string;
    piece: string;
    setlist: string;
    announcement: string;
    musician: string;
    concert?: string;
}

/** A screen to capture: its file name and the address it opens. */
interface Screen {
    name: string;
    path: (shown: Shown, device: Device) => string;
}

const SCREENS: Screen[] = [
    {
        name: '1-feed',
        // A wide screen shows the feed beside an item: open one, or half
        // the screen says to pick one. An announcement, as the next screen
        // already shows the event.
        path: (s, d) =>
            d.width >= WIDE
                ? `/fanfare/${s.slug}/activity/announcement/${s.announcement}`
                : `/fanfare/${s.slug}/activity`,
    },
    {
        name: '2-event',
        path: (s) => `/fanfare/${s.slug}/events/${s.street_party}`,
    },
    {
        name: '3-reader',
        path: (s) => `/fanfare/${s.slug}/partitions/${s.piece}?read=1`,
    },
    {
        name: '4-setlist',
        path: (s) => `/fanfare/${s.slug}/partitions/setlists/${s.setlist}`,
    },
    { name: '5-attendance', path: (s) => `/fanfare/${s.slug}/events/matrix` },
    {
        name: '6-expenses',
        // A wide screen shows the list beside a musician's expenses.
        path: (s, d) =>
            d.width >= WIDE
                ? `/fanfare/${s.slug}/expenses/by-musician/${s.musician}`
                : `/fanfare/${s.slug}/expenses`,
    },
];

/** The event screen again, with the second band's concert clashing. */
const CONFLICT_SCREEN: Screen = {
    name: '2-event-conflict',
    path: SCREENS[1].path,
};

const running = new Set<ChildProcess>();

/** Start a server in its own process group, so it can be stopped whole. */
function start(
    command: string,
    args: string[],
    cwd: string,
    env: Record<string, string> = {},
): ChildProcess {
    const child = spawn(command, args, {
        cwd,
        env: { ...process.env, ...env },
        stdio: ['ignore', 'ignore', 'inherit'],
        detached: true,
    });
    running.add(child);
    return child;
}

/** Stop a server and everything it started. */
function stop(child: ChildProcess): void {
    running.delete(child);
    try {
        if (child.pid) process.kill(-child.pid, 'SIGTERM');
    } catch {
        // gone already
    }
}

/** Wait until an address answers. */
async function ready(url: string): Promise<void> {
    for (let attempt = 0; attempt < 120; attempt++) {
        try {
            const response = await fetch(url);
            if (response.ok) return;
        } catch {
            // not listening yet
        }
        await new Promise((resolve) => setTimeout(resolve, 500));
    }
    throw new Error(`${url} did not answer`);
}

/** Wait until a port accepts connections. */
async function listening(port: number): Promise<void> {
    for (let attempt = 0; attempt < 60; attempt++) {
        const open = await new Promise<boolean>((resolve) => {
            const socket = connect(port, '127.0.0.1');
            socket.once('connect', () => {
                socket.end();
                resolve(true);
            });
            socket.once('error', () => resolve(false));
        });
        if (open) return;
        await new Promise((resolve) => setTimeout(resolve, 250));
    }
    throw new Error(`nothing listens on ${port}`);
}

/** Wait until nothing answers at an address any more. */
async function gone(url: string): Promise<void> {
    for (let attempt = 0; attempt < 60; attempt++) {
        try {
            await fetch(url);
        } catch {
            return;
        }
        await new Promise((resolve) => setTimeout(resolve, 250));
    }
    throw new Error(`${url} still answers`);
}

/** Seed the demo band and start a backend on it. */
async function serveDemo(
    locale: string,
    conflict: boolean,
    run: number,
): Promise<{ servers: ChildProcess[]; shown: Shown }> {
    const python = path.join(BACKEND, '.venv/bin/python');
    const env = {
        ...process.env,
        DATABASE_URL: `sqlite+aiosqlite:///${DATABASE}`,
    };
    rmSync(path.join(BACKEND, DATABASE), { force: true });
    execFileSync(
        python,
        [
            'scripts/seed_demo.py',
            '--locale',
            locale,
            '--manifest',
            MANIFEST,
            ...(conflict ? [] : ['--no-conflict']),
        ],
        { cwd: BACKEND, env, stdio: ['ignore', 'ignore', 'inherit'] },
    );
    const shown = JSON.parse(readFileSync(MANIFEST, 'utf8')) as Shown;
    const redisPort = REDIS_PORTS + run;
    const redis = start(
        path.join(BACKEND, '.venv/bin/python'),
        ['scripts/fake_redis_server.py', '--port', String(redisPort)],
        BACKEND,
    );
    await listening(redisPort);
    const backend = start(
        path.join(BACKEND, '.venv/bin/granian'),
        [
            '--interface',
            'asgi',
            '--host',
            '127.0.0.1',
            '--port',
            String(BACKEND_PORT),
            '--log-level',
            'warning',
            'fanfaron.main:app',
        ],
        BACKEND,
        {
            DATABASE_URL: `sqlite+aiosqlite:///${DATABASE}`,
            REDIS_URL: `redis://127.0.0.1:${redisPort}/0`,
            // Mocked e-mail, so the code 000000 signs in.
            DEBUG: 'true',
        },
    );
    await ready(`http://127.0.0.1:${BACKEND_PORT}/api/health`);
    return { servers: [backend, redis], shown };
}

/** A browser context for a device, answered by the local servers only. */
async function open(
    browser: Browser,
    device: Device,
    locale: string,
    session: SessionState | undefined,
): Promise<BrowserContext> {
    const context = await browser.newContext({
        storageState: session,
        viewport: { width: device.width, height: device.height },
        deviceScaleFactor: device.scale,
        isMobile: device.touch,
        hasTouch: device.touch,
        locale,
        timezoneId: 'Europe/Paris',
        colorScheme: device.dark ? 'dark' : 'light',
        reducedMotion: 'reduce',
        // A service worker would fetch around the routing below.
        serviceWorkers: 'block',
    });
    await context.route('**/*', async (route) => {
        const url = new URL(route.request().url());
        if (url.origin !== ORIGIN) {
            await route.abort();
            return;
        }
        const response = await route.fetch({
            url: `${LOCAL}${url.pathname}${url.search}`,
        });
        await route.fulfill({ response });
    });
    return context;
}

/** Sign in as the demo musician, with the code the debug backend accepts. */
async function signIn(page: Page): Promise<void> {
    await page.goto(`${ORIGIN}/`);
    const identifier = page.getByRole('textbox').first();
    await identifier.fill('demo@example.com');
    await identifier.press('Enter');
    const code = page.locator('input[autocomplete="one-time-code"]');
    await code.fill('000000');
    await code.press('Enter');
    await page.waitForURL((url) => !url.pathname.startsWith('/verify'));
}

/** Open a screen and save it once the page has settled. */
async function capture(
    page: Page,
    device: Device,
    screen: Screen,
    shown: Shown,
    file: string,
): Promise<void> {
    await page.goto(`${ORIGIN}${screen.path(shown, device)}`);
    await page.waitForLoadState('networkidle');
    await page.evaluate(() => document.fonts.ready);
    if (screen.name === '3-reader') {
        await page.locator('dialog canvas').first().waitFor();
    }
    if (screen === CONFLICT_SCREEN && shown.concert) {
        // On a phone the clash is below the fold: bring its card up.
        const link = page.locator(`a[href*="${shown.concert}"]`).last();
        await link.waitFor();
        await link.evaluate((element) => {
            const box = element.getBoundingClientRect();
            if (box.bottom > window.innerHeight) {
                element.scrollIntoView({ block: 'center' });
            }
        });
    }
    // Lazy images, skeletons that wait before showing, the sheet rendering.
    await page.waitForTimeout(1500);
    await page.screenshot({ path: file });
}

type SessionState = Awaited<ReturnType<BrowserContext['storageState']>>;

/** Capture the given screens on the given devices, signed in on the first. */
async function captureAll(
    browser: Browser,
    locale: string,
    folder: string,
    shown: Shown,
    screens: Screen[],
    devices: Device[],
): Promise<void> {
    let session: SessionState | undefined;
    for (const device of devices) {
        const dir = path.join(folder, device.name);
        mkdirSync(dir, { recursive: true });
        const context = await open(browser, device, locale, session);
        const page = await context.newPage();
        if (!session) {
            await signIn(page);
            session = await context.storageState();
        }
        for (const screen of screens) {
            await capture(
                page,
                device,
                screen,
                shown,
                path.join(dir, `${screen.name}.png`),
            );
            console.log(`${locale} ${device.name} ${screen.name}`);
        }
        await context.close();
    }
}

/** Stop every server we started, when the run is cut short. */
function stopOnSignal(): void {
    for (const signal of ['SIGINT', 'SIGTERM'] as const) {
        process.once(signal, () => {
            for (const child of running) stop(child);
            process.exit(130);
        });
    }
}

/** Refuse to run over servers a previous run left behind: they would answer
 *  in place of ours, from another database or an older build. */
async function portsFree(): Promise<void> {
    for (const url of [LOCAL, `http://127.0.0.1:${BACKEND_PORT}/api/health`]) {
        let answered = false;
        try {
            await fetch(url);
            answered = true;
        } catch {
            // free
        }
        if (answered) throw new Error(`${url} already answers: stop it first`);
    }
}

/** Build the app, then capture every language. */
async function main(): Promise<void> {
    const { values } = parseArgs({
        options: {
            locales: { type: 'string', default: LOCALES.join(',') },
            devices: {
                type: 'string',
                default: DEVICES.map((d) => d.name).join(','),
            },
            'skip-build': { type: 'boolean', default: false },
        },
    });
    const locales = values.locales.split(',');
    for (const locale of locales) {
        if (!LOCALES.includes(locale)) throw new Error(`No ${locale} demo`);
    }
    const names = [...new Set(values.devices.split(','))];
    const devices = names.map((name) => {
        const device = DEVICES.find((d) => d.name === name);
        if (!device) throw new Error(`No ${name} device`);
        return device;
    });

    await portsFree();
    stopOnSignal();

    if (!values['skip-build']) {
        // The deployed bundle, as `pnpm build` makes it.
        execFileSync(
            'pnpm',
            ['exec', 'vite', 'build', '--mode', 'web', '--logLevel', 'warn'],
            { cwd: FRONTEND, stdio: 'inherit' },
        );
    }

    const frontend = start(
        'pnpm',
        [
            'preview',
            '--port',
            String(FRONTEND_PORT),
            '--host',
            '127.0.0.1',
            '--strictPort',
        ],
        FRONTEND,
        { API_PROXY_PORT: String(BACKEND_PORT) },
    );
    const browser = await chromium.launch({
        // A request that slipped past the routing must fail, not reach the
        // real fanfaron.app.
        args: ['--host-resolver-rules=MAP fanfaron.app 127.0.0.1:9'],
    });
    try {
        await ready(LOCAL);
        let run = 0;
        for (const locale of locales) {
            // Into a folder of its own first: a failed run keeps the last
            // complete set of the language.
            const partial = path.join(OUT, `${locale}.partial`);
            rmSync(partial, { recursive: true, force: true });
            for (const conflict of [false, true]) {
                // The home page does not show the conflict.
                const taken = conflict
                    ? devices.filter((d) => d.store)
                    : devices;
                if (taken.length === 0) continue;
                const { servers, shown } = await serveDemo(
                    locale,
                    conflict,
                    run++,
                );
                try {
                    await captureAll(
                        browser,
                        locale,
                        partial,
                        shown,
                        conflict ? [CONFLICT_SCREEN] : SCREENS,
                        taken,
                    );
                } finally {
                    for (const server of servers) stop(server);
                    await gone(`http://127.0.0.1:${BACKEND_PORT}/api/health`);
                }
            }
            // Every device first, so a missing one replaces nothing.
            for (const device of devices) {
                if (!existsSync(path.join(partial, device.name))) {
                    throw new Error(`${locale} ${device.name}: not taken`);
                }
            }
            for (const device of devices) {
                const done = path.join(OUT, locale, device.name);
                rmSync(done, { recursive: true, force: true });
                mkdirSync(path.dirname(done), { recursive: true });
                renameSync(path.join(partial, device.name), done);
            }
            rmSync(partial, { recursive: true, force: true });
        }
    } finally {
        await browser.close();
        stop(frontend);
        for (const child of running) stop(child);
        rmSync(path.join(BACKEND, DATABASE), { force: true });
        rmSync(MANIFEST, { force: true });
    }
}

await main();

import { type ChildProcess, spawn } from 'node:child_process';
import {
    mkdirSync,
    readFileSync,
    rmSync,
    unlinkSync,
    writeFileSync,
} from 'node:fs';
import { Socket } from 'node:net';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import type { Request } from '@playwright/test';
import Database from 'better-sqlite3';
import { test as base } from 'playwright-bdd';
import { FAKETIME_SH, serverClock, testNowMs } from './helpers/clock';
import { latestOtpCode, workerUploadDirs } from './helpers/db';
import { forgetRateLimits } from './helpers/redis';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

const BACKEND_BASE_PORT = 9100;
const FRONTEND_BASE_PORT = 9200;
const REDIS_BASE_PORT = 9300;
const BACKEND_DIR = path.resolve(__dirname, '../backend');
const BASE_DB = path.join(BACKEND_DIR, 'fanfaron_e2e.db');
const AUTH_DIR = path.resolve(__dirname, '.auth');

/** Describe a failed fetch: undici hides the real reason in `cause`. */
function describeFetchFailure(error: unknown): string {
    if (!(error instanceof Error)) return String(error);
    const cause =
        error.cause instanceof Error ? ` (${error.cause.message})` : '';
    return `${error.message}${cause}`;
}

/** Poll a TCP port until something accepts a connection, or timeout.
 *
 * The fake Redis speaks no HTTP, so `waitForServer` cannot see it. Without this
 * the first login can outrun the server on a cold CI runner. */
async function waitForPort(port: number, timeoutMs = 30_000): Promise<void> {
    const start = Date.now();
    while (Date.now() - start < timeoutMs) {
        const reachable = await new Promise<boolean>((resolve) => {
            const socket = new Socket();
            const done = (ok: boolean) => {
                socket.destroy();
                resolve(ok);
            };
            socket.setTimeout(1000);
            socket.once('connect', () => done(true));
            socket.once('timeout', () => done(false));
            socket.once('error', () => done(false));
            socket.connect(port, '127.0.0.1');
        });
        if (reachable) return;
        await new Promise((r) => setTimeout(r, 200));
    }
    throw new Error(
        `Redis on port ${port} did not start within ${timeoutMs}ms`,
    );
}

/** Poll a URL until it responds with 2xx, or timeout.
 *
 * The timeout message carries the last attempt's outcome: "did not become
 * ready" alone cannot distinguish a server that never listened (ECONNREFUSED)
 * from one that answers the wrong status, and the two have opposite fixes. */
async function waitForServer(url: string, timeoutMs = 30_000): Promise<void> {
    const start = Date.now();
    let lastOutcome = 'no attempt completed';
    while (Date.now() - start < timeoutMs) {
        try {
            const res = await fetch(url);
            if (res.ok) return;
            lastOutcome = `HTTP ${res.status} ${res.statusText}`;
        } catch (error) {
            lastOutcome = describeFetchFailure(error);
        }
        await new Promise((r) => setTimeout(r, 250));
    }
    throw new Error(
        `Server at ${url} did not become ready within ${timeoutMs}ms (last attempt: ${lastOutcome})`,
    );
}

/** Promise that rejects if the process exits unexpectedly during startup. */
function rejectOnExit(proc: ChildProcess): Promise<never> {
    const promise = new Promise<never>((_, reject) => {
        proc.on('exit', (code, signal) => {
            reject(
                new Error(
                    `Process crashed during startup (code=${code}, signal=${signal})`,
                ),
            );
        });
    });
    // Suppress unhandled rejection if process exits after waitForServer resolves.
    promise.catch(() => {});
    return promise;
}

// Every server we spawn, so an interrupted run can still take them down. Without
// this the leftovers keep holding the fixtures' ports, and the next run's
// `waitForServer` polls a stale server (or times out) — which looked exactly
// like load flakiness.
const spawnedGroups = new Set<ChildProcess>();

/** Signal a spawned server's whole process group.
 *
 * `proc` is only the launcher — granian forks its worker process and
 * `pnpm preview` forks vite — so signalling the child alone leaves the actual
 * server running. They are spawned detached, hence group leaders, so the
 * negative pid reaches every descendant. */
function signalGroup(proc: ChildProcess, signal: NodeJS.Signals): void {
    if (proc.pid === undefined) return;
    if (proc.exitCode !== null || proc.signalCode !== null) return;
    try {
        process.kill(-proc.pid, signal);
    } catch {
        // Negative pids are POSIX-only, and the group is gone once every member
        // exited. Fall back to the launcher alone rather than signalling nothing.
        try {
            proc.kill(signal);
        } catch {
            // already gone
        }
    }
}

/** Stop a spawned server: ask nicely, then insist. */
function killProcess(proc: ChildProcess): void {
    signalGroup(proc, 'SIGTERM');
    const hardStop = setTimeout(() => signalGroup(proc, 'SIGKILL'), 3000);
    // Don't hold the runner open just to wait for the escalation.
    hardStop.unref();
    proc.once('exit', () => {
        clearTimeout(hardStop);
        spawnedGroups.delete(proc);
    });
}

let exitHooksInstalled = false;

/** Last resort: kill every spawned group when the runner itself goes down. */
function installExitHooks(): void {
    if (exitHooksInstalled) return;
    exitHooksInstalled = true;
    // 'exit' handlers must be synchronous, so signal straight away.
    process.on('exit', () => {
        for (const proc of spawnedGroups) signalGroup(proc, 'SIGKILL');
    });
    for (const signal of ['SIGINT', 'SIGTERM'] as const) {
        process.on(signal, () => {
            for (const proc of spawnedGroups) signalGroup(proc, 'SIGKILL');
            process.exit(1);
        });
    }
}

type SqlValue = string | number | bigint | Buffer | null;

/** Every row of every table, so the worker database can be put back verbatim. */
type Snapshot = { table: string; rows: Record<string, SqlValue>[] }[];

/** Read the seeded state out of the template, once per worker. */
function snapshotDatabase(db: Database.Database): Snapshot {
    const tables = db
        .prepare(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'",
        )
        .all() as { name: string }[];
    return tables.map(({ name }) => ({
        table: name,
        rows: db.prepare(`SELECT * FROM "${name}"`).all() as Record<
            string,
            SqlValue
        >[],
    }));
}

/** Put the worker database back to the state it was cloned in.
 *
 * Not a file copy: the backend holds the database open by the time any test
 * runs, so the restore has to be SQL against the same file. Rows go back with
 * their original ids, and that is what keeps the worker's session valid — it
 * lives in Redis and names its user by id.
 *
 * Foreign keys are off on this connection, so the deletes need no ordering. The
 * database is in `delete` journal mode rather than WAL, so the transaction
 * locks readers out while it runs; hence the busy timeout. */
function restoreSnapshot(dbPath: string, snapshot: Snapshot): void {
    const db = new Database(dbPath);
    db.pragma('foreign_keys = OFF');
    db.pragma('busy_timeout = 5000');
    db.transaction(() => {
        for (const { table } of snapshot) {
            db.prepare(`DELETE FROM "${table}"`).run();
        }
        for (const { table, rows } of snapshot) {
            if (!rows.length) continue;
            const columns = Object.keys(rows[0]);
            const placeholders = columns.map(() => '?').join(', ');
            const statement = db.prepare(
                `INSERT INTO "${table}" (${columns.map((c) => `"${c}"`).join(', ')}) VALUES (${placeholders})`,
            );
            for (const row of rows)
                statement.run(columns.map((column) => row[column]));
        }
    })();
    db.close();
}

/** Authenticate a user via API and return the session_id cookie value. */
async function authenticateViaApi(
    backendPort: number,
    dbPath: string,
    email: string,
): Promise<string> {
    // Logging in signs up an unknown identifier, so a caller whose account an
    // earlier scenario destroyed would quietly get a brand-new empty one, and
    // every later lookup by email would miss. Say so here instead.
    const identityDb = new Database(dbPath);
    const known = identityDb
        .prepare('SELECT 1 FROM user WHERE email = ?')
        .get(email);
    identityDb.close();
    if (!known) {
        throw new Error(
            `Cannot authenticate ${email}: no such user. A scenario removed the identity, and logging in would create an empty account in its place.`,
        );
    }

    const loginRes = await fetch(
        `http://127.0.0.1:${backendPort}/api/auth/login`,
        {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ identifier: email }),
        },
    );
    if (!loginRes.ok) {
        throw new Error(
            `Login failed for ${email}: ${loginRes.status} ${await loginRes.text()}`,
        );
    }

    // The server writes the code before it answers.
    const code = latestOtpCode(dbPath, email);

    const res = await fetch(
        `http://127.0.0.1:${backendPort}/api/auth/login/verify`,
        {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ identifier: email, code }),
        },
    );

    const cookies = res.headers.getSetCookie();
    for (const cookie of cookies) {
        const match = cookie.match(/__Host-session_id=([^;]+)/);
        if (match) return match[1];
    }
    throw new Error(`No session cookie in response for ${email}`);
}

/** Re-mint the stored session if a previous test destroyed it.
 *
 * The storage state is written once per worker, but the session it carries
 * lives in the backend, where any scenario can end it — logging out is one, and
 * it invalidates the cookie for every test that follows. The next test then
 * opens on the login page and fails thirty seconds later, which reads as
 * flakiness; only Playwright's habit of recycling a worker after a failure
 * keeps the damage to a single test instead of the rest of the run.
 *
 * Checking is one round-trip on loopback, and re-authenticating happens only
 * after a test that actually signed out. */
async function ensureLiveSession(
    backendPort: number,
    dbPath: string,
    email: string,
    statePath: string,
): Promise<void> {
    const state = JSON.parse(readFileSync(statePath, 'utf8')) as {
        cookies: { value: string }[];
    };
    const res = await fetch(`http://127.0.0.1:${backendPort}/api/auth/me`, {
        headers: { Cookie: `__Host-session_id=${state.cookies[0].value}` },
    });
    if (res.ok) return;
    writeStorageState(
        statePath,
        await authenticateViaApi(backendPort, dbPath, email),
    );
}

/** Write a Playwright storage state file with a session cookie. */
function writeStorageState(filePath: string, sessionId: string): void {
    const state = {
        cookies: [
            {
                // The `__Host-` prefix stops any sibling subdomain writing a
                // cookie under this name; the browser enforces it by requiring
                // Secure, no Domain and a root path. Secure over plain http is
                // fine because these run on localhost, which browsers exempt
                // from the HTTPS check for exactly this reason.
                name: '__Host-session_id',
                value: sessionId,
                domain: 'localhost',
                path: '/',
                expires: Math.floor(Date.now() / 1000) + 30 * 24 * 60 * 60,
                httpOnly: true,
                secure: true,
                sameSite: 'Lax' as const,
            },
        ],
        origins: [],
    };
    writeFileSync(filePath, JSON.stringify(state));
}

export type Role = 'board' | 'member';

export type ServerInfo = {
    baseURL: string;
    boardStatePath: string;
    memberStatePath: string;
    dbPath: string;
    ensureSession: (role: Role) => Promise<void>;
    beginTest: () => Promise<void>;
};

type WorkerFixtures = {
    workerServers: ServerInfo;
};

const workerTest = base.extend<object, WorkerFixtures>({
    workerServers: [
        async ({}, use, workerInfo) => {
            const idx = workerInfo.workerIndex;
            const backendPort = BACKEND_BASE_PORT + idx;
            const redisPort = REDIS_BASE_PORT + idx;
            const frontendPort = FRONTEND_BASE_PORT + idx;
            const dbFileName = `fanfaron_e2e_w${idx}.db`;
            const dbCopy = path.join(BACKEND_DIR, dbFileName);

            // Progress markers: should the fixture be cut short anyway, the last
            // line printed says how far the bootstrap got.
            const step = (message: string) =>
                console.log(`E2E worker ${idx}: ${message}`);

            step('copying template database');
            const srcDb = new Database(BASE_DB, { readonly: true });
            await srcDb.backup(dbCopy);
            const seed = snapshotDatabase(srcDb);
            srcDb.close();
            step('spawning servers');

            const databaseUrl = `sqlite+aiosqlite:///${dbFileName}`;
            // A fresh fake Mollie per worker.
            const mollieStore = path.join(
                BACKEND_DIR,
                `fake-mollie_e2e_w${idx}.json`,
            );
            rmSync(mollieStore, { force: true });
            // Uploads of its own too, emptied now and removed at the end: the
            // files are part of what each run starts without.
            const uploads = workerUploadDirs(dbCopy);
            const uploadsRoot = path.dirname(uploads.public);
            rmSync(uploadsRoot, { recursive: true, force: true });
            mkdirSync(uploads.public, { recursive: true });
            mkdirSync(uploads.private, { recursive: true });
            // Every worker clones the same template DB, so user ids and emails are
            // identical across workers. Sharing one Redis would make their sessions
            // and OTP rate-limit buckets collide — that surfaced as "Login failed:
            // 500" on concurrent logins. One fake server per worker, rather than one
            // shared server split into databases: the suite then needs nothing
            // installed on the machine, which is what lets CI run without services.
            const redisUrl = `redis://127.0.0.1:${redisPort}/0`;
            // The venv's programs directly, not `uv run`: uv re-resolves the
            // environment on every launch, once per server and per worker, and
            // that showed up as load flakiness.
            const redisProc: ChildProcess = spawn(
                FAKETIME_SH,
                [
                    serverClock(),
                    path.join(BACKEND_DIR, '.venv/bin/python'),
                    'scripts/fake_redis_server.py',
                    '--port',
                    String(redisPort),
                ],
                {
                    cwd: BACKEND_DIR,
                    env: { ...process.env },
                    stdio: ['ignore', 'pipe', 'pipe'],
                    detached: true,
                },
            );
            spawnedGroups.add(redisProc);
            redisProc.stderr?.on('data', (d: Buffer) =>
                process.stderr.write(`[redis] ${d}`),
            );
            // The API and the export worker read the same settings.
            const backendEnv = {
                ...process.env,
                DATABASE_URL: databaseUrl,
                REDIS_URL: redisUrl,
                // Dramatiq goes through this worker's Redis, where the export
                // worker reads its jobs. Under TESTING, the API would queue them
                // in a stub broker of its own, which no worker ever reads.
                TESTING: 'false',
                // DEBUG drives behaviour the suite needs — mocked email/SMS,
                // non-secure session cookies — but it also used to pick the log
                // level, which drowned CI in driver chatter. Set the level
                // explicitly; raise it to debug a single run.
                DEBUG: 'true',
                LOG_LEVEL: process.env.E2E_LOG_LEVEL ?? 'info',
                // Billing on, as in production once launched. The
                // seeded bands have cover; billing.feature takes it
                // back where a scenario needs a band without it.
                BILLING_LAUNCH_DATE: '2020-01-01',
                // Payments go to the fake Mollie on this backend, with
                // its own store, and come back to this worker's app,
                // whatever the developer's .env says.
                MOLLIE_API_URL: `http://127.0.0.1:${backendPort}/fake-mollie`,
                MOLLIE_API_KEY: 'test_e2e',
                FAKE_MOLLIE_STORE: mollieStore,
                // The origin the browser uses, or the session is lost on the way back.
                APP_URL: `http://localhost:${frontendPort}`,
                // The worker's Redis outlives the scenarios, which open
                // the demo band as the same seeded accounts: the daily
                // cap would refuse them after five.
                DEMO_BUILDS_MAX_PER_DAY: '1000',
                UPLOADS_DIR: uploads.public,
                PRIVATE_UPLOADS_DIR: uploads.private,
            };
            let workerProc: ChildProcess | undefined;
            const backendProc: ChildProcess = spawn(
                FAKETIME_SH,
                [
                    serverClock(),
                    path.join(BACKEND_DIR, '.venv/bin/granian'),
                    '--interface',
                    'asgi',
                    '--host',
                    '127.0.0.1',
                    '--port',
                    String(backendPort),
                    '--log-level',
                    'warning',
                    'fanfaron.main:app',
                ],
                {
                    cwd: BACKEND_DIR,
                    env: backendEnv,
                    stdio: ['ignore', 'pipe', 'pipe'],
                    // Own process group, so teardown can signal the launcher *and*
                    // the server it forks. The exit hooks below take them down if
                    // the runner dies before teardown.
                    detached: true,
                },
            );
            installExitHooks();
            spawnedGroups.add(backendProc);
            backendProc.stdout?.on('data', (d: Buffer) =>
                process.stdout.write(`[backend] ${d}`),
            );
            backendProc.stderr?.on('data', (d: Buffer) =>
                process.stderr.write(`[backend] ${d}`),
            );

            // `--host 127.0.0.1`: left to its default, vite listens on "localhost",
            // which Node resolves to a *single* address — ::1 where the resolver
            // prefers IPv6, as in the CI container, while clients reach for
            // 127.0.0.1 and get ECONNREFUSED. Pin the family instead of hoping both
            // ends resolve the name the same way.
            // `--strictPort`: without it a busy port makes vite quietly bind the next
            // one, and the tests then drive whatever answers on the expected port.
            // `--bypass-lock`: since 8.4, Vite refuses a second `vite preview` of
            // the same project, whatever its port. Each worker runs its own.
            const frontendProc: ChildProcess = spawn(
                'pnpm',
                [
                    'preview',
                    '--port',
                    String(frontendPort),
                    '--host',
                    '127.0.0.1',
                    '--strictPort',
                    '--bypass-lock',
                ],
                {
                    cwd: path.resolve(__dirname, '../frontend'),
                    env: {
                        ...process.env,
                        API_PROXY_PORT: String(backendPort),
                    },
                    stdio: ['ignore', 'pipe', 'pipe'],
                    detached: true,
                },
            );
            spawnedGroups.add(frontendProc);
            frontendProc.stdout?.on('data', (d: Buffer) =>
                process.stdout.write(`[frontend] ${d}`),
            );
            frontendProc.stderr?.on('data', (d: Buffer) =>
                process.stderr.write(`[frontend] ${d}`),
            );

            try {
                await waitForPort(redisPort);
                step('redis ready');
                // A Dramatiq worker for the band exports only, once Redis
                // answers: the other jobs (notifications, thumbnails) stay
                // off, as the scenarios expect.
                workerProc = spawn(
                    FAKETIME_SH,
                    [
                        serverClock(),
                        path.join(BACKEND_DIR, '.venv/bin/dramatiq'),
                        'fanfaron.tasks',
                        '--queues',
                        'band_exports',
                        '--processes',
                        '1',
                        '--threads',
                        '1',
                    ],
                    {
                        cwd: BACKEND_DIR,
                        env: backendEnv,
                        // Dramatiq logs to stderr only.
                        stdio: ['ignore', 'ignore', 'pipe'],
                        detached: true,
                    },
                );
                spawnedGroups.add(workerProc);
                // Only the records above INFO, with their following lines: Dramatiq
                // logs every start and every job at INFO.
                let shown = false;
                workerProc.stderr?.on('data', (d: Buffer) => {
                    for (const line of d.toString().split('\n')) {
                        const level =
                            /^\[\d{4}-[^\]]*\](?: \[[^\]]*\])* \[(\w+)\] /.exec(
                                line,
                            );
                        if (level)
                            shown = !['DEBUG', 'INFO'].includes(level[1]);
                        if (shown && line)
                            process.stderr.write(`[worker] ${line}\n`);
                    }
                });
                await Promise.all([
                    Promise.race([
                        waitForServer(
                            `http://127.0.0.1:${backendPort}/api/health`,
                        ),
                        rejectOnExit(backendProc),
                    ]).then(() => step('backend ready')),
                    Promise.race([
                        waitForServer(`http://localhost:${frontendPort}`),
                        rejectOnExit(frontendProc),
                    ]).then(() => step('frontend ready')),
                ]);

                mkdirSync(AUTH_DIR, { recursive: true });
                const boardStatePath = path.join(
                    AUTH_DIR,
                    `board_w${idx}.json`,
                );
                const memberStatePath = path.join(
                    AUTH_DIR,
                    `member_w${idx}.json`,
                );

                const boardSessionId = await authenticateViaApi(
                    backendPort,
                    dbCopy,
                    'existing@example.com',
                );
                writeStorageState(boardStatePath, boardSessionId);

                const memberSessionId = await authenticateViaApi(
                    backendPort,
                    dbCopy,
                    'member@example.com',
                );
                writeStorageState(memberStatePath, memberSessionId);
                step('authenticated');

                await use({
                    baseURL: `http://localhost:${frontendPort}`,
                    boardStatePath,
                    memberStatePath,
                    dbPath: dbCopy,
                    // Every scenario starts from the seed, with the whole
                    // allowance of the rate limits. With fullyParallel, the
                    // scenarios of one file run on any worker and in any
                    // order, and a retry always gets a fresh worker. So a
                    // scenario that reads what another one left behind passes
                    // or fails by luck. Both take a few milliseconds.
                    beginTest: async () => {
                        restoreSnapshot(dbCopy, seed);
                        await forgetRateLimits(redisPort);
                    },
                    ensureSession: (role) =>
                        role === 'board'
                            ? ensureLiveSession(
                                  backendPort,
                                  dbCopy,
                                  'existing@example.com',
                                  boardStatePath,
                              )
                            : ensureLiveSession(
                                  backendPort,
                                  dbCopy,
                                  'member@example.com',
                                  memberStatePath,
                              ),
                });

                try {
                    unlinkSync(boardStatePath);
                } catch {}
                try {
                    unlinkSync(memberStatePath);
                } catch {}
            } finally {
                killProcess(backendProc);
                if (workerProc) killProcess(workerProc);
                killProcess(frontendProc);
                killProcess(redisProc);
                try {
                    unlinkSync(dbCopy);
                } catch {}
                rmSync(uploadsRoot, { recursive: true, force: true });
            }
        },
        // A worker fixture inherits the test timeout (30s) by default — exactly
        // what `waitForServer` allows itself, so Playwright cut the fixture off
        // before the poller could report *why* a server never answered. Leave the
        // poller room to raise its own error.
        { scope: 'worker', timeout: 60_000 },
    ],

    baseURL: async ({ workerServers }, use) => {
        await use(workerServers.baseURL);
    },

    // A scenario tagged @touch runs on a touch screen, as on a phone or a
    // tablet: the page sees a coarse pointer.
    hasTouch: async ({ $tags }, use) => {
        await use($tags.includes('@touch'));
    },

    // A test can end on an optimistic update while its save is still on the
    // way. The backend then writes it after the next test's restore, into
    // that test's data, or fails on a row the restore removed. So the test
    // ends only once its writes have landed.
    //
    // Only writes, and only for 5 s. When a page navigates away, Playwright
    // reports neither an answer nor a failure for the requests it dropped, so
    // every abandoned load would cost the full wait. A scenario can also
    // stall the network on purpose. The cost: a GET that writes (the activity
    // feed marks itself seen) is not covered.
    context: async ({ context }, use) => {
        // The write has landed once the server answers: no need to wait for
        // a body the page may never read.
        const pendingWrites = new Set<Request>();
        const settle = (request: Request) => pendingWrites.delete(request);
        context.on('request', (request) => {
            if (request.method() !== 'GET') pendingWrites.add(request);
        });
        context.on('response', (response) => settle(response.request()));
        context.on('requestfailed', settle);
        // The pages run on the suite's clock too. Service and web workers do
        // not: Playwright's clock covers pages only.
        await context.clock.install({ time: testNowMs() });
        await use(context);
        if (pendingWrites.size === 0) return;
        // `response()` resolves on the answer, or with null on a failure.
        let timer: NodeJS.Timeout | undefined;
        const late = await Promise.race([
            Promise.all([...pendingWrites].map((r) => r.response())).then(
                () => false,
            ),
            new Promise<boolean>((resolve) => {
                timer = setTimeout(() => resolve(true), 5_000);
            }),
        ]);
        clearTimeout(timer);
        if (late) {
            const urls = [...pendingWrites].map(
                (request) => `${request.method()} ${request.url()}`,
            );
            console.warn(
                `Writes still unanswered 5 s after the test: ${urls.join(', ')}. They may land in the next test's data.`,
            );
        }
    },
});

// `storageState` is where the restore hangs, rather than an auto
// fixture: every test comes from the `test` object below, and Playwright
// always resolves `storageState` to build the context, so the seed is back
// before the session is checked without an implicit ordering.

/** What the steps of one scenario hand to each other. Each step file adds
 *  its own fields (`declare module '../fixtures'`). It starts empty in every
 *  scenario, so a step never reads what an earlier scenario left. */
// biome-ignore lint/suspicious/noEmptyInterface: the step files extend it.
export interface ScenarioState {}

/** The value an earlier step of the scenario stored, or an error that names
 *  the step the scenario lacks. */
export function stored<T>(value: T | undefined, step: string): T {
    if (value === undefined) {
        throw new Error(
            `Nothing stored yet: the scenario needs "${step}" first.`,
        );
    }
    return value;
}

/** A test signed in as a board member. A scenario tagged @member starts
 *  signed in as a plain member instead. */
export const test = workerTest.extend<{ ctx: ScenarioState }>({
    ctx: async ({}, use) => {
        await use({});
    },
    storageState: async ({ workerServers, $tags }, use) => {
        await workerServers.beginTest();
        if ($tags.includes('@member')) {
            await workerServers.ensureSession('member');
            await use(workerServers.memberStatePath);
        } else {
            await workerServers.ensureSession('board');
            await use(workerServers.boardStatePath);
        }
    },
});

export { expect } from '@playwright/test';

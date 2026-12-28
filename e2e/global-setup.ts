import { execFileSync, execSync, spawn } from 'node:child_process';
import { createHash } from 'node:crypto';
import {
    existsSync,
    mkdirSync,
    readdirSync,
    readFileSync,
    readlinkSync,
    rmSync,
    statSync,
    unlinkSync,
} from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { AUTH_DIR } from './helpers/auth-states';
import { FAKETIME_SH } from './helpers/clock';
import { E2E_UPLOADS_ROOT, ensureNonBoardUser } from './helpers/db';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_DIR = path.resolve(__dirname, '..');

/** Kill servers a previous run left holding the fixtures' ports.
 *
 * The fixture tears its servers down and hooks process exit, but a hard kill of
 * the runner (SIGKILL, a crashed CI step) bypasses both. Leftovers then keep
 * ports 9100+/9200+/9300+, so the next run's server binds elsewhere while the tests
 * still target the expected port — they end up driving a stale build. Only
 * processes whose cwd is inside this repo are killed, so nothing else on the
 * machine is touched. Best-effort: skipped where `ss` is unavailable. */
function freeStaleServerPorts(): void {
    let listing: string;
    try {
        listing = execSync('ss -tlnpH', { encoding: 'utf8' });
    } catch {
        return;
    }
    const pids = new Set<number>();
    for (const line of listing.split('\n')) {
        if (!/:(9[123]\d\d)\s/.test(line)) continue;
        for (const match of line.matchAll(/pid=(\d+)/g)) {
            pids.add(Number(match[1]));
        }
    }
    for (const pid of pids) {
        let cwd: string;
        try {
            cwd = readlinkSync(`/proc/${pid}/cwd`);
        } catch {
            continue;
        }
        if (!cwd.startsWith(REPO_DIR)) continue;
        try {
            process.kill(pid, 'SIGKILL');
            console.log(
                `E2E global setup: freed port held by stale pid ${pid}`,
            );
        } catch {
            // gone already
        }
    }
}

/** Remove worker DB copies, uploads and auth files left over from a previous
 *  interrupted run. */
function cleanStaleWorkerFiles(): void {
    rmSync(E2E_UPLOADS_ROOT, { recursive: true, force: true });
    const backendDir = path.resolve(__dirname, '../backend');
    for (const file of readdirSync(backendDir)) {
        if (/^fanfaron_e2e_w\d+\.db/.test(file)) {
            unlinkSync(path.join(backendDir, file));
            console.log(`E2E global setup: removed stale ${file}`);
        }
    }

    const authDir = path.resolve(__dirname, '.auth');
    try {
        for (const file of readdirSync(authDir)) {
            if (/^(board|member)_w\d+\.json$/.test(file)) {
                unlinkSync(path.join(authDir, file));
            }
        }
    } catch {}
}

/** Whether a cached bundle lets this run skip the build.
 *
 * CI sets E2E_SKIP_BUILD when its cache of `frontend/build` hit, which happens
 * on a commit that left the frontend untouched — the build is the single most
 * expensive part of the job, more than the tests themselves. The existence
 * check is not belt-and-braces: serving a missing bundle would fail every test
 * with a blank page, which reads as a regression rather than a cache problem.
 * Never set locally, where a stale bundle is much likelier than in CI. */
function skipBuild(frontendDir: string): boolean {
    if (!process.env.E2E_SKIP_BUILD) return false;
    if (!existsSync(path.join(frontendDir, 'build', 'index.html'))) {
        console.log(
            'E2E global setup: E2E_SKIP_BUILD set but no bundle found, building anyway',
        );
        return false;
    }
    console.log('E2E global setup: reusing the cached frontend bundle');
    return true;
}

/** Whether a catalogue has changed since it was compiled, or was never
 *  compiled. */
function needsCompiling(po: string): boolean {
    const mo = po.replace(/\.po$/, '.mo');
    return !existsSync(mo) || statSync(po).mtimeMs > statSync(mo).mtimeMs;
}

/** Compile the server's translations, as the build does: the .mo files are
 *  not in the repository, and the backends of the workers read them. Only
 *  when a catalogue changed: rewriting the .mo files restarts a backend run
 *  with `--reload`, such as the one of `just dev`. */
function compileTranslations(): void {
    const backendDir = path.resolve(__dirname, '../backend');
    const locales = path.join(backendDir, 'src/fanfaron/locales');
    const catalogues = readdirSync(locales, {
        recursive: true,
        encoding: 'utf8',
    })
        .filter((file) => file.endsWith('.po'))
        .map((file) => path.join(locales, file));
    if (!catalogues.some(needsCompiling)) return;
    execSync(
        `${path.join(backendDir, '.venv/bin/python')} -m babel.messages.frontend -q compile`,
        { cwd: backendDir, stdio: 'inherit' },
    );
}

/** Import the backend once, so its bytecode is on disk before the workers start.
 *
 * The CI venv comes without .pyc files. Each worker's backend then compiles
 * the ~1,400 modules it imports, and the first four do it at the same time:
 * 18 to 32 s on the runner, against 7 to 10 s for later workers, with a 30 s
 * readiness timeout. One import here does that work once. It runs during the
 * frontend build, which mostly waits on a single core. */
function warmBackendBytecode(): Promise<void> {
    const backendDir = path.resolve(__dirname, '../backend');
    const proc = spawn(
        path.join(backendDir, '.venv/bin/python'),
        ['-c', 'import fanfaron.main, fakeredis'],
        {
            cwd: backendDir,
            // The environment the workers' backends get, so the same modules
            // load. fakeredis is for the fake Redis each worker starts too.
            env: {
                ...process.env,
                DATABASE_URL: 'sqlite+aiosqlite:///fanfaron_e2e.db',
                DEBUG: 'true',
            },
            stdio: ['ignore', 'inherit', 'inherit'],
        },
    );
    return new Promise((resolve, reject) => {
        proc.once('error', reject);
        proc.once('exit', (code) =>
            code === 0
                ? resolve()
                : reject(new Error(`Backend import failed (code=${code})`)),
        );
    });
}

/** Fail the run if the service worker precaches another pdf.js worker than
 *  the one the page starts.
 *
 * The service worker and the page each build `lib/pdf.worker.ts`, and only
 * matching hashes make the precached copy the one the reader asks for. Should
 * they drift, sheet music stops opening offline and nothing else says so. */
function assertPdfWorkerPrecached(frontendDir: string): void {
    const pattern = /_app\/immutable\/workers\/pdf\.worker-[\w-]+\.js/;
    const build = path.join(frontendDir, 'build');
    const precached = readFileSync(
        path.join(build, 'service-worker.js'),
        'utf8',
    ).match(pattern)?.[0];
    const chunks = path.join(build, '_app/immutable/chunks');
    const started = readdirSync(chunks)
        .filter((name) => name.endsWith('.js'))
        .map((name) => readFileSync(path.join(chunks, name), 'utf8'))
        .map((code) => code.match(pattern)?.[0])
        .find(Boolean);
    if (!precached || precached !== started) {
        throw new Error(
            `The service worker precaches ${precached} but the page starts ${started}`,
        );
    }
}

/** Fail the run if the service worker does not carry the hash of every build
 *  file as it ends up on disk.
 *
 * The worker gets these hashes while it is built, from the client files then
 * on disk. A step that changed a file after that would leave a revision that
 * no longer follows the content, and the precache could keep a stale copy
 * again. */
function assertImmutableRevisions(frontendDir: string): void {
    const build = path.join(frontendDir, 'build');
    const worker = readFileSync(path.join(build, 'service-worker.js'), 'utf8');
    const immutable = path.join(build, '_app/immutable');
    const quote = '[`"\']';
    /** A text to match as it is, inside a regular expression. */
    const escapeRegExp = (text: string) =>
        text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const missing = readdirSync(immutable, {
        recursive: true,
        withFileTypes: true,
    })
        .filter((entry) => entry.isFile() && !/\.(gz|br)$/.test(entry.name))
        .map((entry) => path.join(entry.parentPath, entry.name))
        .filter((file) => {
            const name = escapeRegExp(path.relative(build, file));
            const revision = createHash('sha256')
                .update(readFileSync(file))
                .digest('base64url')
                .slice(0, 16);
            // The revision under the file's path, as the worker looks it up.
            const listed = new RegExp(
                `${quote}${name}${quote}:${quote}${escapeRegExp(revision)}${quote}`,
            ).test(worker);
            // Built workers are not in SvelteKit's manifest: the service
            // worker adds the pdf.js one itself.
            const precached =
                file.includes(`${path.sep}workers${path.sep}`) ||
                new RegExp(`path:${quote}${name}${quote}`).test(worker);
            return !(listed && precached);
        });
    if (missing.length > 0) {
        throw new Error(
            `The service worker has no revision for the content of ${missing.length} build files, such as ${path.relative(build, missing[0])}`,
        );
    }
}

/** Seed additional test data before all e2e tests. */
export default async function globalSetup(): Promise<void> {
    // The servers run through it: without libfaketime, say so before any
    // worker waits for a server that never starts.
    execFileSync(FAKETIME_SH, ['+0', 'true'], { stdio: 'inherit' });
    freeStaleServerPorts();
    cleanStaleWorkerFiles();
    ensureNonBoardUser();
    compileTranslations();
    mkdirSync(AUTH_DIR, { recursive: true });
    console.log('E2E global setup: ensured non-board user exists');

    const warmed = warmBackendBytecode().then(() =>
        console.log('E2E global setup: backend bytecode compiled'),
    );
    // A failed build throws before `warmed` is awaited: keep its own failure
    // from turning into an unhandled rejection meanwhile.
    warmed.catch(() => {});
    const frontendDir = path.resolve(__dirname, '../frontend');
    if (skipBuild(frontendDir)) {
        await warmed;
        return;
    }
    console.log('E2E global setup: building frontend...');
    // `pnpm exec vite`, not `pnpm build`: that script now carries `--mode web`,
    // and a second --mode on the command line would be one flag fighting another.
    // `--logLevel warn`: the per-chunk bundle report is ~250 lines of noise in
    // the CI log. Warnings and build failures still come through.
    // The translations in the dev server's structure: see vite.config.ts.
    execSync('pnpm exec vite build --mode development --logLevel warn', {
        cwd: frontendDir,
        stdio: 'inherit',
        env: { ...process.env, PARAGLIDE_OUTPUT_STRUCTURE: 'locale-modules' },
    });
    assertPdfWorkerPrecached(frontendDir);
    assertImmutableRevisions(frontendDir);
    console.log('E2E global setup: frontend built');
    await warmed;
}

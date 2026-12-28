import { defineConfig, devices } from '@playwright/test';
import { defineBddConfig } from 'playwright-bdd';

const isCI = !!process.env.CI;

// The real time this run starts at, the origin of the suite's clock
// (helpers/clock.ts). Set once here; the workers inherit it.
process.env.E2E_RUN_START ??= String(Date.now());

const testDir = defineBddConfig({
    features: '../features/*.feature',
    steps: ['./steps/**/*.ts', './fixtures.ts'],
    featuresRoot: '..',
});

export default defineConfig({
    globalSetup: './global-setup.ts',
    testDir,
    // Every scenario now declares its own preconditions, so they can be scheduled
    // individually rather than a file at a time. Getting here meant replacing the
    // narratives — events.feature had a dozen scenarios reading an event an
    // earlier one created — with declarative Givens, and deleting the
    // "Cleanup - ..." scenarios that were teardown in disguise. Keep it that way:
    // a scenario that only passes after its neighbour is an isolation bug. The
    // database goes back to the seed before every scenario (fixtures.ts), so
    // such a scenario fails every time instead of by luck.
    fullyParallel: true,
    forbidOnly: isCI,
    retries: isCI ? 2 : 0,
    // Four everywhere, not Playwright's default of half the logical cores. Each
    // worker runs its own backend, vite preview, fakeredis and database copy,
    // so a worker costs far more than a core. In CI, the suite runs in three
    // shards (.github/workflows/ci.yml), each on a standard GitHub-hosted
    // runner, which has 4 vCPUs for a public repository.
    workers: 4,
    // Playwright recycles the worker after every failed test, and the worker
    // fixture spawns its servers again (about 10 s in CI). Without a bail-out
    // a broken suite pays that cost once per test *per retry*, which reads as
    // a hung job rather than a failing one. In CI the limit applies per shard.
    //
    // Three rather than one now that the suite is green: one tells you a test
    // broke, three tell you whether it is that test or the whole application,
    // and that is the question you actually have when the run goes red. Not
    // more, because the cost is bounded by this number — three failures, each
    // retried twice, already means nine respawns. Only tests
    // that fail every attempt count here, so flakes do not consume the budget.
    maxFailures: isCI ? 3 : undefined,
    // 'github' alone only surfaces errors in the final summary, so a run that
    // never reaches the end prints nothing usable; 'list' streams progress.
    reporter: isCI ? [['list'], ['github']] : 'list',
    use: {
        trace: 'on-first-retry',
        // The users' time zone, on every machine: without it the browser takes
        // the host's, Paris on a laptop and UTC in the CI container, and a
        // display bug of the day boundary or of a clock change passes in CI.
        timezoneId: 'Europe/Paris',
        // The app skips view transitions under reduced motion; disabling them in
        // tests removes navigation animation jank that made header actions
        // (Edit/Delete) intermittently "not stable" under parallel load.
        contextOptions: {
            reducedMotion: 'reduce',
        },
    },
    projects: [
        {
            name: 'chromium',
            use: { ...devices['Desktop Chrome'] },
        },
    ],
});

import type { Page } from '@playwright/test';
import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';
import { getFanfareSlug } from '../helpers/db';

const { Given, When, Then } = createBdd(test);

const fanfareSlug = getFanfareSlug();

/** The entry module of each held page, released by "the app's code arrives". */
const held = new WeakMap<Page, () => void>();

/** The requests each page sent to the server, by path. */
const sent = new WeakMap<Page, Map<string, number>>();

Given("the app's code is slow to arrive", async ({ page }) => {
    // Counted from now: the first requests leave before the code arrives.
    const counts = new Map<string, number>();
    sent.set(page, counts);
    page.on('request', (request) => {
        const { pathname } = new URL(request.url());
        counts.set(pathname, (counts.get(pathname) ?? 0) + 1);
    });
    let release!: () => void;
    const arrived = new Promise<void>((resolve) => {
        release = resolve;
    });
    held.set(page, release);
    // The module that starts the app: nothing draws before it runs.
    await page.route('**/_app/immutable/entry/app.*.js', async (route) => {
        await arrived;
        await route.continue();
    });
});

Given("the app's code cannot arrive", async ({ page }) => {
    await page.route('**/_app/immutable/entry/app.*.js', (route) =>
        route.abort('internetdisconnected'),
    );
});

When('I open the sheet music page', async ({ page }) => {
    // Not the load event: the page preloads the module held back.
    await page.goto(`/fanfare/${fanfareSlug}/partitions`, {
        waitUntil: 'domcontentloaded',
    });
});

Then('I see the loading screen', async ({ page }) => {
    await expect(page.locator('#boot')).toBeVisible();
});

When("the app's code arrives", async ({ page }) => {
    held.get(page)?.();
});

Then('the loading screen is gone', async ({ page }) => {
    await expect(page.locator('#boot')).toHaveCount(0);
});

Then('the app has asked for the session', async ({ page }) => {
    await expect
        .poll(() => sent.get(page)?.get('/api/auth/me') ?? 0)
        .toBeGreaterThan(0);
});

Then(
    'the app asked for the session and its settings once each',
    async ({ page }) => {
        // The requests the app sends itself take the answers asked for early.
        // The subject is the requests themselves: wait until none is left,
        // so that a second one sent a moment later is counted.
        await page.waitForLoadState('networkidle');
        const counts = sent.get(page);
        expect(counts?.get('/api/auth/me')).toBe(1);
        expect(counts?.get('/api/config')).toBe(1);
    },
);

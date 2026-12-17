import type { Page } from '@playwright/test';
import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';
import { getFanfareSlug } from '../helpers/db';

const { Given, When, Then } = createBdd(test);

const fanfareSlug = getFanfareSlug();

/** The entry module of each held page, released by "the app's code arrives". */
const held = new WeakMap<Page, () => void>();

Given("the app's code is slow to arrive", async ({ page }) => {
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

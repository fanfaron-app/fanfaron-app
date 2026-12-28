import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';
import { getFanfareSlug } from '../helpers/db';

const { Given, When, Then } = createBdd(test);

const fanfareSlug = getFanfareSlug();
const EXPORTS_PAGE = `/fanfare/${fanfareSlug}/settings/exports`;
const EXPORT_API = `/api/fanfare/${fanfareSlug}/export`;

// Worker-scoped like the other step modules: scenarios run sequentially, so
// the export of the current scenario is the only one in flight.
let requested: { status: number; body: Record<string, unknown> } | null = null;
let archive: Buffer | null = null;

/** Ask for the export from the exports page, and keep the server's answer. */
async function askForTheExport(page: import('@playwright/test').Page) {
    await page.goto(EXPORTS_PAGE);
    const [response] = await Promise.all([
        page.waitForResponse(
            (r) =>
                r.url().endsWith(EXPORT_API) && r.request().method() === 'POST',
        ),
        page.getByRole('button', { name: 'Export the band' }).click(),
    ]);
    requested = { status: response.status(), body: await response.json() };
}

When('I ask for the export of the band', async ({ page }) => {
    await askForTheExport(page);
});

Given('I asked for the export of the band', async ({ page }) => {
    await askForTheExport(page);
});

// The server's answer rather than the page: the worker can finish the archive
// before the page is read, and the page would already offer the download.
Then('the export of the band is being prepared', async () => {
    expect(requested?.status).toBe(202);
    expect(requested?.body.status).toBe('preparing');
});

When('the export is ready', async ({ page }) => {
    // The page asks again every 5 seconds while the archive is prepared. Its
    // clock is the test's: move it on rather than wait for it.
    const link = page.getByRole('link', { name: 'Download the archive' });
    await expect(async () => {
        await page.clock.fastForward(5_000);
        await expect(link).toBeVisible({ timeout: 1_000 });
    }).toPass({ timeout: 30_000 });
});

Then('the exports page offers to download it', async ({ page }) => {
    const link = page.getByRole('link', { name: 'Download the archive' });
    const href = await link.getAttribute('href');
    expect(href).toMatch(/\.zip$/);
    const response = await page.request.get(href ?? '');
    expect(response.ok()).toBe(true);
    archive = await response.body();
});

/** Whether the archive holds an entry: a ZIP keeps each name in plain bytes. */
function holds(name: string): boolean {
    return archive?.includes(Buffer.from(name)) ?? false;
}

Then(
    'the archive holds {string}, {string} and {string}',
    async ({}, first: string, second: string, third: string) => {
        expect(archive?.subarray(0, 2).toString()).toBe('PK');
        for (const name of [first, second, third]) {
            expect(holds(name), name).toBe(true);
        }
    },
);

Then('the archive holds the sheet music files', async () => {
    const names = archive?.toString('latin1') ?? '';
    expect(names).toMatch(/pieces\/[^\n]+\.pdf/);
});

When("I navigate to the band's exports page", async ({ page }) => {
    await page.goto(EXPORTS_PAGE);
});

Then('I do not see the band export', async ({ page }) => {
    // A member is sent back to the settings hub.
    await expect(page).toHaveURL(
        new RegExp(`/fanfare/${fanfareSlug}/settings$`),
    );
    await expect(
        page.getByRole('heading', { name: "All the band's data" }),
    ).toHaveCount(0);
});

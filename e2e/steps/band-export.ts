import { createBdd } from 'playwright-bdd';
import { expect, stored, test } from '../fixtures';
import { getFanfareSlug } from '../helpers/db';

const { Given, When, Then } = createBdd(test);

const fanfareSlug = getFanfareSlug();
const EXPORTS_PAGE = `/fanfare/${fanfareSlug}/settings/exports`;
const EXPORT_API = `/api/fanfare/${fanfareSlug}/export`;

declare module '../fixtures' {
    interface ScenarioState {
        /** The band's archive, as downloaded. */
        archive?: Buffer;
    }
}

const DOWNLOADED = 'the exports page offers to download it';

Given('I asked for the export of the band', async ({ page }) => {
    await page.goto(EXPORTS_PAGE);
    await Promise.all([
        page.waitForResponse(
            (r) =>
                r.url().endsWith(EXPORT_API) && r.request().method() === 'POST',
        ),
        page.getByRole('button', { name: 'Export the band' }).click(),
    ]);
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

Then(DOWNLOADED, async ({ page, ctx }) => {
    const link = page.getByRole('link', { name: 'Download the archive' });
    const href = await link.getAttribute('href');
    expect(href).toMatch(/\.zip$/);
    const response = await page.request.get(href ?? '');
    expect(response.ok()).toBe(true);
    ctx.archive = await response.body();
});

/** Whether the archive holds an entry: a ZIP keeps each name in plain bytes. */
function holds(archive: Buffer, name: string): boolean {
    return archive.includes(Buffer.from(name));
}

Then(
    'the archive holds {string}, {string} and {string}',
    async ({ ctx }, first: string, second: string, third: string) => {
        const archive = stored(ctx.archive, DOWNLOADED);
        expect(archive.subarray(0, 2).toString()).toBe('PK');
        for (const name of [first, second, third]) {
            expect(holds(archive, name), name).toBe(true);
        }
    },
);

Then('the archive holds the sheet music files', async ({ ctx }) => {
    const names = stored(ctx.archive, DOWNLOADED).toString('latin1');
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

import type { Locator, Page } from '@playwright/test';
import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';
import { getFanfareName, getFanfareSlug } from '../helpers/db';
import { PNG } from '../helpers/files';
import { imageFacts, opaquePng } from '../helpers/images';
import { escapeRegExp } from '../helpers/picker';

const { Given, When, Then } = createBdd(test);

// The danger zone asks for the band's current name, so a literal in the spec
// would tie the scenario to whatever an earlier one last renamed the band to —
// which is exactly what stopped these two from running on their own.
When(
    'I confirm the deletion by typing the band name',
    async ({ page, workerServers }) => {
        const slug = getFanfareSlug();
        await page
            .getByPlaceholder('Band name')
            .fill(getFanfareName(workerServers.dbPath, slug));
    },
);

When(
    'I open the {word} settings page',
    async ({ page, workerServers }, section: string) => {
        const slug = getFanfareSlug();
        await page.goto(
            `${workerServers.baseURL}/fanfare/${slug}/settings/${section}`,
        );
    },
);

Then(
    'I see the {string} entry in the {string} section',
    async ({ page }, entry: string, section: string) => {
        const group = page
            .getByRole('navigation')
            .getByRole('heading', { name: section, exact: true })
            .locator('..');
        await expect(group.getByRole('link', { name: entry })).toBeVisible();
    },
);

When('I upload a test logo', async ({ page }) => {
    await page.locator('input[type="file"]').setInputFiles({
        name: 'test-logo.png',
        mimeType: 'image/png',
        buffer: PNG,
    });
});

When(
    'I upload a test logo of {int} by {int} pixels',
    async ({ page }, width: number, height: number) => {
        await page.locator('input[type="file"]').setInputFiles({
            name: 'test-logo.png',
            mimeType: 'image/png',
            buffer: await opaquePng(page, width, height),
        });
    },
);

/** The band's logo on the identity page. */
function bandLogo(page: Page) {
    return page.getByAltText(/ logo$/i).first();
}

Then(
    'the fanfare logo is {int} by {int} pixels',
    async ({ page }, width: number, height: number) => {
        await expect(bandLogo(page)).toBeVisible();
        await expect
            .poll(async () => {
                const facts = await imageFacts(bandLogo(page));
                return [facts.width, facts.height];
            })
            .toEqual([width, height]);
    },
);

Then(
    'the fanfare logo shows the whole picture, with transparent bands above and below',
    async ({ page }) => {
        // A 400 by 100 picture, whole in a 400 pixel square: opaque across
        // the middle, from edge to edge, and clear above and below it.
        const { alpha } = await imageFacts(bandLogo(page), [
            [200, 20],
            [200, 380],
            [4, 200],
            [396, 200],
            [200, 200],
        ]);
        const [top, bottom, left, right, middle] = alpha;
        expect([top, bottom]).toEqual([0, 0]);
        for (const opaque of [left, right, middle]) {
            expect(opaque).toBeGreaterThan(245);
        }
    },
);

Then('I see the fanfare logo', async ({ page }) => {
    await expect(bandLogo(page)).toBeVisible();
});

Then('I do not see the fanfare logo', async ({ page }) => {
    // The form comes with the band, and so does its logo.
    await expect(page.getByLabel('Name', { exact: true })).toBeVisible();
    await expect(page.getByAltText(/ logo$/i)).toHaveCount(0);
});

Given('I navigate to the settings menu', async ({ page }) => {
    await page.goto('/settings');
});

Given('I navigate to my data page', async ({ page }) => {
    await page.goto('/settings/data');
});

Given('I navigate to the sign-in settings', async ({ page }) => {
    await page.goto('/settings/contact');
});

When('I open the {word} line', async ({ page }, kind: string) => {
    // The line of the page, not the one of the menu beside it, which also
    // starts with "Email". A missing identity reads "Add email" or "Add phone".
    const label = kind === 'phone' ? 'Phone' : 'Email';
    await page
        .getByRole('navigation', { name: 'Email and phone' })
        .getByRole('link', { name: new RegExp(`^(${label}|Add ${kind})`) })
        .click();
});

/** The line of the band in the settings menu, by the band's current name. */
function bandLine(page: Page, dbPath: string): Locator {
    return page
        .getByRole('navigation', { name: 'Settings' })
        .getByRole('link', {
            name: new RegExp(
                `^${escapeRegExp(getFanfareName(dbPath, getFanfareSlug()))}( |$)`,
            ),
        });
}

When('I open my band in the settings menu', async ({ page, workerServers }) => {
    await bandLine(page, workerServers.dbPath).click();
});

Then(
    'my band is marked {string} in the settings menu',
    async ({ page, workerServers }, mark: string) => {
        await expect(bandLine(page, workerServers.dbPath)).toContainText(mark);
    },
);

When('I open the old address {string}', async ({ page }, path: string) => {
    await page.goto(path);
});

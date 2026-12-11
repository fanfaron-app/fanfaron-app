import type { Locator, Page } from '@playwright/test';
import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';
import { getBandSlugs, seedExpenseClaims, setBoard } from '../helpers/db';

const { Given, When, Then } = createBdd(test);

const BOARD_EMAIL = 'existing@example.com';
/** The name of that account, which the seed gives every band's roster. */
const OWN_NAME = 'Existing User';

/** Directory rows of one tab, which carry their band as a "· <band>" suffix. */
function directoryRows(page: Page, tab: 'by-musician' | 'by-event'): Locator {
    return page.locator(`a[href*="/expenses/${tab}/"]`);
}

Given(
    'there are pending expense claims in both bands',
    async ({ workerServers }) => {
        const { a, b } = getBandSlugs(workerServers.dbPath);
        seedExpenseClaims(workerServers.dbPath, a);
        seedExpenseClaims(workerServers.dbPath, b);
    },
);

// The seed makes the board user a plain member of band B, which the scenarios
// on my own row in band B rely on; promoting them is therefore opt-in.
Given('I sit on the board of both bands', async ({ workerServers }) => {
    const { a, b } = getBandSlugs(workerServers.dbPath);
    setBoard(workerServers.dbPath, BOARD_EMAIL, a, true);
    setBoard(workerServers.dbPath, BOARD_EMAIL, b, true);
});

Given('I navigate to the all-bands expenses page', async ({ page }) => {
    await page.goto('/fanfare/all/expenses');
});

Then('I see the {string} tab', async ({ page }, name: string) => {
    await expect(
        page
            .getByRole('navigation', { name: 'Expenses' })
            .getByRole('link', { name, exact: true }),
    ).toBeVisible();
});

Then('I see a musician row from {string}', async ({ page }, band: string) => {
    await expect(
        directoryRows(page, 'by-musician')
            .filter({ hasText: `· ${band}` })
            .first(),
    ).toBeVisible();
});

// In a band where I am a plain member, the directory lists me and nobody else.
Then(
    'the only musician row from {string} is mine',
    async ({ page }, band: string) => {
        const rows = directoryRows(page, 'by-musician').filter({
            hasText: `· ${band}`,
        });
        await expect(rows).toHaveCount(1);
        await expect(rows).toContainText(OWN_NAME);
    },
);

When('I open my musician row from {string}', async ({ page }, band: string) => {
    await directoryRows(page, 'by-musician')
        .filter({ hasText: `· ${band}` })
        .filter({ hasText: OWN_NAME })
        .click();
    await expect(page).toHaveURL(/\/expenses\/by-musician\/[0-9a-f-]+/);
});

// Read only: nothing on the page settles a claim.
Then('I cannot settle the claims', async ({ page }) => {
    await expect(
        page.getByRole('button', {
            name: /^(Reimburse |Close without reimbursement)/,
        }),
    ).toHaveCount(0);
});

Then('I see an event row from {string}', async ({ page }, band: string) => {
    await expect(
        directoryRows(page, 'by-event')
            .filter({ hasText: `· ${band}` })
            .first(),
    ).toBeVisible();
});

When('I follow the back link', async ({ page }) => {
    await page
        .getByRole('link', { name: 'Back' })
        .filter({ visible: true })
        .first()
        .click();
});

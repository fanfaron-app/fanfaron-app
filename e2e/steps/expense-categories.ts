import type { Locator, Page } from '@playwright/test';
import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';
import {
    getFanfareSlug,
    seedCategoryClaim,
    seedExpenseCategory,
    setUserLocale,
} from '../helpers/db';
import { openSheet } from '../helpers/picker';

const { Given, When, Then } = createBdd(test);

const fanfareSlug = getFanfareSlug();

// The list of categories, as opposed to a category's own page.
const LIST_URL = /\/settings\/expense-categories$/;

/** A share as the spec writes it, "50%", as a whole percentage. */
function percent(text: string): number {
    if (!/^\d+%$/.test(text)) throw new Error(`Not a whole share: ${text}`);
    return Number.parseInt(text, 10);
}

const LOCALES: Record<string, string> = { English: 'en', French: 'fr' };

// The server names a new band's categories in its creator's language. The
// seeded board user has none until the app sends the browser's, which it does
// without waiting: setting it here keeps that out of the race.
Given('my language is {word}', async ({ workerServers }, language: string) => {
    setUserLocale(
        workerServers.dbPath,
        'existing@example.com',
        LOCALES[language],
    );
});

/** An amount as the spec writes it, "25.00", in cents. */
function cents(text: string): number {
    return Math.round(Number.parseFloat(text) * 100);
}

Given(
    'the band has the category {string} at {string}',
    async ({ workerServers }, name: string, rate: string) => {
        seedExpenseCategory(
            workerServers.dbPath,
            fanfareSlug,
            name,
            percent(rate),
        );
    },
);

// The claim is the board user's: the board both reads it from the musician's
// claims and settles it.
Given(
    'there is a pending claim {string} of {string} in the category {string} at {string}',
    async (
        { workerServers },
        details: string,
        amount: string,
        category: string,
        rate: string,
    ) => {
        seedCategoryClaim(workerServers.dbPath, fanfareSlug, {
            details,
            amount: cents(amount),
            category,
            rate: percent(rate),
        });
    },
);

/** The row of a category in the list, by its whole name. */
function categoryRow(page: Page, name: string): Locator {
    return page
        .getByRole('listitem')
        .filter({ has: page.getByText(name, { exact: true }) });
}

/** Open a category's own page from the list. */
async function openCategory(page: Page, name: string): Promise<void> {
    await categoryRow(page, name).getByRole('link').click();
    await expect(page).toHaveURL(/\/expense-categories\/[0-9a-f-]+\/edit$/);
    // The form fills in once the list is read: typing earlier would be undone.
    await expect(page.getByLabel('Name', { exact: true })).toHaveValue(name);
}

When('I open the category {string}', async ({ page }, name: string) => {
    await openCategory(page, name);
});

When(
    'I add the category {string} at {string}',
    async ({ page }, name: string, rate: string) => {
        // Both the header and the floating button add one; only one shows at
        // a time.
        await page
            .getByRole('link', { name: 'New category', exact: true })
            .filter({ visible: true })
            .first()
            .click();
        await page.getByLabel('Name', { exact: true }).fill(name);
        await page.getByLabel('Share reimbursed').fill(String(percent(rate)));
        await page.getByRole('button', { name: 'Add', exact: true }).click();
        await expect(page).toHaveURL(LIST_URL);
    },
);

When(
    'I change the share of the category {string} to {string}',
    async ({ page }, name: string, rate: string) => {
        await openCategory(page, name);
        await page.getByLabel('Share reimbursed').fill(String(percent(rate)));
        await page.getByRole('button', { name: 'Save', exact: true }).click();
        await expect(page).toHaveURL(LIST_URL);
    },
);

When('I remove the category {string}', async ({ page }, name: string) => {
    await openCategory(page, name);
    await page
        .getByRole('button', { name: 'Delete the category', exact: true })
        .click();
    const dialog = page.getByRole('alertdialog');
    await expect(dialog).toBeVisible();
    await dialog.locator('footer button').last().click();
    await expect(page).toHaveURL(LIST_URL);
    await expect(categoryRow(page, name)).toHaveCount(0);
});

When('I pick the category {string}', async ({ page }, name: string) => {
    // The trigger reads as "Category <chosen one>".
    await page.getByRole('button', { name: /^Category/ }).click();
    await openSheet(page)
        .getByRole('button')
        .filter({ has: page.getByText(name, { exact: true }) })
        .click();
});

Then(
    'I see the category {string} at {string}',
    async ({ page }, name: string, rate: string) => {
        await expect(
            categoryRow(page, name).getByText(rate, { exact: true }),
        ).toBeVisible();
    },
);

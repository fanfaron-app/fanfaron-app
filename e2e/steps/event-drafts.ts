import type { Page } from '@playwright/test';
import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';
import {
    eventIdByName,
    getFanfareSlug,
    markEventDraft,
    newEvent,
} from '../helpers/db';
import { closeFilters, openFilters, statusRow } from './events';

const { Given, When, Then } = createBdd(test);

const fanfareSlug = getFanfareSlug();

/** Create a draft far ahead, as the board does. */
function createDraft(
    dbPath: string,
    name: string,
    status: 'PENDING' | 'CONFIRMED',
): void {
    const id = newEvent(dbPath, fanfareSlug, name, '2099-08-15T20:00:00Z');
    markEventDraft(dbPath, id, status);
}

/** The choice of my answer, on the event's page. */
function myAnswer(page: Page) {
    return page
        .getByRole('radiogroup', { name: 'My participation' })
        .filter({ visible: true });
}

Given('there is a draft {string}', async ({ workerServers }, name: string) => {
    createDraft(workerServers.dbPath, name, 'PENDING');
});

Given(
    'there is a confirmed draft {string}',
    async ({ workerServers }, name: string) => {
        createDraft(workerServers.dbPath, name, 'CONFIRMED');
    },
);

Then('the filters do not offer the drafts', async ({ page }) => {
    await openFilters(page);
    const sheet = page.getByRole('dialog', { name: 'Filters' });
    await expect(
        sheet.getByRole('checkbox', { name: 'Cancelled' }),
    ).toBeVisible();
    await expect(sheet.getByRole('checkbox', { name: 'Draft' })).toHaveCount(0);
});

When('I hide the drafts', async ({ page }) => {
    await openFilters(page);
    await page
        .getByRole('dialog', { name: 'Filters' })
        .getByRole('checkbox', { name: 'Draft' })
        .uncheck();
    await closeFilters(page);
});

// The status row shows first: once it does, the event has loaded, and a
// missing button is missing and not late.
Then('I cannot answer or share the event', async ({ page }) => {
    await expect(statusRow(page)).toBeVisible();
    await expect(myAnswer(page)).toHaveCount(0);
    await expect(
        page
            .getByRole('button', { name: 'Share', exact: true })
            .filter({ visible: true }),
    ).toHaveCount(0);
});

Then('I can answer the event', async ({ page }) => {
    await expect(myAnswer(page)).toBeVisible();
});

When('I publish the event', async ({ page }) => {
    await statusRow(page)
        .and(page.getByRole('button', { name: /Publish the event/ }))
        .click();
});

Then('I am told that the musicians will be notified', async ({ page }) => {
    await expect(page.getByRole('alertdialog')).toContainText(
        'The musicians will see it and be notified.',
    );
});

When(
    'I open the edit page of the event {string}',
    async ({ page, workerServers }, name: string) => {
        const id = eventIdByName(workerServers.dbPath, fanfareSlug, name);
        await page.goto(`/fanfare/${fanfareSlug}/events/${id}/edit`);
    },
);

Then(
    'the statuses offered are {string} and {string}',
    async ({ page }, first: string, second: string) => {
        const offered = page.locator('button[aria-pressed]').filter({
            hasText: /^\s*(To confirm|Confirmed|Cancelled)\s*$/,
            visible: true,
        });
        await expect(offered).toHaveText([first, second]);
    },
);

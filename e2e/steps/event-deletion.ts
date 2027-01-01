import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';
import { testNow } from '../helpers/clock';
import {
    createEventGroup,
    eventIdByName,
    getFanfareSlug,
    markEventDeleted,
    seedClaimOnEvent,
} from '../helpers/db';
import { closeFilters, openFilters, statusRow } from './events';

const { Given, When, Then } = createBdd(test);

const fanfareSlug = getFanfareSlug();

// The suite's clock always starts on that day: the step only says so, and
// fails if the clock ever moves.
Given('today is March {int}', async ({ ctx: _ctx }, day: number) => {
    const now = testNow();
    expect([now.getUTCMonth(), now.getUTCDate()]).toEqual([2, day]);
});

Given(
    'the board deleted the event {string}',
    async ({ workerServers }, name: string) => {
        const { dbPath } = workerServers;
        markEventDeleted(dbPath, eventIdByName(dbPath, fanfareSlug, name));
    },
);

Given(
    'the event {string} has a claim {string}',
    async ({ workerServers }, name: string, details: string) => {
        const { dbPath } = workerServers;
        seedClaimOnEvent(
            dbPath,
            fanfareSlug,
            'member@example.com',
            eventIdByName(dbPath, fanfareSlug, name),
            details,
        );
    },
);

Given(
    'the event {string} is the only one of the group {string}',
    async ({ workerServers }, name: string, group: string) => {
        const { dbPath } = workerServers;
        createEventGroup(dbPath, fanfareSlug, group, [
            eventIdByName(dbPath, fanfareSlug, name),
        ]);
    },
);

When(
    'I start deleting the event {string}',
    async ({ page, workerServers }, name: string) => {
        const id = eventIdByName(workerServers.dbPath, fanfareSlug, name);
        await page.goto(`/fanfare/${fanfareSlug}/events/${id}/edit`);
        await page
            .getByRole('button', { name: 'Delete event' })
            .filter({ visible: true })
            .click();
    },
);

Then(
    'I am told that the board can restore it until {string}',
    async ({ page }, day: string) => {
        await expect(page.getByRole('alertdialog')).toContainText(
            `The board can restore it until ${day}.`,
        );
    },
);

Then('the filters do not offer the deleted events', async ({ page }) => {
    await openFilters(page);
    const sheet = page.getByRole('dialog', { name: 'Filters' });
    await expect(
        sheet.getByRole('checkbox', { name: 'Cancelled' }),
    ).toBeVisible();
    await expect(sheet.getByRole('checkbox', { name: 'Deleted' })).toHaveCount(
        0,
    );
});

When('I show the deleted events too', async ({ page }) => {
    await openFilters(page);
    await page
        .getByRole('dialog', { name: 'Filters' })
        .getByRole('checkbox', { name: 'Deleted' })
        .check();
    await closeFilters(page);
});

Then(
    'the row of {string} asks for no answer',
    async ({ page }, name: string) => {
        const row = page
            .locator('li[data-agenda-row]')
            .filter({ hasText: name, visible: true });
        await expect(row).toHaveCount(1);
        await expect(row.getByRole('button')).toHaveCount(0);
    },
);

// The status row shows first: once it does, the event has loaded, and a
// missing button is missing and not late.
Then('I cannot answer, edit or share the event', async ({ page }) => {
    await expect(statusRow(page)).toBeVisible();
    for (const part of [
        page.getByRole('radiogroup', { name: 'My participation' }),
        page.getByRole('link', { name: 'Edit', exact: true }),
        page.getByRole('button', { name: 'Share', exact: true }),
        page.getByRole('button', { name: /Add to (my )?calendar/ }),
    ])
        await expect(part.filter({ visible: true })).toHaveCount(0);
});

When('I restore the event', async ({ page }) => {
    await statusRow(page)
        .and(page.getByRole('button', { name: /Restore the event/ }))
        .click();
});

Then('my answer to the event is {string}', async ({ page }, label: string) => {
    await expect(
        page
            .getByRole('radiogroup', { name: 'My participation' })
            .filter({ visible: true })
            .getByRole('radio', { name: label }),
    ).toBeChecked();
});

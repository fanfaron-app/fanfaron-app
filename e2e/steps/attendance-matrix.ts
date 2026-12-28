import type { Locator, Page } from '@playwright/test';
import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';
import { testNow } from '../helpers/clock';
import { createEvent, getFanfareSlug, setEventStatus } from '../helpers/db';

const { Given, When, Then } = createBdd(test);

const fanfareSlug = getFanfareSlug();

Given('there are upcoming events in the fanfare', async ({ workerServers }) => {
    const future1 = testNow();
    future1.setMonth(future1.getMonth() + 1);
    createEvent(
        workerServers.dbPath,
        fanfareSlug,
        'Matrix Test Event 1',
        future1.toISOString(),
    );
    const future2 = testNow();
    future2.setMonth(future2.getMonth() + 2);
    createEvent(
        workerServers.dbPath,
        fanfareSlug,
        'Matrix Test Event 2',
        future2.toISOString(),
    );
});

Then(
    'I see the attendance matrix with events and musicians',
    async ({ page }) => {
        const grid = page.getByRole('grid');
        await expect(grid).toBeVisible({ timeout: 10_000 });
        await expect(grid.getByRole('gridcell').first()).toBeVisible();
    },
);

let lastTappedCell: Locator;

When('I tap a matrix cell for another musician', async ({ page }) => {
    const grid = page.getByRole('grid');
    await expect(grid).toBeVisible({ timeout: 10_000 });
    await expect(grid.getByRole('gridcell').first()).toBeVisible();
    const cells = grid.getByRole('gridcell');
    const count = await cells.count();
    for (let i = 0; i < count; i++) {
        const cell = cells.nth(i);
        const label = await cell.getAttribute('aria-label');
        const readonly = await cell.getAttribute('aria-readonly');
        if (
            label &&
            !label.startsWith('Existing User') &&
            readonly !== 'true'
        ) {
            lastTappedCell = cell;
            await cell.click();
            return;
        }
    }
    throw new Error('No editable cell found for another musician');
});

Then(
    'the cell cycles through Present, Maybe, Absent, No response',
    async () => {
        const dot = lastTappedCell.locator('.matrix-dot > span');
        // After first tap: PRESENT
        await expect(dot).toHaveClass(/bg-success-500/);
        // Tap → MAYBE
        await lastTappedCell.click();
        await expect(dot).toHaveClass(/bg-warning-500/);
        // Tap → ABSENT
        await lastTappedCell.click();
        await expect(dot).toHaveClass(/bg-error-500/);
        // Tap → NOT_ANSWERED
        await lastTappedCell.click();
        await expect(dot).toHaveClass(/border-2/);
        await expect(dot).not.toHaveClass(/bg-success-500/);
    },
);

When('I tap my own matrix cell', async ({ page }) => {
    // An event made for the test: the answer starts from none.
    lastTappedCell = eventCells(page, 'Matrix Test Event 1').and(
        page.locator('[aria-label^="Existing User"]'),
    );
    await expect(lastTappedCell).toBeVisible({ timeout: 10_000 });
    await lastTappedCell.click();
});

Then(
    'the cell cycles through Present, Maybe, Absent, then Present again',
    async () => {
        const dot = lastTappedCell.locator('.matrix-dot > span');
        await expect(dot).toHaveClass(/bg-success-500/);
        await lastTappedCell.click();
        await expect(dot).toHaveClass(/bg-warning-500/);
        await lastTappedCell.click();
        await expect(dot).toHaveClass(/bg-error-500/);
        await lastTappedCell.click();
        await expect(dot).toHaveClass(/bg-success-500/);
    },
);

/** The member's own name, as the cells of their column start. */
const MEMBER_NAME = 'Regular Member';

Then('I can edit cells in my own column', async ({ page }) => {
    const grid = page.getByRole('grid');
    const own = grid.locator(
        `[role="gridcell"][aria-label^="${MEMBER_NAME},"]`,
    );
    await expect(own.first()).toBeVisible({ timeout: 10_000 });
    await expect(own.and(grid.locator('[aria-readonly="true"]'))).toHaveCount(
        0,
    );
    await expect(own.and(grid.locator('[tabindex="0"]'))).toHaveCount(
        await own.count(),
    );
});

// The other columns are there, and none of their cells takes a tap.
Then("I cannot edit cells in other musicians' columns", async ({ page }) => {
    const grid = page.getByRole('grid');
    const others = grid.locator(
        `[role="gridcell"]:not([aria-label^="${MEMBER_NAME},"])`,
    );
    await expect(others.first()).toBeVisible();
    await expect(others.and(grid.locator('[tabindex="0"]'))).toHaveCount(0);
    await expect(
        others.and(grid.locator(':not([aria-readonly="true"])')),
    ).toHaveCount(0);
});

Then('I see the events list', async ({ page }) => {
    await expect(page.getByRole('list').first()).toBeVisible({
        timeout: 10_000,
    });
});

Given(
    'there is a cancelled event {string} in the fanfare',
    async ({ workerServers }, name: string) => {
        const start = testNow();
        start.setMonth(start.getMonth() + 1);
        const eventId = createEvent(
            workerServers.dbPath,
            fanfareSlug,
            name,
            start.toISOString(),
        );
        setEventStatus(workerServers.dbPath, eventId, 'CANCELLED');
    },
);

// The default filters leave the cancelled events out.
/** Show or hide the cancelled events, from the filters sheet. Hiding them
 *  waits for the address to drop them too: it is written once the sheet has
 *  closed, and a page that read the old address back would keep them. */
async function showCancelled(page: Page, shown: boolean) {
    const sheet = page.getByRole('dialog', { name: 'Filters' });
    await page.getByRole('button', { name: /^Filters/ }).click();
    await expect(sheet).toBeVisible();
    await sheet.getByRole('checkbox', { name: 'Cancelled' }).setChecked(shown);
    await page.keyboard.press('Escape');
    await expect(sheet).toBeHidden();
    if (!shown) await expect(page).not.toHaveURL(/CANCELLED/);
}

When('I show the cancelled events too', async ({ page }) => {
    await showCancelled(page, true);
});

When('I hide the cancelled events again', async ({ page }) => {
    await showCancelled(page, false);
});

/** The cells of an event's row, found by the event name in their label. */
function eventCells(page: Page, name: string) {
    return page
        .getByRole('grid')
        .locator(`[role="gridcell"][aria-label*=", ${name}"]`);
}

When(
    'I tap the cell of another musician for {string}',
    async ({ page }, name: string) => {
        const cells = eventCells(page, name);
        await expect(cells.first()).toBeVisible({ timeout: 10_000 });
        const count = await cells.count();
        for (let i = 0; i < count; i++) {
            const cell = cells.nth(i);
            const label = (await cell.getAttribute('aria-label')) ?? '';
            if (label.startsWith('Existing User')) continue;
            lastTappedCell = cell;
            await cell.click();
            return;
        }
        throw new Error(`No cell of another musician for ${name}`);
    },
);

Then('that cell shows Present', async () => {
    await expect(lastTappedCell.locator('.matrix-dot > span')).toHaveClass(
        /bg-success-500/,
    );
});

Then('that cell still has no answer', async () => {
    const dot = lastTappedCell.locator('.matrix-dot > span');
    await expect(dot).toHaveClass(/border-2/);
    await expect(dot).not.toHaveClass(/bg-(success|warning|error)-500/);
});

Then('no cell of {string} can be edited', async ({ page }, name: string) => {
    const cells = eventCells(page, name);
    await expect(cells.first()).toBeVisible({ timeout: 10_000 });
    await expect(
        cells.and(page.locator(':not([aria-readonly="true"])')),
    ).toHaveCount(0);
});

Then('the table has no row for {string}', async ({ page }, name: string) => {
    await expect(
        page.getByRole('grid').locator('[role="gridcell"]').first(),
    ).toBeVisible({ timeout: 10_000 });
    await expect(eventCells(page, name)).toHaveCount(0);
});

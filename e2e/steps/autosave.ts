import type { Locator, Page, Response } from '@playwright/test';
import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';

const { Given, When, Then } = createBdd(test);

/** The event the edit page saves to, without its sub-resources. */
const EVENT_URL = /\/api\/fanfare\/[^/]+\/events\/[^/?]+$/;

/** The answer to the last save each page sent, or null if none came. */
const lastSave = new WeakMap<Page, Promise<Response | null>>();

/** Start waiting for the answer to the save the next act sends. A field
 *  the form refuses sends none: nothing waits on it then. */
function expectSave(page: Page): void {
    lastSave.set(
        page,
        page
            .waitForResponse(
                (response) => response.request().method() === 'PATCH',
            )
            .catch(() => null),
    );
}

When('I leave the field', async ({ page }) => {
    expectSave(page);
    await page.evaluate(() => (document.activeElement as HTMLElement)?.blur());
});

// A save that goes through shows nothing. Wait for the server's answer, not
// for a busy form: the form is not busy yet before the save starts, and a
// reload then would cancel it.
Then('the edit is saved', async ({ page }) => {
    const response = await lastSave.get(page);
    expect(response?.ok()).toBe(true);
    await expect(page.locator('form[aria-busy="true"]')).toHaveCount(0);
    await expect(page.getByText(/^Not saved/)).toHaveCount(0);
});

Then('I am told the edit is not saved', async ({ page }) => {
    await expect(page.getByRole('alert').getByText('Not saved')).toBeVisible();
});

When('I retry the save', async ({ page }) => {
    expectSave(page);
    await page.getByRole('button', { name: 'Retry', exact: true }).click();
});

/** The row of the part written for this desk alone, in the edit page's list:
 *  its first line is the desk's name and nothing else. */
function partRow(page: Page, instrument: string): Locator {
    return page
        .getByRole('list', { name: 'Parts', exact: true })
        .getByRole('button')
        .filter({ has: page.getByText(instrument, { exact: true }) });
}

When('I take {string} off its part', async ({ page }, instrument: string) => {
    // The desks of a part are changed in its sheet.
    await partRow(page, instrument).click();
    const sheet = page.getByRole('dialog');
    const chip = sheet.getByRole('button', {
        name: instrument,
        exact: true,
        pressed: true,
    });
    await chip.click();
    await expect(chip).toHaveCount(0);
    await page.keyboard.press('Escape');
    await expect(sheet).toHaveCount(0);
});

Then('a part is still for {string}', async ({ page }, instrument: string) => {
    await expect(partRow(page, instrument)).toHaveCount(1);
});

// The back gesture of a phone: the browser's back, which leaves the field
// focused. Clicking a link would blur it first and save it on its own.
When('I go back without leaving the field', async ({ page }) => {
    await page.goBack();
});

Then('the edit fields are read-only', async ({ page }) => {
    await expect(page.getByLabel('Name', { exact: true })).toBeDisabled();
    await expect(
        page.getByText('Offline: changes cannot be made'),
    ).toBeVisible();
});

Given('the server refuses to save edits', async ({ page }) => {
    await page.route(EVENT_URL, (route) =>
        route.request().method() === 'PATCH'
            ? route.fulfill({ status: 500, body: '{}' })
            : route.fallback(),
    );
});

When('the server accepts edits again', async ({ page }) => {
    await page.unroute(EVENT_URL);
});

Then('I am asked whether to leave without saving', async ({ page }) => {
    await expect(page.getByRole('alertdialog')).toContainText(
        'could not be saved',
    );
    await expect(page).toHaveURL(/\/edit$/);
});

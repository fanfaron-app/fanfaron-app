import type { Page } from '@playwright/test';
import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';

const { When, Then } = createBdd(test);

/** The creation the empty detail pane offers, when it shows. */
function paneCreate(page: Page) {
    return page
        .locator('[data-detail-pane] [data-pane-create]')
        .filter({ visible: true });
}

Then('the detail pane offers {string}', async ({ page }, label: string) => {
    await expect(paneCreate(page)).toHaveText(label);
});

Then('the detail pane offers nothing to create', async ({ page }) => {
    // Wait for what the pane shows first, its hint or an item: the pane
    // itself shows before them.
    const pane = page.locator('[data-detail-pane]');
    await expect(
        pane
            .getByText(/^(Select|No) /)
            .or(pane.getByRole('heading'))
            .filter({ visible: true })
            .first(),
    ).toBeVisible();
    await expect(paneCreate(page)).toHaveCount(0);
});

When(
    /^I click the "([^"]+)" (?:link|button) in the detail pane$/,
    async ({ page }, label: string) => {
        await paneCreate(page).filter({ hasText: label }).click();
    },
);

Then(
    "I see the {string} action in the list's header",
    async ({ page }, label: string) => {
        await expect(
            page
                .locator('header:not([data-detail-pane] *)')
                .locator(`[aria-label="${label}"]:visible`),
        ).toHaveCount(1);
    },
);

Then('I see the band picker for {string}', async ({ page }, title: string) => {
    const picker = page.getByRole('dialog', { name: title });
    await expect(picker).toBeVisible();
    await expect(picker.getByText('Choose a band')).toBeVisible();
});

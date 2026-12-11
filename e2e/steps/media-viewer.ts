import type { Page } from '@playwright/test';
import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';

const { When, Then } = createBdd(test);

/** The full-screen viewer of pictures and PDFs. */
function viewer(page: Page) {
    return page.locator('[data-media-viewer]');
}

When('I open the file {string}', async ({ page }, name: string) => {
    await page.getByRole('button', { name, exact: true }).click();
});

// The arrows sit beside the file from medium up, and under it on a phone:
// whichever shows is the one a reader taps.
When('I go to the next file in the viewer', async ({ page }) => {
    await viewer(page)
        .getByRole('button', { name: 'Next', exact: true })
        .filter({ visible: true })
        .first()
        .click();
});

Then(
    'the viewer shows the picture {string}',
    async ({ page }, name: string) => {
        await expect(
            viewer(page).getByRole('img', { name, exact: true }),
        ).toBeVisible();
    },
);

Then('the viewer shows the pages of the PDF', async ({ page }) => {
    await expect(
        viewer(page).locator('canvas[data-pdf-url]').first(),
    ).toBeVisible();
});

Then('the viewer is at {string}', async ({ page }, position: string) => {
    await expect(viewer(page).locator('[data-viewer-position]')).toHaveText(
        position,
    );
});

Then('the viewer is closed', async ({ page }) => {
    await expect(viewer(page)).toBeHidden();
});

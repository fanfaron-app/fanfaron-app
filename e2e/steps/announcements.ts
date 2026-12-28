import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';
import { AS_THE_APP } from '../helpers/api';
import { getFanfareSlug } from '../helpers/db';
import { BY_EXTENSION } from '../helpers/files';
import { onScreen } from '../helpers/locate';

const { Given, When, Then } = createBdd(test);

const fanfareSlug = getFanfareSlug();

Given('a new announcement exists', async ({ page }) => {
    // Create via API to ensure the server sees it (multipart/form fields).
    const response = await page.request.post(
        `/api/fanfare/${fanfareSlug}/announcements`,
        {
            form: { title: 'Badge Test', content: 'Badge test content' },
            headers: AS_THE_APP,
        },
    );
    if (!response.ok()) {
        throw new Error(`Failed to create announcement: ${response.status()}`);
    }
});

Given('there is an announcement {string}', async ({ page }, title: string) => {
    const response = await page.request.post(
        `/api/fanfare/${fanfareSlug}/announcements`,
        {
            form: { title, content: `${title} details` },
            headers: AS_THE_APP,
        },
    );
    if (!response.ok()) {
        throw new Error(`Failed to create announcement: ${response.status()}`);
    }
});

When(
    'I attach the announcement file {string}',
    async ({ page }, filename: string) => {
        const ext = filename.split('.').pop()?.toLowerCase() ?? '';
        const spec = BY_EXTENSION[ext];
        if (!spec)
            throw new Error(`Unsupported test attachment extension: ${ext}`);
        await page.locator('input[type="file"]').setInputFiles({
            name: filename,
            mimeType: spec.mimeType,
            buffer: spec.buffer,
        });
    },
);

When('I open the announcement {string}', async ({ page }, text: string) => {
    await page
        .locator('a[href*="/announcements/"]:not([href$="/new"])', {
            hasText: text,
        })
        .first()
        .click();
});

When(
    'I remove the announcement attachment {string}',
    async ({ page }, name: string) => {
        const row = page.locator('li').filter({ hasText: name });
        await row.getByRole('button', { name: 'Delete' }).click();
        // Existing attachments require confirmation before removal.
        const dialog = page.getByRole('alertdialog');
        await expect(dialog).toBeVisible();
        await dialog.locator('footer button').last().click();
    },
);

Then('the announcements navigation badge shows a count', async ({ page }) => {
    // Leave the [slug] subtree (the settings menu is outside it) then return,
    // so the [slug] layout remounts and calls badges.refresh().
    await page.goto('/settings');
    await page.goto(`/fanfare/${fanfareSlug}/events`);
    // Target the visible desktop rail nav (aria-label="Navigation")
    const desktopNav = page.locator('nav[aria-label="Navigation"]');
    const badge = desktopNav
        .locator('a', { hasText: /Announcements/i })
        .locator('.bg-error-500');
    await expect(badge).toBeVisible({ timeout: 10000 });
});

Then('the announcements navigation badge disappears', async ({ page }) => {
    // After visiting announcements, the badge should no longer be visible
    const desktopNav = page.locator('nav[aria-label="Navigation"]');
    const badge = desktopNav
        .locator('a', { hasText: /Announcements/i })
        .locator('.bg-error-500');
    await expect(badge).not.toBeVisible({ timeout: 10000 });
});

/** Open one announcement of the directory by its title.
 *
 * By title rather than by position: "the first announcement" made the step
 * depend on how many others happened to exist and in which order the list put
 * them, which is neither what the spec means nor something a reader can check. */
async function openAnnouncement(
    page: import('@playwright/test').Page,
    title: string,
) {
    await page
        .locator('a[href*="/announcements/"]:not([href$="/new"])')
        .filter({ hasText: title })
        .first()
        .click();
    // The URL rather than a heading: an announcement may carry no title at all,
    // and the detail route is what says we are looking at this one.
    await page.waitForURL(/\/announcements\/[0-9a-f-]+$/);
}

When('I edit the announcement {string}', async ({ page }, title: string) => {
    await openAnnouncement(page, title);
    await page.getByRole('link', { name: 'Edit', exact: true }).click();
    await expect(page.getByLabel('Content')).toBeVisible();
});

// Delete lives in the edit page, not the detail, behind a confirmation whose
// footer puts Cancel first and the destructive action last.
When('I delete the announcement {string}', async ({ page }, title: string) => {
    await openAnnouncement(page, title);
    await page
        .getByRole('link', { name: 'Edit', exact: true })
        .filter({ visible: true })
        .first()
        .click();
    await expect(page.getByLabel('Content')).toBeVisible();
    await page
        .getByRole('button', { name: 'Delete announcement', exact: true })
        .click();
    const dialog = page.getByRole('alertdialog');
    await expect(dialog).toBeVisible();
    await dialog.locator('footer button').last().click();
});

When(
    'I update the announcement content with {string}',
    async ({ page }, content: string) => {
        await page.getByLabel('Content').fill(content);
    },
);

// The form drops the file at once: look at the saved announcement instead.
// Saving goes back to it, and a reload shows what the server kept.
Then(
    'the announcement {string} has no file {string}',
    async ({ page }, text: string, name: string) => {
        await page.waitForURL(/\/announcements\/[0-9a-f-]+$/);
        await page.reload();
        await expect(
            onScreen(page, page.getByText(text)).first(),
        ).toBeVisible();
        await expect(page.getByRole('button', { name })).toHaveCount(0);
    },
);

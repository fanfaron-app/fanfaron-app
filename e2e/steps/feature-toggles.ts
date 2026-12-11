import type { Locator, Page } from '@playwright/test';
import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';
import {
    bandSlugByLetter,
    createEvent,
    getBandSlugs,
    setFeature,
} from '../helpers/db';

const { Given, When, Then } = createBdd(test);

let lastResponseStatus = 0;

/** The switch group of the sections settings page, keyed off its hint text so
 *  the band navigation's section links stay out of the way. */
function switchGroup(page: Page): Locator {
    return page.getByText('Choose the features your band uses.').locator('..');
}

/** The app's main navigation, whichever of its layouts is on screen. */
function navigation(page: Page): Locator {
    return page
        .getByRole('navigation', { name: 'Navigation' })
        .filter({ visible: true })
        .first();
}

Given(
    'the {string} section is disabled for my band',
    async ({ workerServers }, label: string) => {
        const { a } = getBandSlugs(workerServers.dbPath);
        setFeature(workerServers.dbPath, a, label, false);
    },
);

Given(
    'the {string} section is disabled for band {word}',
    async ({ workerServers }, label: string, band: string) => {
        setFeature(
            workerServers.dbPath,
            bandSlugByLetter(workerServers.dbPath, band),
            label,
            false,
        );
    },
);

Given(
    'there is an event {string} in band {word}',
    async ({ workerServers }, name: string, band: string) => {
        createEvent(
            workerServers.dbPath,
            bandSlugByLetter(workerServers.dbPath, band),
            name,
            '2027-10-01T20:00:00Z',
        );
    },
);

// The switch hides its checkbox (sr-only), so the visible label is what flips
// it; the PATCH must land before the next step reads the navigation.
When(
    'I turn the {string} section {word}',
    async ({ page }, label: string, state: string) => {
        const wanted = state === 'on';
        const checkbox = page.getByRole('checkbox', {
            name: label,
            exact: true,
        });
        if ((await checkbox.isChecked()) === wanted) return;
        const saved = page.waitForResponse(
            (response) =>
                response.url().includes('/settings') &&
                response.request().method() === 'PATCH',
        );
        await switchGroup(page).getByText(label, { exact: true }).click();
        const response = await saved;
        expect(response.status(), `turning ${label} ${state} failed`).toBe(200);
    },
);

When("I request the band's events", async ({ page, workerServers }) => {
    const { a } = getBandSlugs(workerServers.dbPath);
    const response = await page.request.get(
        `${workerServers.baseURL}/api/fanfare/${a}/events`,
    );
    lastResponseStatus = response.status();
});

Then('the response status is {int}', async ({}, status: number) => {
    expect(lastResponseStatus).toBe(status);
});

Then(
    'I see a switch for each of {string}',
    async ({ page }, labels: string) => {
        for (const label of labels.split(',').map((l) => l.trim())) {
            await expect(
                page.getByRole('checkbox', { name: label, exact: true }),
            ).toBeAttached();
        }
    },
);

Then('the {string} switch is disabled', async ({ page }, label: string) => {
    await expect(
        page.getByRole('checkbox', { name: label, exact: true }),
    ).toBeDisabled();
});

Then('the {string} switch is enabled', async ({ page }, label: string) => {
    await expect(
        page.getByRole('checkbox', { name: label, exact: true }),
    ).toBeEnabled();
});

Then('I see {string} in the navigation', async ({ page }, label: string) => {
    await expect(
        navigation(page).getByRole('link', { name: label }),
    ).toBeVisible();
});

Then(
    'I do not see {string} in the navigation',
    async ({ page }, label: string) => {
        await expect(
            navigation(page).getByRole('link', { name: label }),
        ).toHaveCount(0);
    },
);

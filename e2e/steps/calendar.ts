import type { Page } from '@playwright/test';
import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';
import {
    bandSlugByLetter,
    createEvent,
    getFanfareName,
    getFanfareSlug,
    getMusicianId,
    setAttendanceDirectly,
    setEventStatus,
} from '../helpers/db';

const { Given, When, Then } = createBdd(test);

const fanfareSlug = getFanfareSlug();

let lastFetchBody: string | null = null;

/** The address of the chosen feed, as the calendar apps get it. The page
 *  shows no address: it picks the feed, then links to the apps with it. */
async function feedAddress(page: Page, label: string): Promise<URL> {
    // A single feed comes without a choice.
    const choice = page.getByRole('radio', { name: label, exact: true });
    if ((await choice.count()) > 0) {
        await choice.click();
        // The link follows the choice on the next render, not on the click.
        await expect(choice).toHaveAttribute('aria-checked', 'true');
    }
    const href = await page
        .getByRole('navigation', { name: 'Subscribe' })
        .getByRole('link', { name: /^Open in my calendar/ })
        .getAttribute('href');
    expect(href).toMatch(/^webcals:\/\//);
    return new URL((href as string).replace(/^webcals:/, 'http:'));
}

/** Fetch the chosen feed. */
async function fetchFeed(page: Page, label: string): Promise<void> {
    const { pathname, search } = await feedAddress(page, label);
    const response = await page.request.get(pathname + search);
    lastFetchBody = await response.text();
}

When('I open the personal calendar feed', async ({ page }) => {
    await fetchFeed(page, 'My events');
});

When('I open my confirmed calendar feed', async ({ page }) => {
    await fetchFeed(page, 'Confirmed only');
});

Given(
    'I answered present to the {word} event {string}',
    async ({ workerServers }, status: string, name: string) => {
        const eventId = createEvent(
            workerServers.dbPath,
            fanfareSlug,
            name,
            '2027-09-20T19:00:00Z',
        );
        setEventStatus(workerServers.dbPath, eventId, status.toUpperCase());
        // The board account the scenario is logged in with.
        setAttendanceDirectly(
            workerServers.dbPath,
            getMusicianId(
                workerServers.dbPath,
                'existing@example.com',
                fanfareSlug,
            ),
            eventId,
            'PRESENT',
        );
    },
);

When('I open the fanfare calendar feed', async ({ page }) => {
    await fetchFeed(page, 'All events');
});

Then('the page contains {string}', async ({}, text: string) => {
    expect(lastFetchBody).toBeTruthy();
    expect(lastFetchBody).toContain(text);
});

Then('the page does not contain {string}', async ({}, text: string) => {
    expect(lastFetchBody).toBeTruthy();
    expect(lastFetchBody).not.toContain(text);
});

Then(
    'the entry {string} says {string}',
    async ({}, summary: string, text: string) => {
        // Long lines fold onto the next one, which starts with a space.
        const body = (lastFetchBody ?? '').replace(/\r?\n[ \t]/g, '');
        const entry = body
            .split('BEGIN:VEVENT')
            .find(
                (part) =>
                    part.includes(`SUMMARY:${summary}\r`) ||
                    part.includes(`SUMMARY:${summary}\n`),
            );
        expect(entry, `an entry "${summary}"`).toBeTruthy();
        expect(entry).toMatch(new RegExp(`DESCRIPTION:${text}`));
    },
);

When(
    'I open the feeds of band {word} from my own feeds',
    async ({ page, workerServers }, letter: string) => {
        const slug = bandSlugByLetter(workerServers.dbPath, letter);
        const name = getFanfareName(workerServers.dbPath, slug);
        // The line of the page, not the band's line of the settings menu.
        await page
            .getByRole('navigation', { name: 'All the events of a band' })
            .getByRole('link', { name, exact: true })
            .click();
    },
);

let addressBefore: string | null = null;

Then(
    'calendar apps can subscribe to the {string} feed',
    async ({ page }, label: string) => {
        // feedAddress checks that the link hands a webcals: address to the
        // device.
        const address = await feedAddress(page, label);
        expect(address.pathname).toMatch(/\.ics$/);
    },
);

When(
    'I note the address of the {string} feed',
    async ({ page }, label: string) => {
        addressBefore = (await feedAddress(page, label)).pathname;
    },
);

When('I reset the calendar links', async ({ page }) => {
    await page.getByRole('button', { name: 'Reset links' }).first().click();
    const dialog = page.getByRole('alertdialog');
    await expect(dialog).toContainText('Reset your calendar links?');
    await dialog.getByRole('button', { name: 'Reset links' }).click();
});

Then('the {string} feed has a new address', async ({ page }, label: string) => {
    await expect(async () => {
        const after = (await feedAddress(page, label)).pathname;
        expect(after).not.toBe(addressBefore);
    }).toPass();
});

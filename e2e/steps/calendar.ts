import type { APIRequest, Page } from '@playwright/test';
import { createBdd } from 'playwright-bdd';
import { expect, stored, test } from '../fixtures';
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

declare module '../fixtures' {
    interface ScenarioState {
        /** The calendar feed fetched last. */
        feed?: string;
        /** The address of a feed, before its links were reset. */
        feedAddressBefore?: string;
    }
}

/** The address of the chosen feed, as the calendar apps get it. The page
 *  shows no address: it picks the feed, then links to the apps with it.
 *  Both pages always offer two feeds. */
async function feedAddress(page: Page, label: string): Promise<URL> {
    const choice = page.getByRole('radio', { name: label, exact: true });
    // The click waits for the page: the step before may still be navigating.
    await choice.click();
    // The link follows the choice on the next render, not on the click.
    await expect(choice).toHaveAttribute('aria-checked', 'true');
    const href = await page
        .getByRole('navigation', { name: 'Subscribe' })
        .getByRole('link', { name: /^Open in my calendar/ })
        .getAttribute('href');
    expect(href).toMatch(/^webcals:\/\//);
    return new URL((href as string).replace(/^webcals:/, 'http:'));
}

/** Fetch the chosen feed as a calendar app does: with the address alone,
 *  and no session. */
async function fetchFeed(
    page: Page,
    requests: APIRequest,
    label: string,
): Promise<string> {
    const { pathname, search } = await feedAddress(page, label);
    const calendarApp = await requests.newContext({
        baseURL: new URL(page.url()).origin,
    });
    try {
        const response = await calendarApp.get(pathname + search);
        expect(response.ok()).toBe(true);
        return await response.text();
    } finally {
        await calendarApp.dispose();
    }
}

When('I open the personal calendar feed', async ({ page, playwright, ctx }) => {
    ctx.feed = await fetchFeed(page, playwright.request, 'My events');
});

When('I open my confirmed calendar feed', async ({ page, playwright, ctx }) => {
    ctx.feed = await fetchFeed(page, playwright.request, 'Confirmed only');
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

When('I open the fanfare calendar feed', async ({ page, playwright, ctx }) => {
    ctx.feed = await fetchFeed(page, playwright.request, 'All events');
});

Then('the feed holds {string}', async ({ ctx }, text: string) => {
    expect(stored(ctx.feed, 'I open … calendar feed')).toContain(text);
});

Then('the feed does not hold {string}', async ({ ctx }, text: string) => {
    const feed = stored(ctx.feed, 'I open … calendar feed');
    expect(feed).toContain('BEGIN:VCALENDAR');
    expect(feed).not.toContain(text);
});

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
    async ({ page, ctx }, label: string) => {
        ctx.feedAddressBefore = (await feedAddress(page, label)).pathname;
    },
);

When('I reset the calendar links', async ({ page }) => {
    await page.getByRole('button', { name: 'Reset links' }).first().click();
    const dialog = page.getByRole('alertdialog');
    await expect(dialog).toContainText('Reset your calendar links?');
    await dialog.getByRole('button', { name: 'Reset links' }).click();
});

Then(
    'the {string} feed has a new address',
    async ({ page, ctx }, label: string) => {
        const before = stored(ctx.feedAddressBefore, 'I note the address');
        await expect(async () => {
            const after = (await feedAddress(page, label)).pathname;
            expect(after).not.toBe(before);
        }).toPass({ timeout: 10_000 });
    },
);

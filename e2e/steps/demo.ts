import { expect, type Page } from '@playwright/test';
import { createBdd } from 'playwright-bdd';
import { test } from '../fixtures';
import { AS_THE_APP } from '../helpers/api';
import {
    createEvent,
    getMusicianId,
    setAttendanceDirectly,
} from '../helpers/db';
import { PAGE_ROUTE_REMAP } from '../helpers/routes';

const { Given, When, Then } = createBdd(test);

// The demo opened by the scenario. Shared across its steps (workers run
// scenarios one at a time).
let openedSlug = '';

/** The demo band of the account signed in, as `/api/auth/me` lists it. */
async function demoSlug(page: Page): Promise<string | null> {
    const response = await page.request.get('/api/auth/me', {
        headers: AS_THE_APP,
    });
    expect(response.ok()).toBe(true);
    const me = (await response.json()) as {
        fanfares: { slug: string; is_demo?: boolean }[];
    };
    return me.fanfares.find((f) => f.is_demo)?.slug ?? null;
}

/** The demo band's slug, which must exist. */
async function currentDemo(page: Page): Promise<string> {
    const slug = await demoSlug(page);
    expect(slug, 'the account has a demo band').not.toBeNull();
    return slug as string;
}

/** Open the menu of the bands, on the logo at the top of the rail. */
async function openBandMenu(page: Page) {
    await page.getByRole('button', { name: 'Switch band' }).click();
    await expect(page.getByRole('menu')).toBeVisible();
}

Given('I opened a demo band', async ({ page }) => {
    const response = await page.request.post('/api/demo', {
        headers: AS_THE_APP,
    });
    expect(response.ok()).toBe(true);
    const { slug } = (await response.json()) as { slug: string };
    openedSlug = slug;
    await page.goto(`/fanfare/${slug}/activity`);
    await expect(page.getByRole('region', { name: 'Demo band' })).toBeVisible();
});

Given(
    'I created an event {string} in the demo',
    async ({ page, workerServers }, name: string) => {
        const start = new Date(Date.now() + 3 * 24 * 3600 * 1000).toISOString();
        createEvent(workerServers.dbPath, await currentDemo(page), name, start);
    },
);

Given(
    'I created an event {string} in the demo from {int}:{int} to {int}:{int} on {int}-{int}-{int}',
    async (
        { page, workerServers },
        name: string,
        h1: number,
        m1: number,
        h2: number,
        m2: number,
        y: number,
        mo: number,
        d: number,
    ) => {
        const at = (h: number, m: number) =>
            new Date(Date.UTC(y, mo - 1, d, h, m)).toISOString();
        createEvent(
            workerServers.dbPath,
            await currentDemo(page),
            name,
            at(h1, m1),
            at(h2, m2),
        );
    },
);

Given(
    'I answered present to the confirmed demo event {string}',
    async ({ page, workerServers }, name: string) => {
        const slug = await currentDemo(page);
        const eventId = createEvent(
            workerServers.dbPath,
            slug,
            name,
            '2027-09-20T19:00:00Z',
        );
        // The board account the scenario is logged in with.
        setAttendanceDirectly(
            workerServers.dbPath,
            getMusicianId(workerServers.dbPath, 'existing@example.com', slug),
            eventId,
            'PRESENT',
        );
    },
);

When(
    "I navigate to the demo's {word} page",
    async ({ page }, section: string) => {
        const [head, ...rest] = section.split('/');
        const path = [PAGE_ROUTE_REMAP[head] ?? head, ...rest].join('/');
        await page.goto(`/fanfare/${await currentDemo(page)}/${path}`);
    },
);

When('I turn the demo band {word}', async ({ page }, state: string) => {
    // The switch's checkbox is hidden: its label takes the click.
    const toggle = page.locator('label').filter({ hasText: 'Demo band' });
    await toggle.click();
    if (state === 'on') {
        await expect(
            page.getByRole('link', { name: 'Go to the demo' }),
        ).toBeVisible();
    }
});

When('I open the band menu', async ({ page }) => {
    await openBandMenu(page);
});

Then("I am on the demo band's activity page", async ({ page }) => {
    await expect(page).toHaveURL(/\/fanfare\/[^/]+\/activity(\?|$)/);
    await expect(page.getByRole('region', { name: 'Demo band' })).toBeVisible();
    const slug = await currentDemo(page);
    expect(new URL(page.url()).pathname).toBe(`/fanfare/${slug}/activity`);
});

Then('I see the demo banner', async ({ page }) => {
    await expect(page.getByRole('region', { name: 'Demo band' })).toBeVisible();
    await expect(
        page.getByText('its musicians and events are made up'),
    ).toBeVisible();
});

Then('the demo band is marked {string}', async ({ page }, tag: string) => {
    const entry = page.getByRole('menuitem').filter({ hasText: tag });
    await expect(entry).toHaveCount(1);
    // Listed after the real bands.
    await expect(page.getByRole('menuitem').last()).toContainText(tag);
});

Then(
    "I see the event {string} in the demo's events",
    async ({ page }, name: string) => {
        await page.goto(`/fanfare/${await currentDemo(page)}/events`);
        await expect(page.getByText(name).first()).toBeVisible();
    },
);

Then(
    "I do not see the event {string} in the demo's events",
    async ({ page }, name: string) => {
        // Started over, the demo is a new band.
        await expect
            .poll(async () => {
                const slug = await demoSlug(page);
                return slug !== null && slug !== openedSlug;
            })
            .toBe(true);
        await page.goto(`/fanfare/${await currentDemo(page)}/events`);
        // The new demo's own events, proof that the list is loaded.
        await expect(page.getByText('Street party').first()).toBeVisible();
        await expect(page.getByText(name)).toHaveCount(0);
    },
);

Then('I have no demo band', async ({ page }) => {
    await expect.poll(() => demoSlug(page)).toBeNull();
    await expect(page).not.toHaveURL(new RegExp(openedSlug));
});

Then('the demo band is not in the band menu', async ({ page }) => {
    await expect(page.getByRole('region', { name: 'Demo band' })).toHaveCount(
        0,
    );
    const menu = page.getByRole('button', { name: 'Switch band' });
    // A single band left: no menu at all.
    if ((await menu.count()) === 0) return;
    await openBandMenu(page);
    await expect(
        page.getByRole('menuitem').filter({ hasText: 'Demo' }),
    ).toHaveCount(0);
});

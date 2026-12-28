import Database from 'better-sqlite3';
import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';
import { testNow, testNowMs } from '../helpers/clock';
import {
    generateHexId,
    generateShareCode,
    getFanfareSlug,
} from '../helpers/db';

const { Given, When, Then } = createBdd(test);

const fanfareSlug = getFanfareSlug();

interface PublicEvent {
    name: string;
    type?: string;
    isPublic: boolean;
    confirmed: boolean;
    location?: string;
    notes?: string;
}

/** Add an event to the band, a week from now so the agenda lists it. */
function addEvent(dbPath: string, event: PublicEvent): string {
    const db = new Database(dbPath);
    const fanfare = db
        .prepare('SELECT id FROM fanfare WHERE slug = ?')
        .get(fanfareSlug) as { id: string };
    const id = generateHexId();
    const now = testNow().toISOString();
    const start = new Date(testNowMs() + 7 * 24 * 3600 * 1000).toISOString();
    db.prepare(
        'INSERT INTO event (id, name, start_date, all_day, fanfare_id, event_type, confirmation_status, is_public, location, notes, notified_complete, created_at, updated_at, share_code) VALUES (?, ?, ?, 0, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?)',
    ).run(
        id,
        event.name,
        start,
        fanfare.id,
        event.type ?? 'BUSKING',
        event.confirmed ? 'CONFIRMED' : 'PENDING',
        event.isPublic ? 1 : 0,
        event.location ?? null,
        event.notes ?? null,
        now,
        now,
        generateShareCode(),
    );
    db.close();
    return id;
}

/** The token of the band's public calendar, as the database holds it now. */
function publicToken(dbPath: string): string {
    const db = new Database(dbPath);
    const row = db
        .prepare('SELECT public_calendar_token FROM fanfare WHERE slug = ?')
        .get(fanfareSlug) as { public_calendar_token: string };
    db.close();
    return row.public_calendar_token;
}

const events = new Map<string, string>();
let feed = '';

Given(
    'there is a confirmed public event {string} at {string}',
    async ({ workerServers }, name: string, location: string) => {
        addEvent(workerServers.dbPath, {
            name,
            location,
            isPublic: true,
            confirmed: true,
        });
    },
);

Given(
    'there is a confirmed private event {string}',
    async ({ workerServers }, name: string) => {
        addEvent(workerServers.dbPath, {
            name,
            type: 'REHEARSAL',
            isPublic: false,
            confirmed: true,
        });
    },
);

Given(
    'there is a public event {string} still to confirm',
    async ({ workerServers }, name: string) => {
        addEvent(workerServers.dbPath, {
            name,
            isPublic: true,
            confirmed: false,
        });
    },
);

Given(
    'there is a confirmed public event {string} described as {string}',
    async ({ workerServers }, name: string, notes: string) => {
        addEvent(workerServers.dbPath, {
            name,
            notes,
            isPublic: true,
            confirmed: true,
        });
    },
);

Given(
    'there is a confirmed public contract {string}',
    async ({ workerServers }, name: string) => {
        const id = addEvent(workerServers.dbPath, {
            name,
            type: 'CONTRACT',
            isPublic: true,
            confirmed: true,
        });
        events.set(name, id);
    },
);

When('I open the edit page of {string}', async ({ page }, name: string) => {
    await page.goto(`/fanfare/${fanfareSlug}/events/${events.get(name)}/edit`);
});

When('I open the public feed of the band', async ({ page, workerServers }) => {
    const token = publicToken(workerServers.dbPath);
    const response = await page.request.get(
        `/api/calendar/public/${token}.ics`,
    );
    expect(response.ok()).toBe(true);
    feed = await response.text();
});

Then('the feed holds {string}', async ({}, text: string) => {
    expect(feed).toContain(text);
});

Then('the feed does not hold {string}', async ({}, text: string) => {
    expect(feed).not.toContain(text);
});

Then(
    'the public feed of the band does not hold {string}',
    async ({ page, workerServers }, name: string) => {
        // The switch saves on its own: the feed follows once the save lands.
        const token = publicToken(workerServers.dbPath);
        await expect
            .poll(async () =>
                (
                    await page.request.get(`/api/calendar/public/${token}.ics`)
                ).text(),
            )
            .not.toContain(name);
    },
);

Then('the {string} switch is on', async ({ page }, label: string) => {
    await expect(
        page.getByRole('checkbox', { name: label, exact: true }),
    ).toBeChecked();
});

Then('the {string} switch is off', async ({ page }, label: string) => {
    await expect(
        page.getByRole('checkbox', { name: label, exact: true }),
    ).not.toBeChecked();
});

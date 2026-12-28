import { execFileSync } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import type { Page } from '@playwright/test';
import Database from 'better-sqlite3';
import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';
import { FAKETIME_SH, serverClock, testNow, testNowMs } from '../helpers/clock';
import {
    createEvent,
    getFanfareSlug,
    getMusicianId,
    seedClaimOnEvent,
    setAttendanceDirectly,
    setBoard,
    setFeature,
    storedDate,
    timeOrderedHexId,
} from '../helpers/db';
import { feedLoaded } from '../helpers/locate';

const { Given, When, Then } = createBdd(test);

const fanfareSlug = getFanfareSlug();
const MEMBER = 'member@example.com';
const BACKEND_DIR = path.resolve(
    path.dirname(fileURLToPath(import.meta.url)),
    '../../backend',
);

/** The event the scenario is about. Each scenario sets it in its first step. */
let current = { id: '', name: '' };

/** A time `hours` from now. */
function hoursFromNow(hours: number): string {
    return storedDate(new Date(testNowMs() + hours * 3_600_000));
}

/** A local time on a day after today: tomorrow is 1. */
function dayFromToday(days: number, hours: number): string {
    const date = testNow();
    date.setDate(date.getDate() + days);
    date.setHours(hours, 0, 0, 0);
    return storedDate(date);
}

/** An id as the app writes it: the database stores it without dashes. */
function dashed(id: string): string {
    return id.replace(/^(.{8})(.{4})(.{4})(.{4})(.{12})$/, '$1-$2-$3-$4-$5');
}

/** Add an event to the band and make it the scenario's event. */
function addEvent(
    dbPath: string,
    name: string,
    start: string,
    end: string,
    changes: Record<string, string | null> = {},
): void {
    const id = createEvent(dbPath, fanfareSlug, name, start, end);
    const columns = Object.keys(changes);
    if (columns.length > 0) {
        const db = new Database(dbPath);
        db.prepare(
            `UPDATE event SET ${columns.map((c) => `${c} = ?`).join(', ')} WHERE id = ?`,
        ).run(...Object.values(changes), id);
        db.close();
    }
    current = { id, name };
}

/** Record the member's answer to the scenario's event. */
function answer(dbPath: string, status: string): void {
    const musicianId = getMusicianId(dbPath, MEMBER, fanfareSlug);
    setAttendanceDirectly(dbPath, musicianId, current.id, status);
}

/** The member's answer to the scenario's event, as stored. */
function storedAnswer(dbPath: string): string | undefined {
    const db = new Database(dbPath, { readonly: true });
    const row = db
        .prepare(
            `SELECT a.status FROM attendance a JOIN musician m ON m.id = a.musician_id
			 JOIN user u ON u.id = m.user_id WHERE a.event_id = ? AND u.email = ?`,
        )
        .get(current.id, MEMBER) as { status: string } | undefined;
    db.close();
    return row?.status;
}

/** The band of imminent events at the top of the feed. */
const imminentBand = (page: Page) =>
    page.getByRole('region', { name: 'Imminent' });

/** The scenario's event, in the band of imminent events. */
const imminentRow = (page: Page) =>
    imminentBand(page)
        .locator(':scope > div')
        .filter({ hasText: current.name });

/** The feed entries saying that the scenario's event took place. */
const heldEntries = (page: Page) =>
    page
        .locator('p', { hasText: 'took place' })
        .filter({ hasText: current.name });

/** The expense button of the scenario's past event: it files a claim, or
 *  reads "1 expense claim for …" once there are some. The event is named with
 *  its day. */
const expenseButton = (page: Page) =>
    page.getByRole('link', {
        name: new RegExp(
            `^(Claim expenses|\\d+ expense claims?) for ${current.name} on .+$`,
        ),
    });

/** Wait for the feed to load, so that a missing row is missing and not just
 *  late. The events at the top come from a query of their own: wait for the
 *  page's requests to settle too. */
async function settle(page: Page): Promise<void> {
    await expect(feedLoaded(page)).toBeVisible();
    await page.waitForLoadState('networkidle');
}

// --- The events ---

Given('an event of my band starts tomorrow', async ({ workerServers }) => {
    addEvent(
        workerServers.dbPath,
        'Gig of tomorrow',
        dayFromToday(1, 20),
        dayFromToday(1, 23),
    );
});

Given(
    'an event of my band starts tomorrow at {string}',
    async ({ workerServers }, location: string) => {
        addEvent(
            workerServers.dbPath,
            'Gig with a place',
            dayFromToday(1, 20),
            dayFromToday(1, 23),
            { location },
        );
    },
);

Given(
    'an event of my band starts tomorrow without a location',
    async ({ workerServers }) => {
        addEvent(
            workerServers.dbPath,
            'Gig without a place',
            dayFromToday(1, 20),
            dayFromToday(1, 23),
            { location: null },
        );
    },
);

Given(
    'an event of my band started an hour ago and ends in two hours',
    async ({ workerServers }) => {
        addEvent(
            workerServers.dbPath,
            'Ongoing rehearsal',
            hoursFromNow(-1),
            hoursFromNow(2),
        );
    },
);

Given('an event of my band starts in three days', async ({ workerServers }) => {
    addEvent(
        workerServers.dbPath,
        'Gig in three days',
        dayFromToday(3, 20),
        dayFromToday(3, 23),
    );
});

Given(
    'a cancelled event of my band starts tomorrow',
    async ({ workerServers }) => {
        addEvent(
            workerServers.dbPath,
            'Cancelled gig',
            dayFromToday(1, 20),
            dayFromToday(1, 23),
            { confirmation_status: 'CANCELLED' },
        );
    },
);

Given(
    'a confirmed event of my band ended an hour ago',
    async ({ workerServers }) => {
        addEvent(
            workerServers.dbPath,
            'Carnival parade',
            hoursFromNow(-4),
            hoursFromNow(-1),
        );
    },
);

Given(
    'an event of my band that was never confirmed ended an hour ago',
    async ({ workerServers }) => {
        addEvent(
            workerServers.dbPath,
            'Unconfirmed parade',
            hoursFromNow(-4),
            hoursFromNow(-1),
            { confirmation_status: 'PENDING' },
        );
    },
);

// --- The member and the band ---

Given('I have not answered it', async () => {
    // No-op: a new event has no answer.
});

Given(
    /^I answered that I (?:am|was) (present|absent)$/,
    async ({ workerServers }, status: string) => {
        answer(workerServers.dbPath, status.toUpperCase());
    },
);

Given('I am a board member of my band', async ({ workerServers }) => {
    setBoard(workerServers.dbPath, MEMBER, fanfareSlug, true);
});

Given(
    'I filed a claim {string} on it',
    async ({ workerServers }, details: string) => {
        seedClaimOnEvent(
            workerServers.dbPath,
            fanfareSlug,
            MEMBER,
            current.id,
            details,
        );
    },
);

Given('my band uses expenses', async ({ workerServers }) => {
    setFeature(workerServers.dbPath, fanfareSlug, 'Expenses', true);
});

Given('my band does not use expenses', async ({ workerServers }) => {
    setFeature(workerServers.dbPath, fanfareSlug, 'Expenses', false);
});

// --- What the server does ---

When(
    /^the feed records the events that are over(?: again)?$/,
    async ({ workerServers }) => {
        // The periodic task's own code, run against this worker's database.
        execFileSync(
            FAKETIME_SH,
            [
                serverClock(),
                path.join(BACKEND_DIR, '.venv/bin/python'),
                '-c',
                [
                    'import asyncio',
                    'from datetime import UTC, datetime',
                    'from fanfaron.database import async_session',
                    'from fanfaron.services.activity import record_held_events',
                    'async def main():',
                    '    async with async_session() as session:',
                    '        await record_held_events(session, datetime.now(UTC))',
                    '        await session.commit()',
                    'asyncio.run(main())',
                ].join('\n'),
            ],
            {
                cwd: BACKEND_DIR,
                env: {
                    ...process.env,
                    DATABASE_URL: `sqlite+aiosqlite:///${workerServers.dbPath}`,
                },
                stdio: ['ignore', 'ignore', 'inherit'],
            },
        );
    },
);

// The row the task above writes, written straight away: these scenarios are
// about what the feed shows, and the task itself has its own scenarios.
Given(
    'the feed has recorded that the event took place',
    async ({ workerServers }) => {
        const db = new Database(workerServers.dbPath);
        try {
            const { fanfare_id: fanfareId } = db
                .prepare('SELECT fanfare_id FROM event WHERE id = ?')
                .get(current.id) as { fanfare_id: string };
            db.prepare(
                `INSERT INTO activity (id, fanfare_id, type, event_id, payload, visibility, created_at)
                 VALUES (?, ?, 'EVENT_HELD', ?, '{}', 'ALL', ?)`,
            ).run(
                timeOrderedHexId(testNowMs()),
                fanfareId,
                current.id,
                testNow().toISOString(),
            );
        } finally {
            db.close();
        }
    },
);

When('I navigate to the activity page of all my bands', async ({ page }) => {
    await page.goto('/fanfare/all/activity');
});

// --- Imminent events ---

Then('the event is at the top of the feed', async ({ page }) => {
    await expect(imminentRow(page)).toBeVisible();
});

Then('the event is not at the top of the feed', async ({ page }) => {
    await settle(page);
    await expect(imminentRow(page)).toHaveCount(0);
});

Then('it says the event is ongoing', async ({ page }) => {
    await expect(imminentRow(page)).toContainText('Ongoing');
});

Then('it shows that I am present', async ({ page }) => {
    await expect(imminentRow(page)).toContainText('Present');
});

Then('the event row has one attendance button', async ({ page }) => {
    await expect(imminentRow(page).getByRole('button')).toHaveCount(1);
});

When('I tap the attendance button', async ({ page }) => {
    await imminentRow(page).getByRole('button').click();
});

Then('I am marked present', async ({ page, workerServers }) => {
    await expect(imminentRow(page)).toContainText('Present');
    await expect.poll(() => storedAnswer(workerServers.dbPath)).toBe('PRESENT');
});

Then(
    'the event row has a directions button to {string}',
    async ({ page }, place: string) => {
        const link = imminentRow(page).getByRole('link', {
            name: `Directions to ${place}`,
        });
        await expect(link).toBeVisible();
        await expect(link).toHaveAttribute('href', /^geo:/);
    },
);

Then('the event row has no directions button', async ({ page }) => {
    await expect(imminentRow(page)).toBeVisible();
    await expect(
        imminentRow(page).getByRole('link', { name: /^Directions to/ }),
    ).toHaveCount(0);
});

// --- Past events ---

Then('the feed says the event took place', async ({ page }) => {
    await expect(heldEntries(page)).toHaveCount(1);
});

Then('the feed says once that the event took place', async ({ page }) => {
    await expect(heldEntries(page)).toHaveCount(1);
    await settle(page);
    await expect(heldEntries(page)).toHaveCount(1);
});

Then('the feed does not say the event took place', async ({ page }) => {
    await settle(page);
    await expect(heldEntries(page)).toHaveCount(0);
});

Then('the past event shows that I was present', async ({ page }) => {
    await expect(heldEntries(page)).toContainText('Present');
});

Then('the past event has an expense button', async ({ page }) => {
    await expect(expenseButton(page)).toBeVisible();
});

Then('the past event has no expense button', async ({ page }) => {
    await expect(heldEntries(page)).toHaveCount(1);
    await expect(expenseButton(page)).toHaveCount(0);
});

Then('the expense button reads {string}', async ({ page }, count: string) => {
    await expect(expenseButton(page)).toHaveText(count);
});

Then(
    "I see my claim {string} among the event's claims",
    async ({ page }, details: string) => {
        await expect(page).toHaveURL(
            new RegExp(`/expenses/by-event/${dashed(current.id)}`),
        );
        // In the page, not in the list of my claims beside it.
        await expect(
            page
                .locator('[data-detail-pane] a[href*="/expenses/"]')
                .filter({ hasText: details }),
        ).toBeVisible();
    },
);

When('I tap the expense button', async ({ page }) => {
    await expenseButton(page).click();
});

Then(
    'I am on the new expense page, with the event already picked',
    async ({ page }) => {
        await expect(page).toHaveURL(
            new RegExp(`/expenses/new\\?event=${dashed(current.id)}`),
        );
        await expect(page.getByText(current.name).first()).toBeVisible();
    },
);

import type { Page } from '@playwright/test';
import Database from 'better-sqlite3';
import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';
import { testNowMs } from '../helpers/clock';
import {
    createEvent,
    findEventId,
    getBandSlugs,
    getFanfareName,
    getMusicianId,
    setAttendanceDirectly,
    setEventStatus,
    setMemberLeft,
} from '../helpers/db';

const { Given, When, Then } = createBdd(test);

function bandSlug(band: string, dbPath: string): string {
    const slugs = getBandSlugs(dbPath);
    return band === 'A' ? slugs.a : slugs.b;
}

function toISO(
    year: number,
    month: number,
    day: number,
    hour: number,
    minute: number,
): string {
    const d = new Date(Date.UTC(year, month - 1, day, hour, minute));
    return d.toISOString();
}

/** Clean up events created by conflict tests to isolate scenarios. */
function cleanupConflictEvents(dbPath: string): void {
    const slugs = getBandSlugs(dbPath);
    const db = new Database(dbPath);
    const bandB = db
        .prepare('SELECT id FROM fanfare WHERE slug = ?')
        .get(slugs.b) as { id: string };

    // Delete all events from Band B (only conflict tests use it)
    db.prepare(
        'DELETE FROM attendance WHERE event_id IN (SELECT id FROM event WHERE fanfare_id = ?)',
    ).run(bandB.id);
    db.prepare(
        'DELETE FROM event_organizer WHERE event_id IN (SELECT id FROM event WHERE fanfare_id = ?)',
    ).run(bandB.id);
    db.prepare('DELETE FROM event WHERE fanfare_id = ?').run(bandB.id);

    // Delete conflict-specific events from Band A by name
    const conflictNames = ['Rehearsal A', 'Morning rehearsal', 'Event A'];
    for (const name of conflictNames) {
        db.prepare(
            'DELETE FROM attendance WHERE event_id IN (SELECT id FROM event WHERE name = ?)',
        ).run(name);
        db.prepare(
            'DELETE FROM event_organizer WHERE event_id IN (SELECT id FROM event WHERE name = ?)',
        ).run(name);
        db.prepare('DELETE FROM event WHERE name = ?').run(name);
    }

    db.close();
}

// --- Given steps ---

Given('a musician belongs to two bands', async ({ workerServers }) => {
    cleanupConflictEvents(workerServers.dbPath);
});

Given(
    'band {word} has an event {string} from {int}:{int} to {int}:{int} on {int}-{int}-{int}',
    async (
        { workerServers },
        band: string,
        name: string,
        h1: number,
        m1: number,
        h2: number,
        m2: number,
        y: number,
        mo: number,
        d: number,
    ) => {
        const slug = bandSlug(band, workerServers.dbPath);
        createEvent(
            workerServers.dbPath,
            slug,
            name,
            toISO(y, mo, d, h1, m1),
            toISO(y, mo, d, h2, m2),
        );
    },
);

Given(
    "band {word}'s event {string} is still to confirm",
    async ({ workerServers }, band: string, name: string) => {
        const slug = bandSlug(band, workerServers.dbPath);
        const eventId = findEventId(workerServers.dbPath, slug, name);
        if (!eventId) throw new Error(`No event "${name}" in band ${band}`);
        setEventStatus(workerServers.dbPath, eventId, 'PENDING');
    },
);

Given(
    'band {word} has an all-day event {string} from {int}-{int}-{int} to {int}-{int}-{int}',
    async (
        { workerServers },
        band: string,
        name: string,
        y1: number,
        m1: number,
        d1: number,
        y2: number,
        m2: number,
        d2: number,
    ) => {
        const slug = bandSlug(band, workerServers.dbPath);
        createEvent(
            workerServers.dbPath,
            slug,
            name,
            toISO(y1, m1, d1, 0, 0),
            toISO(y2, m2, d2, 0, 0),
            true,
        );
    },
);

Given(
    'band {word} has an event on {int}-{int}-{int}',
    async (
        { workerServers },
        band: string,
        y: number,
        mo: number,
        d: number,
    ) => {
        const slug = bandSlug(band, workerServers.dbPath);
        const name = `Event ${band}`;
        createEvent(
            workerServers.dbPath,
            slug,
            name,
            toISO(y, mo, d, 14, 0),
            toISO(y, mo, d, 16, 0),
        );
    },
);

Given(
    'both bands have overlapping events on {int}-{int}-{int}',
    async ({ workerServers }, y: number, mo: number, d: number) => {
        const slugs = getBandSlugs(workerServers.dbPath);
        createEvent(
            workerServers.dbPath,
            slugs.a,
            'Event A',
            toISO(y, mo, d, 18, 0),
            toISO(y, mo, d, 21, 0),
        );
        createEvent(
            workerServers.dbPath,
            slugs.b,
            'Event B',
            toISO(y, mo, d, 20, 0),
            toISO(y, mo, d, 23, 0),
        );
    },
);

Given(
    'band {word} had an event {string} yesterday',
    async ({ workerServers }, band: string, name: string) => {
        const start = testNowMs() - 24 * 60 * 60 * 1000;
        createEvent(
            workerServers.dbPath,
            bandSlug(band, workerServers.dbPath),
            name,
            new Date(start).toISOString(),
            new Date(start + 2 * 60 * 60 * 1000).toISOString(),
        );
    },
);

// Both start at the same time, so they stay on one day even late at night.
Given(
    'both bands have overlapping events in an hour',
    async ({ workerServers }) => {
        const slugs = getBandSlugs(workerServers.dbPath);
        const start = testNowMs() + 60 * 60 * 1000;
        const at = (hours: number) =>
            new Date(start + hours * 60 * 60 * 1000).toISOString();
        createEvent(workerServers.dbPath, slugs.a, 'Event A', at(0), at(2));
        createEvent(workerServers.dbPath, slugs.b, 'Event B', at(0), at(3));
    },
);

Given('the musician has not responded to either event', async () => {
    // Default state — no attendance records exist.
});

Given(
    'the musician has responded {string} to both events',
    async ({ workerServers }, status: string) => {
        const slugs = getBandSlugs(workerServers.dbPath);
        const dbStatus = status.toUpperCase();
        const musicianA = getMusicianId(
            workerServers.dbPath,
            'existing@example.com',
            slugs.a,
        );
        const musicianB = getMusicianId(
            workerServers.dbPath,
            'existing@example.com',
            slugs.b,
        );

        const Database = (await import('better-sqlite3')).default;
        const db = new Database(workerServers.dbPath);
        const events = db
            .prepare(
                "SELECT id, fanfare_id FROM event WHERE name IN ('Event A', 'Event B')",
            )
            .all() as {
            id: string;
            fanfare_id: string;
        }[];
        const fanfareA = db
            .prepare('SELECT id FROM fanfare WHERE slug = ?')
            .get(slugs.a) as { id: string };
        db.close();

        for (const evt of events) {
            const musicianId =
                evt.fanfare_id === fanfareA.id ? musicianA : musicianB;
            setAttendanceDirectly(
                workerServers.dbPath,
                musicianId,
                evt.id,
                dbStatus,
            );
        }
    },
);

Given(
    'the musician has responded {string} to the event in band B',
    async ({ workerServers }, status: string) => {
        const slugs = getBandSlugs(workerServers.dbPath);
        const musicianB = getMusicianId(
            workerServers.dbPath,
            'existing@example.com',
            slugs.b,
        );

        const db = new Database(workerServers.dbPath);
        const eventB = db
            .prepare("SELECT id FROM event WHERE name = 'Event B'")
            .get() as { id: string };
        db.close();

        setAttendanceDirectly(
            workerServers.dbPath,
            musicianB,
            eventB.id,
            status.toUpperCase(),
        );
    },
);

Given(
    'the musician has responded {string} to the event in band A',
    async ({ workerServers }, status: string) => {
        const slugs = getBandSlugs(workerServers.dbPath);
        const musicianA = getMusicianId(
            workerServers.dbPath,
            'existing@example.com',
            slugs.a,
        );

        const db = new Database(workerServers.dbPath);
        const eventA = db
            .prepare("SELECT id FROM event WHERE name = 'Event A'")
            .get() as { id: string };
        db.close();

        setAttendanceDirectly(
            workerServers.dbPath,
            musicianA,
            eventA.id,
            status.toUpperCase(),
        );
    },
);

// --- When steps ---

/** The rows of the event list. The conflicts come in the same answer. */
function eventRows(page: Page) {
    return page.locator('li[id^="event-list-"]');
}

/** The event list once loaded: its rows, or the words for no event. */
function listLoaded(page: Page) {
    return eventRows(page)
        .or(page.getByText(/^No (upcoming )?events/))
        .first();
}

When(
    "the musician views band A's event list",
    async ({ page, workerServers }) => {
        const slug = bandSlug('A', workerServers.dbPath);
        await page.goto(`/fanfare/${slug}/events`);
        await expect(listLoaded(page)).toBeVisible();
    },
);

When(
    'the musician views the event detail in band A',
    async ({ page, workerServers }) => {
        const slug = bandSlug('A', workerServers.dbPath);
        await page.goto(`/fanfare/${slug}/events`);
        await page.locator('a').filter({ hasText: 'Event A' }).click();
        await expect(
            page.getByRole('heading', { level: 1, name: 'Event A' }),
        ).toBeVisible();
    },
);

// The overlap card carries the list's cycle button, so an answer is tapped out
// rather than picked: no answer → present → maybe → absent. Only these buttons
// name their event in the label ("for"), which is what tells them apart from
// the master row's button for the event the page is about.
When(
    'they answer {string} on the conflicting event',
    async ({ page }, status: string) => {
        const wanted = status.toUpperCase();
        const button = page.getByRole('button', { name: /my attendance for/i });
        for (let tap = 0; tap <= 3; tap++) {
            const current = await button.getAttribute('data-status');
            if (current === wanted) return;
            await button.click();
            await expect(button).not.toHaveAttribute(
                'data-status',
                current ?? '',
            );
        }
        throw new Error(`Could not cycle the conflict answer to ${wanted}`);
    },
);

When(
    "I navigate to band {word}'s events page",
    async ({ page, workerServers }, band: string) => {
        const slug = bandSlug(band, workerServers.dbPath);
        await page.goto(`/fanfare/${slug}/events`);
        await expect(listLoaded(page)).toBeVisible();
    },
);

When('the musician views the event list', async ({ page, workerServers }) => {
    const slug = bandSlug('A', workerServers.dbPath);
    await page.goto(`/fanfare/${slug}/events`);
    await expect(listLoaded(page)).toBeVisible();
});

When('the musician views the list of all their bands', async ({ page }) => {
    await page.goto('/fanfare/all/events');
    await expect(listLoaded(page)).toBeVisible();
});

// --- Then steps ---

Then(
    '{string} shows a conflict indicator',
    async ({ page }, eventName: string) => {
        const eventCard = page.locator('li').filter({ hasText: eventName });
        await expect(
            eventCard.locator('[data-conflict="overlap"]'),
        ).toBeVisible();
    },
);

Then(
    'the conflict mentions {string} from band B',
    async ({ page, workerServers }, otherEvent: string) => {
        const clash = page
            .locator('[data-conflict="overlap"]')
            .filter({ hasText: otherEvent });
        await expect(clash).toContainText('At the same time');
        await expect(clash).toContainText(
            getFanfareName(
                workerServers.dbPath,
                bandSlug('B', workerServers.dbPath),
            ),
        );
    },
);

Then(
    'the conflict mentions {string} from the demo band',
    async ({ page }, otherEvent: string) => {
        const clash = page
            .locator('[data-conflict="overlap"]')
            .filter({ hasText: otherEvent });
        await expect(clash).toContainText('At the same time');
    },
);

Then(
    'the conflict says {string} is still to confirm',
    async ({ page }, otherEvent: string) => {
        const clash = page
            .locator('[data-conflict]')
            .filter({ hasText: otherEvent });
        await expect(clash).toContainText('To confirm');
    },
);

Then(
    '{string} shows a same-day warning',
    async ({ page }, eventName: string) => {
        const eventCard = page.locator('li').filter({ hasText: eventName });
        await expect(
            eventCard.locator('[data-conflict="same_day"]'),
        ).toBeVisible();
    },
);

Then(
    'the warning mentions {string} from band B',
    async ({ page, workerServers }, otherEvent: string) => {
        const clash = page
            .locator('[data-conflict="same_day"]')
            .filter({ hasText: otherEvent });
        await expect(clash).toContainText('Same day');
        await expect(clash).toContainText(
            getFanfareName(
                workerServers.dbPath,
                bandSlug('B', workerServers.dbPath),
            ),
        );
    },
);

// The boxes come with the rows: once the row shows, a missing box is
// missing and not late.
Then('no conflict indicator is shown', async ({ page }) => {
    await expect(eventRows(page).filter({ hasText: 'Event A' })).toBeVisible();
    await expect(
        page.locator('[data-conflict]').filter({ visible: true }),
    ).toHaveCount(0);
});

Then(
    'they see a conflict warning with a link to the event in band B',
    async ({ page, workerServers }) => {
        await expect(
            page.getByRole('heading', { name: 'Schedule clashes' }),
        ).toBeVisible();
        const bandBSlug = bandSlug('B', workerServers.dbPath);
        // The band-B conflict link now appears both in the persistent master list
        // row and in the detail's conflict section; either satisfies the warning.
        const conflictLink = page.locator(
            `a[href*="/fanfare/${bandBSlug}/events/"]`,
        );
        await expect(conflictLink.first()).toBeVisible();
    },
);

Then('the conflict indicator is visually emphasized', async ({ page }) => {
    const eventItem = page.locator('li').filter({ hasText: 'Event A' });
    await expect(eventItem).toHaveClass(/bg-warning-500\/10/);
});

Then('the conflict indicator is still shown', async ({ page }) => {
    const eventItem = page.locator('li').filter({ hasText: 'Event A' });
    await expect(eventItem.locator('[data-conflict="overlap"]')).toBeVisible();
});

Then('it is no longer emphasized', async ({ page }) => {
    const eventItem = page.locator('li').filter({ hasText: 'Event A' });
    await expect(eventItem).not.toHaveClass(/bg-warning-500\/10/);
});

/** The stored answer of the seeded user on one band's conflict event. */
function readAnswer(dbPath: string, band: string): string | null {
    const musicianId = getMusicianId(
        dbPath,
        'existing@example.com',
        bandSlug(band, dbPath),
    );
    const db = new Database(dbPath);
    const row = db
        .prepare(
            'SELECT status FROM attendance WHERE musician_id = ? AND event_id = (SELECT id FROM event WHERE name = ?)',
        )
        .get(musicianId, `Event ${band}`) as { status: string } | undefined;
    db.close();
    return row?.status ?? null;
}

// Read from the database rather than the page: the button updates optimistically,
// so the UI would go green on a request that never landed.
Then(
    'their answer on the event in band {word} is {string}',
    async ({ workerServers }, band: string, status: string) => {
        await expect
            .poll(() => readAnswer(workerServers.dbPath, band))
            .toBe(status.toUpperCase());
    },
);

Then(
    '{string} and {string} are shown together under {string}',
    async ({ page }, first: string, second: string, title: string) => {
        const clash = page
            .locator('li[data-clash]')
            .filter({ hasText: first })
            .filter({ hasText: second });
        await expect(clash).toHaveCount(1);
        await expect(clash).toContainText(title);
    },
);

Then('no conflict box is shown', async ({ page }) => {
    await expect(page.locator('[data-conflict]')).toHaveCount(0);
});

Then(
    'the clash says the musician plays with band {word}',
    async ({ page, workerServers }, band: string) => {
        const db = new Database(workerServers.dbPath);
        const { name } = db
            .prepare('SELECT name FROM fanfare WHERE slug = ?')
            .get(bandSlug(band, workerServers.dbPath)) as { name: string };
        db.close();
        await expect(page.locator('li[data-clash]')).toContainText(
            `you play with ${name}`,
        );
    },
);

Then(
    'the heading of the clash shows at the top of the list',
    async ({ page }) => {
        const heading = page.locator('li[data-clash] > p').first();
        await expect(heading).toBeInViewport();
        // Not under the month heading or the app bar stuck at the top: at
        // the middle of the heading, the heading itself is what shows.
        await expect
            .poll(() =>
                heading.evaluate((el) => {
                    const { left, top, width, height } =
                        el.getBoundingClientRect();
                    const shown = document.elementFromPoint(
                        left + width / 2,
                        top + height / 2,
                    );
                    return !!shown && el.contains(shown);
                }),
            )
            .toBe(true);
    },
);

// --- Hidden clashes ---

Given('the musician has left band B', async ({ workerServers }) => {
    setMemberLeft(
        workerServers.dbPath,
        'existing@example.com',
        bandSlug('B', workerServers.dbPath),
        true,
    );
});

When('they hide the schedule clashes', async ({ page }) => {
    await page.getByRole('button', { name: /^Filters/ }).click();
    const sheet = page.getByRole('dialog', { name: 'Filters' });
    // Zag's switch is a hidden checkbox: tap its label, as a finger would.
    const toggle = sheet.getByRole('checkbox', {
        name: 'Show schedule clashes',
    });
    await expect(toggle).toBeChecked();
    await sheet.getByText('Show schedule clashes').click();
    await expect(toggle).not.toBeChecked();
    await page.keyboard.press('Escape');
    await expect(sheet).toBeHidden();
});

Then('the filters badge shows no filter', async ({ page }) => {
    const button = page.getByRole('button', { name: /^Filters/ });
    await expect(button).toBeVisible();
    await expect(button.locator('.badge-icon')).toHaveCount(0);
});

Then(
    '{string} and {string} are not shown together',
    async ({ page }, first: string, second: string) => {
        await expect(
            page.locator('li').filter({ hasText: first }).first(),
        ).toBeVisible();
        await expect(
            page.locator('li').filter({ hasText: second }).first(),
        ).toBeVisible();
        await expect(page.locator('li[data-clash]')).toHaveCount(0);
    },
);

Then('the filters have no schedule clashes switch', async ({ page }) => {
    const sheet = page.getByRole('dialog', { name: 'Filters' });
    await expect(
        sheet.getByRole('checkbox', { name: 'Confirmed' }),
    ).toBeVisible();
    await expect(
        sheet.getByRole('checkbox', { name: 'Show schedule clashes' }),
    ).toHaveCount(0);
});

Then('{string} shows no conflict box', async ({ page }, eventName: string) => {
    const row = page.locator('li').filter({ hasText: eventName }).first();
    await expect(row).toBeVisible();
    await expect(page.locator('[data-conflict]')).toHaveCount(0);
    await expect(row).not.toHaveClass(/bg-warning-500\/10/);
});

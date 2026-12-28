import crypto from 'node:crypto';
import type { Page } from '@playwright/test';
import Database from 'better-sqlite3';
import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';
import { testNow } from '../helpers/clock';
import {
    createEvent,
    generateCalendarToken,
    getFanfareSlug,
    getMusicianId,
    setFeature,
} from '../helpers/db';

const { Given, When, Then } = createBdd(test);

const fanfareSlug = getFanfareSlug();

function generateHexId(): string {
    return crypto.randomUUID().replace(/-/g, '');
}

/** Shared state for playability scenarios within a worker. */
let playabilityEventId: string | null = null;

interface InstrumentInfo {
    id: string;
    kind: string;
}

// The minimums every scenario below reasons about, and the only sections that
// should exist while they run.
const SECTION_MINIMUMS: Record<string, number> = {
    TRUMPET: 2,
    TROMBONE: 2,
    TUBA: 1,
    DRUMS: 1,
};

/** Install exactly the section minimums the scenarios below expect.
 *
 * Authoritative rather than "create them if there are none": a presence check
 * reads any section as its own, so the ones another scenario left behind — a
 * Banjo at two, a Tuba raised to three — became minimums nobody could meet, and
 * every indicator here turned red. */
function ensurePupitres(dbPath: string): void {
    const db = new Database(dbPath);
    const fanfare = db
        .prepare('SELECT id FROM fanfare WHERE slug = ?')
        .get(fanfareSlug) as { id: string };
    db.prepare('DELETE FROM pupitre WHERE fanfare_id = ?').run(fanfare.id);

    const instruments = db
        .prepare(
            'SELECT id, kind FROM instrument WHERE fanfare_id = ? ORDER BY position',
        )
        .all(fanfare.id) as InstrumentInfo[];

    const now = testNow().toISOString();
    for (const inst of instruments) {
        const minimum = SECTION_MINIMUMS[inst.kind];
        if (minimum === undefined) continue;
        db.prepare(
            'INSERT INTO pupitre (id, fanfare_id, instrument_id, minimum_required, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)',
        ).run(generateHexId(), fanfare.id, inst.id, minimum, now, now);
    }
    db.close();
}

/** Create temporary musicians for playability testing. */
function ensurePlayabilityMusicians(dbPath: string): void {
    const db = new Database(dbPath);
    const fanfare = db
        .prepare('SELECT id FROM fanfare WHERE slug = ?')
        .get(fanfareSlug) as { id: string };
    const instruments = db
        .prepare(
            'SELECT id, kind FROM instrument WHERE fanfare_id = ? ORDER BY position',
        )
        .all(fanfare.id) as InstrumentInfo[];

    const trumpetId = instruments.find((i) => i.kind === 'TRUMPET')!.id;
    const tromboneId = instruments.find((i) => i.kind === 'TROMBONE')!.id;
    const tubaId = instruments.find((i) => i.kind === 'TUBA')!.id;
    const drumsId = instruments.find((i) => i.kind === 'DRUMS')!.id;

    const now = testNow().toISOString();
    const testMusicians = [
        {
            name: 'Trumpet2',
            email: 'trumpet2@test.com',
            phone: '+33600100001',
            instrument: trumpetId,
        },
        {
            name: 'Trombone1',
            email: 'trombone1@test.com',
            phone: '+33600100002',
            instrument: tromboneId,
        },
        {
            name: 'Trombone2',
            email: 'trombone2@test.com',
            phone: '+33600100003',
            instrument: tromboneId,
        },
        {
            name: 'Tuba1',
            email: 'tuba1@test.com',
            phone: '+33600100004',
            instrument: tubaId,
        },
        {
            name: 'Drums1',
            email: 'drums1@test.com',
            phone: '+33600100005',
            instrument: drumsId,
        },
    ];

    for (const tm of testMusicians) {
        const existing = db
            .prepare('SELECT id FROM user WHERE email = ?')
            .get(tm.email);
        if (existing) continue;

        const userId = generateHexId();
        const musicianId = generateHexId();
        db.prepare(
            'INSERT INTO user (id, name, email, phone, calendar_token, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)',
        ).run(
            userId,
            tm.name,
            tm.email,
            tm.phone,
            generateCalendarToken(),
            now,
            now,
        );
        db.prepare(
            'INSERT INTO musician (id, user_id, fanfare_id, primary_instrument_id, role, calendar_token, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
        ).run(
            musicianId,
            userId,
            fanfare.id,
            tm.instrument,
            'MEMBER',
            generateCalendarToken(),
            now,
            now,
        );
    }
    db.close();
}

/** Set attendance for a musician by email. */
function setAttendance(
    dbPath: string,
    email: string,
    eventId: string,
    status: string,
): void {
    const musicianId = getMusicianId(dbPath, email, fanfareSlug);
    const db = new Database(dbPath);

    // Upsert: delete existing then insert
    db.prepare(
        'DELETE FROM attendance WHERE musician_id = ? AND event_id = ?',
    ).run(musicianId, eventId);
    const id = generateHexId();
    const now = testNow().toISOString();
    db.prepare(
        'INSERT INTO attendance (id, musician_id, event_id, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)',
    ).run(id, musicianId, eventId, status, now, now);
    db.close();
}

// --- Step: Create event with instrument minimums ---

Given(
    'an event exists with instrument minimums configured',
    async ({ workerServers }) => {
        ensurePupitres(workerServers.dbPath);
        ensurePlayabilityMusicians(workerServers.dbPath);

        const tomorrow = testNow();
        tomorrow.setDate(tomorrow.getDate() + 1);
        tomorrow.setHours(20, 0, 0, 0);
        playabilityEventId = createEvent(
            workerServers.dbPath,
            fanfareSlug,
            'Playability Test',
            tomorrow.toISOString(),
        );
    },
);

Given('an event with a red instrument section', async ({ workerServers }) => {
    ensurePupitres(workerServers.dbPath);
    ensurePlayabilityMusicians(workerServers.dbPath);

    const tomorrow = testNow();
    tomorrow.setDate(tomorrow.getDate() + 2);
    tomorrow.setHours(20, 0, 0, 0);
    playabilityEventId = createEvent(
        workerServers.dbPath,
        fanfareSlug,
        'Red Section Test',
        tomorrow.toISOString(),
    );

    // Trumpet section: min=2, 1 present → red. The board user's own answer
    // makes it 2 out of 2.
    setAttendance(
        workerServers.dbPath,
        'trumpet2@test.com',
        playabilityEventId,
        'PRESENT',
    );
    // Set some other sections to present so we can isolate the red one
    setAttendance(
        workerServers.dbPath,
        'tuba1@test.com',
        playabilityEventId,
        'PRESENT',
    );
    setAttendance(
        workerServers.dbPath,
        'drums1@test.com',
        playabilityEventId,
        'PRESENT',
    );
});

// --- Step: Set attendance patterns ---

Given(
    'enough musicians have responded "Present" to meet all minimums',
    async ({ workerServers }) => {
        if (!playabilityEventId)
            throw new Error('No playability event created');

        // Trumpet min=2: existing user (trumpet) + trumpet2
        setAttendance(
            workerServers.dbPath,
            'existing@example.com',
            playabilityEventId,
            'PRESENT',
        );
        setAttendance(
            workerServers.dbPath,
            'trumpet2@test.com',
            playabilityEventId,
            'PRESENT',
        );
        // Trombone min=2: trombone1 + trombone2
        setAttendance(
            workerServers.dbPath,
            'trombone1@test.com',
            playabilityEventId,
            'PRESENT',
        );
        setAttendance(
            workerServers.dbPath,
            'trombone2@test.com',
            playabilityEventId,
            'PRESENT',
        );
        // Tuba min=1: tuba1
        setAttendance(
            workerServers.dbPath,
            'tuba1@test.com',
            playabilityEventId,
            'PRESENT',
        );
        // Drums min=1: drums1
        setAttendance(
            workerServers.dbPath,
            'drums1@test.com',
            playabilityEventId,
            'PRESENT',
        );
    },
);

Given(
    'one section has fewer present than required but enough maybe to cover',
    async ({ workerServers }) => {
        if (!playabilityEventId)
            throw new Error('No playability event created');

        // Trumpet min=2: 1 present + 1 maybe = uncertain (yellow)
        setAttendance(
            workerServers.dbPath,
            'existing@example.com',
            playabilityEventId,
            'PRESENT',
        );
        setAttendance(
            workerServers.dbPath,
            'trumpet2@test.com',
            playabilityEventId,
            'MAYBE',
        );
        // Trombone min=2: 2 present = green
        setAttendance(
            workerServers.dbPath,
            'trombone1@test.com',
            playabilityEventId,
            'PRESENT',
        );
        setAttendance(
            workerServers.dbPath,
            'trombone2@test.com',
            playabilityEventId,
            'PRESENT',
        );
        // Others met
        setAttendance(
            workerServers.dbPath,
            'tuba1@test.com',
            playabilityEventId,
            'PRESENT',
        );
        setAttendance(
            workerServers.dbPath,
            'drums1@test.com',
            playabilityEventId,
            'PRESENT',
        );
    },
);

Given(
    'one section has fewer present plus maybe than required',
    async ({ workerServers }) => {
        if (!playabilityEventId)
            throw new Error('No playability event created');

        // Trumpet min=2: 1 present + 0 maybe = red
        setAttendance(
            workerServers.dbPath,
            'existing@example.com',
            playabilityEventId,
            'PRESENT',
        );
        setAttendance(
            workerServers.dbPath,
            'trumpet2@test.com',
            playabilityEventId,
            'ABSENT',
        );
        // Trombone: 2 present = green
        setAttendance(
            workerServers.dbPath,
            'trombone1@test.com',
            playabilityEventId,
            'PRESENT',
        );
        setAttendance(
            workerServers.dbPath,
            'trombone2@test.com',
            playabilityEventId,
            'PRESENT',
        );
        // Others met
        setAttendance(
            workerServers.dbPath,
            'tuba1@test.com',
            playabilityEventId,
            'PRESENT',
        );
        setAttendance(
            workerServers.dbPath,
            'drums1@test.com',
            playabilityEventId,
            'PRESENT',
        );
    },
);

Given('musicians have responded', async ({ workerServers }) => {
    if (!playabilityEventId) throw new Error('No playability event created');

    // Mix of responses for testing counts display
    setAttendance(
        workerServers.dbPath,
        'existing@example.com',
        playabilityEventId,
        'PRESENT',
    );
    setAttendance(
        workerServers.dbPath,
        'trumpet2@test.com',
        playabilityEventId,
        'MAYBE',
    );
    setAttendance(
        workerServers.dbPath,
        'trombone1@test.com',
        playabilityEventId,
        'PRESENT',
    );
    setAttendance(
        workerServers.dbPath,
        'trombone2@test.com',
        playabilityEventId,
        'PRESENT',
    );
    setAttendance(
        workerServers.dbPath,
        'tuba1@test.com',
        playabilityEventId,
        'PRESENT',
    );
    setAttendance(
        workerServers.dbPath,
        'drums1@test.com',
        playabilityEventId,
        'PRESENT',
    );
});

// --- Step: Navigate to event detail ---

When('I navigate to the event detail', async ({ page }) => {
    if (!playabilityEventId) throw new Error('No playability event created');
    await page.goto(`/fanfare/${fanfareSlug}/events/${playabilityEventId}`);
});

// --- Step: Indicator assertions ---

/** The indicators of the sections in the musician list, by status. Visible
 *  only: the swipe previews hold hidden copies of the neighbouring events. */
function indicators(page: Page, status: string) {
    return page
        .locator(`[data-section-status="${status}"]`)
        .filter({ visible: true });
}

Then('each instrument section shows a green indicator', async ({ page }) => {
    await expect(indicators(page, 'playable').first()).toBeVisible();
    await expect(indicators(page, 'uncertain')).toHaveCount(0);
    await expect(indicators(page, 'not_playable')).toHaveCount(0);
});

Then('that instrument section shows a yellow indicator', async ({ page }) => {
    await expect(indicators(page, 'uncertain').first()).toBeVisible();
});

Then('that instrument section shows a red indicator', async ({ page }) => {
    await expect(indicators(page, 'not_playable').first()).toBeVisible();
});

/** A section of the musician list's sections view, by its instrument. The
 *  swipe previews hold the neighbouring events' lists: visible ones only. */
function listSection(page: Page, instrument: string) {
    return page
        .locator('section[data-section]')
        .filter({ visible: true })
        .filter({ hasText: instrument });
}

// The counts of "musicians have responded": the trumpet has one present and
// one maybe for a minimum of two, the trombone two of two.
Then(
    'each instrument section shows {string} counts',
    async ({ page }, _format: string) => {
        await expect(
            listSection(page, 'Trumpet').locator('[data-section-count]'),
        ).toHaveText('1+1/2');
        await expect(
            listSection(page, 'Trombone').locator('[data-section-count]'),
        ).toHaveText('2/2');
    },
);

Then('sections with maybe responses show the maybe count', async ({ page }) => {
    await expect(
        listSection(page, 'Trumpet').locator('[data-maybe-count]'),
    ).toHaveText('+1');
    await expect(
        listSection(page, 'Trombone').locator('[data-maybe-count]'),
    ).toHaveCount(0);
});

// --- Scenario: Playability updates when a musician responds ---

/** The Trumpet chip of the section summary on the event shown. */
function trumpetChip(page: Page) {
    return page
        .locator('[data-section-chip]')
        .filter({ visible: true })
        .filter({ hasText: 'Trumpet' });
}

When('a musician from that section responds "Present"', async ({ page }) => {
    if (!playabilityEventId) throw new Error('No playability event created');
    // The board user plays the trumpet, and answers on the event.
    await page.goto(`/fanfare/${fanfareSlug}/events/${playabilityEventId}`);
    await expect(
        trumpetChip(page).locator('[data-section-status]'),
    ).toHaveAttribute('data-section-status', 'not_playable');
    const saved = page.waitForResponse(
        (response) =>
            response.request().method() === 'PUT' &&
            /\/attendance$/.test(new URL(response.url()).pathname),
    );
    await page.getByRole('radio', { name: 'Present', exact: true }).click();
    expect((await saved).ok()).toBe(true);
});

Then(
    'the instrument section indicator updates accordingly',
    async ({ page }) => {
        const chip = trumpetChip(page);
        await expect(chip.locator('[data-section-status]')).toHaveAttribute(
            'data-section-status',
            'playable',
        );
        await expect(chip).toContainText('2');
    },
);

// --- Rule: A band can turn playability off ---

Given('playability is disabled for my band', async ({ workerServers }) => {
    setFeature(workerServers.dbPath, fanfareSlug, 'Lineup requirements', false);
});

Then('no instrument section shows an indicator', async ({ page }) => {
    // Wait for the summary the dots would sit in before concluding there is
    // none. The swipe preview holds a second, hidden copy of the whole page,
    // hence the visibility filter.
    await expect(
        page.locator('[data-attendance-summary]').filter({ visible: true }),
    ).toBeVisible();
    await expect(page.locator('[data-section-status]')).toHaveCount(0);
    // Nor any status colour, whatever it would be drawn from.
    await expect(
        page
            .locator(
                '.preset-tonal-success, .preset-tonal-warning, .preset-tonal-error',
            )
            .filter({ visible: true }),
    ).toHaveCount(0);
});

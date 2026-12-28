import crypto from 'node:crypto';
import { expect } from '@playwright/test';
import Database from 'better-sqlite3';
import { createBdd } from 'playwright-bdd';
import { test } from '../fixtures';
import { testNow } from '../helpers/clock';
import { generateCalendarToken, setUserIdentity } from '../helpers/db';

const { Given, When, Then } = createBdd(test);

// Each identity scenario needs a known starting point. They used to inherit it
// from the previous scenario — which is why "the last identity cannot be
// removed" only held as long as the phone had just been removed by its
// neighbour, and why none of them could be replayed on its own.
const SEEDED_EMAIL = 'existing@example.com';
const SEEDED_PHONE = '+33612345678';

Given(
    'my profile has an email and a phone number',
    async ({ workerServers }) => {
        setUserIdentity(workerServers.dbPath, 'Existing User', {
            email: SEEDED_EMAIL,
            phone: SEEDED_PHONE,
        });
    },
);

Given('my profile has only an email', async ({ workerServers }) => {
    setUserIdentity(workerServers.dbPath, 'Existing User', {
        email: SEEDED_EMAIL,
        phone: null,
    });
});

Given('my profile has only a phone number', async ({ workerServers }) => {
    setUserIdentity(workerServers.dbPath, 'Existing User', {
        email: null,
        phone: SEEDED_PHONE,
    });
});

Given(
    'my phone number is {string}',
    async ({ workerServers }, phone: string) => {
        setUserIdentity(workerServers.dbPath, 'Existing User', {
            email: SEEDED_EMAIL,
            phone,
        });
    },
);

function generateHexId(): string {
    return crypto.randomUUID().replace(/-/g, '');
}

// --- Given steps ---

Given(
    'a second user with phone {string} in a band called {string}',
    async ({ workerServers }, phone: string, bandName: string) => {
        const db = new Database(workerServers.dbPath);
        const now = testNow().toISOString();
        const slug = bandName.toLowerCase().replace(/\s+/g, '-');

        const fanfareId = generateHexId();
        db.prepare(
            'INSERT INTO fanfare (id, name, slug, public_calendar_token, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)',
        ).run(fanfareId, bandName, slug, generateCalendarToken(), now, now);

        const instrumentId = generateHexId();
        db.prepare(
            'INSERT INTO instrument (id, kind, fanfare_id, position, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)',
        ).run(instrumentId, 'TRUMPET', fanfareId, 0, now, now);

        const userId = generateHexId();
        db.prepare(
            'INSERT INTO user (id, name, phone, calendar_token, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)',
        ).run(userId, 'Merge Target', phone, generateCalendarToken(), now, now);

        const musicianId = generateHexId();
        db.prepare(
            'INSERT INTO musician (id, user_id, fanfare_id, primary_instrument_id, role, calendar_token, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
        ).run(
            musicianId,
            userId,
            fanfareId,
            instrumentId,
            'MEMBER',
            generateCalendarToken(),
            now,
            now,
        );

        db.close();
    },
);

// --- When steps ---

// --- Then steps ---

// Email and phone each have their own pane of the settings menu
// (/settings/email, /settings/phone).
Then(
    'I am on the identity page for {string}',
    async ({ page }, type: string) => {
        await expect(page).toHaveURL(new RegExp(`/settings/${type}$`));
    },
);

import crypto from 'node:crypto';
import { writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import Database from 'better-sqlite3';
import { testNow, testNowMs } from './clock';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const DB_PATH =
    process.env.E2E_DB_PATH ||
    path.resolve(__dirname, '../../backend/fanfaron_e2e.db');
/** Where the workers keep their uploads, apart from the dev server's. Emptied
 *  when a run starts. */
export const E2E_UPLOADS_ROOT = path.join(tmpdir(), 'fanfaron-e2e-uploads');

/** The upload folders of the worker whose database is at `dbPath`.
 *
 * Sheet music and its attachments live in the private store: they are served
 * with a signature in production, and a signature is only checked by the
 * bucket that is not public. The public one keeps avatars and logos. */
export function workerUploadDirs(dbPath: string): {
    public: string;
    private: string;
} {
    const worker = /_w(\d+)\.db$/.exec(dbPath)?.[1];
    if (worker === undefined)
        throw new Error(`Not the database of a worker: ${dbPath}`);
    const root = path.join(E2E_UPLOADS_ROOT, `w${worker}`);
    return {
        public: path.join(root, 'uploads'),
        private: path.join(root, 'private-uploads'),
    };
}

// Minimal PDF so the sheet-music viewer has a real file to fetch.
const MINIMAL_PDF = Buffer.from(
    '%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]>>endobj\ntrailer<</Root 1 0 R/Size 4>>\n%%EOF',
);

/** 20:00 UTC, `days` from today: in the past when negative. */
export function daysFromNow(days: number): string {
    const date = testNow();
    date.setUTCDate(date.getUTCDate() + days);
    date.setUTCHours(20, 0, 0, 0);
    return date.toISOString();
}

/** A date written the way the app stores it: UTC, with a space and
 *  microseconds. SQLite compares dates as text, so an ISO date with its "T"
 *  would sort after any stored date of the same day. */
export function storedDate(date: Date): string {
    return date
        .toISOString()
        .replace('T', ' ')
        .replace(/\.(\d{3})Z$/, '.$1000');
}

/** A random id, written the way the database stores them. */
export function generateHexId(): string {
    return crypto.randomUUID().replace(/-/g, '');
}

/** A UUIDv7 without dashes, for the time `ms`, as the app writes activity
 *  ids. The feed is sorted by id, so a random id would put the row anywhere.
 *  Per RFC 9562 §5.7: 48 bits of time, the version, then random bits. */
export function timeOrderedHexId(ms: number): string {
    const random = crypto.randomUUID().replace(/-/g, '');
    const variant = ((Number.parseInt(random[16], 16) & 0x3) | 0x8).toString(
        16,
    );
    return `${ms.toString(16).padStart(12, '0')}7${random.slice(13, 16)}${variant}${random.slice(17)}`;
}

/** Mint a calendar feed token for a row inserted in raw SQL.
 *
 * `user` and `musician` both carry a unique, non-null one, and these inserts go
 * straight to SQLite — so the model's default never runs and the column has to
 * be filled here. Exported because the step files insert their own rows too.
 */
export function generateCalendarToken(): string {
    return crypto.randomBytes(32).toString('base64url');
}

/** A row id as the backend stores it: a UUID without its dashes. */
export function hexId(): string {
    return crypto.randomUUID().replace(/-/g, '');
}

/** Add a band with nobody in it, and return its id. Only the columns
 *  without a default are filled. */
export function insertBand(
    db: Database.Database,
    name: string,
    slug: string,
): string {
    const now = testNow().toISOString();
    const id = hexId();
    db.prepare(
        'INSERT INTO fanfare (id, name, slug, public_calendar_token, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)',
    ).run(id, name, slug, generateCalendarToken(), now, now);
    return id;
}

/** A code for the short link of a row inserted in raw SQL. Events, pieces,
 * setlists and announcements carry a unique, non-null one, which the model
 * makes. */
export function generateShareCode(): string {
    const alphabet =
        'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789';
    return Array.from(
        { length: 8 },
        () => alphabet[crypto.randomInt(alphabet.length)],
    ).join('');
}

// Private on purpose: this opens the shared database, not the per-worker one a
// step runs against. Helpers taking a `dbPath` must go through `new Database`.
/** Open a connection to the e2e SQLite database. */
function openDb(): Database.Database {
    return new Database(DB_PATH);
}

/** Get the main test fanfare slug (Test Fanfare). */
export function getFanfareSlug(): string {
    const db = openDb();
    const row = db
        .prepare("SELECT slug FROM fanfare WHERE name = 'Test Fanfare'")
        .get() as { slug: string };
    db.close();
    return row.slug;
}

/** Get slugs for both test fanfares (band A = first, band B = second). */
export function getBandSlugs(dbPath?: string): { a: string; b: string } {
    const db = dbPath ? new Database(dbPath) : openDb();
    const rows = db
        .prepare('SELECT slug FROM fanfare ORDER BY created_at ASC')
        .all() as { slug: string }[];
    db.close();
    return { a: rows[0].slug, b: rows[1].slug };
}

/** Resolve the "band A" / "band B" the multi-band scenarios speak of. */
export function bandSlugByLetter(dbPath: string, letter: string): string {
    const slugs = getBandSlugs(dbPath);
    return letter === 'B' ? slugs.b : slugs.a;
}

/** Get the name of a fanfare by slug. */
export function getFanfareName(dbPath: string, slug: string): string {
    const db = new Database(dbPath);
    const row = db
        .prepare('SELECT name FROM fanfare WHERE slug = ?')
        .get(slug) as { name: string };
    db.close();
    return row.name;
}

/** Create an event in the given fanfare. Returns the event ID. */
export function createEvent(
    dbPath: string,
    fanfareSlug: string,
    name: string,
    startISO: string,
    endISO: string | null = null,
    allDay = false,
): string {
    const db = new Database(dbPath);
    const fanfare = db
        .prepare('SELECT id FROM fanfare WHERE slug = ?')
        .get(fanfareSlug) as { id: string };
    const eventId = generateHexId();
    const now = testNow().toISOString();

    db.prepare(
        'INSERT INTO event (id, name, start_date, end_date, all_day, fanfare_id, event_type, confirmation_status, notified_complete, created_at, updated_at, share_code) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
    ).run(
        eventId,
        name,
        startISO,
        endISO,
        allDay ? 1 : 0,
        fanfare.id,
        'REHEARSAL',
        'CONFIRMED',
        1,
        now,
        now,
        generateShareCode(),
    );

    db.close();
    return eventId;
}

/** Get the musician ID for a user in a given fanfare. */
export function getMusicianId(
    dbPath: string,
    userEmail: string,
    fanfareSlug: string,
): string {
    const db = new Database(dbPath);
    const row = db
        .prepare(
            `SELECT m.id FROM musician m
		 JOIN user u ON m.user_id = u.id
		 JOIN fanfare f ON m.fanfare_id = f.id
		 WHERE u.email = ? AND f.slug = ?`,
        )
        .get(userEmail, fanfareSlug) as { id: string };
    db.close();
    return row.id;
}

/** Set a member's contact sharing flags in one band. */
export function setContactSharing(
    dbPath: string,
    userEmail: string,
    fanfareSlug: string,
    sharing: { email: boolean; phone: boolean },
): void {
    const db = new Database(dbPath);
    db.prepare(
        `UPDATE musician SET share_email = ?, share_phone = ?
		 WHERE user_id = (SELECT id FROM user WHERE email = ?)
		   AND fanfare_id = (SELECT id FROM fanfare WHERE slug = ?)`,
    ).run(sharing.email ? 1 : 0, sharing.phone ? 1 : 0, userEmail, fanfareSlug);
    db.close();
}

/** Set what a member wears or eats, leaving the fields not named alone: the two
 *  Givens that set them are written in either order and must not wipe each
 *  other. */
export function setLogistics(
    dbPath: string,
    userEmail: string,
    logistics: { cut?: string; size?: string; diet?: string | null },
): void {
    const columns: Record<string, string> = {
        cut: 'garment_cut',
        size: 'garment_size',
        diet: 'diet',
    };
    const entries = Object.entries(logistics).filter(
        ([, value]) => value !== undefined,
    );
    if (entries.length === 0) return;

    const db = new Database(dbPath);
    const assignments = entries
        .map(([key]) => `${columns[key]} = ?`)
        .join(', ');
    db.prepare(`UPDATE user SET ${assignments} WHERE email = ?`).run(
        ...entries.map(([, value]) => value),
        userEmail,
    );
    db.close();
}

/** Mark a member as having left the band, or bring them back. */
export function setMemberLeft(
    dbPath: string,
    userEmail: string,
    fanfareSlug: string,
    left: boolean,
): void {
    const db = new Database(dbPath);
    db.prepare(
        `UPDATE musician SET left_at = ?
		 WHERE user_id = (SELECT id FROM user WHERE email = ?)
		   AND fanfare_id = (SELECT id FROM fanfare WHERE slug = ?)`,
    ).run(left ? testNow().toISOString() : null, userEmail, fanfareSlug);
    db.close();
}

/** Add a user to a band as a plain member, unless they already belong to it. */
export function addBandMember(
    dbPath: string,
    userEmail: string,
    fanfareSlug: string,
): void {
    const db = new Database(dbPath);
    const user = db
        .prepare('SELECT id FROM user WHERE email = ?')
        .get(userEmail) as { id: string };
    const fanfare = db
        .prepare('SELECT id FROM fanfare WHERE slug = ?')
        .get(fanfareSlug) as { id: string };
    const existing = db
        .prepare('SELECT id FROM musician WHERE user_id = ? AND fanfare_id = ?')
        .get(user.id, fanfare.id);

    if (!existing) {
        const now = testNow().toISOString();
        db.prepare(
            `INSERT INTO musician (id, user_id, fanfare_id, role,
			 share_email, share_phone, calendar_token, created_at, updated_at)
			 VALUES (?, ?, ?, 'MEMBER', 1, 0, ?, ?, ?)`,
        ).run(
            generateHexId(),
            user.id,
            fanfare.id,
            generateCalendarToken(),
            now,
            now,
        );
    }

    db.close();
}

/** Grant or revoke a user's board seat in one band. */
export function setBoard(
    dbPath: string,
    userEmail: string,
    fanfareSlug: string,
    isBoard: boolean,
): void {
    const db = new Database(dbPath);
    db.prepare(
        `UPDATE musician SET role = ?
		 WHERE user_id = (SELECT id FROM user WHERE email = ?)
		   AND fanfare_id = (SELECT id FROM fanfare WHERE slug = ?)`,
    ).run(isBoard ? 'BOARD' : 'MEMBER', userEmail, fanfareSlug);
    db.close();
}

/** The per-band feature switches, in the order the settings page shows them. */
export const FEATURE_COLUMNS: Record<string, string> = {
    Announcements: 'announcements_enabled',
    Events: 'events_enabled',
    'Lineup requirements': 'playability_enabled',
    'Sheet music': 'partitions_enabled',
    Setlists: 'setlists_enabled',
    Expenses: 'expenses_enabled',
};

/** Turn one feature on or off for a band, by its settings-page label. */
export function setFeature(
    dbPath: string,
    fanfareSlug: string,
    label: string,
    enabled: boolean,
): void {
    const column = FEATURE_COLUMNS[label];
    if (!column) throw new Error(`Unknown section "${label}"`);
    const db = new Database(dbPath);
    db.prepare(`UPDATE fanfare SET ${column} = ? WHERE slug = ?`).run(
        enabled ? 1 : 0,
        fanfareSlug,
    );
    db.close();
}

/** Find an event by name in a band, or undefined. */
export function findEventId(
    dbPath: string,
    fanfareSlug: string,
    name: string,
): string | undefined {
    const db = new Database(dbPath);
    const row = db
        .prepare(
            'SELECT e.id FROM event e JOIN fanfare f ON f.id = e.fanfare_id WHERE f.slug = ? AND e.name = ?',
        )
        .get(fanfareSlug, name) as { id: string } | undefined;
    db.close();
    return row?.id;
}

/** Get the musician id of a user in a band, by the name the specs use. */
export function getMusicianIdByName(
    dbPath: string,
    userName: string,
    fanfareSlug: string,
): string {
    const db = new Database(dbPath);
    const row = db
        .prepare(
            `SELECT m.id FROM musician m
			 JOIN user u ON u.id = m.user_id
			 JOIN fanfare f ON f.id = m.fanfare_id
			 WHERE u.name = ? AND f.slug = ?`,
        )
        .get(userName, fanfareSlug) as { id: string };
    db.close();
    return row.id;
}

/** Drop every answer to an event, so a count assertion starts from zero. */
export function clearEventAnswers(dbPath: string, eventId: string): void {
    const db = new Database(dbPath);
    db.prepare('DELETE FROM attendance WHERE event_id = ?').run(eventId);
    db.close();
}

/**
 * Idempotently create an event with two pending expense claims (from the board
 * user) in the given fanfare. Used by the expenses feature; created per-test so
 * it does not pollute the shared base seed for other features.
 */
export function seedExpenseClaims(dbPath: string, fanfareSlug: string): void {
    const db = new Database(dbPath);
    const fanfare = db
        .prepare('SELECT id FROM fanfare WHERE slug = ?')
        .get(fanfareSlug) as {
        id: string;
    };
    // Both claims, and both still pending. The expenses feature reimburses "Gas"
    // and refuses "Toll" from the queue, so testing for one row's existence — or
    // even for one of them being pending — lets a later feature skip the seed and
    // then hunt for a claim the board has already settled.
    const pending = db
        .prepare(
            "SELECT COUNT(*) AS n FROM expense e JOIN event ev ON ev.id = e.event_id WHERE ev.fanfare_id = ? AND e.comment IN ('Gas', 'Toll') AND e.status = 'PENDING'",
        )
        .get(fanfare.id) as { n: number };
    if (pending.n === 2) {
        db.close();
        return;
    }
    // Settled leftovers from a previous scenario, cleared so re-seeding does not
    // stack a second festival next to the first.
    db.prepare(
        "DELETE FROM expense WHERE event_id IN (SELECT id FROM event WHERE fanfare_id = ? AND name = 'Expense Festival')",
    ).run(fanfare.id);
    db.prepare(
        "DELETE FROM event WHERE fanfare_id = ? AND name = 'Expense Festival'",
    ).run(fanfare.id);
    const musician = { id: boardMusicianId(db, fanfare.id) };
    const now = testNow().toISOString();
    const eventId = generateHexId();
    db.prepare(
        'INSERT INTO event (id, name, start_date, end_date, fanfare_id, event_type, confirmation_status, notified_complete, created_at, updated_at, share_code) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
    ).run(
        eventId,
        'Expense Festival',
        '2027-09-01T20:00:00Z',
        null,
        fanfare.id,
        'FESTIVAL',
        'CONFIRMED',
        1,
        now,
        now,
        generateShareCode(),
    );
    for (const [description, amount] of [
        ['Gas', 4200],
        ['Toll', 1100],
    ] as [string, number][]) {
        db.prepare(
            'INSERT INTO expense (id, event_id, musician_id, comment, amount, status, created_at, updated_at, fanfare_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
        ).run(
            generateHexId(),
            eventId,
            musician.id,
            description,
            amount,
            'PENDING',
            now,
            now,
            eventBand(db, eventId),
        );
    }
    db.close();
}

/** Give a musician a pending claim on a given event. */
export function seedClaimOnEvent(
    dbPath: string,
    fanfareSlug: string,
    userEmail: string,
    eventId: string,
    details: string,
): void {
    const db = new Database(dbPath);
    const musician = db
        .prepare(
            'SELECT m.id FROM musician m JOIN user u ON u.id = m.user_id JOIN fanfare f ON f.id = m.fanfare_id WHERE u.email = ? AND f.slug = ?',
        )
        .get(userEmail, fanfareSlug) as { id: string };
    const now = testNow().toISOString();
    db.prepare(
        'INSERT INTO expense (id, event_id, musician_id, comment, amount, status, created_at, updated_at, fanfare_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
    ).run(
        generateHexId(),
        eventId,
        musician.id,
        details,
        1250,
        'PENDING',
        now,
        now,
        eventBand(db, eventId),
    );
    db.close();
}

/** An event of the band to file a claim on: any will do, since the claim is
 *  what a scenario acts on. One is created when the band has none. */
function bandEventId(db: Database.Database, fanfareId: string): string {
    const event = db
        .prepare(
            'SELECT id FROM event WHERE fanfare_id = ? ORDER BY start_date LIMIT 1',
        )
        .get(fanfareId) as { id: string } | undefined;
    if (event) return event.id;
    const now = testNow().toISOString();
    const eventId = generateHexId();
    db.prepare(
        'INSERT INTO event (id, name, start_date, end_date, fanfare_id, event_type, confirmation_status, notified_complete, created_at, updated_at, share_code) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
    ).run(
        eventId,
        'Claim Host Gig',
        '2027-10-01T20:00:00Z',
        null,
        fanfareId,
        'FESTIVAL',
        'CONFIRMED',
        1,
        now,
        now,
        generateShareCode(),
    );
    return eventId;
}

/** The band of an event, which a claim records as its own. */
function eventBand(db: Database.Database, eventId: string): string {
    const row = db
        .prepare('SELECT fanfare_id FROM event WHERE id = ?')
        .get(eventId) as { fanfare_id: string };
    return row.fanfare_id;
}

/** Idempotently give a musician a pending claim of their own on any event. */
export function seedOwnClaim(
    dbPath: string,
    fanfareSlug: string,
    userEmail: string,
    description: string,
): void {
    const db = new Database(dbPath);
    const fanfare = db
        .prepare('SELECT id FROM fanfare WHERE slug = ?')
        .get(fanfareSlug) as { id: string };
    const pending = db
        .prepare(
            `SELECT 1 FROM expense e
			 JOIN event ev ON ev.id = e.event_id
			 JOIN musician m ON m.id = e.musician_id
			 JOIN user u ON u.id = m.user_id
			 WHERE ev.fanfare_id = ? AND u.email = ? AND e.comment = ? AND e.status = 'PENDING'`,
        )
        .get(fanfare.id, userEmail, description);
    if (pending) {
        db.close();
        return;
    }
    const musician = db
        .prepare(
            'SELECT m.id FROM musician m JOIN user u ON u.id = m.user_id WHERE u.email = ? AND m.fanfare_id = ?',
        )
        .get(userEmail, fanfare.id) as { id: string };
    const now = testNow().toISOString();
    db.prepare(
        'INSERT INTO expense (id, event_id, musician_id, comment, amount, status, created_at, updated_at, fanfare_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
    ).run(
        generateHexId(),
        bandEventId(db, fanfare.id),
        musician.id,
        description,
        1250,
        'PENDING',
        now,
        now,
        fanfare.id,
    );
    db.close();
}

/** The event whose claims the progress scenario counts. */
export const PART_SETTLED_EVENT = 'Half-Paid Gig';

/** Seed an event whose claims are half decided: one pending, one reimbursed and
 *  one settled for nothing. Its own event rather than a shared one, the whole
 *  point being a count no neighbouring scenario can move. A claim settled for
 *  nothing counts as processed too, so both are seeded. */
export function seedPartSettledEvent(
    dbPath: string,
    fanfareSlug: string,
): void {
    const db = new Database(dbPath);
    const fanfare = db
        .prepare('SELECT id FROM fanfare WHERE slug = ?')
        .get(fanfareSlug) as { id: string };
    const existing = db
        .prepare('SELECT id FROM event WHERE fanfare_id = ? AND name = ?')
        .get(fanfare.id, PART_SETTLED_EVENT) as { id: string } | undefined;
    if (existing) {
        db.close();
        return;
    }
    const musician = { id: boardMusicianId(db, fanfare.id) };
    const now = testNow().toISOString();
    const eventId = generateHexId();
    db.prepare(
        'INSERT INTO event (id, name, start_date, end_date, fanfare_id, event_type, confirmation_status, notified_complete, created_at, updated_at, share_code) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
    ).run(
        eventId,
        PART_SETTLED_EVENT,
        '2027-12-24T20:00:00Z',
        null,
        fanfare.id,
        'FESTIVAL',
        'CONFIRMED',
        1,
        now,
        now,
        generateShareCode(),
    );
    const claims: [string, number, string, number | null][] = [
        ['Still owed', 2500, 'PENDING', null],
        ['Already paid', 1800, 'REIMBURSED', 1800],
        ['Turned down', 9900, 'REIMBURSED', 0],
    ];
    for (const [description, amount, status, reimbursed] of claims) {
        db.prepare(
            'INSERT INTO expense (id, event_id, musician_id, comment, amount, status, reimbursed_amount, created_at, updated_at, fanfare_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
        ).run(
            generateHexId(),
            eventId,
            musician.id,
            description,
            amount,
            status,
            reimbursed,
            now,
            now,
            eventBand(db, eventId),
        );
    }
    db.close();
}

/** The former member the unsettled-departure scenario owes money to. */
export const DEPARTED_CLAIMANT_NAME = 'Quit Owedmember';

/** Seed a member who left the band while a claim of theirs was still pending.
 *  Nothing else in the app shows that debt: the roster drops them, and their
 *  contact details go with the membership. */
export function seedDepartedClaimant(
    dbPath: string,
    fanfareSlug: string,
): void {
    const db = new Database(dbPath);
    const fanfare = db
        .prepare('SELECT id FROM fanfare WHERE slug = ?')
        .get(fanfareSlug) as { id: string };
    const existing = db
        .prepare(
            `SELECT 1 FROM expense e
			 JOIN musician m ON m.id = e.musician_id
			 JOIN user u ON u.id = m.user_id
			 WHERE m.fanfare_id = ? AND u.name = ? AND e.status = 'PENDING'`,
        )
        .get(fanfare.id, DEPARTED_CLAIMANT_NAME);
    if (existing) {
        db.close();
        return;
    }
    const now = testNow().toISOString();
    const userId = generateHexId();
    const musicianId = generateHexId();
    db.prepare(
        `INSERT INTO user (id, name, email, phone, calendar_token, created_at, updated_at)
		 VALUES (?, ?, ?, NULL, ?, ?, ?)`,
    ).run(
        userId,
        DEPARTED_CLAIMANT_NAME,
        'departed@example.com',
        generateCalendarToken(),
        now,
        now,
    );
    db.prepare(
        `INSERT INTO musician (id, user_id, fanfare_id, role, left_at,
		 share_email, share_phone, calendar_token, created_at, updated_at)
		 VALUES (?, ?, ?, 'MEMBER', ?, 1, 0, ?, ?, ?)`,
    ).run(
        musicianId,
        userId,
        fanfare.id,
        now,
        generateCalendarToken(),
        now,
        now,
    );
    const event = db
        .prepare(
            'SELECT id FROM event WHERE fanfare_id = ? ORDER BY start_date LIMIT 1',
        )
        .get(fanfare.id) as { id: string };
    db.prepare(
        'INSERT INTO expense (id, event_id, musician_id, comment, amount, status, created_at, updated_at, fanfare_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
    ).run(
        generateHexId(),
        event.id,
        musicianId,
        'Van rental',
        7300,
        'PENDING',
        now,
        now,
        eventBand(db, event.id),
    );
    db.close();
}

/** Change the type of an event: a new one is a rehearsal. */
export function setEventType(
    dbPath: string,
    eventId: string,
    type: string,
): void {
    const db = new Database(dbPath);
    db.prepare('UPDATE event SET event_type = ? WHERE id = ?').run(
        type,
        eventId,
    );
    db.close();
}

/** Force an event's confirmation status. */
export function setEventStatus(
    dbPath: string,
    eventId: string,
    status: string,
): void {
    const db = new Database(dbPath);
    db.prepare('UPDATE event SET confirmation_status = ? WHERE id = ?').run(
        status,
        eventId,
    );
    db.close();
}

/** Put a musician on an event's organizer list, once. */
export function addEventOrganizer(
    dbPath: string,
    eventId: string,
    musicianId: string,
): void {
    const db = new Database(dbPath);
    const existing = db
        .prepare(
            'SELECT 1 FROM event_organizer WHERE event_id = ? AND musician_id = ?',
        )
        .get(eventId, musicianId);
    if (!existing) {
        db.prepare(
            'INSERT INTO event_organizer (id, event_id, musician_id, created_at, updated_at) VALUES (?, ?, ?, ?, ?)',
        ).run(
            generateHexId(),
            eventId,
            musicianId,
            testNow().toISOString(),
            testNow().toISOString(),
        );
    }
    db.close();
}

/** Set a user's identities outright, by the name the specs use.
 *
 * The identity scenarios each need a known starting point — one address, two, or
 * the other one — and they used to get it from whatever the previous scenario
 * had left. `null` clears the field. */
export function setUserIdentity(
    dbPath: string,
    userName: string,
    identity: { email: string | null; phone: string | null },
): void {
    const db = new Database(dbPath);
    db.prepare('UPDATE user SET email = ?, phone = ? WHERE name = ?').run(
        identity.email,
        identity.phone,
        userName,
    );
    db.close();
}

/** Leave a band's roster with exactly one pending invitation.
 *
 * Authoritative, not additive: an earlier scenario of the same file invites
 * someone too, and cancelling one of two invitations leaves the roster still
 * showing a pending section — so the scenario asserted nothing. */
export function seedPendingInvitation(
    dbPath: string,
    fanfareSlug: string,
    email: string,
): void {
    const db = new Database(dbPath);
    const fanfare = db
        .prepare('SELECT id FROM fanfare WHERE slug = ?')
        .get(fanfareSlug) as { id: string };
    db.prepare(
        'DELETE FROM invitation WHERE fanfare_id = ? AND resolved_at IS NULL',
    ).run(fanfare.id);
    const now = testNow().toISOString();
    let user = db.prepare('SELECT id FROM user WHERE email = ?').get(email) as
        | { id: string }
        | undefined;
    if (!user) {
        const userId = generateHexId();
        // An invited musician has no name until they accept, like the app leaves it.
        db.prepare(
            'INSERT INTO user (id, name, email, calendar_token, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)',
        ).run(userId, '', email, generateCalendarToken(), now, now);
        user = { id: userId };
    }
    db.prepare(
        `INSERT INTO invitation (id, kind, fanfare_id, user_id, identifier, role, expires_at, created_at, updated_at)
		 VALUES (?, 'BAND', ?, ?, ?, 'MEMBER', ?, ?, ?)`,
    ).run(
        generateHexId(),
        fanfare.id,
        user.id,
        // The only identity a pending invitation shows, so the seed has to carry
        // it or the row reads "New user" where the app would show the address.
        email,
        invitationExpiry(),
        now,
        now,
    );
    db.close();
}

// EN labels for the fixed instrument catalog, mirroring the frontend paraglide
// messages so e2e assertions match the localized UI.
const LABEL_BY_KIND: Record<string, string> = {
    CLARINET: 'Clarinet',
    FLUTE: 'Flute',
    SAX_SOPRANO: 'Soprano saxophone',
    SAX_ALTO: 'Alto saxophone',
    SAX_TENOR: 'Tenor saxophone',
    SAX_BARITONE: 'Baritone saxophone',
    TRUMPET: 'Trumpet',
    TROMBONE: 'Trombone',
    EUPHONIUM: 'Euphonium',
    TUBA: 'Tuba',
    SOUSAPHONE: 'Sousaphone',
    BANJO: 'Banjo',
    DRUMS: 'Drums',
    BASS_DRUM: 'Bass drum',
    SNARE_DRUM: 'Snare drum',
    PERCUSSION: 'Percussion',
    CONDUCTOR: 'Conductor',
};

/** Get the primary instrument label (localized EN) of a user in a fanfare. */
export function getPrimaryInstrumentName(
    dbPath: string,
    userEmail: string,
    fanfareSlug: string,
): string {
    const db = new Database(dbPath);
    const row = db
        .prepare(
            `SELECT i.kind FROM musician m
		 JOIN user u ON m.user_id = u.id
		 JOIN fanfare f ON m.fanfare_id = f.id
		 JOIN instrument i ON i.id = m.primary_instrument_id
		 WHERE u.email = ? AND f.slug = ?`,
        )
        .get(userEmail, fanfareSlug) as { kind: string };
    db.close();
    return LABEL_BY_KIND[row.kind] ?? row.kind;
}

function insertPiece(
    db: Database.Database,
    fanfareId: string,
    title: string,
    composer: string,
    instrumentKinds: string[],
): void {
    const now = testNow().toISOString();
    const pieceId = generateHexId();
    db.prepare(
        'INSERT INTO piece (id, fanfare_id, title, composer, created_at, updated_at, share_code) VALUES (?, ?, ?, ?, ?, ?, ?)',
    ).run(pieceId, fanfareId, title, composer, now, now, generateShareCode());
    for (const kind of instrumentKinds) {
        const instrument = db
            .prepare(
                'SELECT id FROM instrument WHERE fanfare_id = ? AND kind = ?',
            )
            .get(fanfareId, kind) as { id: string } | undefined;
        if (!instrument) continue;
        const label = LABEL_BY_KIND[kind] ?? kind;
        const partId = generateHexId();
        const filename = `piece-${pieceId}-${kind.toLowerCase()}.pdf`;
        writeFileSync(
            path.join(workerUploadDirs(db.name).private, filename),
            MINIMAL_PDF,
        );
        db.prepare(
            'INSERT INTO part (id, piece_id, filename, original_name, content_type, size, label, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
        ).run(
            partId,
            pieceId,
            filename,
            `${title} - ${label}.pdf`,
            'application/pdf',
            MINIMAL_PDF.length,
            label,
            now,
            now,
        );
        db.prepare(
            'INSERT INTO part_instrument (part_id, instrument_id) VALUES (?, ?)',
        ).run(partId, instrument.id);
    }
    // A download-only conductor score, common to the whole band.
    const attachmentId = generateHexId();
    const attachmentFilename = `piece-${pieceId}-att-conductor.mscz`;
    writeFileSync(
        path.join(workerUploadDirs(db.name).private, attachmentFilename),
        Buffer.from(`MSCZ ${title}`),
    );
    db.prepare(
        'INSERT INTO piece_attachment (id, piece_id, filename, original_name, content_type, created_at) VALUES (?, ?, ?, ?, ?, ?)',
    ).run(
        attachmentId,
        pieceId,
        attachmentFilename,
        `${title} - Conductor.mscz`,
        'application/octet-stream',
        now,
    );
}

/**
 * Idempotently create the "Caravan" piece, with parts for several instruments.
 * Credited to nobody, which is what the "shows when it arrived" scenario reads.
 */
export function seedSheetMusic(dbPath: string, fanfareSlug: string): void {
    const db = new Database(dbPath);
    const fanfare = db
        .prepare('SELECT id FROM fanfare WHERE slug = ?')
        .get(fanfareSlug) as { id: string };
    if (
        db
            .prepare(
                "SELECT 1 FROM piece WHERE fanfare_id = ? AND title = 'Caravan'",
            )
            .get(fanfare.id)
    ) {
        db.close();
        return;
    }
    insertPiece(db, fanfare.id, 'Caravan', 'Duke Ellington', [
        'TRUMPET',
        'TROMBONE',
        'TUBA',
    ]);
    db.close();
}

/**
 * Give a piece a part for an instrument, by its English label. An instrument
 * the band does not have joins it off the line-up, as an upload would add it.
 * Idempotent: a piece that already has such a part is left alone.
 */
export function seedPartFor(
    dbPath: string,
    fanfareSlug: string,
    title: string,
    label: string,
): void {
    const kind = Object.entries(LABEL_BY_KIND).find(
        ([, l]) => l === label,
    )?.[0];
    if (!kind) throw new Error(`No instrument "${label}"`);
    const db = new Database(dbPath);
    const fanfare = db
        .prepare('SELECT id FROM fanfare WHERE slug = ?')
        .get(fanfareSlug) as { id: string };
    const piece = db
        .prepare('SELECT id FROM piece WHERE fanfare_id = ? AND title = ?')
        .get(fanfare.id, title) as { id: string };
    let instrument = db
        .prepare('SELECT id FROM instrument WHERE fanfare_id = ? AND kind = ?')
        .get(fanfare.id, kind) as { id: string } | undefined;
    if (!instrument) {
        instrument = { id: generateHexId() };
        const now = testNow().toISOString();
        db.prepare(
            'INSERT INTO instrument (id, fanfare_id, kind, position, on_line_up, created_at, updated_at) VALUES (?, ?, ?, 99, 0, ?, ?)',
        ).run(instrument.id, fanfare.id, kind, now, now);
    }
    const linked = db
        .prepare(
            'SELECT 1 FROM part_instrument JOIN part ON part.id = part_instrument.part_id WHERE part.piece_id = ? AND part_instrument.instrument_id = ?',
        )
        .get(piece.id, instrument.id);
    if (!linked) {
        const now = testNow().toISOString();
        const partId = generateHexId();
        const filename = `piece-${piece.id}-${kind.toLowerCase()}.pdf`;
        writeFileSync(
            path.join(workerUploadDirs(dbPath).private, filename),
            MINIMAL_PDF,
        );
        db.prepare(
            'INSERT INTO part (id, piece_id, filename, original_name, content_type, size, label, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
        ).run(
            partId,
            piece.id,
            filename,
            `${title} - ${label}.pdf`,
            'application/pdf',
            MINIMAL_PDF.length,
            label,
            now,
            now,
        );
        db.prepare(
            'INSERT INTO part_instrument (part_id, instrument_id) VALUES (?, ?)',
        ).run(partId, instrument.id);
    }
    db.close();
}

/** The next free slot in a piece's credit order. */
function nextArrangerPosition(db: Database.Database, pieceId: string): number {
    const row = db
        .prepare('SELECT COUNT(*) AS n FROM piece_arranger WHERE piece_id = ?')
        .get(pieceId) as { n: number };
    return row.n;
}

/** Credit a band member for a piece, by the name the specs use. */
export function seedPieceArrangerMember(
    dbPath: string,
    fanfareSlug: string,
    title: string,
    userName: string,
): void {
    const db = new Database(dbPath);
    const piece = db
        .prepare(
            'SELECT p.id FROM piece p JOIN fanfare f ON f.id = p.fanfare_id WHERE f.slug = ? AND p.title = ?',
        )
        .get(fanfareSlug, title) as { id: string };
    const musician = db
        .prepare(
            `SELECT m.id FROM musician m
			 JOIN user u ON u.id = m.user_id
			 JOIN fanfare f ON f.id = m.fanfare_id
			 WHERE f.slug = ? AND u.name = ?`,
        )
        .get(fanfareSlug, userName) as { id: string };
    db.prepare(
        'INSERT INTO piece_arranger (id, piece_id, position, musician_id) VALUES (?, ?, ?, ?)',
    ).run(
        generateHexId(),
        piece.id,
        nextArrangerPosition(db, piece.id),
        musician.id,
    );
    db.close();
}

/** Credit somebody from outside the band for a piece. */
export function seedPieceArrangerName(
    dbPath: string,
    fanfareSlug: string,
    title: string,
    name: string,
): void {
    const db = new Database(dbPath);
    const piece = db
        .prepare(
            'SELECT p.id FROM piece p JOIN fanfare f ON f.id = p.fanfare_id WHERE f.slug = ? AND p.title = ?',
        )
        .get(fanfareSlug, title) as { id: string };
    db.prepare(
        'INSERT INTO piece_arranger (id, piece_id, position, name) VALUES (?, ?, ?, ?)',
    ).run(generateHexId(), piece.id, nextArrangerPosition(db, piece.id), name);
    db.close();
}

/** Idempotently create a piece added by the member user, with a part for each
 *  of the given desks. */
function seedMemberPieceWithDesks(
    dbPath: string,
    fanfareSlug: string,
    title: string,
    instrumentKinds: string[],
): void {
    const db = new Database(dbPath);
    const fanfare = db
        .prepare('SELECT id FROM fanfare WHERE slug = ?')
        .get(fanfareSlug) as { id: string };
    if (
        db
            .prepare('SELECT 1 FROM piece WHERE fanfare_id = ? AND title = ?')
            .get(fanfare.id, title)
    ) {
        db.close();
        return;
    }
    insertPiece(db, fanfare.id, title, 'Miriam Makeba', instrumentKinds);
    db.close();
}

/** Idempotently create a piece added by the member user. */
export function seedMemberPiece(
    dbPath: string,
    fanfareSlug: string,
    title: string,
): void {
    seedMemberPieceWithDesks(dbPath, fanfareSlug, title, [
        'TROMBONE',
        'TRUMPET',
    ]);
}

/** A piece with no part at all: it carries only its conductor score, so no desk
 *  has anything to read and the reader has nothing to show. */
export function seedPartlessPiece(
    dbPath: string,
    fanfareSlug: string,
    title: string,
): void {
    seedMemberPieceWithDesks(dbPath, fanfareSlug, title, []);
}

/** Say whether an event provides a meal. */
export function setEventMeal(
    dbPath: string,
    eventId: string,
    provided: boolean,
): void {
    const db = new Database(dbPath);
    db.prepare('UPDATE event SET meal_provided = ? WHERE id = ?').run(
        provided ? 1 : 0,
        eventId,
    );
    db.close();
}

/** Set an event's notes, which the whole band reads. */
export function setEventNotes(
    dbPath: string,
    eventId: string,
    notes: string,
): void {
    const db = new Database(dbPath);
    db.prepare('UPDATE event SET notes = ? WHERE id = ?').run(notes, eventId);
    db.close();
}

/** Set an event's private notes, which only the board and its organizers read. */
export function setEventPrivateNotes(
    dbPath: string,
    eventId: string,
    notes: string,
): void {
    const db = new Database(dbPath);
    db.prepare('UPDATE event SET private_notes = ? WHERE id = ?').run(
        notes,
        eventId,
    );
    db.close();
}

/** Set attendance for a musician on an event. */
export function setAttendanceDirectly(
    dbPath: string,
    musicianId: string,
    eventId: string,
    status: string,
): void {
    const db = new Database(dbPath);
    const id = generateHexId();
    const now = testNow().toISOString();
    db.prepare(
        'INSERT INTO attendance (id, musician_id, event_id, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)',
    ).run(id, musicianId, eventId, status, now, now);
    db.close();
}

/** Seed a non-board member if not already present. */
export function ensureNonBoardUser(): void {
    const db = openDb();

    const existing = db
        .prepare("SELECT id FROM user WHERE email = 'member@example.com'")
        .get();
    if (existing) {
        db.close();
        return;
    }

    const fanfare = db.prepare('SELECT id FROM fanfare LIMIT 1').get() as {
        id: string;
    };
    const instrument = db
        .prepare("SELECT id FROM instrument WHERE kind = 'TROMBONE' LIMIT 1")
        .get() as { id: string };

    const userId = generateHexId();
    const musicianId = generateHexId();
    const now = testNow().toISOString();

    db.prepare(
        'INSERT INTO user (id, name, email, phone, calendar_token, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)',
    ).run(
        userId,
        'Regular Member',
        'member@example.com',
        '+33600000001',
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
        instrument.id,
        'MEMBER',
        generateCalendarToken(),
        now,
        now,
    );

    db.close();
}

/** Create an empty setlist. Returns the setlist ID. */
export function createSetlist(
    dbPath: string,
    fanfareSlug: string,
    name: string,
): string {
    const db = new Database(dbPath);
    const fanfare = db
        .prepare('SELECT id FROM fanfare WHERE slug = ?')
        .get(fanfareSlug) as { id: string };
    const id = generateHexId();
    const now = testNow().toISOString();
    db.prepare(
        'INSERT INTO setlist (id, fanfare_id, name, created_at, updated_at, share_code) VALUES (?, ?, ?, ?, ?, ?)',
    ).run(id, fanfare.id, name, now, now, generateShareCode());
    db.close();
    return id;
}

/** Look up a setlist ID by name in a fanfare. */
export function getSetlistId(
    dbPath: string,
    fanfareSlug: string,
    name: string,
): string {
    const db = new Database(dbPath);
    const row = db
        .prepare(
            'SELECT s.id FROM setlist s JOIN fanfare f ON f.id = s.fanfare_id WHERE f.slug = ? AND s.name = ?',
        )
        .get(fanfareSlug, name) as { id: string };
    db.close();
    return row.id;
}

/** Append a tune (by piece title) to a setlist at the next position. */
export function addSetlistTune(
    dbPath: string,
    fanfareSlug: string,
    setlistId: string,
    title: string,
): void {
    const db = new Database(dbPath);
    const fanfare = db
        .prepare('SELECT id FROM fanfare WHERE slug = ?')
        .get(fanfareSlug) as { id: string };
    const piece = db
        .prepare('SELECT id FROM piece WHERE fanfare_id = ? AND title = ?')
        .get(fanfare.id, title) as { id: string };
    const maxRow = db
        .prepare(
            'SELECT COALESCE(MAX(position), -1) AS m FROM setlist_item WHERE setlist_id = ?',
        )
        .get(setlistId) as { m: number };
    db.prepare(
        'INSERT INTO setlist_item (id, setlist_id, piece_id, position, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)',
    ).run(
        generateHexId(),
        setlistId,
        piece.id,
        maxRow.m + 1,
        testNow().toISOString(),
        testNow().toISOString(),
    );
    db.close();
}

/** Attach a setlist to an event at the next position. */
export function attachSetlist(
    dbPath: string,
    eventId: string,
    setlistId: string,
): void {
    const db = new Database(dbPath);
    const maxRow = db
        .prepare(
            'SELECT COALESCE(MAX(position), -1) AS m FROM event_setlist WHERE event_id = ?',
        )
        .get(eventId) as { m: number };
    db.prepare(
        'INSERT INTO event_setlist (id, event_id, setlist_id, position, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)',
    ).run(
        generateHexId(),
        eventId,
        setlistId,
        maxRow.m + 1,
        testNow().toISOString(),
        testNow().toISOString(),
    );
    db.close();
}

/** Set a musician's role in one band, by their user name (MEMBER, BOARD or GUEST).
 *
 * Scoped to a band on purpose: the same user plays in several, with a different
 * role in each — the board member of Test Fanfare is a plain member of Band B,
 * and the aggregated views are built on exactly that asymmetry. An unscoped
 * UPDATE promoted them everywhere and left the roster wrong for every later
 * feature on that worker. */
export function setMusicianRole(
    dbPath: string,
    userName: string,
    fanfareSlug: string,
    role: string,
): void {
    const db = new Database(dbPath);
    db.prepare(
        'UPDATE musician SET role = ? WHERE fanfare_id = (SELECT id FROM fanfare WHERE slug = ?) AND user_id = (SELECT id FROM user WHERE name = ?)',
    ).run(role, fanfareSlug, userName);
    db.close();
}

/** The account the closed-account scenario anonymizes, and the name it used to
 *  publish under. The payload below is written the way the app used to write
 *  it — with the name copied in — so the scenario fails on a feed that serves
 *  the payload back instead of resolving the name from the account. */
export const CLOSED_ACCOUNT_FORMER_NAME = 'Gwen Formermember';
const CLOSED_ACCOUNT_ANNOUNCEMENT = 'Closing-time notice';

/** Seed an anonymized account that still has an activity to its name. */
export function seedClosedAccountActivity(
    dbPath: string,
    fanfareSlug: string,
): void {
    const db = new Database(dbPath);
    const fanfare = db
        .prepare('SELECT id FROM fanfare WHERE slug = ?')
        .get(fanfareSlug) as { id: string };
    const now = testNow().toISOString();
    const userId = generateHexId();

    // A closed account keeps its row under the anonymous name, with its
    // membership severed — what close_account leaves behind.
    db.prepare(
        `INSERT INTO user (id, name, email, phone, calendar_token, created_at, updated_at)
		 VALUES (?, 'Deleted user', NULL, NULL, ?, ?, ?)`,
    ).run(userId, generateCalendarToken(), now, now);
    db.prepare(
        `INSERT INTO musician (id, user_id, fanfare_id, role, left_at,
		 share_email, share_phone, calendar_token, created_at, updated_at)
		 VALUES (?, ?, ?, 'MEMBER', ?, 1, 0, ?, ?, ?)`,
    ).run(
        generateHexId(),
        userId,
        fanfare.id,
        now,
        generateCalendarToken(),
        now,
        now,
    );
    db.prepare(
        `INSERT INTO activity (id, fanfare_id, actor_id, type, payload, visibility, created_at)
		 VALUES (?, ?, ?, 'ANNOUNCEMENT_PUBLISHED', ?, 'ALL', ?)`,
    ).run(
        timeOrderedHexId(Date.parse(now)),
        fanfare.id,
        userId,
        JSON.stringify({
            actor_name: CLOSED_ACCOUNT_FORMER_NAME,
            subject: CLOSED_ACCOUNT_ANNOUNCEMENT,
            excerpt: 'Goodbye all',
        }),
        now,
    );
    db.close();
}

/** The last OTP code sent to an identifier. Throws when none was sent. */
export function latestOtpCode(dbPath: string, identifier: string): string {
    const db = new Database(dbPath);
    const row = db
        .prepare(
            'SELECT code FROM otp_code WHERE identifier = ? ORDER BY created_at DESC LIMIT 1',
        )
        .get(identifier) as { code: string } | undefined;
    db.close();
    if (!row) {
        throw new Error(`No OTP code found for ${identifier}`);
    }
    return row.code;
}

/** Mark a piece as one the band plays, or no longer plays. */
export function setPieceActive(
    dbPath: string,
    fanfareSlug: string,
    title: string,
    active: boolean,
): void {
    const db = new Database(dbPath);
    db.prepare(
        'UPDATE piece SET is_active = ? WHERE title = ? AND fanfare_id = (SELECT id FROM fanfare WHERE slug = ?)',
    ).run(active ? 1 : 0, title, fanfareSlug);
    db.close();
}

/** Mark a setlist as one the band plays, or no longer plays. */
export function setSetlistActive(
    dbPath: string,
    fanfareSlug: string,
    name: string,
    active: boolean,
): void {
    const db = new Database(dbPath);
    db.prepare(
        'UPDATE setlist SET is_active = ? WHERE name = ? AND fanfare_id = (SELECT id FROM fanfare WHERE slug = ?)',
    ).run(active ? 1 : 0, name, fanfareSlug);
    db.close();
}

/** Credit a piece to a composer. */
export function setPieceComposer(
    dbPath: string,
    fanfareSlug: string,
    title: string,
    composer: string,
): void {
    const db = new Database(dbPath);
    db.prepare(
        'UPDATE piece SET composer = ? WHERE title = ? AND fanfare_id = (SELECT id FROM fanfare WHERE slug = ?)',
    ).run(composer, title, fanfareSlug);
    db.close();
}

/** Publish an announcement in a band as one of its members; returns its id. */
export function seedAnnouncement(
    dbPath: string,
    fanfareSlug: string,
    authorEmail: string,
    title: string,
): string {
    const authorId = getMusicianId(dbPath, authorEmail, fanfareSlug);
    const db = new Database(dbPath);
    const fanfare = db
        .prepare('SELECT id FROM fanfare WHERE slug = ?')
        .get(fanfareSlug) as { id: string };
    const id = generateHexId();
    const now = testNow().toISOString();
    db.prepare(
        'INSERT INTO announcement (id, fanfare_id, author_id, title, content, created_at, updated_at, share_code) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
    ).run(
        id,
        fanfare.id,
        authorId,
        title,
        `${title}.`,
        now,
        now,
        generateShareCode(),
    );
    db.close();
    return id;
}

/** File a pending expense claim for a member, on an event of its own; returns
 *  the claim's id. The event is named after the claim, for the cleanup. */
export function seedMemberExpense(
    dbPath: string,
    fanfareSlug: string,
    memberEmail: string,
    description: string,
): string {
    const musicianId = getMusicianId(dbPath, memberEmail, fanfareSlug);
    const db = new Database(dbPath);
    const fanfare = db
        .prepare('SELECT id FROM fanfare WHERE slug = ?')
        .get(fanfareSlug) as { id: string };
    const now = testNow().toISOString();
    const eventId = generateHexId();
    db.prepare(
        'INSERT INTO event (id, name, start_date, end_date, fanfare_id, event_type, confirmation_status, notified_complete, created_at, updated_at, share_code) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
    ).run(
        eventId,
        description,
        '2027-09-15T20:00:00Z',
        null,
        fanfare.id,
        'FESTIVAL',
        'CONFIRMED',
        1,
        now,
        now,
        generateShareCode(),
    );
    const id = generateHexId();
    db.prepare(
        'INSERT INTO expense (id, event_id, musician_id, comment, amount, status, created_at, updated_at, fanfare_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
    ).run(
        id,
        eventId,
        musicianId,
        description,
        2500,
        'PENDING',
        now,
        now,
        eventBand(db, eventId),
    );
    db.close();
    return id;
}

/**
 * Take a band's cover back. `read_only` also dates its creation far enough
 * back for its free months to be over; `free` leaves it in them.
 */
export function setBandCover(
    dbPath: string,
    fanfareSlug: string,
    state: 'read_only' | 'free',
): void {
    const db = new Database(dbPath);
    db.prepare(
        'DELETE FROM band_cover WHERE fanfare_id = (SELECT id FROM fanfare WHERE slug = ?)',
    ).run(fanfareSlug);
    if (state === 'read_only') {
        db.prepare('UPDATE fanfare SET created_at = ? WHERE slug = ?').run(
            '2019-01-01 00:00:00.000000',
            fanfareSlug,
        );
    }
    db.close();
}

/** When the band was created. */
export function bandCreatedAt(dbPath: string, fanfareSlug: string): Date {
    const db = new Database(dbPath, { readonly: true });
    const row = db
        .prepare('SELECT created_at FROM fanfare WHERE slug = ?')
        .get(fanfareSlug) as { created_at: string };
    db.close();
    // The column holds naive UTC.
    return new Date(`${row.created_at.replace(' ', 'T').slice(0, 23)}Z`);
}

/** Date a band's creation some days back, keeping its cover. */
export function setBandAge(
    dbPath: string,
    fanfareSlug: string,
    days: number,
): void {
    const created = new Date(testNowMs() - days * 24 * 60 * 60 * 1000);
    // The column holds naive UTC, as the backend's TZDateTime writes it.
    const value = created.toISOString().replace('T', ' ').replace('Z', '000');
    const db = new Database(dbPath);
    db.prepare('UPDATE fanfare SET created_at = ? WHERE slug = ?').run(
        value,
        fanfareSlug,
    );
    db.close();
}

/** Give the band a category with the share it reimburses, or set the share of
 *  the one it has. */
export function seedExpenseCategory(
    dbPath: string,
    fanfareSlug: string,
    name: string,
    rate: number,
): void {
    const db = new Database(dbPath);
    upsertCategory(db, fanfareId(db, fanfareSlug), name, rate);
    db.close();
}

/** Add a category, or set the share of the one by that name. Returns its id. */
function upsertCategory(
    db: Database.Database,
    bandId: string,
    name: string,
    rate: number,
): string {
    const now = testNow().toISOString();
    const existing = db
        .prepare(
            'SELECT id FROM expense_category WHERE fanfare_id = ? AND name = ?',
        )
        .get(bandId, name) as { id: string } | undefined;
    if (existing) {
        db.prepare(
            'UPDATE expense_category SET rate = ?, updated_at = ? WHERE id = ?',
        ).run(rate, now, existing.id);
        return existing.id;
    }
    const id = generateHexId();
    db.prepare(
        'INSERT INTO expense_category (id, fanfare_id, name, rate, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)',
    ).run(id, bandId, name, rate, now, now);
    return id;
}

/** Give the board user a pending claim in a category, with the category at the
 *  given share. The claim's details tell it apart in the lists. Each call adds
 *  a claim: the database is restored before each scenario. */
export function seedCategoryClaim(
    dbPath: string,
    fanfareSlug: string,
    claim: { details: string; amount: number; category: string; rate: number },
): void {
    const db = new Database(dbPath);
    const bandId = fanfareId(db, fanfareSlug);
    const categoryId = upsertCategory(db, bandId, claim.category, claim.rate);
    const musician = { id: boardMusicianId(db, bandId) };
    const now = testNow().toISOString();
    db.prepare(
        'INSERT INTO expense (id, event_id, musician_id, category_id, comment, amount, status, created_at, updated_at, fanfare_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
    ).run(
        generateHexId(),
        bandEventId(db, bandId),
        musician.id,
        categoryId,
        claim.details,
        claim.amount,
        'PENDING',
        now,
        now,
        bandId,
    );
    db.close();
}

/** The id of a band, from its slug. */
function fanfareId(db: Database.Database, fanfareSlug: string): string {
    const fanfare = db
        .prepare('SELECT id FROM fanfare WHERE slug = ?')
        .get(fanfareSlug) as { id: string };
    return fanfare.id;
}

/** Set the language a user's texts are written in, as their profile would. */
export function setUserLocale(
    dbPath: string,
    email: string,
    locale: string,
): void {
    const db = new Database(dbPath);
    db.prepare('UPDATE user SET locale = ? WHERE email = ?').run(locale, email);
    db.close();
}

/** The musician the seeded claims belong to: the board user. */
function boardMusicianId(db: Database.Database, bandId: string): string {
    const row = db
        .prepare(
            "SELECT m.id FROM musician m JOIN user u ON m.user_id = u.id WHERE u.email = 'existing@example.com' AND m.fanfare_id = ?",
        )
        .get(bandId) as { id: string };
    return row.id;
}

/** Seed a pending claim for a purchase outside any event, dated today. */
export function seedNoEventClaim(
    dbPath: string,
    fanfareSlug: string,
    description: string,
): void {
    const db = new Database(dbPath);
    const fanfare = db
        .prepare('SELECT id FROM fanfare WHERE slug = ?')
        .get(fanfareSlug) as { id: string };
    const now = testNow().toISOString();
    db.prepare(
        'INSERT INTO expense (id, fanfare_id, event_id, spent_on, musician_id, comment, amount, status, created_at, updated_at) VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, ?)',
    ).run(
        generateHexId(),
        fanfare.id,
        now.slice(0, 10),
        boardMusicianId(db, fanfare.id),
        description,
        1990,
        'PENDING',
        now,
        now,
    );
    db.close();
}

/** Seed a past event of its own with one reimbursed claim. */
export function seedPastEventClaim(
    dbPath: string,
    fanfareSlug: string,
    eventName: string,
    description: string,
): void {
    const db = new Database(dbPath);
    const fanfare = db
        .prepare('SELECT id FROM fanfare WHERE slug = ?')
        .get(fanfareSlug) as { id: string };
    const now = testNow().toISOString();
    const eventId = generateHexId();
    db.prepare(
        'INSERT INTO event (id, name, start_date, end_date, fanfare_id, event_type, confirmation_status, notified_complete, created_at, updated_at, share_code) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
    ).run(
        eventId,
        eventName,
        '2025-03-15T19:00:00Z',
        null,
        fanfare.id,
        'CONTRACT',
        'CONFIRMED',
        1,
        now,
        now,
        generateShareCode(),
    );
    db.prepare(
        'INSERT INTO expense (id, fanfare_id, event_id, musician_id, comment, amount, status, reimbursed_amount, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
    ).run(
        generateHexId(),
        fanfare.id,
        eventId,
        boardMusicianId(db, fanfare.id),
        description,
        3200,
        'REIMBURSED',
        3200,
        now,
        now,
    );
    db.close();
}

/** The id of a band's event, by its name. */
export function eventIdByName(
    dbPath: string,
    fanfareSlug: string,
    name: string,
): string {
    const db = new Database(dbPath);
    const row = db
        .prepare(
            'SELECT e.id FROM event e JOIN fanfare f ON f.id = e.fanfare_id WHERE f.slug = ? AND e.name = ?',
        )
        .get(fanfareSlug, name) as { id: string };
    db.close();
    return row.id;
}

/** Give a piece a duration in seconds, or take it away with null. */
export function setPieceDuration(
    dbPath: string,
    fanfareSlug: string,
    title: string,
    seconds: number | null,
): void {
    const db = new Database(dbPath);
    db.prepare(
        'UPDATE piece SET duration_seconds = ? WHERE title = ? AND fanfare_id = (SELECT id FROM fanfare WHERE slug = ?)',
    ).run(seconds, title, fanfareSlug);
    db.close();
}

/** Put events of a band in a new group of events, and return its id. */
export function createEventGroup(
    dbPath: string,
    fanfareSlug: string,
    name: string,
    eventIds: string[],
): string {
    const db = new Database(dbPath);
    const fanfare = db
        .prepare('SELECT id FROM fanfare WHERE slug = ?')
        .get(fanfareSlug) as { id: string };
    const groupId = generateHexId();
    const now = testNow().toISOString();
    db.prepare(
        'INSERT INTO event_group (id, fanfare_id, name, created_at, updated_at) VALUES (?, ?, ?, ?, ?)',
    ).run(groupId, fanfare.id, name, now, now);
    const join = db.prepare('UPDATE event SET group_id = ? WHERE id = ?');
    for (const eventId of eventIds) join.run(groupId, eventId);
    db.close();
    return groupId;
}

/** The id of a band's group of events, or null when there is none. */
export function findEventGroupId(
    dbPath: string,
    fanfareSlug: string,
    name: string,
): string | null {
    const db = new Database(dbPath);
    const row = db
        .prepare(
            `SELECT g.id FROM event_group g JOIN fanfare f ON f.id = g.fanfare_id
             WHERE f.slug = ? AND g.name = ?`,
        )
        .get(fanfareSlug, name) as { id: string } | undefined;
    db.close();
    return row?.id ?? null;
}

/** A musician's answer to an event, or null when they gave none. */
export function answerOf(
    dbPath: string,
    musicianId: string,
    eventId: string,
): string | null {
    const db = new Database(dbPath);
    const row = db
        .prepare(
            'SELECT status FROM attendance WHERE musician_id = ? AND event_id = ?',
        )
        .get(musicianId, eventId) as { status: string } | undefined;
    db.close();
    return row?.status ?? null;
}

/** Set the notes and private notes of a band's group of events. */
export function setGroupNotes(
    dbPath: string,
    groupId: string,
    notes: string,
    privateNotes: string,
): void {
    const db = new Database(dbPath);
    db.prepare(
        'UPDATE event_group SET notes = ?, private_notes = ? WHERE id = ?',
    ).run(notes, privateNotes, groupId);
    db.close();
}

/** Attach a file row to a group of events. The file itself is not stored. */
export function addGroupAttachment(
    dbPath: string,
    groupId: string,
    originalName: string,
): void {
    const db = new Database(dbPath);
    const now = testNow().toISOString();
    db.prepare(
        'INSERT INTO event_group_attachment (id, group_id, filename, original_name, content_type, position, created_at, updated_at) VALUES (?, ?, ?, ?, ?, 0, ?, ?)',
    ).run(
        generateHexId(),
        groupId,
        `group-${groupId}-${generateHexId().slice(0, 8)}.pdf`,
        originalName,
        'application/pdf',
        now,
        now,
    );
    db.close();
}

/** Make a musician an organizer of a group of events. */
export function addGroupOrganizer(
    dbPath: string,
    groupId: string,
    musicianId: string,
): void {
    const db = new Database(dbPath);
    const now = testNow().toISOString();
    db.prepare(
        'INSERT INTO event_group_organizer (id, group_id, musician_id, created_at, updated_at) VALUES (?, ?, ?, ?, ?)',
    ).run(generateHexId(), groupId, musicianId, now, now);
    db.close();
}

/** Seed an invitation into the band that nobody answered in time, two days
 *  ago, as the hourly sweep leaves it. */
export function seedLapsedInvitation(
    dbPath: string,
    fanfareSlug: string,
    email: string,
): void {
    const db = new Database(dbPath);
    try {
        const fanfare = db
            .prepare('SELECT id FROM fanfare WHERE slug = ?')
            .get(fanfareSlug) as { id: string };
        const day = 86_400_000;
        const lapsed = new Date(testNowMs() - 2 * day).toISOString();
        const sent = new Date(testNowMs() - 32 * day).toISOString();
        const userId = generateHexId();
        db.prepare(
            'INSERT INTO user (id, name, email, calendar_token, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)',
        ).run(userId, '', email, generateCalendarToken(), sent, sent);
        db.prepare(
            `INSERT INTO invitation (id, kind, fanfare_id, user_id, identifier, role, expires_at, resolved_at, outcome, created_at, updated_at)
			 VALUES (?, 'BAND', ?, ?, ?, 'MEMBER', ?, ?, 'EXPIRED', ?, ?)`,
        ).run(
            generateHexId(),
            fanfare.id,
            userId,
            email,
            lapsed,
            lapsed,
            sent,
            lapsed,
        );
    } finally {
        db.close();
    }
}

/** Invite a member of the band onto its board, from one of its board
 *  members, the way the app records it. */
export function seedBoardInvitation(
    dbPath: string,
    userEmail: string,
    fanfareSlug: string,
): void {
    const db = new Database(dbPath);
    try {
        const member = db
            .prepare(
                `SELECT m.id, m.user_id, m.fanfare_id FROM musician m
                 JOIN user u ON u.id = m.user_id
                 JOIN fanfare f ON f.id = m.fanfare_id
                 WHERE u.email = ? AND f.slug = ?`,
            )
            .get(userEmail, fanfareSlug) as {
            id: string;
            user_id: string;
            fanfare_id: string;
        };
        const inviter = db
            .prepare(
                "SELECT user_id FROM musician WHERE fanfare_id = ? AND role = 'BOARD' AND left_at IS NULL LIMIT 1",
            )
            .get(member.fanfare_id) as { user_id: string };
        const now = testNow().toISOString();
        db.prepare(
            `INSERT INTO invitation (id, kind, fanfare_id, user_id, musician_id, role, invited_by_id, expires_at, created_at, updated_at)
             VALUES (?, 'BOARD', ?, ?, ?, 'BOARD', ?, ?, ?, ?)`,
        ).run(
            generateHexId(),
            member.fanfare_id,
            member.user_id,
            member.id,
            inviter.user_id,
            invitationExpiry('BOARD'),
            now,
            now,
        );
    } finally {
        db.close();
    }
}

/** The role of an account in a band. */
export function roleOf(
    dbPath: string,
    userEmail: string,
    fanfareSlug: string,
): string | undefined {
    const db = new Database(dbPath, { readonly: true });
    try {
        return db
            .prepare(
                `SELECT m.role FROM musician m
                 JOIN user u ON u.id = m.user_id
                 JOIN fanfare f ON f.id = m.fanfare_id
                 WHERE u.email = ? AND f.slug = ?`,
            )
            .pluck()
            .get(userEmail, fanfareSlug) as string | undefined;
    } finally {
        db.close();
    }
}

/** When an invitation made now lapses, as the app sets it: 14 days on for a
 * board seat, 30 days otherwise. */
export function invitationExpiry(role = 'MEMBER'): string {
    const days = role === 'BOARD' ? 14 : 30;
    return new Date(testNowMs() + days * 86_400_000).toISOString();
}

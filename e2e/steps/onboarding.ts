import { expect } from '@playwright/test';
import Database from 'better-sqlite3';
import { createBdd } from 'playwright-bdd';
import { stored, test } from '../fixtures';
import { AS_THE_APP } from '../helpers/api';
import { testNow } from '../helpers/clock';
import {
    generateCalendarToken,
    getFanfareSlug,
    hexId,
    insertBand,
    invitationExpiry,
} from '../helpers/db';
import { PNG } from '../helpers/files';
import { pickInField } from '../helpers/picker';
import { PAGE_ROUTE_REMAP } from '../helpers/routes';
import { sentCode, signUp } from '../helpers/signup';

const { Given, When, Then } = createBdd(test);

// Shared across the steps of a single scenario (workers run serially).
declare module '../fixtures' {
    interface ScenarioState {
        /** The token of the invitation link the scenario made. */
        inviteToken?: string;
        /** The email of the account the scenario invited. */
        invitedEmail?: string;
    }
}

const LINK = 'an invitation link';
const INVITED = 'I have a pending … invitation';

// --- Identity screen ---

Given('I open the identity screen', async ({ page, workerServers }) => {
    await page.goto(`${workerServers.baseURL}/welcome`);
});

Given(
    'I am logged in as {string}, who has no band',
    async ({ page, workerServers }, email: string) => {
        await signUp(page, workerServers, email, 'Camille');
        // With no band and no invitation, the next step is the choice between
        // creating a band and the demo.
        await page.waitForURL(/\/start$/);
    },
);

// --- Instrument selection at creation ---

When('I expand the {string} section', async ({ page }, name: string) => {
    await page.getByRole('button', { name: new RegExp(name) }).click();
});

Then('the {string} instrument is selected', async ({ page }, name: string) => {
    await expect(
        page.getByRole('checkbox', { name, exact: true }),
    ).toBeChecked();
});

When('I unselect the {string} instrument', async ({ page }, name: string) => {
    const box = page.getByRole('checkbox', { name, exact: true });
    if (await box.isChecked()) {
        await box.uncheck();
    }
});

When(
    'I open the {word} page for the current band',
    async ({ page, workerServers }, section: string) => {
        const match = page.url().match(/\/fanfare\/([^/]+)/);
        if (!match) {
            throw new Error(`No band slug in URL: ${page.url()}`);
        }
        const path = PAGE_ROUTE_REMAP[section] ?? section;
        await page.goto(`${workerServers.baseURL}/fanfare/${match[1]}/${path}`);
    },
);

// --- Invitation link (share + join) ---

Then('I see a shareable invitation link', async ({ page }) => {
    // Shown as text after a hidden "Invitation link" term, not as a field.
    await expect(
        page.getByRole('definition').filter({ hasText: '/join/' }),
    ).toBeVisible();
});

Given(
    'a board member has created an invitation link for their band',
    async ({ page, workerServers, ctx }) => {
        const slug = getFanfareSlug();
        const res = await page.request.post(
            `${workerServers.baseURL}/api/fanfare/${slug}/invitations/link`,
            { headers: AS_THE_APP },
        );
        expect(res.ok()).toBe(true);
        const data = await res.json();
        ctx.inviteToken = data.token;
    },
);

Given('their band has a logo', async ({ page, workerServers }) => {
    const res = await page.request.post(
        `${workerServers.baseURL}/api/fanfare/${getFanfareSlug()}/logo`,
        {
            headers: AS_THE_APP,
            multipart: {
                file: { name: 'logo.png', mimeType: 'image/png', buffer: PNG },
            },
        },
    );
    expect(res.ok()).toBe(true);
});

Then('I see the logo of the band I am joining', async ({ page }) => {
    const logo = page
        .getByRole('region', { name: 'Verification' })
        .locator('img');
    await expect(logo).toBeVisible();
    // A missing file would leave the image empty.
    await expect
        .poll(() => logo.evaluate((img: HTMLImageElement) => img.naturalWidth))
        .toBeGreaterThan(0);
});

Given(
    'an expired invitation link for a band',
    async ({ workerServers, ctx }) => {
        const db = new Database(workerServers.dbPath);
        const fanfare = db
            .prepare("SELECT id FROM fanfare WHERE name = 'Test Fanfare'")
            .get() as { id: string };
        const user = db.prepare('SELECT id FROM user LIMIT 1').get() as {
            id: string;
        };
        ctx.inviteToken = `expired-${hexId()}`;
        const past = '2000-01-01T00:00:00.000Z';
        db.prepare(
            'INSERT INTO invitationlink (id, fanfare_id, token, created_by, expires_at, created_at) VALUES (?, ?, ?, ?, ?, ?)',
        ).run(hexId(), fanfare.id, ctx.inviteToken, user.id, past, past);
        db.close();
    },
);

When(
    'I open the invitation link as a new user',
    async ({ page, workerServers, ctx }) => {
        const token = stored(ctx.inviteToken, LINK);
        await page.context().clearCookies();
        await page.goto(`${workerServers.baseURL}/join/${token}`);
    },
);

When('I open the invitation link', async ({ page, workerServers, ctx }) => {
    const token = stored(ctx.inviteToken, LINK);
    await page.goto(`${workerServers.baseURL}/join/${token}`);
});

When('I open the home page', async ({ page, workerServers }) => {
    await page.goto(`${workerServers.baseURL}/`);
    // The home page shows before the session check answers. A redirect would
    // come after that answer: wait for it, or the next steps see the home
    // page in the meantime and pass.
    await page.waitForLoadState('networkidle');
});

// --- Pending email invitation ---

/** Create an account invited, but not yet joined, into a band. Returns its
 *  email. */
function inviteNewAccount(
    db: Database.Database,
    fanfareId: string,
    role: string,
): string {
    const now = testNow().toISOString();
    const invitedEmail = `pending-${hexId()}@example.com`;
    const userId = hexId();
    db.prepare(
        'INSERT INTO user (id, name, email, calendar_token, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)',
    ).run(
        userId,
        'Invited Joiner',
        invitedEmail,
        generateCalendarToken(),
        now,
        now,
    );
    db.prepare(
        "INSERT INTO invitation (id, kind, fanfare_id, user_id, identifier, role, expires_at, created_at, updated_at) VALUES (?, 'BAND', ?, ?, ?, ?, ?, ?, ?)",
    ).run(
        hexId(),
        fanfareId,
        userId,
        invitedEmail,
        role,
        invitationExpiry(role),
        now,
        now,
    );
    return invitedEmail;
}

Given(
    'I have a pending invitation to a band',
    async ({ workerServers, ctx }) => {
        const db = new Database(workerServers.dbPath);
        const fanfare = db
            .prepare("SELECT id FROM fanfare WHERE name = 'Test Fanfare'")
            .get() as { id: string };
        ctx.invitedEmail = inviteNewAccount(db, fanfare.id, 'MEMBER');
        db.close();
    },
);

Given(
    'I have a pending board invitation to a band without instruments',
    async ({ workerServers, ctx }) => {
        // A band the backoffice founded before every band had an instrument:
        // nobody in it but its invited board, and no instruments yet.
        const db = new Database(workerServers.dbPath);
        const fanfareId = insertBand(
            db,
            'Brand New Band',
            `brand-new-${hexId().slice(0, 8)}`,
        );
        ctx.invitedEmail = inviteNewAccount(db, fanfareId, 'BOARD');
        db.close();
    },
);

Given(
    'I have a pending board invitation to a band with a board',
    async ({ workerServers, ctx }) => {
        const db = new Database(workerServers.dbPath);
        const fanfare = db
            .prepare("SELECT id FROM fanfare WHERE name = 'Test Fanfare'")
            .get() as { id: string };
        ctx.invitedEmail = inviteNewAccount(db, fanfare.id, 'BOARD');
        db.close();
    },
);

Given(
    'I am logged in as the invited user',
    async ({ page, workerServers, ctx }) => {
        const email = stored(ctx.invitedEmail, INVITED);
        await page.context().clearCookies();
        await page.goto(workerServers.baseURL);
        await page
            .getByRole('textbox', { name: 'Email address', exact: true })
            .fill(email);
        await page
            .getByRole('button', { name: 'Get code', exact: true })
            .click();
        const field = page.getByRole('textbox', { name: /verification code/i });
        await expect(field).toBeVisible();
        await field.fill(await sentCode(workerServers.dbPath, email));
        await page.getByRole('button', { name: 'Verify', exact: true }).click();
        await expect(page).not.toHaveURL(/\/verify/);
    },
);

// --- Instrument choice when joining ---

/** The invited account's invitations still waiting and the instrument of its
 *  membership, read from the database: the Join button changes its label the
 *  moment it is clicked, so its disappearing proves nothing about the answer.
 *  Nothing when the account neither joined nor waits on an invitation. */
function invitedMembership(dbPath: string, invitedEmail: string) {
    const db = new Database(dbPath, { readonly: true });
    try {
        return db
            .prepare(
                `SELECT (SELECT count(*) FROM invitation v
                         WHERE v.user_id = u.id AND v.resolved_at IS NULL) AS pending,
                        i.kind AS kind
                 FROM user u
                 LEFT JOIN musician m ON m.user_id = u.id
                 LEFT JOIN instrument i ON i.id = m.primary_instrument_id
                 WHERE u.email = ?
                   AND (m.id IS NOT NULL OR EXISTS (
                        SELECT 1 FROM invitation v
                        WHERE v.user_id = u.id AND v.resolved_at IS NULL))`,
            )
            .get(invitedEmail);
    } finally {
        db.close();
    }
}

Then(
    'I joined the band playing {string}',
    async ({ workerServers, ctx }, kind: string) => {
        const email = stored(ctx.invitedEmail, INVITED);
        await expect
            .poll(() => invitedMembership(workerServers.dbPath, email))
            .toEqual({ pending: 0, kind });
    },
);

Then(
    'I play {string} in the current band',
    async ({ page, workerServers }, kind: string) => {
        const slug = page.url().match(/\/fanfare\/([^/]+)/)?.[1];
        await expect
            .poll(() => {
                const db = new Database(workerServers.dbPath, {
                    readonly: true,
                });
                try {
                    // The only musician of a band just created: its founder.
                    return db
                        .prepare(
                            `SELECT i.kind FROM musician m
                             JOIN fanfare f ON f.id = m.fanfare_id
                             LEFT JOIN instrument i ON i.id = m.primary_instrument_id
                             WHERE f.slug = ?`,
                        )
                        .pluck()
                        .get(slug);
                } finally {
                    db.close();
                }
            })
            .toBe(kind);
    },
);

Then(
    'I joined the band without an instrument',
    async ({ workerServers, ctx }) => {
        const email = stored(ctx.invitedEmail, INVITED);
        await expect
            .poll(() => invitedMembership(workerServers.dbPath, email))
            .toEqual({ pending: 0, kind: null });
    },
);

Then(
    'I joined the band with the role {string}',
    async ({ workerServers, ctx }, role: string) => {
        const email = stored(ctx.invitedEmail, INVITED);
        await expect
            .poll(() => {
                const db = new Database(workerServers.dbPath, {
                    readonly: true,
                });
                try {
                    return db
                        .prepare(
                            `SELECT m.role FROM musician m
                             JOIN user u ON u.id = m.user_id
                             WHERE u.email = ?`,
                        )
                        .pluck()
                        .get(email);
                } finally {
                    db.close();
                }
            })
            .toBe(role);
    },
);

Then('I am no longer invited to the band', async ({ workerServers, ctx }) => {
    const email = stored(ctx.invitedEmail, INVITED);
    await expect
        .poll(() => invitedMembership(workerServers.dbPath, email))
        .toBeUndefined();
});

When('I choose {string} as my instrument', async ({ page }, name: string) => {
    // The invitation card, from the app or from the band's link, and the band
    // creation form ask the same way: a field that opens the instruments.
    await pickInField(page, 'Your instrument', name);
});

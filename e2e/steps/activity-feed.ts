import Database from 'better-sqlite3';
import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';
import { testNow } from '../helpers/clock';
import { hexId, insertBand, invitationExpiry } from '../helpers/db';
import { feedLoaded } from '../helpers/locate';

const { Given, When, Then } = createBdd(test);

/** The account of the default fixture, a member of both seeded bands. */
const BOARD_EMAIL = 'existing@example.com';

Given(
    'the band {string} has invited me',
    async ({ workerServers }, name: string) => {
        const db = new Database(workerServers.dbPath);
        try {
            const fanfareId = insertBand(
                db,
                name,
                `invited-${hexId().slice(0, 8)}`,
            );
            const { id: userId } = db
                .prepare('SELECT id FROM user WHERE email = ?')
                .get(BOARD_EMAIL) as { id: string };
            const now = testNow().toISOString();
            db.prepare(
                "INSERT INTO invitation (id, kind, fanfare_id, user_id, role, expires_at, created_at, updated_at) VALUES (?, 'BAND', ?, ?, ?, ?, ?, ?)",
            ).run(
                hexId(),
                fanfareId,
                userId,
                'MEMBER',
                invitationExpiry(),
                now,
                now,
            );
        } finally {
            db.close();
        }
    },
);

Then(
    'the invitation from {string} is pinned above the feed',
    async ({ page }, name: string) => {
        const invitation = page.getByRole('link', {
            name: `${name} invites you`,
        });
        await expect(invitation).toBeVisible();
        const firstRow = feedLoaded(page);
        await expect(firstRow).toBeVisible();
        const pinned = await invitation.boundingBox();
        const row = await firstRow.boundingBox();
        expect(pinned?.y).toBeLessThan(row?.y ?? 0);
    },
);

When('I open the invitation from {string}', async ({ page }, name: string) => {
    await page.getByRole('link', { name: `${name} invites you` }).click();
});

Then('the feed shows no invitation', async ({ page }) => {
    await expect(page).toHaveURL(/\/activity$/);
    await expect(page.getByRole('link', { name: /invites you$/ })).toHaveCount(
        0,
    );
});

// The feed has drawn, and the page's other queries have answered: the
// getting started card comes from one of its own, after the feed or before.
Then('I see the activity feed', async ({ page }) => {
    await expect(feedLoaded(page)).toBeVisible();
    await page.waitForLoadState('networkidle');
});

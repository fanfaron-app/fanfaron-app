import type { Page } from '@playwright/test';
import Database from 'better-sqlite3';
import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';
import { testNow } from '../helpers/clock';
import {
    generateCalendarToken,
    generateHexId,
    getFanfareSlug,
    getPrimaryInstrumentName,
} from '../helpers/db';

const { Given, When, Then } = createBdd(test);

const fanfareSlug = getFanfareSlug();

const EMAIL_BY_NAME: Record<string, string> = {
    'Regular Member': 'member@example.com',
    'Existing User': 'existing@example.com',
};

/** The board's summary of who is present, section by section, in the
 *  event's "Who is coming". Visible only: the swipe previews hold copies. */
function summary(page: Page) {
    return page
        .getByRole('region', { name: 'Sections', exact: true })
        .filter({ visible: true });
}

/** A section name as a literal piece of a pattern. */
function escaped(text: string): string {
    return text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

/** A section's chip, by the name it is spoken with: section, counts, state. */
function chip(page: Page, section: string, rest = '') {
    return summary(page).getByRole('link', {
        name: new RegExp(`^${escaped(section)}\\s*${rest}`),
    });
}

/** The name of the section a musician of the test band plays in. */
function sectionOf(dbPath: string, musician: string): string {
    return getPrimaryInstrumentName(
        dbPath,
        EMAIL_BY_NAME[musician],
        fanfareSlug,
    );
}

Then(
    "the section summary shows {string}'s section with {int} present",
    async ({ page, workerServers }, musician: string, count: number) => {
        const section = sectionOf(workerServers.dbPath, musician);
        await expect(chip(page, section, `${count}(?![0-9])`)).toBeVisible();
    },
);

Then(
    "the section summary shows {string}'s section with {int} maybe",
    async ({ page, workerServers }, musician: string, count: number) => {
        const section = sectionOf(workerServers.dbPath, musician);
        const range = /(\d+) to (\d+) present/;
        const tile = chip(page, section, range.source);
        await expect(tile).toBeVisible();
        const [, least, most] = range.exec(await tile.innerText()) ?? [];
        expect(Number(most) - Number(least)).toBe(count);
    },
);

When(
    "I pick {string}'s section in the summary",
    async ({ page, workerServers }, musician: string) => {
        const section = sectionOf(workerServers.dbPath, musician);
        await chip(page, section).click();
    },
);

When(
    "I point at {string}'s section in the summary",
    async ({ page, workerServers }, musician: string) => {
        const section = sectionOf(workerServers.dbPath, musician);
        await chip(page, section).hover();
    },
);

Then(
    "a tooltip names {string}'s section",
    async ({ page, workerServers }, musician: string) => {
        const section = sectionOf(workerServers.dbPath, musician);
        await expect(
            page.getByRole('tooltip').filter({ hasText: section }),
        ).toBeVisible();
    },
);

Then(
    "{string}'s section of the musician list is in view",
    async ({ page }, musician: string) => {
        // The section that holds the musician, on the live page: the swipe
        // previews hold the same sections. Not the highlight, which fades
        // after a second and a half, before a slow runner gets to it.
        const section = page
            .locator('section[data-section]')
            .filter({ has: page.getByText(musician, { exact: true }) })
            .filter({ visible: true });
        await expect(section).toHaveCount(1);
        await expect(section).toBeInViewport();
    },
);

Then(
    "{string}'s section of the musician list shows {int} present",
    async ({ page, workerServers }, musician: string, count: number) => {
        const section = sectionOf(workerServers.dbPath, musician);
        await expect(
            page
                .locator('section[data-section]')
                .filter({ visible: true })
                .filter({
                    has: page.getByRole('heading', {
                        name: section,
                        exact: true,
                    }),
                })
                .locator('[data-section-count]'),
        ).toHaveText(String(count));
    },
);

Given('the window is as narrow as a small phone', async ({ page }) => {
    await page.setViewportSize({ width: 320, height: 700 });
});

Then('the event says that all sections are complete', async ({ page }) => {
    await expect(summary(page)).toHaveText('All sections are complete');
});

When('I pick the complete sections in the summary', async ({ page }) => {
    await summary(page)
        .getByRole('link', { name: /^\d+ complete$/ })
        .click();
});

Then('I do not see the section summary', async ({ page }) => {
    await expect(
        page.locator('[data-attendance-summary]').filter({ visible: true }),
    ).toBeVisible();
    await expect(summary(page)).toHaveCount(0);
});

Then('that section is marked as short in the summary', async ({ page }) => {
    await expect(
        summary(page).getByRole('link', { name: /Incomplete lineup$/ }),
    ).toBeVisible();
});

const BANJO_EMAIL = 'banjo@test.com';

Given(
    'the band has a banjo player with no minimum to meet',
    async ({ workerServers }) => {
        const db = new Database(workerServers.dbPath);
        const fanfare = db
            .prepare('SELECT id FROM fanfare WHERE slug = ?')
            .get(fanfareSlug) as { id: string };
        const now = testNow().toISOString();
        const instrumentId = generateHexId();
        db.prepare(
            'INSERT INTO instrument (id, fanfare_id, kind, position, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)',
        ).run(instrumentId, fanfare.id, 'BANJO', 99, now, now);
        const userId = generateHexId();
        db.prepare(
            'INSERT INTO user (id, name, email, calendar_token, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)',
        ).run(
            userId,
            'Banjo Player',
            BANJO_EMAIL,
            generateCalendarToken(),
            now,
            now,
        );
        db.prepare(
            'INSERT INTO musician (id, user_id, fanfare_id, primary_instrument_id, role, calendar_token, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
        ).run(
            generateHexId(),
            userId,
            fanfare.id,
            instrumentId,
            'MEMBER',
            generateCalendarToken(),
            now,
            now,
        );
        db.close();
    },
);

Then(
    'the section summary has no {string} section',
    async ({ page }, section: string) => {
        // The summary is there, so the missing chip is a choice, not a failure.
        await expect(summary(page)).toBeVisible();
        await expect(chip(page, section, String.raw`\d`)).toHaveCount(0);
    },
);

Then(
    'the section summary has a {string} section',
    async ({ page }, section: string) => {
        await expect(chip(page, section, String.raw`\d`)).toBeVisible();
    },
);

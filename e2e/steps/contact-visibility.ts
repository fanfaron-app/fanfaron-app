import type { Page } from '@playwright/test';
import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';
import {
    addBandMember,
    getBandSlugs,
    getMusicianId,
    seedAnnouncement,
    seedMemberExpense,
    setContactSharing,
    setMemberLeft,
} from '../helpers/db';

const { Before, Given, When, Then } = createBdd(test);

const MEMBER_EMAIL = 'member@example.com';
const EMAIL_BY_NAME: Record<string, string> = {
    'Existing User': 'existing@example.com',
    'Regular Member': MEMBER_EMAIL,
};

/** SQLite stores UUIDs as bare hex; routes use the canonical dashed form. */
function toUuid(hex: string): string {
    if (hex.includes('-')) return hex;
    return [
        hex.slice(0, 8),
        hex.slice(8, 12),
        hex.slice(12, 16),
        hex.slice(16, 20),
        hex.slice(20),
    ].join('-');
}

/** Wait for the detail pane to render the member it was opened for. */
async function awaitDetailPane(page: Page, musician: string) {
    await expect(
        page.getByRole('heading', { name: musician, level: 2 }),
    ).toBeVisible();
}

// Sharing flags live in the worker's database copy, which every scenario of a
// worker shares, so each one sets both flags rather than relying on what the
// previous scenario left behind.
Given(
    '{string} keeps the default contact sharing settings',
    async ({ workerServers }, musician: string) => {
        const { a } = getBandSlugs(workerServers.dbPath);
        setContactSharing(workerServers.dbPath, EMAIL_BY_NAME[musician], a, {
            email: true,
            phone: false,
        });
    },
);

Given(
    '{string} {word} their email and {word} their phone',
    async (
        { workerServers },
        musician: string,
        emailVerb: string,
        phoneVerb: string,
    ) => {
        const { a } = getBandSlugs(workerServers.dbPath);
        setContactSharing(workerServers.dbPath, EMAIL_BY_NAME[musician], a, {
            email: emailVerb === 'shares',
            phone: phoneVerb === 'shares',
        });
    },
);

Given(
    '{string} {word} their phone in band {word}',
    async (
        { workerServers },
        musician: string,
        verb: string,
        band: string,
        // The member's email sharing is left at its default in that band; only
        // the phone differs from the other band.
    ) => {
        const slugs = getBandSlugs(workerServers.dbPath);
        const slug = band === 'B' ? slugs.b : slugs.a;
        setContactSharing(workerServers.dbPath, EMAIL_BY_NAME[musician], slug, {
            email: true,
            phone: verb === 'shares',
        });
    },
);

Given(
    'I am a member of band {word}',
    async ({ workerServers }, band: string) => {
        const slugs = getBandSlugs(workerServers.dbPath);
        addBandMember(
            workerServers.dbPath,
            MEMBER_EMAIL,
            band === 'B' ? slugs.b : slugs.a,
        );
    },
);

When(
    'I open the contact details of {string} in band {word}',
    async ({ page, workerServers }, musician: string, band: string) => {
        const slugs = getBandSlugs(workerServers.dbPath);
        const slug = band === 'B' ? slugs.b : slugs.a;
        const id = getMusicianId(
            workerServers.dbPath,
            EMAIL_BY_NAME[musician],
            slug,
        );
        await page.goto(`/fanfare/${slug}/settings/members/${toUuid(id)}`);
        await awaitDetailPane(page, musician);
    },
);

Given(
    '{string} has left the band',
    async ({ workerServers }, musician: string) => {
        const { a } = getBandSlugs(workerServers.dbPath);
        setMemberLeft(workerServers.dbPath, EMAIL_BY_NAME[musician], a, true);
    },
);

/** Open a member's card from their name on the page, and return it. */
async function openCard(page: Page, musician: string) {
    await page
        .getByRole('button', { name: musician, exact: true })
        .first()
        .click();
    const card = page.getByRole('dialog', { name: musician });
    await expect(card).toBeVisible();
    return card;
}

const CONTACT_LINKS = 'a[href^="tel:"], a[href^="sms:"], a[href^="mailto:"]';

// Ids of what a scenario seeded, by title, so the step that opens it can.
const seededAnnouncements = new Map<string, string>();
const seededExpenses = new Map<string, string>();

Given(
    '{string} published the announcement {string}',
    async ({ workerServers }, musician: string, title: string) => {
        const { a } = getBandSlugs(workerServers.dbPath);
        seededAnnouncements.set(
            title,
            seedAnnouncement(
                workerServers.dbPath,
                a,
                EMAIL_BY_NAME[musician],
                title,
            ),
        );
    },
);

Given(
    '{string} filed the expense claim {string}',
    async ({ workerServers }, musician: string, description: string) => {
        const { a } = getBandSlugs(workerServers.dbPath);
        seededExpenses.set(
            description,
            seedMemberExpense(
                workerServers.dbPath,
                a,
                EMAIL_BY_NAME[musician],
                description,
            ),
        );
    },
);

When(
    'I open the expense claim {string}',
    async ({ page, workerServers }, description: string) => {
        const { a } = getBandSlugs(workerServers.dbPath);
        const id = seededExpenses.get(description) ?? '';
        await page.goto(`/fanfare/${a}/expenses/${toUuid(id)}`);
        await expect(
            page.getByText(description).filter({ visible: true }).first(),
        ).toBeVisible();
    },
);

When('I open the card of {string}', async ({ page }, musician: string) => {
    await openCard(page, musician);
});

Then('the card offers to call, text and email them', async ({ page }) => {
    const card = page.getByRole('dialog');
    await expect(card.locator('a[href^="tel:"]')).toBeVisible();
    await expect(card.locator('a[href^="sms:"]')).toBeVisible();
    await expect(card.locator('a[href^="mailto:"]')).toBeVisible();
});

// The card's call, text and email links are the ways to reach someone. The
// board sees the other members' details on the same page, which rules out
// counting the links of the whole page: only the card's.
Then(
    '{string} is shown without a contact link',
    async ({ page }, musician: string) => {
        const card = await openCard(page, musician);
        await expect(card.locator(CONTACT_LINKS)).toHaveCount(0);
    },
);

Then('I see their email', async ({ page }) => {
    await expect(page.locator('a[href^="mailto:"]')).toBeVisible();
});

Then('I do not see their email', async ({ page }) => {
    await expect(page.locator('a[href^="mailto:"]')).toHaveCount(0);
});

Then('I see their phone', async ({ page }) => {
    await expect(page.locator('a[href^="sms:"]')).toBeVisible();
});

Then('I do not see their phone', async ({ page }) => {
    await expect(page.locator('a[href^="sms:"]')).toHaveCount(0);
});

// The seeded ids are only good until the next restore.
Before(() => {
    seededAnnouncements.clear();
    seededExpenses.clear();
});

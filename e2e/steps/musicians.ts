import type { Page } from '@playwright/test';
import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';
import { testNowMs } from '../helpers/clock';
import {
    bandSlugByLetter,
    createEvent,
    getFanfareName,
    getFanfareSlug,
    roleOf,
    seedBoardInvitation,
    seedLapsedInvitation,
    seedPendingInvitation,
    setMusicianRole,
} from '../helpers/db';
import { swipeAcross } from '../helpers/swipe';

const { Given, When, Then } = createBdd(test);

const fanfareSlug = getFanfareSlug();

/** Open a musician's detail pane by clicking their row in the master list. */
async function openMemberDetail(page: Page, musician: string) {
    await page.getByRole('link', { name: musician }).first().click();
    await page.waitForURL(/\/settings\/members\/[^/]+$/);
    // The URL changes before the query resolves, and the pane renders a
    // skeleton meanwhile: assertions on its absent parts would pass trivially.
    await expect(
        page.getByRole('heading', { name: musician, level: 2 }),
    ).toBeVisible();
}

When('I swipe to the next musician', async ({ page }) => {
    const before = page.url();
    await swipeAcross(page, page.locator('[data-detail-pane]'), 'left');
    await expect(page).not.toHaveURL(before);
});

// The card shows the musician's name too: only the bar at the top of the
// screen tells whether the header followed the swipe.
Then('the top bar reads {string}', async ({ page }, title: string) => {
    await expect(
        page
            .locator('header')
            .filter({ visible: true })
            .getByRole('heading', { name: title, exact: true }),
    ).toBeVisible();
});

Then('musicians have instruments assigned', async ({ page }) => {
    // The master list shows each member's primary instrument as secondary text.
    await expect(page.getByText('Trumpet').first()).toBeVisible();
    await expect(page.getByText('Trombone').first()).toBeVisible();
});

Given('the band has a pending invitation', async ({ workerServers }) => {
    seedPendingInvitation(
        workerServers.dbPath,
        fanfareSlug,
        'pending-invite@example.com',
    );
});

When('I invite a musician with a unique email', async ({ page }) => {
    const uniqueEmail = `invited-${Date.now()}@example.com`;
    await page.getByLabel('Email or phone number').fill(uniqueEmail);
    await page.getByRole('button', { name: 'Invite' }).click();
    await page.waitForURL(/\/settings\/members$/);
});

When(
    'I invite a musician to the board with a unique email',
    async ({ page }) => {
        const uniqueEmail = `seat-${Date.now()}@example.com`;
        await page.getByLabel('Email or phone number').fill(uniqueEmail);
        await page.getByRole('radio', { name: 'Board', exact: true }).click();
        await expect(
            page.getByText('They join the board once they accept'),
        ).toBeVisible();
        await page.getByRole('button', { name: 'Invite', exact: true }).click();
        await page.waitForURL(/\/settings\/members$/);
    },
);

Then('the pending invitation offers a board seat', async ({ page }) => {
    const row = page.getByRole('link', { name: /seat-\d+@example\.com/ });
    await expect(row).toContainText('Board');
});

When(
    'I offer a board seat in the invitation to {string}',
    async ({ page }, identifier: string) => {
        await openMemberDetail(page, identifier);
        const patch = page.waitForResponse(
            (r) =>
                r.url().includes('/invitations/') &&
                r.request().method() === 'PATCH',
        );
        await page.getByRole('radio', { name: 'Board', exact: true }).click();
        expect((await patch).ok()).toBe(true);
    },
);

Then(
    'the invitation to {string} offers a board seat',
    async ({ page }, identifier: string) => {
        // The list beside the card, or the list alone on a phone.
        await page.goto(page.url().replace(/\/[^/]+$/, ''));
        const row = page.getByRole('link', { name: identifier });
        await expect(row).toContainText('Board');
    },
);

Given(
    'the band has an invitation nobody answered in time',
    async ({ workerServers }) => {
        seedLapsedInvitation(
            workerServers.dbPath,
            fanfareSlug,
            `lapsed-${Date.now()}@example.com`,
        );
    },
);

// Member, board and guest are exclusive, so the detail offers one segmented
// control rather than a select plus a switch. The update is optimistic, but the
// guards live server-side, so wait for the PATCH before asserting.
const ROLE_LABELS: Record<string, string> = {
    MEMBER: 'Member',
    BOARD: 'Board',
    GUEST: 'Guest',
};

When(
    'I set {string} role to {string}',
    async ({ page }, musician: string, role: string) => {
        await openMemberDetail(page, musician);
        const patch = page.waitForResponse(
            (r) =>
                r.url().includes('/musicians/') &&
                r.request().method() === 'PATCH',
        );
        await page
            .getByRole('radio', { name: ROLE_LABELS[role], exact: true })
            .click();
        await patch;
    },
);

When(
    'I open the musician detail for {string}',
    async ({ page }, musician: string) => {
        await openMemberDetail(page, musician);
    },
);

When('I cancel the pending invitation', async ({ page }) => {
    // Pending invitations sort first in the master; open the first musician
    // (the invite link shares the /members/ prefix, so exclude it) and cancel.
    await page
        .locator('a[href*="/settings/members/"]:not([href$="/invite"])')
        .first()
        .click();
    await page.waitForURL(/\/settings\/members\/[^/]+$/);
    await page.getByRole('button', { name: 'Cancel invitation' }).click();
});

/** The accounts of the musicians the role scenarios speak of. */
const EMAIL_BY_NAME: Record<string, string> = {
    'Existing User': 'existing@example.com',
    'Regular Member': 'member@example.com',
};

// The radio shows the new role at once, before the server has it, so the
// server must say the same: a refusal would undo the radio after the check.
Then(
    'the {string} role is {string}',
    async ({ page, workerServers }, musician: string, role: string) => {
        // The detail is already open from the preceding step.
        await expect(
            page.getByRole('radio', { name: ROLE_LABELS[role], exact: true }),
        ).toHaveAttribute('aria-checked', 'true');
        await expect
            .poll(() =>
                roleOf(
                    workerServers.dbPath,
                    EMAIL_BY_NAME[musician],
                    fanfareSlug,
                ),
            )
            .toBe(role);
    },
);

Then('I do not see the role selector', async ({ page }) => {
    await expect(page.getByRole('radiogroup', { name: 'Role' })).toHaveCount(0);
});

Given(
    '{string} is on the board',
    async ({ workerServers }, musician: string) => {
        setMusicianRole(workerServers.dbPath, musician, fanfareSlug, 'BOARD');
    },
);

// --- Invitation onto the board ---

const MEMBER_EMAIL = 'member@example.com';

Given('the board has invited me onto it', async ({ workerServers }) => {
    seedBoardInvitation(workerServers.dbPath, MEMBER_EMAIL, fanfareSlug);
});

When('I invite {string} onto the board', async ({ page }, musician: string) => {
    await openMemberDetail(page, musician);
    await page.getByRole('radio', { name: 'Board', exact: true }).click();
    const dialog = page.getByRole('alertdialog');
    await expect(dialog).toContainText('join the board');
    const patch = page.waitForResponse(
        (r) =>
            r.url().includes('/musicians/') && r.request().method() === 'PATCH',
    );
    await dialog.getByRole('button', { name: 'Invite', exact: true }).click();
    await patch;
});

When('I withdraw the board invitation', async ({ page }) => {
    const withdrawn = page.waitForResponse(
        (r) =>
            r.url().includes('/invitations/') &&
            r.request().method() === 'DELETE',
    );
    await page.getByRole('button', { name: 'Withdraw', exact: true }).click();
    await withdrawn;
});

When(
    'I open the board invitation from the feed',
    async ({ page, workerServers }) => {
        await page.goto(`/fanfare/${fanfareSlug}/activity`);
        const band = getFanfareName(workerServers.dbPath, fanfareSlug);
        await page
            .getByRole('link', { name: `${band} invites you onto the board` })
            .click();
        await page.waitForURL(/\/activity\/invitation\//);
    },
);

Then('I am on the board', async ({ workerServers }) => {
    await expect
        .poll(() => roleOf(workerServers.dbPath, MEMBER_EMAIL, fanfareSlug))
        .toBe('BOARD');
});

Then('I am still a member', async ({ workerServers }) => {
    await expect
        .poll(() => roleOf(workerServers.dbPath, MEMBER_EMAIL, fanfareSlug))
        .toBe('MEMBER');
});

Given(
    '{string} is a guest of the band',
    async ({ workerServers }, musician: string) => {
        setMusicianRole(workerServers.dbPath, musician, fanfareSlug, 'GUEST');
    },
);

// Guests are invisible on an event until they have an answer, so the board
// picks them from a sheet that only lists the ones not already on the roster.
When(
    'I add the guest {string} to the event',
    async ({ page }, musician: string) => {
        await page.getByRole('button', { name: 'Add a guest' }).click();
        const sheet = page.getByRole('dialog', { name: 'Add a guest' });
        await sheet.getByRole('button', { name: musician }).click();
    },
);

Given(
    '{string} is a guest of band {string}',
    async ({ workerServers }, musician: string, letter: string) => {
        const slug = bandSlugByLetter(workerServers.dbPath, letter);
        setMusicianRole(workerServers.dbPath, musician, slug, 'GUEST');
    },
);

Given(
    'band {string} has an event {string}',
    async ({ workerServers }, letter: string, name: string) => {
        const slug = bandSlugByLetter(workerServers.dbPath, letter);
        const start = new Date(
            testNowMs() + 7 * 24 * 3600 * 1000,
        ).toISOString();
        createEvent(workerServers.dbPath, slug, name, start);
    },
);

/** Open the menu of the bands, on the logo at the top of the rail. The foot
 *  of the rail lists them too, but only when the window is tall enough. */
async function openBandMenu(page: Page) {
    await page.getByRole('button', { name: 'Switch band' }).click();
    await expect(page.getByRole('menu')).toBeVisible();
}

Then('I see the {string} entry', async ({ page }, name: string) => {
    await openBandMenu(page);
    await expect(
        page.getByRole('menuitem', { name, exact: true }),
    ).toBeVisible();
});

Then('I do not see the {string} entry', async ({ page }, name: string) => {
    await openBandMenu(page);
    await expect(page.getByRole('menuitem')).not.toHaveCount(0);
    await expect(page.getByRole('menuitem', { name, exact: true })).toHaveCount(
        0,
    );
});

Then('the {string} role option is disabled', async ({ page }, role: string) => {
    await expect(
        page.getByRole('radio', { name: ROLE_LABELS[role], exact: true }),
    ).toBeDisabled();
});

/** A musician's row in the members list, which links to their page. */
function memberRow(page: Page, musician: string) {
    return page
        .locator('a[href*="/settings/members/"]', { hasText: musician })
        .first();
}

// Guests sit among the other members, with a badge.
Then('{string} is listed as a guest', async ({ page }, musician: string) => {
    await expect(
        memberRow(page, musician).getByText('Guest', { exact: true }),
    ).toBeVisible();
});

Then(
    '{string} is not listed as a guest',
    async ({ page }, musician: string) => {
        await expect(memberRow(page, musician)).toBeVisible();
        await expect(
            memberRow(page, musician).getByText('Guest', { exact: true }),
        ).toHaveCount(0);
    },
);

When('I remove them from the band', async ({ page }) => {
    await page
        .getByRole('button', { name: 'Remove from band', exact: true })
        .click();
    const dialog = page.getByRole('alertdialog');
    const removed = page.waitForResponse(
        (response) =>
            response.request().method() === 'DELETE' &&
            /\/musicians\/[^/]+$/.test(new URL(response.url()).pathname),
    );
    await dialog
        .getByRole('button', { name: 'Remove from band', exact: true })
        .click();
    expect((await removed).ok()).toBe(true);
    // The card closes on the list once the musician is gone.
    await page.waitForURL(/\/settings\/members$/);
});

Then(
    '{string} is listed among the former musicians',
    async ({ page }, name: string) => {
        // The seed has no former musician, and that group comes last.
        const heading = page.getByRole('heading', {
            name: 'Former musicians (1)',
        });
        await expect(heading).toBeVisible();
        await expect(
            heading
                .locator('xpath=following-sibling::a')
                .filter({ hasText: name }),
        ).toBeVisible();
    },
);

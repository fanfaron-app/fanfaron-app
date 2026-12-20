import type { Locator, Page } from '@playwright/test';
import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';
import {
    eventIdByName,
    getFanfareSlug,
    seedDepartedClaimant,
    seedExpenseClaims,
    seedNoEventClaim,
    seedOwnClaim,
    seedPartSettledEvent,
    seedPastEventClaim,
} from '../helpers/db';
import { openSheet } from '../helpers/picker';

const { Given, When, Then } = createBdd(test);

const fanfareSlug = getFanfareSlug();

// A claim's own page, as opposed to the lists it is reached from — whose paths
// start with the same segment.
const CLAIM_URL = /\/expenses\/[0-9a-f]{8}-/;

Given('there are pending expense claims', async ({ workerServers }) => {
    seedExpenseClaims(workerServers.dbPath, fanfareSlug);
});

// The seeded claims belong to the board user, so a member cancelling one of
// their own needs a claim in their own name.
Given(
    'I have a pending claim {string}',
    async ({ workerServers }, description: string) => {
        seedOwnClaim(
            workerServers.dbPath,
            fanfareSlug,
            'member@example.com',
            description,
        );
    },
);

const EMAILS: Record<string, string> = {
    'Regular Member': 'member@example.com',
};

Given(
    '{string} has a pending claim {string}',
    async ({ workerServers }, name: string, description: string) => {
        seedOwnClaim(
            workerServers.dbPath,
            fanfareSlug,
            EMAILS[name],
            description,
        );
    },
);

Given('an event has half its claims decided', async ({ workerServers }) => {
    seedPartSettledEvent(workerServers.dbPath, fanfareSlug);
});

Given(
    'a member left the band still owed a claim',
    async ({ workerServers }) => {
        seedDepartedClaimant(workerServers.dbPath, fanfareSlug);
    },
);

Given('I navigate to the new expense page', async ({ page }) => {
    await page.goto(`/fanfare/${fanfareSlug}/expenses/new`);
});

// A picker's trigger reads as "<field> <chosen value>", so the field name only
// anchors the start of it.
function pickerTrigger(page: Page, field: string): Locator {
    return page.getByRole('button', { name: new RegExp(`^${field}`) });
}

When('I select an event for the claim', async ({ page }) => {
    await pickerTrigger(page, 'Event \\*').click();
    // Past events come first, so the top row after "No event" is the most
    // recent one. Among the rows only: the sheet's close buttons come before
    // them.
    await openSheet(page)
        .getByRole('group')
        .getByRole('button')
        .filter({ hasNotText: /^No event$/ })
        .first()
        .click();
});

When('I choose no event for the claim', async ({ page }) => {
    await pickerTrigger(page, 'Event \\*').click();
    await openSheet(page)
        .getByRole('button', { name: 'No event', exact: true })
        .click();
    // The day of the purchase shows, filled with today.
    await expect(page.getByLabel('Purchase date *')).not.toHaveValue('');
});

Given(
    'there is a pending claim {string} with no event',
    async ({ workerServers }, description: string) => {
        seedNoEventClaim(workerServers.dbPath, fanfareSlug, description);
    },
);

Given(
    'a past event {string} with a reimbursed claim {string}',
    async ({ workerServers }, event: string, description: string) => {
        seedPastEventClaim(
            workerServers.dbPath,
            fanfareSlug,
            event,
            description,
        );
    },
);

// The event whose claims the page shows.
let claimsEventId = '';

When(
    'I open the claims of the event {string}',
    async ({ page, workerServers }, name: string) => {
        claimsEventId = eventIdByName(workerServers.dbPath, fanfareSlug, name);
        await page.goto(
            `/fanfare/${fanfareSlug}/expenses/by-event/${claimsEventId}`,
        );
    },
);

/** The button under the message of an empty list. It opens the form on the
 *  page's event. The header has its own button to the same form, but with an
 *  icon and no text. */
Then('the empty page offers a claim for this event', async ({ page }) => {
    await expect(
        page
            .locator(`a[href$="/expenses/new?event=${claimsEventId}"]`)
            .filter({ hasText: 'New expense' }),
    ).toBeVisible();
});

When('I start a claim from the empty page', async ({ page }) => {
    await page
        .locator(`a[href$="/expenses/new?event=${claimsEventId}"]`)
        .filter({ hasText: 'New expense' })
        .click();
    await expect(page).toHaveURL(/\/expenses\/new\?event=/);
});

Then(
    'I am back on the claims of the event {string}',
    async ({ page, workerServers }, name: string) => {
        const id = eventIdByName(workerServers.dbPath, fanfareSlug, name);
        await expect(page).toHaveURL(new RegExp(`/expenses/by-event/${id}$`));
    },
);

// Filing a claim takes the form out of the history: back leads before the
// page that opened it.
Then('going back does not reopen the claim form', async ({ page }) => {
    await page.goBack();
    await expect(page).not.toHaveURL(/\/expenses\/new/);
});

When(
    'I delete the event {string}',
    async ({ page, workerServers }, name: string) => {
        const id = eventIdByName(workerServers.dbPath, fanfareSlug, name);
        await page.goto(`/fanfare/${fanfareSlug}/events/${id}/edit`);
        await page
            .getByRole('button', { name: 'Delete event', exact: true })
            .filter({ visible: true })
            .first()
            .click();
        const dialog = page.getByRole('alertdialog');
        await expect(dialog).toBeVisible();
        await dialog.locator('footer button').last().click();
        await expect(page).not.toHaveURL(/\/edit$/);
    },
);

When('I open the {string} row', async ({ page }, name: string) => {
    await page
        .locator('a[href*="/expenses/by-event/"]')
        .filter({ hasText: name })
        .first()
        .click();
    await expect(page).toHaveURL(/\/expenses\/by-event\/[^/?]+/);
});

// Only the board sees this field; leaving it alone files the claim in one's own
// name, so naming someone is what proves it reaches the roster at all.
When('I pay the claim back to {string}', async ({ page }, name: string) => {
    await pickerTrigger(page, 'Pay back to').click();
    await openSheet(page).getByRole('button', { name }).click();
});

// Claims are reached from a musician's page, an event's page or a member's own
// list, which are three different lists of the same links.
function claimLink(page: Page, description: string): Locator {
    return page
        .locator('a[href*="/expenses/"]')
        .filter({ hasText: description });
}

When('I open the claim {string}', async ({ page }, description: string) => {
    await claimLink(page, description).first().click();
    await expect(page).toHaveURL(CLAIM_URL);
});

When('I switch to the {string} view', async ({ page }, name: string) => {
    await page
        .getByRole('navigation', { name: 'Expenses' })
        .getByRole('link', { name, exact: true })
        .click();
});

When('I open the first musician', async ({ page }) => {
    await page.locator('a[href*="/expenses/by-musician/"]').first().click();
    await expect(page).toHaveURL(/\/expenses\/by-musician\//);
});

// Opens the confirmation without answering it: the scenario is about what the
// dialog says, and confirming would take the member off the band for every
// scenario sharing this worker's database.
When('I start removing them', async ({ page }) => {
    await page
        .getByRole('button', { name: 'Remove from band', exact: true })
        .first()
        .click();
});

When('I open the musician {string}', async ({ page }, name: string) => {
    await page
        .locator('a[href*="/expenses/by-musician/"]')
        .filter({ hasText: name })
        .first()
        .click();
    await expect(page).toHaveURL(/\/expenses\/by-musician\//);
});

When('I open the first event', async ({ page }) => {
    await page.locator('a[href*="/expenses/by-event/"]').first().click();
    await expect(page).toHaveURL(/\/expenses\/by-event\//);
});

// Filing a claim goes back to the list. The toast it shows opens the claim.
When('I view the claim just submitted', async ({ page }) => {
    await expect(page).not.toHaveURL(/\/expenses\/new/);
    await page.getByRole('button', { name: 'View', exact: true }).click();
    await expect(page).toHaveURL(CLAIM_URL);
});

When('I settle the open claim', async ({ page }) => {
    // One step: the button carries the amount set, e.g. "Reimburse €12.50".
    await page.getByRole('button', { name: /^Reimburse / }).click();
    // Leaving the claim is the whole signal: the list returned to carries its
    // own Reimburse button for whatever is still pending, so counting buttons
    // would never reach zero. What the claim became is asserted by the scenario.
    await expect(page).not.toHaveURL(CLAIM_URL);
});

/** The field of the open claim that holds the amount to reimburse. */
function reimburseField(page: Page): Locator {
    return page.getByRole('button', { name: /^To reimburse / });
}

/** Open the adjustment sheet of the open claim, change it, and apply. */
async function adjust(
    page: Page,
    change: (sheet: Locator) => Promise<void>,
): Promise<void> {
    await reimburseField(page).click();
    const sheet = page.getByRole('dialog', { name: 'To reimburse' });
    await expect(sheet).toBeVisible();
    await change(sheet);
    await sheet.getByRole('button', { name: 'Apply', exact: true }).click();
    await expect(sheet).toBeHidden();
}

// A shortcut of the sheet: "Full", "¾" down to "0".
When(
    'I adjust the amount to reimburse to {string}',
    async ({ page }, shortcut: string) => {
        await adjust(page, (sheet) =>
            sheet.getByRole('radio', { name: shortcut, exact: true }).click(),
        );
    },
);

When(
    'I adjust the share to reimburse to {string}',
    async ({ page }, share: string) => {
        await adjust(page, (sheet) =>
            sheet.getByLabel('Share (%)').fill(share),
        );
    },
);

When("I go back to the category's share", async ({ page }) => {
    await adjust(page, (sheet) =>
        sheet
            .getByRole('button', { name: /^Back to the category's share/ })
            .click(),
    );
});

Then(
    'the amount to reimburse reads {string}',
    async ({ page }, amount: string) => {
        await expect(reimburseField(page)).toContainText(amount);
    },
);

/** The amount field of one pending claim on a musician's page. */
function claimReimburseField(page: Page, description: string): Locator {
    return page.getByRole('button', {
        // The name reads "Reimbursed · <category> · <title> <amount> · <share>".
        name: new RegExp(`^Reimbursed · .*${description} `),
    });
}

When(
    'I set the amount to reimburse for {string} to nothing',
    async ({ page }, description: string) => {
        await claimReimburseField(page, description).click();
        const sheet = page.getByRole('dialog', { name: 'To reimburse' });
        await sheet.getByRole('radio', { name: '0', exact: true }).click();
        await sheet.getByRole('button', { name: 'Apply', exact: true }).click();
        await expect(sheet).toBeHidden();
    },
);

When(
    'I write the note to the musician {string}',
    async ({ page }, note: string) => {
        await page.getByLabel('Note to the musician').fill(note);
    },
);

Then(
    'the amount to reimburse for {string} reads {string}',
    async ({ page }, description: string, share: string) => {
        // The name ends with the share: the field itself hides it on a
        // narrow page.
        const field = claimReimburseField(page, description);
        await expect(field).toHaveAccessibleName(new RegExp(` ${share}$`));
    },
);

Then(
    'the note to the musician reads {string}',
    async ({ page }, note: string) => {
        await expect(page.getByLabel('Note to the musician')).toHaveValue(note);
    },
);

When(
    'I settle the open claim for nothing with the note {string}',
    async ({ page }, note: string) => {
        await adjust(page, (sheet) =>
            sheet.getByRole('radio', { name: '0', exact: true }).click(),
        );
        await page.getByLabel('Note to the musician').fill(note);
        await page
            .getByRole('button', { name: 'Close without reimbursement' })
            .click();
        await expect(page).not.toHaveURL(CLAIM_URL);
    },
);

When('I cancel the open claim', async ({ page }) => {
    // Delete lives on the edit page, one hop past the detail.
    await page
        .getByRole('link', { name: 'Edit', exact: true })
        .filter({ visible: true })
        .first()
        .click();
    await expect(page).toHaveURL(/\/expenses\/[0-9a-f-]+\/edit$/);
    const deleteButton = page.getByRole('button', {
        name: 'Delete expense',
        exact: true,
    });
    await expect(deleteButton).toBeVisible();
    await deleteButton.click();
    const dialog = page.getByRole('alertdialog');
    await expect(dialog).toBeVisible();
    await dialog.locator('footer button').last().click();
    await expect(page).toHaveURL(/\/expenses(\?|$)/);
    // Wait for the edit page to unmount (its Delete action gone) so the list has settled.
    await expect(deleteButton).toHaveCount(0);
});

Then(
    'the claim {string} reads {string}',
    async ({ page }, description: string, text: string) => {
        await expect(claimLink(page, description).first()).toContainText(text);
    },
);

Then(
    'the {string} row reads {string}',
    async ({ page }, event: string, text: string) => {
        await expect(
            page
                .locator('a[href*="/expenses/by-event/"]')
                .filter({ hasText: event }),
        ).toContainText(text);
    },
);

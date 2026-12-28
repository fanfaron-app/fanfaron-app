import { expect, type Page } from '@playwright/test';
import { createBdd } from 'playwright-bdd';
import { stored, test } from '../fixtures';
import {
    bandCreatedAt,
    getFanfareSlug,
    setBandAge,
    setBandCover,
} from '../helpers/db';

const { Given, When, Then } = createBdd(test);

const fanfareSlug = getFanfareSlug();

// The seeded bands have cover. These take it back, before signing in, so the
// app reads the band's state when it loads.

Given('the band is read-only', async ({ workerServers }) => {
    setBandCover(workerServers.dbPath, fanfareSlug, 'read_only');
});

Given('the band was created two months ago', async ({ workerServers }) => {
    setBandAge(workerServers.dbPath, fanfareSlug, 60);
});

Given('the band is in its free months', async ({ workerServers }) => {
    setBandCover(workerServers.dbPath, fanfareSlug, 'free');
});

When('I try to create an event', async ({ page }) => {
    // Forced: Playwright waits for a control announced as disabled to come
    // back, where a musician taps it and reads why.
    await page
        .getByRole('link', { name: 'New event' })
        .filter({ visible: true })
        .first()
        .click({ force: true });
});

Then('I am still on the events page', async ({ page }) => {
    await expect(page).toHaveURL(new RegExp(`/fanfare/${fanfareSlug}/events$`));
});

Then('the band says it is read-only', async ({ page }) => {
    await expect(
        page.getByRole('region', { name: 'Band status' }),
    ).toContainText('Test Fanfare is read-only.');
});

Then('the band does not say it is read-only', async ({ page }) => {
    // The page is there first: an absent page would pass the count too.
    await expect(page.locator('[data-page-content]')).toBeVisible();
    await expect(page.getByRole('region', { name: 'Band status' })).toHaveCount(
        0,
    );
});

Then('the band does not ask for an email address', async ({ page }) => {
    // The request comes with the band, and the page with it.
    await expect(page.locator('[data-page-content]')).toBeVisible();
    await expect(
        page.getByRole('region', { name: 'Add an email address' }),
    ).toHaveCount(0);
});

// --- Pricing ---

Then(
    'the pricing shows {string} a month and {string} a year',
    async ({ page }, monthly: string, yearly: string) => {
        for (const [label, amount] of [
            ['Monthly', monthly],
            ['Yearly', yearly],
        ]) {
            await expect(
                page.getByRole('listitem').filter({ hasText: label }),
            ).toContainText(amount);
        }
    },
);

// --- Subscription ---

const subscriptionUrl = `/fanfare/${fanfareSlug}/settings/subscription`;

declare module '../fixtures' {
    interface ScenarioState {
        /** The checkout page the fake Mollie opened last, to settle it as
         *  the bank. */
        checkoutUrl?: string;
    }
}

When('I open the subscription settings', async ({ page }) => {
    await page.goto(subscriptionUrl);
});

When('I open the band settings', async ({ page }) => {
    await page.goto(`/fanfare/${fanfareSlug}/settings`);
    await expect(page.locator('[data-page-content]')).toBeVisible();
});

Then(
    'I can pick {string} or {string}',
    async ({ page }, first: string, second: string) => {
        for (const name of [first, second]) {
            await expect(
                page.getByRole('radio', { name: new RegExp(`^${name}`) }),
            ).toBeVisible();
        }
    },
);

Then(
    'I can pay by {string} or {string}',
    async ({ page }, first: string, second: string) => {
        for (const name of [first, second]) {
            await expect(
                page.getByRole('radio', { name: new RegExp(`^${name}`) }),
            ).toBeEnabled();
        }
    },
);

Then('I can pay one year by {string}', async ({ page }, name: string) => {
    await page.getByRole('radio', { name: /^Every year/ }).check();
    await expect(
        page.getByRole('radio', { name: new RegExp(`^${name}`) }),
    ).toBeEnabled();
});

/** Pick a rhythm and a way to pay, and go on to its form. */
async function choose(page: Page, rhythm: string, way: string): Promise<void> {
    await page.goto(subscriptionUrl);
    await page.getByRole('radio', { name: new RegExp(`^${rhythm}`) }).check();
    await page.getByRole('radio', { name: new RegExp(`^${way}`) }).check();
    await page.getByRole('button', { name: 'Continue' }).click();
    await expect(page.getByLabel('Street address')).toBeVisible();
}

Given('I chose a monthly subscription by card', async ({ page }) => {
    await choose(page, 'Every month', 'Card');
});

Given(
    'I chose a monthly subscription by SEPA direct debit',
    async ({ page }) => {
        await choose(page, 'Every month', 'SEPA direct debit');
    },
);

Given('I chose one year by bank transfer', async ({ page }) => {
    await choose(page, 'Every year', 'Bank transfer');
});

/** Give the band's number and address on the invoices. */
async function fillAddress(page: Page): Promise<void> {
    await page.getByLabel('SIREN or RNA number').fill('123456789');
    await page.getByLabel('Street address').fill('1 Harbour Street');
    await page.getByLabel('Postal code').fill('44000');
    await page.getByLabel('City', { exact: true }).fill('Nantes');
}

const TERMS = 'I accept the sales terms.';
const MANDATE = 'I accept the direct debit mandate and the sales terms.';

/** Tick the box the scenario consents with, by its name. A box the scenario
 *  does not expect stays unticked, and the form then refuses to go on. The
 *  box itself is hidden under its row, so the row takes the click. */
async function accept(page: Page, consent: string): Promise<void> {
    const box = page.getByRole('checkbox', { name: consent, exact: true });
    await box.locator('xpath=..').click();
    await expect(box).toBeChecked();
}

When('I fill in the invoice address', async ({ page }) => {
    await fillAddress(page);
});

// The browser stops the form at the box it requires and focuses it. The
// page is already on the form, so its address proves nothing.
Then('I cannot go on before I accept the sales terms', async ({ page }) => {
    const writes: string[] = [];
    page.on('request', (request) => {
        if (request.method() !== 'GET' && request.url().includes('/api/'))
            writes.push(`${request.method()} ${request.url()}`);
    });
    const terms = page.getByRole('checkbox', { name: TERMS });
    await page.getByRole('button', { name: 'Enter the card' }).click();
    await expect(terms).toBeFocused();
    await expect(terms).not.toBeChecked();
    expect(writes).toEqual([]);
});

Then(
    'I see that the first payment is when the free months end',
    async ({ page, workerServers }) => {
        const created = bandCreatedAt(workerServers.dbPath, fanfareSlug);
        // Six months later, on the same day or the last of a shorter month,
        // as the server counts them, in France.
        const end = new Date(created);
        end.setUTCDate(1);
        end.setUTCMonth(end.getUTCMonth() + 6);
        const lastDay = new Date(
            Date.UTC(end.getUTCFullYear(), end.getUTCMonth() + 1, 0),
        ).getUTCDate();
        end.setUTCDate(Math.min(created.getUTCDate(), lastDay));
        end.setUTCHours(created.getUTCHours(), created.getUTCMinutes());
        const day = end.toLocaleDateString('en-US', {
            year: 'numeric',
            month: 'short',
            day: 'numeric',
            timeZone: 'Europe/Paris',
        });
        await expect(
            page.getByText(`First payment: €10 on ${day}`),
        ).toBeVisible();
    },
);

When(
    "I enter my card on Mollie's page and it is {string}",
    async ({ page }, outcome: string) => {
        await fillAddress(page);
        await accept(page, TERMS);
        await page.getByRole('button', { name: 'Enter the card' }).click();
        await page.waitForURL(/\/fake-mollie\/checkout\//);
        await page.getByRole('button', { name: outcome, exact: true }).click();
    },
);

Then('I am back in the subscription settings', async ({ page }) => {
    await expect(page).toHaveURL(new RegExp(`${subscriptionUrl}$`));
});

/** Sign the mandate on its form, and subscribe. */
async function signMandate(page: Page, iban: string): Promise<void> {
    await page.getByLabel('IBAN').fill(iban);
    await fillAddress(page);
    await accept(page, MANDATE);
    // Signed means the server answered: a step that leaves the page next would
    // otherwise race the request.
    const answer = page.waitForResponse(
        (response) =>
            response.request().method() === 'POST' &&
            response.url().endsWith('/direct-debit'),
    );
    await page
        .getByRole('button', { name: 'Sign the mandate and subscribe' })
        .click();
    await answer;
}

When(
    'I sign the mandate with the IBAN {string}',
    async ({ page }, iban: string) => {
        await signMandate(page, iban);
    },
);

// --- Paying more than the price ---

const SUPPORT_BOX = 'Pay more than the price, to support Fanfaron.app';

/** Subscribe monthly by direct debit, at the price or at the total given in
 *  euros, and wait for the settings to show the subscription. */
async function subscribeByDebit(page: Page, total?: string): Promise<void> {
    await page.goto(subscriptionUrl);
    await page.getByRole('radio', { name: /^Every month/ }).check();
    if (total !== undefined) {
        await page.getByRole('checkbox', { name: SUPPORT_BOX }).check();
        await page.getByLabel('Amount, each month').fill(total);
    }
    await page.getByRole('radio', { name: /^SEPA direct debit/ }).check();
    await page.getByRole('button', { name: 'Continue' }).click();
    await expect(page.getByLabel('Street address')).toBeVisible();
    await signMandate(page, 'NL55INGB0000000000');
    await expect(page.getByText('Active', { exact: true })).toBeVisible();
}

Given('I subscribed monthly by SEPA direct debit', async ({ page }) => {
    await subscribeByDebit(page);
});

Given(
    'I subscribed monthly by SEPA direct debit, paying {string}',
    async ({ page }, total: string) => {
        await subscribeByDebit(page, total);
    },
);

When('I choose to pay by {string}', async ({ page }, way: string) => {
    await page.getByRole('radio', { name: new RegExp(`^${way}`) }).check();
});

Then('the {string} box is not ticked', async ({ page }, name: string) => {
    await expect(page.getByRole('checkbox', { name })).not.toBeChecked();
});

Then(
    'I see a total of {string} each month, with {string} of support',
    async ({ page }, total: string, support: string) => {
        const recap = page
            .locator('dl')
            .filter({ hasText: 'Total, each month' });
        await expect(
            recap.locator('div').filter({ hasText: 'Support' }),
        ).toContainText(support);
        await expect(
            recap.locator('div').filter({ hasText: 'Total, each month' }),
        ).toContainText(total);
    },
);

Then('the next payment is {string}', async ({ page }, amount: string) => {
    const next = page
        .locator('dt', { hasText: 'Next payment' })
        .locator('xpath=following-sibling::dd[1]');
    await expect(next).toContainText(`${amount} on `);
});

When('I ask Mollie for the transfer details', async ({ page, ctx }) => {
    await fillAddress(page);
    await accept(page, TERMS);
    await page
        .getByRole('button', { name: 'Get the transfer details' })
        .click();
    await page.waitForURL(/\/fake-mollie\/checkout\//);
    ctx.checkoutUrl = page.url();
    // Mollie's page gives the bank details; the board comes back to the app.
    await page.goto(subscriptionUrl);
});

When('Mollie receives the transfer', async ({ page, ctx }) => {
    const checkoutUrl = stored(
        ctx.checkoutUrl,
        'I ask Mollie for the transfer details',
    );
    const response = await page.request.post(checkoutUrl, {
        form: { outcome: 'paid' },
        maxRedirects: 0,
    });
    expect(response.status()).toBe(303);
});

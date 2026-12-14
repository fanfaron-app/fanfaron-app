import { readFileSync } from 'node:fs';
import type { Locator, Page } from '@playwright/test';
import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';
import { getFanfareSlug } from '../helpers/db';
import { pickerField, pickInField } from '../helpers/picker';
import { PAGE_ROUTE_REMAP } from '../helpers/routes';
import { afterSave } from '../helpers/saving';

const { Given, When, Then } = createBdd(test);

const fanfareSlug = getFanfareSlug();

// --- Auth ---

Given('I am logged in as a board member', async () => {
    // No-op: board auth is the default fixture.
});

Given('I am logged in as a member', async ({ page, workerServers }) => {
    const state = JSON.parse(
        readFileSync(workerServers.memberStatePath, 'utf-8'),
    );
    await page.context().clearCookies();
    await page.context().addCookies(state.cookies);
});

// --- Navigation ---

Given('I navigate to the {word} page', async ({ page }, pageName: string) => {
    // The profile is the first pane of the settings menu.
    if (pageName === 'profile') {
        await page.goto('/settings');
        return;
    }
    const path = PAGE_ROUTE_REMAP[pageName] ?? pageName;
    await page.goto(`/fanfare/${fanfareSlug}/${path}`);
});

Given('I navigate to the display settings', async ({ page }) => {
    await page.goto('/settings/display');
});

Given('I navigate to the new event page', async ({ page }) => {
    await page.goto(`/fanfare/${fanfareSlug}/events/new`);
});

Given('I navigate to the all-bands events page', async ({ page }) => {
    await page.goto('/fanfare/all/events');
});

Given('I navigate to the all-bands activity page', async ({ page }) => {
    await page.goto('/fanfare/all/activity');
});

Given('I open the band creation page', async ({ page }) => {
    await page.goto('/fanfares/new');
});

// --- Clicks ---

When('I click the {string} button', async ({ page }, name: string) => {
    // A segmented button exposes its options as radios rather than buttons; what
    // the scenario names is the accessible name, whichever role carries it.
    const button = page.getByRole('button', { name, exact: true });
    const radio = page.getByRole('radio', { name, exact: true });
    await button.or(radio).first().click();
});

// Edit pages have no Save button: a field saves when it is left, and leaving
// the page sends what is still pending. Wait for the save, then go back to the
// item the way a reader would: the header's Back, or the browser's.
When('I leave the editor', async ({ page }) => {
    await page.evaluate(() => (document.activeElement as HTMLElement)?.blur());
    await expect(page.locator('form[aria-busy="true"]')).toHaveCount(0);
    await expect(page.getByText(/^Not saved/)).toHaveCount(0);
    const back = page
        .getByRole('link', { name: 'Back', exact: true })
        .filter({ visible: true });
    if (await back.count()) await back.first().click();
    else await page.goBack();
    await expect(page).not.toHaveURL(/\/edit(\?|$)/);
});

// The browser's back button, the Android back button and the back gesture all
// go back in the history.
When('I go back', async ({ page }) => {
    await page.goBack();
});

When('I click the {string} link', async ({ page }, name: string) => {
    // A named action can appear more than once (header action + empty-state CTA
    // pointing to the same destination); click the first visible one.
    await page
        .getByRole('link', { name })
        .filter({ visible: true })
        .first()
        .click();
});

/** Press an arrow key on a detail and wait for its neighbour's address, so
 *  the next step does not read the page being left. The arrow keys use the
 *  swipe's links. */
async function pressArrow(page: Page, key: 'ArrowLeft' | 'ArrowRight') {
    const before = page.url();
    await page.keyboard.press(key);
    await expect(page).not.toHaveURL(before);
}

When('I go to the next one', async ({ page }) => {
    await pressArrow(page, 'ArrowRight');
});

When('I go to the previous one', async ({ page }) => {
    await pressArrow(page, 'ArrowLeft');
});

// --- Forms ---

/** Type a value into the field the spec names.
 *
 * There used to be three steps here — "field", "placeholder" and "textbox" —
 * which were not three acts but three Playwright locators, picked by whichever
 * one happened to work when the scenario was written. Which of the three a form
 * offers is a detail of how it was built, so the spec names the field and this
 * tries them in order of preference: a label is the field's real name, an
 * accessible name is the next best, a placeholder is a last resort and the one
 * that breaks as soon as the form gains a proper label.
 *
 * Ambiguity stays strict on purpose. `fill` throws when a strategy matches more
 * than one field, rather than quietly filling the first — picking one is how a
 * scenario ends up asserting something nobody meant. */
When(
    'I fill in {string} with {string}',
    async ({ page }, name: string, value: string) => {
        const strategies = [
            page.getByLabel(name),
            page.getByRole('textbox', { name }),
            page.getByPlaceholder(name),
        ];
        // count() does not auto-wait, so the form may still be rendering when
        // the preference loop below runs. Wait on the union first.
        await expect(
            strategies.reduce((all, one) => all.or(one)).first(),
        ).toBeVisible();
        for (const field of strategies) {
            if (await field.count()) {
                await field.fill(value);
                return;
            }
        }
        throw new Error(`No field labelled, named or placeheld "${name}"`);
    },
);

When('I toggle the {string} checkbox', async ({ page }, label: string) => {
    await page.getByRole('checkbox', { name: label }).click();
});

// Notification preferences share section names (Events, Announcements) with the
// per-band section toggles, so scope to the "Notification preferences" card.
// Like the section toggles these are Skeleton switches whose checkbox is
// sr-only, so click the visible label text.
// The switch flips at once and saves in the background. Wait for the save:
// a reload right after the click would otherwise cancel it.
When('I toggle the {string} notification', async ({ page }, label: string) => {
    const card = page.getByText('Notification preferences').locator('..');
    const saved = page.waitForResponse(
        (response) =>
            response.url().endsWith('/notification-preferences') &&
            response.request().method() === 'PATCH',
        { timeout: 10_000 },
    );
    await card.getByText(label, { exact: true }).click();
    expect((await saved).ok()).toBe(true);
});

// Every category defaults to on, so "off" is what a toggle leaves behind. The
// switch itself is the assertion rather than the card's title: reading the title
// back would pass even if the preference never reached the server.
Then('the {string} notification is off', async ({ page }, label: string) => {
    const card = page.getByText('Notification preferences').locator('..');
    await expect(
        card.getByRole('checkbox', { name: label, exact: true }),
    ).not.toBeChecked();
});

When('I reload the page', async ({ page }) => {
    await page.reload();
});

// The Skeleton Switch hides its checkbox (sr-only); its <label for> is what
// flips it, so click the visible label text inside the "Sections" group.
When('I toggle the {string} section', async ({ page }, label: string) => {
    const group = page
        .getByRole('heading', { name: 'Features' })
        .locator('../..');
    await group.getByText(label, { exact: true }).click();
});

When('I blur the {string} field', async ({ page }, label: string) => {
    await page.getByLabel(label).blur();
});

When(
    'I leave the {string} field and it saves',
    async ({ page }, label: string) => {
        const field = page.getByLabel(label);
        const value = await field.inputValue();
        await afterSave(page, () => field.blur(), value);
    },
);

When(
    'I blur the {string} placeholder',
    async ({ page }, placeholder: string) => {
        await page.getByPlaceholder(placeholder).blur();
    },
);

/** An option the scenario names: a radio for a choice (the date filter, an
 *  attendance answer), a link for a view, which is a page of its own, or a
 *  plain button. */
function option(page: Page, name: string): Locator {
    return page
        .getByRole('button', { name, exact: true })
        .or(page.getByRole('link', { name, exact: true }))
        .or(page.getByRole('radio', { name, exact: true }))
        .first();
}

When('I select the {string} option', async ({ page }, name: string) => {
    const choice = option(page, name);
    // A view is a link. Without waiting for the navigation, a following step can
    // click the outgoing page's toggle and be silently ignored — which is what
    // made "Switch back to list view" flaky under load.
    const href = await choice.getAttribute('href');
    await choice.click();
    if (href) {
        const target = new URL(href, page.url()).pathname;
        await page.waitForURL((url) => url.pathname === target);
    }
});

When(
    'I select {string} from the {string} combobox',
    async ({ page }, value: string, label: string) => {
        // A native select, or a field that opens a picker sheet. Wait for
        // one of them first: count() does not wait for the page to render.
        const select = page.getByLabel(label).and(page.locator('select'));
        await select.or(pickerField(page, label)).first().waitFor();
        if (await select.count()) {
            await select.selectOption({ label: value });
        } else {
            await pickInField(page, label, value);
        }
    },
);

// --- Dialog ---

When('I confirm the dialog', async ({ page }) => {
    const dialog = page.getByRole('alertdialog');
    await expect(dialog).toBeVisible();
    await dialog.locator('footer button').last().click();
});

// --- Assertions ---

Then('I see the heading {string}', async ({ page }, text: string) => {
    await expect(
        page.getByRole('heading', { name: text }).first(),
    ).toBeVisible();
});

// A heading that comes from a request shows late: wait for the page to settle
// before saying it is not there.
Then('I do not see the heading {string}', async ({ page }, text: string) => {
    await page.waitForLoadState('networkidle');
    await expect(page.getByRole('heading', { name: text })).toHaveCount(0);
});

Then('I see the text {string}', async ({ page }, text: string) => {
    // Find the first visible element matching the text (hidden popover content may precede visible elements in DOM)
    const all = page.getByText(text);
    await expect(async () => {
        const count = await all.count();
        for (let i = 0; i < count; i++) {
            if (await all.nth(i).isVisible()) return;
        }
        throw new Error(`No visible element with text "${text}"`);
    }).toPass({ timeout: 5000 });
});

// `.first()`, because a bare locator matching several elements raises a strict
// mode error *immediately* instead of retrying — so a check that should have
// waited for a deletion to reach the DOM failed on its first evaluation. Text
// usually matches more than one node anyway: a list row, a heading and the
// detail pane all carry it. With no match at all, `first()` is simply not
// visible, which is exactly what this step asserts.
Then('I do not see the text {string}', async ({ page }, text: string) => {
    await expect(page.getByText(text).first()).not.toBeVisible();
});

Then('I see text matching {string}', async ({ page }, pattern: string) => {
    const all = page.getByText(new RegExp(pattern));
    await expect(async () => {
        const count = await all.count();
        for (let i = 0; i < count; i++) {
            if (await all.nth(i).isVisible()) return;
        }
        throw new Error(`No visible element matching "${pattern}"`);
    }).toPass({ timeout: 5000 });
});

Then('I see the {string} dialog', async ({ page }, name: string) => {
    await expect(page.getByRole('dialog', { name })).toBeVisible();
});

Then('I see the {string} button', async ({ page }, name: string) => {
    await expect(page.getByRole('button', { name })).toBeVisible();
});

Then('I do not see the {string} button', async ({ page }, name: string) => {
    await expect(page.getByRole('button', { name })).not.toBeVisible();
});

Then('I see the {string} option', async ({ page }, name: string) => {
    await expect(option(page, name)).toBeVisible();
});

Then('I see the {string} link', async ({ page }, name: string) => {
    // A named action can appear more than once (e.g. a header action plus an
    // empty-state CTA), so assert that at least one such link is visible.
    const links = page.getByRole('link', { name });
    await expect(async () => {
        const count = await links.count();
        for (let i = 0; i < count; i++) {
            if (await links.nth(i).isVisible()) return;
        }
        throw new Error(`No visible link named "${name}"`);
    }).toPass({ timeout: 5000 });
});

Then('I do not see the {string} link', async ({ page }, name: string) => {
    await expect(page.getByRole('link', { name })).not.toBeVisible();
});

/** Where each named page lives.
 *
 * The table exists so that a route never appears in a .feature file. Thirty-five
 * assertions used to spell out their own regular expression — a character class
 * in a document meant to state requirements, and thirty-five places to edit the
 * day a route moves. Naming them one step each would have traded that for twenty
 * near-identical step definitions, which is the other way to make a suite
 * unreadable, so they share one step and this table. */
const PAGE_ROUTES: Record<string, RegExp> = {
    home: /\/$/,
    activity: /\/activity(\?|$)/,
    verification: /\/verify$/,
    welcome: /\/welcome$/,
    settings: /\/settings$/,
    'email settings': /\/settings\/email$/,
    'sign-in settings': /\/settings\/contact$/,
    'personal calendar feeds': /^[^?]*:\/\/[^/]+\/settings\/calendar$/,
    'band calendar feeds': /\/fanfare\/[^/]+\/settings\/calendar$/,
    members: /\/settings\/members$/,
    'member invitation': /\/settings\/members\/invite/,
    'band creation': /\/fanfares\/new$/,
    start: /\/start$/,
    'new band': /\/settings\/new-band$/,
    'invitation link': /\/join\//,
    events: /\/events$/,
    event: /\/events\/[0-9a-f-]+$/,
    'attendance matrix': /\/events\/matrix/,
    'new event': /\/events\/new$/,
    'getting started': /\/getting-started$/,
    'expenses by musician': /\/expenses\/by-musician$/,
    'all-bands activity': /\/fanfare\/all\/activity(\?|$)/,
    'all-bands expenses by musician': /\/fanfare\/all\/expenses\/by-musician$/,
    'all-bands expenses for one musician':
        /\/fanfare\/all\/expenses\/by-musician\//,
    'all-bands expenses by event': /\/fanfare\/all\/expenses\/by-event$/,
    'all-bands expenses for one event': /\/fanfare\/all\/expenses\/by-event\//,
    'all-bands setlists': /\/fanfare\/all\/partitions\/setlists$/,
};

Then('I am on the {string} page', async ({ page }, name: string) => {
    const route = PAGE_ROUTES[name];
    if (!route) {
        const known = Object.keys(PAGE_ROUTES).sort().join(', ');
        throw new Error(`Unknown page "${name}". Known pages: ${known}`);
    }
    await expect(page).toHaveURL(route);
});

// Kept for the one scenario whose subject is the URL itself — the all-bands view
// mirroring its period filter into the query string. Naming that page would
// delete the requirement it exists to state.
Then('the URL matches {string}', async ({ page }, pattern: string) => {
    await expect(page).toHaveURL(new RegExp(pattern));
});

Then(
    'the {string} field has value {string}',
    async ({ page }, name: string, value: string) => {
        await expect(
            page.getByRole('textbox', { name: new RegExp(name, 'i') }),
        ).toHaveValue(value);
    },
);

Then('the {string} button is disabled', async ({ page }, name: string) => {
    await expect(page.getByRole('button', { name })).toBeDisabled();
});

Then('the {string} button is enabled', async ({ page }, name: string) => {
    await expect(page.getByRole('button', { name })).toBeEnabled();
});

Then('the {string} button is pressed', async ({ page }, name: string) => {
    await expect(
        page.getByRole('button', { name, exact: true }),
    ).toHaveAttribute('aria-pressed', 'true');
});

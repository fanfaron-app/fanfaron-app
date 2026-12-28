import type { Page } from '@playwright/test';
import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';
import {
    addSetlistTune,
    attachSetlist,
    createEvent,
    createSetlist,
    getFanfareSlug,
    getSetlistId,
    seedMemberPiece,
    seedPartlessPiece,
    setPieceComposer,
    setSetlistActive,
} from '../helpers/db';

const { Given, When, Then, Before } = createBdd(test);

const fanfareSlug = getFanfareSlug();

// Per-scenario context (reset in Before): the setlist under test and the events
// created so far, so later steps reuse the same rows.
let currentSetlistId = '';
let currentEventId = '';
const eventIds = new Map<string, string>();

// The ids point into the database, which is back to the seed for each scenario.
Before(() => {
    currentSetlistId = '';
    currentEventId = '';
    eventIds.clear();
});

function ensureEvent(dbPath: string, name: string): string {
    const existing = eventIds.get(name);
    if (existing) return existing;
    const id = createEvent(dbPath, fanfareSlug, name, '2027-09-01T20:00:00Z');
    eventIds.set(name, id);
    return id;
}

function parseTitles(tunes: string): string[] {
    return tunes
        .split(',')
        .map((t) => t.trim())
        .filter(Boolean);
}

function ensurePieces(dbPath: string, titles: string[]): void {
    for (const title of titles) seedMemberPiece(dbPath, fanfareSlug, title);
}

/** Tune titles currently listed, in DOM order (the reading pane / master).
 *  The setlist is the first query parameter in a band's scope but comes after
 *  ?f= in the aggregated one, so match the parameter rather than the "?". */
async function tuneTitles(page: Page): Promise<string[]> {
    return (await page.locator('a[href*="setlist="]').allTextContents()).map(
        (t) => t.trim(),
    );
}

/** Tune titles on the setlist edit page, in DOM order. Scoped to the editable
 *  rows (the only ones with a "Remove" button) so the reading master — which is
 *  also on screen on desktop and not reloaded after a mutation — is ignored.
 *  Matched on the attribute rather than the role: the sheet that adds tunes
 *  hides the page from the accessibility tree while it is open. */
function editRows(page: Page) {
    return page
        .locator('li')
        .filter({ has: page.locator('button[aria-label="Remove"]') });
}
/** Every row's text, read in one call.
 *
 * One call because these titles are read inside `expect.poll`, while the list
 * they describe is being changed by the thing under test. Counting first and
 * then reading `nth(i)` is two calls with a gap: a row removed in that gap
 * leaves `textContent()` waiting for an element that will never come, the poll's
 * own timeout fires with the callback still pending, and the failure reads as
 * "the app never removed the row" — measured at 3 in 8 on four workers, with the
 * page in the expected state and the same predicate returning the right answer
 * the instant it was asked again. */
async function editTuneTitles(page: Page): Promise<string[]> {
    return (await editRows(page).allTextContents()).map((t) => t.trim());
}

// --- Setup (Given): direct DB inserts ---

Given('I have a setlist {string}', async ({ workerServers }, name: string) => {
    currentSetlistId = createSetlist(workerServers.dbPath, fanfareSlug, name);
});

Given(
    'there is a setlist {string}',
    async ({ workerServers }, name: string) => {
        currentSetlistId = createSetlist(
            workerServers.dbPath,
            fanfareSlug,
            name,
        );
    },
);

// Seeded before the setlist that lists it: the tune steps only create a piece
// when none goes by that title, so this one keeps its lack of parts.
Given('the piece {string} has no part', async ({ workerServers }, title) => {
    seedPartlessPiece(workerServers.dbPath, fanfareSlug, title);
});

Given(
    'I have a setlist {string} with tunes {string}',
    async ({ workerServers }, name: string, tunes: string) => {
        const titles = parseTitles(tunes);
        ensurePieces(workerServers.dbPath, titles);
        currentSetlistId = createSetlist(
            workerServers.dbPath,
            fanfareSlug,
            name,
        );
        for (const title of titles) {
            addSetlistTune(
                workerServers.dbPath,
                fanfareSlug,
                currentSetlistId,
                title,
            );
        }
    },
);

Given(
    'the setlist {string} with tunes {string} is attached to the event {string}',
    async (
        { workerServers },
        name: string,
        tunes: string,
        eventName: string,
    ) => {
        const titles = parseTitles(tunes);
        ensurePieces(workerServers.dbPath, titles);
        currentSetlistId = createSetlist(
            workerServers.dbPath,
            fanfareSlug,
            name,
        );
        for (const title of titles) {
            addSetlistTune(
                workerServers.dbPath,
                fanfareSlug,
                currentSetlistId,
                title,
            );
        }
        const eventId = ensureEvent(workerServers.dbPath, eventName);
        attachSetlist(workerServers.dbPath, eventId, currentSetlistId);
    },
);

Given(
    'the setlist {string} is attached to the events {string} and {string}',
    async ({ workerServers }, name: string, eventA: string, eventB: string) => {
        currentSetlistId = createSetlist(
            workerServers.dbPath,
            fanfareSlug,
            name,
        );
        for (const eventName of [eventA, eventB]) {
            const eventId = ensureEvent(workerServers.dbPath, eventName);
            attachSetlist(workerServers.dbPath, eventId, currentSetlistId);
        }
    },
);

// --- Navigation ---

Given('I navigate to the setlists view', async ({ page }) => {
    await page.goto(`/fanfare/${fanfareSlug}/partitions/setlists`);
});

When('I open the {string} library tab', async ({ page }, name: string) => {
    // On desktop a band's library preselects the first piece via an async
    // redirect; wait for it to land (URL leaves the bare list) so the tab isn't
    // detached mid-navigation. The aggregated view preselects nothing, so
    // waiting there would just time out.
    if (!page.url().includes('/fanfare/all/')) {
        await page.waitForURL((url) => !url.pathname.endsWith('/partitions'), {
            timeout: 10000,
        });
    }
    // The tabs are links in their own navigation, named after the library.
    await page
        .getByRole('navigation', { name: 'Library view' })
        .getByRole('link', { name, exact: true })
        .click();
});

// --- Board editing ---

When('I create the setlist {string}', async ({ page }, name: string) => {
    await page.getByRole('link', { name: 'New setlist' }).first().click();
    await page.locator('#setlist-name').fill(name);
    await page.getByRole('button', { name: 'Create setlist' }).click();
    await expect(page).toHaveURL(/\/partitions\/setlists\/[0-9a-f-]+/);
    currentSetlistId = new URL(page.url()).pathname.split('/').pop() ?? '';
});

/** The sheet that adds tunes, open over the setlist's edit page. */
async function openTuneSheet(page: Page) {
    await page.goto(
        `/fanfare/${fanfareSlug}/partitions/setlists/${currentSetlistId}/edit`,
    );
    // The button sits under the list, or in the empty state: one at a time.
    await page.getByRole('button', { name: 'Add tunes' }).click();
    await expect(tuneSheet(page)).toBeVisible();
}

/** The sheet that adds tunes, once open. */
function tuneSheet(page: Page) {
    return page.getByRole('dialog', { name: /^Add to / });
}

/** The sheet's row for a piece. */
function sheetRow(page: Page, title: string) {
    return tuneSheet(page)
        .getByRole('group')
        .getByRole('button')
        .filter({ hasText: title });
}

/** Tap each piece once in the open sheet, waiting for each to be saved. */
async function addFromSheet(page: Page, titles: string[]) {
    for (const title of titles) {
        const before = await editTuneTitles(page);
        await tuneSheet(page).getByRole('searchbox').fill(title);
        await sheetRow(page, title).first().click();
        await expect(tuneSheet(page).getByRole('status')).toContainText(
            `${title} added`,
        );
        await expect
            .poll(async () => (await editTuneTitles(page)).length)
            .toBe(before.length + 1);
    }
}

// The sheet stays open: the next step may take the tune back from it.
When(
    'I add the tune {string} to the setlist',
    async ({ page, workerServers }, title: string) => {
        seedMemberPiece(workerServers.dbPath, fanfareSlug, title);
        await openTuneSheet(page);
        await addFromSheet(page, [title]);
    },
);

When(
    'I add the tunes {string} to the setlist',
    async ({ page, workerServers }, tunes: string) => {
        const titles = parseTitles(tunes);
        ensurePieces(workerServers.dbPath, titles);
        await openTuneSheet(page);
        await addFromSheet(page, titles);
        await tuneSheet(page).getByRole('button', { name: 'Done' }).click();
        await expect(tuneSheet(page)).toBeHidden();
    },
);

When('I open the sheet to add tunes', async ({ page }) => {
    await openTuneSheet(page);
});

When('I undo the last tune added', async ({ page }) => {
    await tuneSheet(page).getByRole('button', { name: 'Undo' }).click();
    await expect(tuneSheet(page).getByRole('status')).toContainText(
        'taken back out',
    );
});

When('I search the sheet for {string}', async ({ page }, text: string) => {
    await tuneSheet(page).getByRole('searchbox').fill(text);
});

Given(
    'the piece {string} is by {string}',
    async ({ workerServers }, title: string, composer: string) => {
        setPieceComposer(workerServers.dbPath, fanfareSlug, title, composer);
    },
);

Then(
    'the sheet shows {string} at positions {int} and {int}',
    async ({ page }, title: string, first: number, second: number) => {
        await expect(sheetRow(page, title).first()).toContainText(
            `#${first} · ${second}`,
        );
    },
);

Then('the sheet offers {string}', async ({ page }, title: string) => {
    await expect(sheetRow(page, title).first()).toBeVisible();
});

Then(
    'the sheet offers {string} as archived',
    async ({ page }, title: string) => {
        await expect(sheetRow(page, title).first()).toContainText('Archived');
    },
);

Then(
    'the sheet keeps its height when I search for {string}',
    async ({ page }, text: string) => {
        const sheet = tuneSheet(page);
        // The library is there first, or the sheet would measure a skeleton.
        await expect(sheetRow(page, 'Caravan').first()).toBeVisible();
        const before = (await sheet.boundingBox())?.height;
        await sheet.getByRole('searchbox').fill(text);
        await expect(sheet.getByText('No results')).toBeVisible();
        expect((await sheet.boundingBox())?.height).toBe(before);
    },
);

Given('the server is slow to add tunes', async ({ page }) => {
    await page.route(/\/setlists\/[^/]+\/items$/, async (route) => {
        if (route.request().method() === 'POST') {
            await new Promise((resolve) => setTimeout(resolve, 1500));
        }
        await route.continue();
    });
});

When('I tap {string} in the sheet', async ({ page }, title: string) => {
    await sheetRow(page, title).first().click();
});

Then(
    'the sheet says {string} while {string} is being added',
    async ({ page }, text: string, title: string) => {
        await expect(tuneSheet(page).getByRole('status')).toHaveText(text);
        await expect(sheetRow(page, title).first()).toHaveAttribute(
            'aria-busy',
            'true',
        );
    },
);

Then('the sheet then says {string}', async ({ page }, text: string) => {
    await expect(tuneSheet(page).getByRole('status')).toHaveText(text);
});

Then('the sheet does not offer {string}', async ({ page }, title: string) => {
    // The library is there first: an empty sheet would pass the count too.
    await expect(sheetRow(page, 'Caravan').first()).toBeVisible();
    await expect(sheetRow(page, title)).toHaveCount(0);
});

When(
    'I remove the tune {string} from the setlist',
    async ({ page }, title: string) => {
        await page.goto(
            `/fanfare/${fanfareSlug}/partitions/setlists/${currentSetlistId}/edit`,
        );
        await editRows(page)
            .filter({ hasText: title })
            .first()
            .getByRole('button', { name: 'Remove' })
            .click();
        await expect
            .poll(
                async () =>
                    (await editTuneTitles(page)).filter((t) =>
                        t.includes(title),
                    ).length,
            )
            .toBe(0);
    },
);

When('I rename the setlist to {string}', async ({ page }, name: string) => {
    await page.goto(
        `/fanfare/${fanfareSlug}/partitions/setlists/${currentSetlistId}/edit`,
    );
    // The name saves when its field is left. Wait for the server to have it:
    // a later step loads another page, which would drop a save under way.
    // Bounded: a name equal to the current one sends nothing, and the wait
    // should fail as such rather than as the test's own timeout.
    const saved = page.waitForResponse(
        (response) =>
            response.request().method() === 'PATCH' &&
            /\/setlists\/[^/]+$/.test(new URL(response.url()).pathname),
        { timeout: 10_000 },
    );
    const field = page.getByPlaceholder('Setlist name');
    await field.fill(name);
    await field.blur();
    expect((await saved).ok()).toBe(true);
});

When('I clear the setlist name', async ({ page }) => {
    await page.goto(
        `/fanfare/${fanfareSlug}/partitions/setlists/${currentSetlistId}/edit`,
    );
    const field = page.getByPlaceholder('Setlist name');
    await field.fill('');
    await field.blur();
});

When(
    'I delete the setlist {string}',
    async ({ page, workerServers }, name: string) => {
        const setlistId = getSetlistId(workerServers.dbPath, fanfareSlug, name);
        await page.goto(
            `/fanfare/${fanfareSlug}/partitions/setlists/${setlistId}/edit`,
        );
        // The delete action lives in the page header, which the mobile and desktop
        // bars both render; click the one visible at this viewport.
        await page
            .getByRole('button', { name: 'Delete setlist' })
            .filter({ visible: true })
            .first()
            .click();
        await page
            .getByRole('alertdialog')
            .getByRole('button', { name: 'Delete setlist' })
            .click();
        await expect(page).toHaveURL(/\/partitions\/setlists$/);
    },
);

Given('the server is slow to refuse deleting setlists', async ({ page }) => {
    await page.route(/\/setlists\/[^/]+$/, async (route) => {
        if (route.request().method() !== 'DELETE') return route.continue();
        await new Promise((resolve) => setTimeout(resolve, 1500));
        await route.fulfill({ status: 500, json: {} });
    });
});

When(
    'I confirm deleting the setlist {string}',
    async ({ page, workerServers }, name: string) => {
        const setlistId = getSetlistId(workerServers.dbPath, fanfareSlug, name);
        await page.goto(
            `/fanfare/${fanfareSlug}/partitions/setlists/${setlistId}/edit`,
        );
        await page
            .getByRole('button', { name: 'Delete setlist' })
            .filter({ visible: true })
            .first()
            .click();
        await page
            .getByRole('alertdialog')
            .getByRole('button', { name: 'Delete setlist' })
            .click();
    },
);

Then('the dialog waits for the server', async ({ page }) => {
    const dialog = page.getByRole('alertdialog');
    await expect(
        dialog.getByRole('button', { name: 'Delete setlist' }),
    ).toHaveAttribute('aria-busy', 'true');
    await expect(dialog.getByRole('button', { name: 'Cancel' })).toBeDisabled();
});

Then('the dialog then says {string}', async ({ page }, text: string) => {
    const dialog = page.getByRole('alertdialog');
    await expect(dialog.getByRole('alert')).toHaveText(text);
    await expect(
        dialog.getByRole('button', { name: 'Delete setlist' }),
    ).not.toHaveAttribute('aria-busy');
});

// --- Events ---

/** Go straight to an event's page, without passing through the list.
 *
 * Named "navigate" rather than "open" because that is what separates it from
 * `I open the event`, which clicks the row a user would click. These scenarios
 * are about setlists, not about how one reaches an event, so they take the
 * short way in.
 *
 * ⚠ `ensureEvent` also creates the event when it is missing, which makes this a
 * When that lays down state. Pre-existing, left alone here: fixing it means
 * giving the one scenario that relies on the side effect its own Given. */
When(
    'I navigate to the event {string}',
    async ({ page, workerServers }, name: string) => {
        const eventId = ensureEvent(workerServers.dbPath, name);
        await page.goto(`/fanfare/${fanfareSlug}/events/${eventId}`);
    },
);

When(
    'I edit the event {string}',
    async ({ page, workerServers }, name: string) => {
        currentEventId = ensureEvent(workerServers.dbPath, name);
        await page.goto(
            `/fanfare/${fanfareSlug}/events/${currentEventId}/edit`,
        );
    },
);

/** The sheet that picks the event's setlists, once open. */
function setlistSheet(page: Page) {
    return page.getByRole('dialog', { name: 'Event setlists' });
}

/** Tap the sheet's row of each setlist, then close the sheet. */
async function toggleSetlists(page: Page, names: string[], ticked: boolean) {
    await page.getByRole('button', { name: 'Choose setlists' }).click();
    for (const name of names) {
        const row = setlistSheet(page).getByRole('button', { name });
        await row.click();
        await expect(row).toHaveAttribute('aria-pressed', String(ticked));
    }
    await setlistSheet(page).getByRole('button', { name: 'Done' }).click();
    await expect(setlistSheet(page)).toBeHidden();
}

/** The setlist cards of the event's edit page. */
function setlistCards(page: Page, name: string) {
    return page
        .locator('a[href*="/partitions/setlists/"]')
        .filter({ hasText: name });
}

When(
    'I tick the setlists {string} for the event',
    async ({ page }, setlists: string) => {
        const names = parseTitles(setlists);
        await toggleSetlists(page, names, true);
        for (const name of names) {
            await expect(setlistCards(page, name).first()).toBeVisible();
        }
        // Then view the event, where the tests look for them.
        await page.goto(`/fanfare/${fanfareSlug}/events/${currentEventId}`);
    },
);

/** Wait for the server to take a setlist off the event. The card goes at
 *  once, before the server has heard. */
function detached(page: Page) {
    return page.waitForResponse(
        (response) =>
            response.request().method() === 'DELETE' &&
            /\/events\/[^/]+\/setlists\/[^/]+$/.test(
                new URL(response.url()).pathname,
            ),
    );
}

When(
    'I untick the setlist {string} for the event',
    async ({ page }, name: string) => {
        const saved = detached(page);
        await toggleSetlists(page, [name], false);
        await expect(setlistCards(page, name)).toHaveCount(0);
        expect((await saved).ok()).toBe(true);
    },
);

When(
    'I detach the setlist {string} from the event {string}',
    async ({ page, workerServers }, name: string, eventName: string) => {
        const eventId = ensureEvent(workerServers.dbPath, eventName);
        await page.goto(`/fanfare/${fanfareSlug}/events/${eventId}/edit`);
        // No confirmation: detaching deletes nothing.
        const saved = detached(page);
        await page
            .locator('li')
            .filter({ hasText: name })
            .getByRole('button', { name: 'Remove' })
            .click();
        await expect(setlistCards(page, name)).toHaveCount(0);
        expect((await saved).ok()).toBe(true);
    },
);

// On the event, as in the library: the round button beside the row reads
// the setlist, the row opens it.
When('I play the setlist {string}', async ({ page }, name: string) => {
    await page
        .getByRole('link', { name: `Play ${name}`, exact: true })
        .filter({ visible: true })
        .click();
    await expect(page).toHaveURL(/setlist=/);
});

When(
    'I open the setlist {string} from the event',
    async ({ page }, name: string) => {
        await page
            .getByRole('link', {
                name: new RegExp(
                    `^${name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}`,
                ),
            })
            .filter({ visible: true })
            .click();
        await expect(page).toHaveURL(/\/partitions\/setlists\/[^/?]+$/);
    },
);

When(
    'I open the tune {string} from the setlist {string}',
    async ({ page, workerServers }, title: string, setlist: string) => {
        const setlistId = getSetlistId(
            workerServers.dbPath,
            fanfareSlug,
            setlist,
        );
        await page.goto(
            `/fanfare/${fanfareSlug}/partitions/setlists/${setlistId}`,
        );
        await page
            .locator('a[href*="setlist="]')
            .filter({ hasText: title, visible: true })
            .first()
            .click();
        await expect(page).toHaveURL(/setlist=/);
    },
);

When(
    'I play the tune {string} from the setlist {string}',
    async ({ page, workerServers }, title: string, setlist: string) => {
        const setlistId = getSetlistId(
            workerServers.dbPath,
            fanfareSlug,
            setlist,
        );
        await page.goto(
            `/fanfare/${fanfareSlug}/partitions/setlists/${setlistId}`,
        );
        await page
            .getByRole('link', { name: `Play ${title}`, exact: true })
            .filter({ visible: true })
            .first()
            .click();
        await expect(page).toHaveURL(/setlist=/);
    },
);

When('I play the tune {string} again', async ({ page }, title: string) => {
    // From the tune list beside the piece: the address does not change.
    await page
        .getByRole('link', { name: `Play ${title}`, exact: true })
        .filter({ visible: true })
        .first()
        .click();
});

When('I open the setlist {string}', async ({ page }, name: string) => {
    await page.goto(`/fanfare/${fanfareSlug}/partitions/setlists`);
    await page
        .locator('a[href*="/partitions/setlists/"]')
        .filter({ hasText: name, visible: true })
        .first()
        .click();
    // The header naming the setlist says the page is there, so what a later
    // step finds missing is missing from it, not from a page still loading.
    await expect(
        page.getByRole('heading', { name, level: 1 }).first(),
    ).toBeVisible();
});

When(
    'I duplicate the setlist {string}',
    async ({ page, workerServers }, name: string) => {
        const setlistId = getSetlistId(workerServers.dbPath, fanfareSlug, name);
        // The action sits with the other changes, on the edit page.
        await page.goto(
            `/fanfare/${fanfareSlug}/partitions/setlists/${setlistId}/edit`,
        );
        await page
            .getByRole('button', { name: 'Duplicate setlist' })
            .filter({ visible: true })
            .first()
            .click();
        // The copy opens on its own edit page: wait for its address, not the
        // original's, which matches before the copy exists.
        await expect(page).not.toHaveURL(new RegExp(setlistId));
        await expect(page).toHaveURL(/\/edit/);
    },
);

Then('I am editing the setlist {string}', async ({ page }, name: string) => {
    await expect(page).toHaveURL(/\/edit/);
    await expect(
        page.getByRole('textbox', { name: 'Setlist name' }),
    ).toHaveValue(name);
});

When(
    'I play the setlist {string} from the setlists view',
    async ({ page }, name: string) => {
        await page.goto(`/fanfare/${fanfareSlug}/partitions/setlists`);
        await page
            .getByRole('link', { name: `Play ${name}`, exact: true })
            .filter({ visible: true })
            .first()
            .click();
        await expect(page).toHaveURL(/setlist=/);
    },
);

When('I read the next tune', async ({ page }) => {
    // Pressed before the reader is up, the key would go to the page.
    await expect(page.locator('dialog[open]')).toBeVisible();
    const pos = new URL(page.url()).searchParams.get('pos');
    expect(pos, 'reading a tune from a setlist').not.toBeNull();
    await page.keyboard.press('ArrowRight');
    await expect(page).toHaveURL(new RegExp(`[?&]pos=${Number(pos) + 1}(&|$)`));
    await expect(page.locator('dialog[open]')).toBeVisible();
});

When(
    'I pick the tune {string} in the reader',
    async ({ page }, title: string) => {
        const reader = page.locator('dialog[open]');
        await reader.getByRole('button', { name: /Change piece/ }).click();
        await reader
            .getByRole('dialog')
            .getByRole('button')
            .filter({ hasText: title })
            .click();
        await expect(
            reader.getByRole('button', { name: /Change piece/ }),
        ).toContainText(title);
    },
);

// --- Assertions ---

Then(
    'I am on the setlist {string}',
    async ({ page, workerServers }, name: string) => {
        const id = getSetlistId(workerServers.dbPath, fanfareSlug, name);
        await expect(page).toHaveURL(
            new RegExp(`/partitions/setlists/${id}(\\?|$)`),
        );
    },
);

Then('I am on the setlists view, not reading', async ({ page }) => {
    await expect(page).toHaveURL(/\/partitions\/setlists$/);
    await expect(page.locator('dialog[open]')).toHaveCount(0);
});

Then('I see the setlist {string}', async ({ page }, name: string) => {
    // The setlist name is a link only in the setlists list (the master pane);
    // a mutation may leave us on the edit/reading view, so check the list.
    await page.goto(`/fanfare/${fanfareSlug}/partitions/setlists`);
    await expect(
        page
            .locator('a[href*="/partitions/setlists/"]')
            .filter({ hasText: name })
            .first(),
    ).toBeVisible();
});

Then('I do not see the setlist {string}', async ({ page }, name: string) => {
    await page.goto(`/fanfare/${fanfareSlug}/partitions/setlists`);
    // The list is there first: a list still loading would pass the count too.
    await expect(
        page
            .locator('ul[role="list"] a[href*="/partitions/setlists/"]')
            .first()
            .or(
                page.getByText(
                    /^(No setlists yet|Every setlist is archived\.)$/,
                ),
            ),
    ).toBeVisible();
    await expect(
        page
            .locator('a[href*="/partitions/setlists/"]')
            .filter({ hasText: name }),
    ).toHaveCount(0);
});

Then(
    'the setlist lists {string} then {string}',
    async ({ page }, first: string, second: string) => {
        await expect
            .poll(async () => {
                const titles = await editTuneTitles(page);
                const iFirst = titles.findIndex((t) => t.includes(first));
                const iSecond = titles.findIndex((t) => t.includes(second));
                return iFirst >= 0 && iSecond > iFirst;
            })
            .toBe(true);
    },
);

Then(
    'the setlist reads {string} then {string}',
    async ({ page }, first: string, second: string) => {
        await expect
            .poll(async () => {
                const titles = await tuneTitles(page);
                const iFirst = titles.findIndex((t) => t.includes(first));
                const iSecond = titles.findIndex((t) => t.includes(second));
                return iFirst >= 0 && iSecond > iFirst;
            })
            .toBe(true);
    },
);

Then(
    '{string} appears twice in the setlist',
    async ({ page }, title: string) => {
        await expect
            .poll(
                async () =>
                    (await editTuneTitles(page)).filter((t) =>
                        t.includes(title),
                    ).length,
            )
            .toBe(2);
    },
);

Then('{string} is in the setlist', async ({ page }, title: string) => {
    await expect
        .poll(async () =>
            (await editTuneTitles(page)).some((t) => t.includes(title)),
        )
        .toBe(true);
});

Then('{string} is not in the setlist', async ({ page }, title: string) => {
    await expect
        .poll(async () =>
            (await editTuneTitles(page)).some((t) => t.includes(title)),
        )
        .toBe(false);
});

Then(
    'the piece {string} is still in the library',
    async ({ page }, title: string) => {
        await page.goto(`/fanfare/${fanfareSlug}/partitions`);
        await expect(
            page
                .locator('li[id^="piece-list-"] a')
                .filter({ hasText: title })
                .first(),
        ).toBeVisible();
    },
);

Then('the event shows the setlist {string}', async ({ page }, name: string) => {
    // On the event detail the setlist row links to the reading page, so match by
    // the setlist name rather than the setlist-detail href.
    await expect(page.getByRole('link', { name }).first()).toBeVisible();
});

Then(
    'the event {string} no longer shows the setlist {string}',
    async ({ page, workerServers }, eventName: string, name: string) => {
        const eventId = ensureEvent(workerServers.dbPath, eventName);
        await page.goto(`/fanfare/${fanfareSlug}/events/${eventId}`);
        // The setlists come with the event: once its title shows, a missing
        // setlist is missing and not late.
        await expect(
            page.getByRole('heading', { level: 1, name: eventName }),
        ).toBeVisible();
        await expect(page.getByRole('link', { name })).toHaveCount(0);
    },
);

Then(
    'the event {string} still shows the setlist {string}',
    async ({ page, workerServers }, eventName: string, name: string) => {
        const eventId = ensureEvent(workerServers.dbPath, eventName);
        await page.goto(`/fanfare/${fanfareSlug}/events/${eventId}`);
        await expect(page.getByRole('link', { name }).first()).toBeVisible();
    },
);

Then(
    'the setlist {string} shows {int} tunes',
    async ({ page }, _name: string, count: number) => {
        await expect(page.getByText(`${count} tune`).first()).toBeVisible();
    },
);

Then(
    'I do not see the tune {string} listed on the event page',
    async ({ page }, title: string) => {
        await expect(page.getByText(title, { exact: true })).toHaveCount(0);
    },
);

Then('I am reading the tune {string}', async ({ page }, title: string) => {
    await expect(page).toHaveURL(/setlist=/);
    await expect(
        page.getByRole('heading', { level: 1, name: title }).first(),
    ).toBeVisible();
});

Then(
    'I am reading in the context of the setlist {string}',
    async ({ page }, name: string) => {
        // The setlist name shows as the reading context: the header subtitle
        // ("<name> · <pos>/<total>") on the tune, and the setlist heading in the
        // master pane. The mobile and desktop headers both carry it, so target the
        // occurrence that is actually visible at this viewport.
        await expect(
            page.getByText(name).filter({ visible: true }).first(),
        ).toBeVisible();
    },
);

// --- Archived setlists ---

/** The setlist rows of the list in the master pane. */
function setlistListRows(page: Page) {
    return page.locator('ul[role="list"] a[href*="/partitions/setlists/"]');
}

Given(
    'the setlist {string} is archived',
    async ({ workerServers }, name: string) => {
        setSetlistActive(workerServers.dbPath, fanfareSlug, name, false);
    },
);

When(
    'I archive the setlist {string}',
    async ({ page, workerServers }, name: string) => {
        const setlistId = getSetlistId(workerServers.dbPath, fanfareSlug, name);
        await page.goto(
            `/fanfare/${fanfareSlug}/partitions/setlists/${setlistId}/edit`,
        );
        // The switch saves at once. Wait for the server to have it: the next
        // step loads another page.
        const saved = page.waitForResponse(
            (response) =>
                response.request().method() === 'PATCH' &&
                /\/setlists\/[^/]+$/.test(new URL(response.url()).pathname),
            { timeout: 10_000 },
        );
        // The switch hides its checkbox, so the visible label is what flips it.
        const field = page.locator('label', { hasText: 'Archived' });
        await field.getByText('Archived', { exact: true }).click();
        await expect(field.locator('input[type="checkbox"]')).toBeChecked();
        expect((await saved).ok()).toBe(true);
    },
);

When('I open the archived setlists', async ({ page }) => {
    const toggle = page
        .getByRole('button', { name: 'Archived setlists', exact: true })
        .filter({ visible: true })
        .first();
    await toggle.click();
    await expect(toggle).toHaveAttribute('aria-pressed', 'true');
});

Then('the archived setlists are shown', async ({ page }) => {
    await expect(
        page
            .getByRole('button', { name: 'Archived setlists', exact: true })
            .filter({ visible: true })
            .first(),
    ).toHaveAttribute('aria-pressed', 'true');
});

Then(
    'the setlist {string} is listed as archived',
    async ({ page }, name: string) => {
        // The mark is an icon, named for screen readers in the row's link.
        await expect(
            setlistListRows(page).filter({ hasText: name }).first(),
        ).toContainText('Archived');
    },
);

// --- Search ---

When('I search for the setlist {string}', async ({ page }, text: string) => {
    // The search opens from the magnifier in the header, in place of its title.
    // The master pane and the page each have a header: use the shown one.
    await page
        .getByRole('button', { name: 'Search the setlists' })
        .filter({ visible: true })
        .first()
        .click();
    await page
        .getByRole('searchbox', { name: 'Search the setlists' })
        .filter({ visible: true })
        .first()
        .fill(text);
});

Then('the setlist {string} is in the list', async ({ page }, name: string) => {
    await expect(
        setlistListRows(page).filter({ hasText: name }).first(),
    ).toBeVisible();
});

Then(
    'the setlist {string} is not in the list',
    async ({ page }, name: string) => {
        // The list is there first: a list still loading would pass the count too.
        await expect(setlistListRows(page).first()).toBeVisible();
        await expect(
            setlistListRows(page).filter({ hasText: name }),
        ).toHaveCount(0);
    },
);

/** Open the sheet that picks the event's setlists, unless it is open. */
async function openSetlistSheet(page: Page) {
    if (await setlistSheet(page).isVisible()) return;
    await page.getByRole('button', { name: 'Choose setlists' }).click();
    await expect(setlistSheet(page)).toBeVisible();
}

Then('the setlists sheet offers {string}', async ({ page }, name: string) => {
    await openSetlistSheet(page);
    await expect(
        setlistSheet(page).getByRole('button', { name }),
    ).toBeVisible();
});

Then(
    'the setlists sheet does not offer {string}',
    async ({ page }, name: string) => {
        await openSetlistSheet(page);
        // The list is there first: an empty sheet would pass the count too.
        await expect(
            setlistSheet(page).getByRole('button', { pressed: false }).first(),
        ).toBeVisible();
        await expect(
            setlistSheet(page).getByRole('button', { name }),
        ).toHaveCount(0);
    },
);

// --- The arrows beside the sheet, with a mouse ---

/** The arrow on one side of the sheet, in the reader. */
function edgeArrow(page: Page, side: 'previous' | 'next') {
    return page.locator(`[data-edge-arrow="${side}"]`);
}

When('I move the mouse over the sheet', async ({ page }) => {
    const box = await page
        .locator('dialog[open] .reader-edge-arrow')
        .first()
        .locator('..')
        .boundingBox();
    if (!box) throw new Error('The sheet is not on screen');
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await page.mouse.move(box.x + box.width / 2 + 10, box.y + box.height / 2);
});

Then('I see the arrow on the right of the sheet', async ({ page }) => {
    await expect(edgeArrow(page, 'next')).toHaveClass(
        /reader-edge-arrow-shown/,
    );
});

Then('I do not see an arrow on the left of the sheet', async ({ page }) => {
    await expect(edgeArrow(page, 'previous')).toHaveCount(0);
});

When('I click the arrow on the right of the sheet', async ({ page }) => {
    // The arrows fade 2 s after the mouse stops: hover first, as a hand does.
    await edgeArrow(page, 'next').hover({ force: true });
    await expect(edgeArrow(page, 'next')).toHaveClass(
        /reader-edge-arrow-shown/,
    );
    await edgeArrow(page, 'next').click();
});

When('I leave the mouse still over the sheet', async ({ page }) => {
    const box = await page.locator('dialog[open]').boundingBox();
    if (!box) throw new Error('The reader is not on screen');
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
});

// Shown first, so that the check cannot pass before the mouse has moved. The
// page runs on the test's clock: move it past the 2 s rather than wait.
Then('the arrows beside the sheet fade out', async ({ page }) => {
    const arrow = edgeArrow(page, 'previous');
    await expect(arrow).toHaveClass(/reader-edge-arrow-shown/);
    await page.clock.runFor(2_500);
    await expect(arrow).not.toHaveClass(/reader-edge-arrow-shown/);
});

import type { Page } from '@playwright/test';
import Database from 'better-sqlite3';
import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';
import { testNow, testNowMs } from '../helpers/clock';
import {
    bandSlugByLetter,
    createEvent,
    daysFromNow,
    findEventId,
    getFanfareSlug,
    getMusicianIdByName,
    setAttendanceDirectly,
    setEventNotes,
    setEventPrivateNotes,
    setEventStatus,
    storedDate,
} from '../helpers/db';
import { BY_EXTENSION } from '../helpers/files';
import { openFromList } from '../helpers/locate';
import { swipeAcross } from '../helpers/swipe';

const { Given, When, Then } = createBdd(test);

const fanfareSlug = getFanfareSlug();

// --- Setup ---

// Idempotent, because "there is an event X" declares a state rather than an
// action: asked twice in one file it used to leave two events of the same name,
// and every later step picking "the first" then had a coin flip to lose.
Given('there is an event {string}', async ({ workerServers }, name: string) => {
    if (findEventId(workerServers.dbPath, fanfareSlug, name)) return;
    createEvent(
        workerServers.dbPath,
        fanfareSlug,
        name,
        '2099-08-15T20:00:00Z',
    );
});

// Days from today, so the event stays upcoming or past whenever the suite runs,
// and the scenario sets the order of several.
Given(
    'there is an event {string} in band {word} in {int} days',
    async ({ workerServers }, name: string, band: string, days: number) => {
        const slug = bandSlugByLetter(workerServers.dbPath, band);
        if (findEventId(workerServers.dbPath, slug, name)) return;
        createEvent(workerServers.dbPath, slug, name, daysFromNow(days));
    },
);

Given(
    'there is an event {string} {int} days ago',
    async ({ workerServers }, name: string, days: number) => {
        if (findEventId(workerServers.dbPath, fanfareSlug, name)) return;
        createEvent(
            workerServers.dbPath,
            fanfareSlug,
            name,
            daysFromNow(-days),
        );
    },
);

Given(
    'there is an event {string} that started an hour ago and ends in two hours',
    async ({ workerServers }, name: string) => {
        if (findEventId(workerServers.dbPath, fanfareSlug, name)) return;
        const hour = 3_600_000;
        createEvent(
            workerServers.dbPath,
            fanfareSlug,
            name,
            storedDate(new Date(testNowMs() - hour)),
            storedDate(new Date(testNowMs() + 2 * hour)),
        );
    },
);

/** 00:00 UTC, `days` from today: an all-day event's days are UTC days. */
function utcDay(days: number): Date {
    const date = testNow();
    date.setUTCDate(date.getUTCDate() + days);
    date.setUTCHours(0, 0, 0, 0);
    return date;
}

Given(
    'there is an all-day event {string} from yesterday to tomorrow',
    async ({ workerServers }, name: string) => {
        if (findEventId(workerServers.dbPath, fanfareSlug, name)) return;
        createEvent(
            workerServers.dbPath,
            fanfareSlug,
            name,
            storedDate(utcDay(-1)),
            storedDate(utcDay(1)),
            true,
        );
    },
);

// An all-day event stores its first and last days at 00:00 UTC.
Given(
    'there is an all-day event {string} from {int}-{int}-{int} to {int}-{int}-{int}',
    async (
        { workerServers },
        name: string,
        y1: number,
        m1: number,
        d1: number,
        y2: number,
        m2: number,
        d2: number,
    ) => {
        if (findEventId(workerServers.dbPath, fanfareSlug, name)) return;
        createEvent(
            workerServers.dbPath,
            fanfareSlug,
            name,
            new Date(Date.UTC(y1, m1 - 1, d1)).toISOString(),
            new Date(Date.UTC(y2, m2 - 1, d2)).toISOString(),
            true,
        );
    },
);

// The Skeleton Switch hides its checkbox (sr-only), so the visible label is
// what flips it. The checkbox state tells whether a click is needed.
async function setSwitch(page: Page, label: string, on: boolean) {
    const checkbox = page.getByRole('checkbox', { name: label, exact: true });
    if ((await checkbox.isChecked()) !== on) {
        await page.getByText(label, { exact: true }).click();
    }
    await expect(checkbox).toBeChecked({ checked: on });
}

When('I switch on {string}', async ({ page }, label: string) => {
    await setSwitch(page, label, true);
});

When('I switch off {string}', async ({ page }, label: string) => {
    await setSwitch(page, label, false);
});

// Date fields are not textboxes, so they are found by their label.
Then(
    'the {string} date field has value {string}',
    async ({ page }, label: string, value: string) => {
        await expect(page.getByLabel(label)).toHaveValue(value);
    },
);

// `createEvent` confirms what it creates, which is the wrong starting point for
// the two scenarios that move an event between confirmed and to-confirm. The
// unconfirmed state is spelled PENDING in ConfirmationStatus — the column is a
// plain VARCHAR, so a wrong value here stores happily and only surfaces as an
// event the page cannot render.
Given(
    'there is an unconfirmed event {string}',
    async ({ workerServers }, name: string) => {
        const existing = findEventId(workerServers.dbPath, fanfareSlug, name);
        const eventId =
            existing ??
            createEvent(
                workerServers.dbPath,
                fanfareSlug,
                name,
                '2099-08-15T20:00:00Z',
            );
        setEventStatus(workerServers.dbPath, eventId, 'PENDING');
    },
);

Given(
    'there is an event {string} with notes of {int} lines',
    async ({ workerServers }, name: string, lines: number) => {
        const eventId =
            findEventId(workerServers.dbPath, fanfareSlug, name) ??
            createEvent(
                workerServers.dbPath,
                fanfareSlug,
                name,
                '2099-08-15T20:00:00Z',
            );
        const notes = Array.from(
            { length: lines },
            (_, i) => `Line ${i + 1} of the running order.`,
        ).join('\n\n');
        setEventNotes(workerServers.dbPath, eventId, notes);
    },
);

/** The card of the public notes of the event shown. Visible only: the swipe
 *  previews hold the neighbouring events. */
function notesCard(page: Page) {
    return page
        .locator('section')
        .filter({
            has: page.getByRole('heading', { name: 'Notes', exact: true }),
        })
        .filter({ visible: true });
}

/** The height the notes show, from the top of their text to the cut. */
async function shownNotesHeight(page: Page): Promise<number> {
    const box = await notesCard(page).locator('[id$="-body"]').boundingBox();
    if (!box) throw new Error('The notes are not on screen');
    return box.height;
}

Then('the notes are folded', async ({ page }) => {
    await expect(
        notesCard(page).getByRole('button', { name: 'Show more', exact: true }),
    ).toHaveAttribute('aria-expanded', 'false');
    expect(await shownNotesHeight(page)).toBeLessThanOrEqual(160);
});

When('I unfold the notes', async ({ page }) => {
    await notesCard(page)
        .getByRole('button', { name: 'Show more', exact: true })
        .click();
});

When('I tap the title of the notes', async ({ page }) => {
    await notesCard(page)
        .getByRole('button', { name: 'Notes', exact: true })
        .click();
});

Then('the notes are unfolded', async ({ page }) => {
    await expect(
        notesCard(page).getByRole('button', { name: 'Show less', exact: true }),
    ).toHaveAttribute('aria-expanded', 'true');
    expect(await shownNotesHeight(page)).toBeGreaterThan(160);
});

/** How far down the page a part of the event shown starts. */
async function topOf(page: Page, part: 'who' | 'answer'): Promise<number> {
    const locator =
        part === 'who'
            ? page.locator('[data-attendance-summary]')
            : page.getByRole('radiogroup', { name: 'My participation' });
    const box = await locator.filter({ visible: true }).boundingBox();
    if (!box) throw new Error(`The ${part} part is not on screen`);
    return box.y;
}

Then('who is coming shows before my answer', async ({ page }) => {
    expect(await topOf(page, 'who')).toBeLessThan(await topOf(page, 'answer'));
});

Given(
    'there is an event {string} with the private note {string}',
    async ({ workerServers }, name: string, note: string) => {
        const eventId =
            findEventId(workerServers.dbPath, fanfareSlug, name) ??
            createEvent(
                workerServers.dbPath,
                fanfareSlug,
                name,
                '2099-08-15T20:00:00Z',
            );
        setEventPrivateNotes(workerServers.dbPath, eventId, note);
    },
);

Given(
    'I have answered {string} to {string}',
    async ({ workerServers }, status: string, name: string) => {
        const eventId = findEventId(workerServers.dbPath, fanfareSlug, name);
        if (!eventId) throw new Error(`No event "${name}"; declare it first`);
        setAttendanceDirectly(
            workerServers.dbPath,
            getMusicianIdByName(
                workerServers.dbPath,
                'Existing User',
                fanfareSlug,
            ),
            eventId,
            status,
        );
    },
);

// --- Event detail ---

/** Open an event by clicking its row, the way a user does.
 *
 * This absorbed twenty uses of a generic `I click on "…"`, which was
 * `getByText(text).first().click()` — the weakest locator in the suite. It
 * clicked whatever text matched first, so an event whose name also appeared in
 * a heading or a neighbouring card was a coin toss. Every one of those twenty
 * turned out to be this same act: open an event from the list.
 *
 * Client-side navigation (not goto) so it also works offline, once the route
 * chunk and the event's data have been cached from a prior online visit. */
When('I open the event {string}', async ({ page }, name: string) => {
    await openFromList(page, page.locator('li[id^="event-list-"] a'), name);
});

/** The status row at the top of the event shown. Visible only: the swipe
 *  previews hold the neighbouring events. */
function statusRow(page: Page) {
    return page.locator('[data-event-status]').filter({ visible: true });
}

When('I set the event status to {string}', async ({ page }, status: string) => {
    // The row shows the new status at once: wait for the server to have it.
    const saved = page.waitForResponse(
        (response) =>
            response.request().method() === 'PATCH' &&
            /\/events\/[^/]+$/.test(new URL(response.url()).pathname),
    );
    await statusRow(page).click();
    await page
        .getByRole('dialog')
        .getByRole('button', { name: status, exact: true })
        .click();
    expect((await saved).ok()).toBe(true);
});

Then('the event status cannot be changed', async ({ page }) => {
    await expect(statusRow(page)).toBeVisible();
    await expect(statusRow(page)).not.toHaveRole('button');
});

// The status row of the event, not the tag of its row in the list, which
// says "To confirm" too.
Then(
    'the event status badge shows {string}',
    async ({ page }, text: string) => {
        await expect(statusRow(page)).toContainText(text);
    },
);

// --- Filters ---

/** Open the filters sheet, unless it is open already. */
async function openFilters(page: Page) {
    const sheet = page.getByRole('dialog', { name: 'Filters' });
    if (await sheet.isVisible()) return;
    await page.getByRole('button', { name: /^Filters/ }).click();
    await expect(sheet).toBeVisible();
}

/** Close the filters sheet when it is open: it covers the page. */
async function closeFilters(page: Page) {
    const sheet = page.getByRole('dialog', { name: 'Filters' });
    if (!(await sheet.isVisible())) return;
    await page.keyboard.press('Escape');
    await expect(sheet).toBeHidden();
}

When('I open the filters', async ({ page }) => {
    await openFilters(page);
});

When('I close the filters', async ({ page }) => {
    await closeFilters(page);
});

Then(
    'I see the filters showing {string}',
    async ({ page }, expectedLabels: string) => {
        await openFilters(page);
        for (const label of expectedLabels.split(',').map((s) => s.trim())) {
            await expect(
                page.getByRole('checkbox', { name: label }),
            ).toBeChecked();
        }
    },
);

Then('the filters show {string}', async ({ page }, expectedLabels: string) => {
    for (const label of expectedLabels.split(',').map((s) => s.trim())) {
        await expect(page.getByRole('checkbox', { name: label })).toBeChecked();
    }
});

Then('I see checkboxes for each event type', async ({ page }) => {
    const typeSection = page.getByText('Event type').locator('..');
    const checkboxes = typeSection.getByRole('checkbox');
    await expect(checkboxes.first()).toBeVisible();
    expect(await checkboxes.count()).toBeGreaterThan(0);
});

// A new visit to the list: the address carries no filter, so what shows is
// what the device kept for the band.
When('I come back to the events page later', async ({ page }) => {
    await page.goto(`/fanfare/${fanfareSlug}/events`);
});

When('I follow a link to the confirmed events only', async ({ page }) => {
    await page.goto(`/fanfare/${fanfareSlug}/events?status=CONFIRMED`);
});

Then(
    'the {string} checkbox is not checked',
    async ({ page }, label: string) => {
        await expect(
            page.getByRole('checkbox', { name: label }),
        ).not.toBeChecked();
    },
);

// --- View switching ---

When('I switch to the table view', async ({ page }) => {
    await closeFilters(page);
    await page.getByRole('link', { name: 'Table view', exact: true }).click();
    await page.waitForURL(/\/matrix/);
});

When('I switch to the list view', async ({ page }) => {
    await closeFilters(page);
    await page.getByRole('link', { name: 'List view', exact: true }).click();
    await page.waitForURL(/\/events(?!.*matrix)/);
});

// In the aggregated view the table toggle can't target one band's matrix, so it
// opens a picker first instead of navigating.
When('I open the table view band picker', async ({ page }) => {
    await closeFilters(page);
    await page.getByRole('button', { name: 'Table view', exact: true }).click();
    // A sheet on a phone, a menu without a heading on a wide window.
    await expect(
        page.getByRole('dialog', { name: 'Table view' }),
    ).toBeVisible();
});

When(
    'I choose the band {string} from the band picker',
    async ({ page }, name: string) => {
        await page.getByRole('button', { name }).click();
        await page.waitForURL(/\/matrix/);
    },
);

Then(
    'the status filter includes {string} in the URL',
    async ({ page }, status: string) => {
        const url = page.url();
        const statusParam = new URL(url).searchParams.get('status') ?? '';
        expect(statusParam.toLowerCase()).toContain(status.toLowerCase());
    },
);

/** The line saying which instrument I play at this event. Visible only: the
 *  swipe previews hold copies of the neighbouring events. */
function instrumentButton(page: Page) {
    return page
        .getByRole('button', { name: /^My instrument for this event/ })
        .filter({ visible: true });
}

Then(
    'the instrument selector shows my primary instrument',
    async ({ page }) => {
        await expect(instrumentButton(page)).toContainText('Trumpet');
    },
);

When(
    'I select a different instrument in the instrument selector',
    async ({ page }) => {
        await instrumentButton(page).click();
        await page
            .getByRole('dialog')
            .getByRole('button', { name: /^Trombone/ })
            .click();
    },
);

Then(
    "the musician list shows me in the selected instrument's section",
    async ({ page }) => {
        const trombone = page
            .locator('section[data-section]')
            .filter({ has: page.getByRole('heading', { name: 'Trombone' }) });
        await expect(
            trombone.locator('[data-musician="Existing User"]'),
        ).toBeVisible();
    },
);

Then(
    'the row of {string} in the list names the Trombone',
    async ({ page }, name: string) => {
        const row = page
            .locator('li[data-agenda-row]')
            .filter({ hasText: name });
        await expect(
            row.getByRole('button', { name: /Trombone/ }),
        ).toBeVisible();
    },
);

// --- The top of the event ---

Given(
    'there is an event {string} at {string}',
    async ({ workerServers }, name: string, location: string) => {
        const id =
            findEventId(workerServers.dbPath, fanfareSlug, name) ??
            createEvent(
                workerServers.dbPath,
                fanfareSlug,
                name,
                '2099-08-15T20:00:00Z',
            );
        const db = new Database(workerServers.dbPath);
        db.prepare('UPDATE event SET location = ? WHERE id = ?').run(
            location,
            id,
        );
        db.close();
    },
);

Then(
    'the event has a directions button to {string}',
    async ({ page }, place: string) => {
        await expect(
            page
                .getByRole('link', { name: `Directions to ${place}` })
                .filter({ visible: true }),
        ).toBeVisible();
    },
);

// --- My answer ---

When('I choose {string} as my answer', async ({ page }, answer: string) => {
    const choice = page
        .getByRole('radio', { name: answer, exact: true })
        .filter({ visible: true });
    await choice.click();
    await expect(choice).toHaveAttribute('aria-checked', 'true');
});

// The field waits behind "Add a comment". Visible only: the swipe previews
// hold copies of the neighbouring events.
When('I leave the comment {string}', async ({ page }, text: string) => {
    await page
        .getByRole('button', { name: 'Add a comment', exact: true })
        .filter({ visible: true })
        .click();
    const field = page.getByLabel('Comment').filter({ visible: true });
    await field.fill(text);
    await field.blur();
});

// --- Who is coming, and the musician list ---

/** The "Who is coming" summary of the event shown. Visible only: the swipe
 *  previews hold copies of the neighbouring events. */
function attendanceSummary(page: Page) {
    return page.locator('[data-attendance-summary]').filter({ visible: true });
}

const ANSWER_OF_WORD: Record<string, string> = {
    present: 'PRESENT',
    maybe: 'MAYBE',
    absent: 'ABSENT',
};

Then(
    'the attendance summary counts {int} {word}',
    async ({ page }, count: number, word: string) => {
        if (word === 'meal' || word === 'meals') {
            await expect(
                page.locator('[data-meal-total]').filter({ visible: true }),
            ).toContainText(`${count} meal`);
            return;
        }
        const status = ANSWER_OF_WORD[word];
        if (!status) throw new Error(`No answer called "${word}"`);
        await expect(
            attendanceSummary(page).locator(`[data-answer-count="${status}"]`),
        ).toContainText(`${count} ${word}`);
    },
);

Then(
    'the attendance summary counts {int} without answer',
    async ({ page }, count: number) => {
        await expect(
            attendanceSummary(page).locator(
                '[data-answer-count="NOT_ANSWERED"]',
            ),
        ).toContainText(`${count} without answer`);
    },
);

When('I open the musician list', async ({ page }) => {
    await attendanceSummary(page).click();
    await expect(
        page.getByRole('heading', { name: 'Musicians', exact: true }),
    ).toBeVisible();
});

/** A view of the musician list, one segment of a radio group. Visible only:
 *  the swipe previews hold the lists of the neighbouring events. */
function viewButton(page: Page, view: string) {
    return page
        .getByRole('radio', { name: view, exact: true })
        .filter({ visible: true });
}

When('I choose the {string} view', async ({ page }, view: string) => {
    const button = viewButton(page, view);
    await button.click();
    await expect(button).toHaveAttribute('aria-checked', 'true');
});

Then('the {string} view is chosen', async ({ page }, view: string) => {
    await expect(viewButton(page, view)).toHaveAttribute(
        'aria-checked',
        'true',
    );
});

// A finger moving left leads to the next event, moving right to the previous.
When(
    /^I swipe to the (next|previous) event$/,
    async ({ page }, side: string) => {
        const before = page.url();
        await swipeAcross(
            page,
            page.locator('[data-detail-pane]'),
            side === 'next' ? 'left' : 'right',
        );
        await expect(page).not.toHaveURL(before);
    },
);

Then('I see the musician list of {string}', async ({ page }, event: string) => {
    await expect(page).toHaveTitle(new RegExp(`Musicians - ${event} - `));
});

// "Tuesday Rehearsal · Mon, Dec 14": the short day follows the name. The year
// shows when the event is not in this year.
Then(
    'the header gives the day of {string}',
    async ({ page }, event: string) => {
        await expect(
            page
                .getByText(
                    new RegExp(
                        `^${event} · \\w{3}, \\w{3} \\d{1,2}(, \\d{4})?$`,
                    ),
                )
                .filter({ visible: true }),
        ).toBeVisible();
    },
);

Then(
    '{string} is listed under {string}',
    async ({ page }, musician: string, answer: string) => {
        const group = page
            .locator('section[data-answer-group]')
            .filter({ has: page.getByRole('heading', { name: answer }) });
        await expect(
            group.locator(`[data-musician="${musician}"]`),
        ).toBeVisible();
    },
);

const ANSWER_KEYS: Record<string, string> = {
    Present: 'PRESENT',
    Maybe: 'MAYBE',
    Absent: 'ABSENT',
    'No response': 'NOT_ANSWERED',
};

When(
    'I pick {string} in the summary of the list',
    async ({ page }, answer: string) => {
        await page
            .locator(`button[data-answer-count="${ANSWER_KEYS[answer]}"]`)
            .filter({ visible: true })
            .click();
    },
);

Then(
    'the {string} group of the list is in view',
    async ({ page }, answer: string) => {
        await expect(
            page
                .locator(`section[data-answer-group="${ANSWER_KEYS[answer]}"]`)
                .filter({ visible: true }),
        ).toBeInViewport();
    },
);

Then('who is coming names {string}', async ({ page }, name: string) => {
    await expect(
        page.locator('[data-present-faces]').filter({ visible: true }),
    ).toContainText(name);
});

Then(
    "{string}'s row gives the instrument they play",
    async ({ page }, musician: string) => {
        // On the live list: the swipe previews hold the neighbouring events.
        const row = page
            .locator(`[data-musician="${musician}"]`)
            .filter({ visible: true });
        await expect(
            row.locator('[data-instrument], [data-plays-here]'),
        ).toBeVisible();
    },
);

Given(
    '{string} has answered {string} to {string}',
    async (
        { workerServers },
        musician: string,
        status: string,
        event: string,
    ) => {
        const eventId = findEventId(workerServers.dbPath, fanfareSlug, event);
        if (!eventId) throw new Error(`No event "${event}"; declare it first`);
        setAttendanceDirectly(
            workerServers.dbPath,
            getMusicianIdByName(workerServers.dbPath, musician, fanfareSlug),
            eventId,
            status,
        );
    },
);

// --- List quick attendance (cycle button) ---

Then(
    'the event {string} is marked as going on',
    async ({ page }, name: string) => {
        const row = page.locator('li').filter({ hasText: name });
        await expect(row.getByText('Ongoing', { exact: true })).toBeVisible();
    },
);

// The button shows the new answer at once, before the server has it: wait
// for the server, or a refusal would undo it after the check.
When('I cycle my attendance on {string}', async ({ page }, name: string) => {
    const row = page.locator('li').filter({ hasText: name });
    const saved = page.waitForResponse(
        (response) =>
            response.request().method() === 'PUT' &&
            /\/events\/[^/]+\/attendance(\/[^/]+)?$/.test(
                new URL(response.url()).pathname,
            ),
    );
    await row.getByRole('button', { name: /my attendance/i }).click();
    expect((await saved).ok()).toBe(true);
});

Then(
    'my attendance on {string} is {string}',
    async ({ page }, name: string, status: string) => {
        const row = page.locator('li').filter({ hasText: name });
        await expect(row.locator('[data-status]')).toHaveAttribute(
            'data-status',
            status,
        );
    },
);

// --- Attachments ---

When('I attach the event file {string}', async ({ page }, filename: string) => {
    const ext = filename.split('.').pop()?.toLowerCase() ?? '';
    const spec = BY_EXTENSION[ext];
    if (!spec) throw new Error(`Unsupported test attachment extension: ${ext}`);
    await page.locator('input[type="file"]').setInputFiles({
        name: filename,
        mimeType: spec.mimeType,
        buffer: spec.buffer,
    });
});

// Several files picked at once, as a file dialog allows.
When('I attach the event files {string}', async ({ page }, names: string) => {
    const files = names.split(',').map((name) => {
        const filename = name.trim();
        const ext = filename.split('.').pop()?.toLowerCase() ?? '';
        const spec = BY_EXTENSION[ext];
        if (!spec) {
            throw new Error(`Unsupported test attachment extension: ${ext}`);
        }
        return { name: filename, mimeType: spec.mimeType, buffer: spec.buffer };
    });
    await page.locator('input[type="file"]').setInputFiles(files);
});

When(
    'I remove the event attachment {string}',
    async ({ page }, name: string) => {
        const row = page.locator('li').filter({ hasText: name });
        await row.getByRole('button', { name: 'Delete' }).click();
        // Removal asks for confirmation before deleting.
        const dialog = page.getByRole('alertdialog');
        await expect(dialog).toBeVisible();
        await dialog.locator('footer button').last().click();
    },
);

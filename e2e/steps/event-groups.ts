import type { Page } from '@playwright/test';
import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';
import { testNow } from '../helpers/clock';
import {
    addEventOrganizer,
    addGroupAttachment,
    addGroupOrganizer,
    answerOf,
    bandSlugByLetter,
    createEvent,
    createEventGroup,
    daysFromNow,
    findEventGroupId,
    findEventId,
    getFanfareSlug,
    getMusicianIdByName,
    setGroupNotes,
    storedDate,
} from '../helpers/db';
import { BY_EXTENSION } from '../helpers/files';
import { onScreen } from '../helpers/locate';
import { openSheet, pickerField } from '../helpers/picker';

const { Given, When, Then } = createBdd(test);

const fanfareSlug = getFanfareSlug();

/** An event of two hours of the band, `days` from today, made unless it is
 *  there. With an end, an event of yesterday is over: without one, it would
 *  last a day. */
function eventIn(dbPath: string, name: string, days: number): string {
    const start = new Date(daysFromNow(days));
    return (
        findEventId(dbPath, fanfareSlug, name) ??
        createEvent(
            dbPath,
            fanfareSlug,
            name,
            storedDate(start),
            storedDate(new Date(start.getTime() + 2 * 3600 * 1000)),
        )
    );
}

/** Events of the band a few days apart from three days on, in one group. */
function groupOf(dbPath: string, group: string, names: string[]): void {
    const ids = names.map((name, index) => eventIn(dbPath, name, 3 + index));
    createEventGroup(dbPath, fanfareSlug, group, ids);
}

/** The row of an event in the agenda, by its own name: a clash box under
 *  another row names it too. */
function eventRow(page: Page, event: string) {
    return page
        .locator('[data-agenda-list] li[id^="event-list-"]')
        .filter({ has: page.getByText(event, { exact: true }) });
}

/** The block of a group in the agenda. */
function block(page: Page, group: string) {
    return page
        .locator('[data-agenda-list] li[data-group]')
        .filter({ has: page.getByText(group, { exact: true }) });
}

// --- Setup ---

Given(
    'there is a group {string} with the event {string}',
    async ({ workerServers }, group: string, event: string) => {
        groupOf(workerServers.dbPath, group, [event]);
    },
);

Given(
    'there is a group {string} with the events {string} and {string}',
    async ({ workerServers }, group: string, first: string, second: string) => {
        groupOf(workerServers.dbPath, group, [first, second]);
    },
);

Given(
    'there is a group {string} with the events {string}, {string} and {string}',
    async (
        { workerServers },
        group: string,
        first: string,
        second: string,
        third: string,
    ) => {
        groupOf(workerServers.dbPath, group, [first, second, third]);
    },
);

Given(
    'there is a group {string} with an event {string} in {int} days and an event {string} in {int} days',
    async (
        { workerServers },
        group: string,
        first: string,
        firstDays: number,
        second: string,
        secondDays: number,
    ) => {
        const { dbPath } = workerServers;
        createEventGroup(dbPath, fanfareSlug, group, [
            eventIn(dbPath, first, firstDays),
            eventIn(dbPath, second, secondDays),
        ]);
    },
);

Given(
    'there is a group {string} with an event {string} in {int} days',
    async ({ workerServers }, group: string, event: string, days: number) => {
        const { dbPath } = workerServers;
        createEventGroup(dbPath, fanfareSlug, group, [
            eventIn(dbPath, event, days),
        ]);
    },
);

Given(
    'there is a group {string} with an event {string} yesterday and an event {string} tomorrow',
    async ({ workerServers }, group: string, first: string, second: string) => {
        const { dbPath } = workerServers;
        createEventGroup(dbPath, fanfareSlug, group, [
            eventIn(dbPath, first, -1),
            eventIn(dbPath, second, 1),
        ]);
    },
);

Given(
    'there is an event {string} in {int} days',
    async ({ workerServers }, name: string, days: number) => {
        eventIn(workerServers.dbPath, name, days);
    },
);

Given(
    'there are {int} past groups, among them {string}',
    async ({ workerServers }, count: number, name: string) => {
        const { dbPath } = workerServers;
        for (let index = 1; index <= count; index++) {
            const group =
                index === count
                    ? name
                    : `Old carnival ${String(index).padStart(2, '0')}`;
            const event = eventIn(dbPath, `${group} parade`, -30 * index);
            createEventGroup(dbPath, fanfareSlug, group, [event]);
        }
    },
);

Given(
    "band {word}'s events {string} and {string} are a group {string}",
    async (
        { workerServers },
        band: string,
        first: string,
        second: string,
        group: string,
    ) => {
        const { dbPath } = workerServers;
        const slug = bandSlugByLetter(dbPath, band);
        const ids = [first, second].map((name) => {
            const id = findEventId(dbPath, slug, name);
            if (!id) throw new Error(`No event "${name}" in band ${band}`);
            return id;
        });
        createEventGroup(dbPath, slug, group, ids);
    },
);

Given(
    'I navigate to the page of the group {string}',
    async ({ page, workerServers }, name: string) => {
        const id = findEventGroupId(workerServers.dbPath, fanfareSlug, name);
        if (!id) throw new Error(`No group "${name}"`);
        await page.goto(`/fanfare/${fanfareSlug}/events/groups/${id}`);
    },
);

// --- The form ---

/** The sheet of the group field, opened. */
async function groupSheet(page: Page) {
    const sheet = openSheet(page);
    if (!(await sheet.isVisible())) {
        await pickerField(page, 'Group of events').click();
    }
    await expect(sheet).toBeVisible();
    return sheet;
}

When(
    'I choose {string} in the group field',
    async ({ page }, choice: string) => {
        const sheet = await groupSheet(page);
        await sheet
            .getByRole('button')
            .filter({ has: page.getByText(choice, { exact: true }) })
            .click();
    },
);

When(
    'I search the group field for {string}',
    async ({ page }, text: string) => {
        const sheet = await groupSheet(page);
        await sheet.getByRole('searchbox').fill(text);
    },
);

// --- The event page ---

Then(
    'the event is part of the group {string}',
    async ({ page }, name: string) => {
        await expect(
            page.getByRole('link', { name: `Part of the group ${name}` }),
        ).toBeVisible();
    },
);

// The status row sits beside the group's row: once it shows, the event has
// loaded, and a missing group is missing and not late.
Then('the event is part of no group', async ({ page }) => {
    await expect(
        page.locator('[data-event-status]').filter({ visible: true }),
    ).toBeVisible();
    await expect(
        onScreen(page, page.locator('[data-event-group]')),
    ).toHaveCount(0);
});

When('I open the group {string}', async ({ page }, name: string) => {
    await page.getByRole('link', { name: `Part of the group ${name}` }).click();
});

// --- The agenda ---

Then(
    'I see the group {string} with {int} events',
    async ({ page }, group: string, count: number) => {
        await expect(block(page, group)).toContainText(`${count} events`);
    },
);

Then(
    'the group {string} says {string}',
    async ({ page }, group: string, text: string) => {
        await expect(
            block(page, group).getByRole('link').first(),
        ).toContainText(text);
    },
);

Then(
    'I see the event {string} in the group {string}',
    async ({ page }, event: string, group: string) => {
        await expect(
            block(page, group).locator('li[id^="event-list-"]', {
                hasText: event,
            }),
        ).toBeVisible();
    },
);

Then(
    'I do not see the event {string} in the agenda',
    async ({ page }, event: string) => {
        await expect(
            page.locator('[data-agenda-list] li[id^="event-list-"]', {
                hasText: event,
            }),
        ).toHaveCount(0);
    },
);

When('I unfold the group {string}', async ({ page }, group: string) => {
    await page
        .getByRole('button', { name: `Show the events of ${group}` })
        .click();
});

When('I fold the group {string}', async ({ page }, group: string) => {
    await page
        .getByRole('button', { name: `Hide the events of ${group}` })
        .click();
});

When(
    "I open the event {string} from the group's page",
    async ({ page }, name: string) => {
        await page
            .locator('[data-detail-pane]')
            .getByRole('link', { name })
            .first()
            .click();
        await expect(page).toHaveURL(/\/events\/[0-9a-f-]+(\?|$)/);
    },
);

When(
    'I open the group {string} from the agenda',
    async ({ page }, group: string) => {
        await block(page, group).getByRole('link').first().click();
    },
);

Then(
    'the agenda shows the group {string} then the event {string}',
    async ({ page }, group: string, event: string) => {
        const groupBlock = block(page, group);
        const row = eventRow(page, event);
        await expect(groupBlock).toBeVisible();
        await expect(row).toBeVisible();
        const [groupTop, rowTop] = await Promise.all([
            groupBlock.evaluate((el) => el.getBoundingClientRect().bottom),
            row.evaluate((el) => el.getBoundingClientRect().top),
        ]);
        expect(rowTop).toBeGreaterThanOrEqual(groupTop - 1);
    },
);

Then(
    '{string} shows a clash with {string}',
    async ({ page }, event: string, other: string) => {
        await expect(
            eventRow(page, event)
                .locator('[data-conflict]')
                .filter({ hasText: other }),
        ).toBeVisible();
    },
);

Then('I see a group of {int} events', async ({ page }, count: number) => {
    await expect(
        page
            .locator('[data-agenda-list] li[data-group]')
            .filter({ hasText: `${count} events` })
            .first(),
    ).toBeVisible();
});

// --- The group page ---

Then(
    'the group lists {string} then {string}',
    async ({ page }, first: string, second: string) => {
        await expect(page.locator('li[data-group-event]')).toHaveText([
            new RegExp(first),
            new RegExp(second),
        ]);
    },
);

Then(
    'the group shows my answer {string} to {string}',
    async ({ page }, answer: string, event: string) => {
        await expect(
            page
                .locator('li[data-group-event]')
                .filter({ hasText: event })
                .getByRole('button'),
        ).toHaveAttribute('aria-label', new RegExp(answer));
    },
);

When('I rename the group to {string}', async ({ page }, name: string) => {
    await page.getByRole('link', { name: 'Edit the group' }).first().click();
    await page.getByLabel('Group name', { exact: true }).fill(name);
    await page.evaluate(() => (document.activeElement as HTMLElement)?.blur());
    await expect(page.locator('form[aria-busy="true"]')).toHaveCount(0);
    await page.getByRole('link', { name: 'Back', exact: true }).first().click();
});

When('I delete the group', async ({ page }) => {
    await page.getByRole('link', { name: 'Edit the group' }).first().click();
    await page
        .getByRole('button', { name: 'Delete the group' })
        .first()
        .click();
    await page
        .getByRole('alertdialog')
        .or(page.getByRole('dialog'))
        .getByRole('button', { name: 'Delete the group' })
        .click();
});

Then('there is a group {string}', async ({ workerServers }, name: string) => {
    await expect
        .poll(() => findEventGroupId(workerServers.dbPath, fanfareSlug, name))
        .not.toBeNull();
});

Then('there is no group {string}', async ({ workerServers }, name: string) => {
    await expect
        .poll(() => findEventGroupId(workerServers.dbPath, fanfareSlug, name))
        .toBeNull();
});

Then(
    "{string}'s answer to {string} is still {string}",
    async (
        { workerServers },
        musician: string,
        event: string,
        status: string,
    ) => {
        const { dbPath } = workerServers;
        const eventId = findEventId(dbPath, fanfareSlug, event);
        if (!eventId) throw new Error(`No event "${event}"`);
        expect(
            answerOf(
                dbPath,
                getMusicianIdByName(dbPath, musician, fanfareSlug),
                eventId,
            ),
        ).toBe(status);
    },
);

// --- Notes, files, organizers and editing ---

/** The id of a group of the band, which must exist. */
function groupId(dbPath: string, name: string): string {
    const id = findEventGroupId(dbPath, fanfareSlug, name);
    if (!id) throw new Error(`No group "${name}"`);
    return id;
}

Given(
    'the group {string} has the notes {string} and the private notes {string}',
    async ({ workerServers }, group: string, notes: string, priv: string) => {
        const { dbPath } = workerServers;
        setGroupNotes(dbPath, groupId(dbPath, group), notes, priv);
    },
);

Given(
    'the group {string} has the file {string}',
    async ({ workerServers }, group: string, name: string) => {
        const { dbPath } = workerServers;
        addGroupAttachment(dbPath, groupId(dbPath, group), name);
    },
);

Given(
    '{string} organizes the group {string}',
    async ({ workerServers }, musician: string, group: string) => {
        const { dbPath } = workerServers;
        addGroupOrganizer(
            dbPath,
            groupId(dbPath, group),
            getMusicianIdByName(dbPath, musician, fanfareSlug),
        );
    },
);

Given(
    '{string} organizes the event {string}',
    async ({ workerServers }, musician: string, event: string) => {
        const { dbPath } = workerServers;
        const eventId = findEventId(dbPath, fanfareSlug, event);
        if (!eventId) throw new Error(`No event "${event}"`);
        addEventOrganizer(
            dbPath,
            eventId,
            getMusicianIdByName(dbPath, musician, fanfareSlug),
        );
    },
);

Given(
    'there is a group {string} with an event {string} on the last day of next month and an event {string} on the first day of the month after',
    async ({ workerServers }, group: string, first: string, second: string) => {
        const { dbPath } = workerServers;
        const now = testNow();
        const at = (month: number, day: number) =>
            storedDate(
                new Date(Date.UTC(now.getUTCFullYear(), month, day, 12)),
            );
        const ids = [
            createEvent(
                dbPath,
                fanfareSlug,
                first,
                at(now.getUTCMonth() + 2, 0),
            ),
            createEvent(
                dbPath,
                fanfareSlug,
                second,
                at(now.getUTCMonth() + 2, 1),
            ),
        ];
        createEventGroup(dbPath, fanfareSlug, group, ids);
    },
);

Then(
    'I see the group {string} in the month of {string}',
    async ({ page }, group: string, event: string) => {
        const part = page
            .locator('[data-agenda-list] li[data-group]')
            .filter({ has: page.getByText(group, { exact: true }) })
            .filter({ has: page.getByText(event, { exact: true }) });
        await expect(part).toBeVisible();
        const heading = await part.evaluate(
            (el) =>
                el.closest('ul')?.previousElementSibling?.textContent?.trim() ??
                '',
        );
        const start = await part
            .locator('li[id^="event-list-"] time')
            .first()
            .getAttribute('datetime');
        const month = new Date(start ?? '').toLocaleString('en', {
            month: 'long',
            year: 'numeric',
        });
        expect(heading.toLowerCase()).toBe(month.toLowerCase());
    },
);

Then(
    'there is an event {string} in the agenda',
    async ({ page }, event: string) => {
        await page.goto(`/fanfare/${fanfareSlug}/events`);
        await expect(eventRow(page, event)).toBeVisible();
    },
);

When(
    'I add the events {string} and {string} to the group',
    async ({ page }, first: string, second: string) => {
        await page.getByRole('button', { name: 'Add events' }).click();
        const sheet = openSheet(page);
        for (const name of [first, second]) {
            const row = sheet
                .getByRole('button')
                .filter({ has: page.getByText(name, { exact: true }) });
            await row.click();
            await expect(row).toHaveAttribute('aria-pressed', 'true');
        }
        await page.keyboard.press('Escape');
    },
);

When("I open the sheet of the group's events", async ({ page }) => {
    await page.getByRole('button', { name: 'Add events' }).click();
    // The list is long enough to offer a search, which keeps the sheet tall.
    await expect(openSheet(page).getByRole('searchbox')).toBeVisible();
});

Then('the sheet keeps its height while it closes', async ({ page }) => {
    const sheet = openSheet(page);
    const before = (await sheet.boundingBox())?.height ?? 0;
    // Record the panel's height on every frame of its exit.
    await page.evaluate(() => {
        const panel = document.querySelector<HTMLElement>(
            '.sheet-panel[data-state="open"]',
        );
        const exit = { heights: [] as number[], over: false };
        (window as unknown as { exit: typeof exit }).exit = exit;
        const record = () => {
            const height = panel?.getBoundingClientRect().height ?? 0;
            if (height === 0) {
                exit.over = true;
                return;
            }
            exit.heights.push(height);
            requestAnimationFrame(record);
        };
        requestAnimationFrame(record);
    });
    await sheet.getByRole('button', { name: 'Done' }).click();
    type Exit = { heights: number[]; over: boolean };
    const exit = () =>
        page.evaluate(() => (window as unknown as { exit: Exit }).exit);
    await expect.poll(async () => (await exit()).over).toBe(true);
    const { heights } = await exit();
    expect(heights.length).toBeGreaterThan(0);
    expect(Math.max(...heights)).toBeLessThanOrEqual(before + 1);
});

When('I take {string} out of the group', async ({ page }, name: string) => {
    await page
        .getByRole('button', { name: `Take ${name} out of the group` })
        .click();
});

Then(
    'the group lists {string}, {string} and {string}',
    async ({ page }, first: string, second: string, third: string) => {
        await expect(page.locator('li[data-group-event]')).toHaveText([
            new RegExp(first),
            new RegExp(second),
            new RegExp(third),
        ]);
    },
);

Then('the group lists {string}', async ({ page }, name: string) => {
    await expect(page.locator('li[data-group-event]')).toHaveText([
        new RegExp(name),
    ]);
});

When(
    'I attach the file {string} to the group',
    async ({ page }, filename: string) => {
        const spec = BY_EXTENSION[filename.split('.').pop() ?? ''];
        await page.locator('input[type="file"]').setInputFiles({
            name: filename,
            mimeType: spec.mimeType,
            buffer: spec.buffer,
        });
        await expect(page.getByText(filename, { exact: true })).toBeVisible();
    },
);

Then('I see the file {string}', async ({ page }, name: string) => {
    await expect(page.getByText(name).first()).toBeVisible();
});

When(
    'I add {string} to the organizers of the group',
    async ({ page }, musician: string) => {
        await page.getByRole('button', { name: 'Add Organizers' }).click();
        await openSheet(page)
            .getByRole('button')
            .filter({ has: page.getByText(musician, { exact: true }) })
            .click();
        await page.keyboard.press('Escape');
    },
);

Then(
    '{string} is an organizer of the group',
    async ({ page }, musician: string) => {
        await expect(page.locator('[data-group-organizers]')).toContainText(
            musician,
        );
    },
);

Then('the events I can add are {string}', async ({ page }, name: string) => {
    await page.getByRole('button', { name: 'Add events' }).click();
    const offered = openSheet(page).locator('button[aria-pressed="false"]');
    await expect(offered).toHaveCount(1);
    await expect(offered).toContainText(name);
    await page.keyboard.press('Escape');
});

Then('I cannot name the organizers of the group', async ({ page }) => {
    await expect(page.getByLabel('Group name', { exact: true })).toBeVisible();
    await expect(
        page.getByRole('button', { name: 'Add Organizers' }),
    ).toHaveCount(0);
});

Then(
    'the table shows the group {string} beside {string} and {string}',
    async ({ page }, group: string, first: string, second: string) => {
        const cell = page.locator('th.matrix-group-cell').filter({
            has: page.locator(`a[title="${group}"]`),
        });
        await expect(cell).toHaveAttribute('rowspan', '2');
        const row = cell.locator('xpath=..');
        await expect(row).toContainText(first);
        await expect(
            row.locator('xpath=following-sibling::tr[1]'),
        ).toContainText(second);
    },
);

Then(
    'the group {string} lights up in the agenda',
    async ({ page }, name: string) => {
        await expect(
            page
                .locator('[data-agenda-list] li[data-group]')
                .filter({ hasText: name })
                .first(),
        ).toHaveAttribute('data-flash', '');
    },
);

When(
    'I click the group {string} in the table',
    async ({ page }, group: string) => {
        await page.locator(`th.matrix-group-cell a[title="${group}"]`).click();
    },
);

When(
    'I write {string} in the notes of the group',
    async ({ page }, text: string) => {
        await page.locator('#group-notes').fill(text);
    },
);

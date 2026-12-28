import type { Locator, Page } from '@playwright/test';
import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';
import { AS_THE_APP } from '../helpers/api';
import { testNowMs } from '../helpers/clock';
import {
    createEvent,
    findEventId,
    getFanfareSlug,
    seedMemberPiece,
} from '../helpers/db';

const { Given, When, Then } = createBdd(test);

const fanfareSlug = getFanfareSlug();

const SECTION: Record<string, string> = {
    piece: 'partitions',
    setlist: 'partitions/setlists',
    event: 'events',
    member: 'settings/members',
};

/** Gherkin strings write a line break as \n. */
function lines(text: string): string {
    return text.replaceAll('\\n', '\n');
}

/** A long text field by its label. The exact label wins: on the event form,
 *  "Notes" would also find "Private notes". */
async function textField(page: Page, name: string): Promise<Locator> {
    const exact = page.getByLabel(name, { exact: true });
    const loose = page.getByLabel(name);
    await expect(exact.or(loose).first()).toBeVisible();
    return (await exact.count()) > 0 ? exact : loose;
}

/** Escape a text for a regular expression. */
function escapeRegExp(text: string): string {
    return text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

// --- Setup ---

Given('I navigate to the new announcement page', async ({ page }) => {
    await page.goto(`/fanfare/${fanfareSlug}/announcements/new`);
});

Given('there is a piece {string}', async ({ workerServers }, title: string) => {
    seedMemberPiece(workerServers.dbPath, fanfareSlug, title);
});

// Tomorrow, so it is among the first upcoming events the list offers.
Given(
    'there is an event {string} tomorrow',
    async ({ workerServers }, name: string) => {
        if (findEventId(workerServers.dbPath, fanfareSlug, name)) return;
        const tomorrow = new Date(testNowMs() + 24 * 3600 * 1000);
        createEvent(
            workerServers.dbPath,
            fanfareSlug,
            name,
            tomorrow.toISOString(),
        );
    },
);

/** Post an announcement through the API. */
async function postAnnouncement(
    page: Page,
    title: string,
    content: string,
): Promise<void> {
    const response = await page.request.post(
        `/api/fanfare/${fanfareSlug}/announcements`,
        { form: { title, content }, headers: AS_THE_APP },
    );
    expect(response.ok()).toBe(true);
}

Given(
    'there is an announcement {string} citing the piece {string}',
    async ({ page }, title: string, piece: string) => {
        const response = await page.request.get(
            `/api/fanfare/${fanfareSlug}/pieces?search=${encodeURIComponent(piece)}`,
            { headers: AS_THE_APP },
        );
        const { items } = (await response.json()) as {
            items: { id: string; title: string }[];
        };
        const found = items.find((item) => item.title === piece);
        if (!found) throw new Error(`No piece "${piece}"`);
        await postAnnouncement(
            page,
            title,
            `We start with [${piece}](/fanfare/${fanfareSlug}/partitions/${found.id}).`,
        );
    },
);

Given(
    'there is an announcement {string} citing the musician {string}',
    async ({ page }, title: string, name: string) => {
        const response = await page.request.get(
            `/api/fanfare/${fanfareSlug}/musicians`,
            { headers: AS_THE_APP },
        );
        const musicians = (await response.json()) as {
            id: string;
            user_name: string;
        }[];
        const found = musicians.find((mu) => mu.user_name === name);
        if (!found) throw new Error(`No musician "${name}"`);
        await postAnnouncement(
            page,
            title,
            `Thanks to [${name}](/fanfare/${fanfareSlug}/settings/members/${found.id}).`,
        );
    },
);

Given(
    'there is an announcement {string} that reads {string}',
    async ({ page }, title: string, content: string) => {
        await postAnnouncement(page, title, content);
    },
);

// --- Typing ---

When(
    'I select {string} in {string}',
    async ({ page }, text: string, name: string) => {
        const field = await textField(page, name);
        await field.evaluate((element, wanted) => {
            const area = element as HTMLTextAreaElement;
            const start = area.value.indexOf(wanted);
            if (start === -1)
                throw new Error(`"${wanted}" is not in the field`);
            area.focus();
            area.setSelectionRange(start, start + wanted.length);
        }, text);
    },
);

When('I select all the text in {string}', async ({ page }, name: string) => {
    const field = await textField(page, name);
    await field.evaluate((element) => {
        const area = element as HTMLTextAreaElement;
        area.focus();
        area.setSelectionRange(0, area.value.length);
    });
});

When('I type {string}', async ({ page }, text: string) => {
    await page.keyboard.type(lines(text));
});

When(
    'I type {string} in {string}',
    async ({ page }, text: string, name: string) => {
        const field = await textField(page, name);
        await field.click();
        await page.keyboard.press('Control+End');
        await page.keyboard.type(lines(text));
    },
);

When('I press {string}', async ({ page }, key: string) => {
    await page.keyboard.press(key);
});

// --- Suggestions ---

Then(
    'I see the suggestion {string} under {string}',
    async ({ page }, option: string, section: string) => {
        const group = page
            .getByRole('listbox')
            .getByRole('group', { name: section, exact: true });
        await expect(
            group.getByRole('option', {
                name: new RegExp(`^${escapeRegExp(option)}`),
            }),
        ).toBeVisible();
    },
);

When('I pick the suggestion {string}', async ({ page }, option: string) => {
    await page
        .getByRole('listbox')
        .getByRole('option', { name: new RegExp(`^${escapeRegExp(option)}`) })
        .click();
});

Then(
    'I do not see the {string} suggestions',
    async ({ page }, section: string) => {
        await expect(
            page
                .getByRole('listbox')
                .getByRole('group', { name: section, exact: true }),
        ).toHaveCount(0);
    },
);

Then('I do not see the suggestions', async ({ page }) => {
    await expect(page.getByRole('listbox')).toHaveCount(0);
});

// --- Emoji picker ---

When(
    'I search the emoji picker for {string}',
    async ({ page }, text: string) => {
        await page.locator('emoji-picker').getByRole('combobox').fill(text);
    },
);

Then(
    'the emoji picker searches for {string}',
    async ({ page }, text: string) => {
        await expect(
            page.locator('emoji-picker').getByRole('combobox'),
        ).toHaveValue(text);
    },
);

Then('I do not see the emoji picker', async ({ page }) => {
    await expect(page.locator('emoji-picker')).toHaveCount(0);
});

// The picker names an emoji by its character, then its words: "🎺, trumpet".
// Its search lists options, its categories menu items.
When('I pick the emoji {string}', async ({ page }, emoji: string) => {
    const picker = page.locator('emoji-picker');
    const name = new RegExp(`^${escapeRegExp(emoji)},`);
    await picker
        .getByRole('option', { name })
        .or(picker.getByRole('menuitem', { name }))
        .click();
});

// --- Field content ---

Then(
    'the {string} field contains {string}',
    async ({ page }, name: string, text: string) => {
        const field = await textField(page, name);
        await expect(field).toHaveValue(lines(text));
    },
);

Then(
    'the {string} field contains a link to the {word} {string}',
    async ({ page }, name: string, kind: string, label: string) => {
        const field = await textField(page, name);
        const path = `/fanfare/${fanfareSlug}/${SECTION[kind]}/`;
        await expect(field).toHaveValue(
            new RegExp(
                `\\[${escapeRegExp(label)}\\]\\(${escapeRegExp(path)}[0-9a-f-]{36}\\)`,
            ),
        );
    },
);

Then(
    'the {string} field has the formatting toolbar',
    async ({ page }, name: string) => {
        const field = await textField(page, name);
        const id = await field.getAttribute('id');
        await expect(
            page.locator(`[role="toolbar"][aria-controls="${id}"]`),
        ).toBeVisible();
    },
);

Then(
    'the {string} field offers no citations',
    async ({ page }, name: string) => {
        const field = await textField(page, name);
        const id = await field.getAttribute('id');
        const toolbar = page.locator(`[role="toolbar"][aria-controls="${id}"]`);
        await expect(toolbar).toBeVisible();
        await expect(
            toolbar.getByRole('button', {
                name: /^(Pieces|Setlists|Events|Musicians)\b/,
            }),
        ).toHaveCount(0);
    },
);

// --- Pills ---

When('I click the pill {string}', async ({ page }, label: string) => {
    await page.locator('a[data-cite]', { hasText: label }).first().click();
});

Then('I do not see the pill {string}', async ({ page }, label: string) => {
    await expect(page.locator('a[data-cite]', { hasText: label })).toHaveCount(
        0,
    );
});

Then('I see the card of {string}', async ({ page }, name: string) => {
    await expect(
        page.getByRole('dialog').getByText(name, { exact: true }).first(),
    ).toBeVisible();
});

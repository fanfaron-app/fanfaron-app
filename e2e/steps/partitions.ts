import type { Locator, Page } from '@playwright/test';
import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';
import {
    getFanfareSlug,
    getPrimaryInstrumentName,
    seedMemberPiece,
    seedPartFor,
    seedPieceArrangerMember,
    seedPieceArrangerName,
    seedSheetMusic,
    setPieceActive,
} from '../helpers/db';
import { openFromList } from '../helpers/locate';
import { openSheet, pickerField } from '../helpers/picker';
import { doubleTap, swipeAcross } from '../helpers/swipe';

const { Given, When, Then } = createBdd(test);

const fanfareSlug = getFanfareSlug();

// A tiny valid PDF so the upload passes the application/pdf check.
const PDF_BYTES = Buffer.from(
    '%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF',
);

Given('there is sheet music in the library', async ({ workerServers }) => {
    seedSheetMusic(workerServers.dbPath, fanfareSlug);
});

Given(
    'I have added the piece {string}',
    async ({ workerServers }, title: string) => {
        seedMemberPiece(workerServers.dbPath, fanfareSlug, title);
    },
);

Given(
    'the band has {int} more pieces',
    async ({ workerServers }, count: number) => {
        // Titled to come last: the list is sorted by title.
        for (let i = 1; i <= count; i++) {
            const title = `Zydeco ${String(i).padStart(2, '0')}`;
            seedMemberPiece(workerServers.dbPath, fanfareSlug, title);
        }
    },
);

When(
    'I scroll the piece list down to {string}',
    async ({ page }, title: string) => {
        const rows = page.locator('li[id^="piece-list-"]');
        const target = rows.filter({ hasText: title });
        // Each scroll to the last row loads the next page.
        await expect
            .poll(async () => {
                await rows.last().scrollIntoViewIfNeeded();
                return target.count();
            })
            .toBeGreaterThan(0);
        await target.first().scrollIntoViewIfNeeded();
    },
);

Then(
    'I see the piece {string} in the list',
    async ({ page }, title: string) => {
        await expect(
            page
                .locator('li[id^="piece-list-"]')
                .filter({ hasText: title })
                .first(),
        ).toBeVisible();
    },
);

Given(
    'the piece {string} is arranged by the member {string}',
    async ({ workerServers }, title: string, userName: string) => {
        seedPieceArrangerMember(
            workerServers.dbPath,
            fanfareSlug,
            title,
            userName,
        );
    },
);

Given(
    'the piece {string} is also arranged by {string}',
    async ({ workerServers }, title: string, name: string) => {
        seedPieceArrangerName(workerServers.dbPath, fanfareSlug, title, name);
    },
);

Given('I navigate to the sheet music page', async ({ page }) => {
    await page.goto(`/fanfare/${fanfareSlug}/partitions`);
});

Given('I navigate to the new piece page', async ({ page }) => {
    await page.goto(`/fanfare/${fanfareSlug}/partitions/new`);
});

When('I open the piece {string}', async ({ page }, title: string) => {
    await openFromList(page, page.locator('li[id^="piece-list-"] a'), title);
});

/** A part's tile on the piece page, named after the desk it is written for.
 *
 * A bare role query is enough: the swipe previews of the neighbouring pieces
 * carry the same tiles, but their panels are `inert` and `aria-hidden`, so the
 * accessibility tree only ever holds the routed one. */
function partTile(page: Page, instrument: string): Locator {
    return page.getByRole('button', { name: instrument });
}

Then(
    'I see a part for my favourite instrument',
    async ({ page, workerServers }) => {
        const instrument = getPrimaryInstrumentName(
            workerServers.dbPath,
            'member@example.com',
            fanfareSlug,
        );
        await expect(partTile(page, instrument).first()).toBeVisible();
    },
);

When('I open the {string} part', async ({ page }, instrument: string) => {
    await partTile(page, instrument).first().click();
    await expectReaderReady(page);
});

/** The reader's instrument picker: a button naming the desk on show. */
function deskPicker(page: Page) {
    return page
        .locator('dialog[open]')
        .getByRole('button', { name: /Change instrument$/ });
}

/** Change desk from within the reader, where the picker lives. */
When('I switch to the {string} part', async ({ page }, instrument: string) => {
    await deskPicker(page).click();
    await page
        .locator('dialog[open]')
        .getByRole('dialog')
        .getByRole('button', {
            name: new RegExp(
                `^${instrument.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(?: · My instrument)?$`,
            ),
        })
        .click();
});

When('I leave full-screen', async ({ page }) => {
    await page
        .locator('dialog[open]')
        .getByRole('button', { name: 'Exit fullscreen' })
        .click();
    await expect(page.locator('dialog[open]')).toHaveCount(0);
});

When('I attach the part file {string}', async ({ page }, filename: string) => {
    await page
        .locator('input[type="file"][accept="application/pdf"]')
        .setInputFiles({
            name: filename,
            mimeType: 'application/pdf',
            buffer: PDF_BYTES,
        });
});

/** The reader, open. Shared by both ways in: the header's fullscreen action and
 *  a tap on a part's tile. */
async function expectReaderReady(page: Page) {
    await expect(page.locator('dialog[open]')).toBeVisible();
}

When('I view the part full-screen', async ({ page }) => {
    await page
        .getByRole('button', { name: 'Play', exact: true })
        .first()
        .click();
    await expectReaderReady(page);
});

When(
    'I play the piece {string} from the library',
    async ({ page }, title: string) => {
        // The play button sits at the end of the row, beside the row's link.
        await page
            .getByRole('link', { name: `Play ${title}`, exact: true })
            .click();
    },
);

When(
    'I follow a link to read the piece {string}',
    async ({ page }, title: string) => {
        // The play button's address, opened in a fresh page load, as a link
        // shared outside the app is: the reader then opens while the app
        // itself starts.
        await page.goto(`/fanfare/${fanfareSlug}/partitions`);
        const href = await page
            .getByRole('link', { name: `Play ${title}`, exact: true })
            .getAttribute('href');
        expect(href).toContain('read=1');
        await page.goto(href as string);
    },
);

When('I swipe to the next piece', async ({ page }) => {
    // The gesture needs somewhere to go: the next arrow is enabled once the
    // reader knows the next piece. Asserted here rather than when the reader
    // opens: only the scenarios that swipe put a second piece in the library.
    await expect(
        page.locator('dialog[open]').getByRole('button', {
            name: 'Next',
            exact: true,
            includeHidden: true,
        }),
    ).toBeEnabled();
    // The finger lands on the sheet, which sits inside the viewer's own
    // SwipeContainer. Dispatching on the <dialog> itself only bubbles to the
    // layout's container, and that one deliberately bows out while the viewer
    // is open (guardOverlay) so the two don't both drive the gesture.
    await swipeAcross(page, page.locator('dialog[open]'), 'left');
});

Then('I am still reading full-screen', async ({ page }) => {
    await expect(page.locator('dialog[open]')).toBeVisible();
});

Then('I am reading full-screen', async ({ page }) => {
    await expectReaderReady(page);
});

// The counterpart of the setlist behaviour: the library opens a piece, it does
// not start reading it. Without this the setlist scenarios would still pass if
// every piece opened full-screen. Waits for the piece page to have rendered
// first — an absence asserted on a page still loading passes no matter what
// opens next.
Then('I am not reading full-screen', async ({ page }) => {
    // A file list, by its accessible name: the parts, or the other files of a
    // piece with no part.
    await expect(
        page.getByRole('list', { name: /^(Parts|Other files)$/ }).first(),
    ).toBeVisible();
    await expect(page.locator('dialog[open]')).toHaveCount(0);
});

/** The desk the reader is showing. Scoped to the viewer, which is the only
 *  place a desk is named now that the piece page lists the parts instead. */
async function expectReadingDesk(page: Page, instrument: string) {
    await expect(deskPicker(page)).toContainText(instrument);
}

Then('I am reading the {string} part', async ({ page }, instrument: string) => {
    await expectReadingDesk(page, instrument);
});

Then(
    'I am still reading the {string} part',
    async ({ page }, instrument: string) => {
        await expectReadingDesk(page, instrument);
    },
);

Then('there is no part for that instrument', async ({ page }) => {
    await expect(
        page
            .locator('dialog[open]')
            .getByText('No part for this instrument yet.'),
    ).toBeVisible();
});

Then('I see the piece {string}', async ({ page }, title: string) => {
    // The bar's title button, which opens the list of pieces.
    await expect(
        page
            .locator('dialog[open]')
            .getByRole('button', { name: /Change piece$/ }),
    ).toContainText(title);
});

Then(
    'the part is assigned to {string}',
    async ({ page }, instrument: string) => {
        await expect(
            page.getByRole('button', { name: instrument, exact: true }),
        ).toHaveAttribute('aria-pressed', 'true');
    },
);

/** The sheet that adds an arranger, opened from the field's Add button. By
 *  role, not `dialog[open]`: it is Skeleton's Dialog, which portals a
 *  role="dialog" div rather than a native <dialog>. */
async function openArrangerSheet(page: Page): Promise<Locator> {
    await page.getByRole('button', { name: 'Add an arranger' }).click();
    return page.getByRole('dialog', { name: 'Add an arranger' });
}

When(
    'I credit the member {string} as an arranger',
    async ({ page }, name: string) => {
        const sheet = await openArrangerSheet(page);
        await sheet.getByRole('searchbox').fill(name);
        await sheet.getByRole('button', { name, exact: true }).click();
        await sheet.getByRole('button', { name: 'Done' }).click();
        await expect(sheet).toHaveCount(0);
    },
);

When('I credit {string} as an arranger', async ({ page }, name: string) => {
    const sheet = await openArrangerSheet(page);
    await sheet.getByRole('searchbox').fill(name);
    // Not a member: the sheet offers the name itself, and closes on it.
    await sheet.getByRole('button', { name: /^Add “/ }).click();
    await expect(sheet).toHaveCount(0);
});

/** The header subtitle, which is where a piece says who arranged it — the body
 *  carries the files and nothing else.
 *
 *  Filtered to the visible one: the swipe pre-renders the neighbouring pieces,
 *  and their headers carry the same subtitle behind `inert`. Matching them is
 *  worse than a strict-mode error, since a stale credit would satisfy the
 *  assertion the routed header was meant to answer. */
function headerSubtitle(page: Page, text: string | RegExp): Locator {
    return page
        .locator('header')
        .getByText(text)
        .filter({ visible: true })
        .first();
}

Then('the piece is credited to {string}', async ({ page }, names: string) => {
    await expect(headerSubtitle(page, `Arranged by ${names}`)).toBeVisible();
});

Then('the piece shows the day it was added', async ({ page }) => {
    await expect(headerSubtitle(page, /^Added on /)).toBeVisible();
});

/** A named action on screen: a link to a form, or a button that opens one. */
function action(page: Page, name: string): Locator {
    return page
        .getByRole('link', { name, exact: true })
        .or(page.getByRole('button', { name, exact: true }))
        .filter({ visible: true });
}

Then('I see the {string} action', async ({ page }, name: string) => {
    await expect(action(page, name).first()).toBeVisible();
});

Then('I do not see the {string} action', async ({ page }, name: string) => {
    await expect(action(page, name)).toHaveCount(0);
});

Given(
    'the piece {string} is archived',
    async ({ workerServers }, title: string) => {
        setPieceActive(workerServers.dbPath, fanfareSlug, title, false);
    },
);

When('I edit the piece', async ({ page }) => {
    await page.getByRole('link', { name: 'Edit', exact: true }).click();
    await expect(page).toHaveURL(/\/edit$/);
});

// The switch hides its checkbox, so the visible label is what flips it.
When('I turn on {string}', async ({ page }, label: string) => {
    const field = page.locator('label', { hasText: label });
    await field.getByText(label, { exact: true }).click();
    await expect(field.locator('input[type="checkbox"]')).toBeChecked();
});

When('I turn off {string}', async ({ page }, label: string) => {
    const field = page.locator('label', { hasText: label });
    await field.getByText(label, { exact: true }).click();
    await expect(field.locator('input[type="checkbox"]')).not.toBeChecked();
});

When('I close the search', async ({ page }) => {
    await page
        .getByRole('button', { name: 'Close the search', exact: true })
        .filter({ visible: true })
        .first()
        .click();
});

When('I open the archived pieces', async ({ page }) => {
    const toggle = page
        .getByRole('button', { name: 'Archived pieces', exact: true })
        .filter({ visible: true })
        .first();
    await toggle.click();
    await expect(toggle).toHaveAttribute('aria-pressed', 'true');
});

Then('the archived pieces are shown', async ({ page }) => {
    await expect(
        page
            .getByRole('button', { name: 'Archived pieces', exact: true })
            .filter({ visible: true })
            .first(),
    ).toHaveAttribute('aria-pressed', 'true');
});

When('I include the archived pieces', async ({ page }) => {
    const chip = page.getByRole('button', { name: 'Include archived pieces' });
    await chip.click();
    await expect(chip).toHaveAttribute('aria-pressed', 'true');
});

When('I search for the piece {string}', async ({ page }, text: string) => {
    // The search opens from the magnifier in the header, in place of its title.
    await page.getByRole('button', { name: 'Search the tunes' }).click();
    await page.getByRole('searchbox', { name: 'Search the tunes' }).fill(text);
});

Then(
    'the piece {string} is not in the list',
    async ({ page }, title: string) => {
        // The list is there first: an absent list would pass the count too.
        const rows = page.locator('li[id^="piece-list-"] a');
        await expect(rows.first()).toBeVisible();
        await expect(rows.filter({ hasText: title })).toHaveCount(0);
    },
);

Then('the piece {string} is in the list', async ({ page }, title: string) => {
    await expect(
        page.locator('li[id^="piece-list-"] a').filter({ hasText: title }),
    ).toBeVisible();
});

Then(
    'the piece {string} is listed as archived',
    async ({ page }, title: string) => {
        // The mark is an icon, named for screen readers in the row's link.
        await expect(
            page
                .locator('li[id^="piece-list-"] a')
                .filter({ hasText: title })
                .filter({ hasText: 'Archived' }),
        ).toBeVisible();
    },
);

Then(
    'the piece {string} is not marked archived',
    async ({ page }, title: string) => {
        const row = page
            .locator('li[id^="piece-list-"] a')
            .filter({ hasText: title });
        await expect(row).toBeVisible();
        await expect(row).not.toContainText('Archived');
    },
);

Then('the piece is marked {string}', async ({ page }, badge: string) => {
    await expect(
        page
            .locator('header')
            .getByText(badge, { exact: true })
            .filter({ visible: true })
            .first(),
    ).toBeVisible();
});

Then(
    'the file {string} is listed under {string}',
    async ({ page }, file: string, list: string) => {
        await expect(
            page
                .getByRole('list', { name: list, exact: true })
                .getByRole('button', { name: file }),
        ).toBeVisible();
    },
);

Then(
    'the {string} part is listed under {string}',
    async ({ page }, desk: string, list: string) => {
        await expect(
            page
                .getByRole('list', { name: list, exact: true })
                .getByRole('button', { name: desk })
                .first(),
        ).toBeVisible();
    },
);

/** The level shown in the reader's bar, which takes the sheet back to the
 *  width of the page. */
function zoomLevel(page: Page): Locator {
    return page
        .locator('dialog[open]')
        .getByRole('button', { name: /Back to the page width$/ });
}

When('I zoom in', async ({ page }) => {
    await page
        .locator('dialog[open]')
        .getByRole('button', { name: 'Zoom in', exact: true })
        .click();
});

When('I go back to the page width', async ({ page }) => {
    await zoomLevel(page).click();
});

When('I double-tap the part', async ({ page }) => {
    await doubleTap(page, page.locator('dialog[open]'));
});

When('I swipe across the part', async ({ page }) => {
    await swipeAcross(page, page.locator('dialog[open]'), 'left');
    // A swipe that went through slides for 200 ms before the next piece
    // loads: give it the time to show, or the piece still on screen proves
    // nothing.
    await page.waitForTimeout(600);
});

/** The middle of the reader, where the sheet is. */
async function readerCentre(page: Page): Promise<{ x: number; y: number }> {
    const box = await page.locator('dialog[open]').boundingBox();
    if (!box) throw new Error('The reader is not open');
    return { x: box.x + box.width / 2, y: box.y + box.height / 2 };
}

/** How far the sheet under the middle of the reader is scrolled. */
async function sheetScroll(page: Page): Promise<{ left: number; top: number }> {
    return page.evaluate(
        ({ x, y }) => {
            // The first ancestor that scrolls sideways: the sheet inside it
            // overflows too, but does not scroll.
            const scrolls = (node: Element) =>
                node instanceof HTMLElement &&
                node.scrollWidth > node.clientWidth &&
                ['auto', 'scroll'].includes(getComputedStyle(node).overflowX);
            let node = document.elementFromPoint(x, y);
            while (node && !scrolls(node)) node = node.parentElement;
            if (!(node instanceof HTMLElement))
                throw new Error('No zoomed sheet');
            return { left: node.scrollLeft, top: node.scrollTop };
        },
        await readerCentre(page),
    );
}

/** Where the sheet was scrolled before the drag, for each page. */
const scrollBeforeDrag = new WeakMap<Page, { left: number; top: number }>();

When('I drag the part up and to the left with the mouse', async ({ page }) => {
    // The zoom has reached the sheet once it can scroll sideways.
    await expect(async () => {
        await sheetScroll(page);
    }).toPass({ timeout: 5000 });
    scrollBeforeDrag.set(page, await sheetScroll(page));
    const from = await readerCentre(page);
    await page.mouse.move(from.x, from.y);
    await page.mouse.down();
    await page.mouse.move(from.x - 120, from.y - 120, { steps: 10 });
    await page.mouse.up();
});

Then(
    'the part shows a passage further right and further down',
    async ({ page }) => {
        const before = scrollBeforeDrag.get(page);
        if (!before) throw new Error('The part was not dragged');
        await expect(async () => {
            const after = await sheetScroll(page);
            expect(after.left).toBeGreaterThan(before.left + 60);
            expect(after.top).toBeGreaterThan(before.top + 60);
        }).toPass({ timeout: 5000 });
    },
);

When('I go to the next piece in the reader', async ({ page }) => {
    await page
        .locator('dialog[open]')
        .getByRole('button', { name: 'Next', exact: true })
        .click();
});

Then('the part is zoomed to {string}', async ({ page }, level: string) => {
    await expect(zoomLevel(page)).toBeEnabled();
    await expect(zoomLevel(page)).toContainText(level);
});

Then('the part is at the width of the page', async ({ page }) => {
    await expect(zoomLevel(page)).toBeDisabled();
    await expect(zoomLevel(page)).toContainText('100%');
});

// --- Instruments the band does not play ---

Given(
    'the piece {string} has a part for {string}',
    async ({ workerServers }, title: string, instrument: string) => {
        seedPartFor(workerServers.dbPath, fanfareSlug, title, instrument);
    },
);

When(
    'I assign the part to the other instrument {string}',
    async ({ page }, instrument: string) => {
        await page.getByRole('button', { name: 'Other instrument…' }).click();
        await openSheet(page)
            .getByRole('button')
            .filter({ has: page.getByText(instrument, { exact: true }) })
            .click();
        await expect(
            page.getByRole('button', { name: instrument, exact: true }),
        ).toHaveAttribute('aria-pressed', 'true');
    },
);

When("I open the reader's instrument choice", async ({ page }) => {
    await deskPicker(page).click();
});

/** The reader's instrument sheet, open over the reader. */
function readerSheet(page: Page) {
    return page.locator('dialog[open]').getByRole('dialog');
}

Then(
    'the reader offers {string} among the other instruments',
    async ({ page }, instrument: string) => {
        const sheet = readerSheet(page);
        await expect(
            sheet.getByText('Other instruments', { exact: true }),
        ).toBeVisible();
        await expect(
            sheet.getByRole('button', { name: instrument, exact: true }),
        ).toBeVisible();
    },
);

Then(
    'the reader does not offer {string}',
    async ({ page }, instrument: string) => {
        await expect(
            readerSheet(page).getByRole('button', { name: instrument }),
        ).toHaveCount(0);
    },
);

Then(
    'my instrument choices do not offer {string}',
    async ({ page }, instrument: string) => {
        await pickerField(page, 'My instrument').click();
        const sheet = openSheet(page);
        await expect(sheet.getByText('Trumpet', { exact: true })).toBeVisible();
        await expect(sheet.getByText(instrument, { exact: true })).toHaveCount(
            0,
        );
    },
);

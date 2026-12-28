import type { APIRequestContext, Page } from '@playwright/test';
import Database from 'better-sqlite3';
import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';
import {
    createEvent,
    findEventId,
    generateHexId,
    getBandSlugs,
    getFanfareSlug,
    getSetlistId,
    latestOtpCode,
} from '../helpers/db';

const { Given, When, Then } = createBdd(test);

const fanfareSlug = getFanfareSlug();

/** The card the messaging app got, as HTML. */
let card = '';
/** The links shared in this scenario, in order. Read from the page, which is
 *  new for each scenario. */
let shared: string[] = [];
/** A short link prepared by a step, to open in a later one. */
let preparedLink = '';

/** The id of a piece of the band, by its title. */
function pieceId(dbPath: string, title: string): string {
    const db = new Database(dbPath);
    const row = db
        .prepare(
            'SELECT p.id FROM piece p JOIN fanfare f ON f.id = p.fanfare_id WHERE f.slug = ? AND p.title = ?',
        )
        .get(fanfareSlug, title) as { id: string };
    db.close();
    return row.id;
}

/** Fetch the card of a page as WhatsApp does, asking for English. */
async function readCard(
    request: APIRequestContext,
    path: string,
): Promise<void> {
    const response = await request.get(`/api/link-preview/${path}`, {
        headers: { 'User-Agent': 'WhatsApp/2.24', 'Accept-Language': 'en' },
    });
    card = await response.text();
}

/** The content of an Open Graph tag of the card, unescaped. */
function cardTag(property: string): string {
    const match = card.match(
        new RegExp(`<meta property="og:${property}" content="([^"]*)">`),
    );
    return (match?.[1] ?? '')
        .replaceAll('&quot;', '"')
        .replaceAll('&#x27;', "'")
        .replaceAll('&lt;', '<')
        .replaceAll('&gt;', '>')
        .replaceAll('&amp;', '&');
}

// --- The card of a link ---

Given(
    'there is an event {string} on {word} at {word} UTC',
    async ({ workerServers }, name: string, day: string, time: string) => {
        createEvent(
            workerServers.dbPath,
            fanfareSlug,
            name,
            `${day}T${time}:00Z`,
        );
    },
);

When(
    'a messaging app reads the link to the event {string}',
    async ({ page, workerServers }, name: string) => {
        const id = findEventId(workerServers.dbPath, fanfareSlug, name);
        await readCard(page.request, `fanfare/${fanfareSlug}/events/${id}`);
    },
);

When(
    'a messaging app reads the link to the piece {string}',
    async ({ page, workerServers }, title: string) => {
        const id = pieceId(workerServers.dbPath, title);
        await readCard(page.request, `fanfare/${fanfareSlug}/partitions/${id}`);
    },
);

When(
    'a messaging app reads the link to the setlist {string}',
    async ({ page, workerServers }, name: string) => {
        const id = getSetlistId(workerServers.dbPath, fanfareSlug, name);
        await readCard(
            page.request,
            `fanfare/${fanfareSlug}/partitions/setlists/${id}`,
        );
    },
);

When(
    'a messaging app reads the link to the announcement {string}',
    async ({ page, workerServers }, title: string) => {
        const db = new Database(workerServers.dbPath);
        const row = db
            .prepare(
                'SELECT a.id FROM announcement a JOIN fanfare f ON f.id = a.fanfare_id WHERE f.slug = ? AND a.title = ?',
            )
            .get(fanfareSlug, title) as { id: string };
        db.close();
        await readCard(
            page.request,
            `fanfare/${fanfareSlug}/announcements/${row.id}`,
        );
    },
);

When(
    'a messaging app reads a link to an event that does not exist',
    async ({ page }) => {
        await readCard(
            page.request,
            `fanfare/${fanfareSlug}/events/${generateHexId()}`,
        );
    },
);

Then('the card title is {string}', async ({}, title: string) => {
    expect(cardTag('title')).toBe(title);
});

Then('the card text is {string}', async ({}, text: string) => {
    expect(cardTag('description')).toBe(text);
});

Then('the card does not show {string}', async ({}, text: string) => {
    expect(card).not.toContain(text);
});

// --- Sharing ---

/** How many links the page has shared so far. */
function sharedCount(page: Page): Promise<number> {
    return page.evaluate(
        () => (window as unknown as { shared?: string[] }).shared?.length ?? 0,
    );
}

When('I share it', async ({ page }) => {
    // Catch what the share sheet would get, as a phone would show it.
    await page.evaluate(() => {
        const win = window as unknown as { shared?: string[] };
        win.shared ??= [];
        Object.defineProperty(navigator, 'share', {
            configurable: true,
            value: async (data: { url: string }) => {
                win.shared?.push(data.url);
            },
        });
    });
    const before = await sharedCount(page);
    await page
        .getByRole('button', {
            name: /^Share (event|piece|setlist|announcement)$/,
        })
        .filter({ visible: true })
        .first()
        .click();
    await expect.poll(() => sharedCount(page)).toBe(before + 1);
    shared = await page.evaluate(
        () => (window as unknown as { shared: string[] }).shared,
    );
});

Given('my browser never reports the end of a share', async ({ page }) => {
    // As Firefox for Android does: a share never settles, and each navigator
    // refuses a new one while the last is pending. Installed in every frame,
    // so a frame's navigator behaves the same.
    await page.addInitScript(() => {
        const top = window.top as unknown as { opened?: string[] };
        Object.defineProperty(Navigator.prototype, 'share', {
            configurable: true,
            value(this: Navigator & { busy?: boolean }, data: { url: string }) {
                if (this.busy) {
                    return Promise.reject(
                        new DOMException(
                            'One share at a time',
                            'InvalidStateError',
                        ),
                    );
                }
                this.busy = true;
                top.opened ??= [];
                top.opened.push(data.url);
                return new Promise(() => {});
            },
        });
    });
});

/** The visible share button of the open page. */
function shareButton(page: Page) {
    return page
        .getByRole('button', {
            name: /^Share (event|piece|setlist|announcement)$/,
        })
        .filter({ visible: true })
        .first();
}

When('I tap share', async ({ page }) => {
    await shareButton(page).click();
});

When('I tap share again after closing the sheet', async ({ page }) => {
    // Someone closes the sheet, then taps again: well over the second within
    // which a second tap counts as a double tap. The page's clock is the
    // test's: move it on rather than wait.
    await page.clock.runFor(1_100);
    await shareButton(page).click();
});

When('I tap share twice quickly', async ({ page }) => {
    await shareButton(page).dblclick();
});

Then(
    'the share sheet opened {int} times with the short link of the event',
    async ({ page }, times: number) => {
        const opened = () =>
            page.evaluate(
                () => (window as unknown as { opened?: string[] }).opened ?? [],
            );
        await expect.poll(async () => (await opened()).length).toBe(times);
        for (const url of await opened()) {
            expect(url).toMatch(/\/e\/[A-Za-z0-9]{8}$/);
        }
    },
);

// The last tap's answer is still on its way when the sheet count holds: let it
// settle for two frames, or a message it raises would come after the check.
Then('no message about the link shows', async ({ page }) => {
    await page.evaluate(
        () =>
            new Promise<void>((resolve) =>
                requestAnimationFrame(() =>
                    requestAnimationFrame(() => resolve()),
                ),
            ),
    );
    await expect(
        page.getByText(/^(Link copied!|Could not share the link\.)$/),
    ).toHaveCount(0);
});

Then(
    'the shared link is a short link to the {word}',
    async ({}, kind: string) => {
        const letter = {
            event: 'e',
            piece: 'p',
            setlist: 's',
            announcement: 'a',
        }[kind];
        expect(shared.at(-1)).toMatch(new RegExp(`/${letter}/[A-Za-z0-9]{8}$`));
    },
);

When('I open the shared link', async ({ page }) => {
    await page.goto(new URL(shared.at(-1) ?? '').pathname);
});

Given(
    'there is a short link to an event of another band',
    async ({ workerServers }) => {
        const other = getBandSlugs(workerServers.dbPath).b;
        const eventId = createEvent(
            workerServers.dbPath,
            other,
            'Other Band Parade',
            '2099-08-15T20:00:00Z',
        );
        const db = new Database(workerServers.dbPath);
        const event = db
            .prepare('SELECT share_code FROM event WHERE id = ?')
            .get(eventId) as { share_code: string };
        db.close();
        preparedLink = `/e/${event.share_code}`;
    },
);

When('I open that short link', async ({ page }) => {
    await page.goto(preparedLink);
});

// --- After the login ---

Given('I am logged out', async ({ page }) => {
    await page.context().clearCookies();
});

When('my session ends', async ({ page }) => {
    // The session ends on a page at rest. A request still running when the
    // cookies go would get a 401 and send the login back to that page.
    await page.waitForLoadState('networkidle');
    await page.context().clearCookies();
});

When(
    'I open the link to the event {string}',
    async ({ page, workerServers }, name: string) => {
        const id = findEventId(workerServers.dbPath, fanfareSlug, name);
        await page.goto(`/fanfare/${fanfareSlug}/events/${id}`);
    },
);

When('I log in as {string}', async ({ page, workerServers }, email: string) => {
    await page.getByLabel('Email address', { exact: true }).fill(email);
    await page.getByRole('button', { name: 'Get code' }).click();
    const codeField = page.getByRole('textbox', {
        name: /verification code/i,
    });
    await expect(codeField).toBeVisible();
    await expect
        .poll(() => latestOtpCode(workerServers.dbPath, email))
        .toBeTruthy();
    await codeField.fill(latestOtpCode(workerServers.dbPath, email));
    await page.getByRole('button', { name: 'Verify' }).click();
});

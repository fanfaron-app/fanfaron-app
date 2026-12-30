import type { Page, Request, Response } from '@playwright/test';
import { createBdd } from 'playwright-bdd';
import { expect, stored, test } from '../fixtures';
import {
    createEvent,
    daysFromNow,
    findEventId,
    getFanfareSlug,
    setEventType,
    storedDate,
} from '../helpers/db';

const { Given, When, Then } = createBdd(test);

const fanfareSlug = getFanfareSlug();

/** Where the agenda stands on screen: the top of its visible rows, under what
 *  stays stuck above them, its event rows and the Today mark. */
interface AgendaShot {
    viewTop: number;
    rows: { name: string; top: number; bottom: number }[];
    mark: { top: number; bottom: number } | null;
}

/** The agenda on screen: the table when it shows, else the list. */
function agendaShot(page: Page): Promise<AgendaShot> {
    return page.evaluate(() => {
        const shown = (el: Element) => el.getClientRects().length > 0;
        const table = [...document.querySelectorAll('[role="grid"]')].find(
            shown,
        );
        const list = [...document.querySelectorAll('[data-agenda-list]')].find(
            shown,
        );
        const root = table ?? list;
        if (!root) return { viewTop: 0, rows: [], mark: null };
        let viewTop = 0;
        if (table) {
            // The cells of the head stay stuck at the top of the box, while
            // the head itself scrolls away with the table.
            const head = table.querySelector<HTMLElement>('thead');
            viewTop =
                (table.parentElement?.getBoundingClientRect().top ?? 0) +
                (head?.offsetHeight ?? 0);
        } else {
            // The month heading stays stuck at the top, under the app bar or
            // at the top of the pane that scrolls.
            let box = root.parentElement;
            while (
                box &&
                box !== document.body &&
                !/auto|scroll/.test(getComputedStyle(box).overflowY)
            ) {
                box = box.parentElement;
            }
            const head = root.querySelector<HTMLElement>('[data-month-head]');
            const stuck = head
                ? Number.parseFloat(getComputedStyle(head).top) +
                  head.offsetHeight
                : 0;
            // In a pane, the heading sticks inside the pane's padding.
            const boxTop =
                box && box !== document.body
                    ? box.getBoundingClientRect().top +
                      Number.parseFloat(getComputedStyle(box).paddingTop)
                    : 0;
            viewTop = boxTop + stuck;
        }
        const rows = [
            ...root.querySelectorAll(
                table ? 'tr[data-event-row]' : 'li[id^="event-list-"]',
            ),
        ].map((row) => {
            const box = row.getBoundingClientRect();
            const name = row.querySelector('a')?.textContent ?? '';
            return { name: name.trim(), top: box.top, bottom: box.bottom };
        });
        const mark = root
            .querySelector('[data-today-mark]')
            ?.getBoundingClientRect();
        return {
            viewTop,
            rows,
            mark: mark ? { top: mark.top, bottom: mark.bottom } : null,
        };
    });
}

/** The first event row with a part on screen, under the sticky top. */
function firstOnScreen(shot: AgendaShot) {
    return shot.rows.find((row) => row.bottom > shot.viewTop + 1);
}

/** Scroll the agenda: by some pixels, or to its top or bottom. Returns how
 *  far the agenda is then scrolled from its top. */
function scrollAgenda(
    page: Page,
    by: number | 'top' | 'bottom',
): Promise<number> {
    return page.evaluate((by) => {
        const shown = (el: Element) => el.getClientRects().length > 0;
        const table = [...document.querySelectorAll('[role="grid"]')].find(
            shown,
        );
        const list = [...document.querySelectorAll('[data-agenda-list]')].find(
            shown,
        );
        let box: Element | null = table ? table.parentElement : null;
        if (!table && list) {
            box = list.parentElement;
            while (
                box &&
                box !== document.body &&
                !/auto|scroll/.test(getComputedStyle(box).overflowY)
            ) {
                box = box.parentElement;
            }
            if (box === document.body) box = null;
        }
        const target = box ?? document.scrollingElement;
        if (!target) return 0;
        if (by === 'top') target.scrollTo({ top: 0, behavior: 'instant' });
        else if (by === 'bottom')
            target.scrollTo({ top: target.scrollHeight, behavior: 'instant' });
        else target.scrollBy({ top: by, behavior: 'instant' });
        return target.scrollTop;
    }, by);
}

/**
 * Whether an end of the agenda is on screen: its mark, or, before today, the
 * line that says there is nothing. A mark has no height, and Playwright
 * never takes an empty box for a visible one: its place is read instead.
 */
function atEnd(page: Page, end: 'start' | 'end'): Promise<boolean> {
    return page.evaluate((end) => {
        const marks = [
            ...document.querySelectorAll(`[data-agenda-end="${end}"]`),
        ];
        const none =
            end === 'start'
                ? [...document.querySelectorAll('p')].filter((p) =>
                      /^No past events/.test(p.textContent?.trim() ?? ''),
                  )
                : [];
        return [...marks, ...none].some((el) => {
            if (el.getClientRects().length === 0) return false;
            const { top } = el.getBoundingClientRect();
            return top >= 0 && top <= window.innerHeight;
        });
    }, end);
}

/**
 * Where the mark that loads older events stands, and whether a new observer
 * sees it. The mark follows the "Load older events" button, which only the
 * keyboard shows. When older events never load, this tells a mark off screen
 * from an observer of the app that stopped reporting.
 */
function olderMark(page: Page): Promise<unknown> {
    return page.evaluate(async () => {
        const button = [...document.querySelectorAll('button')].find(
            (el) =>
                el.textContent?.trim() === 'Load older events' &&
                el.nextElementSibling,
        );
        const mark = button?.nextElementSibling;
        if (!mark) return 'no mark: no older events to load';

        let box = mark.parentElement;
        while (
            box &&
            box !== document.body &&
            !/auto|scroll/.test(getComputedStyle(box).overflowY)
        ) {
            box = box.parentElement;
        }
        const root = box && box !== document.body ? box : null;
        const place = (el: Element) => {
            const { top, bottom } = el.getBoundingClientRect();
            return { top: Math.round(top), bottom: Math.round(bottom) };
        };
        // The app watches the mark the same way. No answer in 2 s means the
        // page draws no frame.
        const seen = await new Promise<boolean | 'no answer'>((resolve) => {
            const observer = new IntersectionObserver(
                ([entry]) => {
                    observer.disconnect();
                    resolve(entry.isIntersecting);
                },
                { root },
            );
            observer.observe(mark);
            setTimeout(() => {
                observer.disconnect();
                resolve('no answer');
            }, 2000);
        });
        return {
            mark: place(mark),
            box: root
                ? {
                      ...place(root),
                      scrollTop: root.scrollTop,
                      scrollHeight: root.scrollHeight,
                      clientHeight: root.clientHeight,
                  }
                : { viewport: window.innerHeight },
            seenByNewObserver: seen,
            visibility: document.visibilityState,
        };
    });
}

/** Run a step that waits for older events, and say where their mark stands
 *  if they never come. */
async function waitingForOlder(page: Page, step: () => Promise<void>) {
    try {
        await step();
    } catch (error) {
        const mark = await olderMark(page);
        throw new Error(
            `${error instanceof Error ? error.message : error}\n` +
                `Mark that loads older events: ${JSON.stringify(mark)}`,
            { cause: error },
        );
    }
}

/** Scroll to one end of the agenda until it shows: the older or the later
 *  events load on the way. */
async function scrollToEnd(page: Page, end: 'start' | 'end') {
    const answers: string[] = [];
    const listen = (response: Response) => {
        if (/\/events\?/.test(response.url())) {
            const query = new URL(response.url()).search;
            answers.push(`${response.status()} ${query}`);
        }
    };
    page.on('response', listen);
    try {
        await expect(async () => {
            await scrollAgenda(page, end === 'start' ? 'top' : 'bottom');
            await expect
                .poll(() => atEnd(page, end), { timeout: 1000 })
                .toBe(true);
        }).toPass({ timeout: 20_000 });
    } catch (error) {
        // This step failed once under load and never again. Say what the
        // list showed and what the server answered, so the next failure
        // gives its cause.
        const shown = await page.evaluate(() => ({
            rows: document.querySelectorAll('li[id^="event-list-"]').length,
            retry: [...document.querySelectorAll('button')].some(
                (button) => button.textContent?.trim() === 'Retry',
            ),
            loading: document.querySelectorAll('.animate-pulse').length,
            scrollTop: document.scrollingElement?.scrollTop,
        }));
        const mark = end === 'start' ? await olderMark(page) : null;
        throw new Error(
            `The ${end} of the agenda never showed: ${JSON.stringify(shown)}\n` +
                `Event lists the server answered:\n${answers.join('\n')}` +
                (mark
                    ? `\nMark that loads older events: ${JSON.stringify(mark)}`
                    : ''),
            { cause: error },
        );
    } finally {
        page.off('response', listen);
    }
}

// --- Setup ---

/** Two digits, so the names sort as the events do. */
function numbered(prefix: string, index: number): string {
    return `${prefix} ${String(index).padStart(2, '0')}`;
}

// Two days ago at least: a timed event without an end lasts a day, and one
// from yesterday evening may not be over yet.
Given(
    'there are {int} events in the past',
    async ({ workerServers }, count: number) => {
        for (let i = 1; i <= count; i++) {
            createEvent(
                workerServers.dbPath,
                fanfareSlug,
                numbered('Old gig', i),
                storedDate(new Date(daysFromNow(-(i + 1)))),
            );
        }
    },
);

Given(
    'there is a busking event {string} {int} days ago',
    async ({ workerServers }, name: string, days: number) => {
        const id = createEvent(
            workerServers.dbPath,
            fanfareSlug,
            name,
            storedDate(new Date(daysFromNow(-days))),
        );
        setEventType(workerServers.dbPath, id, 'BUSKING');
    },
);

Given(
    'there is a busking event {string} in {int} days',
    async ({ workerServers }, name: string, days: number) => {
        const id = createEvent(
            workerServers.dbPath,
            fanfareSlug,
            name,
            storedDate(new Date(daysFromNow(days))),
        );
        setEventType(workerServers.dbPath, id, 'BUSKING');
    },
);

Given(
    'there are {int} upcoming events',
    async ({ workerServers }, count: number) => {
        for (let i = 1; i <= count; i++) {
            createEvent(
                workerServers.dbPath,
                fanfareSlug,
                numbered('Coming gig', i),
                storedDate(new Date(daysFromNow(i + 1))),
            );
        }
    },
);

// --- Where the agenda stands ---

Then(
    'the first event on screen is {string}',
    async ({ page }, name: string) => {
        await expect
            .poll(async () => firstOnScreen(await agendaShot(page))?.name ?? '')
            .toContain(name);
    },
);

Then('the first event row on screen is not over yet', async ({ page }) => {
    await expect
        .poll(async () => {
            const shot = await agendaShot(page);
            const first = firstOnScreen(shot);
            return !!first && !!shot.mark && first.top >= shot.mark.bottom - 1;
        })
        .toBe(true);
});

Then('the Today mark is just above the screen', async ({ page }) => {
    await expect
        .poll(async () => {
            const { mark, viewTop } = await agendaShot(page);
            return (
                !!mark &&
                mark.bottom <= viewTop + 2 &&
                mark.bottom > viewTop - 120
            );
        })
        .toBe(true);
});

Then(
    'the agenda shows the event {string} selected',
    async ({ page }, name: string) => {
        const link = page
            .locator('li[id^="event-list-"]')
            .filter({ hasText: name })
            .locator('a[aria-current="page"]');
        await expect(link).toBeInViewport();
    },
);

Then(
    'the agenda does not hold the event {string}',
    async ({ page }, name: string) => {
        await expect(
            page.locator('li[id^="event-list-"]').filter({ hasText: name }),
        ).toHaveCount(0);
    },
);

Then('I see the Today mark', async ({ page }) => {
    await expect(
        page.locator('[data-today-mark]').filter({ visible: true }).first(),
    ).toBeInViewport();
});

Then('the event {string} shows once', async ({ page }, name: string) => {
    await expect(
        page.locator('li[id^="event-list-"]').filter({ hasText: name }),
    ).toHaveCount(1);
});

// --- Scrolling ---

When(/^I scroll the (?:list|table) up$/, async ({ page }) => {
    await scrollAgenda(page, -200);
});

When(/^I scroll the (?:list|table) down a little$/, async ({ page }) => {
    await scrollAgenda(page, 100);
});

When(/^I scroll the (?:list|table) up to its start$/, async ({ page }) => {
    await scrollToEnd(page, 'start');
});

When('I scroll the list down to its end', async ({ page }) => {
    await scrollToEnd(page, 'end');
});

/** The requests for past events each page has not had an answer to. */
const pastInFlight = new WeakMap<Page, Set<Request>>();

/** Start counting the page's requests for past events still on their way. */
function trackPastEvents(page: Page): Set<Request> {
    let pending = pastInFlight.get(page);
    if (pending) return pending;
    const inFlight = new Set<Request>();
    pending = inFlight;
    pastInFlight.set(page, inFlight);
    const done = (request: Request) => inFlight.delete(request);
    page.on('request', (request) => {
        if (/filter=ended/.test(request.url())) inFlight.add(request);
    });
    page.on('requestfinished', done);
    page.on('requestfailed', done);
    return inFlight;
}

/** Wait until the past events the list asked for have come. The list sees
 *  the scroll and asks for the next page within a couple of frames. */
async function pastEventsSettled(page: Page): Promise<void> {
    const inFlight = trackPastEvents(page);
    await page.evaluate(
        () =>
            new Promise<void>((resolve) =>
                requestAnimationFrame(() =>
                    requestAnimationFrame(() => resolve()),
                ),
            ),
    );
    await expect.poll(() => inFlight.size).toBe(0);
}

When('I scroll the list up by two screens', async ({ page }) => {
    // Half a screen at a time: the older events load on the way, and the
    // rows on screen stay where they are while they do.
    const height = page.viewportSize()?.height ?? 800;
    trackPastEvents(page);
    for (let i = 0; i < 4; i++) {
        await scrollAgenda(page, -height / 2);
        await pastEventsSettled(page);
        // At the top of the rows loaded, wait for the older events. On a
        // slow server they come late, and the list is too short to leave
        // today off screen.
        await waitingForOlder(page, () =>
            expect
                .poll(
                    async () =>
                        (await scrollAgenda(page, 0)) > 1 ||
                        (await atEnd(page, 'start')),
                )
                .toBe(true),
        );
    }
});

/** The pages of older events held back in a test, until they are let go. */
const heldOlder = new WeakMap<
    Page,
    { asked: boolean; letGo: () => void; requests: Request[] }
>();

Given('older events are slow to come', async ({ page }) => {
    const { promise: goes, resolve: letGo } = Promise.withResolvers<void>();
    const held = { asked: false, letGo, requests: [] as Request[] };
    heldOlder.set(page, held);
    // The first page of past events comes at once. Only the next ones wait.
    await page.route(/filter=ended.*cursor=/, async (route) => {
        held.asked = true;
        held.requests.push(route.request());
        await goes;
        await route.continue();
    });
});

When(
    'I scroll the list up until older events are asked for',
    async ({ page }) => {
        // Again until they are: the agenda scrolls to today as it opens.
        await waitingForOlder(page, () =>
            expect(async () => {
                await scrollAgenda(page, 'top');
                await expect
                    .poll(() => heldOlder.get(page)?.asked, { timeout: 1000 })
                    .toBe(true);
            }).toPass({ timeout: 10_000 }),
        );
    },
);

When('the older events on their way arrive', async ({ page }) => {
    const held = heldOlder.get(page);
    trackPastEvents(page);
    held?.letGo();
    // Each comes back, or fails if the app dropped it.
    await Promise.all(
        held?.requests.map((request) => request.response()) ?? [],
    );
    // The way back to today lasts 1.5 s, and the app may ask for them again
    // at its end: run the page's clock past it, then let what it asked come.
    await page.clock.runFor(1_600);
    await pastEventsSettled(page);
});

Then(
    'I see the {int} past events, oldest first',
    async ({ page }, count: number) => {
        const names = await page
            .locator('[data-agenda-list] li[id^="event-list-"] a')
            .filter({ hasText: /Old gig \d\d/ })
            .allTextContents();
        const numbers = names.map((name) =>
            Number(name.match(/Old gig (\d\d)/)?.[1]),
        );
        const expected = Array.from({ length: count }, (_, i) => count - i);
        expect(numbers).toEqual(expected);
    },
);

Then(
    /^I am at the (start|end) of the agenda$/,
    async ({ page }, end: string) => {
        await expect.poll(() => atEnd(page, end as 'start' | 'end')).toBe(true);
    },
);

// --- The way back to today ---

Then('only the first few past events are loaded', async ({ page }) => {
    await expect(
        page
            .locator('[data-agenda-list] li[id^="event-list-"]')
            .filter({ hasText: /Old gig \d\d/ }),
    ).toHaveCount(3);
});

/** The floating button that comes back to today. */
function todayButton(page: Page) {
    return page.getByRole('button', { name: 'Today', exact: true });
}

/** How opaque the floating Today button is. Hidden, it only fades out, so
 *  the keyboard still reaches it. The fade is on the box around it. */
function todayOpacity(page: Page) {
    return todayButton(page).locator('..');
}

Then('I see the floating Today button', async ({ page }) => {
    await expect(todayButton(page)).toBeVisible();
    await expect(todayOpacity(page)).toHaveCSS('opacity', '1');
});

Then('I do not see the floating Today button', async ({ page }) => {
    await expect(todayOpacity(page)).toHaveCSS('opacity', '0');
});

When('I click the Today mark', async ({ page }) => {
    await page
        .locator('[data-today-mark] button')
        .filter({ visible: true })
        .first()
        .click();
});

When('I click the floating Today button', async ({ page }) => {
    await todayButton(page).click();
});

// The bottom bar of a compact window, or the rail of a wider one.
When('I tap the Agenda tab', async ({ page }) => {
    await page
        .locator('[data-nav]')
        .filter({ visible: true })
        .getByRole('link', { name: /Events$/ })
        .click();
});

When(
    'I follow a link to the event {string}',
    async ({ page, workerServers }, name: string) => {
        const hex = findEventId(workerServers.dbPath, fanfareSlug, name);
        if (!hex) throw new Error(`No event "${name}"`);
        // The app writes its links with the dashed form of the id.
        const id = hex.replace(
            /^(.{8})(.{4})(.{4})(.{4})(.{12})$/,
            '$1-$2-$3-$4-$5',
        );
        await page.goto(`/fanfare/${fanfareSlug}/events/${id}`);
    },
);

When('I follow a link to the past events', async ({ page }) => {
    await page.goto(`/fanfare/${fanfareSlug}/events?filter=past`);
});

// --- The keyboard ---

When('I tab to the {string} button', async ({ page }, name: string) => {
    for (let i = 0; i < 80; i++) {
        await page.keyboard.press('Tab');
        const focused = await page.evaluate(
            () => document.activeElement?.textContent?.trim() ?? '',
        );
        if (focused === name) return;
    }
    throw new Error(`The keyboard never reached "${name}"`);
});

Then('more past events show', async ({ page }) => {
    await expect
        .poll(() =>
            page
                .locator('[data-agenda-list] li[id^="event-list-"]')
                .filter({ hasText: /Old gig \d\d/ })
                .count(),
        )
        .toBeGreaterThan(3);
});

// --- Going back ---

declare module '../fixtures' {
    interface ScenarioState {
        /** The event first on screen, as noted in a scenario. */
        notedEvent?: string;
    }
}

const NOTED = 'I note the first event on screen';

// Twice the same, so that a page of older events arriving cannot move the
// rows after the note.
When('I note the first event on screen', async ({ page, ctx }) => {
    let previous = '';
    await expect
        .poll(async () => {
            const name = firstOnScreen(await agendaShot(page))?.name ?? '';
            const stable = name !== '' && name === previous;
            previous = name;
            return stable;
        })
        .toBe(true);
    ctx.notedEvent = previous;
});

Then('the event I noted lights up', async ({ page, ctx }) => {
    const noted = stored(ctx.notedEvent, NOTED);
    await expect
        .poll(() =>
            page.evaluate((name) => {
                const links = document.querySelectorAll<HTMLAnchorElement>(
                    '[data-agenda-list] li[id^="event-list-"] a',
                );
                return [...links]
                    .find((a) => a.textContent?.trim() === name)
                    ?.closest('li')
                    ?.hasAttribute('data-flash');
            }, noted),
        )
        .toBe(true);
});

When('I open the event I noted', async ({ page, ctx }) => {
    const noted = stored(ctx.notedEvent, NOTED);
    // A click on the row as it is, without scrolling it into view.
    await page.evaluate((name) => {
        const links = document.querySelectorAll<HTMLAnchorElement>(
            '[data-agenda-list] li[id^="event-list-"] a',
        );
        [...links].find((a) => a.textContent?.trim() === name)?.click();
    }, noted);
    await expect(page).toHaveURL(/\/events\/[0-9a-f-]+/);
});

Then('the first event on screen is the one I noted', async ({ page, ctx }) => {
    const noted = stored(ctx.notedEvent, NOTED);
    await expect
        .poll(async () => firstOnScreen(await agendaShot(page))?.name ?? '')
        .toBe(noted);
});

When('I open the first event of the list', async ({ page }) => {
    await page
        .locator('[data-agenda-list] li[id^="event-list-"] a')
        .filter({ visible: true })
        .first()
        .click();
    await expect(page).toHaveURL(/\/events\/[0-9a-f-]+/);
});

// --- The table ---

Then('I see a row for {string}', async ({ page }, name: string) => {
    await expect(
        page
            .getByRole('grid')
            .locator('tr[data-event-row]')
            .filter({ hasText: name }),
    ).toBeVisible();
});

Then(
    'I see a row for each of the {int} past events',
    async ({ page }, count: number) => {
        await expect(
            page
                .getByRole('grid')
                .locator('tr[data-event-row]')
                .filter({ hasText: /Old gig \d\d/ }),
        ).toHaveCount(count);
    },
);

/** The top app bar of the page, the one that names it. */
function topAppBar(page: Page) {
    return page
        .locator('header')
        .filter({ has: page.getByRole('heading', { level: 1 }) })
        .filter({ visible: true });
}

Then(
    'the agenda opens on today with the top app bar flat',
    async ({ page }) => {
        // The past events are above: the page is scrolled from the start.
        await expect
            .poll(() => page.evaluate(() => window.scrollY))
            .toBeGreaterThan(0);
        await expect(topAppBar(page)).not.toHaveClass(/bg-surface-100-900/);
    },
);

Then('the top app bar is lifted', async ({ page }) => {
    await expect(topAppBar(page)).toHaveClass(/bg-surface-100-900/);
});

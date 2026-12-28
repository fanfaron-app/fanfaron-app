import type { Page } from '@playwright/test';
import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';
import { holdRequests, releaseRequests } from '../helpers/held-requests';

const { Given, When, Then, After } = createBdd(test);

// A scenario can end with a write still held back. Let it go before the page
// closes: the test waits for its writes to land, 5 s at most, and a write
// held for good costs all of it.
After(async ({ page }) => {
    releaseRequests(page);
});

// What the page shows while the server has not answered a write yet. Each
// step holds the write back until "the server answers".

/** A musician's own answer for an event. */
const OWN_ANSWER = /\/events\/[^/]+\/attendance$/;

/** The board's answer for one musician. */
const BOARD_ANSWER = /\/events\/[^/]+\/attendance\/[^/]+$/;

Given('the server holds back answers', async ({ page }) => {
    await holdRequests(page, OWN_ANSWER, 'PUT');
});

Given('the server refuses answers', async ({ page }) => {
    await holdRequests(page, OWN_ANSWER, 'PUT', { refuse: true });
    releaseRequests(page);
});

// The answer itself is refused, while the instrument picked right after it
// reaches the server.
/** Refuse the answers to `url` that do not set an instrument for the event. */
async function refuseAnswersWithoutInstrument(page: Page, url: RegExp) {
    await page.route(url, async (route) => {
        const body = route.request().postDataJSON() as {
            alternate_instrument_id?: string | null;
        } | null;
        if (
            route.request().method() === 'PUT' &&
            !body?.alternate_instrument_id
        ) {
            await route.fulfill({ status: 500, json: {} });
        } else {
            await route.fallback();
        }
    });
}

Given(
    "the server refuses the board's answers that keep the usual instrument",
    async ({ page }) => {
        await refuseAnswersWithoutInstrument(page, BOARD_ANSWER);
    },
);

Given(
    'the server refuses answers that keep the usual instrument',
    async ({ page }) => {
        await refuseAnswersWithoutInstrument(page, OWN_ANSWER);
    },
);

Given("the server holds back the board's answers", async ({ page }) => {
    await holdRequests(page, BOARD_ANSWER, 'PUT');
});

Given("the server refuses the board's answers", async ({ page }) => {
    await holdRequests(page, BOARD_ANSWER, 'PUT', { refuse: true });
    releaseRequests(page);
});

Given('the server holds back new events of a group', async ({ page }) => {
    await holdRequests(page, /\/event-groups\/[^/]+\/events$/, 'POST');
});

Given('the server holds back logouts', async ({ page }) => {
    await holdRequests(page, /\/api\/auth\/logout$/, 'POST');
});

Given('the server holds back avatar removals', async ({ page }) => {
    await holdRequests(page, /\/api\/auth\/profile\/avatar$/, 'DELETE');
});

Given(
    'the server holds back closing the getting started card',
    async ({ page }) => {
        await holdRequests(page, /\/getting-started\/close$/, 'POST');
    },
);

Given(
    'the server refuses to close the getting started card',
    async ({ page }) => {
        await holdRequests(page, /\/getting-started\/close$/, 'POST', {
            refuse: true,
        });
    },
);

Given('the server holds back recordings', async ({ page }) => {
    await holdRequests(page, /\.mp3(\?|$)/, 'GET');
});

// Not "I do not see the heading": it waits for the network to settle, and a
// write held back keeps it busy.
Then(
    'the getting started card is gone while the server has not answered',
    async ({ page }) => {
        await expect(
            page.getByRole('region', { name: 'Get started' }),
        ).toHaveCount(0);
    },
);

Given('the server holds back the event lists', async ({ page }) => {
    // The list shows first: holding its first load would leave nothing to keep.
    await expect(page.locator('li[id^="event-list-"]').first()).toBeVisible();
    await holdRequests(page, /\/api\/fanfare\/[^/]+\/events\?/, 'GET');
});

// Once loaded: no progress bar left, and the rows are the filtered ones.
Then(
    'the list shows {string} and not {string}',
    async ({ page }, shown: string, hidden: string) => {
        // Not by role: the filters sheet hides the page from the tree.
        await expect(page.locator('[role="progressbar"]')).toHaveCount(0);
        const rows = page.locator('li[id^="event-list-"]');
        await expect(rows.filter({ hasText: shown })).toBeVisible();
        await expect(rows.filter({ hasText: hidden })).toHaveCount(0);
    },
);

Then(
    'the list shows {string} and not {string} while the server has not answered',
    async ({ page }, shown: string, hidden: string) => {
        const rows = page.locator('li[id^="event-list-"]');
        await expect(rows.filter({ hasText: shown })).toBeVisible();
        await expect(rows.filter({ hasText: hidden })).toHaveCount(0);
        // Not by role: the filters sheet hides the page from the tree.
        await expect(page.locator('[role="progressbar"]')).toBeVisible();
    },
);

When('the server answers', async ({ page }) => {
    releaseRequests(page);
});

Then(
    'my answer is {string} while the server has not answered',
    async ({ page }, answer: string) => {
        await expect(
            page
                .getByRole('radio', { name: answer, exact: true })
                .filter({ visible: true }),
        ).toHaveAttribute('aria-checked', 'true');
    },
);

/**
 * Check `settled` until it holds, moving the page's clock on between tries.
 *
 * A refused answer is sent again a few times, a second or more apart, before
 * the page gives up. The page runs on the test's clock, so the retries come at
 * once instead of in real time.
 */
async function afterTheRetries(
    page: Page,
    settled: () => Promise<void>,
): Promise<void> {
    await expect(async () => {
        await page.clock.fastForward(2_000);
        await settled();
    }).toPass({ timeout: 20_000 });
}

Then('my answer goes back to none', async ({ page }) => {
    await afterTheRetries(page, () =>
        expect(
            page
                .getByRole('radiogroup', { name: 'My participation' })
                .filter({ visible: true })
                .getByRole('radio', { checked: true }),
        ).toHaveCount(0, { timeout: 500 }),
    );
});

Then(
    "{string}'s answer goes back to {string}",
    async ({ page }, musician: string, status: string) => {
        await afterTheRetries(page, () =>
            expect(
                page
                    .getByRole('button', {
                        name: new RegExp(`^${musician}'s answer:`),
                    })
                    .filter({ visible: true }),
            ).toHaveAttribute('data-status', status, { timeout: 500 }),
        );
    },
);

Then('my answer goes back to {string}', async ({ page }, answer: string) => {
    await afterTheRetries(page, () =>
        expect(
            page
                .getByRole('radio', { name: answer, exact: true })
                .filter({ visible: true }),
        ).toHaveAttribute('aria-checked', 'true', { timeout: 500 }),
    );
});

Then(
    'the {string} button waits for the server',
    async ({ page }, name: string) => {
        await expect(
            page
                .getByRole('button', { name, exact: true })
                .filter({ visible: true }),
        ).toHaveAttribute('aria-busy', 'true');
    },
);

Then(
    'the {string} button no longer waits for the server',
    async ({ page }, name: string) => {
        await expect(
            page
                .getByRole('button', { name, exact: true })
                .filter({ visible: true }),
        ).not.toHaveAttribute('aria-busy', 'true');
    },
);

/** A row of the open sheet that picks the events of a group. */
function eventRow(page: Page, name: string) {
    return page
        .getByRole('dialog', { name: 'Add events' })
        .getByRole('button')
        .filter({ has: page.getByText(name, { exact: true }) });
}

When(
    'I tick {string} in the sheet of events',
    async ({ page }, name: string) => {
        await eventRow(page, name).click();
    },
);

Then(
    'the event {string} waits for the server in the sheet',
    async ({ page }, name: string) => {
        const row = eventRow(page, name);
        await expect(row).toHaveAttribute('aria-busy', 'true');
        await expect(row).toHaveAttribute('aria-pressed', 'false');
    },
);

Then(
    'the event {string} is ticked in the sheet',
    async ({ page }, name: string) => {
        const row = eventRow(page, name);
        await expect(row).toHaveAttribute('aria-pressed', 'true');
        await expect(row).not.toHaveAttribute('aria-busy', 'true');
    },
);

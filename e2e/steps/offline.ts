import type { Locator, Page, Route } from '@playwright/test';
import { createBdd } from 'playwright-bdd';
import { expect, stored, test } from '../fixtures';
import { createEvent, getFanfareSlug } from '../helpers/db';
import {
    heldCount,
    holdRequests,
    releaseRequests,
} from '../helpers/held-requests';

const { Given, When, Then, After } = createBdd(test);

const fanfareSlug = getFanfareSlug();

// The probe's highest ceiling and its path, in the app's `reachability.ts`.
const PROBE_MAX_DELAY_MS = 30_000;
const PROBE_PATH = '/api/config';

/** A header action, an answer chip: whatever carries this accessible name and is
 *  on screen. Master-detail renders a header per pane, so the visible one wins. */
function action(page: Page, label: string): Locator {
    // Named by an aria-label, by its own text (the answers of the event page
    // are radios), or by the start of a longer name (a musician's answer
    // button says the answer after the musician).
    const pattern = new RegExp(
        `^${label.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}`,
    );
    return page
        .locator(`[aria-label="${label}"]`)
        .or(page.getByRole('radio', { name: label, exact: true }))
        .or(page.getByRole('button', { name: pattern }))
        .filter({ visible: true })
        .first();
}

When('I go offline', async ({ page }) => {
    await page.context().setOffline(true);
    // Playwright's setOffline fails requests but doesn't fire the DOM event a
    // real browser dispatches on connectivity loss; simulate it.
    await page.evaluate(() => window.dispatchEvent(new Event('offline')));
});

When('I go back online', async ({ page }) => {
    await page.context().setOffline(false);
    await page.evaluate(() => window.dispatchEvent(new Event('online')));
});

// Waits until the app has reloaded the page: a check made earlier would pass
// before the reload could undo anything on screen.
When('the network drops and comes back', async ({ page }) => {
    await page.context().setOffline(true);
    await page.evaluate(() => window.dispatchEvent(new Event('offline')));
    const reloaded = page.waitForResponse(
        (r) => new URL(r.url()).pathname === `/api/fanfare/${fanfareSlug}`,
    );
    await page.context().setOffline(false);
    await page.evaluate(() => window.dispatchEvent(new Event('online')));
    await reloaded;
    // The loads that follow are served from the cache, without a request.
    await page.waitForLoadState('networkidle');
});

Given('the browser reports no network when it starts', async ({ page }) => {
    // Not `setOffline`: the point is a browser that *claims* to be offline while
    // requests actually work, which is what `navigator.onLine` does when it lags
    // behind the interface. The app reads it once at startup, and no `online`
    // event ever follows a drop that never happened.
    await page.addInitScript(() => {
        Object.defineProperty(navigator, 'onLine', {
            configurable: true,
            get: () => false,
        });
    });
});

Given('the server errors on the announcements list', async ({ page }) => {
    // Answered, not aborted: the app has to see the server reply, so that the
    // store knows the link works and the browser's own lie is the only thing
    // left that could make the screen talk about the network.
    await page.route(/\/announcements\?/, (route) =>
        route.fulfill({ status: 500, body: '' }),
    );
});

Given('the announcements list cannot reach the server', async ({ page }) => {
    // Aborted, which a fetch reports the way a lost link does — the one case
    // where naming the network is right.
    await page.route(/\/announcements\?/, (route) => route.abort());
    // The reachability probe asks /api/config whether the server answers.
    // If it finds the server, the screen stops blaming the network. The app
    // reads its settings there once, at startup: that request goes through.
    // Every later one is the probe, and it fails.
    let started = false;
    await page.route(/\/api\/config$/, (route) => {
        if (started) return route.abort();
        started = true;
        return route.continue();
    });
});

Then('the failure does not blame the network', async ({ page }) => {
    await expect(page.getByText('Something went wrong')).toBeVisible();
    await expect(
        page.getByText("This content isn't available offline."),
    ).toHaveCount(0);
});

Then('the failure blames the network', async ({ page }) => {
    await expect(
        page.getByText("This content isn't available offline."),
    ).toBeVisible();
});

Given('the app is kept on this device', async ({ page }) => {
    // `ready` resolves only once a worker is *active*, which cannot happen
    // before its install event — and so its precaching — has finished. Waiting
    // on `navigator.serviceWorker.controller` instead would wait for ever: a
    // first-ever worker does not claim the page that installed it, and the next
    // launch is the one it serves. Which is the launch this scenario is about.
    await page.evaluate(() =>
        navigator.serviceWorker.ready.then(() => undefined),
    );
});

/** Wait until the device holds a saved copy of a query of this kind whose data
 *  mentions `text`. The app saves a query a moment after it shows it, so a
 *  launch right after the page appears can find nothing on the device. */
async function waitForSavedCopy(
    page: Page,
    kind: 'event' | 'events',
    text: string,
): Promise<void> {
    const saved = () =>
        page.evaluate(
            async ({ kind, text }) => {
                // Opening a database that does not exist would create it empty,
                // and the app would then skip creating its stores.
                const names = await indexedDB.databases();
                if (!names.some((d) => d.name === 'fanfaron-offline'))
                    return false;
                const db = await new Promise<IDBDatabase>((resolve, reject) => {
                    const request = indexedDB.open('fanfaron-offline');
                    request.onsuccess = () => resolve(request.result);
                    request.onerror = () => reject(request.error);
                });
                try {
                    if (!db.objectStoreNames.contains('queries')) return false;
                    const copies = await new Promise<
                        { queryKey?: unknown[]; state?: { data?: unknown } }[]
                    >((resolve, reject) => {
                        const request = db
                            .transaction('queries')
                            .objectStore('queries')
                            .getAll();
                        request.onsuccess = () => resolve(request.result);
                        request.onerror = () => reject(request.error);
                    });
                    return copies.some(
                        (copy) =>
                            copy.queryKey?.[0] === kind &&
                            JSON.stringify(copy.state?.data ?? null).includes(
                                JSON.stringify(text),
                            ),
                    );
                } finally {
                    db.close();
                }
            },
            { kind, text },
        );
    await expect.poll(saved, { intervals: [100] }).toBe(true);
}

Given(
    'the event {string} is saved on this device',
    async ({ page }, name: string) => {
        await waitForSavedCopy(page, 'event', name);
    },
);

Given(
    'the event list with {string} is saved on this device',
    async ({ page }, name: string) => {
        await waitForSavedCopy(page, 'events', name);
    },
);

When('I launch the app again', async ({ page }) => {
    await page.reload();
});

Then('the app is running', async ({ page }) => {
    // The page it was launched on, chrome and all. Without a worker to answer
    // the navigation this launch reaches the browser's ERR_INTERNET_DISCONNECTED
    // page, where none of this exists.
    //
    // Deliberately not the app's offline notice, which is what it renders when a
    // load comes up empty: that was the outcome here until two separate bugs
    // were fixed — the route's own code was not on the device, and the cache was
    // read before the session naming it was restored — and asserting it would
    // have frozen both into the suite as the expected behaviour.
    await expect(
        page.getByRole('navigation', { name: 'Navigation' }),
    ).toBeVisible();
    await expect(
        page.getByRole('heading', { name: 'Sheet music' }),
    ).toBeVisible();
});

/** The API requests each page sent into a stalled network. */
const stalled = new WeakMap<Page, Route[]>();

/** The pages whose scenario has ended: their requests fail at once. */
const ended = new WeakSet<Page>();

When('the network stalls', async ({ page }) => {
    // The requests leave and nothing comes back, with no error: what a phone
    // does on its way out of coverage. They hang until the scenario ends.
    const hung: Route[] = [];
    stalled.set(page, hung);
    await page.route('**/api/**', async (route) => {
        if (ended.has(page)) await route.abort();
        else hung.push(route);
    });
});

// The test waits for its requests to be answered, 5 s at most. Those of a
// stalled network never reach the server: fail them rather than wait. The
// page sends more as the first ones fail, and those fail at once.
After(async ({ page }) => {
    ended.add(page);
    const hung = stalled.get(page) ?? [];
    await Promise.all(hung.map((route) => route.abort().catch(() => {})));
});

// The proof that the stall took effect: without it, a server that answers
// would show the list too.
Then('the app is still waiting for the server', async ({ page }) => {
    expect(stalled.get(page)?.length ?? 0).toBeGreaterThan(0);
});

Then('I see the text {string} at once', async ({ page }, text: string) => {
    // Well before the 15 s a request with no answer waits before giving up
    // (DEADLINE_DEFAULT in frontend/src/lib/api.ts).
    await expect(
        page.getByText(text).filter({ visible: true }).first(),
    ).toBeVisible({ timeout: 5_000 });
});

Given('the server stops answering', async ({ page }) => {
    // Every API call fails while the browser still reports a network: the case
    // no OS event ever announces, a server down or a link that drops packets.
    // A scenario that waits for the probe keeps the app on the device first:
    // once the service worker is ready, push registration sends a request,
    // and sent during the outage it would end it before the probe has to.
    await page.route('**/api/**', (route) => route.abort());
});

Given('the server is down', async ({ page }) => {
    // The proxy answers, with its own error page: what nginx sends while the
    // server restarts for a deployment.
    await page.route('**/api/**', (route) =>
        route.fulfill({
            status: 502,
            contentType: 'text/html',
            body: '<html><body><h1>502 Bad Gateway</h1></body></html>',
        }),
    );
});

Given('the server refuses the announcements list for now', async ({ page }) => {
    // The same status as a proxy whose server is down, but in JSON: the server
    // itself answered.
    await page.route(/\/announcements\?/, (route) =>
        route.fulfill({ status: 503, json: { detail: 'Try again later' } }),
    );
});

/** Whether the reachability probe has gone out since the server came back,
 *  for each page. */
const probed = new WeakMap<Page, { sent: boolean }>();

/**
 * Move the page's clock on until the reachability probe goes out, then check
 * `settled`.
 *
 * The probe waits a random delay below a ceiling of up to 30 s. The page runs
 * on the test's clock, so the probe comes at once instead of in real time. The
 * clock moves no further once it has gone out: that would also fire the 15 s
 * deadline of the requests the app then sends, and abort them.
 */
async function afterTheProbe(
    page: Page,
    settled: () => Promise<void>,
): Promise<void> {
    const probe = stored(probed.get(page), 'the server answers again');
    await expect(async () => {
        if (!probe.sent) await page.clock.fastForward(PROBE_MAX_DELAY_MS);
        expect(probe.sent).toBe(true);
    }).toPass({ timeout: 5_000 });
    await settled();
}

When('the server answers again', async ({ page }) => {
    await page.unroute('**/api/**');
    // Watched from here: a probe sent during the outage failed, and the app
    // plans another one.
    const probe = { sent: false };
    probed.set(page, probe);
    page.on('request', (request) => {
        if (new URL(request.url()).pathname === PROBE_PATH) probe.sent = true;
    });
});

Then(
    'the {string} button comes back without leaving the page',
    async ({ page }, name: string) => {
        // Nothing on the page sends a request by itself, so only the
        // reachability probe can notice the server is back.
        const url = page.url();
        await afterTheProbe(page, () =>
            expect(page.getByRole('button', { name })).toBeEnabled({
                timeout: 10_000,
            }),
        );
        expect(page.url()).toBe(url);
    },
);

Given(
    'the band adds the event {string} meanwhile',
    async ({ workerServers }, name: string) => {
        createEvent(
            workerServers.dbPath,
            fanfareSlug,
            name,
            '2027-09-01T20:00:00Z',
        );
    },
);

When('I go to {string} in the navigation', async ({ page }, label: string) => {
    // Inside the app, not a reload: a reload with no server cannot start the
    // app at all, while a navigation draws the page from the offline cache.
    await page
        .getByRole('navigation', { name: 'Navigation' })
        .filter({ visible: true })
        .first()
        .getByRole('link', { name: label })
        .click();
});

Then(
    'the text {string} appears without leaving the page',
    async ({ page }, text: string) => {
        // As for the button above: only the probe notices the server, and
        // the reload it starts follows.
        const url = page.url();
        await afterTheProbe(page, () =>
            expect(page.getByText(text).first()).toBeVisible({
                timeout: 10_000,
            }),
        );
        expect(page.url()).toBe(url);
    },
);

Then('the {string} action is available', async ({ page }, label: string) => {
    await expect(action(page, label)).not.toHaveAttribute(
        'aria-disabled',
        'true',
    );
});

Then('the {string} action is turned off', async ({ page }, label: string) => {
    await expect(action(page, label)).toHaveAttribute('aria-disabled', 'true');
});

When('I tap the {string} action', async ({ page }, label: string) => {
    // force, because the point of the step is to tap something Playwright
    // considers disabled: `aria-disabled` fails its actionability check, while a
    // real browser still delivers the click — which is the whole reason the
    // control carries that attribute rather than `disabled`.
    await action(page, label).click({ force: true });
});

Then('I am told the action needs a connection', async ({ page }) => {
    await expect(
        page.getByText("You're offline — this action isn't available."),
    ).toBeVisible();
});

Then("I can read the piece's parts", async ({ page }) => {
    // The reader entry point only renders once the piece's parts are known, so
    // it standing there means the metadata this scenario is about to read
    // offline has landed.
    await expect(
        page.getByRole('button', { name: 'Play', exact: true }).first(),
    ).toBeVisible();
});

Given('I navigate to the offline settings page', async ({ page }) => {
    await page.goto(`/fanfare/${fanfareSlug}/settings/offline`);
});

/** The instrument's box, whose name says "My instrument" for the member's own desk. */
function instrumentBox(page: Page, instrument: string): Locator {
    return page.getByRole('checkbox', { name: instrument });
}

Given('parts download slowly', async ({ page }) => {
    // The seeded library holds a single piece, so a sync is over long before a
    // second instrument can be ticked. Hold the part downloads back: the sync
    // runs until they are let go, once the next instrument is ticked.
    // Sheet music is private: served under /private-uploads/.
    await holdRequests(page, /\/private-uploads\/piece-[^/]*\.pdf/, 'GET');
});

Given('the library cannot sync again', async ({ page }) => {
    // The sheet music layout reconciles on mount, which would download whatever
    // the queue dropped and hide the very bug this checks for. Refused by the
    // server rather than aborted: an aborted request reads as a connection
    // loss, and the recovery that follows invalidates every load
    // mid-navigation. Not a 503 with no body either, which reads as a proxy
    // whose server is down: the same loss.
    await page.route(/\/pieces\/manifest/, (route) =>
        route.fulfill({ status: 500, body: '' }),
    );
});

When(
    'I start keeping the {string} parts offline',
    async ({ page }, instrument: string) => {
        const box = instrumentBox(page, instrument);
        await box.click();
        await expect(box).toBeChecked();
        // Deliberately does not wait for the sync to settle: what comes next has
        // to happen while it runs.
        await expect(page.getByText(/Downloading/)).toBeVisible();
    },
);

Then(
    'the {string} parts can be picked right away',
    async ({ page }, instrument: string) => {
        // The downloads are held, so the sync is still running: the box is
        // live while it runs, not once it is over.
        await expect.poll(() => heldCount(page)).toBeGreaterThan(0);
        await expect(page.getByText(/Downloading/)).toBeVisible();
        await expect(instrumentBox(page, instrument)).toBeEnabled();
        await expect(page.getByText(/Downloading/)).toBeVisible();
    },
);

When(
    'I keep the {string} parts offline',
    async ({ page }, instrument: string) => {
        const box = instrumentBox(page, instrument);
        await box.click();
        await expect(box).toBeChecked();
        // Downloads held back by "parts download slowly" go now: the box is
        // ticked while the earlier sync still runs.
        releaseRequests(page);
        // Ticked boxes stay disabled for the whole sync (download + metadata warming) and
        // come back enabled once it settles — which is what the steps that follow
        // depend on. Given a generous window rather than the default: four
        // workers share the machine.
        await expect(box).toBeEnabled({ timeout: 20000 });
    },
);

When('I also keep archived pieces offline', async ({ page }) => {
    const field = page.locator('label', {
        hasText: 'Also keep archived pieces',
    });
    await field.getByText('Also keep archived pieces', { exact: true }).click();
    const input = field.locator('input[type="checkbox"]');
    await expect(input).toBeChecked();
    // Frozen for the whole sync, like a ticked instrument: enabled again once the
    // archived pieces' parts have come down.
    await expect(input).toBeEnabled({ timeout: 20000 });
});

/** How many parts the device holds: the PDFs in the app's offline store. */
function keptParts(page: Page): Promise<number> {
    return page.evaluate(
        () =>
            new Promise<number>((resolve, reject) => {
                const open = indexedDB.open('fanfaron-offline');
                open.onerror = () => reject(open.error);
                open.onsuccess = () => {
                    const db = open.result;
                    const request = db
                        .transaction('blobs')
                        .objectStore('blobs')
                        .getAll();
                    request.onerror = () => {
                        db.close();
                        reject(request.error);
                    };
                    request.onsuccess = () => {
                        db.close();
                        resolve(
                            (request.result as Blob[]).filter(
                                (blob) => blob.type === 'application/pdf',
                            ).length,
                        );
                    };
                };
            }),
    );
}

When(
    'I stop keeping the {string} parts offline',
    async ({ page }, instrument: string) => {
        // The device holds the parts first, or clearing it proves nothing.
        await expect.poll(() => keptParts(page)).toBeGreaterThan(0);
        const box = instrumentBox(page, instrument);
        await box.click();
        await expect(box).not.toBeChecked();
    },
);

Then(
    'the {string} parts are kept offline',
    async ({ page }, instrument: string) => {
        await expect(instrumentBox(page, instrument)).toBeChecked();
        await expect(page.getByText('Saved on this device')).toBeVisible();
    },
);

// The boxes say what the reader asked for; the store says what the device
// holds. Unticking them all clears it.
Then('nothing is kept offline', async ({ page }) => {
    await expect(page.getByRole('checkbox', { checked: true })).toHaveCount(0);
    await expect(page.getByText('Saved on this device')).toHaveCount(0);
    await expect.poll(() => keptParts(page)).toBe(0);
});

// Read inside the reader, the only place that tells a part on the device from
// one that was left behind. The reader being up on a desk is the positive half,
// so an absent dialog cannot pass this by default; the two negatives name the
// two ways a part fails to come up.
//
// Deliberately not "a page is drawn": rendering also needs pdf.js's worker,
// which on the web is an ordinary asset off the HTTP cache rather than
// something the offline library keeps — asserting on it would test the
// browser's cache, not the download this scenario is about. The packaged app
// serves it from its own bundle, and that is where offline reading is validated.
Then('the part is available offline', async ({ page }) => {
    const dialog = page.locator('dialog[open]');
    // The toolbar's file action is the positive half: it renders only when a
    // part is actually showing for the picked desk, and it lives in the chrome
    // rather than in a sheet, so the pre-rendered neighbours cannot answer for
    // it — a text probe can, they are only `inert` and `aria-hidden`, which
    // getByText does not filter on.
    await expect(
        dialog.getByRole('button', { name: 'Download' }),
    ).toBeVisible();
    await expect(
        dialog.getByText("This content isn't available offline."),
    ).toHaveCount(0);
});

Then('the part is not available offline', async ({ page }) => {
    await expect(
        page
            .locator('dialog[open]')
            .getByText("This content isn't available offline."),
    ).toBeVisible();
});

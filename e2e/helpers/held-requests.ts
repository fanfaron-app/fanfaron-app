import type { Page } from '@playwright/test';

/** The requests held back on each page, waiting to be let go. */
const held = new WeakMap<Page, (() => void)[]>();

/** The pages whose requests are let go: those that come later pass at once. */
const released = new WeakSet<Page>();

/**
 * Hold back the requests that match until `releaseRequests` is called, so a
 * test can check what the page shows while it waits. With `refuse`, they are
 * then answered with a server error instead of reaching the server.
 */
export async function holdRequests(
    page: Page,
    url: RegExp,
    method: string,
    { refuse = false }: { refuse?: boolean } = {},
): Promise<void> {
    await page.route(url, async (route) => {
        if (route.request().method() !== method) {
            await route.fallback();
            return;
        }
        if (!released.has(page)) {
            await new Promise<void>((resolve) => {
                const waiting = held.get(page) ?? [];
                waiting.push(resolve);
                held.set(page, waiting);
            });
        }
        if (refuse) await route.fulfill({ status: 500, json: {} });
        else await route.continue();
    });
}

/** How many requests the page holds back right now. */
export function heldCount(page: Page): number {
    return held.get(page)?.length ?? 0;
}

/** Let the held requests go, and every later one at once. */
export function releaseRequests(page: Page): void {
    released.add(page);
    for (const resolve of held.get(page) ?? []) resolve();
    held.delete(page);
}

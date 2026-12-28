import { expect, type Locator, type Page } from '@playwright/test';

/**
 * Keep only what the reader can see: leave out the swipe previews.
 *
 * The neighbouring items of a detail are mounted beside it, off screen, in a
 * `.swipe-panel`. Playwright counts an off-screen box as visible, so a text
 * probe can match a neighbour. Not every `aria-hidden` subtree: an open sheet
 * hides the page under it from the tree, and that page is still on screen.
 */
export function onScreen(page: Page, locator: Locator): Locator {
    return locator
        .and(page.locator(':not(.swipe-panel, .swipe-panel *)'))
        .filter({ visible: true });
}

/**
 * Click the link of the row that holds `name`, then wait for its page.
 *
 * The URL alone does not prove the item opened: when another item is open,
 * the address already matches any item's pattern, and the router keeps the
 * old page until the new one has loaded. So wait for the row's own address,
 * then for the item's title in the app bar.
 */
export async function openFromList(
    page: Page,
    links: Locator,
    name: string,
): Promise<void> {
    const link = links.filter({ hasText: name }).first();
    const href = await link.getAttribute('href');
    if (!href) throw new Error(`The row of "${name}" has no link`);
    const target = new URL(href, page.url()).pathname;
    await link.click();
    await page.waitForURL((url) => url.pathname === target);
    await expect(page.getByRole('heading', { level: 1, name })).toBeVisible();
}

/**
 * The first row of the activity feed, or the line that says it is empty.
 * Either one shows that the feed has loaded.
 *
 * The feed's list is the one that sets its role: Safari drops the list role
 * of a list without bullets.
 */
export function feedLoaded(page: Page): Locator {
    return page
        .locator('ul[role="list"] > li')
        .or(page.getByText('Nothing has happened yet.'))
        .first();
}

import type { Locator, Page } from '@playwright/test';

/**
 * Swipe a finger across an area, as on a phone, from one side to the other.
 *
 * The touch events go to the element under the middle of the area's visible
 * part, as they would under a real finger, and bubble up from there. The
 * finger travels along that middle line, across most of the area's width.
 */
export async function swipeAcross(
    page: Page,
    area: Locator,
    direction: 'left' | 'right',
): Promise<void> {
    const box = await area.boundingBox();
    if (!box) throw new Error('The area to swipe is not on screen');
    const height = page.viewportSize()?.height ?? box.y + box.height;
    const top = Math.max(box.y, 0);
    const bottom = Math.min(box.y + box.height, height);
    const y = Math.round((top + bottom) / 2);
    const [from, to] = direction === 'left' ? [0.9, 0.1] : [0.1, 0.9];
    const xs = [from, (from + to) / 2, to].map((share) =>
        Math.round(box.x + box.width * share),
    );
    const middle = Math.round(box.x + box.width / 2);
    await page.evaluate(
        ({ xs, y, middle }) => {
            const target =
                document.elementFromPoint(middle, y) ?? document.body;
            const fire = (type: string, x: number) => {
                const touch = new Touch({
                    identifier: 1,
                    target,
                    clientX: x,
                    clientY: y,
                });
                const touches = type === 'touchend' ? [] : [touch];
                target.dispatchEvent(
                    new TouchEvent(type, {
                        bubbles: true,
                        cancelable: true,
                        touches,
                        targetTouches: touches,
                        changedTouches: [touch],
                    }),
                );
            };
            fire('touchstart', xs[0]);
            fire('touchmove', xs[1]);
            fire('touchmove', xs[2]);
            fire('touchend', xs[2]);
        },
        { xs, y, middle },
    );
}

/** Tap twice in quick succession in the middle of `area`, with one finger. */
export async function doubleTap(page: Page, area: Locator): Promise<void> {
    const box = await area.boundingBox();
    if (!box) throw new Error('The area to tap is not on screen');
    const height = page.viewportSize()?.height ?? box.y + box.height;
    const x = Math.round(box.x + box.width / 2);
    const y = Math.round(
        (Math.max(box.y, 0) + Math.min(box.y + box.height, height)) / 2,
    );
    await page.evaluate(
        async ({ x, y }) => {
            const target = document.elementFromPoint(x, y) ?? document.body;
            const fire = (type: string) => {
                const touch = new Touch({
                    identifier: 1,
                    target,
                    clientX: x,
                    clientY: y,
                });
                const touches = type === 'touchend' ? [] : [touch];
                target.dispatchEvent(
                    new TouchEvent(type, {
                        bubbles: true,
                        cancelable: true,
                        touches,
                        targetTouches: touches,
                        changedTouches: [touch],
                    }),
                );
            };
            fire('touchstart');
            fire('touchend');
            await new Promise((resolve) => setTimeout(resolve, 80));
            fire('touchstart');
            fire('touchend');
        },
        { x, y },
    );
}

import type { Action } from 'svelte/action';

/** Keep the height of the bottom navigation bar on the root, so what sticks
 *  to the bottom of the page sits right above it. Both are zero while the bar
 *  is hidden, from 600px wide.
 *  - `--nav-bar-height`: the height the bar shows. It follows the bottom
 *    inset, which Chrome on Android changes while the page scrolls.
 *  - `--nav-bar-room`: the same with the largest bottom inset. It does not
 *    change while the page scrolls, so spacers use it.
 *  The bar's bottom padding is the largest inset, and the bar is pulled down
 *  by the difference (see `--sai-bottom-max` in app.css). */
export const navBarHeight: Action<HTMLElement> = (node) => {
    const root = document.documentElement.style;
    const measure = () => {
        const height = node.getBoundingClientRect().height;
        if (height === 0) {
            root.setProperty('--nav-bar-height', '0px');
            root.setProperty('--nav-bar-room', '0px');
            return;
        }
        // The bar without its bottom padding, unrounded: the height is often
        // a fraction of a pixel.
        const bar =
            height - Number.parseFloat(getComputedStyle(node).paddingBottom);
        root.setProperty(
            '--nav-bar-height',
            `calc(${bar}px + var(--sai-bottom))`,
        );
        root.setProperty(
            '--nav-bar-room',
            `calc(${bar}px + var(--sai-bottom-max))`,
        );
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(node);
    return {
        destroy() {
            observer.disconnect();
            root.removeProperty('--nav-bar-height');
            root.removeProperty('--nav-bar-room');
        },
    };
};

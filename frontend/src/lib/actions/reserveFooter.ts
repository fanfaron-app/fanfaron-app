import type { Action } from 'svelte/action';

// Full-height screens (`.onboarding-screen`, the list-detail shell) leave
// room for the footer under them through this variable.
const VARIABLE = '--account-footer-height';

/** Fired on the window when the room kept for the footer changes, so what
 *  measured the space left on screen measures it again. */
export const FOOTER_RESIZE = 'footer-resize';

/** Keep the footer's height in a CSS variable, for the screens above it.
 *  When one footer takes over from another, the old one leaves the value of
 *  the new one in place. */
export const reserveFooter: Action<HTMLElement> = (node) => {
    const root = document.documentElement.style;
    let mine = '';
    const reserve = () => {
        const height = `${node.offsetHeight}px`;
        if (height === mine) return;
        mine = height;
        root.setProperty(VARIABLE, mine);
        window.dispatchEvent(new Event(FOOTER_RESIZE));
    };
    // At once, before the page measures the space it has: waiting for the
    // observer let an empty state fill the room the footer then took.
    reserve();
    const observer = new ResizeObserver(reserve);
    observer.observe(node);
    return {
        destroy() {
            observer.disconnect();
            if (root.getPropertyValue(VARIABLE) === mine) {
                root.removeProperty(VARIABLE);
                window.dispatchEvent(new Event(FOOTER_RESIZE));
            }
        },
    };
};

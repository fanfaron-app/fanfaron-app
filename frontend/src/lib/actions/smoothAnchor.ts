import type { Action } from 'svelte/action';

/** Scroll gently to the section an in-page link points to, rather than jump:
 *  the reader sees the page move and knows they are still on it. At once when
 *  the system asks for less motion. The address keeps no hash, so going back
 *  leaves the page instead of scrolling it again. */
export const smoothAnchor: Action<HTMLAnchorElement> = (node) => {
    const scroll = (event: MouseEvent) => {
        const id = node.hash.slice(1);
        const target = id ? document.getElementById(id) : null;
        if (!target) return;

        event.preventDefault();
        const reduce = window.matchMedia(
            '(prefers-reduced-motion: reduce)',
        ).matches;
        target.scrollIntoView({
            behavior: reduce ? 'auto' : 'smooth',
            block: 'start',
        });
    };
    node.addEventListener('click', scroll);
    return {
        destroy() {
            node.removeEventListener('click', scroll);
        },
    };
};

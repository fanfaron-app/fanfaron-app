import type { Action } from 'svelte/action';

/**
 * Move the node to document.body so it escapes any ancestor `transform`.
 * A `position: fixed` element is anchored to the nearest transformed ancestor
 * rather than the viewport, so a FAB rendered inside the swipe track would
 * slide and re-anchor to the content while a swipe animates its transform.
 * Rendering it at the body keeps it viewport-fixed. The app is a client-only
 * SPA, so `document` is always available here.
 */
export const portal: Action<HTMLElement> = (node) => {
    document.body.appendChild(node);
    return {
        destroy() {
            node.parentNode?.removeChild(node);
        },
    };
};

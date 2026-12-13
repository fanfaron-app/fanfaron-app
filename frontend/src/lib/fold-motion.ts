// How a block folds and unfolds: its height moves, and what follows it moves
// along, so the eye sees where the content went. MD3 expand and collapse:
// decelerate in, accelerate out, short. Nothing moves when the device asks for
// reduced motion.

import { prefersReducedMotion } from 'svelte/motion';

/** How long a fold or an unfold takes, in milliseconds. */
export const FOLD_MS = 200;
/** MD3 emphasized decelerate, for what opens. */
const UNFOLD_EASING = 'cubic-bezier(0.05, 0.7, 0.1, 1)';
/** MD3 emphasized accelerate, for what closes. */
const FOLD_EASING = 'cubic-bezier(0.3, 0, 0.8, 0.15)';

/** How long a fold takes on this device: none with reduced motion. */
export function foldDuration(): number {
    return prefersReducedMotion.current ? 0 : FOLD_MS;
}

/** Move an element's height from `from` to the height it has now, once its
 *  content changed. Its overflow hides while it moves, and a max-height that
 *  folds it waits for the end. */
export function animateHeight(element: HTMLElement, from: number): void {
    const to = element.offsetHeight;
    const duration = foldDuration();
    if (duration === 0 || from === to) return;
    element.animate(
        [
            { height: `${from}px`, maxHeight: 'none', overflow: 'hidden' },
            { height: `${to}px`, maxHeight: 'none', overflow: 'hidden' },
        ],
        { duration, easing: to > from ? UNFOLD_EASING : FOLD_EASING },
    );
}

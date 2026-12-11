/**
 * Keyboard behaviour of a radio group (WAI-ARIA APG « Radio Group »): the group
 * is a single tab stop, and the arrow keys move along the options, wrapping
 * around and skipping disabled ones.
 */

const FORWARD = new Set(['ArrowRight', 'ArrowDown']);
const BACKWARD = new Set(['ArrowLeft', 'ArrowUp']);

/** Whether an option cannot be chosen. */
type IsDisabled = (index: number) => boolean;

const NONE_DISABLED: IsDisabled = () => false;

/** The index an arrow key moves to among `count` options, or null when the key
 *  is not an arrow or no other option can be chosen. `current` is -1 when
 *  nothing is selected yet: the first arrow then lands on the first or last
 *  option. */
export function arrowTarget(
    key: string,
    current: number,
    count: number,
    isDisabled: IsDisabled = NONE_DISABLED,
): number | null {
    const step = FORWARD.has(key) ? 1 : BACKWARD.has(key) ? -1 : 0;
    if (!step || count === 0) return null;
    let index = current < 0 ? (step > 0 ? -1 : 0) : current;
    for (let tried = 0; tried < count; tried++) {
        index = (index + step + count) % count;
        if (!isDisabled(index)) return index === current ? null : index;
    }
    return null;
}

/** The option that takes the tab stop: the selected one, or the first one
 *  that can be chosen when nothing is selected. */
export function tabStop(
    current: number,
    count: number,
    isDisabled: IsDisabled = NONE_DISABLED,
): number {
    if (current >= 0) return current;
    for (let index = 0; index < count; index++) {
        if (!isDisabled(index)) return index;
    }
    return 0;
}

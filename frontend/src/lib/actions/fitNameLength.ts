import type { Action } from 'svelte/action';

/** The longest a name may run before it wraps onto a second line, in px. */
const MAX_NAME_LENGTH = 100;

/** The shortest the row may be: the name opens the musician's card, and a
 *  target must be 24 px at least (WCAG 2.5.8). */
const MIN_NAME_LENGTH = 24;

/** Room left past the longest name, so a sub-pixel width never wraps it. */
const SLACK = 2;

/**
 * Set `--name-length` on the row of turned names: the width of its longest
 * name, up to MAX_NAME_LENGTH. A turned name takes the room it had before the
 * turn, so the row cannot get its height from the text by itself.
 *
 * Measured in bold, the weight of the reader's own name, and again once the
 * fonts have loaded. `names` is the list of names, so a new list measures
 * again.
 */
export const fitNameLength: Action<HTMLElement, string[]> = (node, names) => {
    const context = document.createElement('canvas').getContext('2d');
    let current = names;
    let length: number | null = null;

    function measure(): void {
        const sample = node.querySelector('.matrix-name-text');
        if (!context || !sample) return;
        const style = getComputedStyle(sample);
        context.font = `700 ${style.fontSize} ${style.fontFamily}`;
        const longest = Math.max(
            0,
            ...current.map((name) => context.measureText(name).width),
        );
        const next = Math.max(
            MIN_NAME_LENGTH,
            Math.min(MAX_NAME_LENGTH, Math.ceil(longest) + SLACK),
        );
        if (next === length) return;
        const before = length;
        length = next;
        node.style.setProperty('--name-length', `${next}px`);
        // The row is in the sticky head of the table, and the box does not
        // anchor its scroll. A head that grows or shrinks once the table is
        // placed, when the font arrives, would move every row under the
        // reader: the box scrolls by as much, so they stay put.
        if (before !== null) {
            node.closest('table')?.parentElement?.scrollBy({
                top: next - before,
                behavior: 'instant',
            });
        }
    }

    measure();
    void document.fonts?.ready.then(measure);

    return {
        update(next) {
            current = next;
            measure();
        },
    };
};

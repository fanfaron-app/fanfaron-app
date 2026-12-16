import type { Attachment } from 'svelte/attachments';

/** What counts as using the element: its height may hold from then on. */
const USES = ['pointerdown', 'keydown', 'input'] as const;

/** While open, the element follows its content's height until it is first
 *  used: a tap, a key or typed text inside it. From then on it keeps that
 *  height, so a search that narrows its list or a filter that adds rows does
 *  not move it under the finger. A short list leaves no blank under it. Each
 *  opening starts again, and the height stays while the element closes.
 *
 *  `holding` turns the hold on. `whole` says whether the list shows in full
 *  right now: loaded, and not narrowed by a search. A use while it is not
 *  does not hold, or the height would be that of a skeleton or of a few
 *  results.
 *
 *  The height goes in `--held-height`. The element uses it with its own max
 *  height MAX, as `min-height: min(var(--held-height, 0px), MAX)` and
 *  `max-height: min(var(--held-height, MAX), MAX)`. */
export function holdHeight(
    open: boolean,
    holding: boolean,
    whole: () => boolean = () => true,
): Attachment<HTMLElement> {
    return (node) => {
        if (!open) return;
        node.style.removeProperty('--held-height');
        if (!holding) return;
        const stop = () => {
            for (const type of USES) node.removeEventListener(type, hold, true);
        };
        // Captured, so it runs before the list narrows. offsetHeight ignores
        // the scale of the sheet's entry.
        function hold() {
            if (!whole()) return;
            node.style.setProperty('--held-height', `${node.offsetHeight}px`);
            stop();
        }
        for (const type of USES) node.addEventListener(type, hold, true);
        return stop;
    };
}

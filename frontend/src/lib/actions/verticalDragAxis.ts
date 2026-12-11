import type { Action } from 'svelte/action';

// svelte-dnd-action (^0.9.74) has no native single-axis lock or bounds
// constraint. Its dragged "ghost" (id "dnd-action-dragged-el", created at drag
// start, removed at drop) is positioned with `transform: translate3d(<dx>px,
// <dy>px, 0)`, rewritten on every pointer move. While a drag is active in this
// zone we watch the ghost's style and, on each change, (1) pin dx to 0 so it
// only travels vertically and (2) clamp dy so the ghost's box stays within the
// zone's vertical bounds — it can't be dragged out of the list. Rewriting to the
// same string is skipped, so the observer never loops; if the transform format
// ever changes the regex stops matching and the whole thing becomes a no-op.
const GHOST_ID = 'dnd-action-dragged-el';
const TRANSFORM_RE = /translate3d\(\s*-?[\d.]+px,\s*(-?[\d.]+)px/;
// Sub-pixel rounding in getBoundingClientRect would otherwise cause endless
// micro-corrections; only re-clamp past this overflow.
const EDGE_TOLERANCE = 1;

export const verticalDragAxis: Action<HTMLElement> = (node) => {
    let observer: MutationObserver | undefined;

    function constrain(ghost: HTMLElement): void {
        const match = ghost.style.transform.match(TRANSFORM_RE);
        if (!match) return;
        const dy = Number.parseFloat(match[1]);
        // getBoundingClientRect reflects the live transform, so measure how far
        // the ghost currently overflows the zone and fold that back into dy.
        const zone = node.getBoundingClientRect();
        const box = ghost.getBoundingClientRect();
        let clampedDy = dy;
        if (box.top < zone.top - EDGE_TOLERANCE) {
            clampedDy = dy + (zone.top - box.top);
        } else if (box.bottom > zone.bottom + EDGE_TOLERANCE) {
            clampedDy = dy - (box.bottom - zone.bottom);
        }
        const next = `translate3d(0px, ${clampedDy}px, 0)`;
        if (next !== ghost.style.transform) ghost.style.transform = next;
    }

    function onConsider(): void {
        if (observer) return;
        const ghost = document.getElementById(GHOST_ID);
        if (!ghost) return;
        constrain(ghost);
        observer = new MutationObserver(() => constrain(ghost));
        observer.observe(ghost, {
            attributes: true,
            attributeFilter: ['style'],
        });
    }

    function onFinalize(): void {
        observer?.disconnect();
        observer = undefined;
    }

    node.addEventListener('consider', onConsider);
    node.addEventListener('finalize', onFinalize);
    return {
        destroy() {
            node.removeEventListener('consider', onConsider);
            node.removeEventListener('finalize', onFinalize);
            observer?.disconnect();
        },
    };
};

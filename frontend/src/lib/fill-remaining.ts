/**
 * Stretch an element down to the bottom of what the user sees, so content
 * centred in it sits in the middle of the free space below the page's header.
 *
 * The space is measured rather than laid out with flex: the chain of boxes
 * between a page and its list differs from one section to the next. Without
 * the measure, an empty state sits right under the header on a phone.
 */

import { FOOTER_RESIZE } from '#lib/actions/reserveFooter.ts';

/** The box the element scrolls in: a pane on a wide screen, else the page. */
function scroller(node: HTMLElement): HTMLElement {
    for (let el = node.parentElement; el; el = el.parentElement) {
        const { overflowX, overflowY } = getComputedStyle(el);
        // A box that only clips sideways (a swipe container) computes a
        // vertical `auto` too, yet never scrolls up and down.
        const clipsSideways = overflowX === 'hidden' || overflowX === 'clip';
        if ((overflowY === 'auto' || overflowY === 'scroll') && !clipsSideways)
            return el;
    }
    return document.scrollingElement as HTMLElement;
}

/** How far each box from the element's parent up to `box` overflows. */
function overflows(node: HTMLElement, box: HTMLElement): number[] {
    const out: number[] = [];
    for (let el = node.parentElement; el; el = el.parentElement) {
        out.push(el.scrollHeight - el.clientHeight);
        if (el === box) break;
    }
    return out;
}

/** Give the element the height left under it, without making anything
 *  overflow: whatever follows it (padding kept for the navigation bar or the
 *  add button, a footer below a pane of fixed height) stays below. */
function fill(node: HTMLElement): void {
    node.style.minHeight = '';
    // Hidden, as a detail pane is on a phone: nothing to fill.
    if (node.getClientRects().length === 0) return;
    const box = scroller(node);
    const page = box === document.scrollingElement;
    const top =
        node.getBoundingClientRect().top -
        (page ? 0 : box.getBoundingClientRect().top) +
        box.scrollTop;
    const natural = node.offsetHeight;
    const guess = box.clientHeight - top;
    if (guess <= natural) return;
    const before = overflows(node, box);
    node.style.minHeight = `${guess}px`;
    // If the new height makes an ancestor overflow, shrink the element by
    // that much.
    const after = overflows(node, box);
    const excess = Math.max(0, ...after.map((value, i) => value - before[i]));
    if (excess > 0)
        node.style.minHeight = `${Math.max(natural, guess - excess)}px`;
}

/** Svelte action: keep the element filling the space left under it.
 *  `content` is a child of the element whose height can change. For example,
 *  a swipe track keeps its place when the page in it changes. The space is
 *  measured again when the content's height changes, or when something above
 *  the element moves it. */
export function fillRemaining(node: HTMLElement, content?: HTMLElement) {
    // One measure per frame at most: a measure forces a layout.
    let frame = 0;
    const update = () => {
        if (frame) return;
        frame = requestAnimationFrame(() => {
            frame = 0;
            fill(node);
        });
    };
    // The first measure is made at once. A view transition takes its picture
    // of the new page before the next frame, and Firefox keeps the size of
    // that picture to the end: a page that grows after it looks squashed.
    fill(node);
    addEventListener('resize', update);
    // A footer under the page can grow or go away without the window moving.
    addEventListener(FOOTER_RESIZE, update);
    // A pane keeps its size whatever the element does, so watching it cannot
    // loop. The page is not watched: the element's own height changes it.
    const box = scroller(node);
    const observer =
        box === document.scrollingElement ? null : new ResizeObserver(update);
    observer?.observe(box);
    // The content's height does not depend on the element's minimum height.
    // The page's does, but a second measure gives the same height, so it
    // settles. The page is watched only with a content: then something above
    // the element can move it after the first measure.
    const contentObserver = content ? new ResizeObserver(update) : null;
    if (content) {
        contentObserver?.observe(content);
        if (!observer) contentObserver?.observe(document.body);
    }
    return {
        destroy() {
            cancelAnimationFrame(frame);
            observer?.disconnect();
            contentObserver?.disconnect();
            removeEventListener('resize', update);
            removeEventListener(FOOTER_RESIZE, update);
        },
    };
}

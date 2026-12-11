import { tick, untrack } from 'svelte';
import { prefersReducedMotion } from 'svelte/motion';

/** How long loaded content takes to replace its skeleton. Linear, like the
 *  desktop detail pane: a plain cross-fade, with no movement. */
const REVEAL_MS = 150;

/** Whether a skeleton inside the node shows, even partly. A skeleton still
 *  held transparent by its delay was never seen. */
function skeletonShows(node: HTMLElement): boolean {
    return [...node.querySelectorAll('.skeleton-delayed')].some(
        (el) => Number(getComputedStyle(el).opacity) > 0,
    );
}

/** An element and everything inside it, in document order. */
function subtree(el: Element): Element[] {
    return [el, ...el.querySelectorAll('*')];
}

/** Set where the copy sits on screen, in px. */
function place(copy: HTMLElement, top: number, left: number): void {
    copy.style.setProperty('--reveal-top', `${top}px`);
    copy.style.setProperty('--reveal-left', `${left}px`);
}

/** Lay a copy of what the node shows over it, to fade out while the content
 *  that replaces it fades in. The copy stays where the skeleton was on screen,
 *  even when the page scrolls to the content, as the agenda does to today.
 *  A copy starts its CSS animations over: the delayed skeleton would hide
 *  again and the pulse would jump. So each copied animation resumes where the
 *  original one was. */
function overlayCopy(node: HTMLElement): HTMLElement {
    const shown = [...node.children];
    const copy = document.createElement('div');
    copy.className = node.className;
    copy.classList.add('reveal-copy');
    copy.setAttribute('aria-hidden', 'true');
    copy.inert = true;
    for (const child of shown) copy.append(child.cloneNode(true));
    // Few elements run an animation: look them up once, not element by
    // element, as a skeleton can hold a thousand of them.
    const originals = shown.flatMap(subtree);
    const indexOf = new Map(originals.map((el, i) => [el, i]));
    const running = node.getAnimations({ subtree: true }).flatMap((a) => {
        const target = (a.effect as KeyframeEffect | null)?.target;
        const index = target ? indexOf.get(target) : undefined;
        return a instanceof CSSAnimation && index !== undefined
            ? [{ index, name: a.animationName, time: a.currentTime }]
            : [];
    });
    const box = node.getBoundingClientRect();
    place(copy, box.top, box.left);
    copy.style.setProperty('--reveal-width', `${box.width}px`);
    // Last, so the content keeps its first-child styles.
    node.append(copy);
    // A transformed ancestor would hold the copy elsewhere: move it back.
    const landed = copy.getBoundingClientRect();
    if (landed.top !== box.top || landed.left !== box.left) {
        place(copy, 2 * box.top - landed.top, 2 * box.left - landed.left);
    }

    const copies = [...copy.children].flatMap(subtree);
    for (const { index, name, time } of running) {
        const twin = copies[index]
            .getAnimations()
            .find((a) => a instanceof CSSAnimation && a.animationName === name);
        if (twin) twin.currentTime = time;
    }
    return copy;
}

/** Cross-fade a skeleton that was on screen into the list that replaces it.
 *  Without it, the rows replace the skeleton in a single frame. Content that
 *  comes before its skeleton shows, or a list that mounts with cached data,
 *  shows at once. Call it during component setup. */
export function revealWhenLoaded(
    target: () => HTMLElement | undefined,
    pending: () => boolean,
): void {
    let wasPending = false;
    let copy: HTMLElement | undefined;
    // Runs before the DOM update, while the skeleton can still be copied.
    $effect.pre(() => {
        const isPending = pending();
        const node = untrack(target);
        // A reload that starts during the fade shows its own skeleton.
        copy?.remove();
        copy = undefined;
        if (
            wasPending &&
            !isPending &&
            node &&
            !prefersReducedMotion.current &&
            skeletonShows(node)
        ) {
            const fading = overlayCopy(node);
            copy = fading;
            const options = { duration: REVEAL_MS, easing: 'linear' };
            fading
                .animate([{ opacity: 1 }, { opacity: 0 }], options)
                .finished.finally(() => fading.remove())
                .catch(() => {});
            // The content is in the DOM once this update is done.
            tick().then(() => {
                // A reload started meanwhile: its skeleton keeps its delay.
                if (copy !== fading) return;
                // The copy stops where the list ends: it never covers what
                // follows a shorter list.
                const end = node.getBoundingClientRect().bottom;
                const top = fading.getBoundingClientRect().top;
                fading.style.setProperty(
                    '--reveal-height',
                    `${Math.max(end - top, 0)}px`,
                );
                for (const child of node.children) {
                    if (child !== fading) {
                        child.animate(
                            [{ opacity: 0 }, { opacity: 1 }],
                            options,
                        );
                    }
                }
            });
        }
        wasPending = isPending;
    });
}

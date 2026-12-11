import type { Action } from 'svelte/action';

// Quick return (the pattern Material calls `enterAlways`, and headroom.js
// popularised on the web): a bar that leaves on the way down the page and comes
// back on the first move up, rather than waiting to be back at the top.
//
// The bar stays in the scroller's flow — hiding it hands its height to the
// scroll port, which is what makes the room it frees real room. Two traps come
// with that, and `quickReturnStep` is where both are answered: a port that
// grows shortens the scrollable range, and the tail of a document is where
// that bites.

/** How far the scroller has to travel before the bar answers it.
 *
 *  A tap on a touch screen carries a few pixels of scroll with it, and a bar
 *  that leaves on those reads as a glitch rather than as an answer. */
export const TOLERANCE_PX = 24;

/** Where the bar stands, and where it last answered the scroller. */
export interface QuickReturnState {
    hidden: boolean;
    /** The offset the bar last reacted at. A reversal is measured from here and
     *  not from the previous event, so the tolerance applies to the gesture
     *  rather than to each of the frames it is delivered in. */
    anchor: number;
}

export interface ScrollGeometry {
    scrollTop: number;
    scrollHeight: number;
    clientHeight: number;
    /** How much taller the scroll port becomes once the bar is gone. */
    chromeHeight: number;
}

/** Where the bar stands after one scroll event. */
export function quickReturnStep(
    state: QuickReturnState,
    geometry: ScrollGeometry,
): QuickReturnState {
    const { scrollTop, scrollHeight, clientHeight, chromeHeight } = geometry;
    // At the top the bar is always there: it is the way back out, and the
    // reader who has scrolled nowhere has asked for nothing. Also catches the
    // negative offsets an overscroll reports.
    if (scrollTop <= 0) return { hidden: false, anchor: 0 };

    const travel = scrollTop - state.anchor;
    if (Math.abs(travel) < TOLERANCE_PX) return state;
    if (travel < 0) return { hidden: false, anchor: scrollTop };

    // Hiding the bar lengthens the port by its height, which shortens the
    // scrollable range by as much: do that within one bar height of the end and
    // the browser clamps scrollTop down to the new maximum, the handler reads
    // that clamp as a move upwards, and the bar comes back — then hides on the
    // next event, then comes back. Re-anchor rather than return the state
    // untouched, or an upward flick from the tail would be measured against an
    // offset the reader left long ago and answer nothing.
    if (scrollHeight - clientHeight - scrollTop <= chromeHeight) {
        return { ...state, anchor: scrollTop };
    }
    return { hidden: true, anchor: scrollTop };
}

export interface QuickReturnOptions {
    /** Read at event time rather than handed over by value: the bar is measured
     *  from the DOM, and an action's parameters are not reactive. */
    chromeHeight: () => number;
    onChange: (hidden: boolean) => void;
    /** Whether the page itself moved the offset, as a zoom does to keep a
     *  passage in place. The reader scrolled nowhere: the bar stays as it is,
     *  and the next move is measured from there. */
    held?: () => boolean;
}

/** Take the chrome of a scroller off screen on the way down, and put it back on
 *  the first move up. */
export const quickReturn: Action<HTMLElement, QuickReturnOptions> = (
    node,
    options,
) => {
    let state: QuickReturnState = { hidden: false, anchor: node.scrollTop };

    function onScroll(): void {
        if (options.held?.()) {
            state = { ...state, anchor: node.scrollTop };
            options.onChange(state.hidden);
            return;
        }
        state = quickReturnStep(state, {
            scrollTop: node.scrollTop,
            scrollHeight: node.scrollHeight,
            clientHeight: node.clientHeight,
            chromeHeight: options.chromeHeight(),
        });
        // Told on every event, not only on a change: the caller has reasons of
        // its own to put the bar back — a keyboard reaching it, a reader
        // opening the sheet again — and a change this action never saw would
        // otherwise leave the two disagreeing until the reader scrolled the
        // other way. Setting the value it already holds costs nothing.
        options.onChange(state.hidden);
    }

    node.addEventListener('scroll', onScroll, { passive: true });
    return {
        destroy() {
            node.removeEventListener('scroll', onScroll);
        },
    };
};
